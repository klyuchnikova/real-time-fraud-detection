import argparse
import json
import os
import platform
import subprocess as sp
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from time import perf_counter, sleep
from urllib.request import urlopen

from metrics import timing, throughput

configs = {'A': ('Q4_K_M', 'f16'), 'B': ('Q4_K_M', 'q8_0'), 'C': ('Q8_0', 'f16')}
grid = [('base', 128, 1), ('long', 128, 1), ('output', 512, 1),
        ('pair', 128, 2), ('triple', 128, 3), ('cache', 128, 1)]
url = 'http://127.0.0.1:18777/'
engine = next(Path('.engine').rglob('llama-server'))
os.environ['LD_LIBRARY_PATH'] = ':'.join(sorted({str(p.parent.resolve()) for p in Path('.engine').rglob('*.so*')}))
os.environ['NO_PROXY'] = '127.0.0.1'


def command(config):
    quant, kv = configs[config]
    return [str(engine), '-m', f'models/Qwen3-4B-{quant}.gguf', '-ngl', 'all',
            '-ctk', kv, '-ctv', kv, '-fa', 'on', '-np', '3', '-c', '12288',
            '--port', '18777', '--cache-ram', '0', '-lv', '4']


@contextmanager
def server(config, folder):
    log = folder / f'{config}.log'
    with log.open('w') as stream:
        proc = sp.Popen(command(config), stdout=stream, stderr=stream)
        try:
            for _ in range(600):
                if proc.poll() is not None:
                    raise RuntimeError(log.read_text()[-1500:])
                try:
                    with urlopen(url+'health', timeout=1) as res:
                        if res.status == 200:
                            break
                except OSError:
                    sleep(.2)
            else:
                raise TimeoutError(log)
            lines = [line.split(' I ', 1)[-1] for line in log.read_text().splitlines()
                     if any(key in line for key in ('offloaded ', 'flash_attn ', 'CUDA0 KV buffer', 'n_ctx_slot ='))]
            assert any('offloaded 37/37' in line for line in lines), lines
            assert any('flash_attn' in line and 'enabled' in line for line in lines), lines
            (folder / f'{config}.txt').write_text('\n'.join(lines)+'\n')
            yield proc.pid
        finally:
            proc.terminate()
            proc.wait(timeout=30)


def post(path, **data):
    return urlopen(url+path, json.dumps(data).encode(), timeout=120)


def prompt(name):
    text = Path(f'prompts/{name}.txt').read_text().strip()
    content = f'<|im_start|>user\n{text}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n'
    with post('tokenize', content=content, parse_special=True, add_special=False) as res:
        return json.load(res)['tokens']


def request(slot, barrier, tokens, count, cache):
    barrier.wait(timeout=10)
    start = perf_counter()
    stamps = []
    indices = []
    with post('completion', prompt=tokens, n_predict=count, temperature=0,
              stream=True, return_tokens=True, ignore_eos=True, cache_prompt=cache,
              id_slot=slot) as res:
        for line in res:
            if not line.startswith(b'data:'):
                continue
            stamp = perf_counter()
            event = json.loads(line[5:])
            if event.get('stop'):
                break
            if event.get('tokens_predicted', 0) > 0:
                stamps.append(stamp)
                indices.append(event["tokens_predicted"])
    end = perf_counter()
    t = event['timings']
    if not stamps or indices[0] != 1 or indices[-1] != count or t['predicted_n'] != count:
        raise ValueError((len(stamps), t))
    return dict(slot=slot, start=start, end=end, first=stamps[0], last=stamps[-1],
                input=len(tokens), events=len(stamps), output=count, evaluated=t['prompt_n'],
                reused=t['cache_n'], **timing(start, stamps[0], stamps[-1], end, count))


def memory(pid):
    rss = next(line for line in Path(f'/proc/{pid}/status').read_text().splitlines()
               if line.startswith('VmRSS:'))
    apps = sp.check_output(['nvidia-smi', '--query-compute-apps=pid,used_memory',
                            '--format=csv,noheader,nounits'], text=True)
    vram = next(int(row.split(',')[1]) for row in apps.splitlines() if row.startswith(f'{pid},'))
    return dict(rss_mib=int(rss.split()[1])/1024, vram_mib=vram)


def run(config, folder, pilot):
    with server(config, folder) as pid, ThreadPoolExecutor(3) as pool, (folder/'raw.jsonl').open('a') as out:
        short, long = prompt('short'), prompt('long')
        print(config, len(short), len(long), flush=True)
        assert 80 <= len(short) <= 125 and 2000 <= len(long) <= 3584
        request(0, Barrier(1), short, 32, False)
        for case, count, parallel in grid:
            tokens = long if case in ('long', 'cache') else short
            repeats = 3 if case == 'cache' else 1 if pilot else 5
            for rep in range(1, repeats+1):
                barrier = Barrier(parallel)
                futures = [pool.submit(request, i, barrier, tokens, count, case == 'cache' and rep > 1)
                           for i in range(parallel)]
                rows = [f.result() for f in futures]
                assert max(r['start'] for r in rows) < min(r['first'] for r in rows)
                mem = memory(pid)
                for row in rows:
                    assert (row['reused'] > 0) == (case == 'cache' and rep > 1), row
                    row.update(config=config, case=case, rep=rep, parallel=parallel,
                               throughput=throughput(rows), **mem)
                    print(json.dumps(row), file=out, flush=True)
                print(config, case, rep, round(rows[0]['ttft_ms'], 2), rows[0]['reused'], mem, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--pilot', action='store_true')
    parser.add_argument('--configs', default='ABC')
    args = parser.parse_args()
    folder = Path('pilot' if args.pilot else 'results')
    folder.mkdir(exist_ok=True)
    env = dict(platform=platform.platform(), python=platform.python_version(),
               cpu=next(s.split(':')[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines()
                        if s.startswith('model name')), ram=Path('/proc/meminfo').read_text().splitlines()[0],
               gpu=sp.check_output(['nvidia-smi', '--query-gpu=name,memory.total,driver_version',
                                    '--format=csv'], text=True),
               engine=sp.check_output([engine, '--version'], stderr=sp.STDOUT, text=True),
               commands={k: command(k) for k in configs})
    (folder/'environment.json').write_text(json.dumps(env, indent=2))
    raw = folder/'raw.jsonl'
    existing = raw.read_text().splitlines() if raw.exists() else []
    raw.write_text(''.join(s+'\n' for s in existing if json.loads(s)['config'] not in args.configs))
    for name in args.configs:
        run(name, folder, args.pilot)
