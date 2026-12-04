"""Incremental local record of a run and its R cells."""
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import nbformat

from .report import displayed_proposal, evidence_labels, execution_anchor, figure_markdown, png_figures


def analysis_heading(record):
    number = record["execution_number"]
    label = "Setup" if record["origin"] == "initialization" else "Analysis"
    return (f'<a id="{execution_anchor(record)}"></a>\n\n'
            f"### {label} R{number:03d}\n\n{record['purpose']}")


def long_output(outputs):
    characters = lines = 0
    for output in outputs:
        text = output.get("text") or output.get("data", {}).get("text/plain", "")
        if output.get("output_type") == "error":
            text = "\n".join(output.get("traceback", []))
        characters += len(text)
        lines += text.count("\n") + bool(text)
    return characters > 4000 or lines > 40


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
        for cell in self.executions.values():
            if long_output(cell.outputs):
                cell.metadata["collapsed"] = True
                cell.metadata.setdefault("jupyter", {})["outputs_hidden"] = True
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
            f"# Research notebook\n\n## Research objective\n\n{manifest['goal']}\n\n"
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
            "interrupted cells and randomness may affect replay. Save any replay separately.\n\n"
            "## Analysis record",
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
        self.book.cells.append(nbformat.v4.new_markdown_cell(
            analysis_heading(cell.metadata), metadata=dict(kind="analysis_purpose", execution_id=execution_id),
        ))
        self.book.cells.append(cell)
        self.executions[execution_id] = cell
        self.previous = execution_id
        self.save()
        return cell, len(self.book.cells) - 1, script

    def finish(self, report, cleanup_error=None):
        self.book.metadata.update(status=report["status"], reason=report["reason"])
        labels = evidence_labels(report)
        references = {key: f"[{label}](report.md#evidence-{label.lower()})" for key, label in labels.items()}
        references.update({key: f"Q{index:02d}" for index, key in enumerate(report["questions"], 1)})
        note_keys = dict.fromkeys(cell.metadata["record_id"] for cell in self.book.cells
                                 if cell.metadata.get("kind") == "model_research_note")
        references.update({key: f"Note {index:02d}" for index, key in enumerate(note_keys, 1)})
        headings = {cell.metadata["execution_id"]: cell for cell in self.book.cells
                    if cell.metadata.get("kind") == "analysis_purpose"}
        cells = []
        for cell in self.book.cells:
            kind = cell.metadata.get("kind")
            if kind in {"analysis_purpose", "archived_figures", "run_end"}:
                continue
            if kind == "run_start" and not cell.source.endswith("## Analysis record"):
                cell.source += "\n\n## Analysis record"
            if cell.cell_type == "code" and "execution_id" in cell.metadata:
                execution_id = cell.metadata["execution_id"]
                self.executions[execution_id] = cell
                heading = headings.get(execution_id)
                if heading is None:
                    heading = nbformat.v4.new_markdown_cell(
                        metadata=dict(kind="analysis_purpose", execution_id=execution_id),
                    )
                heading.source = analysis_heading(cell.metadata)
                cells.append(heading)
            if kind in {"model_research_note", "model_question", "model_proposal", "model_review", "literature"}:
                first, separator, rest = cell.source.partition("\n")
                if first.startswith("**"):
                    heading, _, inline = first[2:].partition("**")
                    cell.source = f"### {heading}" + (f"\n\n{inline.strip()}" if inline.strip() else "") + separator + rest
                for key, link in references.items():
                    cell.source = cell.source.replace(key, link)
            cells.append(cell)
            if cell.cell_type == "code":
                figures = [item for item in png_figures(cell.metadata)
                           if not item.get("inline") and item["name"] != f"plot-{item['artifact_id']}.png"]
                if figures:
                    source = "\n\n".join(["#### Archived figures", *(
                        figure_markdown(item, f"Archived figure {number}")
                        for number, item in enumerate(figures, 1)
                    )])
                    cells.append(nbformat.v4.new_markdown_cell(source, metadata=dict(
                        kind="archived_figures", execution_id=cell.metadata["execution_id"],
                    )))
        self.book.cells = cells
        lines = ["## Run outcome", f"**{report['status']}**  {report['reason']}"]
        if cleanup_error:
            lines.append(cleanup_error)
        title, proposal = displayed_proposal(report)
        if proposal:
            lines.append(f"[{title} and limitations](report.md#model-interpretation)")
        if labels:
            lines.append("[Evidence index](report.md#evidence-index)")
        lines.append("[Research report](report.md)")
        self.note("\n\n".join(lines), kind="run_end", status=report["status"])
