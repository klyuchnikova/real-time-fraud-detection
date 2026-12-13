import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY = json.loads((ROOT / "game/beacon.v2.json").read_text())
ADVENTURE = json.loads((ROOT / "game/beacon.v6.json").read_text())
BACKROOMS = json.loads((ROOT / "game/backrooms.v10.json").read_text())
ADVENTURES = {g["id"]: g for g in (ADVENTURE, BACKROOMS)}
DEFS = json.loads((ROOT / "contracts/domain.json").read_text())["$defs"]


def scene(game, state):
    return next(s for s in game["scenes"] if s["id"] == state["scene"])


def legal(game, state):
    if state["ending"]:
        return []
    location = scene(game, state)
    actions = [
        a
        for a in location["actions"]
        if set(a["requires"]) <= set(state["facts"])
        and not set(a.get("unless", [])) & set(state["facts"])
        and a["item"] in [None, *state["items"]]
    ]
    for passage in location.get("exits", []):
        if set(passage["requires"]) <= set(state["facts"]):
            target = passage["scene"]
            title = scene(game, {"scene": target})["title"]
            effect = dict(
                scene=target,
                add_facts=[],
                ending=None,
                narrations=[
                    f"Ты переходишь в другую комнату. На двери табличка «{title}»."
                ],
            )
            if "walked" in state:
                effect["narrations"] = ["Ты выбираешь проход и идёшь дальше."]
            actions.append(
                dict(
                    id="go",
                    target=target,
                    label=passage["label"],
                    aliases=[
                        title
                        if "walked" not in state or target in state["visited"]
                        else passage["direction"],
                        *passage.get("aliases", []),
                        passage.get(
                            "direction",
                            {"gallery": "налево", "exchange": "направо"}.get(target, "")
                            if location["id"] == "lobby"
                            else "",
                        ),
                        *(
                            ["назад", "обратно"]
                            if state.get("previous_scene") == target
                            else []
                        ),
                    ],
                    item=None,
                    dc=None,
                    requires=passage["requires"],
                    success=effect,
                    failure=effect,
                )
            )
    return actions


def relative_routes(game, state, actions):
    if game["id"] != "backrooms" or game["version"] < 8 or state["ending"]:
        return {}
    passages = {a["target"]: a["label"] for a in actions if a["id"] == "go"}
    entrance = passages.pop(state.get("previous_scene"), None)
    return {
        "Пойти назад": [entrance] if entrance else [],
        "Пойти вперёд": list(passages.values()),
    }


def select(game, state, choice):
    return next(
        (
            a
            for a in legal(game, state)
            if (a["id"], a["target"]) == (choice.get("action"), choice.get("target"))
        ),
        None,
    )


def propose(game, state, choice):
    action = select(game, state, choice)
    if action is None:
        raise ValueError("unavailable_action")
    return dict(choice=choice, label=action["label"], dc=action["dc"])


def resolve(game, state, proposal, die):
    if proposal != propose(game, state, proposal["choice"]):
        raise ValueError("invalid_proposal")
    action = select(game, state, proposal["choice"])
    if action["dc"] is None:
        die, bonus, total, success = None, 0, None, True
    else:
        if not isinstance(die, int) or not 1 <= die <= 20:
            raise ValueError("invalid_roll")
        bonus = state["dex"]
        total = die + bonus
        success = total >= action["dc"]
    effect = action["success" if success else "failure"]
    outcome = dict(die=die, bonus=bonus, total=total, success=success, effect=effect)
    items = list(dict.fromkeys(state["items"] + effect.get("add_items", [])))
    next_state = dict(
        state,
        scene=effect["scene"],
        items=[i for i in items if i not in effect.get("remove_items", [])],
        ending=effect["ending"],
        facts=sorted(
            set(state["facts"])
            .union(effect["add_facts"])
            .difference(effect.get("remove_facts", []))
        ),
    )
    if "hp" in state:
        next_state["hp"] = max(0, state["hp"] - effect.get("damage", 0))
        if next_state["hp"] == 0:
            next_state["ending"] = "lost"
            outcome["effect"] = dict(effect, ending="lost")
            if game["version"] < 8:
                fatal = (
                    effect.get("fatal_narration")
                    or effect["narrations"][0] + " Свет гаснет окончательно."
                )
                if "walked" in state and next_state["scene"] != state["scene"]:
                    next_state["scene"] = state["scene"]
                    outcome["effect"]["scene"] = state["scene"]
                    fatal = effect.get("fatal_narration", "Ты падаешь. Свет гаснет.")
                outcome["effect"]["narrations"] = [fatal]
        if "walked" in state and action["id"] == "go":
            path = ":".join(sorted([state["scene"], next_state["scene"]]))
            next_state["walked"] = list(dict.fromkeys([*state["walked"], path]))
        next_state["visited"] = list(
            dict.fromkeys([*state["visited"], next_state["scene"]])
        )
    if next_state["scene"] != state["scene"]:
        if "visited" in state:
            if "walked" not in state or action["id"] == "go":
                next_state["previous_scene"] = state["scene"]
            else:
                next_state.pop("previous_scene", None)
        arrived = (
            dict(next_state, ending=None)
            if game["id"] == "backrooms" and game["version"] >= 8
            else next_state
        )
        location = view(game, arrived)
        outcome["scene_entry"] = dict(
            scene=next_state["scene"],
            title=location["title"],
            description=location["description"],
        )
    return outcome, next_state


def view(game, state):
    location = scene(game, state)
    labels = game.get("labels", LEGACY["labels"])
    found_lens = (
        "lens" in state["facts"]
        and "lens" not in state["items"]
        and game["version"] == 1
    )
    items = state["items"] + (["lens"] if found_lens else [])
    condition = "Промокла на вахте, руки уверенно держат инструмент."
    if "alarm" in state["facts"] and game["version"] >= 2:
        condition = "Пальцы озябли после возни с замком. Отмычки целы."
    condition = location.get("condition", condition)
    ending = labels.get(state["ending"])
    description = next(
        (
            o["description"]
            for o in location.get("observations", [])
            if o["fact"] in state["facts"]
        ),
        location["description"],
    )
    description = " ".join(
        [description]
        + [
            detail["description"]
            for detail in location.get("details", [])
            if detail["fact"] in state["facts"]
        ]
    )
    signs = [
        f"{edge['direction'].capitalize()} — {scene(game, {'scene': edge['scene']})['title'].lower()}"
        for edge in location.get("exits", [])
        if "direction" in edge and "walked" not in state
    ]
    if signs:
        description += " На указателе: " + "; ".join(signs) + "."
    if ending:
        condition = "Вахта окончена."
        description = game.get("ending_descriptions", {}).get(
            state["ending"], ending + "."
        )
    extra = {}
    available = legal(game, state)
    if "hp" in state:
        exhausted = "Без сознания" if game["version"] >= 8 else "Погиб"
        condition = [exhausted, "Едва держишься", "Ранен", "Цел"][state["hp"]]
        if "routes" in location:
            labels_by_choice = {(a["id"], a["target"]): a["label"] for a in available}
            extra["exits"] = [
                label
                for route in location["routes"]
                if (label := labels_by_choice.get((route["action"], route["target"])))
            ]
        else:
            passages = [a for a in available if a["id"] == "go"]
            extra["exits"] = [a["label"] for a in passages]
            if game["version"] < 8 and any(a["target"] == state.get("previous_scene") for a in passages):
                extra["exits"].append("Пойти назад")
        for label, paths in relative_routes(game, state, available).items():
            if len(paths) == 1 and label not in extra["exits"]:
                extra["exits"].append(label)
        extra["map"] = [
            dict(
                room=location["title"],
                neighbors=[
                    scene(game, {"scene": edge["scene"]})["title"]
                    for edge in location["exits"]
                    if edge["scene"] in state["visited"]
                    and (
                        "walked" not in state
                        or ":".join(sorted([location["id"], edge["scene"]]))
                        in state["walked"]
                    )
                    and set(edge["requires"]) <= set(state["facts"])
                ],
            )
            for location in game["scenes"]
            if location["id"] in state["visited"]
        ]
    return dict(
        **extra,
        **({"briefing": game["briefing"]} if "briefing" in game else {}),
        hero=game.get("hero", LEGACY["hero"]),
        condition=condition,
        title=location.get(
            "title",
            {"gate": "Калитка", "hall": "Зал маяка", "tower": "Фонарная башня"}.get(
                state["scene"], state["scene"]
            ),
        ),
        description=description,
        inventory=[labels[i] for i in items],
        knowledge=[labels[f] for f in state["facts"] if f != "lens"],
        actions=[a["label"] for a in available],
        reading=game.get("note") if "note" in items else None,
        ending=ending,
    )
