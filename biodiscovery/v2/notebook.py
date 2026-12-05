"""Incremental local record of a run and its R cells."""
from hashlib import sha256
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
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
        self.evidence = {}
        self.proposals = {}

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
        return cell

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
        if origin == "model" and purpose.strip():
            for preceding in reversed(self.book.cells):
                if preceding.metadata.get("kind") in {"model_markdown", "model_response"}:
                    break
                if preceding.cell_type == "code":
                    self.note(purpose, kind="analysis_purpose", execution_id=execution_id, attribution="model")
                    break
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
        if evidence_ids:
            links = [f"[{self.evidence[key]}](#evidence-{key})" for key in evidence_ids]
            markdown += "\n\n" + " · ".join(links)
        cell = self.note(markdown, kind="model_markdown", evidence_ids=evidence_ids)
        return dict(cell_id=cell.id, index=len(self.book.cells) - 1)

    def record_public_text(self, text, turn, block, stop_reason, *, phase, incomplete=False):
        if text.strip():
            self.note(text, kind="model_response", attribution="model", phase=phase,
                      model_turn=turn, response_block=block, stop_reason=stop_reason, incomplete=incomplete)

    def record_proposal(self, proposal_id, proposal, review_status, status, *, verified=None):
        refs = [key for key in proposal["evidence"] if key in self.evidence and (verified is None or key in verified)]
        parts = [f"**Model interpretation · {review_status} · {status}**", proposal["interpretation"],
                 "**Limitations**\n\n" + proposal["limitations"]]
        if refs:
            parts.append(" · ".join(f"[{self.evidence[key]}](#evidence-{key})" for key in refs))
        source = "\n\n".join(parts)
        if cell := self.proposals.get(proposal_id):
            cell.source = source
            cell.metadata.update(review_status=review_status, status=status, evidence_ids=refs)
            self.save()
        else:
            self.proposals[proposal_id] = self.note(source, kind="model_proposal", attribution="model",
                                                    proposal_id=proposal_id, review_status=review_status,
                                                    status=status, evidence_ids=refs)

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

    def evidence_marker(self, key):
        label = f"E{len(self.evidence) + 1:02d}"
        self.evidence[key] = label
        return f'<a id="evidence-{key}"></a>\n\n**{label}**'

    def record_result(self, cell, evidence_id):
        record = cell.metadata
        lines = []
        if evidence_id:
            record["evidence_id"] = evidence_id
            lines.append(self.evidence_marker(evidence_id))
            if record.get("partial_result"):
                lines.append("Evidence covers output produced before the R error.")
            if record["origin"] == "trusted_tool":
                lines.append(f"[Recorded result]({quote(record['artifact'])})")
        files = [item for item in record.get("files", []) if not item.get("inline")]
        image_types = {"image/png", "image/jpeg"}
        figures = [item for item in files if item["media_type"] in image_types]
        lines.extend(f"![Recorded figure {number}]({quote(item['path'])})"
                     for number, item in enumerate(figures, 1))
        links = []
        for item in files:
            if item["media_type"] not in image_types:
                name = escape(" ".join(item["name"].splitlines())).replace("[", "&#91;").replace("]", "&#93;")
                links.append(f"[{name}]({quote(item['path'])})")
        if links:
            lines.append(" · ".join(links))
        if partial := record.get("partial_files"):
            lines.append("**Partial files from an incomplete execution.**")
            for index, item in enumerate(partial, 1):
                label = f"Partial artifact {index}"
                link = f"[{label}]({quote(item['path'])})"
                lines.append("!" + link if item["media_type"] in image_types else link)
        if lines:
            self.note("\n\n".join(lines), kind="execution_sources", execution_id=record["execution_id"],
                      status=record["status"], evidence_id=evidence_id)

    def finish(self, report):
        manifest = self.manifest
        self.book.metadata.update(status=report["status"], reason=report["reason"])
        references = "[Run configuration](workflow.json) · [Design](design.json)"
        status = f"**Run status: {report['status']}**"
        for field, review_status in (
            ("accepted_proposal", "accepted"), ("unreviewed_proposal", "unreviewed"),
            ("pending_proposal", "pending"), ("returned_proposal", "returned for analysis"),
        ):
            if proposal := report.get(field):
                status += f" · Scientific review: {review_status}"
                pid = report["proposal_id"] or (report.get("last_review") or {}).get("proposal_id")
                self.record_proposal(pid, proposal, review_status, report["status"], verified=report["evidence"])
                break
        if report["status"] in {"FAILED", "HUMAN_REQUIRED", "BUDGET_EXHAUSTED"}:
            status += f"\n\n{report['reason']}"
        if summary := report.get("summary"):
            self.book.metadata["finalization_status"] = summary["status"]
            if summary["status"] == "completed":
                refs = [key for key in summary["evidence"] if key in self.evidence]
                links = " · ".join(f"[{self.evidence[key]}](#evidence-{key})" for key in refs)
                self.note(summary["text"] + ("\n\n" + links if links else ""), kind="budget_synthesis",
                          attribution="model", status=report["status"], review_status="unreviewed",
                          evidence_ids=refs)
            else:
                status += "\n\nBudget synthesis incomplete. Recorded results are retained."
        replay = ""
        if self.executions:
            bindings = " Also set `BDA_METADATA` to the recorded metadata CSV." if manifest["format"] == "h5ad" else ""
            replay = (
                f"\n\nFor replay, use a fresh `{manifest['kernel']}` session with the recorded R environment "
                "in a new working directory. Set `BDA_DATASET` to the read-only input and `BDA_DESIGN` to "
                f"the saved design JSON before starting R.{bindings} Input SHA-256: `{manifest['sha256']}`. "
                "Run the cells in recorded order. An R error can leave partial state. "
                "Review the code and save replay results separately."
            )
        self.note(f"{status}\n\n{references}{replay}",
                  kind="run_end", status=report["status"])
