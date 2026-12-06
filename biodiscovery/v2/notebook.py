"""Incremental local record of a run and its R cells."""
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import nbformat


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

    def start(self, manifest):
        self.manifest = manifest
        self.book.metadata.update(run_id=manifest["run_id"], status="INITIALIZING", r_seed=manifest["r_seed"])
        self.save()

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
        self.book.cells.append(cell)
        self.executions[execution_id] = cell
        self.previous = execution_id
        self.save()
        return cell, len(self.book.cells) - 1, script

    def write_markdown(self, markdown, evidence_ids):
        if not markdown.strip():
            raise ValueError("Markdown must contain text")
        cell = nbformat.v4.new_markdown_cell(markdown, metadata=dict(
            kind="model_markdown", attribution="model", evidence_ids=evidence_ids))
        self.book.cells.append(cell)
        self.save()
        return dict(cell_id=cell.id, index=len(self.book.cells) - 1)

    def record_proposal(self, proposal_id, proposal, review_status, status, *, verified=None):
        refs = [key for key in proposal["evidence"] if verified is None or key in verified]
        self.book.metadata.setdefault("proposals", {})[proposal_id] = dict(
            review_status=review_status, status=status, evidence_ids=refs)
        self.save()

    def record_literature(self, evidence_id, artifact):
        self.book.metadata.setdefault("literature_evidence", {})[evidence_id] = artifact
        self.save()

    def read_notebook(self, *, offset, limit, cell_id=None, source_budget):
        def describe(cell, index, source_offset, source_length):
            meta = cell.metadata
            end = source_offset + source_length
            entry = dict(index=index, cell_id=cell.id, cell_type=cell.cell_type,
                         source=cell.source[source_offset:end], source_truncated=end < len(cell.source))
            for key in ("kind", "origin", "execution_id", "status", "evidence_id", "evidence_ids",
                        "partial_result", "review_status"):
                if key in meta:
                    entry[key] = meta[key]
            if cell.cell_type == "code":
                entry["has_output"] = bool(cell.outputs)
            return entry

        cells = self.book.cells
        if cell_id is not None:
            for index, cell in enumerate(cells):
                if cell.id == cell_id:
                    length = min(limit, source_budget)
                    entry = describe(cell, index, offset, length)
                    return dict(cell=entry, offset=offset, offset_unit="characters",
                                next_offset=offset + length if entry["source_truncated"] else None)
            raise ValueError("Unknown notebook cell ID")
        count = min(limit, 25)
        excerpt = min(360, source_budget // count)
        end = offset + count
        return dict(cells=[describe(cell, index, 0, excerpt)
                           for index, cell in enumerate(cells[offset:end], offset)],
                    offset=offset, offset_unit="cells", total_cells=len(cells),
                    next_offset=end if end < len(cells) else None)

    def record_result(self, cell, evidence_id):
        record = cell.metadata
        if evidence_id:
            record["evidence_id"] = evidence_id
        for item in [*record.get("files", []), *record.get("partial_files", [])]:
            media = item["media_type"]
            if item.get("inline") or media not in {"image/png", "image/jpeg"}:
                continue
            try:
                with (self.root / item["path"]).open("rb") as stream:
                    blob = stream.read(item["bytes"] + 1)
            except OSError:
                continue
            if len(blob) == item["bytes"] and sha256(blob).hexdigest() == item["sha256"]:
                cell.outputs.append(nbformat.v4.new_output(
                    "display_data", data={media: b64encode(blob).decode("ascii")},
                    metadata=dict(artifact_id=item["artifact_id"], partial=item.get("partial", False))))
        self.save()

    def finish(self, report):
        manifest = self.manifest
        metadata = self.book.metadata
        metadata.update(status=report["status"], reason=report["reason"], reference_ids=report["reference_ids"])
        for field, review_status in (
            ("accepted_proposal", "accepted"), ("unreviewed_proposal", "unreviewed"),
            ("pending_proposal", "pending"), ("returned_proposal", "returned for analysis"),
        ):
            if proposal := report.get(field):
                metadata["scientific_review"] = review_status
                pid = report["proposal_id"] or (report.get("last_review") or {}).get("proposal_id")
                self.record_proposal(pid, proposal, review_status, report["status"], verified=report["evidence"])
                break
        if summary := report.get("summary"):
            metadata["finalization_status"] = summary["status"]
        if self.executions:
            bindings = dict(BDA_DATASET=manifest["dataset"], BDA_DESIGN="design.json")
            if manifest["format"] == "h5ad":
                bindings["BDA_METADATA"] = "metadata.csv"
            metadata["replay"] = dict(kernel=manifest["kernel"], bindings=bindings,
                                      dataset_sha256=manifest["sha256"], configuration="workflow.json")
        self.save()
