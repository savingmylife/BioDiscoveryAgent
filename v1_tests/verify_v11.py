"""Audit persisted V1.1 artifacts without making model calls."""
import argparse
import json
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd


def verify(path):
    table=pd.read_csv(path/'all_tested_genes.csv.gz')
    evidence=json.loads((path/'evidence.json').read_text())
    slots=json.loads((path/'hypotheses.json').read_text())
    assert len(slots)==3
    ids={ev['id'] for ev in evidence}
    with sqlite3.connect(path/'memory.sqlite') as db:
        for ev in evidence:
            assert ev['content']['scope']=='listed rows only'
            assert db.execute('SELECT COUNT(*) FROM records WHERE id=?',(ev['id'],)).fetchone()[0]>=1
            for r in ev['content']['rows']:
                origin=table.iloc[r['row']]
                assert r['gene_id']==origin.gene_id and r['cell_type']==origin.cell_type
                for metric in ('effect','p','fdr'):
                    np.testing.assert_allclose(r[metric],origin[metric],atol=1e-15)
        for slot in slots:
            if 'hypothesis' not in slot:
                assert slot['status']=='INSUFFICIENT_EVIDENCE' and slot['reason']
                continue
            assert set(slot['hypothesis']['content']['evidence_ids'])<=ids
            assert slot['hypothesis']['id'] in slot['critique']['refs']
            assert slot['literature']['id'] in slot['critique']['refs']
            assert slot['status']==slot['critique']['content']['verdict']
            for paper in slot['literature']['content']['records']:
                assert paper['id'] and paper['url'].startswith('https://europepmc.org/')
    print(f'{len(evidence)} evidence records and {len(slots)} slots verified')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    verify(parser.parse_args().output)
