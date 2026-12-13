import json
import unittest
from pathlib import Path

from jsonschema import validate, ValidationError

from game.engine import ROOT, DEFS, propose, resolve, view
from game.language import candidates
from inference.client import output_schema
from worker.service import interpret_action, payload

game = json.loads((ROOT / "game/backrooms.v5.json").read_text())


def act(state, verb, target):
    card = propose(game, state, dict(action=verb, target=target))
    return resolve(game, state, card, None)[1]


class FloorFive(unittest.TestCase):
    def test_map_routes_and_images(self):
        rooms = {s["id"]: s for s in game["scenes"]}
        reached = {"lobby"}
        for room in rooms.values():
            state = dict(game["initial"], scene=room["id"])
            self.assertTrue(
                (
                    Path(__file__).resolve().parents[1]
                    / "web/backrooms"
                    / (room["id"] + ".webp")
                ).is_file()
            )
            for edge in room["exits"]:
                self.assertIn(
                    room["id"], [e["scene"] for e in rooms[edge["scene"]]["exits"]]
                )
                for phrase in [edge["direction"], edge["label"]]:
                    options, semantic = candidates(phrase, game, state)
                    self.assertFalse(semantic, phrase)
                    self.assertEqual(
                        [(a["id"], a["target"]) for a in options],
                        [("go", edge["scene"])],
                    )
        for _ in rooms:
            reached.update(e["scene"] for r in list(reached) for e in rooms[r]["exits"])
        self.assertEqual(len(reached), 11)

    def test_pockets_phone_and_escape(self):
        state = act(game["initial"], "go", "exchange")
        state = act(state, "answer", "phone")
        state = act(state, "go", "cloakroom")
        for i in [1, 2, 4, 5]:
            state = act(state, "search", f"coat_{i}")
            with self.assertRaises(ValueError):
                act(state, "search", f"coat_{i}")
        self.assertEqual(state["hp"], 1)
        state = act(state, "search_by_phone_tip", "coat_3")
        with self.assertRaises(ValueError):
            act(state, "search", "coat_3")
        state = act(state, "go", "backstage")
        state = act(state, "go", "vestibule")
        self.assertEqual(act(state, "unlock", "door")["ending"], "escaped")

    def test_lost_keys_pool_and_gallery(self):
        state = act(game["initial"], "go", "gallery")
        state = act(state, "inspect", "canvas")
        self.assertEqual((state["scene"], state["hp"]), ("laundry", 2))
        stopped = act(state, "stop", "washer")
        self.assertEqual(act(stopped, "start", "washer"), state)
        state = act(state, "go", "pool")
        state = act(state, "step", "basin")
        with self.assertRaises(ValueError):
            act(state, "step", "basin")
        state = act(state, "go", "lost_property")
        state = act(state, "take", "keys")
        state = act(state, "dry", "towel")
        state = act(act(state, "go", "pool"), "go", "vestibule")
        self.assertIsNone(act(state, "try", "locker_keys")["ending"])
        with self.assertRaises(ValueError):
            act(state, "unlock", "door")

    def test_grounded_free_action(self):
        state = game["initial"]
        data = payload(
            "interpret",
            {"state": state},
            game,
            {"input": {"text": "Трогаю стену ладонью"}},
            lookup=lambda *_: [],
        )
        self.assertIn("стена", data["surfaces"])
        schema = output_schema("react", {"reaction": {"surface": "стена"}})
        impression = dict(
            surface="стена", impression="Под пальцами шероховатая бумага."
        )
        validate(impression, schema)
        validate(impression, {"$defs": DEFS, "$ref": "#/$defs/Intent"})
        with self.assertRaises(ValueError):
            propose(game, state, impression)
        for invalid in [
            dict(impression, damage=1),
            dict(impression, surface="ключ"),
            dict(action="unlock", target="door"),
        ]:
            with self.assertRaises(ValidationError):
                validate(invalid, schema)
        self.assertNotIn("розетк", str(data))
        self.assertEqual(view(game, state)["exits"], ["Пойти налево", "Пойти направо"])

    def test_specific_trap_and_ambiguous_pocket(self):
        for phrase, room, expected in [
            ("Пригляжусь к тёмному пятну на той картине", "gallery", ["canvas"]),
            ("Проверю карман пальто", "cloakroom", []),
        ]:
            available, semantic = candidates(
                phrase, game, dict(game["initial"], scene=room)
            )
            self.assertFalse(semantic)
            self.assertEqual([a["target"] for a in available], expected)

    def test_cat_reactions_remain_available_after_meeting(self):
        def prepare(state, text):
            return payload("interpret", {"state": state}, game, {"input": {"text": text}}, lookup=lambda *_: [])

        state = dict(game["initial"], scene="clinic")
        call = "Подозвать кота"
        for met in (False, True):
            for label in (call, "Погладить кота", "Поймать кота"):
                with self.subTest(met=met, label=label):
                    data = prepare(state, label)

                    def choose(kind, request):
                        self.assertEqual(kind, "explore")
                        self.assertNotIn("Погладить кота", request["aliases"].get(call, []))
                        return {"решение": label}, {}

                    result, _ = interpret_action(game, state, data, choose)
                    if label == call and not met:
                        self.assertEqual(result, {"action": "call", "target": "cat"})
                    else:
                        self.assertEqual(result["impression"], data["attempts"][label]["result"])
                        self.assertEqual(result["surface"], "кот")
                        if label == "Поймать кота":
                            self.assertIn("обратно под батарею", result["impression"])
            if not met:
                state = act(state, "call", "cat")
                self.assertIn("cat", state["facts"])
        self.assertNotIn("Поймать кота", prepare(game["initial"], "Поймать кота")["attempts"])

    def test_worker_stores_impression_in_journal_only(self):
        from datetime import datetime, timezone
        from unittest.mock import MagicMock, patch
        from uuid import uuid4

        from worker.service import process

        world = dict(state=game["initial"], version=0, user_id=str(uuid4()))
        turn = dict(
            input=dict(mode="action", text="Трогаю стену ладонью"), status="queued"
        )
        job = dict(
            kind="interpret",
            schema_version=1,
            **{k: str(uuid4()) for k in ("run_id", "turn_id", "job_id")},
        )
        cursor = MagicMock()
        now = datetime.now(timezone.utc)
        cursor.fetchone.side_effect = [(0, now, now, None), (job["turn_id"],)]

        def generate(kind, data):
            if kind == "explore":
                option = "Взаимодействовать с предметом · стена"
                answer = {"решение": option}
                validate(answer, output_schema(kind, data))
                return answer, {}
            if kind == "verify":
                return {"вердикт": "подходит"}, {}
            self.assertEqual(kind, "react")
            self.assertEqual(data["reaction"]["surface"], "стена")
            return dict(surface="стена", impression="Бумага шершавая."), {}

        with (
            patch("worker.service.database") as db,
            patch("worker.service.turns", return_value=turn),
            patch("worker.service.run", return_value=(world, game)),
        ):
            db.return_value.__enter__.return_value = cursor
            process(job, generate, lookup=lambda *_: [])

        writes = [
            c.args
            for c in cursor.execute.call_args_list
            if c.args[0].startswith("UPDATE")
        ]
        self.assertEqual(len(writes), 1)
        sql, (status, reply, card, tid, expected) = writes[0]
        self.assertTrue(sql.startswith("UPDATE turns"))
        self.assertEqual(
            (status, card, tid, expected), ("answered", None, job["turn_id"], "queued")
        )
        import json

        self.assertEqual(
            json.loads(reply)["answer"], {"text": "Бумага шершавая.", "sources": []}
        )

    def test_back_after_movement_and_forced_arrival(self):
        from game.language import clarification

        room = act(game["initial"], "go", "gallery")
        for phrase in [
            "Пойти назад",
            "вернуться",
            "обратно",
            "пойти в предыдущую комнату",
        ]:
            choices, semantic = candidates(phrase, game, room)
            self.assertFalse(semantic)
            self.assertEqual([a["target"] for a in choices], ["lobby"])
        self.assertIn("Пойти назад", view(game, room)["exits"])
        forced = act(room, "inspect", "canvas")
        self.assertEqual(candidates("Пойти назад", game, forced), ([], False))
        self.assertNotIn("Пойти назад", view(game, forced)["exits"])
        self.assertIn("жёлоб", clarification(game, forced, "пойти назад"))
        pool = act(forced, "go", "pool")
        self.assertEqual(candidates("назад", game, pool)[0][0]["target"], "laundry")

    def test_free_command_retrieves_room_objects(self):
        room = dict(game["initial"], scene="laundry")
        world = dict(state=room, adventure="backrooms", revision=5)
        phrase = "попытаться открыть стиралку"
        from unittest.mock import Mock

        lookup = Mock(
            return_value=[dict(id="obj_laundry_washer", text="Защёлка удерживает люк.")]
        )
        data = payload("interpret", world, game, {"input": {"text": phrase}}, lookup)
        lookup.assert_called_once_with(world, phrase)
        self.assertIn("Защёлка", data["surfaces"]["стиралка"])
        for facts in ([], ["stopped"]):
            state = dict(room, facts=facts)
            data = payload(
                "interpret",
                dict(world, state=state),
                game,
                {"input": {"text": phrase}},
                lookup,
            )

            def choose(kind, request):
                label = "Попробовать открыть люк стиральной машины"
                self.assertEqual(kind, "explore")
                self.assertIn(label, request["options"])
                return {"решение": label}, {}

            result, _ = interpret_action(game, state, data, choose)
            self.assertEqual(result["surface"], "стекло машины")
            self.assertIn("защёлка", result["impression"].lower())
