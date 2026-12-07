"""Score archived answers from a synthetic object-understanding run."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


TASKS = Path(__file__).with_name("tasks.json")
HELPER = re.compile(r"\bbda_(?:inspect|check_keys)\s*\(")
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def answer_quality(actual, expected):
    """Separate numeric leaf equality from the required JSON structure."""
    def shape(x, y):
        if isinstance(y, dict):
            return isinstance(x, dict) and x.keys() == y.keys() and all(shape(x[k], y[k]) for k in y)
        if isinstance(y, list):
            return isinstance(x, list) and len(x) == len(y) and all(shape(a, b) for a, b in zip(x, y))
        return type(x) in (int, float) if type(y) in (int, float) else type(x) is type(y)

    def normalize(x):
        if isinstance(x, dict):
            return {k: normalize(v) for k, v in x.items()}
        if isinstance(x, list):
            return normalize(x[0]) if len(x) == 1 else [normalize(v) for v in x]
        return None if isinstance(x, bool) else x

    return dict(numeric_correct=normalize(actual) == normalize(expected),
                format_correct=shape(actual, expected))


def score_run(run, expected, filename="answer.json"):
    report = read_json(run / "report.json")
    usage = read_json(run / "usage.json")
    files = {}
    for record in report["evidence"].values():
        outputs = [item for item in record.get("files", []) if item["name"] == filename]
        if outputs and not record.get("partial_result"):
            item = outputs[0]
            path = (run / item["path"]).resolve()
            files[record["execution_id"]] = None
            if (path.is_relative_to(run.resolve()) and path.is_file()
                    and sha256(path.read_bytes()).hexdigest() == item["sha256"]):
                try:
                    files[record["execution_id"]] = read_json(path)
                except (UnicodeError, ValueError):
                    pass

    attempts = []
    helper_cells = 0
    r_errors = 0
    for entry in report["executions"]:
        if entry.get("origin") != "model":
            continue
        code = (run / entry["script"]).read_text(encoding="utf-8")
        eid = entry["execution_id"]
        helper_cells += bool(HELPER.search(code))
        r_errors += entry["status"] == "code_error"
        if eid in files:
            attempts.append(dict(execution_id=eid, **answer_quality(files[eid], expected)))

    tokens = {}
    for field in TOKEN_FIELDS:
        observed = [row[field] for row in usage["responses"] if row and row.get(field) is not None]
        tokens[field] = sum(observed) if observed else None
    first, final = (attempts[0], attempts[-1]) if attempts else (None, None)
    return dict(first_correct=bool(first and first["numeric_correct"] and first["format_correct"]),
                final_correct=bool(final and final["numeric_correct"] and final["format_correct"]),
                first=first, final=final, submissions=attempts,
                answer_attempts=len(attempts), r_code_errors=r_errors, helper_execution_cells=helper_cells,
                model_calls=usage["calls"], tokens=tokens, study_status=report["status"])


def main(argv=None):
    tasks = read_json(TASKS)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=tasks)
    parser.add_argument("run", type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(score_run(args.run, tasks[args.task]["expected"]), indent=2))


if __name__ == "__main__":
    main()
