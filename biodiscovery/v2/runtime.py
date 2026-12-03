"""Persistent IRkernel with notebook capture and controller-owned evidence."""
import hashlib
import json
import os
import base64
import subprocess
import threading
import tempfile
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import nbformat
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError
from .isolation import Limits, isolated_command
from .artifacts import archive_file


class ApprovalRequired(Exception):
    pass


class BoundedClient(NotebookClient):
    def process_message(self, msg, cell, cell_index):
        if msg["msg_type"] in {"display_data", "execute_result", "stream", "error", "update_display_data", "comm_msg", "comm_open"}:
            self.output_size += len(json.dumps(msg["content"])) + sum(len(b) for b in msg.get("buffers", []))
            if self.output_size > 2 << 20:
                raise RuntimeError("Kernel output budget exceeded")
        return super().process_message(msg, cell, cell_index)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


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

    def __init__(self, workspace, kernel, *, limits=None, mode="trusted", approve=None):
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
        self.book = nbformat.v4.new_notebook(metadata={
            "kernelspec": {"name": kernel, "display_name": kernel, "language": "R"}
        })

    def close(self):
        self.stack.close()

    def _cell(self, source, label):
        cell = nbformat.v4.new_code_cell(source, metadata={"purpose": label})
        self.book.cells.append(cell)
        script = self.root / "executions" / f"{len(self.book.cells):03d}.R"
        with script.open("x") as stream:
            stream.write(source + "\n")
        try:
            self.client.output_size = 0
            self.client.execute_cell(cell, len(self.book.cells) - 1)
        finally:
            # Include interrupted/error cells, and publish complete notebooks atomically.
            target = self.root / "research.ipynb"
            tmp = target.with_suffix(".tmp")
            nbformat.write(self.book, tmp)
            tmp.replace(target)
        return script

    def _start(self):
        limits = self.limits
        self.client = BoundedClient(self.book, kernel_name=self.kernel, startup_timeout=30,
                                    timeout=limits.timeout, allow_errors=False, store_widget_state=False,
                                    shutdown_kernel="immediate")
        manager = self.client.create_kernel_manager()
        manager.autorestart = False
        spec = manager.kernel_spec
        if spec.language.lower() != "r" or not Path(spec.argv[0]).is_absolute() or spec.env or "kernel_provisioner" in spec.metadata:
            raise ValueError("Select a local R kernelspec with an absolute executable")
        manifest = json.loads((self.root / "workflow.json").read_text())
        dataset = Path(manifest["dataset"])
        if digest(dataset) != manifest["sha256"]:
            raise ValueError("Input fingerprint changed")
        private = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        env = dict(PATH="/usr/bin:/bin", HOME=str(private), TMPDIR=str(private), LANG="C.UTF-8",
                   R_ENVIRON_USER="/dev/null", R_PROFILE_USER="/dev/null",
                   OPENBLAS_NUM_THREADS=str(limits.threads), OMP_NUM_THREADS=str(limits.threads),
                   MKL_NUM_THREADS=str(limits.threads))
        cwd = self.root
        setup = None
        if self.mode in {"isolated", "reviewed"}:
            if manifest["format"] != "rds":
                raise ValueError("Use a Seurat RDS for general R execution")
            design_path = private / "design.json"
            keys = ("unit_field", "group_field", "reference", "target", "batch_field", "paired",
                    "independent_units", "cell_type_field")
            write_json(design_path, {k: manifest["design"][k] for k in keys if k in manifest["design"]})
            self.exchange = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/dev/shm")))
            cwd = self.exchange
            data_path = str(dataset)
            if self.mode == "isolated":
                ipc = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir="/dev/shm")))
                manager.transport, manager.ip, manager.cache_ports = "ipc", str(ipc / "k"), False
                manager.connection_file = str(private / "connection.json")
                self.scope = "bda-" + uuid4().hex + ".scope"
                try:
                    spec.argv = isolated_command(spec, limits, ipc, self.exchange, dataset, design_path,
                                                 manager.connection_file, self.scope)
                except (OSError, ValueError, RuntimeError) as exc:
                    raise ApprovalRequired("Isolated launch unavailable. Select a working isolation backend "
                                           "or rerun with --mode reviewed for per-cell approval.") from exc
                bus = {k: os.environ[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
                env.update(bus)
                self.stack.callback(self._stop_scope)
                data_path, design_path = "/input/study.rds", "/input/design.json"
            else:
                spec.argv = limits.prlimit() + spec.argv
            setup = ('suppressPackageStartupMessages(library(SeuratObject))\n' +
                     'obj <- readRDS(' + json.dumps(data_path) + ')\nstopifnot(inherits(obj, "Seurat"))\n' +
                     'design <- jsonlite::fromJSON(' + json.dumps(str(design_path)) + ', simplifyVector = FALSE)')
        else:
            spec.argv = limits.prlimit() + spec.argv
        try:
            self.stack.enter_context(self.client.setup_kernel(cwd=str(cwd), env=env))
            if self.scope:
                self._watch_cpu()
        except Exception as exc:
            if self.mode == "isolated":
                raise ApprovalRequired(f"Isolated kernel startup failed ({type(exc).__name__}). "
                                       "Check the kernelspec and resource scope, or choose --mode reviewed.") from exc
            raise
        self._cell('set.seed(1L)\nprint(sessionInfo())\nprint(.libPaths())\n'
                   'print(packageVersion("IRkernel"))\nprint(R.home("bin"))', "environment")
        if manifest["format"] == "h5ad":
            export_h5ad_metadata(manifest["dataset"], self.root, manifest["design"])
        loader = self._cell(setup or Path(__file__).with_name("metadata.R").read_text(), "load study")
        self.inputs = {str(loader.relative_to(self.root)): digest(loader),
                       "executions/001.R": digest(self.root / "executions/001.R"),
                       "workflow.json": digest(self.root / "workflow.json")}
        if manifest["format"] == "h5ad":
            self.inputs["metadata.csv"] = digest(self.root / "metadata.csv")

    def initialize_study(self):
        """Load the input and obtain the observation from the very kernel used for later cells."""
        self._start()
        script = self._cell(Path(__file__).with_name("initial_observation.R").read_text(),
                            "Initial Observation")
        stdout = "".join(out.text for out in self.book.cells[-1].outputs
                         if out.output_type == "stream" and out.name == "stdout")
        observation = json.loads(stdout)
        artifact = self.root / "initial-observation.json"
        write_json(artifact, observation)
        self.inputs.update({artifact.name: digest(artifact), str(script.relative_to(self.root)): digest(script)})
        return observation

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

    def execute(self, code, purpose, files):
        if self.mode == "trusted":
            raise ApprovalRequired("Free execution requires isolation or individual approval")
        if self.mode == "reviewed" and (self.approve is None or not self.approve(code, purpose, files)):
            raise ApprovalRequired("This R cell needs human approval")
        if self.client is None:
            self._start()
        error = None
        try:
            script = self._cell(code, purpose)
        except CellExecutionError as exc:
            error = str(exc.evalue)[:1500]
            script = self.root / "executions" / f"{len(self.book.cells):03d}.R"
        outputs = self.book.cells[-1].outputs
        parts, images = [], []
        for out in outputs:
            value = out.get("text") or out.get("data", {}).get("text/plain") or out.get("evalue")
            if out.get("output_type") == "error" and out.get("traceback"):
                value = "\n".join([out.get("evalue", ""), *out["traceback"]])
            if value:
                parts.append(str(value))
            if "image/png" in out.get("data", {}):
                blob = base64.b64decode("".join(out.data["image/png"].split()), validate=True)
                name = f"plot-{uuid4().hex}.png"
                path = self.root / "artifacts" / name
                with path.open("xb") as dest:
                    dest.write(blob)
                images.append(dict(name=name, path=str(path.relative_to(self.root)), sha256=digest(path), bytes=len(blob)))
        snapshots = list(images)
        issues = []
        for name in files if error is None else ():
            try:
                snapshots.append(archive_file(self.exchange, name, self.root, self.limits.file_mb << 20))
            except (ValueError, OSError) as exc:
                issues.append(f"{name}: {type(exc).__name__}")
        text = "\n".join(parts)
        transcript = Path("artifacts") / (uuid4().hex + ".txt")
        with (self.root / transcript).open("x", encoding="utf-8") as stream:
            stream.write(text)
        blocks = transcript.with_suffix(".outputs.json")
        write_json(self.root / blocks, outputs)
        facts = dict(output=text[:6000], truncated=len(text)>6000, error=error, file_errors=issues,
                     files=[{k: v for k,v in a.items() if k != "path"} for a in snapshots])
        artifact = Path("artifacts") / (uuid4().hex + ".json")
        write_json(self.root / artifact, facts)
        return dict(operation="execute_r", scope="recorded R output", purpose=purpose,
                    artifact=str(artifact), sha256=digest(self.root / artifact), inputs=self.inputs,
                    script=str(script.relative_to(self.root)), script_sha256=digest(script), facts=facts,
                    files=snapshots, transcript=str(transcript), transcript_sha256=digest(self.root / transcript),
                    output_blocks=str(blocks), output_blocks_sha256=digest(self.root / blocks))

    def observe(self, operation, purpose):
        expression = self.operations[operation]
        if self.client is None:
            self._start()
        artifact = Path("artifacts") / (uuid4().hex + ".json")
        # Only a locally generated filename and an allowlisted expression enter R code.
        source = (f'if (file.exists("{artifact.as_posix()}")) stop("Artifact already exists")\n'
                  f'jsonlite::write_json({expression}, "{artifact.as_posix()}", '
                  'auto_unbox = TRUE, null = "null", digits = NA)')
        script = self._cell(source, purpose)
        output = self.root / artifact
        facts = json.loads(output.read_text())
        return dict(operation=operation, scope="observed cell metadata only", purpose=purpose, inputs=self.inputs,
                    artifact=str(artifact), sha256=digest(output), script=str(script.relative_to(self.root)),
                    script_sha256=digest(script), facts=facts)


# Stable import for existing metadata benchmarks and integrations.
MetadataRuntime = RRuntime
