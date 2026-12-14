"""In-process metrics. Values only — never transcript text or audio."""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from typing import Any

_Labels = tuple[tuple[str, str], ...]


def _key(labels: dict[str, str] | None) -> _Labels:
    return tuple(sorted((labels or {}).items()))


class Metrics:
    def __init__(self, histogram_window: int = 512) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[_Labels, float]] = defaultdict(lambda: defaultdict(float))
        self._gauges: dict[str, dict[_Labels, float]] = defaultdict(dict)
        self._histograms: dict[str, dict[_Labels, deque[float]]] = defaultdict(
            lambda: defaultdict(lambda: deque(maxlen=histogram_window))
        )

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        with self._lock:
            self._counters[name][_key(labels)] += value

    def set(self, name: str, value: float, **labels: str) -> None:
        with self._lock:
            self._gauges[name][_key(labels)] = value

    def observe(self, name: str, value: float, **labels: str) -> None:
        with self._lock:
            self._histograms[name][_key(labels)].append(value)

    def counter(self, name: str, **labels: str) -> float:
        with self._lock:
            return self._counters[name].get(_key(labels), 0.0)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            out: dict[str, Any] = {}
            for name, series in self._counters.items():
                for labels, value in series.items():
                    out[_fmt(name, labels)] = value
            for name, series in self._gauges.items():
                for labels, value in series.items():
                    out[_fmt(name, labels)] = value
            for name, series in self._histograms.items():
                for labels, values in series.items():
                    if values:
                        out[_fmt(name, labels)] = summarize(list(values))
            return out


def summarize(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "p50": percentile(ordered, 50),
        "p95": percentile(ordered, 95),
        "max": ordered[-1],
    }


def percentile(ordered: list[float], pct: float) -> float:
    if not ordered:
        return 0.0
    rank = (len(ordered) - 1) * pct / 100
    lo = int(rank)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo)


def _fmt(name: str, labels: _Labels) -> str:
    if not labels:
        return name
    return name + "{" + ",".join(f"{k}={v}" for k, v in labels) + "}"
