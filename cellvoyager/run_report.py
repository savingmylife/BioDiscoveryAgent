"""Render the evidence chain and endpoint-reported usage from a completed run."""
import json


def write_report(output, model, slots, evidence):
    events=[json.loads(line) for line in (output/'tool_calls.jsonl').read_text().splitlines()]
    usage=[event['usage'] for event in events if 'usage' in event]
    sections=['# V1.1 科研探索报告',f'模型 {model}。共 {len(evidence)} 组已核实事实。']
    for ev in evidence:
        facts = ev['content']
        sections.extend([f"### Evidence {ev['id']}", f"来源 {facts['source']}。核实范围 {facts['scope']}。"])
        if 'verified_row_count' in facts and 'table_row_count' in facts:
            sections.append(f"已核实 {facts['verified_row_count']} 行，全表共 {facts['table_row_count']} 行。")
        for name, metric in facts['metrics'].items():
            sections.append(f"{name} · {metric['meaning']}（{metric['unit']}）")
        for row in facts['rows']:
            sections.append(' · '.join(f'{field} = {value}' for field, value in row.items()))
        note = ev['model_interpretation']
        sections.append(f"模型解释（未经核实，{note['status']}，版本 {note['version']}）")
        sections.append(note['content']['interpretation'])
    for i,slot in enumerate(slots,1):
        sections.append(f"## 候选 {i} · {slot['status']}")
        if 'hypothesis' not in slot:
            sections.append(slot['reason'])
            continue
        for k,v in slot['hypothesis']['content'].items():
            sections.append(f'**{k}** {v}')
        for k,v in slot['critique']['content'].items():
            sections.append(f'**{k}** {v}')
        for rec in slot['literature']['content']['records']:
            sections.append(f"- [{rec['title']}]({rec['url']})")
    stats=dict(responses_logged=len(usage),tools_logged=sum('tool' in e for e in events),
               input_tokens=sum(u['input_tokens'] for u in usage),
               output_tokens=sum(u['output_tokens'] for u in usage),billed_cost=None)
    (output/'usage.json').write_text(json.dumps(stats,indent=2))
    (output/'report.md').write_text('\n\n'.join(sections)+'\n')
