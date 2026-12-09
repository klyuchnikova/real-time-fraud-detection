import json
from uuid import uuid4

from fastapi import HTTPException
from game.engine import view


def run(cursor, run_id, user_id=None, lock=False):
    where = "r.id=%s"
    args = [run_id]
    if user_id is not None:
        where += " AND r.user_id=%s"
        args.append(user_id)
    cursor.execute(
        "SELECT r.id,r.user_id,r.adventure,r.revision,r.version,r.state,a.document "
        "FROM runs r JOIN adventures a ON (r.adventure,r.revision)=(a.id,a.revision) WHERE "
        + where
        + (" FOR UPDATE OF r" if lock else ""),
        args,
    )
    row = cursor.fetchone()
    if not row:
        raise HTTPException(404, "unknown_run")
    return dict(
        run_id=str(row[0]),
        user_id=str(row[1]),
        adventure=row[2],
        revision=row[3],
        version=row[4],
        state=row[5],
        view=view(row[6], row[5]),
    ), row[6]


def turns(cursor, run_id, turn_id=None):
    sql = "SELECT id,base_version,input,status,proposal,outcome,reply FROM turns WHERE run_id=%s"
    cursor.execute(
        sql + (" AND id=%s" if turn_id else " ORDER BY seq"),
        [run_id, turn_id] if turn_id else [run_id],
    )
    rows = []
    for tid, version, body, status, proposal, outcome, reply in cursor.fetchall():
        record = dict(
            turn_id=str(tid),
            run_id=str(run_id),
            base_version=version,
            input=body,
            status=status,
        )
        if status == "proposed":
            record["proposal"] = proposal
        if status in ("applied", "narrated"):
            record["outcome"] = outcome
        rows.append(dict(record, **(reply or {})))
    if turn_id and not rows:
        raise HTTPException(404, "unknown_turn")
    return rows[0] if turn_id else rows


def enqueue(cursor, tid, kind, traceparent):
    cursor.execute(
        "INSERT INTO outbox(id,turn_id,kind,traceparent) VALUES (%s,%s,%s,%s)",
        (uuid4(), tid, kind, traceparent),
    )


def insert_game(cursor, document):
    cursor.execute(
        "INSERT INTO adventures VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
        (document["id"], document["version"], json.dumps(document)),
    )
    cursor.execute(
        "SELECT document FROM adventures WHERE id=%s AND revision=%s",
        (document["id"], document["version"]),
    )
    if cursor.fetchone()[0] != document:
        raise ValueError("Published adventure revision changed")
