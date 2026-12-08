from statistics import mean, median


def percentile(values, p):
    data = sorted(values)
    pos = (len(data) - 1) * p
    i = int(pos)
    return data[i] + (pos - i) * (data[min(i + 1, len(data) - 1)] - data[i])


def summarize(rows, fields, tails=False):
    result = {}
    for field in fields:
        values = [row[field] for row in rows]
        result[field + '_mean'] = mean(values)
        result[field + '_median'] = median(values)
        if tails:
            for p in (50, 95):
                result[f'{field}_p{p}'] = percentile(values, p / 100)
    return result


def timing(start, first, last, end, n):
    return dict(ttft_ms=(first-start)*1000, tpot_ms=(last-first)*1000/(n-1),
                latency_ms=(end-start)*1000, tokens_s=(n-1)/(last-first))


def throughput(rows):
    elapsed = max(r['end'] for r in rows) - min(r['start'] for r in rows)
    return sum(r['output'] for r in rows) / elapsed
