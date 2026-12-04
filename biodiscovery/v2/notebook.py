"""Incremental local record of a run and its R cells."""
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import nbformat


class ResearchNotebook:
    def __init__(self, root, kernel):
        self.root = root
        self.path = root / "research.ipynb"
        self.book = nbformat.v4.new_notebook(metadata={
            "kernelspec": {"name": kernel, "display_name": kernel, "language": "R"},
        })
        self.executions = {}
        self.previous = None

    def save(self):
        with NamedTemporaryFile(dir=self.root, suffix=".ipynb.tmp", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            nbformat.write(self.book, temporary)
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def note(self, source, *, cell_id=None, **metadata):
        cell = nbformat.v4.new_markdown_cell(source, metadata=metadata)
        if cell_id is not None:
            cell.id = cell_id
        self.book.cells.append(cell)
        self.save()

    def start(self, manifest):
        self.book.metadata.update(run_id=manifest["run_id"], status="INITIALIZING", r_seed=manifest["r_seed"])
        general = manifest["execution"] != "trusted"
        self.note(
            f"# Research run\n\n{manifest['goal']}\n\n"
            f"**Background**  {manifest['background']}\n\n"
            f"**Constraints**  {manifest['constraints']}\n\n"
            f"**INITIALIZING** · {manifest['execution']} · {manifest['kernel']}\n\n"
            "See [run configuration](workflow.json) for execution limits and "
            "[local design](design.json) for the complete user declarations.\n\n"
            "## Replaying the recorded R cells\n\n"
            f"Select the `{manifest['kernel']}` kernelspec with the recorded R and package versions. "
            "Start a fresh session in a new working directory, using isolation or reviewing the code. "
            "Before starting the kernel, set `BDA_DESIGN` to the saved design JSON and "
            "`BDA_DATASET` to an absolute read-only input path. Check its SHA-256 against "
            f"`{manifest['sha256']}`.\n\n"
            + ("For H5AD metadata replay, also set `BDA_METADATA` to the saved metadata.csv.\n\n"
               if manifest["format"] == "h5ad" else "")
            + ("The loader binds `obj` and `design` in the session.\n\n" if general else "")
            + "Follow the recorded execution order. Errors may leave partial state. External resources, "
            "interrupted cells and randomness may affect replay. Save any replay separately.",
            kind="run_start",
        )

    def begin_cell(self, source, purpose, origin, execution_id, question_id):
        execution_id = execution_id or uuid4().hex
        number = len(self.executions) + 1
        script = self.root / "executions" / f"{number:03d}.R"
        with script.open("x", encoding="utf-8") as stream:
            stream.write(source)
        cell = nbformat.v4.new_code_cell(source, metadata=dict(
            execution_id=execution_id, execution_number=number, previous_execution_id=self.previous,
            script=str(script.relative_to(self.root)), purpose=purpose, origin=origin,
            script_sha256=sha256(source.encode("utf-8")).hexdigest(), question_id=question_id,
            status="executing",
        ))
        if origin in {"model", "trusted_tool"}:
            self.book.cells.append(nbformat.v4.new_markdown_cell(
                f"**Analysis purpose supplied by the model**\n\n{purpose}",
                metadata=dict(kind="analysis_purpose", execution_id=execution_id),
            ))
        self.book.cells.append(cell)
        self.executions[execution_id] = cell
        self.previous = execution_id
        self.save()
        return cell, len(self.book.cells) - 1, script

    def finish(self, report, cleanup_error=None):
        self.book.metadata.update(status=report["status"], reason=report["reason"])
        lines = ["## Run outcome", f"**{report['status']}**  {report['reason']}"]
        if cleanup_error:
            lines.append(cleanup_error)
        if proposal := report["accepted_proposal"]:
            lines.extend([proposal["interpretation"], f"**Limitations**  {proposal['limitations']}"])
        if report["evidence"]:
            lines.append("Recorded evidence  " + ", ".join(report["evidence"]))
        lines.append("[Research report](report.md)")
        self.note("\n\n".join(lines), kind="run_end", status=report["status"])
