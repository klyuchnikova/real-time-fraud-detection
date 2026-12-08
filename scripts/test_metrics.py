import unittest

from metrics import summarize, throughput, timing


class MetricsTest(unittest.TestCase):
    def test_stream(self):
        result = timing(0, 1, 3, 4, 5)
        self.assertEqual(result, dict(ttft_ms=1000, tpot_ms=500, latency_ms=4000, tokens_s=2))

    def test_overlap(self):
        rows = [dict(start=0, end=3, output=10), dict(start=1, end=4, output=10)]
        self.assertEqual(throughput(rows), 5)

    def test_distribution(self):
        result = summarize([{'x': v} for v in (10, 2, 3)], ['x'], True)
        self.assertEqual(result['x_mean'], 5)
        self.assertEqual(result['x_median'], 3)
        self.assertEqual(result['x_p50'], 3)
        self.assertAlmostEqual(result['x_p95'], 9.3)
