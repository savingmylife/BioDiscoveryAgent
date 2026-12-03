"""Bounded, checkpointed analysis with an explicit statistical design."""
from .v1_model import Reviewer


def execute(path, output, memory, dataset_id, fingerprint, skill):
    params = memory.read_memory(dataset_id)['content']['design']

    def stage(kind, label, refs, action):
        for old in memory.search_memory(label, kind, 100):
            if old['tags'] == [label] and old['refs'] == refs:
                return old
        value = action()
        key = memory.save_memory(kind, value, refs, [label])
        return memory.read_memory(key)

    def compute():
        try:
            metadata = skill.compute(path, output, params, fingerprint)
        except Exception as error:
            memory.save_memory('analysis', dict(params=params, reason=str(error)),
                               [dataset_id], [f'fixed_{skill.SKILL_ID}_failed'])
            raise
        return dict(metadata, params=params, skill=skill.SKILL_ID, skill_version=skill.VERSION)
    analysis = stage('analysis', f'fixed_{skill.SKILL_ID}', [dataset_id], compute)
    results = skill.open_results(output, analysis['content'])
    from .global_discovery import discover
    discover(output, memory, dataset_id, analysis, results, Reviewer(), stage)
