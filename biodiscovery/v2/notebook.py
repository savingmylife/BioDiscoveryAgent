"""Incremental local record of a run and its R cells."""
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import nbformat

from .report import evidence_labels, execution_anchor, figure_markdown, narrative_label, png_figures, synthesis_markdown


def analysis_heading(record, goal):
    number = record["execution_number"]
    label = (narrative_label(goal, "Setup", "初始化") if record["origin"] == "initialization"
             else narrative_label(goal, "Analysis", "分析"))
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
        self.goal = ""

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
        self.goal = manifest["goal"]

        def label(english, chinese):
            return narrative_label(self.goal, english, chinese)

        self.book.metadata.update(run_id=manifest["run_id"], status="INITIALIZING", r_seed=manifest["r_seed"])
        general = manifest["execution"] != "trusted"
        self.note(
            f"# {label('Research notebook', '科研笔记')}\n\n## {label('Research objective', '研究目标')}\n\n{self.goal}\n\n"
            f"**{label('Background', '背景')}**  {manifest['background']}\n\n"
            f"**{label('Constraints', '约束')}**  {manifest['constraints']}\n\n"
            f"**INITIALIZING** · {manifest['execution']} · {manifest['kernel']}\n\n"
            f"{label('Run configuration and declared design', '运行配置与声明的实验设计')} · "
            f"[{label('Configuration', '配置')}](workflow.json) · [{label('Design', '实验设计')}](design.json)\n\n"
            f"## {label('Replaying the recorded R cells', '重放已记录的 R 单元')}\n\n"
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
            + f"## {label('Analysis record', '分析记录')}",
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
            analysis_heading(cell.metadata, self.goal), metadata=dict(kind="analysis_purpose", execution_id=execution_id),
        ))
        self.book.cells.append(cell)
        self.executions[execution_id] = cell
        self.previous = execution_id
        self.save()
        return cell, len(self.book.cells) - 1, script

    def finish(self, report):
        self.goal = report["goal"]

        def label(english, chinese):
            return narrative_label(self.goal, english, chinese)

        self.book.metadata.update(status=report["status"], reason=report["reason"])
        labels = evidence_labels(report)
        references = {key: f"[{name}](#evidence-{name.lower()})" for key, name in labels.items()}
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
            if kind == "run_start":
                heading = f"## {label('Analysis record', '分析记录')}"
                cell.source = cell.source.removesuffix("## Analysis record").rstrip()
                if not cell.source.endswith(heading):
                    cell.source += "\n\n" + heading
            if cell.cell_type == "code" and "execution_id" in cell.metadata:
                execution_id = cell.metadata["execution_id"]
                self.executions[execution_id] = cell
                heading = headings.get(execution_id)
                if heading is None:
                    heading = nbformat.v4.new_markdown_cell(
                        metadata=dict(kind="analysis_purpose", execution_id=execution_id),
                    )
                heading.source = analysis_heading(cell.metadata, self.goal)
                cells.append(heading)
            if kind in {"model_research_note", "model_question", "model_proposal", "model_review", "literature"}:
                first, separator, rest = cell.source.partition("\n")
                if first.startswith("**"):
                    heading, _, inline = first[2:].partition("**")
                    titles = {
                        "model_question": "研究问题",
                        "model_proposal": "模型解读",
                        "model_review": "模型评审",
                        "literature": "文献检索",
                    }
                    if kind == "model_research_note":
                        note_type = cell.metadata.get("note_type", "")
                        heading = label(heading, f"科研笔记 · {note_type}")
                    elif kind in titles:
                        heading = label(heading, titles[kind])
                    cell.source = f"### {heading}" + (f"\n\n{inline.strip()}" if inline.strip() else "") + separator + rest
                for key, link in references.items():
                    cell.source = cell.source.replace(key, link)
            cells.append(cell)
            if cell.cell_type == "code":
                figures = [item for item in png_figures(cell.metadata)
                           if not item.get("inline") and item["name"] != f"plot-{item['artifact_id']}.png"]
                if figures:
                    source = "\n\n".join([f"#### {label('Archived figures', '归档图表')}", *(
                        figure_markdown(item, f"{label('Archived figure', '归档图')} {number}")
                        for number, item in enumerate(figures, 1)
                    )])
                    cells.append(nbformat.v4.new_markdown_cell(source, metadata=dict(
                        kind="archived_figures", execution_id=cell.metadata["execution_id"],
                    )))
        self.book.cells = cells
        self.note(synthesis_markdown(report), kind="run_end", status=report["status"])
