"""Cell-type preranked GSEA using the fixed human MSigDB Hallmark collection."""
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd

from . import differential_expression as de
from .research_tools import result_page


SKILL_ID = 'gsea'
VERSION = 1
GMT = Path(__file__).resolve().parents[1] / 'skills/gsea/h.all.v2024.1.Hs.symbols.gmt'
GMT_SHA256 = 'ee2463540042078bfa3f67828e1e223bb354446d9fbb4d22845866835ba5c772'
SETTINGS = dict(min_size=15, max_size=500, weight=1.0, permutation_num=1000, seed=42, threads=1)
METRICS = {
    'es': dict(meaning='Signed enrichment score on the case-minus-control ranking', unit='dimensionless'),
    'nes': dict(meaning='Normalized enrichment score; positive favors the case end, negative the control end', unit='dimensionless'),
    'nominal_p': dict(meaning='Nominal gene-set permutation P value', unit='probability'),
    'fdr_q': dict(meaning='GSEA FDR across eligible Hallmark sets within this cell type', unit='dimensionless'),
    'overlap': dict(meaning='Hallmark members in this ranked universe', unit='genes'),
}
validate_design = de.validate_design


def profile_design(data, params):
    details = de.profile_design(data, params)
    for field in ('organism', 'species'):
        values = data.obs[field].dropna().unique() if field in data.obs else [data.uns.get(field)]
        for value in values:
            if value is not None and str(value).strip().casefold() not in {'human', 'homo sapiens', '9606', 'ncbitaxon:9606'}:
                raise ValueError(f'Human Hallmark requires human gene symbols; found {field}={value}')
    details['limitations'].append('Human gene symbols required. Enrichment reuses the DE donors; it is exploratory.')
    return details


def _rank(group, statistic):
    values = group[['gene', statistic]].copy()
    values['gene'] = values['gene'].str.strip()
    values = values.loc[values['gene'].ne('') & np.isfinite(values[statistic])]
    # Select the largest absolute statistic per symbol; prefer the positive value in an exact tie.
    unique = (values.assign(magnitude=values[statistic].abs())
              .sort_values(['magnitude', statistic], ascending=False)
              .drop_duplicates('gene'))
    return unique.sort_values([statistic, 'gene'], ascending=[False, True])[['gene', statistic]]


def run_prerank(de_table, output, fingerprint):
    """Read a complete DE table and write pathway results. Input files are read-only."""
    import gseapy

    if fingerprint(GMT) != GMT_SHA256:
        raise ValueError(f'Incorrect Hallmark release or checksum: {GMT}')
    gene_sets = {}
    for line in GMT.read_text().splitlines():
        term, _, *genes = line.split('\t')
        gene_sets[term] = genes
    table = pd.read_csv(de_table, dtype={'cell_type': str, 'gene': str}, keep_default_na=False,
                        float_precision='round_trip')
    statistic = 'welch_t' if 'welch_t' in table else 'effect'
    if not {'cell_type', 'gene', statistic} <= set(table):
        raise ValueError('Expected a complete DE table with cell_type, gene and signed welch_t or effect')
    table[statistic] = pd.to_numeric(table[statistic], errors='raise')
    frames = []
    coverage = []
    for cell, group in table.groupby('cell_type', sort=True):
        ranked = _rank(group, statistic)
        symbols = set(ranked['gene'])
        overlaps = {term: len(symbols.intersection(genes)) for term, genes in gene_sets.items()}
        eligible = {term: gene_sets[term] for term, size in overlaps.items()
                    if SETTINGS['min_size'] <= size <= SETTINGS['max_size'] and size < len(symbols)}
        info = dict(cell_type=cell, input_rows=len(group), ranked_genes=len(ranked),
                    eligible_sets=len(eligible), tested_sets=0)
        coverage.append(info)
        if not eligible or ranked[statistic].nunique() < 2:
            info['reason'] = 'No eligible gene sets' if not eligible else 'Constant ranking'
            continue
        fit = gseapy.prerank(rnk=ranked, gene_sets=eligible, ascending=None, outdir=None, no_plot=True, **SETTINGS)
        result = fit.res2d.rename(columns={'Term':'pathway', 'ES':'es', 'NES':'nes',
                                          'NOM p-val':'nominal_p', 'FDR q-val':'fdr_q',
                                          'Lead_genes':'leading_edge'})
        result = result[['pathway','es','nes','nominal_p','fdr_q','leading_edge']].copy()
        statistics = ['es', 'nes', 'nominal_p', 'fdr_q']
        result[statistics] = result[statistics].astype(float).replace([np.inf, -np.inf], np.nan)
        result.insert(0, 'cell_type', cell)
        result['overlap'] = result['pathway'].map(overlaps)
        frames.append(result.sort_values('pathway'))
        info['tested_sets'] = len(result)
        info['positive_nes'] = int(result.nes.gt(0).sum())
        info['negative_nes'] = int(result.nes.lt(0).sum())
    if not frames:
        raise ValueError(f'No testable cell-type rankings for human Hallmark: {coverage}')
    source = 'gsea_hallmark.csv.gz'
    pd.concat(frames, ignore_index=True).to_csv(output / source, index=False)
    return dict(table=source, method=f'GSEApy.prerank, per cell type, descending signed {statistic}; gene-set permutations',
                rank_statistic=statistic, collection=GMT.name, collection_sha256=GMT_SHA256,
                de_table_sha256=fingerprint(de_table), settings=dict(SETTINGS), coverage=coverage,
                gseapy_version=version('gseapy'), code_hash=fingerprint(Path(__file__)))


def compute(path, output, params, fingerprint):
    # Record the exact upstream table and donor-level results in this run's directory.
    upstream = output / 'de'
    upstream.mkdir(exist_ok=True)
    de_metadata = de.compute(path, upstream, params, fingerprint)
    analysis = run_prerank(upstream / de_metadata['table'], output, fingerprint)
    analysis['upstream_de'] = dict(de_metadata, table=str(Path('de') / de_metadata['table']))
    return analysis


class HallmarkResults:
    def __init__(self, output, analysis):
        self.source = analysis['table']
        self.analysis = analysis
        self.table = pd.read_csv(output / self.source, dtype={'cell_type': str, 'pathway': str},
                                 keep_default_na=False, na_values={k: [''] for k in METRICS},
                                 float_precision='round_trip').rename_axis('row').reset_index()

    def summary(self):
        return dict(overview=self.analysis['coverage'], collection=self.analysis['collection'],
                    ranking=self.analysis['rank_statistic'], settings=self.analysis['settings'],
                    metrics=METRICS, references='Use zero-based row IDs from query_pathways.')

    def query_tools(self):
        return (self.query_pathways,)

    def query_pathways(self, cell_type: str = '', pathway: str = '', limit: int = 25, offset: int = 0):
        """Page all tested pathways, optionally filtering by exact cell type or pathway name."""
        frame = self.table
        if cell_type:
            frame = frame.loc[frame.cell_type == cell_type]
        if pathway:
            frame = frame.loc[frame.pathway == pathway]
        return result_page(frame, self.source, limit, offset)

    def verify(self, refs):
        if not isinstance(refs, list) or not refs or any(type(i) is not int or not 0 <= i < len(self.table) for i in refs):
            raise ValueError('Invalid GSEA result row reference')
        selected = self.table.iloc[list(dict.fromkeys(refs))]
        rows = selected.astype(object).where(selected.notna(), None).to_dict('records')
        return dict(source=self.source, scope='cited cell types and Hallmark pathways only', metrics=METRICS,
                    collection=self.analysis['collection'], rank_statistic=self.analysis['rank_statistic'],
                    verified_row_count=len(rows), table_row_count=len(self.table), rows=rows)


def open_results(output, analysis):
    return HallmarkResults(output, analysis)


if __name__ == '__main__':
    import sys
    from .discovery_v1 import main

    raise SystemExit(main(sys.modules[__name__]))
