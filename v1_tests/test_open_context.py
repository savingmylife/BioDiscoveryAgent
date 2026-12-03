import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import anndata
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

from biodiscovery.discovery_v1 import fingerprint, main, prepare_output
from biodiscovery.memory import Memory


class OpenContextTest(unittest.TestCase):
    def test_context_comes_from_each_dataset(self):
        for species, tissue, group, label in [
            ('mouse', 'kidney', 'condition', 'fibrosis'),
            ('plant', 'leaf', 'treatment', 'shade'),
        ]:
            with self.subTest(species=species), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / 'study.h5ad'
                output = root / 'run'
                design = dict(group_field=group, cell_field='annotation', donor_field='replicate',
                              case=label, control='reference')
                path.with_suffix('.design.json').write_text(json.dumps(design))
                obs = pd.DataFrame({group: np.repeat([label,'reference'],60),
                                    'replicate': np.repeat(list('abcdef'),20),
                                    'species':species,'tissue':tissue,'annotation':'type1'},
                                   index=[str(i) for i in range(120)])
                data = anndata.AnnData(csr_matrix(np.random.default_rng(7).poisson(3,(120,2))),
                                       obs=obs,var=pd.DataFrame({'feature_name':['X','Y']},index=['x','y']))
                data.raw = data
                data.write_h5ad(path)
                contexts = []

                def respond(prompt, context, tools, log, budget):
                    contexts.append(context)
                    self.assertEqual(context['stage'], 'evidence')
                    self.assertTrue((output/'all_tested_genes.csv.gz').exists())
                    self.assertIn('query_degs', tools.functions)
                    self.assertIn('significant', context['results'])
                    self.assertEqual(context['results']['metrics']['effect']['unit'], 'log2(CPM + 1)')
                    log.touch()
                    return {'observations':[]}

                with patch('biodiscovery.v1_pipeline.Reviewer') as reviewer, patch.object(
                    sys,'argv',['discovery',str(path),str(output)]
                ):
                    reviewer.return_value.model = 'fixture'
                    reviewer.return_value.converse.side_effect = respond
                    self.assertEqual(main(),0)
                    with patch('biodiscovery.differential_expression.run_skill') as resumed_skill:
                        self.assertEqual(main(),0)
                        resumed_skill.assert_not_called()
                self.assertEqual(len(contexts),1)
                self.assertEqual(contexts[0]['design'],design)
                memory = Memory(output/'memory.sqlite', fingerprint(path), str(output.resolve()))
                try:
                    fixed, = memory.search_memory('fixed_de', 'analysis')
                    self.assertEqual(fixed['refs'], [contexts[0]['dataset_id']])
                    self.assertEqual(memory.search_memory('parameter_review', 'analysis'), [])
                finally:
                    memory.db.close()
                for ctx in contexts:
                    self.assertEqual(ctx['background']['species'],[species])
                    self.assertEqual(ctx['background']['tissue'],[tissue])
                    for token in ['COVID-19','外周血','donor_id','research_goal','"goal"']:
                        self.assertNotIn(token,json.dumps(ctx,ensure_ascii=False))

    def test_invalid_input_stops_before_model_and_records_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'study.h5ad'
            obs = pd.DataFrame({'group':['a','b'], 'donor':['same','same'], 'cell':['T','T']},
                               index=['one','two'])
            data = anndata.AnnData(csr_matrix([[1], [2]]), obs=obs)
            data.raw = data
            data.write_h5ad(path)
            for control, tag, reason in [('b', 'fixed_de_failed', 'unpaired donors'),
                                         ('missing', 'profile_failed', 'comparison labels')]:
                with self.subTest(control=control):
                    output = root/control
                    design = dict(group_field='group', cell_field='cell', donor_field='donor',
                                  case='a', control=control)
                    path.with_suffix('.design.json').write_text(json.dumps(design))
                    with patch('biodiscovery.v1_pipeline.Reviewer') as reviewer, patch.object(
                        sys, 'argv', ['discovery', str(path), str(output)]
                    ):
                        with self.assertRaisesRegex(ValueError, reason):
                            main()
                        reviewer.assert_not_called()
                    memory = Memory(output/'memory.sqlite', fingerprint(path), str(output.resolve()))
                    try:
                        failure, = memory.list_memory('analysis')
                        self.assertEqual(failure['tags'], [tag])
                        self.assertIn(reason, failure['content']['reason'])
                        self.assertEqual(failure['content']['params'], design)
                    finally:
                        memory.db.close()

    def test_non_de_result_reaches_hypotheses_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'study.h5ad'
            out = root/'run'
            anndata.AnnData(np.ones((1,1))).write_h5ad(path)
            design = {'collection': 'pilot'}
            path.with_suffix('.design.json').write_text(json.dumps(design))
            measurements = {'sample-A': 12, 'sample-B': 18}
            metrics = {'duration': {'meaning': 'Observed duration', 'unit': 'minutes'}}

            def duration(sample: str):
                return dict(sample=sample, duration=measurements[sample])

            results = Mock(spec=['summary', 'query_tools', 'verify'])
            results.summary.return_value = dict(overview={'samples': list(measurements)},
                                                references='Use sample names', metrics=metrics)
            results.query_tools.return_value = [duration]
            results.verify.side_effect = lambda refs: dict(
                source='fixture measurements', scope='cited samples only', metrics=metrics,
                rows=[duration(sample) for sample in refs])
            skill = Mock(SKILL_ID='fixture', VERSION=1)
            skill.profile_design.return_value = {'limitations': ['Small sample']}
            skill.compute.return_value = dict(method='fixture measurement')
            skill.open_results.return_value = results

            def respond(prompt, ctx, tools, log, budget):
                log.touch()
                if ctx['stage'] == 'evidence':
                    self.assertEqual(ctx['results']['references'], 'Use sample names')
                    self.assertEqual(tools.call('duration', {'sample':'sample-B'})['duration'], 18)
                    return {'observations':[dict(interpretation='Explore a timing difference.', refs=['sample-B'])]}
                if ctx['stage'] == 'hypotheses':
                    fact, = ctx['verified_facts']
                    self.assertEqual(fact['rows'], [duration('sample-B')])
                    self.assertEqual(fact['metrics'], metrics)
                    self.assertEqual(fact['scope'], 'cited samples only')
                    note, = ctx['model_interpretations']
                    self.assertEqual(note['refs'], [fact['id']])
                    return dict(candidates=[dict(question='Does timing vary between samples?',
                                evidence_ids=[fact['id']], interpretation='Timing may vary',
                                alternative='Sampling variability', prediction='A reproducible difference',
                                validation='Collect independent samples', falsification='No difference',
                                query='timing variation')])
                self.assertEqual(ctx['stage'], 'scientific_review')
                return dict(verdict='INSUFFICIENT_EVIDENCE', literature='Fixture only', statistics='One observation',
                            biology='Undetermined', data_support='Limited', study_value='Exploratory')

            with patch.object(sys, 'argv', ['discovery',str(path),str(out)]), patch(
                'biodiscovery.v1_pipeline.Reviewer'
            ) as reviewer, patch('biodiscovery.global_discovery.select_papers', return_value={'keys': []}):
                reviewer.return_value.converse.side_effect = respond
                self.assertEqual(main(skill), 0)
            skill.validate_design.assert_called_once_with(design)
            skill.profile_design.assert_called_once()
            skill.compute.assert_called_once()
            results.verify.assert_called_once_with(['sample-B'])
            evidence, = json.loads((out/'evidence.json').read_text())
            slots = json.loads((out/'hypotheses.json').read_text())
            self.assertEqual(len(slots), 3)
            self.assertEqual(slots[0]['hypothesis']['content']['evidence_ids'], [evidence['id']])
            report = (out/'report.md').read_text()
            for expected in ('cited samples only', 'minutes', 'duration = 18', 'Does timing vary'):
                self.assertIn(expected, report)

    def test_incompatible_outputs_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root/'legacy'
            legacy.mkdir()
            (legacy/'report.md').write_text('original')
            with self.assertRaisesRegex(ValueError,'Unversioned'):
                prepare_output(legacy,{'workflow':'new'})
            self.assertEqual(list(legacy.iterdir()),[legacy/'report.md'])
            self.assertEqual((legacy/'report.md').read_text(),'original')
            new = root/'new'
            signature = dict(workflow='new', design='one', dataset='a', skill='fixture', skill_version=1)
            prepare_output(new,signature)
            for field in signature:
                with self.assertRaisesRegex(ValueError,'Incompatible'):
                    prepare_output(new,dict(signature,**{field:'different'}))
            self.assertEqual(json.loads((new/'workflow.json').read_text()),signature)
