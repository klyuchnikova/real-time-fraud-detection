import hashlib
import json
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from game.engine import ADVENTURES, resolve
from game.store import enqueue, run, turns
from telemetry.events import span, parent, event, transitions

router = APIRouter()


class Input(BaseModel):
    model_config = {"extra": "forbid"}
    mode: Literal["action", "question"]
    text: str = Field(min_length=1, max_length=1000)


class AdventureSelection(BaseModel):
    model_config = {"extra": "forbid"}
    adventure: Literal["beacon", "backrooms"] = "beacon"


def routes(database, current):
    def write(request, key, callback, body=None, run_id=None, turn_id=None):
        with span("http." + request.scope["route"].name), database() as c:
            uid = current(c, request)["user_id"]
            pair = run(c, run_id, uid, True) if run_id else None
            record = turns(c, run_id, turn_id) if turn_id else None
            fingerprint = hashlib.sha256(
                json.dumps([request.url.path, body], sort_keys=True).encode()
            ).hexdigest()
            c.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (uid + str(key),),
            )
            c.execute(
                "SELECT fingerprint,http_status,response FROM requests WHERE user_id=%s AND key=%s",
                (uid, key),
            )
            cached = c.fetchone()
            if cached:
                if cached[0] != fingerprint:
                    raise HTTPException(409, "key_conflict")
                return JSONResponse(cached[2], status_code=cached[1])
            status, result = callback(c, uid, pair, record)
            c.execute(
                "INSERT INTO requests(user_id,key,fingerprint,http_status,response) VALUES (%s,%s,%s,%s,%s)",
                (uid, key, fingerprint, status, json.dumps(result)),
            )
            if status < 300 and result.get("status") in ("cancelled", "applied"):
                transitions.labels(result["status"]).inc()
            event(
                request.scope["route"].name,
                user_id=uid,
                run_id=result.get("run_id", run_id),
                turn_id=result.get("turn_id", turn_id),
            )
            return JSONResponse(result, status_code=status)

    @router.post("/runs", status_code=201)
    def create_run(
        request: Request,
        idempotency_key: UUID = Header(),
        body: AdventureSelection | None = None,
    ):
        game = ADVENTURES[body.adventure if body else "beacon"]

        def create(c, uid, pair, record):
            rid = uuid4()
            c.execute(
                "INSERT INTO runs(id,user_id,adventure,revision,state) VALUES (%s,%s,%s,%s,%s)",
                (
                    rid,
                    uid,
                    game["id"],
                    game["version"],
                    json.dumps(game["initial"]),
                ),
            )
            return 201, run(c, rid, uid)[0]

        return write(
            request,
            idempotency_key,
            create,
            None if game["id"] == "beacon" else {"adventure": game["id"]},
        )

    @router.get("/runs/{run_id}")
    def get_run(run_id: UUID, request: Request):
        with database() as c:
            return run(c, run_id, current(c, request)["user_id"])[0]

    @router.get("/runs/{run_id}/turns")
    def history(run_id: UUID, request: Request):
        with database() as c:
            run(c, run_id, current(c, request)["user_id"])
            return turns(c, run_id)

    @router.get("/runs/{run_id}/turns/{turn_id}")
    def get_turn(run_id: UUID, turn_id: UUID, request: Request):
        with database() as c:
            run(c, run_id, current(c, request)["user_id"])
            return turns(c, run_id, turn_id)

    @router.post("/runs/{run_id}/turns", status_code=202)
    def submit(
        run_id: UUID, body: Input, request: Request, idempotency_key: UUID = Header()
    ):
        def accept(c, uid, pair, record):
            if pair[0]["state"]["ending"]:
                raise HTTPException(409, "finished")
            tid = uuid4()
            c.execute(
                "INSERT INTO turns(id,run_id,base_version,input,status) VALUES (%s,%s,%s,%s,'queued')",
                (tid, run_id, pair[0]["version"], body.model_dump_json()),
            )
            enqueue(
                c, tid, "interpret" if body.mode == "action" else "answer", parent()
            )
            return 202, turns(c, run_id, tid)

        return write(request, idempotency_key, accept, body.model_dump(), run_id)

    @router.post("/runs/{run_id}/turns/{turn_id}/confirm")
    def confirm(
        run_id: UUID, turn_id: UUID, request: Request, idempotency_key: UUID = Header()
    ):
        def apply(c, uid, pair, record):
            world, game = pair
            if record["status"] != "proposed":
                raise HTTPException(409, "invalid_status")
            if world["version"] != record["base_version"]:
                c.execute(
                    "UPDATE turns SET status='stale',updated_at=now() WHERE id=%s",
                    (turn_id,),
                )
                return 409, dict(code="stale", message="Мир изменился")
            outcome, state = resolve(
                game,
                world["state"],
                record["proposal"],
                1 + secrets.randbelow(20)
                if record["proposal"]["dc"] is not None
                else None,
            )
            c.execute(
                "UPDATE runs SET version=version+1,state=%s WHERE id=%s",
                (json.dumps(state), run_id),
            )
            c.execute(
                "UPDATE turns SET status='applied',outcome=%s,updated_at=now() WHERE id=%s",
                (json.dumps(outcome), turn_id),
            )
            enqueue(c, turn_id, "narrate", parent())
            return 200, turns(c, run_id, turn_id)

        return write(request, idempotency_key, apply, run_id=run_id, turn_id=turn_id)

    @router.post("/runs/{run_id}/turns/{turn_id}/cancel")
    def cancel(
        run_id: UUID, turn_id: UUID, request: Request, idempotency_key: UUID = Header()
    ):
        def discard(c, uid, pair, record):
            if record["status"] != "proposed":
                raise HTTPException(409, "invalid_status")
            c.execute(
                "UPDATE turns SET status='cancelled',updated_at=now() WHERE id=%s",
                (turn_id,),
            )
            return 200, turns(c, run_id, turn_id)

        return write(request, idempotency_key, discard, run_id=run_id, turn_id=turn_id)

    return router
