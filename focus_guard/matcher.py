"""Task affinity via keyword matching and the drift math (EWMA + decay)."""

import re

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text):
    """Lowercase alphanumeric tokens of a string."""
    if not text:
        return []
    return _TOKEN_RE.findall(text.lower())


class Task:
    """A task is a set of keyword tokens."""

    def __init__(self, keywords):
        if keywords is None:
            keywords = ""
        if isinstance(keywords, (list, tuple)):
            text = " ".join(str(k) for k in keywords)
        else:
            text = str(keywords)
        self.tokens = sorted(set(tokenize(text)))
        self.keywords = set(self.tokens)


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
        if len(self._ring) > self.maxlen:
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
