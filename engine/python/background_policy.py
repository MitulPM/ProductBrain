"""Lifecycle policy for explicitly allowed local monitor work.

No timer, process, network client, autostart registration or agent lives here.
A caller may ask if a single approved local scope is due, then recheck before
provider dispatch and delivery. Runtime authority is never restored from disk.
"""
from dataclasses import dataclass

INTERVAL_MS = 60_000


@dataclass(frozen=True)
class Check:
    scope: str
    grant: str
    epoch: int


class BackgroundPolicy:
    def __init__(self):
        self._epoch = 0
        self._scope = None
        self._last = None
        self._next = None
        self._active = None
        self._recheck = True
        self._quit = False
        self._sleep = False
        self._online = True
        self.window = "visible"

    def opt_in(self, scope, now):
        if self._quit or not isinstance(scope, str) or not 1 <= len(scope) <= 96:
            raise ValueError("Choose a single local scope while the app is open.")
        self.disable()
        self._scope = scope
        self._next = now + INTERVAL_MS

    def disable(self):
        self._scope = self._next = self._last = None
        self._invalidate()

    def _invalidate(self):
        self._epoch += 1
        self._active = None
        self._recheck = True

    def transition(self, event):
        if self._quit:
            return
        if event in ("show", "hide", "close"):
            self.window = {"show":"visible", "hide":"hidden", "close":"closed"}[event]
        elif event == "sleep":
            self._sleep = True
        elif event == "wake":
            self._sleep = False
        elif event == "offline":
            self._online = False
        elif event == "online":
            self._online = True
        elif event == "quit":
            self._quit = True
            self.disable()
        else:
            raise ValueError("Unknown lifecycle transition.")
        self._invalidate()

    def status(self):
        return {"scope":self._scope, "last":self._last, "next":self._next,
                "window":self.window, "paused":not self._may_check() or self._recheck}

    def _may_check(self):
        return self._scope is not None and not self._quit and not self._sleep and self._online

    def prepare(self, now, local_grant):
        # Re-read authority, even after a wake that missed many intervals.
        if not self._may_check() or self._active is not None or now < self._next:
            return None
        grant = local_grant(self._scope)
        if not isinstance(grant, str) or not grant:
            self._recheck = True
            return None
        self._recheck = False
        self._epoch += 1
        self._active = Check(self._scope, grant, self._epoch)
        return self._active

    def dispatch(self, check, now, local_grant, local_read):
        if check is None or check != self._active or not self._may_check():
            return False
        if local_grant(check.scope) != check.grant:
            self._invalidate()
            return False
        try:
            local_read(check.scope)
        except Exception:
            self._invalidate()
            raise
        if check != self._active or local_grant(check.scope) != check.grant:
            self._invalidate()
            return False
        self._active = None
        self._last = now
        self._next = now + INTERVAL_MS
        return True
