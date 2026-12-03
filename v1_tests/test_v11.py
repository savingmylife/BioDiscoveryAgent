import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from jsonschema import ValidationError
from biodiscovery import differential_expression as de
from biodiscovery.global_discovery import validate_candidates
from biodiscovery.research_tools import Results,Registry,register_memory
from biodiscovery.memory import Memory
from biodiscovery.v1_pipeline import execute


class GlobalResultsTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out=Path(tmp.name)
        self.frame=pd.DataFrame(dict(cell_type=['A','B','A'],gene=['X','X','Y'],
            gene_id=['idX','idX','idY'],effect=[1.,-1.,0.],cases=4,controls=3,
            p=[1e-24, .005, None],fdr=[.05,.01,None],sample_file='samples.csv.gz'))
        self.frame.to_csv(self.out/'all_tested_genes.csv.gz',index=False)
        pd.DataFrame({'D1':[1.25]},index=['idX']).to_csv(self.out/'samples.csv.gz')
        self.results=Results(self.out)

    def test_queries_and_row_verification(self):
        page=self.results.query_degs(limit=1)
        self.assertEqual((page['total'],page['returned'],page['truncated']),(3,1,True))
        facts = self.results.verify([1, 1])
        self.assertEqual(facts['scope'], 'listed rows only')
        self.assertEqual((facts['verified_row_count'], facts['table_row_count']), (1,3))
        row, = facts['rows']
        self.assertEqual({key: row[key] for key in page['records'][0]}, page['records'][0])
        self.assertEqual((row['direction'], row['significant']), ('lower_in_case', True))
        up, zero = self.results.verify([0,2])['rows']
        self.assertEqual((up['direction'], up['significant'], up['p']), ('higher_in_case', True, 1e-24))
        self.assertEqual((zero['direction'], zero['significant']), ('equal', None))
        self.assertEqual(self.results.get_gene_across_celltypes('X')['total'],2)
        self.assertEqual(self.results.get_sample_expression(1)['records'][0]['expression'],1.25)
        self.assertEqual(self.results.get_deg_overview()['records'][1]['down'],1)
        with self.assertRaises(ValueError):
            self.results.verify([-1])

    def test_verification_preserves_identifiers_and_threshold_precision(self):
        frame = self.frame.iloc[:1].copy()
        frame.loc[0, ['gene_id','gene','cell_type']] = ['001', 'NA', '01']
        frame.loc[0, ['effect','fdr']] = [-1e-20, 0.05000000000000001]
        frame.to_csv(self.out/self.results.source, index=False)
        pd.DataFrame({'D1':[1.25]}, index=['001']).to_csv(self.out/'samples.csv.gz')
        results = Results(self.out)
        row, = results.verify([0])['rows']
        self.assertEqual((row['gene_id'], row['gene'], row['cell_type']), ('001','NA','01'))
        self.assertEqual((row['direction'], row['significant']), ('lower_in_case', False))
        self.assertEqual(results.get_sample_expression(0)['records'][0]['expression'], 1.25)

    def test_facts_and_revisable_interpretation_at_hypothesis_generation(self):
        memory = Memory(self.out/'memory.sqlite', 'fixture', 'run')
        self.addCleanup(memory.db.close)
        dataset = memory.save_memory('dataset', dict(design={}, background={}, summary={'cells': 10},
                                                     limitations=[]), [])
        # Start at Evidence Discovery using the fixture result table.
        memory.save_memory('analysis', dict(method='fixture', params={}, table=self.results.source), [dataset], ['fixed_de'])
        original = (self.out/self.results.source).read_bytes()
        wrong = 'Gene X is higher across the entire table.'
        corrected = 'Gene X is lower in the cited row for B.'
        expected = wrong
        contexts = []

        def respond(prompt, context, tools, log, budget):
            if context['stage'] == 'evidence':
                log.touch()
                return {'observations': [dict(refs=[1], interpretation=wrong, scope='whole table')]}
            self.assertEqual(context['stage'], 'hypotheses')
            self.assertIn('Never generalize a subset', prompt)
            fact, = context['verified_facts']
            note, = context['model_interpretations']
            self.assertEqual(note['refs'], [fact['id']])
            self.assertEqual(note['content']['interpretation'], expected)
            self.assertNotIn('interpretation', fact)
            self.assertEqual(fact['scope'], 'listed rows only')
            self.assertEqual((fact['verified_row_count'], fact['table_row_count']), (1,3))
            self.assertEqual(fact['rows'][0]['direction'], 'lower_in_case')
            contexts.append((fact, note, tools))
            if note['version'] == 1:
                return dict(candidates=[])
            candidate = dict.fromkeys(('question','interpretation','alternative','prediction',
                                       'validation','falsification','query'), 'fixture')
            return dict(candidates=[dict(candidate, evidence_ids=[note['id']])])

        with patch('biodiscovery.v1_pipeline.Reviewer') as reviewer:
            reviewer.return_value.converse.side_effect = respond
            execute(None, self.out, memory, dataset, None, de)
            fact, note, tools = contexts[0]
            exported, = json.loads((self.out/'evidence.json').read_text())
            self.assertEqual(exported['content'], memory.read_memory(fact['id'])['content'])
            self.assertEqual(exported['model_interpretation'], note)
            report = (self.out/'report.md').read_text()
            self.assertIn('1 行，全表共 3 行', report)
            self.assertIn('模型解释（未经核实，active，版本 1）\n\n' + wrong, report)
            update = dict(interpretation=corrected, reason='Correct direction and scope')
            with self.assertRaisesRegex(ValueError, 'Controller-owned'):
                tools.call('update_memory', dict(memory_id=fact['id'], **update))
            tools.call('update_memory', dict(memory_id=note['id'], **update))
            expected = corrected
            with self.assertRaisesRegex(ValueError, 'Invalid evidence reference'):
                execute(None, self.out, memory, dataset, None, de)
        self.assertEqual(contexts[1][0], fact)
        self.assertEqual(contexts[1][1]['version'], 2)
        self.assertEqual(memory.read_memory(note['id'], 1)['content']['interpretation'], wrong)
        self.assertEqual(memory.read_memory(fact['id'])['version'], 1)
        self.assertEqual((self.out/self.results.source).read_bytes(), original)

    def test_model_write_boundary(self):
        mem=Memory(self.out/'m.sqlite','fixture','run')
        self.addCleanup(mem.db.close)
        registry=Registry()
        register_memory(registry,mem)
        key=mem.save_memory('analysis',{},[])
        with self.assertRaises(ValueError):
            registry.call('update_memory',dict(memory_id=key,interpretation='forged',reason='test'))
        with self.assertRaises(ValidationError):
            registry.call('read_memory',dict(memory_id=key,path='/tmp'))
        with self.assertRaises(KeyError):
            registry.call('save_memory',dict(observation='note',refs=['missing'],tag='limitation'))

    def test_candidates_require_current_evidence(self):
        item={k:'test' for k in ('question','interpretation','alternative','prediction','validation','falsification','query')}
        with self.assertRaises(ValueError):
            validate_candidates([dict(item,evidence_ids=['invalid'])],{'current'})

    def test_retry_after_irrelevant_results(self):
        from biodiscovery.global_discovery import select_papers
        attempts,papers=[],{}
        def select(instruction):
            attempts.append(instruction)
            if len(attempts)==1:
                return dict(keys=[],limits='irrelevant')
            papers['MED/123']={'id':'123'}
            return dict(keys=['MED/123'],limits='fixture')
        self.assertEqual(select_papers(select,attempts,papers)['keys'],['MED/123'])
        self.assertEqual(len(attempts),2)

    def test_collective_duplicate_review(self):
        from biodiscovery.global_discovery import check_duplicates
        items=[dict(question=q) for q in ['same?', 'Same', 'distinct wording']]
        self.assertEqual(check_duplicates(items,dict(duplicate_indices=[2]))['duplicate_indices'],[1,2])
        with self.assertRaises(ValueError):
            check_duplicates(items,dict(duplicate_indices=[3]))
