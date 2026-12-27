"""Task affinity, rule-based evaluation, and drift math (EWMA + decay)."""

import json
import os
import re
import tempfile

from . import state
from .state import DEFAULT_STATE_DIR

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SEP_RE = re.compile(r"[-_.]+")

STOPWORDS = frozenset({
    "a", "am", "an", "and", "are", "at", "be", "doing", "focus", "for",
    "goal", "in", "is", "my", "of", "on", "or", "stay", "the", "to", "with",
})

_TERMINAL_APPS = (
    "xfce4-terminal", "gnome-terminal", "konsole", "alacritty", "kitty",
    "xterm", "tilix", "urxvt", "terminator", "wezterm", "st",
    "windowsterminal", "wt", "powershell", "pwsh", "cmd",
)
_EDITOR_APPS = (
    "code", "vscodium", "vim", "nvim", "emacs", "sublime_text", "gedit",
    "kate", "nano", "notepad", "notepad++",
)
_BROWSER_APPS = (
    "firefox", "chromium", "google-chrome", "brave", "brave-browser",
    "msedge",
)
_DOCS_APPS = (
    "libreoffice", "soffice.bin", "obsidian", "gedit", "mousepad",
    "notion", "typora", "winword", "notepad", "notepad++",
)
_READER_APPS = ("evince", "okular", "zathura", "calibre", "mupdf")
_READING_APPS = _READER_APPS + ("obsidian",) + _BROWSER_APPS
_STUDY_APPS = _READER_APPS + ("anki",) + _DOCS_APPS + _BROWSER_APPS
_RESEARCH_APPS = _READER_APPS + _DOCS_APPS + _BROWSER_APPS
_ANTIGRAVITY_APPS = ("agy", "antigravity")

APP_ALIASES = {
    "terminal": _TERMINAL_APPS,
    "cli": _TERMINAL_APPS,
    "shell": _TERMINAL_APPS,
    "console": _TERMINAL_APPS,
    "code": _EDITOR_APPS,
    "coding": _EDITOR_APPS,
    "programming": _EDITOR_APPS,
    "editor": _EDITOR_APPS,
    "browser": _BROWSER_APPS,
    "web": _BROWSER_APPS,
    "docs": _DOCS_APPS,
    "writing": _DOCS_APPS,
    "notes": _DOCS_APPS,
    "reading": _READING_APPS,
    "studying": _STUDY_APPS,
    "research": _RESEARCH_APPS,
    "antigravity": _ANTIGRAVITY_APPS,
}

DISTRACTION_KEYWORDS = (
    "youtube", "reddit", "tiktok", "instagram", "twitter",
    "netflix", "twitch", "facebook", "9gag",
)


def tokenize(text):
    """Lowercase alphanumeric tokens of a string."""
    if not text:
        return []
    return _TOKEN_RE.findall(text.lower())


class Task:
    """A task is a set of meaningful keyword tokens parsed from a goal string."""

    def __init__(self, keywords):
        if keywords is None:
            text = ""
        elif isinstance(keywords, (list, tuple)):
            text = " ".join(str(k) for k in keywords)
        else:
            text = str(keywords)
        self.raw = text
        self.all_tokens = sorted(set(tokenize(text)))
        filtered = [t for t in self.all_tokens if t not in STOPWORDS]
        self.tokens = filtered if filtered else list(self.all_tokens)
        self.keywords = set(self.tokens)


class RuleStore:
    """Persistent JSON store for user-defined app and keyword rules."""

    DEFAULT_PATH = os.path.join(DEFAULT_STATE_DIR, "rules.json")
    RULE_KINDS = (
        "trusted_apps",
        "flagged_apps",
        "trusted_keywords",
        "flagged_keywords",
    )

    def __init__(self, path=None):
        if path is None:
            self.path = self.DEFAULT_PATH
        else:
            self.path = os.path.expanduser(os.fspath(path))
        self._rules = self._empty_rules()
        self.load()

    @classmethod
    def _empty_rules(cls):
        return {kind: [] for kind in cls.RULE_KINDS}

    @staticmethod
    def _normalize(value):
        if value is None:
            return ""
        return str(value).strip().lower()

    def load(self):
        """Load rules from disk, falling back to empty rules on missing/invalid JSON.

        Corrupt or non-object JSON is preserved as
        ``<name>.corrupt-<UTC timestamp>`` before falling back to empty rules.
        """
        data = None
        corrupt = False
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError, TypeError):
                corrupt = True
                data = None
            except OSError:
                data = None
            else:
                if not isinstance(data, dict):
                    corrupt = True
        if corrupt:
            state.quarantine_file(self.path)

        rules = self._empty_rules()
        if isinstance(data, dict):
            for kind in self.RULE_KINDS:
                items = data.get(kind)
                if isinstance(items, list):
                    cleaned = {
                        norm for norm in (self._normalize(x) for x in items) if norm
                    }
                    rules[kind] = sorted(cleaned)
        self._rules = rules
        return self.list_rules()

    def save(self):
        """Atomically persist rules to disk via tempfile + os.replace."""
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=parent or ".", prefix=".rules_", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._rules, f, indent=2, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise

    def _add_rule(self, kind, value):
        norm = self._normalize(value)
        if not norm:
            return False
        items = set(self._rules[kind])
        if norm not in items:
            previous = self._rules
            updated = {k: list(v) for k, v in previous.items()}
            updated[kind] = sorted(items | {norm})
            self._rules = updated
            try:
                self.save()
            except Exception:
                self._rules = previous
                raise
        return True

    def trust_app(self, name):
        """Add an app name/class to trusted_apps."""
        return self._add_rule("trusted_apps", name)

    def flag_app(self, name):
        """Add an app name/class to flagged_apps."""
        return self._add_rule("flagged_apps", name)

    def trust_keyword(self, kw):
        """Add a keyword to trusted_keywords."""
        return self._add_rule("trusted_keywords", kw)

    def flag_keyword(self, kw):
        """Add a keyword to flagged_keywords."""
        return self._add_rule("flagged_keywords", kw)

    def remove_rule(self, kind, value):
        """Remove a rule value from the given rule kind transactionally."""
        if kind not in self.RULE_KINDS:
            raise ValueError(f"Unknown rule kind: {kind}")
        norm = self._normalize(value)
        if norm in self._rules[kind]:
            previous = self._rules
            updated = {k: list(v) for k, v in previous.items()}
            updated[kind] = [x for x in previous[kind] if x != norm]
            self._rules = updated
            try:
                self.save()
            except Exception:
                self._rules = previous
                raise
            return True
        return False

    def list_rules(self):
        """Return a copy of all rule lists."""
        return {kind: list(self._rules[kind]) for kind in self.RULE_KINDS}

    def restore(self, snapshot):
        """Replace all rules with *snapshot* (from ``list_rules()``) transactionally.

        Unknown keys are ignored; values are normalized and de-duplicated like
        ``load()``. If saving fails the previous in-memory rules are restored.
        """
        if not isinstance(snapshot, dict):
            raise ValueError("rules snapshot must be a dict")
        restored = self._empty_rules()
        for kind in self.RULE_KINDS:
            items = snapshot.get(kind)
            if isinstance(items, list):
                cleaned = {
                    norm
                    for norm in (self._normalize(x) for x in items)
                    if norm
                }
                restored[kind] = sorted(cleaned)
        previous = self._rules
        self._rules = restored
        try:
            self.save()
        except Exception:
            self._rules = previous
            raise
        return self.list_rules()


class Evaluator:
    """Evaluates whether an active window sample matches a Task and RuleStore."""

    _SAMPLE_FIELDS = ("title", "cls", "proc", "cwd", "url")

    @staticmethod
    def _result(
        on_task,
        score,
        reason,
        matched_by,
        blocked_kind=None,
        blocked_value=None,
    ):
        result = {
            "on_task": on_task,
            "score": score,
            "reason": reason,
            "matched_by": matched_by,
        }
        if blocked_kind is not None:
            result["blocked_kind"] = blocked_kind
            result["blocked_value"] = blocked_value
        return result

    @staticmethod
    def _normalize_app(name):
        """Normalize app/process names by folding case, stripping .exe, and normalizing separators."""
        if not isinstance(name, str) or not name:
            return ""
        norm = name.strip().lower()
        if norm.endswith(".exe"):
            norm = norm[:-4]
        return _SEP_RE.sub(" ", norm).strip()

    @classmethod
    def _app_matches(cls, rule_app, app_names):
        """Return True if rule_app matches any app name after separator normalization."""
        norm_rule = cls._normalize_app(rule_app)
        if not norm_rule:
            return False
        compact_rule = norm_rule.replace(" ", "")
        padded_rule = f" {norm_rule} "
        for name in app_names:
            norm_name = cls._normalize_app(name)
            if not norm_name:
                continue
            if (
                norm_rule == norm_name
                or compact_rule == norm_name.replace(" ", "")
                or padded_rule in f" {norm_name} "
            ):
                return True
        return False

    @staticmethod
    def _keyword_in_text(kw, combined_text, combined_tokens):
        if kw is None:
            return False
        norm_kw = str(kw).strip().lower()
        if not norm_kw:
            return False
        kw_tokens = tokenize(norm_kw)
        if len(kw_tokens) == 1 and kw_tokens[0] == norm_kw:
            return norm_kw in combined_tokens
        return norm_kw in combined_text

    def evaluate(self, task, sample, rules=None):
        """Evaluate sample against task and optional RuleStore/rule dict."""
        if not task.tokens:
            return self._result(True, 1.0, "No goal keywords set", "default")

        sample = sample or {}
        proc = (sample.get("proc") or "").strip().lower()
        cls = (sample.get("cls") or "").strip().lower()
        app_names = {n for n in (proc, cls) if n}

        combined_text = " ".join(
            str(sample.get(field) or "") for field in self._SAMPLE_FIELDS
        ).lower()
        window_tokens = set(tokenize(combined_text))

        rule_dict = (
            (rules.list_rules() if hasattr(rules, "list_rules") else rules)
            if rules is not None
            else {}
        )
        trusted_keywords = rule_dict.get("trusted_keywords", ()) or ()

        # 2) Flagged user rules (apps and keywords) take highest precedence
        for app in rule_dict.get("flagged_apps", ()) or ():
            if self._app_matches(app, app_names):
                return self._result(
                    False,
                    0.0,
                    f"Flagged app: {app}",
                    "user_rule",
                    blocked_kind="flagged_app",
                    blocked_value=app,
                )
        for kw in rule_dict.get("flagged_keywords", ()) or ():
            if self._keyword_in_text(kw, combined_text, window_tokens):
                return self._result(
                    False,
                    0.0,
                    f"Flagged keyword: {kw}",
                    "user_rule",
                    blocked_kind="flagged_keyword",
                    blocked_value=kw,
                )

        # 3) Built-in distraction keywords (unless explicitly in goal or trusted_keywords)
        for kw in DISTRACTION_KEYWORDS:
            if kw in task.keywords or any(
                self._keyword_in_text(tk, kw, {kw}) for tk in trusted_keywords
            ):
                continue
            if kw in window_tokens:
                return self._result(
                    False,
                    0.0,
                    f"Distraction detected: {kw}",
                    "builtin_distraction",
                    blocked_kind="builtin_distraction",
                    blocked_value=kw,
                )

        # 4) Trusted user rules (apps and keywords)
        for app in rule_dict.get("trusted_apps", ()) or ():
            if self._app_matches(app, app_names):
                return self._result(
                    True, 1.0, f"Trusted app: {app}", "user_rule"
                )
        for kw in trusted_keywords:
            if self._keyword_in_text(kw, combined_text, window_tokens):
                return self._result(
                    True, 1.0, f"Trusted keyword: {kw}", "user_rule"
                )

        # 5) Goal intent match (exact token, prefix >= 4, or APP_ALIASES)
        sorted_window_tokens = sorted(window_tokens)
        for kw in task.tokens:
            if kw in window_tokens:
                return self._result(
                    True, 1.0, f"Matched goal keyword '{kw}'", "goal_match"
                )
            if len(kw) >= 4:
                matched_tok = next(
                    (wt for wt in sorted_window_tokens if wt.startswith(kw)),
                    None,
                )
                if matched_tok is not None:
                    return self._result(
                        True,
                        1.0,
                        f"Matched goal keyword '{kw}' via '{matched_tok}'",
                        "goal_match",
                    )
            aliases = APP_ALIASES.get(kw)
            if aliases and any(self._app_matches(alias, app_names) for alias in aliases):
                matched_app = proc or cls
                return self._result(
                    True,
                    1.0,
                    f"App '{matched_app}' matches goal '{kw}'",
                    "goal_match",
                )

        # 6) No match
        label = (
            (sample.get("title") or "").strip()
            or (sample.get("proc") or "").strip()
            or (sample.get("cls") or "").strip()
            or "window"
        )
        goal_label = task.raw or " ".join(task.tokens)
        return self._result(
            False,
            0.0,
            f"'{label}' doesn't match goal '{goal_label}'",
            "no_match",
        )


_KEYWORD_BLOCKER_KINDS = ("builtin_distraction", "flagged_keyword")


def keyword_blocker(eval_result):
    """Return the blocking keyword for evaluations app trust cannot override.

    Built-in distraction keywords and flagged keywords outrank trusted apps,
    so returning a keyword here means "Trust this app" would be misleading.
    """
    if not isinstance(eval_result, dict):
        return None
    if eval_result.get("blocked_kind") not in _KEYWORD_BLOCKER_KINDS:
        return None
    value = eval_result.get("blocked_value")
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _kappa(task, text):
    """Fraction of task keywords found in text (0..1)."""
    if not task.tokens:
        return 0.0
    toks = set(tokenize(text))
    hit = sum(1 for k in task.tokens if k in toks)
    return hit / len(task.tokens)


class Affinity:
    """Combines per-signal affinities with fixed weights."""

    WEIGHTS = {"title": 0.45, "proc": 0.35, "cwd": 0.10, "url": 0.10}

    def __init__(self, task):
        self.task = task

    def __call__(self, s):
        if not self.task.tokens:
            return 1.0
        k_title = _kappa(self.task, s.get("title") or "")
        k_proc = _kappa(self.task, s.get("proc") or "")
        k_cwd = _kappa(self.task, s.get("cwd") or "")
        k_url = _kappa(self.task, s.get("url") or "")
        return (
            self.WEIGHTS["title"] * k_title
            + self.WEIGHTS["proc"] * k_proc
            + self.WEIGHTS["cwd"] * k_cwd
            + self.WEIGHTS["url"] * k_url
        )


class DriftModel:
    """Drift score D (EWMA of off-taskness) and decayed evidence E."""

    def __init__(self, alpha=0.5, tau=60.0, maxlen=240):
        self.alpha = alpha
        self.tau = tau
        self.maxlen = maxlen
        self._D = 0.5
        self._ring = []  # list of (t, off_taskness), oldest first
        self._t = None

    def observe(self, t, off_task):
        """Record off-taskness at time t; return updated D."""
        if self._t is None:
            self._t = t
        self._D = self.alpha * self._D + (1.0 - self.alpha) * off_task
        self._ring.append((t, off_task))
        while self._ring and (t - self._ring[0][0]) > int(4 * self.tau * 1000):
            self._ring.pop(0)
        if self.maxlen <= 0:
            self._ring = []
        elif len(self._ring) > self.maxlen:
            self._ring = self._ring[-self.maxlen:]
        return self._D

    def evidence(self, t):
        """Time-decayed off-task evidence E_t: sum s_i * 2^{-(t-i)/tau}."""
        tau = max(self.tau, 1e-9)
        total = 0.0
        for (ti, s) in self._ring:
            dt_sec = (t - ti) / 1000.0
            if dt_sec < 0:
                continue
            total += s * (2.0 ** (-dt_sec / tau))
        return total
