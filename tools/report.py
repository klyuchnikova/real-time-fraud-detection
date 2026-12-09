import argparse
import csv
from pathlib import Path
from statistics import mean, median, quantiles


def number(value):
    return f"{value:,.1f}".replace(",", " ").replace(".", ",")


def table(paths):
    yield "| Устройство | Кеш | Валидный JSON | Совпало намерение | TTFT среднее / медиана / p95, мс | Полное время среднее / медиана, мс |"
    yield "|---|---|---:|---:|---|---|"
    for path in paths:
        with path.open() as stream:
            rows = list(csv.DictReader(stream))
        for mode, title in [("False", "выкл."), ("True", "вкл.")]:
            group = [r for r in rows if r["cache"] == mode]
            if not group:
                continue
            times = [float(r["ttft_ms"]) for r in group]
            latency = [float(r["latency_ms"]) for r in group]
            correct = sum(r["actual"] == r["expected"] for r in group)
            device = group[0]["profile"].rsplit("-", 1)[-1].upper()
            count = len(group)
            p95 = (
                quantiles(times, n=100, method="inclusive")[94]
                if count > 1
                else times[0]
            )
            first = " / ".join(map(number, [mean(times), median(times), p95]))
            total = " / ".join(map(number, [mean(latency), median(latency)]))
            yield f"| {device} | {title} | {count}/{count} | {correct}/{count} | {first} | {total} |"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Собрать Markdown-таблицу из завершённых прогонов evaluate."
    )
    parser.add_argument("files", nargs="+", type=Path)
    print("\n".join(table(parser.parse_args().files)))
