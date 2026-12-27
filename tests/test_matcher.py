"""Unit tests for focus_guard.matcher."""

import os
import tempfile
import unittest
from unittest import mock

from focus_guard.matcher import (
    APP_ALIASES,
    DISTRACTION_KEYWORDS,
    STOPWORDS,
    Affinity,
    DriftModel,
    Evaluator,
    RuleStore,
    Task,
    keyword_blocker,
    tokenize,
)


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
        self.assertEqual(task.raw, "Python focus, python! Guard")
        self.assertEqual(task.all_tokens, ["focus", "guard", "python"])
        self.assertEqual(task.tokens, ["guard", "python"])
        self.assertEqual(task.keywords, {"guard", "python"})

    def test_stopword_stripping_and_fallback(self):
        task = Task("be in the antigravity terminal")
        self.assertEqual(task.tokens, ["antigravity", "terminal"])
        self.assertEqual(task.keywords, {"antigravity", "terminal"})

        # Fallback to all_tokens when every token is a stopword
        all_stop = Task("be in the")
        self.assertEqual(all_stop.tokens, ["be", "in", "the"])
        self.assertEqual(all_stop.keywords, {"be", "in", "the"})

    def test_list_and_tuple_inputs(self):
        from_list = Task(["Terminal", "python", "terminal", "GTK3"])
        from_tuple = Task(("Terminal", "python", "terminal", "GTK3"))
        expected = ["gtk3", "python", "terminal"]
        self.assertEqual(from_list.raw, "Terminal python terminal GTK3")
        self.assertEqual(from_list.tokens, expected)
        self.assertEqual(from_tuple.tokens, expected)
        self.assertEqual(from_list.keywords, set(expected))

    def test_none_and_empty(self):
        for empty in (None, "", []):
            task = Task(empty)
            self.assertEqual(task.raw, "")
            self.assertEqual(task.all_tokens, [])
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
        aff = Affinity(Task("python guard"))
        sample = {
            "title": "Python Docs",         # 1/2 -> 0.45 * 0.5 = 0.225
            "proc": "python guard",         # 2/2 -> 0.35 * 1.0 = 0.350
            "cwd": "/home/omar/guard",      # 1/2 -> 0.10 * 0.5 = 0.050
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

    def test_maxlen_zero_and_negative_clears_ring(self):
        for maxlen in (0, -3):
            model = DriftModel(tau=1000.0, maxlen=maxlen)
            model.observe(0, 1.0)
            model.observe(1000, 0.5)
            self.assertEqual(model._ring, [])


class TestRuleStore(unittest.TestCase):
    def test_missing_and_invalid_json_handled_gracefully(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "nested", "rules.json")
            store = RuleStore(path)
            self.assertEqual(
                store.list_rules(),
                {
                    "trusted_apps": [],
                    "flagged_apps": [],
                    "trusted_keywords": [],
                    "flagged_keywords": [],
                },
            )

            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("{invalid json")
            store2 = RuleStore(path)
            self.assertEqual(store2.list_rules()["trusted_apps"], [])

    def test_corrupt_and_non_object_json_is_quarantined(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            for i, content in enumerate(("{invalid json", "[]", "null", '"text"')):
                with self.subTest(content=content):
                    path = os.path.join(tmpdir, f"rules-{i}.json")
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(content)
                    with mock.patch(
                        "focus_guard.state.time.strftime",
                        return_value="20261222T000000Z",
                    ):
                        store = RuleStore(path)
                    self.assertEqual(store.list_rules()["trusted_apps"], [])
                    self.assertFalse(os.path.exists(path))
                    backup = f"{path}.corrupt-20261222T000000Z"
                    self.assertTrue(os.path.exists(backup))
                    with open(backup, "r", encoding="utf-8") as f:
                        self.assertEqual(f.read(), content)
                    store.trust_app("firefox")
                    with open(backup, "r", encoding="utf-8") as f:
                        self.assertEqual(f.read(), content)

    def test_failed_add_and_remove_restore_in_memory_rules(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rules.json")
            store = RuleStore(path)
            store.trust_app("firefox")

            with mock.patch.object(store, "save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    store.flag_app("steam")
            self.assertEqual(store.list_rules()["trusted_apps"], ["firefox"])
            self.assertEqual(store.list_rules()["flagged_apps"], [])

            with mock.patch.object(store, "save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    store.remove_rule("trusted_apps", "firefox")
            self.assertEqual(store.list_rules()["trusted_apps"], ["firefox"])

    def test_save_replace_failure_leaves_existing_rules_file_untouched(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rules.json")
            store = RuleStore(path)
            store.trust_app("firefox")
            with open(path, "r", encoding="utf-8") as f:
                before = f.read()
            with (
                mock.patch(
                    "focus_guard.matcher.os.replace",
                    side_effect=OSError("read-only"),
                ),
                self.assertRaises(OSError),
            ):
                store.flag_app("steam")
            self.assertEqual(store.list_rules()["flagged_apps"], [])
            with open(path, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), before)
            leftovers = [
                name for name in os.listdir(tmpdir) if name.startswith(".rules_")
            ]
            self.assertEqual(leftovers, [])

    def test_persistence_normalization_and_removal(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rules.json")
            store = RuleStore(path)
            store.trust_app("  Xfce4-Terminal ")
            store.trust_app("alacritty")
            store.trust_app("ALACRITTY")
            store.flag_app("Steam")
            store.trust_keyword("Docs")
            store.flag_keyword("Reddit")

            reloaded = RuleStore(path)
            self.assertEqual(
                reloaded.list_rules(),
                {
                    "trusted_apps": ["alacritty", "xfce4-terminal"],
                    "flagged_apps": ["steam"],
                    "trusted_keywords": ["docs"],
                    "flagged_keywords": ["reddit"],
                },
            )

            self.assertTrue(reloaded.remove_rule("trusted_apps", "ALACRITTY"))
            self.assertFalse(reloaded.remove_rule("trusted_apps", "missing"))
            reloaded2 = RuleStore(path)
            self.assertEqual(
                reloaded2.list_rules()["trusted_apps"], ["xfce4-terminal"]
            )

    def test_restore_snapshot_roundtrip_and_normalization(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rules.json")
            store = RuleStore(path)
            store.trust_app("firefox")
            store.flag_keyword("reddit")
            snapshot = store.list_rules()

            store.trust_app("alacritty")
            store.flag_app("steam")
            store.trust_keyword("docs")
            restored = store.restore(snapshot)
            self.assertEqual(restored, snapshot)
            self.assertEqual(RuleStore(path).list_rules(), snapshot)

            cleaned = store.restore(
                {
                    "trusted_apps": [" Firefox ", "FIREFOX", "", 7],
                    "flagged_apps": ["Steam"],
                    "unknown_kind": ["ignored"],
                }
            )
            self.assertEqual(
                cleaned,
                {
                    "trusted_apps": ["7", "firefox"],
                    "flagged_apps": ["steam"],
                    "trusted_keywords": [],
                    "flagged_keywords": [],
                },
            )
            self.assertEqual(RuleStore(path).list_rules(), cleaned)

    def test_restore_rejects_non_dict_and_rolls_back_on_save_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rules.json")
            store = RuleStore(path)
            store.trust_app("firefox")
            before = store.list_rules()
            with self.assertRaises(ValueError):
                store.restore(["firefox"])
            self.assertEqual(store.list_rules(), before)

            with mock.patch(
                "focus_guard.matcher.os.replace",
                side_effect=OSError("disk full"),
            ):
                with self.assertRaises(OSError):
                    store.restore({"trusted_apps": ["other"]})
            self.assertEqual(store.list_rules(), before)
            self.assertEqual(RuleStore(path).list_rules(), before)

    def test_save_calls_fsync(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "rules.json")
            store = RuleStore(path)
            with mock.patch(
                "focus_guard.matcher.os.fsync", wraps=os.fsync
            ) as mock_fsync:
                store.trust_app("firefox")
            self.assertEqual(mock_fsync.call_count, 1)
            self.assertIsInstance(mock_fsync.call_args[0][0], int)


class TestEvaluator(unittest.TestCase):
    def setUp(self):
        self.ev = Evaluator()

    def test_empty_task_returns_default_on_task(self):
        res = self.ev.evaluate(Task(None), {"title": "YouTube", "proc": "firefox"})
        self.assertTrue(res["on_task"])
        self.assertEqual(res["score"], 1.0)
        self.assertEqual(res["matched_by"], "default")

    def test_exact_user_bug_antigravity_terminal(self):
        task = Task("be in the antigravity terminal")
        sample = {
            "proc": "xfce4-terminal",
            "cls": "Xfce4-terminal",
            "title": "Terminal - OC",
        }
        res = self.ev.evaluate(task, sample)
        self.assertTrue(res["on_task"])
        self.assertEqual(res["score"], 1.0)
        self.assertEqual(res["matched_by"], "goal_match")

    def test_prefix_matching(self):
        task = Task("python")
        res = self.ev.evaluate(task, {"proc": "python3", "title": "script"})
        self.assertTrue(res["on_task"])
        self.assertEqual(res["matched_by"], "goal_match")
        self.assertEqual(res["reason"], "Matched goal keyword 'python' via 'python3'")

        # Short (< 4 char) goal keywords must not prefix-match unrelated words
        for short_kw, unrelated in (
            ("app", "apple"),
            ("bug", "buggy"),
            ("run", "running"),
        ):
            res_short = self.ev.evaluate(
                Task(short_kw), {"proc": "editor", "title": unrelated}
            )
            self.assertFalse(res_short["on_task"])
            self.assertEqual(res_short["matched_by"], "no_match")

        # Exact match still works for short keywords
        res_exact = self.ev.evaluate(
            Task("app"), {"proc": "editor", "title": "Build app"}
        )
        self.assertTrue(res_exact["on_task"])
        self.assertEqual(res_exact["reason"], "Matched goal keyword 'app'")

    def test_app_aliases(self):
        task = Task("terminal")
        res = self.ev.evaluate(
            task, {"proc": "alacritty", "cls": "Alacritty", "title": "bash"}
        )
        self.assertTrue(res["on_task"])
        self.assertEqual(res["matched_by"], "goal_match")

    def test_expanded_app_aliases(self):
        for goal_word in ("terminal", "cli", "shell", "console"):
            res = self.ev.evaluate(
                Task(goal_word),
                {"proc": "wezterm", "cls": "org.wezfurlong.wezterm", "title": "zsh"},
            )
            self.assertTrue(res["on_task"])
            self.assertEqual(res["matched_by"], "goal_match")

        for goal_word in ("docs", "writing", "notes"):
            for proc in ("obsidian", "libreoffice", "libreoffice-writer"):
                res = self.ev.evaluate(
                    Task(goal_word),
                    {"proc": proc, "cls": proc, "title": "Draft"},
                )
                self.assertTrue(res["on_task"])
                self.assertEqual(res["matched_by"], "goal_match")

        for goal_word in ("reading", "studying", "research"):
            for proc in (
                "evince",
                "okular",
                "zathura",
                "calibre",
                "obsidian",
                "firefox",
                "chromium",
                "google-chrome",
            ):
                res = self.ev.evaluate(
                    Task(goal_word),
                    {"proc": proc, "cls": proc, "title": "Paper"},
                )
                self.assertTrue(res["on_task"], f"{goal_word} failed for {proc}")
                self.assertEqual(res["matched_by"], "goal_match")

        res_anki = self.ev.evaluate(
            Task("studying"),
            {"proc": "anki", "cls": "Anki", "title": "Deck"},
        )
        self.assertTrue(res_anki["on_task"])
        self.assertEqual(res_anki["matched_by"], "goal_match")

        res_agy = self.ev.evaluate(
            Task("antigravity"),
            {"proc": "agy", "cls": "agy", "title": "Workspace"},
        )
        self.assertTrue(res_agy["on_task"])
        self.assertEqual(res_agy["matched_by"], "goal_match")

    def test_normalized_app_rule_matching(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RuleStore(os.path.join(tmpdir, "rules.json"))
            store.flag_app("firefox")
            res_esr = self.ev.evaluate(
                Task("python"),
                {"proc": "firefox-esr", "cls": "Firefox-esr", "title": "Docs"},
                rules=store,
            )
            self.assertFalse(res_esr["on_task"])
            self.assertEqual(res_esr["matched_by"], "user_rule")

            store.trust_app("xfce4-terminal")
            res_term = self.ev.evaluate(
                Task("writing"),
                {"proc": "xfce4_terminal", "cls": "Xfce4-terminal", "title": "vim"},
                rules=store,
            )
            self.assertTrue(res_term["on_task"])
            self.assertEqual(res_term["matched_by"], "user_rule")

            # Short app rule must not false-match unrelated substring
            store.flag_app("st")
            res_steam = self.ev.evaluate(
                Task("steam"),
                {"proc": "steam", "cls": "Steam", "title": "Library"},
                rules=store,
            )
            self.assertTrue(res_steam["on_task"])
            self.assertEqual(res_steam["matched_by"], "goal_match")

    def test_distraction_keywords_flag_vs_allowed_in_goal(self):
        yt_sample = {
            "proc": "firefox",
            "cls": "firefox",
            "title": "Funny Cats - YouTube",
        }
        res_off = self.ev.evaluate(Task("python coding"), yt_sample)
        self.assertFalse(res_off["on_task"])
        self.assertEqual(res_off["score"], 0.0)
        self.assertEqual(res_off["matched_by"], "builtin_distraction")

        res_on = self.ev.evaluate(Task("watch youtube tutorial"), yt_sample)
        self.assertTrue(res_on["on_task"])
        self.assertEqual(res_on["matched_by"], "goal_match")

    def test_rule_precedence_over_goal_and_distractions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RuleStore(os.path.join(tmpdir, "rules.json"))
            # Flagged app overrides matching goal
            store.flag_app("xfce4-terminal")
            res = self.ev.evaluate(
                Task("terminal"),
                {"proc": "xfce4-terminal", "title": "Terminal"},
                rules=store,
            )
            self.assertFalse(res["on_task"])
            self.assertEqual(res["matched_by"], "user_rule")

            # Trusted app does NOT disable built-in distraction detection
            store.trust_app("firefox")
            res_yt = self.ev.evaluate(
                Task("python"),
                {"proc": "firefox", "title": "YouTube"},
                rules=store,
            )
            self.assertFalse(res_yt["on_task"])
            self.assertEqual(res_yt["matched_by"], "builtin_distraction")

            # Trusted app still works when no distraction or flagged keyword matches
            res_trusted_docs = self.ev.evaluate(
                Task("rust"),
                {"proc": "firefox", "title": "Example Docs"},
                rules=store,
            )
            self.assertTrue(res_trusted_docs["on_task"])
            self.assertEqual(res_trusted_docs["matched_by"], "user_rule")

            # Flagged keyword takes precedence over trusted app
            store.flag_keyword("hackernews")
            res_flagged_kw = self.ev.evaluate(
                Task("python"),
                {"proc": "firefox", "title": "HackerNews Frontpage"},
                rules=store,
            )
            self.assertFalse(res_flagged_kw["on_task"])
            self.assertEqual(res_flagged_kw["matched_by"], "user_rule")

            # Built-in distraction is exempted when in task.keywords
            res_goal_yt = self.ev.evaluate(
                Task("watch youtube tutorial"),
                {"proc": "firefox", "title": "YouTube"},
                rules=store,
            )
            self.assertTrue(res_goal_yt["on_task"])

            # Built-in distraction is exempted when in trusted_keywords
            store.trust_keyword("youtube")
            res_trusted_yt = self.ev.evaluate(
                Task("python"),
                {"proc": "firefox", "title": "YouTube"},
                rules=store,
            )
            self.assertTrue(res_trusted_yt["on_task"])
            self.assertEqual(res_trusted_yt["matched_by"], "user_rule")

            # Flagged keyword still overrides trusted_keyword
            store.flag_keyword("youtube")
            res_flagged_yt = self.ev.evaluate(
                Task("python"),
                {"proc": "firefox", "title": "YouTube"},
                rules=store,
            )
            self.assertFalse(res_flagged_yt["on_task"])
            self.assertEqual(res_flagged_yt["matched_by"], "user_rule")

            # Flagged app takes precedence over trusted app
            store.flag_app("firefox")
            res_both = self.ev.evaluate(
                Task("python"),
                {"proc": "firefox", "title": "Python Docs"},
                rules=store,
            )
            self.assertFalse(res_both["on_task"])
            self.assertEqual(res_both["matched_by"], "user_rule")

    def test_no_match(self):
        res = self.ev.evaluate(
            Task("rust compiler"),
            {"proc": "spotify", "cls": "Spotify", "title": "Liked Songs"},
        )
        self.assertFalse(res["on_task"])
        self.assertEqual(res["score"], 0.0)
        self.assertEqual(res["matched_by"], "no_match")

    def test_keyword_in_text_normalizes_and_rejects_empty(self):
        text = "watching youtube video"
        tokens = {"watching", "youtube", "video"}
        self.assertFalse(Evaluator._keyword_in_text(None, text, tokens))
        self.assertFalse(Evaluator._keyword_in_text("", text, tokens))
        self.assertFalse(Evaluator._keyword_in_text("   ", text, tokens))
        self.assertTrue(Evaluator._keyword_in_text("  YouTube  ", text, tokens))

        res = self.ev.evaluate(
            Task("python"),
            {"proc": "firefox", "title": "YouTube"},
            rules={"flagged_keywords": [None, "", "   ", "  YouTube  "]},
        )
        self.assertFalse(res["on_task"])
        self.assertEqual(res["matched_by"], "user_rule")

    def test_normalize_app_guards_none_and_non_string(self):
        self.assertEqual(Evaluator._normalize_app(None), "")
        self.assertEqual(Evaluator._normalize_app(123), "")
        self.assertFalse(Evaluator._app_matches(None, {"firefox"}))
        self.assertFalse(Evaluator._app_matches(123, {"firefox"}))
        res = self.ev.evaluate(
            Task("python"),
            {"proc": "python3", "title": "script"},
            rules={"flagged_apps": [None, 123]},
        )
        self.assertTrue(res["on_task"])
        self.assertEqual(res["matched_by"], "goal_match")

    def test_normalize_app_strips_exe_suffix(self):
        self.assertEqual(Evaluator._normalize_app("WindowsTerminal.EXE"), "windowsterminal")
        self.assertEqual(Evaluator._normalize_app("msedge.exe"), "msedge")
        self.assertEqual(Evaluator._normalize_app("WINWORD.exe"), "winword")
        self.assertEqual(Evaluator._normalize_app("  Code.Exe  "), "code")
        self.assertTrue(Evaluator._app_matches("code", ["Code.exe"]))

    def test_windows_app_aliases_match_goal_intent(self):
        self.assertIn("windowsterminal", APP_ALIASES["terminal"])
        self.assertIn("wt", APP_ALIASES["terminal"])
        self.assertIn("msedge", APP_ALIASES["browser"])
        self.assertIn("winword", APP_ALIASES["docs"])

        cases = [
            ("terminal", {"proc": "WindowsTerminal.exe", "title": "PowerShell"}),
            ("terminal", {"proc": "wt.exe", "title": "Command Prompt"}),
            ("browser", {"proc": "msedge.exe", "title": "Reference Manual"}),
            ("docs", {"proc": "WINWORD.EXE", "title": "Quarterly Report"}),
        ]
        for goal, sample in cases:
            with self.subTest(goal=goal, proc=sample["proc"]):
                res = self.ev.evaluate(Task(goal), sample)
                self.assertTrue(res["on_task"])
                self.assertEqual(res["matched_by"], "goal_match")

    def test_keyword_blocker_reports_untrustable_keyword_blocks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = RuleStore(os.path.join(tmpdir, "rules.json"))
            yt_sample = {"proc": "firefox", "title": "YouTube"}
            builtin = self.ev.evaluate(Task("python coding"), yt_sample)
            self.assertEqual(builtin["blocked_kind"], "builtin_distraction")
            self.assertEqual(builtin["blocked_value"], "youtube")
            self.assertEqual(keyword_blocker(builtin), "youtube")

            store.flag_keyword("hackernews")
            flagged_kw = self.ev.evaluate(
                Task("python coding"),
                {"proc": "firefox", "title": "HackerNews"},
                rules=store,
            )
            self.assertEqual(flagged_kw["blocked_kind"], "flagged_keyword")
            self.assertEqual(flagged_kw["blocked_value"], "hackernews")
            self.assertEqual(keyword_blocker(flagged_kw), "hackernews")

            store.flag_app("notepad")
            flagged_app = self.ev.evaluate(
                Task("python coding"),
                {"proc": "notepad.exe", "title": "Notes"},
                rules=store,
            )
            self.assertEqual(flagged_app["blocked_kind"], "flagged_app")
            self.assertEqual(flagged_app["blocked_value"], "notepad")
            self.assertIsNone(keyword_blocker(flagged_app))

            no_match = self.ev.evaluate(
                Task("python coding"),
                {"proc": "notepad.exe", "title": "Notes"},
            )
            self.assertIsNone(keyword_blocker(no_match))
            self.assertIsNone(keyword_blocker(None))
            self.assertIsNone(keyword_blocker({"blocked_kind": "builtin_distraction"}))
            self.assertIsNone(
                keyword_blocker(
                    {"blocked_kind": "builtin_distraction", "blocked_value": "  "}
                )
            )


if __name__ == "__main__":
    unittest.main()
