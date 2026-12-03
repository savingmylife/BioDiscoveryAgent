"""Execute the two versioned metadata operations in one trusted R session."""
import hashlib
import json
import tempfile
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import nbformat
from nbclient import NotebookClient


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


class MetadataRuntime:
    operations = {"inspect_design": "inspect_design()", "compare_yield": "compare_yield()"}

    def __init__(self, workspace, kernel):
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
            self.client.execute_cell(cell, len(self.book.cells) - 1)
        finally:
            # Include interrupted/error cells, and publish complete notebooks atomically.
            target = self.root / "research.ipynb"
            tmp = target.with_suffix(".tmp")
            nbformat.write(self.book, tmp)
            tmp.replace(target)
        return script

    def _start(self):
        self.client = NotebookClient(self.book, kernel_name=self.kernel, startup_timeout=30,
                                     timeout=30, allow_errors=False, store_widget_state=False,
                                     shutdown_kernel="immediate")
        manager = self.client.create_kernel_manager()
        manager.autorestart = False
        spec = manager.kernel_spec
        if spec.language.lower() != "r" or not Path(spec.argv[0]).is_absolute() or spec.env:
            raise ValueError("Select an R kernelspec with an absolute executable and no env overrides")
        # Linux process limits for trusted scripts. The model has no code or shell tool.
        spec.argv = ["/usr/bin/prlimit", "--as=2147483648", "--cpu=90", "--fsize=67108864", "--", *spec.argv]
        private = self.stack.enter_context(tempfile.TemporaryDirectory(dir=self.root))
        env = dict(PATH="/usr/bin:/bin", HOME=private, TMPDIR=private, LANG="C.UTF-8",
                   R_ENVIRON_USER="/dev/null", R_PROFILE_USER="/dev/null",
                   OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        self.stack.enter_context(self.client.setup_kernel(cwd=str(self.root), env=env))
        self._cell('set.seed(1L)\nprint(sessionInfo())\nprint(.libPaths())\n'
                   'print(packageVersion("IRkernel"))\nprint(R.home("bin"))', "environment")
        manifest = json.loads((self.root / "workflow.json").read_text())
        if digest(Path(manifest["dataset"])) != manifest["sha256"]:
            raise ValueError("Input fingerprint changed")
        if manifest["format"] == "h5ad":
            export_h5ad_metadata(manifest["dataset"], self.root, manifest["design"])
        loader = self._cell(Path(__file__).with_name("metadata.R").read_text(), "load cell metadata")
        self.inputs = {str(loader.relative_to(self.root)): digest(loader),
                       "workflow.json": digest(self.root / "workflow.json")}
        if manifest["format"] == "h5ad":
            self.inputs["metadata.csv"] = digest(self.root / "metadata.csv")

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
