import json
import os
import secrets
import time
from http.cookiejar import CookieJar
from urllib.request import build_opener, HTTPCookieProcessor, Request
from uuid import uuid4

base = os.getenv("GAME_URL", "http://localhost:8080")
client = build_opener(HTTPCookieProcessor(CookieJar()))


def call(path, body=None, key=None):
    headers = {
        "Content-Type": "application/json",
        "Idempotency-Key": str(key or uuid4()),
    }
    req = Request(
        base + path,
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
    )
    with client.open(req, timeout=30) as response:
        return json.load(response)


def wait(path, statuses):
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        turn = call(path)
        if turn["status"] in statuses:
            return turn
        if turn["status"] not in ("queued", "applied"):
            raise RuntimeError(turn)
        time.sleep(0.5)
    raise TimeoutError(path)


def exercise():
    call(
        "/auth/register",
        {
            "username": "demo_" + secrets.token_hex(5),
            "password": secrets.token_urlsafe(18),
        },
    )
    run = call("/runs", {})
    path = "/runs/" + run["run_id"]

    def send(mode, text):
        turn = call(path + "/turns", dict(mode=mode, text=text))
        return path + "/turns/" + turn["turn_id"]

    answer = wait(send("question", "Как открыть калитку?"), ["answered"])
    assert "watch" not in answer["answer"]["sources"] and call(path)["version"] == 0
    proposal = send("action", "Вскрываю замок калитки отмычкой")
    wait(proposal, ["proposed"])
    assert call(proposal + "/cancel", {})["status"] == "cancelled"
    for version, text in enumerate(
        [
            "Пробую отпереть калитку отмычкой",
            "Обыскиваю шкаф в поисках линзы",
            "Подаю сигнал колоколом",
        ],
        1,
    ):
        turn = send("action", text)
        card = wait(turn, ["proposed"])
        key = uuid4()
        outcome = call(turn + "/confirm", {}, key)
        assert call(turn + "/confirm", {}, key) == outcome
        narrated = wait(turn, ["narrated"])
        assert (
            narrated["outcome"] == outcome["outcome"]
            and call(path)["version"] == version
        )
        print(
            card["proposal"]["label"],
            outcome["outcome"]["total"],
            narrated["text"],
            flush=True,
        )
    assert call(path)["state"]["ending"] in ("saved", "late")


if __name__ == "__main__":
    exercise()
