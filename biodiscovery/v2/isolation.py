"""Linux kernel launch boundary: a private bwrap namespace inside a resource-limited scope."""
from dataclasses import dataclass
import os
from pathlib import Path
import shutil


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 2048
    cpu_seconds: int = 90
    threads: int = 1
    timeout: int = 30
    file_mb: int = 64

    def __post_init__(self):
        if any(type(v) is not int or v < 1 for v in vars(self).values()):
            raise ValueError("Runtime limits must be positive integers")

    def prlimit(self):
        return ["/usr/bin/prlimit", f"--as={self.memory_mb << 20}", f"--cpu={self.cpu_seconds}",
                f"--fsize={self.file_mb << 20}", "--core=0", "--"]


def isolated_command(spec, limits, ipc, exchange, dataset, design, connection, unit):
    bwrap = shutil.which(os.getenv("BDA_BWRAP", "bwrap"))
    if not bwrap:
        raise RuntimeError("Bubblewrap unavailable. Use reviewed execution.")
    r = Path(spec.argv[0]).resolve(strict=True)
    prefix = next((p for p in r.parents if (p / "conda-meta").is_dir()), None)
    if prefix is None or dataset.is_relative_to(prefix):
        raise ValueError("Select a dedicated Conda R installation, separate from study data")
    limit_bytes = limits.memory_mb << 20
    tasks = limits.threads + 12
    scope = ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--unit", unit,
             "-p", f"MemoryMax={limit_bytes}", "-p", "MemorySwapMax=0",
             "-p", f"CPUQuota={limits.threads * 100}%", "-p", f"TasksMax={tasks}"]
    # Check the actual delegated cgroup from inside the new scope before starting bwrap.
    # All command arguments following the static script are passed as argv data.
    gate = ['set -eu; cg=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup); '
            'test "$(cat "$cg/memory.max")" = "$1"; test "$(cat "$cg/pids.max")" = "$2"; '
            'read quota period < "$cg/cpu.max"; test "$quota" != max; test "$quota" -le "$(($3 * period))"; '
            'shift 3; exec "$@"', 'check-cgroup', str(limit_bytes), str(tasks), str(limits.threads)]
    box = [bwrap, "--unshare-all", "--unshare-user", "--disable-userns", "--die-with-parent",
           "--new-session", "--cap-drop", "ALL", "--clearenv",
           "--ro-bind", "/usr/bin", "/usr/bin", "--ro-bind", "/usr/lib", "/usr/lib",
           "--ro-bind", "/usr/lib64", "/usr/lib64", "--symlink", "usr/bin", "/bin",
           "--symlink", "/usr/bin/which.debianutils", "/etc/alternatives/which",
           "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
           "--dev", "/dev", "--proc", "/proc", "--size", str(limits.file_mb << 20), "--tmpfs", "/tmp",
           "--ro-bind", str(prefix), str(prefix), "--ro-bind", str(dataset), "/input/study.rds",
           "--ro-bind", str(design), "/input/design.json", "--ro-bind", str(connection), "/connection.json",
           "--bind", str(ipc), str(ipc), "--bind", str(exchange), "/work", "--chdir", "/work"]
    env = {"PATH": f"{prefix}/bin:/usr/bin:/bin", "HOME": "/tmp", "TMPDIR": "/tmp", "LANG": "C.UTF-8",
           "BDA_DATASET": "/input/study.rds", "BDA_DESIGN": "/input/design.json",
           "R_ENVIRON_USER": "/dev/null", "R_PROFILE_USER": "/dev/null", "R_DEFAULT_PACKAGES": "datasets,utils,grDevices,graphics,stats,methods"}
    for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        env[key] = str(limits.threads)
    for key, value in env.items():
        box.extend(["--setenv", key, value])
    # Fixed R entry point; never accept startup commands or provisioners embedded in a kernelspec.
    return scope + ["/bin/sh", "-c", *gate] + box + ["--", *limits.prlimit(), str(r), "--vanilla", "--slave",
                                                   "-e", "IRkernel::main()", "--args", "/connection.json"]
