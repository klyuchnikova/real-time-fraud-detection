import unittest
from unittest.mock import Mock

from jsonschema import ValidationError, validate

from game.engine import ADVENTURE, BACKROOMS, legal, propose, resolve, select
from game.language import candidates, command_text
from inference.client import output_schema
from worker.service import interpret_action, payload


class CommandPrefix(unittest.TestCase):
    def test_prefix_preserves_scripted_commands(self):
        for game in (BACKROOMS, ADVENTURE):
            for room in game["scenes"]:
                state = dict(game["initial"], scene=room["id"])
                for action in legal(game, state):
                    text = action["label"]
                    with self.subTest(scene=room["id"], text=text):
                        self.assertEqual(
                            candidates("Я хочу " + text.lower(), game, state),
                            candidates(text, game, state),
                        )

    def test_free_command_uses_same_retrieval_and_prompt(self):
        state = dict(BACKROOMS["initial"], scene="cloakroom")
        world = {"state": state}
        lookup = Mock(return_value=[])
        phrase = "потрогать столешницу"

        def prepare(text):
            turn = {"input": {"text": text}}
            data = payload("interpret", world, BACKROOMS, turn, lookup)
            lookup.assert_called_with(world, phrase)
            self.assertEqual(turn["input"]["text"], text)
            self.assertEqual(data.pop("text"), text)
            return data

        baseline = prepare(phrase)
        for text in [
            "Я хочу потрогать столешницу.",
            "Хочу потрогать столешницу",
            "Я   ХОЧУ, потрогать столешницу",
        ]:
            self.assertEqual(prepare(text), baseline)

    def test_model_sees_original_command_and_both_directions(self):
        state = BACKROOMS["initial"]
        for text in ("поти налево", "Пойти налево", "Я хочу пойти налево!"):
            data = payload(
                "interpret",
                {"state": state},
                BACKROOMS,
                {"input": {"text": text}},
                lookup=lambda *_: [],
            )

            def choose(kind, request):
                if kind == "intent_check":
                    return {"ходы": ["Пойти налево"]}, {}
                self.assertEqual(kind, "explore")
                self.assertEqual(request["text"], text)
                self.assertIn("Пойти направо", request["options"])
                answer = {"решение": "Пойти налево"}
                schema = output_schema(kind, request)
                validate(answer, schema)
                with self.assertRaises(ValidationError):
                    validate({"решение": "Пойти в неоткрытую тайную комнату"}, schema)
                return answer, {"output": 16}

            choice, stats = interpret_action(BACKROOMS, state, data, choose)
            self.assertEqual(propose(BACKROOMS, state, choice)["label"], "Пойти налево")
            self.assertEqual(stats["output"], 16)

    def test_preserves_negation_and_subordinate_clauses(self):
        for text in [
            "я не хочу открыть дверь",
            "я хочу, чтобы он открыл дверь",
            "хочу ли я открыть дверь?",
        ]:
            self.assertEqual(command_text(text), text)
        self.assertEqual(command_text("Я хочу не трогать пальто"), "не трогать пальто")


class Cloakroom(unittest.TestCase):
    def setUp(self):
        self.game = BACKROOMS
        self.state = dict(self.game["initial"], scene="cloakroom")

    def prepare(self, phrase, state=None):
        return payload(
            "interpret",
            {"state": state or self.state},
            self.game,
            {"input": {"text": phrase}},
            lookup=lambda *_: [
                {"id": "obj_cloakroom_coats", "text": "Влажная шерсть."}
            ],
        )

    def test_desk_and_absent_targets(self):
        for phrase in ["подойти к столу", "подойти к письменному столу"]:
            data = self.prepare(phrase)
            self.assertIn("письменный стол", data["surfaces"])
            result, _ = interpret_action(
                self.game,
                self.state,
                data,
                Mock(return_value=({"решение": "Подойти к письменному столу"}, {})),
            )
            self.assertIn("подходит к столу", result["impression"])
            self.assertNotIn("щек", result["impression"])
        self.assertNotIn("столб", self.prepare("подойти к столбу")["surfaces"])
        self.assertNotIn("вертолёт", self.prepare("подойти к вертолёту")["surfaces"])

    def test_rejects_unrelated_prose_and_absent_targets(self):
        for phrase in [
            "взломать компьютер на столе",
            "потрогать вертолёт рядом со стойкой",
            "посветить лазером на пальто",
        ]:
            data = self.prepare(phrase)
            result, _ = interpret_action(
                self.game,
                self.state,
                data,
                Mock(return_value=({"решение": "Уточнить заявку"}, {})),
            )
            self.assertIn("clarify", result)
        data = self.prepare("передвинуть стол")

        def generate(kind, req):
            if kind == "explore":
                answer = {
                    "решение": "Взаимодействовать с предметом · письменный стол",
                }
                schema = output_schema(kind, req)
                validate(answer, schema)
                with self.assertRaises(ValidationError):
                    validate(
                        {
                            "решение": "Взаимодействовать с предметом · компьютер",
                        },
                        schema,
                    )
                return answer, {}
            if kind == "react":
                self.assertNotIn("Влажная шерсть", str(req))
                return {
                    "surface": "письменный стол",
                    "impression": "Саша включает компьютер.",
                }, {}
            self.assertEqual(kind, "verify")
            self.assertEqual(req["заявка"], data["text"])
            self.assertNotIn("компьютер", req["факты"])
            return {"вердикт": "отклонить"}, {}

        self.assertIn(
            "clarify", interpret_action(self.game, self.state, data, generate)[0]
        )

    def test_looking_does_not_turn_into_touching(self):
        data = self.prepare("осмотреть письменный стол")
        seen = []

        def generate(kind, request):
            seen.append(kind)
            if kind == "explore":
                return {
                    "решение": "Взаимодействовать с предметом · письменный стол"
                }, {}
            if kind == "react":
                return {
                    "surface": "письменный стол",
                    "impression": "Саша ощупывает край стола.",
                }, {}
            if kind == "verify":
                return {"вердикт": "подходит"}, {}
            line = next(s for s in request["options"] if "Столешница пустая" in s)
            self.assertNotIn("На ощупь этот край шершавый.", request["options"])
            return {"решение": line}, {}

        result, _ = interpret_action(self.game, self.state, data, generate)
        self.assertIn("Столешница пустая", result["impression"])
        self.assertEqual(seen, ["explore", "react", "verify", "detail"])

    def test_each_coat_and_last_hp(self):
        for i in range(1, 6):
            target = f"coat_{i}"
            choice = {"action": "search", "target": target}
            card = propose(self.game, self.state, choice)
            self.assertEqual(self.state["hp"], 3)
            for hp in (1, 3):
                start = dict(self.state, hp=hp)
                outcome, after = resolve(self.game, start, card, None)
                self.assertEqual(after["hp"], hp - int(i != 3))
                self.assertEqual("key" in after["items"], i == 3)
                self.assertEqual(after["ending"] == "lost", i != 3 and hp == 1)
                if after["ending"]:
                    self.assertEqual(
                        outcome["effect"]["narrations"],
                        select(self.game, start, choice)["success"]["narrations"],
                    )
                with self.assertRaises(ValueError):
                    propose(self.game, after, choice)

    def test_declared_search_is_always_a_confirmable_move(self):
        phrase = "сунуть руку в карман второго пальто"
        data = self.prepare(phrase)
        generate = Mock(
            side_effect=[
                ({"решение": "Проверить второе пальто слева"}, {}),
                ({"ходы": ["Проверить второе пальто слева"]}, {}),
            ]
        )
        self.assertEqual(
            interpret_action(self.game, self.state, data, generate)[0],
            {"action": "search", "target": "coat_2"},
        )
        self.assertEqual(
            candidates("проверить второе пальто справа", self.game, self.state)[0][0][
                "target"
            ],
            "coat_4",
        )
        self.assertEqual(
            candidates("проверить карман пальто", self.game, self.state), ([], False)
        )
        for words in ("проверить карман пальто", "проверить второе пальто справа"):
            wrong_coat = Mock(return_value=({"решение": "Проверить первое пальто слева"}, {}))
            response, _ = interpret_action(self.game, self.state, self.prepare(words), wrong_coat)
            self.assertIn("clarify", response)
            wrong_coat.assert_called_once()
        spent = dict(self.state, facts=["coat_2"])
        self.assertNotIn(
            "Проверить второе пальто слева",
            [c["label"] for c in self.prepare(phrase, spent)["choices"]],
        )
        generate = Mock(return_value=({"решение": "Уточнить заявку"}, {}))
        response, _ = interpret_action(
            self.game, spent, self.prepare(phrase, spent), generate
        )
        self.assertIn("уже вывернут", response["clarify"])
