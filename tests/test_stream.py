import io
import json
import unittest
from unittest.mock import patch

from inference.client import generate


class StructuredStream(unittest.TestCase):
    def generate(self, events):
        chunks = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
        with patch(
            "inference.client.post",
            side_effect=[io.BytesIO(b'{"tokens":[1,2]}'), io.BytesIO(chunks)],
        ):
            return generate(
                "interpret", {"choices": [{"action": "pick", "target": "gate_lock"}]}
            )

    def test_disconnect(self):
        with self.assertRaisesRegex(ValueError, "incomplete_stream"):
            self.generate([{"content": '{"action":'}])

    def test_limit_with_partial_object(self):
        with self.assertRaises(json.JSONDecodeError):
            self.generate(
                [
                    {"content": '{"action":"pick"'},
                    {"stop": True, "timings": {"prompt_n": 2, "predicted_n": 5}},
                ]
            )

    def test_split_sse_object(self):
        output, stats = self.generate(
            [
                {"content": '{"action":"pick",'},
                {"content": '"target":"gate_lock"}'},
                {
                    "stop": True,
                    "timings": {"cache_n": 1, "prompt_n": 1, "predicted_n": 7},
                },
            ]
        )
        self.assertEqual(output, {"action": "pick", "target": "gate_lock"})
        self.assertEqual(stats["cache_n"] + stats["prompt_n"], 2)
