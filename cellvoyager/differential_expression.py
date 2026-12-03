"""Exploratory donor-level Welch tests of pseudobulk log2 CPM, unpaired design."""
import json
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import ttest_ind
from statsmodels.stats.multitest import multipletests
import anndata

from .research_tools import Results


SKILL_ID = "de"
VERSION = 2
METHOD = "Unpaired donor pseudobulk, log2(CPM+1), Welch test, BH across genes and cell types; >=20 cells/donor/type, >=3 donors/group, >=1 CPM in >=3 donors. Exploratory, no covariate adjustment."


def validate_design(params):
    keys = {"cell_field", "group_field", "donor_field", "case", "control"}
    if not isinstance(params, dict) or set(params) != keys or not all(
        isinstance(value, str) and value.strip() for value in params.values()
    ):
        raise ValueError(f"Design requires five nonempty strings: {sorted(keys)}")
    fields = [params[key] for key in ("cell_field", "group_field", "donor_field")]
    if len(set(fields)) != 3 or params["case"] == params["control"]:
        raise ValueError("Design requires distinct fields and comparison groups")


def profile_design(data, params):
    obs = data.obs
    fields = [params[key] for key in ("group_field", "donor_field", "cell_field")]
    if any(field not in obs for field in fields):
        raise ValueError("Configured statistical fields are missing from obs")
    if not {params["case"], params["control"]} <= set(obs[params["group_field"]].dropna()):
        raise ValueError("Configured comparison labels are missing from obs")
    counts = obs.groupby(fields, observed=True).size().reset_index(name="cells")
    return dict(cell_counts=json.loads(counts.to_json(orient="records")),
                limitations=["Raw slot presence alone does not identify raw counts.",
                             "Pairing, batch effects and covariates require design review."])


def compute(path, output, params, fingerprint):
    result = run_skill(path, output, **params)
    return dict(method=METHOD, rows=len(result), code_hash=fingerprint(Path(__file__)),
                versions={k: version(k) for k in ['anndata','scipy','pandas','numpy','statsmodels']},
                table='all_tested_genes.csv.gz')


def open_results(output, analysis):
    return Results(output, analysis['table'])


def run_skill(path, output, cell_field, group_field, donor_field, case, control):
    data = anndata.read_h5ad(path)
    fields = [cell_field, group_field, donor_field]
    obs = data.obs[fields]
    if data.raw is None or obs.isna().any().any() or case == control:
        raise ValueError("Requires raw counts, complete metadata and distinct groups")
    obs = obs[obs[group_field].isin([case, control])]
    if obs.groupby(donor_field, observed=True)[group_field].nunique().gt(1).any():
        raise ValueError("Design requires unpaired donors")
    matrix = data.raw.X.tocsr()
    values = matrix.data
    if not np.isfinite(values).all() or (values < 0).any() or (values != np.floor(values)).any():
        raise ValueError("Raw matrix is not nonnegative integer-valued")
    rows = []
    summaries = []
    for cell, subset in obs.groupby(cell_field, observed=True):
        profiles, labels, donors = [], [], []
        for donor, sample in subset.groupby(donor_field, observed=True):
            group = sample[group_field].iloc[0]
            counts = np.asarray(matrix[data.obs_names.get_indexer(sample.index)].sum(axis=0, dtype=np.float64)).ravel()
            summaries.append([cell, donor, group, len(sample), counts.sum()])
            if len(sample) >= 20 and counts.sum() > 0:
                profiles.append(counts * (1e6 / counts.sum()))
                labels.append(group)
                donors.append(donor)
        if min(labels.count(case), labels.count(control)) < 3:
            continue
        cpm = np.asarray(profiles)
        keep = (cpm >= 1).sum(axis=0) >= 3
        log = np.log2(cpm[:, keep] + 1)
        a, b = log[np.asarray(labels) == case], log[np.asarray(labels) == control]
        test = ttest_ind(a, b, equal_var=False, axis=0)
        genes = data.raw.var.loc[keep]
        table = pd.DataFrame(dict(cell_type=cell, gene_id=genes.index, gene=genes.feature_name.values,
                                  effect=a.mean(0)-b.mean(0), p=test.pvalue, cases=len(a), controls=len(b),
                                  welch_t=np.where(np.isfinite(test.statistic), test.statistic, np.nan)))
        rows.append(table)
        pd.DataFrame(log.T, index=genes.index, columns=donors).to_csv(output / f'samples_{len(rows)}.csv.gz')
        table['sample_file'] = f'samples_{len(rows)}.csv.gz'
    if not rows:
        raise ValueError("No cell type has three eligible donors per group")
    result = pd.concat(rows, ignore_index=True)
    valid = result.p.notna()
    result.loc[valid, 'fdr'] = multipletests(result.loc[valid, 'p'], method='fdr_bh')[1]
    result['status'] = np.where(valid, 'tested', 'undefined_test')
    result.to_csv(output / 'all_tested_genes.csv.gz', index=False)
    pd.DataFrame(summaries, columns=['cell_type','donor','group','cells','library_size']).to_csv(output/'sample_summary.csv', index=False)
    return result
