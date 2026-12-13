import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

root = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((root / path).read_text())


defs = read('contracts/domain.json')['$defs']


def validate(name, value):
    schema = {'$defs': defs, '$ref': '#/$defs/' + name}
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)


def unique(values):
    assert len(set(values)) == len(values), values
    return set(values)


game = read('game/beacon.v6.json')
validate('Adventure', game)
validate('Adventure', read('game/backrooms.v5.json'))
validate('Adventure', read('game/backrooms.v6.json'))
validate('Adventure', read('game/backrooms.v7.json'))
validate('Adventure', read('game/backrooms.v8.json'))
validate('Adventure', read('game/backrooms.v9.json'))
validate('Adventure', read('game/backrooms.v10.json'))
scenes = unique([s['id'] for s in game['scenes']])
facts, items, endings = (unique(game[k]) for k in ('facts', 'items', 'endings'))
state = game['initial']
assert state['scene'] in scenes and set(state['items']) <= items and set(state['facts']) <= facts
assert state['ending'] is None
assert set(game['ending_descriptions']) == endings
for scene in game['scenes']:
    assert all(o['fact'] in facts for o in scene.get('observations', []) + scene.get('details', []))
    unique([(a['id'], a['target']) for a in scene['actions']])
    for action in scene['actions']:
        assert action['item'] is None or action['item'] in items
        assert set(action['requires'] + action.get('unless', [])) <= facts
        for effect in (action['success'], action['failure']):
            assert effect['scene'] in scenes and set(effect['add_facts']) <= facts
            assert effect['ending'] is None or effect['ending'] in endings
unique([c['id'] for c in game['chunks']])
for chunk in game['chunks']:
    assert chunk['scene'] is None or chunk['scene'] in scenes
    assert set(chunk['requires']) <= facts
examples = {}
for path in (root / 'contracts/examples').glob('*.json'):
    examples[path.stem] = read(path)
    validate(path.stem, examples[path.stem])
run, turn, job, outcome = (examples[k] for k in ('Run', 'Turn', 'Job', 'Outcome'))
assert run['adventure'] == game['id'] and run['revision'] == game['version'] and run['state'] == state
assert turn['run_id'] == run['run_id'] == job['run_id'] and job['turn_id'] == turn['turn_id']
assert turn['base_version'] == run['version'] and turn['input'] == examples['Input']
assert job['kind'] == 'interpret' and turn['input']['mode'] == 'action'
choice = examples['Intent']
assert choice == turn['proposal']['choice']
scene = next(s for s in game['scenes'] if s['id'] == state['scene'])
action = next(a for a in scene['actions'] if (a['id'], a['target']) == (choice['action'], choice['target']))
assert action['dc'] == turn['proposal']['dc'] and action['label'] == turn['proposal']['label']
assert outcome['total'] == outcome['die'] + state['dex'] and outcome['bonus'] == state['dex']
assert outcome['success'] == (outcome['total'] >= action['dc'])
assert outcome['effect'] == action['success' if outcome['success'] else 'failure']
assert set(examples['Answer']['sources']) <= {c['id'] for c in game['chunks'] if c['scene'] in (None, state['scene']) and set(c['requires']) <= set(state['facts'])}
api = read('api/openapi.json')
ops = []
for path, methods in api['paths'].items():
    for method, op in methods.items():
        ops.append(op['operationId'])
        assert {k[1:-1] for k in path.split('/') if k.startswith('{')} == {p['name'] for p in op['parameters'] if p['in'] == 'path'}
        assert any(p['name'] == 'Idempotency-Key' for p in op['parameters']) == (method == 'post' and path.startswith('/runs'))
        for body in [*op['responses'].values(), *([op['requestBody']] if 'requestBody' in op else [])]:
            if 'content' not in body:
                assert op['operationId'] == 'logout'
                continue
            if 'application/octet-stream' in body['content']:
                assert op['operationId'] == 'transcribeSpeech' and body is op['requestBody']
                continue
            link = body['content']['application/json']['schema']['$ref']
            file, name = link.split('#/$defs/')
            assert name in read(root / 'api' / file)['$defs']
unique(ops)
print(f'{len(defs)} типов, {len(ops)} HTTP-операций, {len(examples)} примеров. Ход согласован.')

scene_by_id = {s['id']: s for s in game['scenes']}
pending = [(state['scene'], frozenset(state['facts']), frozenset(state['items']))]
visited = set()
finals = set()
while pending:
    position, opened, carried = pending.pop()
    if (position, opened, carried) in visited:
        continue
    visited.add((position, opened, carried))
    legal = [a for a in scene_by_id[position]['actions']
             if set(a['requires']) <= opened and not set(a.get('unless', [])) & opened
             and a['item'] in [None, *carried]]
    assert legal, position
    for a in legal:
        for effect in ([a['success']] if a['dc'] is None else [a['success'], a['failure']]):
            assert set(effect.get('add_items', []) + effect.get('remove_items', [])) <= items
            if effect['ending']:
                finals.add(effect['ending'])
            else:
                pending.append((effect['scene'], opened.union(effect['add_facts']),
                                carried.union(effect.get('add_items', [])).difference(effect.get('remove_items', []))))
assert finals == endings and {pos for pos, _, _ in visited} == scenes
print('Все сцены и оба финала достижимы.')
request = read('inference/interpret.example.json')
Draft202012Validator(request['json_schema']).validate(choice)
prompt_body = request['prompt'].split('<|im_start|>user\n')[1].split('<|im_end|>')[0]
payload = json.loads(prompt_body)
assert payload['text'] == turn['input']['text']
assert dict(**choice, label=action['label']) in payload['choices']
edges = read('worker/transitions.json')
statuses = {variant['properties']['status']['enum'][0] for variant in defs['Turn']['oneOf']}
assert {s for e in edges for s in (e['from'], e['to'])} == statuses
assert [e['event'] for e in edges if e['changes_world']] == ['confirm']
