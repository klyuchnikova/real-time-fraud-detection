from uuid import uuid4

from fastapi.testclient import TestClient
from game.engine import ADVENTURE
from game.store import insert_game


def exercise(application, database, process):
    with database() as c:
        insert_game(c, ADVENTURE)
    a, b = TestClient(application), TestClient(application)

    def submit(client, path, body=None, key=None):
        return client.post(
            path, json=body, headers={"Idempotency-Key": str(key or uuid4())}
        )

    def create_user(client):
        return client.post(
            "/auth/register",
            json={
                "username": "p_" + uuid4().hex[:16],
                "password": "testing-account-123",
            },
        ).json()

    users = [create_user(client) for client in (a, b)]
    key = uuid4()
    run = submit(a, "/runs", key=key).json()
    assert (
        run["user_id"] == users[0]["user_id"]
        and submit(a, "/runs", key=key).json() == run
    )
    assert submit(b, "/runs", key=key).json()["user_id"] == users[1]["user_id"]
    rid = run["run_id"]
    path = "/runs/" + rid
    assert b.get(path).status_code == 404

    def fake(kind, data):
        if kind == "interpret":
            return {k: data["choices"][0][k] for k in ("action", "target")}, {}
        if kind == "answer":
            return {"text": "Медный замок", "sources": ["lock"]}, {}
        return {"text": data["lines"][0]}, {}

    def job(t, kind, fn=fake):
        process(
            dict(
                schema_version=1,
                job_id=str(uuid4()),
                turn_id=t["turn_id"],
                run_id=rid,
                kind=kind,
            ),
            fn,
            lambda *_: [{"id": "lock", "text": "Замок"}],
        )

    def send(mode):
        resp = submit(
            a,
            path + "/turns",
            {
                "mode": mode,
                "text": "Вскрываю медный замок"
                if mode == "action"
                else "Как открыть калитку?",
            },
        )
        assert resp.status_code == 202, resp.text
        return resp.json()

    q = send("question")
    job(q, "answer")
    assert a.get(path).json()["version"] == 0
    assert a.get(path + "/turns/" + q["turn_id"]).json()["answer"]["sources"] == [
        "lock"
    ]
    ts = [send("action") for _ in range(3)]
    for t in ts:
        job(t, "interpret")
    endpoint = lambda t: path + "/turns/" + t["turn_id"]
    assert submit(a, endpoint(ts[2]) + "/cancel").json()["status"] == "cancelled"
    assert submit(b, endpoint(ts[0]) + "/confirm").status_code == 404
    key = uuid4()
    applied = submit(a, endpoint(ts[0]) + "/confirm", key=key).json()
    assert applied["status"] == "applied"
    assert submit(a, endpoint(ts[0]) + "/confirm", key=key).json() == applied
    assert submit(a, endpoint(ts[1]) + "/confirm").status_code == 409
    assert a.get(endpoint(ts[1])).json()["status"] == "stale"
    job(ts[0], "narrate")
    job(ts[0], "narrate")
    job(ts[0], "interpret")
    assert a.get(path).json()["version"] == 1
    assert a.get(endpoint(ts[0])).json()["outcome"] == applied["outcome"]
    assert (
        a.get(endpoint(ts[0])).json()["text"]
        in applied["outcome"]["effect"]["narrations"]
    )
    assert len(a.get(path + "/turns").json()) == 4
    print(
        "OK: accounts, isolated worlds, answer, cancel, stale, idempotency, duplicate jobs, persisted roll"
    )


if __name__ == "__main__":
    from api.app import app
    from storage.db import database
    from worker.service import process

    exercise(app, database, process)
