import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import anndata
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.stats import ttest_ind

from biodiscovery import gsea
from biodiscovery.discovery_v1 import fingerprint, main
from biodiscovery.memory import Memory


def fixture(path):
    # Opposite effects in two synthetic strata; only the fixture picks example sets.
    terms = [line.split('\t')[2:] for line in gsea.GMT.read_text().splitlines()]
    left = sorted(set(terms[0]) - set(terms[-1]))[:24]
    right = sorted(set(terms[-1]) - set(terms[0]))[:24]
    genes = left + right + [f'BACKGROUND{i}' for i in range(24)]
    groups = np.tile(np.repeat(['case', 'control'], 60), 2)
    donors = np.tile(np.repeat(list('abcdef'), 20), 2)
    types = np.repeat(['A', 'B'], 120)
    obs = pd.DataFrame(dict(group=groups, donor=donors, cell=types, species='human'),
                       index=[str(i) for i in range(len(types))])
    counts = np.random.default_rng(12).poisson(5, (len(obs), len(genes)))
    boosted = (groups == 'case') == (types == 'A')
    counts[boosted, :24] += 7
    counts[~boosted, 24:48] += 7
    data = anndata.AnnData(csr_matrix(counts), obs=obs,
                           var=pd.DataFrame({'feature_name': genes}, index=genes))
    data.raw = data
    data.write_h5ad(path)
    design = dict(group_field='group', donor_field='donor', cell_field='cell', case='case', control='control')
    path.with_suffix('.design.json').write_text(json.dumps(design))


class GseaTest(unittest.TestCase):
    def test_real_prerank_to_evidence_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'study.h5ad'
            output = Path(tmp)/'out'
            fixture(path)

            def respond(prompt, ctx, tools, log, budget):
                log.touch()
                if ctx['stage'] == 'evidence':
                    page = tools.call('query_pathways', {'cell_type': 'B', 'limit': 1})
                    self.assertTrue(page['truncated'])
                    return dict(observations=[dict(refs=[page['records'][0]['row']], interpretation='Fixture observation')])
                self.assertEqual(ctx['stage'], 'hypotheses')
                fact, = ctx['verified_facts']
                self.assertEqual(fact['rows'][0]['cell_type'], 'B')
                self.assertEqual(fact['metrics']['nes']['unit'], 'dimensionless')
                return dict(candidates=[])

            with patch('biodiscovery.v1_pipeline.Reviewer') as reviewer, patch.object(
                sys, 'argv', ['gsea', str(path), str(output)]
            ):
                reviewer.return_value.model = 'fixture'
                reviewer.return_value.converse.side_effect = respond
                self.assertEqual(main(gsea), 0)
            memory = Memory(output/'memory.sqlite', fingerprint(path), str(output.resolve()))
            try:
                analysis, = memory.search_memory('fixed_gsea', 'analysis')
            finally:
                memory.db.close()
            meta = analysis['content']
            self.assertEqual(meta['rank_statistic'], 'welch_t')
            self.assertEqual(meta['settings']['seed'], 42)
            self.assertEqual(meta['settings']['permutation_num'], 1000)
            self.assertEqual(meta['collection_sha256'], fingerprint(gsea.GMT))
            self.assertEqual([item['ranked_genes'] for item in meta['coverage']], [72, 72])
            source = output/meta['upstream_de']['table']
            table = pd.read_csv(source)
            sample = pd.read_csv(output/'de/samples_1.csv.gz', index_col=0)
            actual_t = ttest_ind(sample[list('abc')], sample[list('def')], axis=1, equal_var=False).statistic
            np.testing.assert_allclose(table.loc[table.cell_type=='A','welch_t'], actual_t)
            result = gsea.open_results(output, meta)
            first = gsea.GMT.read_text().split('\t', 1)[0]
            pair = result.query_pathways(pathway=first)['records']
            self.assertEqual([r['cell_type'] for r in pair], ['A', 'B'])
            self.assertGreater(pair[0]['nes'], 0)
            self.assertLess(pair[1]['nes'], 0)
            fact, = json.loads((output/'evidence.json').read_text())
            self.assertEqual(result.verify([fact['content']['rows'][0]['row']]), fact['content'])
            self.assertIn('nes = ', (output/'report.md').read_text())
            with self.assertRaises(ValueError):
                result.verify([-1])

            repeat = Path(tmp)/'repeat'
            repeat.mkdir()
            # Even a table with no DE FDR discoveries yields the same Welch-ranked GSEA.
            table['fdr'] = 1.0
            ranked_input = repeat/'de.csv'
            table.to_csv(ranked_input, index=False)
            repeated = gsea.run_prerank(ranked_input, repeat, fingerprint)
            pd.testing.assert_frame_equal(result.table, gsea.open_results(repeat, repeated).table)
            table.drop(columns='welch_t').to_csv(ranked_input, index=False)
            legacy = gsea.run_prerank(ranked_input, repeat, fingerprint)
            self.assertEqual(legacy['rank_statistic'], 'effect')

    def test_unusable_ranks_and_resource_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'de.csv'
            pd.DataFrame(dict(cell_type='A', gene=['X','Y'], welch_t=[1, -1])).to_csv(path, index=False)
            with self.assertRaisesRegex(ValueError, 'No testable'):
                gsea.run_prerank(path, Path(tmp), fingerprint)
            with patch.object(gsea, 'GMT', path):
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    gsea.run_prerank(path, Path(tmp), fingerprint)
            with patch.object(gsea, 'GMT', Path(tmp)/'missing.gmt'):
                with self.assertRaises(FileNotFoundError):
                    gsea.run_prerank(path, Path(tmp), fingerprint)

    def test_deterministic_duplicate_symbols_and_nonfinite_ranks(self):
        rows = pd.DataFrame(dict(gene=['B','A','B','C','D'], welch_t=[-4,4,4,np.inf,np.nan]))
        ranked = gsea._rank(rows, 'welch_t')
        self.assertEqual(ranked['gene'].tolist(), ['A','B'])
        self.assertEqual(ranked['welch_t'].tolist(), [4,4])
        pd.testing.assert_frame_equal(ranked, gsea._rank(rows.iloc[::-1], 'welch_t'))
