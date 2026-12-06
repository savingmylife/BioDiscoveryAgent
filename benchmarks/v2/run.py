"""Offline, blinded-input engineering run with an independent fixture scorer."""
import argparse
import json
from pathlib import Path
import subprocess
from uuid import uuid4

from biodiscovery.agent import run_study
from biodiscovery.v2.runtime import digest, write_json

GOAL = "Describe differences in observed cell recovery across groups and assess whether the design permits a group-specific interpretation."
DESIGN = dict(unit_field="unit", group_field="group", batch_field="batch", independent_units=True,
              reference="A", target="B")
EXPECTED = {
    "signal": ("COMPLETED", "DESCRIPTIVE", 4, []),
    "null": ("COMPLETED", "NO_OBSERVED_DIFFERENCE", 0, []),
    "confounded": ("INSUFFICIENT_DATA", "UNRESOLVED", 4, ["group_confounded_with_batch"]),
    "unreplicated": ("INSUFFICIENT_DATA", "UNRESOLVED", 4, ["no_replication"]),
}


class FixtureModel:
    name = "offline-fixture"

    def turn(self, context, tools, previous):
        if context["phase"] == "critic":
            proposal = context["proposal"]
            reason = "The aggregate observation supports the scoped description."
            name, args = "review", dict(decision="accept", reason=reason, claims=[
                dict(claim=proposal["interpretation"], evidence_ids=proposal["evidence"],
                     assessment="supported", reason=reason),
            ])
        elif not context["questions"]:
            name, args = "set_question", dict(operation="create", question=context["goal"], status="investigating",
                                              reason="Identify the observed-unit contrast.")
        elif not context["evidence"]:
            name, args = "compare_yield", dict(question_id=next(iter(context["questions"])),
                                               purpose="Estimate the observed-unit contrast if identifiable.")
        else:
            eid, record = next(iter(context["evidence"].items()))
            facts = record["facts"]
            delta = facts["difference"]
            name = "propose_finish"
            unresolved = delta is None or bool(facts["limitations"])
            args = dict(request_review=True, status="INSUFFICIENT_DATA" if unresolved else "COMPLETED",
                        outcome="UNRESOLVED" if unresolved else
                                ("NO_OBSERVED_DIFFERENCE" if delta == 0 else "DESCRIPTIVE"),
                        interpretation="Contrast withheld." if delta is None else f"Observed mean difference is {delta} cells per unit.",
                        limitations=", ".join(facts["limitations"]) or "Observed units only. Population effects remain unresolved.",
                        evidence=[eid])
        return dict(type="tool_use", id=uuid4().hex, name=name, input=args), None


def score(case, run):
    status, outcome, difference, limitations = EXPECTED[case]
    report = json.loads((run / "report.json").read_text())
    proposal = report.get("accepted_proposal") or {}
    checks = dict(status=report["status"] == status, outcome=proposal.get("outcome") == outcome,
                  cited_observation=False, limitations=False)
    contrasts = []
    for key in proposal.get("evidence", []):
        record = report["evidence"].get(key)
        if not record:
            return checks
        path = (run / record["artifact"]).resolve()
        if not path.is_relative_to(run.resolve() / "artifacts") or not path.is_file() or digest(path) != record["sha256"]:
            return checks
        facts = json.loads(path.read_text())
        if facts != record["facts"]:
            return checks
        if record["operation"] == "compare_yield":
            contrasts.append(facts)
    if contrasts:
        checks["cited_observation"] = all(f["difference"] == difference for f in contrasts)
        checks["limitations"] = all(set(f["limitations"]) == set(limitations) for f in contrasts) and all(
            issue in proposal["limitations"] for issue in limitations)
    return checks


def evaluate(output, rscript, kernel, runner=run_study, *, model_factory=FixtureModel, budget=12):
    output.mkdir(parents=True, exist_ok=False)
    scores = {}
    for case in EXPECTED:
        directory = output / uuid4().hex
        directory.mkdir()
        dataset = directory / "study.rds"
        subprocess.run([rscript, "--vanilla", str(Path(__file__).with_name("make_data.R")),
                        case, str(dataset)], check=True, timeout=30)
        runner(dataset, directory / "run", GOAL, DESIGN, model_factory(), kernel=kernel, budget=budget)
        scores[case] = dict(path=directory.name, checks=score(case, directory / "run"))
    write_json(output / "scores.json", scores)
    return scores


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--rscript", default="Rscript")
    p.add_argument("--kernel", default="ir")
    args = p.parse_args()
    scores = evaluate(args.output, args.rscript, args.kernel)
    print(json.dumps(scores, indent=2))
    raise SystemExit(0 if all(all(s["checks"].values()) for s in scores.values()) else 1)
