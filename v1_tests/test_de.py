import tempfile
import unittest
from pathlib import Path

import anndata
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

from biodiscovery.differential_expression import run_skill


class FixedSkillTest(unittest.TestCase):
    def test_independent_unit_direction_and_pairing(self):
        rng = np.random.default_rng(17)
        groups = np.repeat(['case','control'], 60)
        counts = rng.poisson(5, (120,3))
        counts[groups == 'case',0] += 8
        obs = pd.DataFrame(dict(group=groups, donor=np.repeat(list('abcdef'),20), cell='T'),
                           index=[str(i) for i in range(120)])
        data = anndata.AnnData(csr_matrix(counts), obs=obs, var=pd.DataFrame({'feature_name':list('ABC')},index=list('abc')))
        data.raw = data
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            path = out/'fixture.h5ad'
            data.write_h5ad(path)
            args = (path,out,'cell','group','donor','case','control')
            result = run_skill(*args)
            self.assertEqual(result.cases.tolist(),[3]*3)
            self.assertGreater(result.iloc[0].effect,0)
            pd.testing.assert_frame_equal(result,run_skill(*args))
            data.obs.iloc[-1,data.obs.columns.get_loc('donor')] = 'a'
            data.write_h5ad(path)
            with self.assertRaisesRegex(ValueError,'unpaired'):
                run_skill(*args)
