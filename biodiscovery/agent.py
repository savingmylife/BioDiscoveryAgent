"""Run the V0 research loop in a fresh local workspace."""
import argparse
import json
import platform
import re
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langsmith import tracing_context

from .memory import Memory
from .core.model import ConfiguredModel, append_model_trace, model_limits, redact_credentials, retryable_request
from .core.isolation import Limits
from .core.notebook import ResearchNotebook
from .core.report import evidence_labels, markdown_report, synthesis_context
from .core.runtime import (ApprovalRequired, RRuntime, StartupError, check_dataset, dataset_stamp, digest,
                           execution_status, write_json)
from .core.skills import Skills
from .core.context import context_limits
from .core.workflow import IntegrityError, compile_graph, verify


def save_run_record(path, record):
    """Publish a complete JSON record while retaining any previous version on failure."""
    with NamedTemporaryFile(dir=path.parent, suffix=".json.tmp", delete=False,
                            mode="w", encoding="utf-8") as stream:
        temporary = Path(stream.name)
        try:
            json.dump(record, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def run_study(dataset, output, goal, design, model, *, kernel="ir", budget=24, skills=None, no_skills=False,
              mode=None, limits=None, approve=None, background="", constraints="",
              finalization_budget=None):
    dataset, output = Path(dataset).resolve(strict=True), Path(output).absolute()
    fmt = dataset.suffix.lower().lstrip(".")
    if fmt not in ("rds", "h5ad") or not dataset.is_file() or not isinstance(goal, str) or not goal.strip():
        raise ValueError("Provide a research direction and a local .rds or .h5ad file")
    if not isinstance(design, dict) or type(budget) is not int or budget < 1:
        raise ValueError("Expected a design object and a positive model request budget")
    can_summarize = callable(getattr(model, "summarize", None))
    if finalization_budget is None:
        finalization_budget = min(1, budget - 1) if can_summarize else 0
    if (type(finalization_budget) is not int or not 0 <= finalization_budget < budget
            or finalization_budget and not can_summarize):
        raise ValueError("Finalization requires a summarizer and a reserve smaller than the total budget")
    if json.loads(json.dumps(design, allow_nan=False)) != design:
        raise ValueError("Design must contain JSON objects, arrays and scalar values")
    for key in ("unit_field", "group_field", "batch_field", "reference", "target"):
        if key in design and (not isinstance(design[key], str) or not design[key].strip()):
            raise ValueError(f"Invalid design field {key}")
    if mode is None:
        mode = "isolated" if fmt == "rds" else "trusted"
    if mode not in {"isolated", "reviewed", "trusted"} or (mode != "trusted" and fmt != "rds"):
        raise ValueError("General R execution requires a Seurat RDS and a valid execution mode")
    if not all(isinstance(value, str) for value in (background, constraints)):
        raise ValueError("Background and constraints must be strings")
    limits = limits or Limits()
    skills = None if no_skills else skills or Skills()
    stamp = dataset_stamp(dataset)
    model_settings = model_limits()
    manifest = dict(workflow="biodiscovery-v5", run_id=uuid4().hex, dataset=str(dataset), dataset_stamp=stamp,
                    sha256=digest(dataset), format=fmt, goal=goal, design=design, kernel=kernel,
                    model=model.name, budget=budget, model_limits=model_settings, context_limits=context_limits(model_settings["context_tokens"]), execution=mode, limits=asdict(limits), r_seed=1,
                    background=background, constraints=constraints, skills_enabled=skills is not None,
                    finalization_budget=finalization_budget,
                    python=platform.python_version(), packages={p: version(p) for p in (
                        "langgraph", "langgraph-checkpoint-sqlite", "nbclient", "jupyter-client",
                        "nbformat", "anndata", "anthropic")})
    check_dataset(manifest)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    notebook = ResearchNotebook(output, kernel)
    notebook.start(manifest)
    initial = dict(calls=0, usage=[], evidence=[], loaded={})
    state = initial.copy()
    config = dict(configurable={"thread_id": manifest["run_id"]}, recursion_limit=2 * budget + 4)
    runtime = memory = None
    cleanup_error = None
    phase = "Set up the run"
    try:
        if skills is not None and skills.index:
            snapshot = output / "skills"
            hashes = skills.snapshot_scripts(snapshot, include_guides=True)
            manifest["skill_resources_sha256"] = hashes
            manifest["skill_scripts_sha256"] = {
                path: digest for path, digest in hashes.items() if Skills.is_r_script(path.split("/", 1)[1])
            }
            skills = Skills(snapshot)
        write_json(output / "workflow.json", manifest)
        write_json(output / "design.json", design)
        for name in ("executions", "artifacts", "prompts"):
            (output / name).mkdir()
        memory = Memory(output / "memory.sqlite", manifest["sha256"], manifest["run_id"])
        runtime = RRuntime(output, kernel, mode=mode, limits=limits, approve=approve, notebook=notebook)
        if mode != "trusted":
            phase = "Initialize the R session"
            runtime.initialize_study()
        phase = "Run the research graph"
        notebook.book.metadata["status"] = "RUNNING"
        notebook.save()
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
        try:
            check_dataset(manifest)
        except (OSError, ValueError):
            state.update(status="FAILED", reason="Original study data changed or is unavailable",
                         stop_phase="data_integrity", error_type="DatasetIntegrityError")
        for key in state.get("evidence", []):
            try:
                evidence[key] = verify(memory, output, key)
            except (IntegrityError, OSError, ValueError, KeyError):
                state.update(status="FAILED", reason="Evidence integrity check failed")
        notes = {}
        if memory is not None:
            offset = 0
            while page := memory.search_memory(kind="research_note", limit=100, offset=offset, creation_order=True):
                for item in page:
                    key, revision = item["id"], item["version"]
                    notes[key] = dict(**item["content"], status=item["status"], version=revision,
                                      reason=item["reason"])
                offset += len(page)
        labels = {key: f"X{i:02d}" for i, key in enumerate(state.get("reference_ids", {}).get("X", []), 1)}
        report = dict(run_id=manifest["run_id"], goal=goal, status=state["status"], reason=state["reason"],
                      research_notes=notes, conclusion=state.get("conclusion"),
                      evidence=evidence,
                      executions=[dict(cell.metadata, cell_id=cell.id, execution_ref=labels.get(key))
                                  for key, cell in notebook.executions.items()],
                      cleanup_error=cleanup_error, reference_ids=state.get("reference_ids", {}),
                      **{key: state[key] for key in ("stop_phase", "error_type", "context_budget") if key in state})
        usage = dict(model=model.name, calls=state.get("calls", 0), responses=state.get("usage", []))
        if report["conclusion"] and report["conclusion"]["status"] != report["status"]:
            report["conclusion"] = None
        report_path, usage_path = output / "report.json", output / "usage.json"
        can_report_partial = (
            report["status"] == "BUDGET_EXHAUSTED"
            or (report["status"] == "FAILED" and report.get("error_type") == "CellTimeoutError" and evidence)
        )
        if finalization_budget and can_report_partial:
            report["summary"] = dict(status="pending")
            save_run_record(report_path, report)
            (output / "report.md").write_text(markdown_report(report), encoding="utf-8")
            save_run_record(usage_path, usage)
            notebook.book.metadata["phase"] = "finalization"
            notebook.finish(report)
            summary, responses = summarize_study(model, output, report, manifest, usage["calls"],
                                                 exchanges=state.get("exchanges", ()),
                                                 history=state.get("history", ()),
                                                 observed_output_tokens=state.get("research_output_tokens", 0))
            report["summary"] = summary
            usage.update(calls=usage["calls"] + len(responses),
                         responses=[*usage["responses"], *responses], finalization_calls=len(responses))
        save_run_record(report_path, report)
        (output / "report.md").write_text(markdown_report(report), encoding="utf-8")
        save_run_record(usage_path, usage)
        notebook.finish(report)
        return report
    finally:
        if memory is not None:
            memory.db.close()


def summarize_study(model, output, report, manifest, calls, *, exchanges=(), history=(), observed_output_tokens=0):
    settings = manifest["model_limits"]
    learned_limit = observed_output_tokens if observed_output_tokens > settings["output_tokens"] else 0
    output_tokens = min(settings["max_output_tokens"], max(settings["summary_output_tokens"], learned_limit))
    available = min(manifest["finalization_budget"], manifest["budget"] - calls,
                    manifest["model_limits"]["retries"] + 1)
    responses = []
    failure = dict(status="skipped", error_type="BudgetExhausted")
    for turn in range(calls + 1, calls + available + 1):
        context = synthesis_context(report, manifest, output_tokens, exchanges=exchanges, history=history)
        if context is None and not responses and output_tokens > settings["summary_output_tokens"]:
            output_tokens = settings["summary_output_tokens"]
            context = synthesis_context(report, manifest, output_tokens, exchanges=exchanges, history=history)
        if context is None:
            return dict(status="skipped", error_type="ContextBudgetExceeded"), responses

        def audit(kind, payload):
            append_model_trace(output, dict(turn=turn, phase="finalization", kind=kind, payload=payload,
                                            retry=turn > calls + 1))

        try:
            check_dataset(manifest)
            text, usage = model.summarize(context, audit=audit, output_tokens=output_tokens)
        except (Exception, KeyboardInterrupt) as error:
            failure = dict(status="unavailable", error_type=type(error).__name__)
            responses.append(getattr(error, "usage", None))
            if not retryable_request(error):
                break
            if getattr(error, "truncated", False):
                output_tokens = min(2 * output_tokens, settings["max_output_tokens"])
        else:
            responses.append(usage)
            labels = {label: key for key, label in evidence_labels(report).items()}
            literature = {item["literature_id"] for item in context.get("notes", []) if "literature_id" in item}
            external = set(re.findall(r"(?<![A-Za-z0-9])L[0-9]{2,9}(?![A-Za-z0-9])", text))
            if external - literature:
                return dict(status="unavailable", unsupported_literature_references=sorted(external - literature)), responses
            provided = {item["id"] for item in context["evidence"]}
            cited = list(dict.fromkeys(re.findall(r"(?<!\w)E[0-9]{2,9}(?!\w)", text)))
            return dict(status="completed", text=redact_credentials(text),
                        cited_literature=sorted(external),
                        provided_evidence=[labels[item["id"]] for item in context["evidence"]],
                        cited_evidence=[labels[label] for label in cited if label in provided],
                        unsupported_evidence_references=[label for label in cited if label not in provided]), responses
    return failure, responses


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
    p.add_argument("--finalization-budget", type=int,
                   help="Calls reserved for synthesis within --budget (default: 1 if budget permits)")
    p.add_argument("--mode", choices=("isolated", "reviewed", "trusted"),
                   help="Default: isolated for RDS, trusted metadata for H5AD")
    p.add_argument("--no-skills", action="store_true", help="Run without indexing Skills or offering Skill tools")
    defaults = Limits()
    for key, value in asdict(defaults).items():
        p.add_argument("--" + key.replace("_", "-"), type=int, default=value)
    p.add_argument("--use-configured-model", action="store_true",
                   help="Authorize sending research data and results to the configured model service")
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
        print("Research data and results may be sent to the configured model service.", file=sys.stderr)
        report = run_study(args.dataset, args.output, goal, design, ConfiguredModel(), budget=args.budget,
                           kernel=args.kernel, mode=args.mode, limits=limits, approve=approve_cell,
                           background=config.get("background", ""), constraints=config.get("constraints", ""),
                           no_skills=args.no_skills,
                           finalization_budget=args.finalization_budget)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(report["status"], args.output / "research.ipynb")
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
