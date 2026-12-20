"""Token accounting straight off the OpenCode log.

OpenCode writes a usage block per request. Fields arrive as JSON keys or as
`key=value`; both shapes are matched. Nothing is invented: when the log carries
no usage lines the counters stay at zero and the panel says so.
"""

from __future__ import annotations

import re

_FIELDS = {
    "input": re.compile(r'input[_\s-]?tokens["\s:=]+(\d+)', re.I),
    "output": re.compile(r'output[_\s-]?tokens["\s:=]+(\d+)', re.I),
    "thinking": re.compile(r'(?:reasoning|thinking)[_\s-]?tokens["\s:=]+(\d+)', re.I),
    "cache_read": re.compile(r'cache[_\s-]?read[_\s-]?input[_\s-]?tokens["\s:=]+(\d+)', re.I),
    "cache_write": re.compile(r'cache[_\s-]?write[_\s-]?input[_\s-]?tokens["\s:=]+(\d+)', re.I),
}

_COMPACT = re.compile(r'compact|summaris|summariz|context.{0,12}(?:prun|trim)', re.I)


class TokenTracker:
    def __init__(self, context_limit: int = 200_000, compact_at: int = 170_000):
        self.context_limit = int(context_limit)
        self.compact_at = int(compact_at)
        self.input = 0
        self.output = 0
        self.thinking = 0
        self.cache_read = 0
        self.context = 0
        self.compactions = 0
        self.samples = 0
        self.history: list[int] = []

    def observe(self, line: str) -> None:
        if _COMPACT.search(line):
            self.compactions += 1

        hit = {}
        for name, pattern in _FIELDS.items():
            match = pattern.search(line)
            if match:
                hit[name] = int(match.group(1))
        if not hit:
            return

        self.samples += 1
        self.input += hit.get("input", 0)
        self.output += hit.get("output", 0)
        self.thinking += hit.get("thinking", 0)
        self.cache_read += hit.get("cache_read", 0)
        if "input" in hit or "cache_read" in hit:
            self.context = hit.get("input", 0) + hit.get("cache_read", 0)
            self.history.append(self.context)
            if len(self.history) > 120:
                self.history = self.history[-120:]

    @property
    def total(self) -> int:
        return self.input + self.output + self.thinking

    def ratio(self) -> float:
        if self.context_limit <= 0:
            return 0.0
        return min(1.0, self.context / self.context_limit)

    def over_threshold(self) -> bool:
        return self.context >= self.compact_at

    def state(self) -> dict:
        return {
            "total": self.total,
            "input": self.input,
            "output": self.output,
            "thinking": self.thinking,
            "cache_read": self.cache_read,
            "context": self.context,
            "context_limit": self.context_limit,
            "compact_at": self.compact_at,
            "ratio": self.ratio(),
            "compactions": self.compactions,
            "samples": self.samples,
            "history": list(self.history),
        }


def human(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        return f"{n / 1_000:.0f}K" if n >= 10_000 else f"{n / 1_000:.1f}K"
    return str(n)


def grouped(n: int) -> str:
    return f"{n:,}".replace(",", ".")
