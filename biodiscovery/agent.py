"""Run the V2 research loop in a fresh local workspace."""
import argparse
import base64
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
from .v2 import model as model_protocol
from .v2.model import (ConfiguredModel, Disclosure, DisclosureRequired, append_model_trace, model_limits,
                       redact_credentials, retryable_request)
from .v2.isolation import Limits
from .v2.notebook import ResearchNotebook
from .v2.report import evidence_labels, synthesis_context
from .v2.runtime import ApprovalRequired, RRuntime, StartupError, digest, execution_status, write_json
from .v2.skills import Skills
from .v2.workflow import IntegrityError, compile_graph, context_limits, verify


def run_study(dataset, output, goal, design, model, *, kernel="ir", budget=24, skills=None, no_skills=False,
              mode="trusted", limits=None, approve=None, literature=False, background="", constraints="",
              finalization_budget=None, summarize_on_budget_exhaustion=False, disclosure="restricted",
              approve_disclosure=None):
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
    if summarize_on_budget_exhaustion and not finalization_budget:
        raise ValueError("Budget synthesis requires at least one reserved request")
    if json.loads(json.dumps(design, allow_nan=False)) != design:
        raise ValueError("Design must contain JSON objects, arrays and scalar values")
    for key in ("unit_field", "group_field", "batch_field", "reference", "target"):
        if key in design and (not isinstance(design[key], str) or not design[key].strip()):
            raise ValueError(f"Invalid design field {key}")
    if mode not in {"isolated", "reviewed", "trusted"} or (mode != "trusted" and fmt != "rds"):
        raise ValueError("General R execution requires a Seurat RDS and a valid execution mode")
    if disclosure not in {"restricted", "authorized"}:
        raise ValueError("Disclosure must be restricted or authorized")
    configured = isinstance(model, model_protocol.ConfiguredModel)
    if configured and disclosure == "restricted":
        if mode == "reviewed":
            raise ValueError("Restricted disclosure requires isolated or trusted local execution")
        if literature:
            raise ValueError("Restricted disclosure does not authorize external literature queries")
    if not all(isinstance(value, str) for value in (background, constraints)):
        raise ValueError("Background and constraints must be strings")
    limits = limits or Limits()
    skills = None if no_skills else skills or Skills()
    manifest = dict(workflow="biodiscovery-v2.3", run_id=uuid4().hex, dataset=str(dataset),
                    sha256=digest(dataset), format=fmt, goal=goal, design=design, kernel=kernel,
                    model=model.name, budget=budget, model_limits=model_limits(), context_limits=context_limits(), execution=mode, limits=asdict(limits), r_seed=1,
                    background=background, constraints=constraints, literature=literature, skills_enabled=skills is not None,
                    finalization_budget=finalization_budget, disclosure=disclosure if configured else "offline",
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
    previous_disclosure = getattr(model, "disclosure", None) if configured else None
    try:
        write_json(output / "workflow.json", manifest)
        write_json(output / "design.json", design)
        for name in ("executions", "artifacts", "prompts"):
            (output / name).mkdir()
        memory = Memory(output / "memory.sqlite", manifest["sha256"], manifest["run_id"])
        if configured:
            source = dict(run_id=manifest["run_id"], dataset_sha256=manifest["sha256"])
            model.disclosure = Disclosure(disclosure, source, approve_disclosure)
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
                                      reason=item["reason"])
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
                      cleanup_error=cleanup_error, execution_recovery=state.get("recovery", {}),
                      recovery_episodes=state.get("recovery_episodes", []), reference_ids=state.get("reference_ids", {}),
                      **{key: state[key] for key in ("stop_phase", "error_type") if key in state})
        usage = dict(model=model.name, calls=state.get("calls", 0), responses=state.get("usage", []))
        if state["stage"] == "finalization" and not proposal and report["status"] in {"BUDGET_EXHAUSTED", "PARTIAL"}:
            notebook.book.metadata["phase"] = "finalization"
            notebook.save()
            summary, responses = summarize_study(model, output, report, manifest, usage["calls"])
            report["summary"] = summary
            usage.update(calls=usage["calls"] + len(responses),
                         responses=[*usage["responses"], *responses], finalization_calls=len(responses))
        write_json(output / "report.json", report)
        write_json(output / "usage.json", usage)
        notebook.finish(report)
        return report
    finally:
        if memory is not None:
            memory.db.close()
        if configured:
            model.disclosure = previous_disclosure


def summarize_study(model, output, report, manifest, calls):
    settings = manifest["model_limits"]
    output_tokens = settings["summary_output_tokens"]
    available = min(manifest["finalization_budget"], manifest["budget"] - calls,
                    manifest["model_limits"]["retries"] + 1)
    responses = []
    failure = dict(status="skipped", error_type="BudgetExhausted")
    for turn in range(calls + 1, calls + available + 1):
        context = synthesis_context(report, manifest, output_tokens)
        if context is None:
            return dict(status="skipped", error_type="ContextBudgetExceeded"), responses

        def audit(kind, payload):
            append_model_trace(output, dict(turn=turn, phase="finalization", kind=kind, payload=payload,
                                            retry=turn > calls + 1))

        try:
            text, usage = model.summarize(context, audit=audit, output_tokens=output_tokens)
        except DisclosureRequired:
            return dict(status="unavailable", error_type="DisclosureRequired"), responses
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
            return dict(status="completed", text=redact_credentials(text),
                        evidence=[labels[item["id"]] for item in context["evidence"]]), responses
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


def approve_request(root, record, payload):
    if not sys.stdin.isatty():
        return False
    packet = root / "disclosure-review" / record["approval_id"]
    packet.mkdir(mode=0o700, parents=True, exist_ok=True)
    images = []

    def extract(value):
        if isinstance(value, list):
            for item in value:
                extract(item)
        elif isinstance(value, dict):
            if value.get("type") == "base64" and value.get("media_type") == "image/png":
                name = f"image-{len(images) + 1:03d}.png"
                (packet / name).write_bytes(base64.b64decode(value["data"], validate=True))
                images.append(name)
            else:
                for item in value.values():
                    extract(item)

    extract(payload)
    request = packet / "request.json"
    if not request.exists():
        write_json(request, dict(approval=record, request=payload, images=images))
    print(f"Review the exact model request and any decoded images in {packet}.", file=sys.stderr)
    print(f"Destination {record['destination']} · Model {record['model']}", file=sys.stderr)
    try:
        return input("Type the approval ID from request.json to authorize this disclosure: ").strip() == record["approval_id"]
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
                   help="Calls reserved for review or synthesis within --budget (default: 1 if budget permits)")
    p.add_argument("--summarize-on-budget-exhaustion", action="store_true",
                   help=argparse.SUPPRESS)
    p.add_argument("--mode", choices=("isolated", "reviewed", "trusted"),
                   help="Default: isolated for RDS, trusted metadata for H5AD")
    p.add_argument("--literature", action="store_true", help="Authorize public queries to the registered literature services")
    p.add_argument("--no-skills", action="store_true", help="Run without indexing Skills or offering Skill tools")
    defaults = Limits()
    for key, value in asdict(defaults).items():
        p.add_argument("--" + key.replace("_", "-"), type=int, default=value)
    p.add_argument("--use-configured-model", action="store_true",
                   help="Enable use of the configured model subject to the disclosure policy")
    p.add_argument("--disclosure", choices=("restricted", "authorized"),
                   help="Restricted (default) requires approval of each distinct request. Authorized permits all selected run data.")
    p.add_argument("--approve-disclosure", action="store_true", help="Review and approve restricted requests interactively")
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
        disclosure = args.disclosure or config.get("disclosure", "restricted")
        if config.get("disclosure") == "restricted" and disclosure != "restricted":
            raise ValueError("The research configuration requires restricted disclosure")
        if disclosure == "authorized":
            print("Authorized research data and results may be sent to the configured model service without "
                  "per-request approval. Only select data and a service authorized for this study.", file=sys.stderr)
        else:
            print("Restricted model disclosure requires approval of the exact request for the configured service.",
                  file=sys.stderr)
        report = run_study(args.dataset, args.output, goal, design, ConfiguredModel(), budget=args.budget,
                           kernel=args.kernel, mode=mode, limits=limits, approve=approve_cell,
                           background=config.get("background", ""), constraints=config.get("constraints", ""),
                           literature=args.literature, no_skills=args.no_skills,
                           disclosure=disclosure,
                           approve_disclosure=(lambda record, payload: approve_request(args.output, record, payload))
                           if args.approve_disclosure else None,
                           finalization_budget=args.finalization_budget,
                           summarize_on_budget_exhaustion=args.summarize_on_budget_exhaustion)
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
