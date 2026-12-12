"""Hard limits on live model calls, checked in code before every call.

Each provider has its own limits in settings.yaml (resolver.providers.*.limits):
- **Per run:** at most `max_requests` calls, `max_tokens` tokens (in + out) and
  `max_cost_usd` dollars. The next call is refused if it would likely cross a
  limit; the run stops cleanly and every reply saved so far stays saved.
- **Per minute:** calls are spaced so the run stays under `requests_per_minute`
  and `tokens_per_minute`, below the provider's own rate limits, instead of
  hitting them and retrying.

A replay from the cache makes no live call, so it never touches these limits.
"""

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from invoiceguard.agent.backend import Usage
from invoiceguard.settings import UsageLimits

WINDOW_S = 60.0


class LimitReached(RuntimeError):
    """The next live call would break a per-run limit. Nothing more is sent."""


@dataclass
class CallGuard:
    limits: UsageLimits
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    requests: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    waited_s: float = 0.0
    _last_tokens: int = 0
    _last_cost: float = 0.0
    _recent: deque[tuple[float, int]] = field(default_factory=deque)  # (time, tokens)

    def before_call(self) -> None:
        """Refuse a call that would break a per-run limit, then wait out the minute limits."""
        lim = self.limits
        if self.requests + 2 > lim.max_requests:  # a reply may take 2 requests (Groq)
            raise LimitReached(f"request limit for this run ({lim.max_requests}) reached")
        if self.tokens + self._last_tokens > lim.max_tokens:
            raise LimitReached(f"token limit for this run ({lim.max_tokens:,}) reached")
        if self.cost_usd + self._last_cost > lim.max_cost_usd:
            raise LimitReached(f"spend limit for this run (${lim.max_cost_usd:.2f}) reached")
        self._pace()

    def after_call(self, usage: Usage, cost_usd: float, calls: int = 1) -> None:
        used = usage.input_tokens + usage.output_tokens
        self.requests += calls
        self.tokens += used
        self.cost_usd += cost_usd
        self._last_tokens, self._last_cost = used, cost_usd
        now = self.clock()
        self._recent.append((now, used))
        self._recent.extend((now, 0) for _ in range(calls - 1))

    def _pace(self) -> None:
        """Wait until one more call (about as big as the last) fits in the last minute."""
        while True:
            now = self.clock()
            while self._recent and now - self._recent[0][0] >= WINDOW_S:
                self._recent.popleft()
            calls_ok = len(self._recent) < self.limits.requests_per_minute
            tpm = self.limits.tokens_per_minute
            in_window = sum(t for _, t in self._recent)
            tokens_ok = tpm == 0 or not self._recent or in_window + self._last_tokens <= tpm
            if calls_ok and tokens_ok:
                return
            wait = WINDOW_S - (now - self._recent[0][0]) + 0.01
            self.waited_s += wait
            self.sleep(wait)

    def summary(self) -> str:
        return (
            f"{self.requests} live calls, {self.tokens:,} tokens, ${self.cost_usd:.4f}, "
            f"{self.waited_s:.0f}s spent waiting for rate limits"
        )
