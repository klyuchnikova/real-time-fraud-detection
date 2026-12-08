import csv
import json
from pathlib import Path

from metrics import summarize, throughput

root = Path('results')
fields = ['ttft_ms', 'tpot_ms', 'latency_ms', 'tokens_s']
cases = {'base': (128, 1), 'long': (128, 1), 'output': (512, 1),
         'pair': (128, 2), 'triple': (128, 3)}
raw = [json.loads(s) for s in (root/'raw.jsonl').read_text().splitlines()]
assert len(raw) == 129
summary, concurrency, memory, cache = [], [], [], []


def save(name, rows):
    with (root/f'{name}.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator='\n')
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 5) if isinstance(v, float) else v for k, v in row.items()})


for config in 'ABC':
    data = [r for r in raw if r['config'] == config]
    for case, (count, n) in cases.items():
        rows = [r for r in data if r['case'] == case]
        assert len(rows) == n*5 and len({r['input'] for r in rows}) == 1
        assert all(r['output'] == count and r['parallel'] == n and not r['reused'] for r in rows)
        groups = []
        for rep in range(1, 6):
            batch = [r for r in rows if r['rep'] == rep]
            assert sorted(r['slot'] for r in batch) == list(range(n))
            assert max(r['start'] for r in batch) < min(r['first'] for r in batch)
            groups.append(dict(throughput=throughput(batch)))
        key = dict(config=config, case=case, input=rows[0]['input'], output=count, parallel=n)
        summary.append(dict(**key, **summarize(rows, fields)))
        if case in ('base', 'pair', 'triple'):
            concurrency.append(dict(**key, **summarize(rows, fields, True),
                                    **summarize(groups, ['throughput'])))
        if case in ('base', 'long'):
            memory.append(dict(**key, **summarize(rows, ['rss_mib', 'vram_mib'])))
    runs = [r for r in data if r['case'] == 'cache']
    assert [r['rep'] for r in runs] == [1, 2, 3]
    for r in runs:
        assert (r['reused'] > 0) == (r['rep'] > 1)
        cache.append({k: r[k] for k in ['config', 'rep', 'input', 'evaluated', 'reused', *fields]})

for name, rows in [('summary', summary), ('concurrency', concurrency), ('memory', memory), ('cache', cache)]:
    save(name, rows)


def pair(r, key):
    return f"{r[key+'_mean']:.2f} / {r[key+'_median']:.2f}"


def table(headers, rows):
    lines = [headers, ['---']*len(headers), *rows]
    return '\n'.join('| ' + ' | '.join(map(str, line)) + ' |' for line in lines)


sections = [
    ('Основная сетка', table(['Ряд', 'Вход', 'Выход', 'Запросы', 'TTFT, мс', 'TPOT, мс',
                               'Полное время, мс', 'Ток/с'],
                              [[r['config'], r['input'], r['output'], r['parallel'],
                                *[pair(r, k) for k in fields]] for r in summary])),
    ('Конкурентность', table(['Ряд', 'Запросы', 'TTFT p50 / p95, мс', 'TPOT p50 / p95, мс',
                              'Полное время p50 / p95, мс', 'Суммарно, ток/с'],
                             [[r['config'], r['parallel'],
                               *[f"{r[k+'_p50']:.2f} / {r[k+'_p95']:.2f}" for k in fields[:3]],
                               pair(r, 'throughput')] for r in concurrency])),
    ('Память процесса после запроса', table(['Ряд', 'Вход', 'RSS, МиБ', 'VRAM, МиБ'],
                                            [[r['config'], r['input'], pair(r, 'rss_mib'),
                                              pair(r, 'vram_mib')] for r in memory])),
    ('Повтор длинного промпта', table(['Ряд', 'Повтор', 'Обработано', 'Из кеша', 'TTFT, мс', 'Полное время, мс'],
                                     [[r['config'], r['rep'], r['evaluated'], r['reused'],
                                       round(r['ttft_ms'], 2), round(r['latency_ms'], 2)] for r in cache]))]
tables = '\n\n'.join(f'### {title}\n\n{body}' for title, body in sections)
readme = Path('README.md')
before, after = readme.read_text().split('## Замеры\n', 1)
readme.write_text(before+'## Замеры\n\n'+tables+'\n\n## Разбор\n'+after.split('## Разбор\n', 1)[1])


def chart(name, panels):
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="940" height="360" viewBox="0 0 940 360">',
           '<rect width="940" height="360" rx="14" fill="#f6f8fb"/>',
           '<g font-family="DejaVu Sans,sans-serif" font-size="15" fill="#17293e">']
    colors = ['#146e75', '#4858b8', '#b95829']
    for i, label in enumerate(['A · Q4 / f16', 'B · Q4 / q8', 'C · Q8 / f16']):
        x = 220+i*190
        svg.append(f'<circle cx="{x}" cy="329" r="6" fill="{colors[i]}"/><text x="{x+14}" y="334">{label}</text>')
    for j, (title, key, dataset, labels) in enumerate(panels):
        x = 24+j*465
        svg.append(f'<text x="{x}" y="35" font-size="18" font-weight="bold">{title}</text>')
        maximum = max(r[key] for r in dataset)
        for group, label in enumerate(labels):
            step = 430/len(labels)
            center = x+step*(group+.5)
            svg.append(f'<text x="{center}" y="292" text-anchor="middle">{label}</text>')
            for i in range(3):
                v = dataset[i*len(labels)+group][key]
                h = v/maximum*185
                pos = center+(i-1)*46
                svg.append(f'<rect x="{pos-19}" y="{266-h}" width="38" height="{h}" rx="3" fill="{colors[i]}"/>')
                svg.append(f'<text x="{pos}" y="{258-h}" font-size="12" text-anchor="middle">{v:.1f}</text>')
    Path(f'figures/{name}.svg').write_text('\n'.join(svg+['</g></svg>']))


Path('figures').mkdir(exist_ok=True)
contexts = [r for r in summary if r['case'] in ('base', 'long')]
lengths = [str(r['input'])+' ток.' for r in contexts[:2]]
chart('context', [('До первого токена, мс', 'ttft_ms_median', contexts, lengths),
                  ('Время на токен, мс', 'tpot_ms_median', contexts, lengths)])
chart('parallel', [('Суммарная скорость, ток/с', 'throughput_median', concurrency, ['1', '2', '3']),
                   ('Задержка p95, мс', 'latency_ms_p95', concurrency, ['1', '2', '3'])])
chart('quant', [('Скорость генерации, ток/с', 'tokens_s_median', contexts, lengths),
                ('Видеопамять, МиБ', 'vram_mib_median', memory, lengths)])
