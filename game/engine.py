import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADVENTURE = json.loads((ROOT / "game/beacon.v1.json").read_text())
DEFS = json.loads((ROOT / "contracts/domain.json").read_text())["$defs"]


def scene(game, state):
    return next(s for s in game["scenes"] if s["id"] == state["scene"])


def legal(game, state):
    if state["ending"]:
        return []
    return [
        a
        for a in scene(game, state)["actions"]
        if set(a["requires"]) <= set(state["facts"])
        and a["item"] in [None, *state["items"]]
    ]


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
    if proposal != propose(game, state, proposal["choice"]) or not 1 <= die <= 20:
        raise ValueError("invalid_roll")
    action = select(game, state, proposal["choice"])
    total = die + state["dex"]
    success = total >= action["dc"]
    effect = action["success" if success else "failure"]
    outcome = dict(
        die=die, bonus=state["dex"], total=total, success=success, effect=effect
    )
    return outcome, dict(
        state,
        scene=effect["scene"],
        ending=effect["ending"],
        facts=sorted(set(state["facts"]).union(effect["add_facts"])),
    )
