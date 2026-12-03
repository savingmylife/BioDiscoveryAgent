"""Allowlisted research tools, scoped to one run's artifacts."""
import inspect
from pathlib import Path

import pandas as pd
from jsonschema import validate


class Registry:
    def __init__(self):
        self.functions = {}
        self.schemas = []

    def add(self, fn):
        types = {str:"string", int:"integer", float:"number", list:"array"}
        props, required = {}, []
        for key, p in inspect.signature(fn).parameters.items():
            props[key] = {"type":types[p.annotation]}
            if p.annotation is list:
                props[key]["items"] = {"type":"string"}
            if p.default is inspect.Parameter.empty:
                required.append(key)
        schema = dict(type="object",properties=props,required=required,additionalProperties=False)
        self.schemas.append(dict(name=fn.__name__,description=fn.__doc__ or fn.__name__,input_schema=schema))
        self.functions[fn.__name__] = (fn,schema)

    def call(self,name,args):
        fn,schema = self.functions[name]
        validate(args,schema)
        return fn(**args)


def register_memory(tools, memory):
    def save_memory(observation:str, refs:list, tag:str):
        """Save an interpretive note; refs must be IDs from this run."""
        for key in refs:
            memory.read_memory(key)
        if tag not in {'observation','contradiction','limitation'} or not observation.strip():
            raise ValueError('Invalid note or tag')
        return memory.save_memory('evidence',dict(interpretation=observation),refs,['model_note',tag])

    def update_memory(memory_id:str, interpretation:str, reason:str, status:str="active"):
        """Revise a model-authored interpretation only."""
        if 'model_note' not in memory.read_memory(memory_id)['tags']:
            raise ValueError('Controller-owned record')
        if status not in {"active","invalid","superseded"}:
            raise ValueError("Invalid note status")
        return memory.update_memory(memory_id,dict(content=dict(interpretation=interpretation),status=status),reason)

    def read_memory(memory_id:str):
        return memory.read_memory(memory_id)

    def search_memory(query:str,limit:int=10):
        return memory.search_memory(query,limit=limit)

    def list_memory(kind:str,limit:int=10):
        return memory.list_memory(kind,limit)

    for fn in (save_memory,update_memory,read_memory,search_memory,list_memory):
        tools.add(fn)


def result_page(frame, source, limit, offset=0):
    if not 1 <= limit <= 200 or offset < 0:
        raise ValueError('Expected limit 1..200 and nonnegative offset')
    page = frame.iloc[offset:offset+limit]
    items = page.astype(object).where(page.notna(), None).to_dict('records')
    return dict(total=len(frame), returned=len(items), offset=offset,
                truncated=offset+len(items)<len(frame), source=source, records=items)


class Results:
    """Results of the fixed donor-level differential expression Skill."""
    metrics = {
        'effect': {'meaning': 'Case minus control mean expression', 'unit': 'log2(CPM + 1)'},
        'p': {'meaning': 'Two-sided Welch test P value', 'unit': 'dimensionless'},
        'fdr': {'meaning': 'BH-adjusted P value across all tested genes and cell types', 'unit': 'dimensionless'},
        'cases': {'meaning': 'Eligible case replicates', 'unit': 'donors'},
        'controls': {'meaning': 'Eligible control replicates', 'unit': 'donors'},
    }

    def __init__(self, output, source='all_tested_genes.csv.gz'):
        self.output = Path(output)
        self.source = source
        self.table = pd.read_csv(self.output/self.source, float_precision='round_trip',
                                 dtype={k: str for k in ('gene', 'gene_id', 'cell_type')},
                                 keep_default_na=False, na_values={k: [''] for k in ('p', 'fdr', 'effect', 'welch_t')})
        if 'welch_t' in self.table:
            self.metrics = dict(self.metrics, welch_t=dict(meaning='Case-minus-control Welch statistic',
                                                           unit='dimensionless'))
        self.table.index.name = 'row'
        self.table = self.table.reset_index()

    def summary(self):
        fields = ['row','cell_type','gene_id','gene','effect','p','fdr','cases','controls']
        significant = self.table.loc[self.table.fdr.le(.05), fields]
        return dict(overview=self.get_deg_overview(), columns=fields, metrics=self.metrics,
                    significant=significant.values.tolist(), fdr_threshold=0.05,
                    references='Use zero-based integer row IDs from the result table.')

    def query_tools(self):
        return (self.query_degs, self.get_deg_overview, self.get_gene_across_celltypes,
                self.get_sample_expression)

    page = staticmethod(result_page)

    def get_deg_overview(self):
        t=self.table
        groups=t.assign(up=(t.fdr<=.05)&(t.effect>0),down=(t.fdr<=.05)&(t.effect<0)).groupby('cell_type')
        stats=groups.agg(cases=('cases','first'),controls=('controls','first'),rows=('row','size'),
                         up=('up','sum'),down=('down','sum')).reset_index()
        return self.page(stats,self.source,200)

    def query_degs(self,cell_type:str='',max_fdr:float=1,offset:int=0,limit:int=25):
        """Page tested genes ordered by FDR. Row is a stable zero-based record index."""
        t=self.table
        if not 0 <= max_fdr <= 1:
            raise ValueError('Invalid FDR')
        keep=t.fdr.le(max_fdr) if max_fdr<1 else pd.Series(True,index=t.index)
        if cell_type:
            keep &= t.cell_type.eq(cell_type)
        return self.page(t[keep].sort_values(['fdr','row']),self.source,limit,offset)

    def get_gene_across_celltypes(self,gene:str):
        t=self.table
        return self.page(t[t.gene.eq(gene)|t.gene_id.eq(gene)],self.source,200)

    def get_sample_expression(self,row:int):
        """Return donor-level log2(CPM+1) for a result row."""
        r=self.verify([row])['rows'][0]
        data=pd.read_csv(self.output/r['sample_file'], dtype={0: str}, keep_default_na=False)
        data=data.set_index(data.columns[0]).loc[r['gene_id']]
        return self.page(data.rename('expression').rename_axis('donor').reset_index(),r['sample_file'],200)

    def verify(self,rows):
        """Read the cited rows and derive facts for the fixed case-minus-control contrast."""
        if not isinstance(rows, list) or not rows or any(type(i) is not int or not 0<=i<len(self.table) for i in rows):
            raise ValueError('Invalid evidence row reference')
        selected = self.table.iloc[list(dict.fromkeys(rows))]
        facts = selected.astype(object).where(selected.notna(), None).to_dict('records')
        for fact in facts:
            effect = fact['effect']
            if effect is None:
                direction = 'undefined'
            elif effect > 0:
                direction = 'higher_in_case'
            elif effect < 0:
                direction = 'lower_in_case'
            else:
                direction = 'equal'
            fact['direction'] = direction
            fact['significant'] = None if fact['fdr'] is None else fact['fdr'] <= 0.05
        return dict(source=self.source, scope='listed rows only', verified_row_count=len(facts),
                    table_row_count=len(self.table), fdr_threshold=0.05, metrics=self.metrics, rows=facts)
