"""Unit tests for focus_guard.matcher."""

import unittest

from focus_guard.matcher import Affinity, DriftModel, Task, tokenize


class TestTokenize(unittest.TestCase):
    def test_case_folding_and_punctuation_stripping(self):
        self.assertEqual(
            tokenize("Python-3.12, Focus_Guard! (Test)"),
            ["python", "3", "12", "focus", "guard", "test"],
        )

    def test_empty_and_none(self):
        self.assertEqual(tokenize(""), [])
        self.assertEqual(tokenize(None), [])
        self.assertEqual(tokenize("...---!!!"), [])


class TestTask(unittest.TestCase):
    def test_string_deduplication_and_sorting(self):
        task = Task("Python focus, python! Guard")
        self.assertEqual(task.tokens, ["focus", "guard", "python"])
        self.assertEqual(task.keywords, {"focus", "guard", "python"})

    def test_list_and_tuple_inputs(self):
        from_list = Task(["Terminal", "python", "terminal", "GTK3"])
        from_tuple = Task(("Terminal", "python", "terminal", "GTK3"))
        expected = ["gtk3", "python", "terminal"]
        self.assertEqual(from_list.tokens, expected)
        self.assertEqual(from_tuple.tokens, expected)
        self.assertEqual(from_list.keywords, set(expected))

    def test_none_and_empty(self):
        for empty in (None, "", []):
            task = Task(empty)
            self.assertEqual(task.tokens, [])
            self.assertEqual(task.keywords, set())


class TestAffinity(unittest.TestCase):
    def test_empty_task_tokens_returns_one(self):
        aff = Affinity(Task(None))
        self.assertEqual(aff({"title": "Anything", "proc": "firefox"}), 1.0)

    def test_weights_individual_signals(self):
        aff = Affinity(Task("python"))
        self.assertAlmostEqual(aff({"title": "python"}), 0.45)
        self.assertAlmostEqual(aff({"proc": "python"}), 0.35)
        self.assertAlmostEqual(aff({"cwd": "/home/user/python"}), 0.10)
        self.assertAlmostEqual(aff({"url": "https://python.org"}), 0.10)
        self.assertAlmostEqual(
            aff({
                "title": "python",
                "proc": "python",
                "cwd": "/src/python",
                "url": "https://python.org",
            }),
            1.0,
        )
        self.assertAlmostEqual(aff({}), 0.0)

    def test_partial_matches_across_fields(self):
        aff = Affinity(Task("python focus"))
        sample = {
            "title": "Python Docs",         # 1/2 -> 0.45 * 0.5 = 0.225
            "proc": "python focus",         # 2/2 -> 0.35 * 1.0 = 0.350
            "cwd": "/home/omar/focus",      # 1/2 -> 0.10 * 0.5 = 0.050
            "url": "https://example.com",   # 0/2 -> 0.0
        }
        self.assertAlmostEqual(aff(sample), 0.625)


class TestDriftModel(unittest.TestCase):
    def test_initial_d_is_half(self):
        model = DriftModel()
        self.assertEqual(model._D, 0.5)

    def test_ewma_convergence(self):
        model_up = DriftModel(alpha=0.5)
        self.assertAlmostEqual(model_up.observe(0, 1.0), 0.75)
        self.assertAlmostEqual(model_up.observe(1000, 1.0), 0.875)
        for i in range(2, 30):
            model_up.observe(i * 1000, 1.0)
        self.assertAlmostEqual(model_up._D, 1.0, places=6)

        model_down = DriftModel(alpha=0.5)
        for i in range(30):
            model_down.observe(i * 1000, 0.0)
        self.assertAlmostEqual(model_down._D, 0.0, places=6)

    def test_time_decayed_evidence(self):
        model = DriftModel(tau=10.0)
        model.observe(0, 1.0)
        self.assertAlmostEqual(model.evidence(0), 1.0)
        # Half-life is tau seconds (10_000 ms)
        self.assertAlmostEqual(model.evidence(10_000), 0.5)
        self.assertAlmostEqual(model.evidence(20_000), 0.25)
        # Future entries relative to query t are ignored
        self.assertAlmostEqual(model.evidence(-1000), 0.0)

        # Additive across multiple samples
        model.observe(10_000, 0.5)
        self.assertAlmostEqual(model.evidence(10_000), 0.5 + 0.5)

    def test_pruning_older_than_four_tau(self):
        model = DriftModel(tau=10.0, maxlen=240)
        model.observe(0, 1.0)
        # Exactly 4 * tau * 1000 ms is NOT strictly greater, so still kept
        model.observe(40_000, 0.2)
        self.assertEqual(len(model._ring), 2)

        # Strictly older than 4 * tau * 1000 ms (40_001 - 0 > 40_000) is pruned
        model.observe(40_001, 0.0)
        self.assertEqual(len(model._ring), 2)
        self.assertEqual(model._ring[0][0], 40_000)

    def test_maxlen_capping(self):
        model = DriftModel(tau=1000.0, maxlen=5)
        for i in range(10):
            model.observe(i * 1000, 0.1 * i)
        self.assertEqual(len(model._ring), 5)
        self.assertEqual([t for t, _ in model._ring], [5000, 6000, 7000, 8000, 9000])


if __name__ == "__main__":
    unittest.main()
