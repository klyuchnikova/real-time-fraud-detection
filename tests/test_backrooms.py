import unittest

from jsonschema import validate

from game.engine import BACKROOMS as game, DEFS, legal, propose, resolve, view
from game.language import candidates, local_answer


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
        self.assertEqual(
            public["map"], [dict(room="Приёмная нулевого этажа", neighbors=[])]
        )
        self.assertEqual(len(public["exits"]), 2)

    def test_escape_and_backtrack_for_key(self):
        state = game["initial"]
        for action, target in [
            ("go", "exchange"),
            ("wait", "operator"),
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
            ("avert", "photographer"),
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
            ("gallery", "photographer", "look"),
            ("exchange", "operator", "speak"),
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
            "в галерею",
            "галерея",
            "налево в галерею",
            "иду по левому коридору",
        ]:
            self.assertEqual(
                candidates(phrase, game, game["initial"])[0][0]["target"], "gallery"
            )
        _, gallery = play(game["initial"], "go", "gallery")
        self.assertEqual(candidates("назад", game, gallery)[0][0]["target"], "lobby")
        self.assertEqual(candidates("вперёд", game, gallery)[0], [])
        self.assertIn("pizza", gallery["items"])

    def test_safe_and_unsafe_phrases(self):
        state = dict(game["initial"], scene="gallery")
        for phrase, action in [
            ("Смотрю на фотографа", "look"),
            ("Не смотрю на фотографа", "avert"),
        ]:
            options, _ = candidates(phrase, game, state)
            self.assertEqual([a["id"] for a in options], [action])
        self.assertEqual(candidates("Использовать ключ", game, state)[0], [])
        _, state = play(state, "avert", "photographer")
        self.assertNotIn("look", [a["id"] for a in legal(game, state)])
