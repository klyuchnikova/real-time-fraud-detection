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


def check_first_directions():
    for text in ("поти пойти на лева", "пойти нелево"):
        world = call("/runs", {"adventure": "backrooms"})
        path = "/runs/" + world["run_id"]
        turn = call(path + "/turns", {"mode": "action", "text": text})
        uri = path + "/turns/" + turn["turn_id"]
        proposal = wait(uri, ["proposed"])
        assert proposal["base_version"] == 0
        assert proposal["proposal"]["choice"] == {"action": "go", "target": "gallery"}
        assert call(path)["state"]["scene"] == "lobby"
        call(uri + "/confirm", {})
        wait(uri, ["narrated"])
        assert call(path)["state"]["scene"] == "gallery"


def exercise():
    call(
        "/auth/register",
        {
            "username": "demo_" + secrets.token_hex(5),
            "password": secrets.token_urlsafe(18),
        },
    )
    check_first_directions()
    run = call("/runs", {})
    path = "/runs/" + run["run_id"]

    def send(mode, text):
        turn = call(path + "/turns", dict(mode=mode, text=text))
        return path + "/turns/" + turn["turn_id"]

    def look():
        before = call(path)
        turn = wait(send("action", "Осмотреться"), ["answered"])
        assert turn["answer"] == {"text": before["view"]["description"], "sources": []}
        assert call(path) == before

    look()
    answer = wait(send("question", "Как открыть калитку?"), ["answered"])
    assert "watch" not in answer["answer"]["sources"] and call(path)["version"] == 0

    def choice(text, label):
        turn = send("action", text)
        card = wait(turn, ["proposed", "clarify"])
        if card["status"] == "clarify":
            assert label in call(path)["view"]["actions"]
            turn = send("action", label)
            card = wait(turn, ["proposed"])
        assert card["proposal"]["label"] == label
        return turn

    def apply(text, label):
        before = call(path)
        turn = choice(text, label)
        key = uuid4()
        outcome = call(turn + "/confirm", {}, key)
        assert call(turn + "/confirm", {}, key) == outcome
        narrated = wait(turn, ["narrated"])
        assert narrated["text"] in outcome["outcome"]["effect"]["narrations"]
        after = call(path)
        assert after["version"] == before["version"] + 1
        entry = narrated["outcome"].get("scene_entry")
        if after["state"]["scene"] != before["state"]["scene"]:
            assert entry == dict(
                scene=after["state"]["scene"],
                title=after["view"]["title"],
                description=after["view"]["description"],
            )
            assert outcome["outcome"]["scene_entry"] == entry
        else:
            assert entry is None
        print(label, narrated["text"], flush=True)
        return call(path)

    gate = "Вскрыть замок калитки"
    proposal = choice("Попробовать открыть замок отмычкой", gate)
    assert call(proposal + "/cancel", {})["status"] == "cancelled"
    world = apply("Попробовать вскрыть замок снова", gate)
    if world["state"]["scene"] == "gate":
        assert gate in world["view"]["actions"] and "alarm" in world["state"]["facts"]
        world = apply("Позвать механика", "Позвать механика")
    assert world["state"]["scene"] == "hall"
    look()
    assert wait(send("action", "Попробовать вскрыть замок снова"), ["clarify"])
    answer = wait(send("question", "Какие действия мне доступны?"), ["answered"])[
        "answer"
    ]["text"]
    if "alarm" in world["state"]["facts"]:
        assert "шкаф" not in answer and "лестнице" in answer
        turn = wait(send("action", "Обыскать шкаф с линзами"), ["clarify"])
        assert "нет времени" in turn["text"]
    else:
        assert "шкаф" in answer and "замок" not in answer
        world = apply("Обыскиваю шкаф в поисках линзы", "Обыскать шкаф с линзами")
        assert "note" in world["state"]["items"]
        assert (
            wait(send("action", "Прочитать записку"), ["answered"])["answer"]["text"]
            == world["view"]["reading"]
        )
    world = apply("Подняться по лестнице к фонарю", "Подняться по лестнице к фонарю")
    assert world["state"]["scene"] == "tower"
    look()
    if "lens" in world["state"]["items"]:
        proposal = wait(send("action", "Использовать линзу"), ["proposed"])
        assert proposal["proposal"]["choice"] == {"action": "repair", "target": "lamp"}
        assert (
            call(path + "/turns/" + proposal["turn_id"] + "/cancel", {})["status"]
            == "cancelled"
        )
    else:
        assert wait(send("action", "Использовать линзу"), ["clarify"])
    world = apply("Подаю сигнал колоколом", "Подать сигнал колоколом")
    assert world["state"]["ending"] in ("saved", "late")


if __name__ == "__main__":
    exercise()
