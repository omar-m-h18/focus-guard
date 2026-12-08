"""Simplified grace-period state machine for on-task / strayed tracking."""


class Detector:
    """Tracks on-task / strayed state using a continuous off-task grace period.

    Transitions from ``on_task`` to ``strayed`` after ``grace_sec`` continuous
    seconds off-task, firing a one-shot alert. Recovers to ``on_task`` after
    ``recover_samples`` consecutive on-task samples, re-arming alerts.
    """

    def __init__(self, grace_sec=30.0, recover_samples=2, repeat_sec=180.0):
        self.grace_sec = max(0.0, float(grace_sec))
        self.recover_samples = max(1, int(recover_samples))
        self.repeat_sec = max(0.0, float(repeat_sec))
        self.state = "on_task"
        self._off_since = None
        self._on_count = 0
        self._alerted = False
        self._alert_count = 0
        self._last_alert_t = None
        self._last_t = None

    def set_grace(self, grace_sec):
        """Update the off-task grace period threshold in seconds."""
        self.grace_sec = max(0.0, float(grace_sec))

    def update(self, t, on_task, reason="") -> dict:
        """Update state machine with sample at epoch ms ``t`` and return status dict."""
        if self._last_t is not None and (t - self._last_t) > int(max(self.grace_sec, 1.0) * 1000):
            self._off_since = None
            self._on_count = 0
        self._last_t = t

        if on_task:
            self._off_since = None
            self._on_count += 1
            off_task_sec = 0.0
            if self.state == "strayed" and self._on_count >= self.recover_samples:
                self.state = "on_task"
                self._alerted = False
                self._alert_count = 0
                self._last_alert_t = None
        else:
            self._on_count = 0
            if self._off_since is None:
                self._off_since = t
            off_task_sec = max(0.0, (t - self._off_since) / 1000.0)
            if self.state != "strayed" and off_task_sec >= self.grace_sec:
                self.state = "strayed"
                self._alerted = False

        alert = False
        if self.state == "strayed":
            if not self._alerted:
                alert = True
            elif (
                self.repeat_sec > 0
                and self._last_alert_t is not None
                and (t - self._last_alert_t) / 1000.0 >= self.repeat_sec
            ):
                alert = True
        if alert:
            self._alerted = True
            self._last_alert_t = t
            self._alert_count += 1
        urgency = "critical" if self._alert_count >= 2 else "normal"

        if self.state == "strayed":
            phase = "strayed"
        elif not on_task:
            phase = "grace"
        else:
            phase = "on_task"

        return {
            "state": self.state,
            "phase": phase,
            "on_task": bool(on_task),
            "off_task_sec": off_task_sec,
            "grace_sec": self.grace_sec,
            "alert": alert,
            "alert_count": self._alert_count,
            "urgency": urgency,
            "reason": reason,
        }
