import json
import os
import time
from urllib.request import Request, urlopen

from jsonschema import validate

from game.engine import DEFS
from telemetry.events import span, ttft, tokens

LIMITS = {"answer": 192, "interpret": 96, "narrate": 160}
COMMON = "Ты ведущий текстового приключения. Пиши по-русски. Верни один JSON."
PROMPTS = {
    "interpret": 'Сопоставь реплику с одной из доступных пар action и target по смыслу. Для другой цели, невозможного или неоднозначного действия верни {"clarify":"Уточняющий вопрос"}. Не подбирай ближайшее действие вопреки намерению.',
    "answer": 'Ответь на вопрос по открытым фактам. Если сведений мало, скажи об этом. В sources включай только ID использованных источников. Формат {"text":"ответ","sources":["id"]}.',
    "narrate": 'Опиши результат совершённого действия двумя короткими фразами. Сохрани исход и последствия. Формат {"text":"рассказ"}.',
}


def output_schema(kind, data):
    if kind == "interpret":
        pairs = []
        for c in data["choices"]:
            pairs.append(
                {
                    "type": "object",
                    "properties": {k: {"const": c[k]} for k in ("action", "target")},
                    "required": ["action", "target"],
                    "additionalProperties": False,
                }
            )
        return {
            "oneOf": pairs
            + [
                {
                    "type": "object",
                    "properties": {"clarify": {"type": "string", "minLength": 1}},
                    "required": ["clarify"],
                    "additionalProperties": False,
                }
            ]
        }
    if kind == "answer":
        ids = [c["id"] for c in data["sources"]]
        sources = (
            {"type": "array", "items": {"type": "string", "enum": ids}}
            if ids
            else {"type": "array", "maxItems": 0, "items": {"type": "string"}}
        )
        return {
            **DEFS["Answer"],
            "properties": {
                "text": {"type": "string", "minLength": 1},
                "sources": sources,
            },
        }
    return DEFS["Narrative"]


def post(path, body):
    base = os.getenv("LLAMA_URL", "http://llama:8080")
    req = Request(
        base + path,
        data=json.dumps(body, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    return urlopen(req, timeout=180)


def prompt(kind, data):
    payload = json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e")
    return f"<|im_start|>system\n{COMMON}\n{PROMPTS[kind]}<|im_end|>\n<|im_start|>user\n{payload}<|im_end|>\n<|im_start|>assistant\n"


def generate(kind, data, cache=True):
    data = dict(data)
    with span("build_prompt"):
        while True:
            text = prompt(kind, data)
            with post("/tokenize", dict(content=text, parse_special=True)) as stream:
                n = len(json.load(stream)["tokens"])
            if n + LIMITS[kind] <= 4096:
                break
            if data.get("history"):
                data["history"] = data["history"][1:]
            elif data.get("sources"):
                data["sources"] = data["sources"][:-1]
            else:
                raise ValueError("input_too_long")
    schema = output_schema(kind, data)
    result = []
    first = None
    timings = None
    with span("llm." + kind):
        start = time.perf_counter()
        with post(
            "/completion",
            dict(
                prompt=text,
                temperature=0,
                seed=42,
                stream=True,
                cache_prompt=cache,
                n_predict=LIMITS[kind],
                json_schema=schema,
                id_slot=0,
            ),
        ) as stream:
            for line in stream:
                if not line.startswith(b"data:"):
                    continue
                message = json.loads(line[5:])
                if message.get("content"):
                    if first is None:
                        first = time.perf_counter() - start
                    result.append(message["content"])
                if message.get("stop"):
                    timings = message["timings"]
                    break
    if first is None or timings is None:
        raise ValueError("incomplete_stream")
    output = json.loads("".join(result))
    validate(output, schema)
    elapsed = time.perf_counter() - start
    ttft.labels(kind).observe(first)
    for field in ("cache_n", "prompt_n"):
        tokens.labels(kind, field).inc(timings.get(field, 0))
    return output, dict(
        input=n,
        cache_n=timings.get("cache_n", 0),
        prompt_n=timings["prompt_n"],
        output=timings["predicted_n"],
        ttft_ms=first * 1000,
        latency_ms=elapsed * 1000,
    )
