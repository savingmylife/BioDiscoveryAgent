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
from .v2.model import ConfiguredModel
from .v2.isolation import Limits
from .v2.runtime import ApprovalRequired, RRuntime, digest, write_json
from .v2.skills import Skills
from .v2.workflow import IntegrityError, compile_graph, verify


def run_study(dataset, output, goal, design, model, *, kernel="ir", budget=12, skills=None,
              mode="trusted", limits=None, approve=None, literature=False, background="", constraints=""):
    dataset, output = Path(dataset).resolve(strict=True), Path(output).absolute()
    fmt = dataset.suffix.lower().lstrip(".")
    if fmt not in ("rds", "h5ad") or not dataset.is_file() or not goal.strip():
        raise ValueError("Provide a research direction and a local .rds or .h5ad file")
    if not isinstance(design, dict) or not 3 <= budget <= 64:
        raise ValueError("Expected a design object and a model call budget between 3 and 64")
    for key in ("unit_field", "group_field", "batch_field", "reference", "target"):
        if key in design and (not isinstance(design[key], str) or not design[key].strip()):
            raise ValueError(f"Invalid design field {key}")
    if mode not in {"isolated", "reviewed", "trusted"} or (mode != "trusted" and fmt != "rds"):
        raise ValueError("General R execution requires a Seurat RDS and a valid execution mode")
    if not all(isinstance(value, str) for value in (background, constraints)):
        raise ValueError("Background and constraints must be strings")
    limits = limits or Limits()
    skills = skills or Skills()
    manifest = dict(workflow="biodiscovery-v2-research-2", run_id=uuid4().hex, dataset=str(dataset),
                    sha256=digest(dataset), format=fmt, goal=goal, design=design, kernel=kernel,
                    model=model.name, budget=budget, execution=mode, limits=asdict(limits),
                    background=background, constraints=constraints, literature=literature,
                    python=platform.python_version(), packages={p: version(p) for p in (
                        "langgraph", "langgraph-checkpoint-sqlite", "nbclient", "jupyter-client",
                        "nbformat", "anndata", "anthropic")})
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    write_json(output / "workflow.json", manifest)
    for name in ("executions", "artifacts"):
        (output / name).mkdir()
    memory = Memory(output / "memory.sqlite", manifest["sha256"], manifest["run_id"])
    runtime = RRuntime(output, kernel, mode=mode, limits=limits, approve=approve)
    initial = dict(stage="research", calls=0, usage=[], questions=[], evidence=[], loaded={})
    config = dict(configurable={"thread_id": manifest["run_id"]}, recursion_limit=2 * budget + 4)
    try:
        with SqliteSaver.from_conn_string(str(output / "graph.sqlite")) as saver, tracing_context(enabled=False):
            graph = compile_graph(manifest, output, model, runtime, skills, memory, saver)
            try:
                if mode != "trusted":
                    initial["initial_observation"] = runtime.initialize_study()
                state = graph.invoke(initial, config)
            except ApprovalRequired as exc:
                state = dict(initial, status="HUMAN_REQUIRED", reason=str(exc))
            except (Exception, KeyboardInterrupt) as error:
                # Never infer a committed tool result or reuse kernel memory from a graph checkpoint.
                state = {**initial, **graph.get_state(config).values}
                state.update(status="HUMAN_REQUIRED" if isinstance(error, KeyboardInterrupt) else "FAILED",
                             reason=f"Stopped ({type(error).__name__}); preserve this run for inspection")
        evidence = {}
        for key in state.get("evidence", []):
            try:
                evidence[key] = verify(memory, output, key)
            except (IntegrityError, OSError, ValueError, KeyError):
                state.update(status="FAILED", reason="Evidence integrity check failed")
        accepted = state.get("review", {}).get("decision") == "accept" and state["status"] in {
            "COMPLETED", "PARTIAL", "INSUFFICIENT_DATA"}
        report = dict(run_id=manifest["run_id"], goal=goal, status=state["status"], reason=state["reason"],
                      questions={k: memory.read_memory(k)["content"] for k in state.get("questions", [])},
                      accepted_proposal=state.get("proposal") if accepted else None,
                      last_review=state.get("review"), evidence=evidence)
        lines = ["# Research report", "", goal, "", f"**{report['status']}**  {report['reason']}"]
        for key, question in report["questions"].items():
            lines += ["", f"- {question['question']} ({question['status']}, {key})"]
        if accepted:
            p = report["accepted_proposal"]
            lines += ["", "## Reviewed interpretation", "", p["interpretation"], "", p["limitations"],
                      "", f"Outcome: {p['outcome']}", "", "Cited evidence: " + ", ".join(p["evidence"])]
        if evidence:
            lines += ["", "The records below document observed output and file integrity. Scientific interpretation requires review of the design and analysis."]
        for key, record in evidence.items():
            lines += ["", f"### {key}", "", record["purpose"], "", record["scope"],
                      "", f"[{record['operation']}]({record['artifact']}) · [Source]({record['script']})",
                      "", "```json", json.dumps(record["facts"], indent=2, ensure_ascii=False), "```"]
        write_json(output / "report.json", report)
        (output / "report.md").write_text("\n".join(lines) + "\n")
        write_json(output / "usage.json", dict(model=model.name, calls=state.get("calls", 0),
                                              responses=state.get("usage", [])))
        return report
    finally:
        try:
            runtime.close()
        finally:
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
    p.add_argument("--budget", type=int, default=12)
    p.add_argument("--mode", choices=("isolated", "reviewed", "trusted"),
                   help="Default: isolated for RDS, trusted metadata for H5AD")
    p.add_argument("--literature", action="store_true", help="Authorize public search terms to Europe PMC")
    defaults = Limits()
    for key, value in asdict(defaults).items():
        p.add_argument("--" + key.replace("_", "-"), type=int, default=value)
    p.add_argument("--use-configured-model", action="store_true",
                   help="Use the configured API with release-approved data, bounded observations, figures and Skill text")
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
        report = run_study(args.dataset, args.output, goal, design, ConfiguredModel(), budget=args.budget,
                           kernel=args.kernel, mode=mode, limits=limits, approve=approve_cell,
                           background=config.get("background", ""), constraints=config.get("constraints", ""),
                           literature=args.literature)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(report["status"], args.output / "report.md")
    return 1 if report["status"] in {"FAILED", "HUMAN_REQUIRED"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
