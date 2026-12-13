import json
import os
import time
from urllib.request import Request, urlopen

from jsonschema import validate

from game.engine import DEFS
from telemetry.events import span, ttft, tokens

LIMITS = {
    "answer": 192,
    "interpret": 96,
    "explore": 200,
    "react": 160,
    "verify": 24,
    "intent_check": 110,
    "detail": 150,
    "narrate": 160,
}
COMMON = "Ты ведущий текстового приключения. Пиши по-русски. Верни один JSON."
PROMPTS = {
    "detail": (
        "Игрок хочет выполнить заявку. Выбери из вариантов одну деталь, которую он действительно "
        "может заметить именно этим действием с этим предметом. При прикосновении выбери осязаемый "
        "результат, при осмотре — видимый. Если главный предмет отсутствует, жест невозможен или "
        "ни одна деталь не отвечает на заявку, выбери «Уточнить заявку»."
    ),
    "intent_check": (
        "Выпиши из options названия ходов, которые игрок называет в реплике text. Читай фразу на слух, "
        "понимай опечатки и слова без пробела по сцене. Игрок может назвать только поступок, не проговаривая его последствие. "
        "В список включай только подходящие по смыслу ходы. Если игрок колеблется между двумя разными ходами, перечисли оба. "
        "Если ход отвергнут, не включай его. Если нет подходящего хода, неизвестен выбранный предмет или цель другая, верни пустой список. "
        "Пример: при реплике «пастучать или уйти» выпиши оба хода. При реплике «не уходить, пастучу» выпиши только ход с намерением постучать."
    ),
    "verify": (
        "Проверяешь ответ другого ведущего. Сопоставь заявку игрока, факты и предложенный ответ. "
        "Ответ должен исполнить тот же глагол с той же целью и быть физически возможным в описанном месте. "
        "Если подменён жест, добавлен другой поступок, предмет, открытие или событие без опоры на факты, "
        "ответ неверен. Для отсутствующего предмета или невозможной заявки ответ тоже неверен. "
        "Простая деталь внешнего вида или материала допустима. Верни только вердикт."
    ),
    "interpret": 'Учитывай сцену и снаряжение. Возвращай action и target из choices только если игрок намерен выполнить именно это действие. Узнавай перефразирования: «дёргаю верёвку» означает звонить в колокол, если верёвка относится к колоколу. Для другой цели, невозможного или неоднозначного действия верни {"clarify":"Уточняющий вопрос"}. Не подбирай ближайшее действие вопреки намерению.',
    "react": (
        "Ты пишешь одну реплику рассказчика по-русски, до 25 слов, настоящее время. "
        "Саша выполняет ровно действие игрока (text) с выбранным предметом (surface). "
        "Передай его движение и одну конкретную деталь из facts или физический результат из result. "
        "Не переписывай карточку целиком. Не добавляй второе действие, находки и изменения мира."
    ),
    "explore": (
        "Прочитай реплику игрока (text) и выбери одно решение из options. Понимай разговорную речь, "
        "синонимы, пропуски букв, перестановки и ошибки диктовки по смыслу всей фразы. "
        "Если ясно, куда игрок идёт, выбери соответствующий переход. «Хочу» выражает намерение. "
        "Учитывай отрицание. Два разных направления без окончательного выбора требуют уточнения. "
        "Для конкретного хода выбери его название. В aliases перечислены другие обозначения тех же ходов. "
        "Для осмотра всей комнаты выбери «Осмотреться вокруг». Для свободного жеста с видимым предметом "
        "выбери взаимодействие именно с ним. Сохраняй цель и способ действия. Факты описывают среду, "
        "но не подсказывают, чего хочет игрок. Если отсутствует нужный предмет или путь, требуется "
        "угадать какой из нескольких одинаковых предметов выбран, или подходящего решения нет, "
        "выбери «Уточнить заявку». При простом отказе или выборе между разными действиями через «или» "
        "верни «Уточнить заявку». Осмотр требует просьбы осмотреться."
    ),
    "answer": 'Выбери дословный ответ на вопрос. Для сведений о герое и сцене используй visible_answers с пустым sources. Для источника из sources верни его текст и ID. Если ответа там нет, выбери ответ о нехватке сведений. Формат {"text":"ответ","sources":["id"]}.',
    "narrate": 'Выбери один из авторских вариантов lines для уже состоявшегося исхода. Скопируй его дословно. Формат {"text":"рассказ"}.',
}


def output_schema(kind, data):
    if kind == "intent_check":
        return {
            "type": "object",
            "properties": {
                "ходы": {
                    "type": "array",
                    "items": {"enum": data["options"]},
                    "maxItems": 2,
                }
            },
            "required": ["ходы"],
            "additionalProperties": False,
        }
    if kind == "verify":
        return {
            "type": "object",
            "properties": {"вердикт": {"enum": ["подходит", "отклонить"]}},
            "required": ["вердикт"],
            "additionalProperties": False,
        }
    if kind == "react":
        schema = DEFS["Impression"]
        return {
            **schema,
            "properties": {
                **schema["properties"],
                "surface": {"const": data["reaction"]["surface"]},
            },
        }
    if kind in ("explore", "detail"):
        return {
            "type": "object",
            "properties": {"решение": {"enum": data["options"]}},
            "required": ["решение"],
            "additionalProperties": False,
        }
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
        schema = {
            "oneOf": pairs
            + [
                {
                    "type": "object",
                    "properties": {
                        "clarify": {"const": data["clarification"]}
                        if "clarification" in data
                        else {"type": "string", "minLength": 1}
                    },
                    "required": ["clarify"],
                    "additionalProperties": False,
                }
            ]
        }
        if data.get("semantic"):
            for branch in schema["oneOf"]:
                accepted = "action" in branch["properties"]
                branch["properties"] = {
                    "supported": {"const": accepted},
                    **branch["properties"],
                }
                branch["required"] = ["supported", *branch["required"]]
        return schema
    if kind == "answer":
        options = [(s["text"], [s["id"]]) for s in data["sources"]]
        options.extend(
            (text, []) for text in dict.fromkeys(data.get("visible_answers", []))
        )
        options.append(("В открытых сведениях об этом ничего нет.", []))
        return {
            "oneOf": [
                {
                    "type": "object",
                    "properties": {
                        "text": {"const": text},
                        "sources": {
                            "type": "array",
                            "minItems": len(ids),
                            "maxItems": len(ids),
                            "items": {"const": ids[0]} if ids else {"type": "string"},
                        },
                    },
                    "required": ["text", "sources"],
                    "additionalProperties": False,
                }
                for text, ids in options
            ]
        }
    return {
        **DEFS["Narrative"],
        "properties": {"text": {"type": "string", "enum": data["lines"]}},
    }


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
    instruction = PROMPTS[kind]
    if kind == "explore" and data.get("routes"):
        instruction += (
            " Для движения без ориентира выбери «Пойти вперёд» или «Пойти назад»: "
            "движок сопоставит направление с дверью входа и уточнит развилку. "
            "Если игрок назвал конкретную дверь или проход, выбери этот переход."
        )
    if kind == "interpret" and data.get("semantic"):
        instruction += " Сначала оцени supported. Ставь true только если намерение и цель совпадают. Иная цель или неопределённая реплика требуют false, в том числе при единственном варианте."
    return f"<|im_start|>system\n{COMMON}\n{instruction}<|im_end|>\n<|im_start|>user\n{payload}<|im_end|>\n<|im_start|>assistant\n"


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
            elif data.get("object_context"):
                data["object_context"] = data["object_context"][:-1]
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
    if kind == "interpret":
        output.pop("supported", None)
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
