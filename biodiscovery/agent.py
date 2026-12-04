"""Run the V2 research loop in a fresh local workspace."""
import argparse
import json
import platform
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langsmith import tracing_context

from .memory import Memory
from .v2.model import ConfiguredModel, model_limits
from .v2.isolation import Limits
from .v2.notebook import ResearchNotebook
from .v2.runtime import ApprovalRequired, RRuntime, StartupError, digest, execution_status, write_json
from .v2.skills import Skills
from .v2.workflow import IntegrityError, compile_graph, context_limits, record_cell_id, verify


def run_study(dataset, output, goal, design, model, *, kernel="ir", budget=24, skills=None,
              mode="trusted", limits=None, approve=None, literature=False, background="", constraints=""):
    dataset, output = Path(dataset).resolve(strict=True), Path(output).absolute()
    fmt = dataset.suffix.lower().lstrip(".")
    if fmt not in ("rds", "h5ad") or not dataset.is_file() or not isinstance(goal, str) or not goal.strip():
        raise ValueError("Provide a research direction and a local .rds or .h5ad file")
    if not isinstance(design, dict) or type(budget) is not int or budget < 1:
        raise ValueError("Expected a design object and a positive model request budget")
    if json.loads(json.dumps(design, allow_nan=False)) != design:
        raise ValueError("Design must contain JSON objects, arrays and scalar values")
    for key in ("unit_field", "group_field", "batch_field", "reference", "target"):
        if key in design and (not isinstance(design[key], str) or not design[key].strip()):
            raise ValueError(f"Invalid design field {key}")
    if mode not in {"isolated", "reviewed", "trusted"} or (mode != "trusted" and fmt != "rds"):
        raise ValueError("General R execution requires a Seurat RDS and a valid execution mode")
    if not all(isinstance(value, str) for value in (background, constraints)):
        raise ValueError("Background and constraints must be strings")
    limits = limits or Limits()
    skills = skills or Skills()
    manifest = dict(workflow="biodiscovery-v2-research-3", run_id=uuid4().hex, dataset=str(dataset),
                    sha256=digest(dataset), format=fmt, goal=goal, design=design, kernel=kernel,
                    model=model.name, budget=budget, model_limits=model_limits(), context_limits=context_limits(), execution=mode, limits=asdict(limits), r_seed=1,
                    background=background, constraints=constraints, literature=literature,
                    python=platform.python_version(), packages={p: version(p) for p in (
                        "langgraph", "langgraph-checkpoint-sqlite", "nbclient", "jupyter-client",
                        "nbformat", "anndata", "anthropic")})
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    notebook = ResearchNotebook(output, kernel)
    notebook.start(manifest)
    initial = dict(stage="research", calls=0, usage=[], questions=[], evidence=[], loaded={})
    state = initial.copy()
    config = dict(configurable={"thread_id": manifest["run_id"]}, recursion_limit=2 * budget + 4)
    runtime = memory = None
    cleanup_error = None
    phase = "Set up the run"
    try:
        write_json(output / "workflow.json", manifest)
        write_json(output / "design.json", design)
        for name in ("executions", "artifacts"):
            (output / name).mkdir()
        memory = Memory(output / "memory.sqlite", manifest["sha256"], manifest["run_id"])
        runtime = RRuntime(output, kernel, mode=mode, limits=limits, approve=approve, notebook=notebook)
        if mode != "trusted":
            phase = "Initialize the R session"
            runtime.initialize_study()
        phase = "Run the research graph"
        notebook.book.metadata["status"] = "RUNNING"
        notebook.note("**RUNNING**", kind="run_running")
        with SqliteSaver.from_conn_string(str(output / "graph.sqlite")) as saver, tracing_context(enabled=False):
            graph = compile_graph(manifest, output, model, runtime, skills, memory, saver)
            try:
                state = graph.invoke(initial, config)
            except (Exception, KeyboardInterrupt):
                # Recover committed scheduling state for the report only.
                try:
                    state.update(graph.get_state(config).values)
                except Exception:
                    pass
                raise
    except ApprovalRequired as error:
        state.update(status="HUMAN_REQUIRED", reason=str(error), stop_phase=phase, error_type=type(error).__name__)
    except (Exception, KeyboardInterrupt) as error:
        status = "HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED"
        detail = str(error)[:500] if isinstance(error, (ValueError, OSError)) else execution_status(error)
        state.update(status=status, reason=f"{phase} stopped ({type(error).__name__}) · {detail}",
                     stop_phase=phase, error_type=type(error).__name__)
    finally:
        if runtime is not None:
            try:
                runtime.close()
            except (Exception, KeyboardInterrupt) as error:
                cleanup_error = f"R session cleanup did not finish ({type(error).__name__})."
                if state["status"] in {"COMPLETED", "PARTIAL", "INSUFFICIENT_DATA", "BUDGET_EXHAUSTED"}:
                    state.update(status="FAILED", reason=cleanup_error)

    try:
        evidence = {}
        for key in state.get("evidence", []):
            try:
                evidence[key] = verify(memory, output, key)
            except (IntegrityError, OSError, ValueError, KeyError):
                state.update(status="FAILED", reason="Evidence integrity check failed")
        questions = {}
        for key in state.get("questions", []):
            try:
                questions[key] = memory.read_memory(key)["content"]
            except (KeyError, ValueError, OSError):
                state.update(status="FAILED", reason="Research question record could not be read")
        accepted = state.get("review", {}).get("decision") == "accept" and state["status"] in {
            "COMPLETED", "PARTIAL", "INSUFFICIENT_DATA"}
        proposal = state.get("proposal") or None
        unreviewed = proposal if proposal and not proposal.get("request_review") and state["status"] in {
            "COMPLETED", "PARTIAL", "INSUFFICIENT_DATA",
        } else None
        last_review = state.get("review")
        returned = None
        if proposal is None and last_review and last_review["decision"] == "reanalyze":
            returned = memory.read_memory(last_review["proposal_id"])["content"]
        notes = {}
        if memory is not None:
            offset = 0
            while page := memory.search_memory(kind="research_note", limit=100, offset=offset):
                for item in page:
                    key, revision = item["id"], item["version"]
                    notes[key] = dict(**item["content"], status=item["status"], version=revision,
                                      reason=item["reason"], cell_id=record_cell_id(key, revision))
                offset += len(page)
        report = dict(run_id=manifest["run_id"], goal=goal, status=state["status"], reason=state["reason"],
                      questions=questions, research_notes=notes, proposal_id=state.get("proposal_id") or None,
                      accepted_proposal=proposal if accepted else None,
                      pending_proposal=proposal if not accepted and not unreviewed else None,
                      unreviewed_proposal=unreviewed,
                      open_questions=[key for key, item in questions.items()
                                      if item["status"] in {"investigating", "unresolved"}],
                      returned_proposal=returned, last_review=last_review, evidence=evidence,
                      executions=[dict(**cell.metadata, cell_id=cell.id) for cell in notebook.executions.values()],
                      cleanup_error=cleanup_error,
                      **{key: state[key] for key in ("stop_phase", "error_type") if key in state})
        lines = ["# Research report", "", goal, "", f"**{report['status']}**  {report['reason']}"]
        for key, question in report["questions"].items():
            lines += ["", f"- {question['question']} ({question['status']}, {key})"]
        if p := (proposal or returned):
            title = ("Reviewed model interpretation" if accepted else "Model proposal without approval"
                     if proposal and not unreviewed else "Unreviewed model interpretation"
                     if unreviewed else "Model proposal returned for analysis")
            lines += ["", f"## {title}", "", p["interpretation"], "", f"**Limitations**  {p['limitations']}",
                      "", f"**Outcome**  {p['outcome']}", "", "Cited evidence  " + ", ".join(p["evidence"])]
        if notes:
            lines += ["", "## Model research notes", ""]
            for key, item in notes.items():
                refs = ", ".join(item["evidence_ids"]) or "uncited"
                lines.append(f"- {item['kind']} · {item['status']} · {key} v{item['version']} · {refs}\n"
                             f"  {item['text']}")
        if evidence:
            lines += ["", "The records below document output and file integrity. The scientific review is the model's assessment of the study."]
        for key, record in evidence.items():
            lines += ["", f"### {key}", "", record["purpose"], "", record["scope"],
                      "", f"[{record['operation']}]({record['artifact']}) · [Source]({record['script']})"]
            if "execution_id" in record:
                lines += ["", f"Execution `{record['execution_id']}` · Notebook cell `{record['cell_id']}`"]
            lines += ["", "```json", json.dumps(record["facts"], indent=2, ensure_ascii=False), "```"]
        lines += ["", "[Notebook and execution records](research.ipynb)"]
        if cleanup_error and cleanup_error != state["reason"]:
            lines += ["", cleanup_error]
        write_json(output / "report.json", report)
        (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        write_json(output / "usage.json", dict(model=model.name, calls=state.get("calls", 0),
                                              responses=state.get("usage", [])))
        notebook.finish(report, cleanup_error)
        return report
    finally:
        if memory is not None:
            memory.db.close()


def approve_cell(code, purpose, files):
    if not sys.stdin.isatty():
        return False
    print("Review this R cell for execution with your local user permissions.", file=sys.stderr)
    print(json.dumps(dict(purpose=purpose, files=files, code=code), ensure_ascii=True, indent=2), file=sys.stderr)
    try:
        return input("Type APPROVE to execute this exact cell: ") == "APPROVE"
    except EOFError:
        return False


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--research", "--research-json", type=Path,
                   help="JSON object with goal, background, constraints and design")
    p.add_argument("--research-goal", help="Research direction; overrides the JSON goal")
    p.add_argument("--design", type=Path, help="Design JSON; overrides the JSON design")
    p.add_argument("--kernel", default="ir")
    p.add_argument("--budget", type=int, default=24)
    p.add_argument("--mode", choices=("isolated", "reviewed", "trusted"),
                   help="Default: isolated for RDS, trusted metadata for H5AD")
    p.add_argument("--literature", action="store_true", help="Authorize public search terms to Europe PMC")
    defaults = Limits()
    for key, value in asdict(defaults).items():
        p.add_argument("--" + key.replace("_", "-"), type=int, default=value)
    p.add_argument("--use-configured-model", action="store_true",
                   help="Authorize the configured model service to receive the research data and results selected for this run")
    args = p.parse_args(argv)
    if not args.use_configured_model:
        p.error("API use requires --use-configured-model")
    try:
        config = json.loads(args.research.read_text()) if args.research else {}
        if not isinstance(config, dict):
            raise ValueError("Research JSON must be an object")
        goal = args.research_goal if args.research_goal is not None else config.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError("Provide a research goal with --research-goal or the research JSON")
        design = json.loads(args.design.read_text()) if args.design else config.get("design", {})
        limits = Limits(**{k: getattr(args, k) for k in asdict(defaults)})
        mode = args.mode or ("isolated" if args.dataset.suffix.lower() == ".rds" else "trusted")
        print("Authorized research data and results may be sent to the configured model service without "
              "per-request approval. Only select data and a service authorized for this study.", file=sys.stderr)
        report = run_study(args.dataset, args.output, goal, design, ConfiguredModel(), budget=args.budget,
                           kernel=args.kernel, mode=mode, limits=limits, approve=approve_cell,
                           background=config.get("background", ""), constraints=config.get("constraints", ""),
                           literature=args.literature)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(report["status"], args.output / "report.md")
    if report["status"] in {"FAILED", "HUMAN_REQUIRED"}:
        fields = ("stop_phase", "error_type")
        diagnostics = [f"{key}={report[key]}" for key in fields if key in report]
        if diagnostics:
            print(" · ".join(diagnostics), file=sys.stderr)
        if report.get("error_type") == StartupError.__name__:
            print(report["reason"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
