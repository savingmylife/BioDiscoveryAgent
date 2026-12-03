"""Inspect an h5ad and checkpoint the V1 run before fixed-skill execution."""
import argparse
import hashlib
import json
from pathlib import Path

import anndata

from . import differential_expression as default_skill
from .memory import Memory


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_design(path, skill=default_skill):
    params = json.loads(path.read_text())
    skill.validate_design(params)
    return params


def prepare_output(output, signature):
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / "workflow.json"
    if manifest.exists():
        if json.loads(manifest.read_text()) != signature:
            raise ValueError("Incompatible workflow, dataset or design. Use a new output directory.")
    elif any(output.iterdir()):
        raise ValueError("Unversioned output directory. Preserve it and use a new directory.")
    else:
        with manifest.open("x") as stream:
            json.dump(signature, stream, indent=2)


def profile(path, params, skill=default_skill):
    data = anndata.read_h5ad(path, backed="r")
    try:
        obs = data.obs
        details = skill.profile_design(data, params)
        background = {}
        for key in ("organism", "species", "tissue", "disease"):
            if key in obs:
                background[key] = sorted(obs[key].dropna().astype(str).unique().tolist())
            elif isinstance(data.uns.get(key), str):
                background[key] = data.uns[key]
        summary = dict(cells=data.n_obs, genes=data.n_vars, layers=list(data.layers),
                       raw_present=data.raw is not None)
        return dict(summary=summary, obs_columns=list(obs), background=background,
                    design=params, missing=obs.isna().sum().to_dict(), **details)
    finally:
        data.file.close()


def main(skill=default_skill):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--design", type=Path, help="Statistical design JSON (default: <dataset stem>.design.json)")
    args = parser.parse_args()
    design_path = args.design or args.dataset.with_suffix(".design.json")
    if not design_path.is_file():
        parser.error(f"Provide statistical design with --design; missing {design_path}")
    params = load_design(design_path, skill)
    digest = fingerprint(args.dataset)
    prepare_output(args.output, dict(workflow="open-discovery-4", dataset=digest, design=params,
                                     skill=skill.SKILL_ID, skill_version=skill.VERSION))
    memory = Memory(args.output / "memory.sqlite", digest, str(args.output.resolve()))
    try:
        records = memory.list_memory("dataset", 1)
        if not records:
            refs = [str(args.dataset.resolve())]
            try:
                summary = profile(args.dataset, params, skill)
            except ValueError as error:
                memory.save_memory("analysis", dict(params=params, reason=str(error)), refs, ["profile_failed"])
                raise
            dataset = memory.save_memory("dataset", summary, refs)
        else:
            dataset = records[0]["id"]
        from .v1_pipeline import execute
        execute(args.dataset, args.output, memory, dataset, fingerprint, skill)
        return 0
    finally:
        memory.db.close()


if __name__ == "__main__":
    raise SystemExit(main())
