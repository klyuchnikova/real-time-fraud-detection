import json
import os
import re
import sys
import time
from datetime import datetime, timezone

from jsonschema import ValidationError, validate
from kafka import KafkaConsumer, KafkaProducer
from prometheus_client import start_http_server

from game.engine import DEFS, legal, propose, relative_routes, scene, view
from game.language import (
    action_aliases,
    action_summary,
    command_text,
    local_answer,
    clarification,
    gestures,
    named_action,
    normalized,
    pocket_request,
    relative_label,
    route_clarification,
)
from game.store import run, turns
from inference.client import generate
from retrieval.search import missing_objects, scene_objects, search
from storage.db import database
from telemetry.events import errors, event, latency, parent, span, transitions

TOPIC = "game.jobs.v1"
BROKER = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")


def relay():
    producer = KafkaProducer(bootstrap_servers=BROKER, acks="all", retries=5)
    while True:
        with database() as c:
            c.execute(
                "SELECT o.id,t.run_id,t.id,o.kind,o.traceparent FROM outbox o JOIN turns t ON t.id=o.turn_id "
                "WHERE published_at IS NULL ORDER BY t.seq LIMIT 1 FOR UPDATE OF o SKIP LOCKED"
            )
            row = c.fetchone()
            if row:
                jid, rid, tid, kind, traceparent = row
                job = dict(
                    schema_version=1,
                    job_id=str(jid),
                    run_id=str(rid),
                    turn_id=str(tid),
                    kind=kind,
                )
                with span("kafka.publish", traceparent):
                    producer.send(
                        TOPIC,
                        key=str(rid).encode(),
                        value=json.dumps(job).encode(),
                        headers=[("traceparent", parent().encode())]
                        if parent()
                        else [],
                    ).get(timeout=30)
                c.execute("UPDATE outbox SET published_at=now() WHERE id=%s", (jid,))
        if not row:
            time.sleep(0.2)


def payload(kind, world, game, turn, lookup=search):
    state = world["state"]
    if kind == "interpret":
        text = turn["input"]["text"]
        public = view(game, state)
        location = scene(game, state)
        actions = legal(game, state)
        routes = relative_routes(game, state, actions)
        objects, attempts, evidence = {}, {}, []
        if "surfaces" in location and relative_label(text) not in routes:
            hits = lookup(world, command_text(text))
            objects, attempts, evidence = scene_objects(
                state["scene"], location["surfaces"], public["inventory"], hits
            )
        return dict(
            scene=public["title"],
            situation=public["description"],
            inventory=public["inventory"],
            knowledge=public["knowledge"],
            text=text,
            routes=routes,
            choices=[
                dict(
                    action=a["id"],
                    target=a["target"],
                    label=a["label"],
                    aliases=[name for name in action_aliases(a) if name not in attempts],
                )
                for a in actions
            ],
            surfaces=objects,
            attempts=attempts,
            evidence=evidence,
            reading=public["reading"],
            clarification=clarification(game, state, text),
        )
    if kind == "answer":
        text = turn["input"]["text"]
        public = view(game, state)
        sources = lookup(world, text)
        if "exits" in public:
            sources = [source for source in sources if source["id"] != state["scene"]]
        return dict(
            question=text,
            scene=public["description"],
            visible_answers=[
                *([public["briefing"]] if "briefing" in public else []),
                public["hero"]["bio"],
                public["hero"]["goal"],
                public["condition"],
                public["description"],
                "В сумке: " + ", ".join(public["inventory"]) + ".",
                action_summary(public),
                *([public["reading"]] if public["reading"] else []),
            ],
            sources=sources,
        )
    outcome = turn["outcome"]
    effect = outcome["effect"]
    destination = (
        outcome.get("scene_entry") or scene(game, dict(scene=effect["scene"]))
    )["description"]
    lines = effect.get("narrations") or [
        ("Проверка пройдена. " if outcome["success"] else "Проверка провалена. ")
        + destination
    ]
    return dict(
        action=turn["input"]["text"],
        success=outcome["success"],
        scene=destination,
        lines=lines,
    )


def interpret_action(game, state, data, generator=generate):
    options = {
        choice["label"]: {"action": choice["action"], "target": choice["target"]}
        for choice in data["choices"]
    }
    routes = data["routes"]
    for direction, paths in routes.items():
        options[direction] = (
            options[paths[0]] if len(paths) == 1
            else {"clarify": route_clarification(state, direction, paths)}
        )
    explicit = relative_label(data["text"])
    if explicit in routes:
        return options[explicit], {}
    for choice in data["choices"]:
        for alias in choice["aliases"]:
            if choice["action"] == "search" and alias.endswith("пальто справа"):
                options["Проверить " + alias] = options[choice["label"]]
    aliases = {c["label"]: c["aliases"] for c in data["choices"] if c["aliases"]}
    for label, attempt in data["attempts"].items():
        options.setdefault(label, {"surface": attempt["surface"], "impression": attempt["result"]})
        if attempt.get("aliases"):
            aliases[label] = [*aliases.get(label, []), *attempt["aliases"]]
    for target in data["surfaces"]:
        options[f"Взаимодействовать с предметом · {target}"] = {"surface": target}
    options["Осмотреться вокруг"] = {
        "answer": {"text": data["situation"], "sources": []}
    }
    if game["id"] == "beacon":
        options["Прочитать записку из сумки"] = {
            "answer": {
                "text": data["reading"]
                or "У Ники сейчас нет записки или карточки, которую можно прочесть.",
                "sources": [],
            }
        }
    options["Уточнить заявку"] = {"clarify": data["clarification"]}
    request = dict(
        place=data["scene"],
        situation=data["situation"],
        inventory=data["inventory"],
        knowledge=data["knowledge"],
        facts=data["evidence"],
        aliases=aliases,
        options=list(options),
        text=data["text"],
    )
    if routes:
        request["routes"] = routes
    decision, stats = generator("explore", request)
    label = decision["решение"]
    choice = options[label]
    if "clarify" in choice or "answer" in choice or "impression" in choice:
        return choice, stats
    if "action" in choice:
        phrase = normalized(command_text(data["text"]))
        if choice["action"] == "search" and choice["target"].startswith("coat_"):
            pocket = pocket_request(phrase)
            if pocket is not None and pocket != choice["target"]:
                return {"clarify": data["clarification"]}, stats
        aliases = request["aliases"].get(label, [])
        if phrase in {normalized(name) for name in [label, *aliases]}:
            return choice, stats
        check = {**request, "proposal": label}
        if routes and choice["action"] == "go" and label not in routes:
            named = [
                a["label"] for a in legal(game, state)
                if a["id"] == "go" and named_action(a, phrase)
            ]
            if named == [label]:
                return choice, stats
            del check["routes"]
            check["options"] = [name for name in check["options"] if name not in routes]
        verdict, extra = generator(
            "intent_check",
            check,
        )
        stats = combine_stats(stats, extra)
        mentioned = verdict["ходы"]
        if not mentioned or any(options[name] != choice for name in mentioned):
            if len(set(mentioned)) > 1 and all(options[name].get("action") == "go" for name in mentioned):
                return {"clarify": route_clarification(state, "Пойти вперёд", mentioned)}, stats
            return {"clarify": data["clarification"]}, stats
        return choice, stats
    facts = data["surfaces"][choice["surface"]]
    requested = gestures(data["text"])
    output, extra = generator(
        "react",
        dict(
            text=data["text"],
            scene=data["situation"],
            reaction={**choice, "facts": facts},
        ),
    )
    stats = combine_stats(stats, extra)
    reply = output["impression"]
    verdict, extra = generator(
        "verify", dict(заявка=data["text"], факты=facts, ответ=reply)
    )
    stats = combine_stats(stats, extra)
    if (
        verdict["вердикт"] == "отклонить"
        or missing_objects(reply, [facts, data["text"]])
        or (requested and set(gestures(reply)).difference(requested))
    ):
        if requested:
            lines = [
                s
                for s in re.split(r"(?<=[.!?])\s+", facts)
                if s.endswith((".", "!", "?"))
                and len(s) <= 240
                and not set(gestures(s)).difference(requested)
            ]
            if lines:
                detail, extra = generator(
                    "detail",
                    dict(
                        заявка=data["text"],
                        предмет=choice["surface"],
                        options=[*lines, "Уточнить заявку"],
                    ),
                )
                stats = combine_stats(stats, extra)
                if detail["решение"] in lines:
                    return dict(
                        surface=choice["surface"], impression=detail["решение"]
                    ), stats
        return {"clarify": data["clarification"]}, stats
    return output, stats


def combine_stats(first, following):
    return {
        **first,
        **{k: first.get(k, 0) + v for k, v in following.items() if k != "ttft_ms"},
    }


def process(job, generator=generate, lookup=search):
    validate(job, DEFS["Job"])
    rid, tid, kind = job["run_id"], job["turn_id"], job["kind"]
    expected = "applied" if kind == "narrate" else "queued"
    with span("load_state"), database() as c:
        world, game = run(c, rid)
        turn = turns(c, rid, tid)
        if (
            kind in ("answer", "interpret")
            and turn["input"]["mode"]
            != {"answer": "question", "interpret": "action"}[kind]
        ):
            raise ValueError("unexpected_job_kind")
        if turn["status"] != expected:
            return
        c.execute(
            "SELECT base_version,created_at,updated_at,proposal FROM turns WHERE id=%s",
            (tid,),
        )
        base, created, updated, proposal = c.fetchone()
    status = "stale"
    reply = None
    card = None
    stats = {}
    if kind == "narrate" or world["version"] == base:
        for attempt in range(3):
            try:
                direct = (
                    local_answer(game, world["state"], turn["input"]["text"])
                    if kind == "answer"
                    else None
                )
                if direct:
                    status, reply = "answered", {"answer": direct}
                    break
                data = payload(kind, world, game, turn, lookup)
                if kind == "narrate":
                    data["action"] = proposal["label"]
                if kind == "interpret":
                    output, stats = interpret_action(
                        game, world["state"], data, generator
                    )
                elif (
                    kind == "narrate"
                    and "surfaces" in scene(game, world["state"])
                    and len(data["lines"]) == 1
                ):
                    output = {"text": data["lines"][0]}
                else:
                    output, stats = generator(kind, data)
                if kind == "answer":
                    status, reply = "answered", {"answer": output}
                elif kind == "narrate":
                    status, reply = "narrated", output
                elif "answer" in output:
                    status, reply = "answered", output
                elif "impression" in output:
                    status, reply = (
                        "answered",
                        {"answer": {"text": output["impression"], "sources": []}},
                    )
                elif "clarify" in output:
                    status, reply = "clarify", {"text": output["clarify"]}
                else:
                    status, card = "proposed", propose(game, world["state"], output)
                break
            except Exception as exc:
                errors.labels(kind).inc()
                event(
                    "inference_error",
                    kind=kind,
                    error=type(exc).__name__,
                    attempt=attempt + 1,
                )
                if attempt < 2:
                    time.sleep(attempt + 1)
                elif kind == "interpret" and isinstance(
                    exc, (ValueError, ValidationError)
                ):
                    status, reply = (
                        "clarify",
                        {"text": "Уточни, пожалуйста, действие и его цель."},
                    )
                elif kind == "narrate":
                    status, reply = (
                        "narrated",
                        {"text": data["lines"][0]},
                    )
                else:
                    status, reply = "failed", {"reason": "inference_unavailable"}
    with span("save_result"), database() as c:
        fresh, _ = run(c, rid, lock=True)
        if kind != "narrate" and fresh["version"] != base:
            status, reply, card = "stale", None, None
        c.execute(
            "UPDATE turns SET status=%s,reply=%s,proposal=COALESCE(%s::jsonb,proposal),updated_at=now() "
            "WHERE id=%s AND status=%s RETURNING id",
            (
                status,
                json.dumps(reply) if reply else None,
                json.dumps(card) if card else None,
                tid,
                expected,
            ),
        )
        if not c.fetchone():
            return
    duration = (
        datetime.now(timezone.utc) - (updated if kind == "narrate" else created)
    ).total_seconds()
    latency.labels(kind).observe(duration)
    transitions.labels(status).inc()
    event(
        "turn_result",
        user_id=world["user_id"],
        run_id=rid,
        turn_id=tid,
        status=status,
        kind=kind,
        elapsed_ms=duration * 1000,
        **stats,
    )


def consume():
    start_http_server(9100)
    consumer = KafkaConsumer(
        TOPIC,
        bootstrap_servers=BROKER,
        group_id="beacon-workers",
        auto_offset_reset="earliest",
        enable_auto_commit=False,
        max_poll_records=1,
        max_poll_interval_ms=900000,
    )
    for record in consumer:
        carrier = dict(record.headers).get("traceparent", b"").decode() or None
        with span("kafka.consume", carrier):
            process(json.loads(record.value))
        consumer.commit()


if __name__ == "__main__":
    (relay if sys.argv[1] == "relay" else consume)()
