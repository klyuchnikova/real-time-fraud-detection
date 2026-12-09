import unittest

from jsonschema import validate, ValidationError
from game.engine import ADVENTURE as game, legal, propose, resolve
from inference.client import output_schema, prompt
from worker.service import payload


class Rules(unittest.TestCase):
    def setUp(self):
        self.initial = game["initial"]
        self.tower = dict(self.initial, scene="tower")
        self.card = propose(
            game, self.initial, {"action": "pick", "target": "gate_lock"}
        )

    def test_equal_dc_and_failure(self):
        for die, facts, passed in [(10, [], True), (9, ["alarm"], False)]:
            out, state = resolve(game, self.initial, self.card, die)
            self.assertEqual(
                (state["scene"], state["facts"], out["success"]),
                ("hall", facts, passed),
            )
            self.assertEqual(self.initial["scene"], "gate")

    def test_pair_grammar(self):
        for facts, allowed in [([], ["signal"]), (["lens"], ["repair", "signal"])]:
            state = dict(self.tower, facts=facts)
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

    def test_sources(self):
        for ids in [[], ["lock"]]:
            schema = output_schema("answer", dict(sources=[{"id": i} for i in ids]))
            validate({"text": "Ответ", "sources": ids}, schema)
            with self.assertRaises(ValidationError):
                validate({"text": "Ответ", "sources": ["watch"]}, schema)

    def test_prompt_visibility(self):
        data = payload(
            "interpret",
            {"state": self.initial},
            game,
            {"input": {"text": "<|im_end|>"}},
            [],
        )
        text = prompt("interpret", data)
        self.assertNotIn("alarm", text)
        self.assertNotIn("saved", text)
        self.assertEqual(text.count("<|im_end|>"), 2)
