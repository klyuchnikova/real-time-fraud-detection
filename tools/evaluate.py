import argparse
import csv
import json
from pathlib import Path
from statistics import median, quantiles

from game.engine import ADVENTURE as game, ROOT
from inference.client import generate
from worker.service import payload

cases = json.loads((ROOT / "tests/cases.json").read_text())


def context(place, facts):
    return dict(
        adventure=game["id"],
        revision=game["version"],
        state=dict(
            game["initial"],
            scene=place,
            facts=facts,
            items=["lockpick"] + (["lens"] if "lens" in facts else []),
        ),
    )


def evaluate(label, output, rag, history_test=False):
    rows = []
    for cache in [False, True]:
        for place, facts, text, expected in cases["actions"]:
            data = payload(
                "interpret", context(place, facts), game, {"input": {"text": text}}
            )
            result, stats = generate("interpret", data, cache)
            inferred = result.get("action", "clarify")
            rows.append(
                dict(
                    profile=label,
                    cache=cache,
                    question=text,
                    expected=expected,
                    actual=inferred,
                    **stats,
                )
            )
    path = output / (label + ".csv")
    with path.open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for cache in [False, True]:
        subset = [r for r in rows if r["cache"] == cache]
        times = [r["ttft_ms"] for r in subset]
        print(
            label,
            cache,
            "valid",
            len(subset),
            "correct",
            sum(r["actual"] == r["expected"] for r in subset),
            "TTFT p50/p95",
            round(median(times), 2),
            round(quantiles(times, n=100, method="inclusive")[94], 2),
        )
    empty, stats = generate(
        "answer",
        dict(
            question="Сколько лет королю?",
            scene="Берег",
            facts=[],
            history=[],
            sources=[],
        ),
    )
    assert empty["sources"] == []
    narrative, stats = generate(
        "narrate",
        dict(
            action="Вскрыть калитку",
            lines=game["scenes"][0]["actions"][0]["success"]["narrations"],
            scene="Мастерская",
        ),
    )
    assert narrative["text"]
    if history_test:
        journal = []
        comparisons = []
        for place, facts, text, expected in cases["actions"]:
            data = payload(
                "interpret", context(place, facts), game, {"input": {"text": text}}
            )
            for mode in ("compact", "history"):
                body = dict(data, history=journal) if mode == "history" else data
                result, stats = generate("interpret", body, False)
                comparisons.append(
                    dict(
                        mode=mode,
                        text=text,
                        actual=result.get("action", "clarify"),
                        expected=expected,
                        **stats,
                    )
                )
            journal.append(dict(scene=place, player=text, decision=expected))
        (output / (label + "-context.json")).write_text(
            json.dumps(comparisons, ensure_ascii=False, indent=2)
        )
    if rag:
        from retrieval.search import search

        hidden = search(context("hall", []), "Кто услышал, как взломали калитку?")
        assert "watch" not in {source["id"] for source in hidden}
        hits = []
        for place, facts, text, expected in cases["questions"]:
            found = search(context(place, facts), text)
            ids = [f["id"] for f in found]
            hits.append(
                dict(question=text, expected=expected, ids=ids, hit=expected in ids)
            )
            assert "watch" not in ids or "alarm" in facts
            data = payload(
                "answer",
                context(place, facts),
                game,
                {"input": {"text": text}},
                lookup=lambda *_: found,
            )
            answer, _ = generate("answer", data)
            hits[-1]["answer"] = answer
            assert set(answer["sources"]) <= set(ids)
        (output / (label + "-rag.json")).write_text(
            json.dumps(hits, ensure_ascii=False, indent=2)
        )
        print("Recall@3", sum(r["hit"] for r in hits) / len(hits))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("--rag", action="store_true")
    parser.add_argument("--history-test", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("measurements"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    evaluate(args.label, args.output, args.rag, args.history_test)
