import json
import os
import sys
import time
from datetime import datetime, timezone

from jsonschema import ValidationError, validate
from kafka import KafkaConsumer, KafkaProducer
from prometheus_client import start_http_server

from game.engine import DEFS, propose, scene, select, view
from game.language import (
    candidates,
    local_answer,
    clarification,
    named_action,
    normalized,
    used_item,
)
from game.store import run, turns
from inference.client import generate
from retrieval.search import search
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
        options, semantic = candidates(text, game, state)
        return dict(
            semantic=semantic,
            scene=public["title"],
            situation=public["description"],
            inventory=public["inventory"],
            available=public["actions"],
            text=text,
            choices=[
                dict(action=a["id"], target=a["target"], label=a["label"])
                for a in options
            ],
            clarification=clarification(game, state, text),
        )
    if kind == "answer":
        text = turn["input"]["text"]
        public = view(game, state)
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
                "Сейчас можно: " + "; ".join(public["actions"]) + ".",
                *([public["reading"]] if public["reading"] else []),
            ],
            sources=lookup(world, text),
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
                    local_answer(
                        game,
                        world["state"],
                        turn["input"]["text"],
                        action=kind == "interpret",
                    )
                    if kind != "narrate"
                    else None
                )
                if direct:
                    status, reply = "answered", {"answer": direct}
                    break
                data = payload(kind, world, game, turn, lookup)
                if kind == "narrate":
                    data["action"] = proposal["label"]
                if kind == "interpret" and not data["choices"]:
                    output = {"clarify": data["clarification"]}
                elif (
                    kind == "interpret"
                    and len(data["choices"]) == 1
                    and (
                        named_action(
                            select(game, world["state"], data["choices"][0]),
                            normalized(data["text"]),
                        )
                        or (
                            game["id"] == "beacon"
                            and game["version"] >= 2
                            and used_item(data["text"])
                        )
                    )
                ):
                    output = {
                        key: data["choices"][0][key] for key in ("action", "target")
                    }
                else:
                    output, stats = generator(kind, data)
                if kind == "answer":
                    status, reply = "answered", {"answer": output}
                elif kind == "narrate":
                    status, reply = "narrated", output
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
