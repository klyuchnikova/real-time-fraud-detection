import unittest
from unittest.mock import Mock

from game.engine import BACKROOMS, propose, resolve, view
from game.language import candidates, clarification, local_answer
from worker.service import interpret_action, payload


class PoolRoutes(unittest.TestCase):
    def setUp(self):
        self.game = BACKROOMS
        laundry = dict(self.game["initial"], scene="laundry")
        self.pool = self.walk(laundry, "go", "pool")

    def walk(self, state, action, target):
        card = propose(self.game, state, {"action": action, "target": target})
        return resolve(self.game, state, card, None)[1]

    def test_buttons_and_free_text_lead_to_the_same_places(self):
        expected = [
            "Пройти по верхней дорожке к белой двери",
            "Пройти через синюю дверь",
            "Спуститься по лестнице",
            "Пойти назад",
            "Пойти вперёд",
        ]
        self.assertEqual(view(self.game, self.pool)["exits"], expected)
        for phrase, action, target in [
            (expected[0], "go", "lost_property"),
            ("вперед", "go", "lost_property"),
            (expected[1], "go", "laundry"),
            ("назад", "go", "laundry"),
            (expected[2], "step", "basin"),
            ("я хочу спуститься к воде", "step", "basin"),
        ]:
            options, semantic = candidates(phrase, self.game, self.pool)
            self.assertFalse(semantic, phrase)
            self.assertEqual(
                [(a["id"], a["target"]) for a in options], [(action, target)]
            )
        hint = clarification(self.game, self.pool)
        for route in expected:
            self.assertNotIn(route.lower(), hint.lower())
        self.assertIn(
            "Подсказке", local_answer(self.game, self.pool, "Куда пойти?")["text"]
        )
        self.assertNotIn("полотенец", hint)

    def test_stairs_and_return_routes(self):
        wet = self.walk(self.pool, "step", "basin")
        self.assertEqual((wet["scene"], wet["hp"]), ("pool", 2))
        self.assertNotIn("Спуститься по лестнице", view(self.game, wet)["exits"])
        self.assertNotIn("спуститься", clarification(self.game, wet))
        self.assertEqual(
            candidates("спуститься по лестнице", self.game, wet), ([], False)
        )
        desk = self.walk(wet, "go", "lost_property")
        lobby = self.walk(desk, "go", "vestibule")
        desk = self.walk(lobby, "go", "lost_property")
        pool = self.walk(desk, "go", "pool")
        options, _ = candidates("назад", self.game, pool)
        self.assertEqual([a["target"] for a in options], ["lost_property"])
        self.assertEqual(candidates("вперёд", self.game, pool)[0][0]["target"], "laundry")
        self.assertEqual(len(view(self.game, pool)["exits"]), 4)

    def test_routes_at_the_lost_property_counter(self):
        start = self.game["initial"]
        doors = {
            "pool": "Пройти в дверь в бассейн",
            "clinic": "Пройти через стеклянную дверь",
            "vestibule": "Войти в кафельный коридор",
        }
        for entrance, label in doors.items():
            with self.subTest(entrance=entrance):
                state = self.walk(dict(start, scene=entrance), "go", "lost_property")
                visible = view(self.game, state)["exits"]
                self.assertEqual(set(visible), {*doors.values(), "Пойти назад"})
                for words in ("идти назад", "я хочу идти вперёд", "пойду дальше"):
                    lookup = Mock(side_effect=AssertionError("simple direction queried retrieval"))
                    data = payload("interpret", {"state": state}, self.game, {"input": {"text": words}}, lookup)
                    choice, _ = interpret_action(self.game, state, data, Mock(side_effect=AssertionError))
                    if words == "идти назад":
                        self.assertEqual(choice, {"action": "go", "target": entrance})
                    else:
                        question = choice["clarify"].lower()
                        self.assertNotIn(label.lower(), question)
                        for target, landmark in doors.items():
                            if target != entrance:
                                self.assertIn(landmark.lower(), question)

    def test_forward_and_back_follow_the_last_ordinary_move(self):
        desk = self.walk(self.pool, "go", "lost_property")
        for state, onward, back in [(self.pool, "lost_property", "laundry"),
                                    (self.walk(desk, "go", "pool"), "laundry", "lost_property")]:
            for text, target in [("вперёд", onward), ("назад", back)]:
                data = payload("interpret", {"state": state}, self.game, {"input": {"text": text}})
                choice, _ = interpret_action(self.game, state, data)
                self.assertEqual(choice, {"action": "go", "target": target})
        gallery = self.walk(self.game["initial"], "go", "gallery")
        forced = self.walk(gallery, "inspect", "canvas")
        data = payload("interpret", {"state": forced}, self.game, {"input": {"text": "пойти назад"}})
        choice, _ = interpret_action(self.game, forced, data)
        self.assertIn("жёлоб", choice["clarify"])

    def test_named_glass_door_keeps_its_destination(self):
        state = self.walk(self.pool, "go", "lost_property")
        label = "Пройти через стеклянную дверь"
        for text in ("идти в стеклянную дверь", "я пройду в дверь из стекла"):
            with self.subTest(text=text):
                data = payload("interpret", {"state": state}, self.game, {"input": {"text": text}}, lookup=lambda *_: [])

                def choose(kind, request):
                    if kind == "explore":
                        return {"решение": label}, {}
                    self.assertEqual(kind, "intent_check")
                    self.assertNotIn("Пойти вперёд", request["options"])
                    self.assertIn("Войти в кафельный коридор", request["options"])
                    return {"ходы": [label]}, {}

                choice, _ = interpret_action(self.game, state, data, choose)
                self.assertEqual(choice, {"action": "go", "target": "clinic"})

    def test_final_injury_keeps_the_room_story(self):
        for room, action, target in [
            ("pool", "step", "basin"),
            ("gallery", "inspect", "canvas"),
        ]:
            with self.subTest(room=room):
                healthy = dict(self.game["initial"], scene=room)
                card = propose(self.game, healthy, {"action": action, "target": target})
                injury, alive = resolve(self.game, healthy, card, None)
                last, lost = resolve(self.game, dict(healthy, hp=1), card, None)
                self.assertEqual(
                    last["effect"]["narrations"], injury["effect"]["narrations"]
                )
                self.assertEqual((lost["hp"], lost["scene"]), (0, alive["scene"]))
                self.assertIsNone(view(self.game, alive)["ending"])
                self.assertEqual(view(self.game, lost)["ending"], "Потерялся человек")
                self.assertEqual(view(self.game, lost)["condition"], "Без сознания")
                self.assertTrue(
                    view(self.game, lost)["description"].endswith("теряет сознание.")
                )
