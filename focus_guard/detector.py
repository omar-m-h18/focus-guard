"""Hysteresis state machine on top of the drift score D and evidence E."""

from .matcher import DriftModel


class Detector:
    """Tracks on-task / strayed state with hysteresis.

    enter: D >= enter (continuously for --hyst seconds) -> strayed
    exit:  D <= exit continuously for --hyst_samples samples -> on-task
    alert when D has been above enter for the hysteresis window and
           E >= evidence_enter.
    """

    def __init__(self, enter=0.80, exit=0.60, hyst=5.0, hyst_samples=3,
                 evidence_enter=0.5, alpha=0.5, tau=60.0):
        self.enter = enter
        self.exit = exit
        self.hyst = hyst          # seconds D must stay >= enter
        self.hyst_samples = hyst_samples
        self.evidence_enter = evidence_enter
        self.model = DriftModel(alpha=alpha, tau=tau)
        self.state = "on_task"
        self._above_since = None  # epoch ms when D last crossed above enter
        self._below_count = 0
        self._alerted = False
        self._last_t = None  # epoch ms of the previous update, for gap resets

    def update(self, t, affinity):
        """t: epoch ms. affinity: 0..1. Returns info dict."""
        if self._last_t is not None and (t - self._last_t) > int(self.hyst * 1000):
            self._above_since = None
            self._below_count = 0
        self._last_t = t
        s = 1.0 - affinity
        D = self.model.observe(t, s)
        E = self.model.evidence(t)

        if D >= self.enter:
            if self._above_since is None:
                self._above_since = t
        else:
            self._above_since = None

        if D <= self.exit:
            self._below_count += 1
        else:
            self._below_count = 0

        if self.state != "strayed":
            if self._above_since is not None and (t - self._above_since) / 1000.0 >= self.hyst:
                self.state = "strayed"
                self._alerted = False
                self._below_count = 0

        if self.state == "strayed":
            if D <= self.exit and self._below_count >= self.hyst_samples:
                self.state = "on_task"
                self._above_since = None
                self._below_count = 0
                self._alerted = False

        alert = (
            self.state == "strayed"
            and not self._alerted
            and E >= self.evidence_enter
        )
        if alert:
            self._alerted = True

        return {
            "D": D,
            "E": E,
            "state": self.state,
            "affinity": affinity,
            "alert": alert,
        }