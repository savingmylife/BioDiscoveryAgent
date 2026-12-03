"""Run the V2 metadata research loop in a fresh local workspace."""
import argparse
import json
import platform
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langsmith import tracing_context

from .memory import Memory
from .v2.model import ConfiguredModel
from .v2.runtime import MetadataRuntime, digest, write_json
from .v2.skills import Skills
from .v2.workflow import IntegrityError, compile_graph, verify


def run_study(dataset, output, goal, design, model, *, kernel="ir", budget=12, skills=None):
    dataset, output = Path(dataset).resolve(strict=True), Path(output).absolute()
    fmt = dataset.suffix.lower().lstrip(".")
    if fmt not in ("rds", "h5ad") or not dataset.is_file() or not goal.strip():
        raise ValueError("Provide a research direction and a local .rds or .h5ad file")
    if not isinstance(design, dict) or not 3 <= budget <= 64:
        raise ValueError("Expected a design object and a model call budget between 3 and 64")
    for key in ("unit_field", "group_field", "batch_field", "reference", "target"):
        if key in design and (not isinstance(design[key], str) or not design[key].strip()):
            raise ValueError(f"Invalid design field {key}")
    skills = skills or Skills()
    manifest = dict(workflow="biodiscovery-v2-metadata-1", run_id=uuid4().hex, dataset=str(dataset),
                    sha256=digest(dataset), format=fmt, goal=goal, design=design, kernel=kernel,
                    model=model.name, budget=budget, execution="trusted metadata operations only",
                    python=platform.python_version(), packages={p: version(p) for p in (
                        "langgraph", "langgraph-checkpoint-sqlite", "nbclient", "jupyter-client",
                        "nbformat", "anndata", "anthropic")})
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    write_json(output / "workflow.json", manifest)
    for name in ("executions", "artifacts"):
        (output / name).mkdir()
    memory = Memory(output / "memory.sqlite", manifest["sha256"], manifest["run_id"])
    runtime = MetadataRuntime(output, kernel)
    initial = dict(stage="research", calls=0, usage=[], questions=[], evidence=[], loaded={})
    config = dict(configurable={"thread_id": manifest["run_id"]}, recursion_limit=2 * budget + 4)
    try:
        with SqliteSaver.from_conn_string(str(output / "graph.sqlite")) as saver, tracing_context(enabled=False):
            graph = compile_graph(manifest, output, model, runtime, skills, memory, saver)
            try:
                state = graph.invoke(initial, config)
            except (Exception, KeyboardInterrupt) as error:
                # Never infer a committed tool result or reuse kernel memory from a graph checkpoint.
                state = dict(graph.get_state(config).values)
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
        for key, record in evidence.items():
            lines += ["", f"### {key}", "", record["purpose"], "", record["scope"],
                      "", f"[{record['operation']}]({record['artifact']}) · [R]({record['script']})",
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


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--research-goal", required=True)
    p.add_argument("--design", type=Path, help="User-supplied design JSON. Unknowns may be omitted.")
    p.add_argument("--kernel", default="ir", help="Installed R kernelspec name")
    p.add_argument("--budget", type=int, default=12)
    p.add_argument("--use-configured-model", action="store_true",
                   help="Authorize the configured API to receive the de-identified goal, design roles and aggregate observations")
    args = p.parse_args(argv)
    if not args.use_configured_model:
        p.error("For an offline engineering run use python -m benchmarks.v2.run; API use requires --use-configured-model")
    design = json.loads(args.design.read_text()) if args.design else {}
    report = run_study(args.dataset, args.output, args.research_goal, design, ConfiguredModel(),
                       budget=args.budget, kernel=args.kernel)
    print(report["status"], args.output / "report.md")
    return 1 if report["status"] == "FAILED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
