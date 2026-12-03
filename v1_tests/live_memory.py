"""Run save and recall in separate interpreter processes with no chat history."""
import json
import sys
from pathlib import Path
from biodiscovery.memory import Memory
from biodiscovery.research_tools import Registry,register_memory
from biodiscovery.v1_model import Reviewer


def main(mode):
    out=Path('outputs/v1_1-memory-probe')
    out.mkdir(parents=True,exist_ok=True)
    memory=Memory(out/'memory.sqlite','fixture','tool-probe')
    registry=Registry()
    register_memory(registry,memory)
    log=out/(mode+'.jsonl')
    start=log.stat().st_size if log.exists() else 0
    prompt=('Use save_memory now to save the observation "fixture recovery label Quartz" with no refs and tag observation. Return its ID.'
            if mode=='save' else 'Use search_memory to find the fixture recovery label and read_memory to retrieve the full record. Return JSON with the stored label.')
    answer=Reviewer().converse(prompt,{},registry,log,4)
    with log.open('rb') as f:
        f.seek(start)
        events=[json.loads(line) for line in f]
    calls={e['tool'] for e in events if 'tool' in e and 'error' not in e['result']}
    assert ({'save_memory'} if mode=='save' else {'search_memory','read_memory'})<=calls
    if mode=='recall':
        assert 'quartz' in json.dumps(answer).lower()
    print(mode, sorted(calls))


if __name__=='__main__':
    main(sys.argv[1])
