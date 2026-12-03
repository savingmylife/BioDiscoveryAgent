"""Validate persisted row references and independent retrieval/critique checkpoints."""
import argparse
import json
from pathlib import Path
import sqlite3
import numpy as np
import pandas as pd


def verify(output):
    table = pd.read_csv(output/'all_tested_genes.csv.gz').set_index(['cell_type','gene_id'])
    slots = json.loads((output/'hypotheses.json').read_text())
    conn = sqlite3.connect(output/'memory.sqlite')
    def record(key):
        return json.loads(conn.execute('SELECT body FROM records WHERE id=? ORDER BY version DESC LIMIT 1',(key,)).fetchone()[0])
    if len(slots) != 3 or not table.index.is_unique:
        raise ValueError('Invalid slot count or duplicate statistical rows')
    for slot in slots:
        if 'hypothesis' not in slot:
            assert slot['status'] == 'INSUFFICIENT_EVIDENCE'
            continue
        ev = record(slot['evidence']['id'])['content']['row']
        row = table.loc[(ev['cell_type'],ev['gene_id'])]
        np.testing.assert_allclose(row[['effect','p','fdr']].astype(float),[ev[k] for k in ('effect','p','fdr')])
        papers = record(slot['literature_id'])['content']['records']
        assert all(p['id'] and p['url'] and p['title'] for p in papers)
        critique = record(slot['critique']['id'])
        assert slot['hypothesis']['id'] in critique['refs']
        print(slot['panel'],slot['status'],ev['cell_type'],ev['gene'],len(papers))
    conn.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    verify(parser.parse_args().output)
