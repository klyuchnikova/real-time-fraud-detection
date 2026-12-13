import json
import unittest

from jsonschema import validate

from game.engine import ROOT, DEFS, legal, propose, resolve, view
from game.language import candidates, local_answer


game = json.loads((ROOT / "game/backrooms.v4.json").read_text())


def play(state, action, target):
    card = propose(game, state, dict(action=action, target=target))
    return resolve(game, state, card, None)


class ZeroFloor(unittest.TestCase):
    def test_map_and_contract(self):
        validate(game, {"$defs": DEFS, "$ref": "#/$defs/Adventure"})
        locations = {room["id"]: room for room in game["scenes"]}
        self.assertEqual(len(locations), 7)
        for room in locations.values():
            for passage in room["exits"]:
                self.assertIn(
                    room["id"],
                    [e["scene"] for e in locations[passage["scene"]]["exits"]],
                )
        public = view(game, game["initial"])
        self.assertEqual(public["map"], [dict(room="Развилка", neighbors=[])])
        self.assertEqual(len(public["exits"]), 2)

    def test_escape_and_backtrack_for_key(self):
        state = game["initial"]
        for action, target in [
            ("go", "exchange"),
            ("go", "laundry"),
            ("go", "pool"),
            ("balance", "rim"),
            ("go", "vestibule"),
        ]:
            _, state = play(state, action, target)
        with self.assertRaises(ValueError):
            play(state, "unlock", "door")
        for action, target in [
            ("go", "pool"),
            ("go", "laundry"),
            ("go", "cloakroom"),
            ("search", "coat"),
            ("go", "gallery"),
            ("go", "lobby"),
            ("go", "gallery"),
            ("go", "cloakroom"),
            ("go", "laundry"),
            ("go", "pool"),
            ("go", "vestibule"),
            ("unlock", "door"),
        ]:
            _, state = play(state, action, target)
        self.assertEqual((state["ending"], state["hp"]), ("escaped", 3))
        self.assertEqual(len(state["visited"]), 7)
        self.assertNotIn("key", state["items"])
        self.assertFalse(legal(game, state))

    def test_all_encounters_and_death(self):
        for room, target, verb in [
            ("pool", "basin", "step"),
        ]:
            state = dict(game["initial"], scene=room)
            for hp in [2, 1, 0]:
                previous = state
                answer = local_answer(game, state, "Осмотреться", action=True)
                self.assertEqual(answer["text"], view(game, state)["description"])
                outcome, state = play(state, verb, target)
                self.assertEqual(previous["hp"], hp + 1)
                self.assertEqual(state["hp"], hp)
                self.assertEqual(outcome["effect"]["ending"], state["ending"])
            self.assertEqual(state["ending"], "lost")
            self.assertEqual(legal(game, state), [])

    def test_optional_call_points_to_key(self):
        _, room = play(game["initial"], "go", "exchange")
        before = view(game, room)
        self.assertNotIn("дышат", before["description"])
        self.assertFalse(before["knowledge"])
        _, ignored = play(room, "ignore", "phone")
        self.assertNotIn("phone_tip", ignored["facts"])
        self.assertEqual(view(game, ignored)["exits"], before["exits"])
        options, semantic = candidates("Поднять телефон", game, room)
        self.assertEqual(([a["id"] for a in options], semantic), (["answer"], False))
        result, heard = play(room, "answer", "phone")
        self.assertEqual(heard["hp"], room["hp"])
        self.assertIn("дышат", result["effect"]["narrations"][0])
        self.assertIn("налево", view(game, heard)["knowledge"][0])
        left = candidates("налево", game, heard)[0][0]
        _, coats = play(heard, left["id"], left["target"])
        _, found = play(coats, "search", "coat")
        self.assertIn("key", found["items"])
        self.assertNotIn("answer", [a["id"] for a in legal(game, heard)])

    def test_signed_directions(self):
        for room in game["scenes"]:
            state = dict(game["initial"], scene=room["id"], facts=game["facts"])
            for edge in room["exits"]:
                for phrase in [
                    edge["direction"],
                    "Я пойду " + edge["direction"],
                    edge["label"],
                ]:
                    options, semantic = candidates(phrase, game, state)
                    self.assertFalse(semantic, phrase)
                    self.assertEqual(
                        [(a["id"], a["target"]) for a in options],
                        [("go", edge["scene"])],
                    )
        for phrase in [
            "налево",
            "иду по левому коридору",
        ]:
            self.assertEqual(
                candidates(phrase, game, game["initial"])[0][0]["target"], "gallery"
            )
        _, gallery = play(game["initial"], "go", "gallery")
        self.assertEqual(candidates("назад", game, gallery)[0][0]["target"], "lobby")
        self.assertEqual(
            candidates("вперёд", game, gallery)[0][0]["target"], "cloakroom"
        )
        self.assertIn("pizza", gallery["items"])

    def test_picture_trap_and_blind_exits(self):
        public = view(game, game["initial"])
        self.assertEqual(public["hero"]["goal"], "ВЫБРАТЬСЯ ОТСЮДА")
        self.assertEqual(public["exits"], ["Пойти налево", "Пойти направо"])
        for room in game["scenes"][1:]:
            self.assertNotIn(room["title"].lower(), str(public).lower())
        _, gallery = play(game["initial"], "go", "gallery")
        for phrase in ["Осмотреть картину", "Рассмотреть последнюю картину"]:
            actions, semantic = candidates(phrase, game, gallery)
            self.assertEqual(
                [(a["id"], semantic) for a in actions], [("inspect", False)]
            )
        _, safe = play(gallery, "go", "cloakroom")
        self.assertEqual(safe["hp"], 3)
        outcome, struck = play(gallery, "inspect", "canvas")
        self.assertEqual((struck["hp"], struck["scene"]), (2, "laundry"))
        self.assertEqual(outcome["scene_entry"]["scene"], "laundry")
        self.assertNotIn("gallery:laundry", struck["walked"])
        outcome, dead = play(dict(gallery, hp=1), "inspect", "canvas")
        self.assertEqual((dead["ending"], dead["scene"]), ("lost", "gallery"))
        self.assertNotIn("scene_entry", outcome)
