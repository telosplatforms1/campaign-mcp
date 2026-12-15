"""Comparable public ad evidence within one competitor's board. No verdicts here."""

import math
import re
from collections import defaultdict
from datetime import date
from statistics import median

from .creative_history import _date

# Counts are intervals. Touching endpoints and censored bounds stay ambiguous.
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?[KMB]?"


def _number(text):
    multiplier = {"K": 1000, "M": 10**6, "B": 10**9}.get(text[-1], 1)
    return float(text.rstrip("KMB").replace(",", "")) * multiplier


def bounds(value):
    text = "".join(str(value).upper().split())
    if len(text) > 64:
        return None
    pair = re.fullmatch(rf"({_NUMBER})(?:–|-|TO)({_NUMBER})", text)
    if pair:
        low, high = map(_number, pair.groups())
        return (low, high) if low <= high else None
    number = re.fullmatch(rf"([<>≤≥]?)({_NUMBER})(\+?)", text)
    if not number or (number[1] and number[3]):
        return None
    n = _number(number[2])
    if number[1] in ("<", "≤"):
        return (0, n)
    if number[1] or number[3]:
        return (n, math.inf)
    return (n, n)


def _label(interval):
    low, high = interval
    if math.isinf(high):
        return f"≥{_format(low)}"
    return _format(low) if low == high else f"{_format(low)}–{_format(high)}"


def _format(n):
    return f"{n:,.2f}".rstrip("0").rstrip(".")


def _summarize(own, others):
    lo, hi = own
    lower = sum(b < lo for a, b in others)
    higher = sum(a > hi for a, b in others)
    equal = sum(a == b == lo == hi for a, b in others)
    mid = tuple(median(side) for side in zip(*others))
    if lo > mid[1]:
        position = "above"
    elif hi < mid[0]:
        position = "below"
    elif lo == hi == mid[0] == mid[1]:
        position = "equal"
    else:
        position = "overlap"
    return dict(value=_label(own), peer_count=len(others), peer_median=_label(mid), position=position,
                lower=lower, higher=higher, equal=equal, overlap=len(others) - lower - higher - equal)


def _window(metrics, day):
    # Report windows can be shorter than the ad's flight. Never divide a
    # partial impression range by the creative's lifetime.
    prefix = "window_" if "window_first" in metrics or "window_last" in metrics else ""
    start, end = (_date(metrics.get(prefix + k)) for k in ("first", "last"))
    if not prefix and not metrics.get("last") and str(metrics.get("status", "")).lower() == "active":
        end = day
    if start and end and start <= end <= day:
        return f"{start} to {end}"
    return ""


def _observations(signal, today):
    """Yield the latest fresh observation per source/scope, retaining its units."""
    history = defaultdict(list)
    for row in signal["history"]:
        history[row["source"], row["scope"]].append(row)
    info = signal["creative"]
    spans = {(s["source"], s["scope"]): s for s in info["durations"]}
    events = {(e["source"], e["scope"], e["date"]): e["state"] for e in info["events"]}
    for (source, scope), rows in history.items():
        row = rows[0]
        day = date.fromisoformat(row["date"])
        if not 0 <= (today - day).days < 14 or (signal["note"] and signal["checked"] > row["date"]):
            continue
        m = row["metrics"]
        group = (source, scope, row["week"], m.get("placement", ""), m.get("objective", ""))
        span = spans.get((source, scope))
        if span and span["as_of"] == row["date"]:
            kind = span["kind"]
            # Snapshot ages on different dates are not directly comparable.
            as_of = row["date"] if kind == "active_as_of" else ""
            yield group, "days", kind, as_of, (span["days"], span["days"])

        window = _window(m, day)
        if window:
            for metric in ("impressions", "search", "youtube", "reach", "uk_reach"):
                if metric in m and (interval := bounds(m[metric])):
                    yield group, metric, "reported", window, interval
            if type(m.get("impressions")) is int and type(m.get("reach")) is int and 0 < m["reach"] <= m["impressions"]:
                frequency = m["impressions"] / m["reach"]
                yield group, "views_per_person", "reported", window, (frequency, frequency)

        for metric in ("sightings", "appearances"):
            if metric not in m:
                continue
            # first/last are sightings, not necessarily the sample window.
            period = "sample as of " + row["date"]
            if "window_first" in m or "window_last" in m:
                if not window:
                    continue
                period = window
            yield group, metric, "sample", period, (m[metric], m[metric])

        # Only comparable verified checks supply a weekly denominator.
        checks = []
        for reading in rows[:8]:
            state = events.get((source, scope, reading["date"]))
            if state in {"active", "kept", "resumed", "paused", "dropped", "not_seen", "possibly_dropped"}:
                checks.append((reading["week"], state in {"active", "kept", "resumed"}))
        if len(checks) >= 2 and checks[0][0] == row["week"]:
            n = sum(seen for _, seen in checks)
            yield group, "weeks_seen", "observations", ", ".join(w for w, _ in checks), (n, n)


def annotate(identified, performance, today):
    """Hold advertiser, provider, placement, market, source and evidence window fixed."""
    groups = defaultdict(dict)
    for item, identity, provider, key in identified:
        signal = performance[item["id"]]
        info = signal["creative"]
        info["peer_comparisons"] = []
        if not key:
            info["peer_gap"] = "No verified ad ID"
            continue
        info["peer_gap"] = "No comparable measurement"
        for group, metric, kind, window, interval in _observations(signal, today):
            info["peer_gap"] = "No other verified ad with matching evidence"
            cohort = (provider, item["placement"], item.get("market", ""), group, metric, kind, window)
            members = groups[cohort]
            members.setdefault(identity, (interval, []))[1].append(info)

    for (_, _, _, group, metric, kind, window), members in groups.items():
        if len(members) < 2:
            continue
        source, scope, week, _, _ = group
        for ident, (own, targets) in members.items():
            others = [v for key, (v, _) in members.items() if key != ident]
            result = dict(source=source, scope=scope, week=week, metric=metric, kind=kind,
                          window=window, **_summarize(own, others))
            for info in targets:
                info.pop("peer_gap", None)
                info["peer_comparisons"].append(result)
