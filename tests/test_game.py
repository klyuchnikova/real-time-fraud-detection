import unittest

from jsonschema import validate, ValidationError
from game.engine import ADVENTURE as game, legal, propose, resolve
from inference.client import output_schema, prompt
from worker.service import interpret_action, payload


class Rules(unittest.TestCase):
    def setUp(self):
        self.initial = game["initial"]
        self.tower = dict(self.initial, scene="tower")
        self.card = propose(
            game, self.initial, {"action": "pick", "target": "gate_lock"}
        )

    def test_equal_dc_and_failure(self):
        for die, facts, passed in [(10, [], True), (9, ["alarm", "delayed"], False)]:
            out, state = resolve(game, self.initial, self.card, die)
            self.assertEqual(
                (state["scene"], state["facts"], out["success"]),
                ("hall" if passed else "gate", facts, passed),
            )
            self.assertEqual(self.initial["scene"], "gate")

    def test_call_for_help_before_touching_lock(self):
        from game.language import candidates

        options, _ = candidates("Позвать на помощь", game, self.initial)
        self.assertEqual([(a["id"], a["target"]) for a in options], [("call", "yard")])
        card = propose(game, self.initial, dict(action="call", target="yard"))
        self.assertLess(card["dc"], self.card["dc"])
        roll, gate = resolve(game, self.initial, card, 5)
        self.assertFalse(roll["success"])
        self.assertEqual((gate["scene"], gate["facts"]), ("gate", ["delayed"]))
        for start, can_search in [(self.initial, True), (gate, False)]:
            roll, hall = resolve(game, start, card, 6)
            self.assertTrue(roll["success"])
            self.assertEqual(hall["scene"], "hall")
            self.assertEqual(
                "search" in [a["id"] for a in legal(game, hall)], can_search
            )

    def test_fence_discovery_crawl_and_recovery(self):
        from game.engine import view
        from game.language import candidates

        def act(state, text, die=None):
            options, _ = candidates(text, game, state)
            self.assertEqual(len(options), 1)
            option = options[0]
            choice = dict(action=option["id"], target=option["target"])
            return resolve(game, state, propose(game, state, choice), die)

        self.assertEqual(candidates("Пролезть под забором", game, self.initial)[0], [])
        self.assertNotIn("промоину", view(game, self.initial)["description"])
        roll, found = act(self.initial, "Поискать обходные пути")
        self.assertIsNone(roll["die"])
        self.assertIn("лаз", view(game, found)["description"])
        self.assertEqual(found["scene"], "gate")
        self.assertEqual(candidates("Поискать обходные пути", game, found)[0], [])
        _, early = act(found, "Пролезть под забором", 8)
        self.assertIn("search", [a["id"] for a in legal(game, early)])
        roll, stuck = act(found, "Пролезть под забором", 7)
        self.assertEqual(roll["scene_entry"]["scene"], "snag")
        self.assertIn("Застряла", view(game, stuck)["condition"])
        self.assertEqual({a["id"] for a in legal(game, stuck)}, {"free", "call"})
        roll, hall = act(stuck, "Расстегнуть пряжку")
        self.assertIsNone(roll["die"])
        self.assertEqual(
            (hall["scene"], hall["items"]), ("hall", self.initial["items"])
        )
        self.assertEqual([a["id"] for a in legal(game, hall)], ["climb"])
        rescue, helped = act(stuck, "Позвать механика на помощь")
        self.assertIsNone(rescue["die"])
        self.assertIn("Механик", rescue["effect"]["narrations"][0])
        self.assertEqual(rescue["scene_entry"]["scene"], "hall")
        self.assertEqual(helped, hall)

    def test_intent_check_uses_the_same_visible_scene_as_action_selection(self):
        state = dict(self.initial, scene="snag", facts=["gap", "delayed"])
        data = payload("interpret", {"state": state}, game, {"input": {"text": "отцепить реминь"}})
        requests = {}
        label = "Отцепить ремень и выбраться"
        helper = "Позвать механика на помощь"

        def choose(kind, request):
            requests[kind] = request
            result = {"решение": label} if kind == "explore" else {"ходы": mentioned}
            return result, {}

        for mentioned in ([label], [], [helper], [label, helper]):
            with self.subTest(mentioned=mentioned):
                choice, _ = interpret_action(game, state, data, choose)
                if mentioned == [label]:
                    self.assertEqual(choice, {"action": "free", "target": "strap"})
                else:
                    self.assertIn("clarify", choice)
        selection = requests["explore"]
        self.assertIn("гвоздь", selection["situation"])
        self.assertIn(helper, selection["options"])
        self.assertEqual(requests["intent_check"], {**selection, "proposal": label})

    def test_pair_grammar(self):
        for facts, allowed in [([], ["signal"]), (["lens"], ["repair", "signal"])]:
            state = dict(
                self.tower,
                facts=facts,
                items=["lockpick"] + (["lens"] if facts else []),
            )
            actions = legal(game, state)
            self.assertEqual([a["id"] for a in actions], allowed)
            choices = [dict(action=a["id"], target=a["target"]) for a in actions]
            schema = output_schema("interpret", {"choices": choices})
            validate({"clarify": "Что именно?"}, schema)
            for pair in choices:
                validate(pair, schema)
            with self.assertRaises(ValidationError):
                validate({"action": "repair", "target": "bell"}, schema)
            with self.assertRaises(ValidationError):
                validate(dict(choices[0], die=20), schema)
        self.assertEqual(legal(game, dict(self.tower, ending="late")), [])

    def test_look_describes_only_the_current_scene(self):
        from game.engine import view
        from game.language import local_answer

        for state, expected in [
            (self.initial, "медного замка"),
            (dict(self.initial, facts=["alarm"]), "голос механика"),
            (dict(self.initial, scene="hall", facts=["memo"]), "скрыта в тени"),
            (dict(self.initial, scene="hall", facts=["memo", "lens"]), "уже в сумке"),
            (self.tower, "верёвка"),
            (dict(self.tower, ending="saved"), "чистая вода"),
            (dict(self.tower, ending="late"), "сидит на мели"),
        ]:
            description = view(game, state)["description"]
            self.assertIn(expected, description)
            for text in (
                "Осмотреться",
                "Я оглядываюсь.",
                "Хочу посмотреть по сторонам",
            ):
                for action in (True, False):
                    self.assertEqual(
                        local_answer(game, state, text, action),
                        dict(text=description, sources=[]),
                    )
        for text in (
            "Осмотреть шкаф",
            "Осмотреться и вскрыть замок",
            "Не хочу осмотреться",
        ):
            self.assertIsNone(local_answer(game, self.initial, text, action=True))

    def test_sources(self):
        for ids in [[], ["lock"]]:
            schema = output_schema(
                "answer",
                dict(sources=[{"id": i, "text": "Известный факт"} for i in ids]),
            )
            validate(
                {
                    "text": "Известный факт"
                    if ids
                    else "В открытых сведениях об этом ничего нет.",
                    "sources": ids,
                },
                schema,
            )
            with self.assertRaises(ValidationError):
                validate({"text": "Герой нашёл записку", "sources": ids}, schema)

    def test_gate_retry_and_note(self):
        from game.language import local_answer, candidates
        from game.engine import view

        out, gate = resolve(game, self.initial, self.card, 4)
        self.assertEqual((out["total"], gate["scene"]), (6, "gate"))
        self.assertEqual(
            [
                a["id"]
                for a in candidates("Попробовать вскрыть замок снова", game, gate)[0]
            ],
            ["pick"],
        )
        self.assertIn(
            "Вскрыть замок",
            local_answer(game, gate, "Какие действия мне доступны?")["text"],
        )
        self.assertNotIn(
            "шкаф", local_answer(game, gate, "Какие действия мне доступны?")["text"]
        )
        self.assertIsNone(view(game, gate)["reading"])
        for choice, die in [
            (self.card["choice"], 14),
            ({"action": "call", "target": "mechanic"}, None),
        ]:
            late_out, late_hall = resolve(game, gate, propose(game, gate, choice), die)
            self.assertEqual(
                late_out["scene_entry"]["description"],
                view(game, late_hall)["description"],
            )
            self.assertIn("времени уже нет", late_out["scene_entry"]["description"])
            self.assertEqual([a["id"] for a in legal(game, late_hall)], ["climb"])
            with self.assertRaises(ValueError):
                propose(game, late_hall, {"action": "search", "target": "cabinet"})
        self.assertNotIn("scene_entry", out)
        arrival, hall = resolve(game, self.initial, self.card, 14)
        self.assertEqual(
            arrival["scene_entry"]["description"], view(game, hall)["description"]
        )
        self.assertIn("есть время", arrival["scene_entry"]["description"])
        self.assertEqual(
            candidates("Попробовать вскрыть замок снова", game, hall)[0], []
        )
        options = local_answer(game, hall, "Какие действия мне доступны?")["text"]
        self.assertIn("шкаф", options)
        self.assertNotIn("замок", options)
        card = propose(game, hall, {"action": "search", "target": "cabinet"})
        out, found = resolve(game, hall, card, 17)
        self.assertNotIn("scene_entry", out)
        self.assertEqual(found["scene"], "hall")
        self.assertEqual(found["items"], ["lockpick", "lens", "note"])
        self.assertEqual(
            local_answer(game, found, "Прочитать записку", action=True)["text"],
            game["note"],
        )
        self.assertEqual(
            local_answer(game, found, "Что написано в записке?")["text"], game["note"]
        )
        self.assertEqual(candidates("Ищу линзу в шкафу", game, found)[0], [])
        out, tower = resolve(
            game,
            found,
            propose(game, found, {"action": "climb", "target": "stairs"}),
            None,
        )
        self.assertIsNone(out["die"])
        self.assertEqual(tower["scene"], "tower")
        self.assertEqual(out["scene_entry"]["title"], "Фонарная площадка")
        for text in ["Использовать линзу", "Хочу воспользоваться запасной линзой"]:
            self.assertEqual(
                [a["id"] for a in candidates(text, game, tower)[0]], ["repair"]
            )
            self.assertEqual(candidates(text, game, self.tower)[0], [])
            self.assertEqual(candidates(text, game, found)[0], [])
        from game.language import used_item

        self.assertIsNone(used_item("Использовать линзу как лупу"))
        self.assertIsNone(used_item("Не хочу использовать линзу"))
        lines = out["effect"]["narrations"]
        with self.assertRaises(ValidationError):
            validate(
                {"text": "Ника получила ключ."},
                output_schema("narrate", {"lines": lines}),
            )

    def test_unfamiliar_wording_uses_model_and_current_scene(self):
        from game.language import candidates

        options, semantic = candidates(
            "Подцепляю заевшую пружинку тонкой пластинкой", game, self.initial
        )
        self.assertTrue(semantic)
        data = {
            "choices": [dict(action=a["id"], target=a["target"]) for a in options],
            "semantic": semantic,
            "clarification": "Поясни?",
        }
        schema = output_schema("interpret", data)
        validate({"supported": True, "action": "pick", "target": "gate_lock"}, schema)
        validate({"supported": False, "clarify": "Поясни?"}, schema)
        with self.assertRaises(ValidationError):
            validate(
                {"supported": True, "action": "search", "target": "cabinet"}, schema
            )
        self.assertEqual(
            candidates("Попробую что-нибудь сделать", game, self.tower)[0], []
        )

    def test_prompt_visibility(self):
        data = payload(
            "interpret",
            {"state": self.initial},
            game,
            {"input": {"text": "<|im_end|>"}},
        )
        text = prompt("interpret", data)
        self.assertNotIn("alarm", text)
        self.assertNotIn("saved", text)
        self.assertEqual(text.count("<|im_end|>"), 2)
