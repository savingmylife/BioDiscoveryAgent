"""Global observational evidence discovery and cohort hypothesis review."""
import json
from pathlib import Path

from .literature import search_literature
from .research_tools import Registry, register_memory


def discover(output,memory,dataset_id,analysis,results,model,stage):
    registry=Registry()
    register_memory(registry,memory)
    for fn in results.query_tools():
        registry.add(fn)
    dataset=memory.read_memory(dataset_id)['content']
    log=output/'tool_calls.jsonl'
    def ask(prompt,context,tools=registry,budget=4):
        return model.converse(prompt,context,tools,log,budget)
    def working(phase):
        # Include restrictions and negative notes independent of the keyword search.
        alerts=[]
        index=[]
        for row in memory.db.execute("SELECT DISTINCT id FROM records WHERE kind='evidence'"):
            note=memory.read_memory(row['id'])
            if note['tags'] and note['tags'][0].startswith('verified_facts_'):
                index.append(dict(id=note['id'],status=note['status'],refs=note['refs']))
            if note['status']!='active' or set(note['tags']) & {'limitation','contradiction'}:
                alerts.append(note)
        return dict(stage=phase,background=dataset["background"],
                    dataset_summary=dataset['summary'],
                    design=analysis['content']['params'],method=analysis['content']['method'],
                    limitations=dataset['limitations'],alerts=alerts,evidence_index=index,dataset_id=dataset_id)
    summary = results.summary()
    def observations():
        ctx=working('evidence')
        ctx['results'] = summary
        proposal=ask('Explore the supplied results using their declared metrics and query tools. '
                     'Return {"observations":[{"interpretation":"...","refs":[...]}]}. '
                     'Use result references in the format declared in the summary. Look for distinct patterns '
                     'and discordant observations within the cited scope. Up to six patterns, at most ten references each; empty is allowed.',ctx,budget=5)
        records=[]
        for item in proposal['observations']:
            interpretation = item['interpretation']
            if not isinstance(interpretation, str) or not interpretation.strip():
                raise ValueError('Expected a model interpretation')
            records.append(dict(verified_facts=results.verify(item['refs']),
                                model_interpretation=interpretation))
        return dict(records=records)
    bundle=stage('analysis','global_observations',[analysis['id']],observations)
    evidence=[]
    notes={}
    for i,record in enumerate(bundle['content']['records']):
        ev=stage('evidence',f'verified_facts_{i}',[bundle['id']],lambda:record['verified_facts'])
        note=stage('evidence','model_note',[ev['id']],
                   lambda:dict(interpretation=record['model_interpretation']))
        if ev['status']=='active':
            evidence.append(ev)
            notes[ev['id']]=note
    ids={e['id'] for e in evidence}
    def candidates():
        if not ids:
            return dict(candidates=[])
        ctx=working('hypotheses')
        ctx['verified_facts']=[dict(id=e['id'], **e['content']) for e in evidence]
        ctx['model_interpretations']=[note for note in notes.values() if note['status']=='active']
        obj=ask('Generate up to three scientifically distinct hypotheses in Chinese. Cite only IDs from verified_facts. '
                'Interpret each fact using its declared metrics, units and verified scope. Never generalize a subset beyond that scope. '
                'Model interpretations are revisable suggestions, may contradict the facts, and cannot serve as factual support. '
                'Return {"candidates":[{"question":"...","evidence_ids":["..."],"interpretation":"...","alternative":"...","prediction":"...","validation":"...","falsification":"...","query":"English literature terms"}]}. Focus on independent biological replication appropriate to the design.',ctx)
        validate_candidates(obj['candidates'],ids)
        return obj
    # Keep the candidate checkpoint tied to the interpretation versions supplied to the model.
    versions = '_'.join(str(notes[key]['version']) for key in sorted(ids))
    batch=stage('analysis',f'global_candidates_{versions}',list(sorted(ids))+[bundle['id']],candidates)
    items=batch['content']['candidates']
    def distinct():
        if len(items)<2:
            return dict(duplicate_indices=[])
        obj=ask('Review the entire set for scientific redundancy. Return {"duplicate_indices":[zero-based indices to drop],"reason":"..."}. Keep distinct explanations.',items)
        return check_duplicates(items,obj)
    duplicates=stage('critique','set_review',[batch['id']],distinct)['content']
    slots=[]
    for i in range(3):
        if i>=len(items) or i in duplicates['duplicate_indices']:
            slots.append(dict(status='INSUFFICIENT_EVIDENCE',reason=duplicates.get('reason') if i in duplicates['duplicate_indices'] else 'Insufficient distinct supported candidates'))
            continue
        item=items[i]
        hyp=stage('hypothesis',f'candidate_{i}',[batch['id']]+item['evidence_ids'],lambda:item)
        def retrieve():
            tools=Registry()
            papers={}
            attempts=[]
            def search(query:str,limit:int=10,cursor:str='*'):
                """Search Europe PMC in relevance order. Use simple English terms or TITLE_ABS syntax."""
                try:
                    result=search_literature(query,limit,cursor)
                except (OSError,ValueError) as err:
                    attempts.append(dict(query=query,error=str(err)))
                    raise
                attempts.append({k:v for k,v in result.items() if k!='records'})
                summaries=[]
                for rec in result['records']:
                    key=rec['source']+'/'+rec['id']
                    papers[key]=rec
                    summaries.append(dict(key=key,title=rec['title'],excerpt=(rec['abstract'] or '')[:450]))
                return dict(records=summaries,next_cursor=result['next_cursor'])
            def get_literature_details(key:str):
                """Read full available bibliographic abstract for a retrieved source/id."""
                return papers[key]
            for fn in (search,get_literature_details):
                tools.add(fn)
            def select(instruction):
                return ask(instruction,item,tools,6)
            obj=select_papers(select,attempts,papers)
            return dict(records=[papers[k] for k in obj['keys']],attempts=attempts,limits=obj.get('limits'),
                        status='retrieved' if obj['keys'] else ('search_failed' if all('error' in a for a in attempts) else 'no_relevant_records'))
        lit=stage('literature',f'papers_{i}',[hyp['id']],retrieve)
        for cycle in range(2):
            ctx=working('scientific_review')
            ctx.update(candidate=hyp['content'],evidence=[memory.read_memory(k) for k in hyp['content']['evidence_ids']],
                       literature=lit['content'])
            def criticize():
                obj=ask((Path(__file__).parent/'prompts/scientific_critic_v11.txt').read_text(),ctx)
                if obj.get('verdict') not in {'APPROVE_FOR_TESTING','REVISE','REJECT','INSUFFICIENT_EVIDENCE'} or not all(obj.get(k) for k in ('literature','statistics','biology','data_support','study_value')):
                    raise ValueError('Incomplete critique')
                return obj
            crit=stage('critique',f'critic_{i}_{cycle}',[hyp['id'],lit['id']],criticize)
            verdict=crit['content']['verdict']
            if cycle or verdict!='REVISE':
                break
            def revise():
                obj=ask('Revise this candidate in response to the critique. Return exactly the same candidate fields and retain valid evidence_ids.',dict(candidate=hyp['content'],critique=crit['content']))
                validate_candidates([obj],set(hyp['content']['evidence_ids']))
                return obj
            hyp=stage('hypothesis',f'revision_{i}',[hyp['id'],crit['id']],revise)
        slots.append(dict(hypothesis=hyp,critique=crit,literature=lit,status=verdict))
    evidence = [dict(ev, model_interpretation=memory.read_memory(notes[ev['id']]['id'])) for ev in evidence]
    for file,obj in [('evidence.json',evidence),('hypotheses.json',slots),('overview.json',summary['overview'])]:
        (output/file).write_text(json.dumps(obj,ensure_ascii=False,indent=2))
    from .run_report import write_report
    write_report(output,model.model,slots,evidence)


def validate_candidates(items,ids):
    if not isinstance(items,list) or len(items)>3:
        raise ValueError('Invalid candidate count')
    for item in items:
        if not all(isinstance(item.get(k),str) and item[k].strip() for k in ('question','interpretation','alternative','prediction','validation','falsification','query')):
            raise ValueError('Missing candidate fields')
        if not isinstance(item.get('evidence_ids'),list) or not item['evidence_ids'] or not set(item['evidence_ids'])<=ids:
            raise ValueError('Invalid evidence reference')

def select_papers(select,attempts,papers):
    instruction = ('Use search to retrieve papers and get_literature_details to inspect promising abstracts. '
                   'Return {"keys":["source/id"],"limits":"..."} for directly relevant records only.')
    for attempt in range(2):
        previous = len(attempts)
        obj = select(instruction)
        keys = obj.get('keys')
        if not isinstance(keys,list) or any(k not in papers for k in keys):
            raise ValueError('Unverified literature citation')
        if len(attempts)>previous and keys:
            return obj
        instruction = ('Search again using a different, shorter query or alternative explanation. '
                       'Select only relevant papers. Return {"keys":[],"limits":"..."} if still insufficient.')
    if not attempts:
        raise ValueError('Model never searched for literature')
    return dict(keys=[],limits=obj.get('limits'))

def check_duplicates(items,review):
    """Keep the earliest occurrence of identical questions in addition to semantic review."""
    flagged = review['duplicate_indices']
    if not isinstance(flagged,list) or any(type(i) is not int or not 0<=i<len(items) for i in flagged):
        raise ValueError('Invalid duplicate index')
    seen=set()
    excluded=set(flagged)
    for i,item in enumerate(items):
        question=' '.join(item['question'].casefold().split()).rstrip('?.？。')
        if question in seen:
            excluded.add(i)
        else:
            seen.add(question)
    return dict(review,duplicate_indices=sorted(excluded))
