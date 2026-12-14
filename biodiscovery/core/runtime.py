"""Persistent IRkernel with notebook capture and controller-owned evidence."""
import hashlib
import json
import mimetypes
import os
import re
import shutil
import stat
import base64
import subprocess
import sys
import threading
import tempfile
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from jupyter_client.kernelspec import NoSuchKernel
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError, CellTimeoutError, DeadKernelError
from .isolation import Limits, isolated_command
from .artifacts import JPEG_SIGNATURE, PNG_SIGNATURE, FileReadBudget, archive_file, fingerprint_file, scan_files
from .notebook import ResearchNotebook


class StartupError(ValueError):
    pass


class ApprovalRequired(Exception):
    pass


def strip_progress(text):
    if "\r" not in text and "|" not in text and "\n\n" not in text and not text.startswith("\n"):
        return text
    text = text.replace("\r\n", "\n")
    text = re.sub(r"(?:^|(?<=[\r\n]))[ \t]*\|[ \t]+\r", "", text)
    text = re.sub(r"(?:^|(?<=[\r\n]))[ \t]*\|[=+> #.\t]*\|[ \t]*[0-9]{1,3}%[ \t]*(?:\r|\n|$)", "", text)
    return re.sub(r"\n{3,}", "\n\n", text.replace("\r", "\n")).lstrip("\n")


def concise_skill_error(output):
    message = output.get("evalue", "").strip()
    if not message.startswith("Error:"):
        message = f"Error: {message}"
    frames = []
    for frame in output.get("traceback", []):
        frame = frame.strip()
        if ("\n" not in frame and len(frame) <= 200 and re.match(r"^\d+[.:] ", frame)
                and not re.search(r"\b(?:eval|quote|local|tryCatch|stop|withCallingHandlers)\s*\(", frame)):
            if frame not in frames:
                frames.append(frame)
    return "\n".join([message, *frames[:3]])


def execution_status(error):
    if isinstance(error, CellExecutionError):
        return "code_error"
    if isinstance(error, CellTimeoutError):
        return "timed_out"
    if isinstance(error, DeadKernelError):
        return "kernel_died"
    if isinstance(error, KeyboardInterrupt):
        return "interrupted"
    return "failed"


class BoundedClient(NotebookClient):
    def process_message(self, msg, cell, cell_index):
        if msg["msg_type"] in {"display_data", "execute_result", "stream", "error", "update_display_data", "comm_msg", "comm_open"}:
            self.output_size += len(json.dumps(msg["content"])) + sum(len(b) for b in msg.get("buffers", []))
            if self.output_size > self.output_limit:
                # Keep draining IOPub until idle. Preserve the session and withhold
                # the incomplete capture from the model.
                return None
        return super().process_message(msg, cell, cell_index)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def dataset_stamp(path):
    info = path.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def check_dataset(manifest):
    stamp = manifest.get("dataset_stamp")
    if stamp is not None and dataset_stamp(Path(manifest["dataset"])) != stamp:
        raise ValueError("Original study data changed during the run")


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def export_h5ad_metadata(dataset, directory, design):
    import h5py
    import pandas as pd
    from anndata.io import read_elem

    fields = {design[k] for k in ("unit_field", "group_field", "batch_field") if k in design}
    with h5py.File(dataset, "r") as data:
        # Only the observation table is needed. Never load X, raw or layers.
        frame = data["obs"]
        size = frame[frame.attrs["_index"]].shape[0]
        columns = {key: read_elem(frame[key]) for key in frame.attrs["column-order"] if key in fields}
    obs = pd.DataFrame(columns, index=range(size))
    # Preserve row count even when no metadata field has been declared.
    marker = "_row"
    while marker in obs.columns:
        marker += "_"
    obs[marker] = 1
    obs.to_csv(directory / "metadata.csv", index=False)


class RRuntime:
    operations = {"inspect_design": "inspect_design()", "compare_yield": "compare_yield()"}

    def __init__(self, workspace, kernel, *, limits=None, mode="trusted", approve=None, notebook=None):
        self.limits = limits or Limits()
        if mode not in {"trusted", "isolated", "reviewed"}:
            raise ValueError("Invalid R execution mode")
        self.mode = mode
        self.approve = approve
        self.exchange = None
        self.scope = None
        self.root = workspace
        self.kernel = kernel
        self.stack = ExitStack()
        self.client = None
        self.inputs = None
        self.environment = None
        self.software_libraries = ()
        self.output_chars = 24000
        self.closed = False
        self.usable = True
        self.notebook = notebook or ResearchNotebook(workspace, kernel)
        self.book = self.notebook.book

    def close(self):
        self.closed = True
        self.stack.close()

    def _cell(self, source, label, *, origin="controller", execution_id=None,
              allow_code_error=False):
        if self.closed or not self.usable:
            raise RuntimeError("The R session is unavailable")
        cell, index, script = self.notebook.begin_cell(source, label, origin, execution_id)
        try:
            self.client.output_size = 0
            self.client.execute_cell(cell, index)
            cell.metadata["status"] = "completed"
        except CellExecutionError as error:
            if self.client.output_size > self.client.output_limit and allow_code_error:
                cell.metadata["status"] = "output_restricted"
            else:
                cell.metadata.update(status="code_error", error=str(error.evalue))
            if not allow_code_error:
                raise
        except (Exception, KeyboardInterrupt) as error:
            self.usable = False
            cell.metadata.update(status=execution_status(error), error=type(error).__name__)
            raise
        else:
            if self.client.output_size > self.client.output_limit:
                cell.metadata["status"] = "output_restricted"
                if not allow_code_error:
                    raise StartupError(f"R initialization exceeded the {self.limits.capture_mb} MiB output capture limit.")
        finally:
            self.notebook.save()
        return script, cell

    def _start(self, dataset, design_path, *, skill_snapshot=None):
        limits = self.limits
        self.client = BoundedClient(self.book, kernel_name=self.kernel, startup_timeout=30,
                                    timeout=limits.timeout, allow_errors=False, store_widget_state=False,
                                    shutdown_kernel="immediate")
        self.client.output_limit = limits.capture_mb << 20
        manager = self.client.create_kernel_manager()
        manager.autorestart = False
        try:
            spec = manager.kernel_spec
        except NoSuchKernel as exc:
            raise StartupError(f"R kernelspec {self.kernel!r} is unavailable. Select an installed R kernelspec.") from exc
        if spec.language.lower() != "r" or spec.env or "kernel_provisioner" in spec.metadata:
            raise StartupError("Select an R kernelspec without environment overrides or a custom provisioner.")
        if self.mode != "trusted":
            explicit_r = os.environ.get("BDA_R_CONDA_PREFIX")
            prefix = Path(explicit_r or sys.prefix).resolve()
            active = os.environ.get("CONDA_PREFIX")
            if not (prefix / "conda-meta").is_dir() or (not explicit_r and (not active or Path(active).resolve() != prefix)):
                raise StartupError("Activate the Conda environment and launch with its bin/python.")
            r = prefix / "bin/R"
            if not os.access(r, os.X_OK) or not r.resolve().is_relative_to(prefix):
                raise StartupError(f"R executable is missing from the active Conda environment: {r}")
            # The kernelspec supplies a replay label. Use a fixed local entry point
            # and check package locations in the clean environment before IRkernel starts.
            script = (
                'prefix <- normalizePath(Sys.getenv("BDA_CONDA_PREFIX"), mustWork=TRUE); '
                'for (pkg in c("IRkernel", "Seurat", "SeuratObject", "jsonlite")) { '
                'path <- find.package(pkg, quiet=TRUE); '
                'if (!length(path) || !startsWith(normalizePath(path), paste0(prefix, "/"))) '
                'stop("Install ", pkg, " in the active Conda environment", call.=FALSE) }; '
                'IRkernel::main()'
            )
            spec.argv = [str(r), "--vanilla", "--slave", "-e", script, "--args", "{connection_file}"]
        elif not Path(spec.argv[0]).is_absolute():
            executable = shutil.which(spec.argv[0])
            if executable is None or not Path(executable).is_absolute():
                raise StartupError("Trusted metadata execution requires an R executable on the launcher PATH.")
            spec.argv = [executable, *spec.argv[1:]]
        private = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        env = dict(PATH="/usr/bin:/bin", HOME=str(private), TMPDIR=str(private), LANG="C.UTF-8",
                   R_ENVIRON_USER="/dev/null", R_PROFILE_USER="/dev/null",
                   OPENBLAS_NUM_THREADS=str(limits.threads), OMP_NUM_THREADS=str(limits.threads),
                   MKL_NUM_THREADS=str(limits.threads), BDA_DATASET=str(dataset),
                   BDA_DESIGN=str(design_path), BDA_METADATA=str(self.root / "metadata.csv"))
        cwd = self.root
        if self.mode != "trusted":
            env.update(PATH=f"{prefix}/bin:/usr/bin:/bin", BDA_CONDA_PREFIX=str(prefix))
            self.exchange = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/dev/shm")))
            cwd = self.exchange
            if self.mode == "isolated":
                ipc = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/dev/shm")))
                manager.transport, manager.ip, manager.cache_ports = "ipc", str(ipc / "k"), False
                manager.connection_file = str(private / "connection.json")
                self.scope = "bda-" + uuid4().hex + ".scope"
                try:
                    spec.argv = isolated_command(spec.argv, limits, ipc, self.exchange, dataset, design_path,
                                                 manager.connection_file, self.scope, skill_snapshot=skill_snapshot)
                except (OSError, ValueError, RuntimeError) as exc:
                    raise StartupError(f"Isolated launch unavailable: {exc}") from exc
                bus = {k: os.environ[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
                env.update(bus)
                self.stack.callback(self._stop_scope)
            else:
                if skill_snapshot is not None:
                    env["BDA_SKILL_ROOT"] = str(skill_snapshot)
                spec.argv = limits.prlimit() + spec.argv
        else:
            spec.argv = limits.prlimit() + spec.argv
        self.stack.callback(self._close_client)
        stderr = self.stack.enter_context(tempfile.TemporaryFile(dir=private))
        try:
            self.stack.enter_context(self.client.setup_kernel(
                cwd=str(cwd), env=env, stdout=stderr, stderr=stderr, cleanup_kc=False,
            ))
            if self.scope:
                self._watch_cpu()
        except Exception as exc:
            # Only fixed launcher code has run. Its stderr can identify package,
            # cgroup and namespace failures before any model request.
            size = os.fstat(stderr.fileno()).st_size
            detail = os.pread(stderr.fileno(), min(size, 2048), max(0, size - 2048))
            diagnostic = " ".join(detail.decode("utf-8", errors="replace").split())
            if not diagnostic:
                diagnostic = f"{type(exc).__name__}: {str(exc)[:400]}"
            raise StartupError(f"{self.mode} R kernel startup failed: {diagnostic}") from exc

    def _close_client(self):
        # setup_kernel's teardown starts only after the client becomes ready.
        # Register cleanup before launch to also cover failed or interrupted startup.
        if self.client.km is not None:
            self.client._cleanup_kernel()

    def initialize_study(self):
        """Prepare the session and load inputs once, without a scientific observation."""
        if self.inputs is not None:
            return
        if self.client is not None or self.closed:
            raise RuntimeError("Cannot restart an initialized or failed R session")
        manifest_path = self.root / "workflow.json"
        manifest = json.loads(manifest_path.read_text())
        self.output_chars = manifest.get("context_limits", {}).get("output_chars", self.output_chars)
        dataset = Path(manifest["dataset"])
        check_dataset(manifest)
        if "dataset_stamp" not in manifest and digest(dataset) != manifest["sha256"]:
            raise ValueError("Input fingerprint changed")
        design_path = self.root / "design.json"
        if not design_path.exists():
            write_json(design_path, manifest["design"])
        if json.loads(design_path.read_text()) != manifest["design"]:
            raise ValueError("Local design differs from the run configuration")
        if self.mode != "trusted" and manifest["format"] != "rds":
            raise ValueError("Use a Seurat RDS for general R execution")
        skill_snapshot = self.root / "skills" if (
            manifest.get("skill_resources_sha256") or manifest.get("skill_scripts_sha256")
        ) else None
        self._start(dataset, design_path, skill_snapshot=skill_snapshot)
        seed = manifest.get("r_seed", 1)
        environment, recorded = self._cell(
            f'options(width = 200L)\nset.seed({seed}L)\nprint(sessionInfo())\nprint(.libPaths())\n'
            'print(packageVersion("IRkernel"))\nprint(packageVersion("jsonlite"))\nprint(R.home("bin"))\n'
            'local({\n'
            '  proc <- function(path, pattern) {\n'
            '    lines <- tryCatch(suppressWarnings(readLines(path, n=80L, warn=FALSE)),\n'
            '                      error=function(e) character())\n'
            '    grep(pattern, lines, value=TRUE)\n'
            '  }\n'
            '  resources <- list(\n'
            '    cpu_affinity=proc("/proc/self/status", "^Cpus_allowed_list:"),\n'
            '    process_limits=proc("/proc/self/limits", "^Max (cpu time|file size|address space)"),\n'
            '    configured_threads=Sys.getenv("OMP_NUM_THREADS", unset=NA_character_))\n'
            '  summary <- list(version=R.version.string, platform=R.version$platform,\n'
            '                  system=unname(Sys.info()[["sysname"]]), resources=resources)\n'
            '  cat("BDA_R_ENVIRONMENT ", jsonlite::toJSON(summary, auto_unbox=TRUE, na="null"), "\\n", sep="")\n'
            '})',
            "Record the R environment and set the random seed", origin="initialization")
        stdout = "".join(out.text for out in recorded.outputs
                         if out.output_type == "stream" and out.name == "stdout")
        marker = "BDA_R_ENVIRONMENT "
        summary = next((line[len(marker):] for line in stdout.splitlines() if line.startswith(marker)), None)
        if summary is None:
            raise StartupError("The R kernel did not return its environment summary")
        self.environment = json.loads(summary)
        if manifest["format"] == "h5ad":
            export_h5ad_metadata(dataset, self.root, manifest["design"])
        if self.mode == "trusted":
            setup = Path(__file__).with_name("metadata.R").read_text()
        else:
            setup = ('suppressPackageStartupMessages(library(SeuratObject))\n'
                     'obj <- readRDS(Sys.getenv("BDA_DATASET"))\n'
                     'stopifnot(inherits(obj, "Seurat"))\n'
                     'design <- jsonlite::fromJSON(Sys.getenv("BDA_DESIGN"), simplifyVector = FALSE)\n'
                     'print(packageVersion("SeuratObject"))\n'
                     'invisible(tryCatch(local({\n'
                     '  p <- utils::installed.packages(noCache=TRUE)\n'
                     '  p <- p[!duplicated(p[, "Package"]), , drop=FALSE]\n'
                     '  index <- data.frame(name=p[, "Package"], version=p[, "Version"])\n'
                     '  suppressWarnings(jsonlite::write_json(index, ".bda-r-library-index"))\n'
                     '}), error=function(e) NULL))')
            setup += "\n" + Path(__file__).with_name("object_inspection.R").read_text(encoding="utf-8")
            setup += "\n" + Path(__file__).with_name("pseudobulk.R").read_text(encoding="utf-8")
        loader, _ = self._cell(setup, "Load the study inputs", origin="initialization")
        check_dataset(manifest)
        if self.exchange is not None:
            index = self.exchange / ".bda-r-library-index"
            try:
                fd = os.open(index, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise ValueError("Expected a regular R package inventory")
                    data = stream.read((1 << 20) + 1)
                if len(data) <= 1 << 20:
                    self.software_libraries = tuple(
                        dict(name=row["name"], version=row["version"])
                        for row in json.loads(data)
                        if isinstance(row.get("name"), str) and isinstance(row.get("version"), str))
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                pass  # The live R inventory remains available through execute_r.
        inputs = [environment, loader, manifest_path, design_path]
        if manifest["format"] == "h5ad":
            inputs.append(self.root / "metadata.csv")
        self.inputs = {str(path.relative_to(self.root)): digest(path) for path in inputs}

    def _stop_scope(self):
        subprocess.run(["/usr/bin/systemctl", "--user", "stop", self.scope], capture_output=True, timeout=15)

    def _watch_cpu(self):
        group = subprocess.check_output(["/usr/bin/systemctl", "--user", "show", self.scope,
                                         "--property=ControlGroup", "--value"], text=True).strip()
        if not group.startswith("/") or not group.endswith("/" + self.scope):
            raise RuntimeError("Cannot confirm compute cgroup")
        stat = Path("/sys/fs/cgroup") / group.lstrip("/") / "cpu.stat"
        def used():
            return int(dict(line.split() for line in stat.read_text().splitlines())["usage_usec"])
        used()
        done = threading.Event()
        def watch():
            while not done.wait(0.2):
                try:
                    if used() < self.limits.cpu_seconds * 1_000_000:
                        continue
                except OSError:
                    pass
                self._stop_scope()
                return
        worker = threading.Thread(target=watch, daemon=True)
        worker.start()
        self.stack.callback(worker.join, 2)
        self.stack.callback(done.set)

    def read_documentation(self, package, topic, *, execution_id):
        source = Path(__file__).with_name("local_documentation.R").read_text(encoding="utf-8")
        code = f"local({{\npkg <- {json.dumps(package)}\ntopic <- {json.dumps(topic)}\n{source}\n}})"
        return self.execute(code, f"Read local R help for {package}::{topic}", [], execution_id=execution_id,
                            origin="controller")

    def execute(self, code, purpose, files, *, execution_id=None, origin="model", concise_errors=False):
        if self.mode == "trusted":
            raise ApprovalRequired("Free execution requires isolation or individual approval")
        if self.mode == "reviewed" and (self.approve is None or not self.approve(code, purpose, files)):
            raise ApprovalRequired("This R cell needs human approval")
        self.initialize_study()
        max_bytes = self.limits.file_mb << 20
        if len(files) > 64:
            raise ValueError("At most 64 explicit artifact paths are allowed")
        directory = os.open(self.exchange, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            candidates = scan_files(directory)
            before, issues = {}, []
            read_budget = FileReadBudget(max_bytes)
            for name in dict.fromkeys([*files, *sorted(candidates or {})]):
                try:
                    before[name] = fingerprint_file(directory, name, max_bytes, budget=read_budget)
                except (OSError, ValueError) as exc:
                    if name in files:
                        issues.append(f"{name}: Could not inspect before execution ({type(exc).__name__})")
            _, cell = self._cell(code, purpose, origin=origin, execution_id=execution_id, allow_code_error=True)
            current = scan_files(directory)
            discovered = []
            if candidates is None or current is None:
                issues.append("Automatic artifact discovery skipped because the directory scan was incomplete.")
            else:
                discovered = [name for name, stamp in sorted(current.items()) if stamp != candidates.get(name)]
            snapshots = []
            read_budget = FileReadBudget(max_bytes)
            for name in dict.fromkeys([*files, *discovered]):
                if name not in before and (name in files or name in (candidates or {})):
                    continue
                if name not in files and current[name][0] > read_budget.remaining:
                    issue = "Some automatic artifacts exceeded the per-cell file budget."
                    if issue not in issues:
                        issues.append(issue)
                    continue
                try:
                    item = archive_file(directory, name, self.root, max_bytes, before_sha256=before.get(name),
                                        budget=read_budget)
                except (OSError, ValueError) as exc:
                    if name in files:
                        issues.append(f"{name}: {str(exc)[:300]}")
                else:
                    snapshots.append(item)
        finally:
            os.close(directory)
        error = cell.metadata.get("error")
        text, observed_text, visible_output, images, output_index = self._capture_outputs(cell, concise_errors=concise_errors)
        for item in [*images, *snapshots]:
            media_type = mimetypes.guess_type(item["name"])[0] or "application/octet-stream"
            item.update(execution_id=cell.metadata["execution_id"], cell_id=cell.id,
                        media_type=media_type)
        if cell.metadata["status"] != "completed":
            cell.metadata["partial_files"] = [dict(item, partial=True) for item in snapshots]
            snapshots = []
        snapshots = [*images, *snapshots]
        partial_result = cell.metadata["status"] == "code_error" and visible_output
        output = observed_text if partial_result else text
        facts = dict(output=output[:self.output_chars], truncated=len(output) > self.output_chars, error=error, file_errors=issues,
                     files=[{k: v for k,v in a.items() if k != "path"} for a in snapshots])
        if output_index.pop("preview_filtered"):
            facts["output_filtered"] = True
        artifact = Path("artifacts") / (uuid4().hex + ".json")
        write_json(self.root / artifact, facts)
        visible_output = visible_output or bool(snapshots)
        if cell.metadata["status"] == "completed" and not visible_output:
            cell.metadata["status"] = "no_visible_output"
        cell.metadata.update(artifact=str(artifact), files=snapshots, **output_index)
        if partial_result:
            cell.metadata["partial_result"] = True
        self.notebook.save()
        return dict(**cell.metadata, cell_id=cell.id, visible_output=visible_output,
                    operation="execute_r", scope="R output before the recorded error" if partial_result else "recorded R output",
                    sha256=digest(self.root / artifact), inputs=self.inputs, facts=facts)

    def _capture_outputs(self, cell, *, concise_errors=False):
        outputs = cell.outputs
        parts, preview_parts, images = [], [], []
        before_error = True
        observed_parts = 0
        visible_output = False
        for out in outputs:
            if out["output_type"] == "error":
                before_error = False
            value = out.get("text") or out.get("data", {}).get("text/plain") or out.get("evalue")
            if out.get("output_type") == "error" and out.get("traceback"):
                value = "\n".join([out.get("evalue", ""), *out["traceback"]])
            if value:
                parts.append(str(value))
                preview_parts.append(concise_skill_error(out) if concise_errors and not before_error
                                     and out["output_type"] == "error" else strip_progress(str(value)))
            if before_error:
                observed_parts = len(preview_parts)
                if out.get("name") != "stderr" and value and preview_parts[-1].strip():
                    visible_output = True
            if not before_error:
                continue
            for mime, suffix, signature in (("image/png", ".png", PNG_SIGNATURE),
                                            ("image/jpeg", ".jpeg", JPEG_SIGNATURE)):
                picture = out.get("data", {}).get(mime)
                if not picture:
                    continue
                blob = base64.b64decode("".join(picture.split()), validate=True)
                if not blob.startswith(signature):
                    continue
                artifact_id = uuid4().hex
                name = f"plot-{artifact_id}{suffix}"
                path = self.root / "artifacts" / name
                with path.open("xb") as dest:
                    dest.write(blob)
                images.append(dict(artifact_id=artifact_id, name=name, path=str(path.relative_to(self.root)),
                                   sha256=digest(path), bytes=len(blob), inline=True))
                break  # Multiple MIME forms of the same displayed image.
        text = "\n".join(parts)
        transcript = Path("artifacts") / (uuid4().hex + ".txt")
        with (self.root / transcript).open("x", encoding="utf-8") as stream:
            stream.write(text)
        blocks = transcript.with_suffix(".outputs.json")
        write_json(self.root / blocks, outputs)
        preview = strip_progress("\n".join(part for part in preview_parts if part))
        output_index = dict(transcript=str(transcript), output_blocks=str(blocks),
                            transcript_sha256=digest(self.root / transcript),
                            output_blocks_sha256=digest(self.root / blocks),
                            preview_filtered=text != preview)
        return (preview,
                strip_progress("\n".join(part for part in preview_parts[:observed_parts] if part)),
                visible_output or bool(images), images, output_index)

    def observe(self, operation, purpose, *, execution_id=None):
        expression = self.operations[operation]
        self.initialize_study()
        artifact = Path("artifacts") / (uuid4().hex + ".json")
        # Only a locally generated filename and an allowlisted expression enter R code.
        source = (f'if (file.exists("{artifact.as_posix()}")) stop("Artifact already exists")\n'
                  f'jsonlite::write_json({expression}, "{artifact.as_posix()}", '
                  'auto_unbox = TRUE, null = "null", digits = NA)')
        _, cell = self._cell(source, purpose, origin="trusted_tool", execution_id=execution_id)
        output = self.root / artifact
        facts = json.loads(output.read_text())
        _, _, _, _, output_index = self._capture_outputs(cell)
        output_index.pop("preview_filtered")
        cell.metadata.update(artifact=str(artifact), **output_index)
        self.notebook.save()
        return dict(**cell.metadata, cell_id=cell.id, operation=operation, scope="observed cell metadata only",
                    inputs=self.inputs, sha256=digest(output), facts=facts)

