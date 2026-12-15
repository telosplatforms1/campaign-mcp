"""Creative-level changes derived from dated, verified competitor observations."""

from collections import defaultdict
from datetime import date, datetime, timedelta


def _date(value):
    if isinstance(value, (str, int)):
        value = str(value).strip()
        if len(value) > 10 and value[4] == "-" and value[10] in "T ":
            value = value[:10]
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
        if " " in value:
            for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y"):
                try:
                    return datetime.strptime(value, fmt).date()
                except ValueError:
                    continue
    return None


SAMPLES = {"openai", "reddit", "inspiration"}


def duration(rows):
    """Most recent usable historical interval within one provider and scope.

    Rows are newest first. A repeated read of a last-shown date does not extend it.
    Never use the current clock, a report window, or the board creation date.
    """
    observed = set()
    active = None
    for row in rows:
        source, m = row["source"], row["metrics"]
        day = date.fromisoformat(row["date"])
        first, last = _date(m.get("first")), _date(m.get("last"))
        if m.get("active_listing") == "absent" or (first and first > day):
            continue
        if first and last and last < first:
            continue
        if (m.get("last") and not last) or (m.get("first") and not first):
            continue
        sampled = source in SAMPLES
        if last and last <= day:
            observed.add(last)
        if not sampled and str(m.get("status", "")).lower() == "active":
            observed.add(day)
            if active is None:
                active = row
        if not first:
            continue
        kind = "sample" if sampled else "provider"
        if not last or last > day:
            if sampled or str(m.get("status", "")).lower() != "active":
                continue
            return _span(active, first, date.fromisoformat(active["date"]), "active_as_of")
        return _span(row, first, last, kind)
    if len(observed) >= 2:
        return _span(rows[0], min(observed), max(observed), "sample" if source in SAMPLES else "observations")
    return None


def _span(row, first, last, kind):
    return dict(kind=kind, source=row["source"], scope=row["scope"], as_of=row["date"],
                first=str(first), last=str(last), days=(last - first).days + 1)


def _movement(row, previous):
    """A second look at an unchanged archive page is not another delivery."""
    m = row["metrics"]
    status = str(m.get("status", "")).lower()
    if status in {"ended", "inactive", "removed"}:
        return "dropped", "Provider reported " + status
    if status == "paused":
        return "paused", "Provider reported paused"
    if status == "active":
        return "active", "Provider reported active"

    day = date.fromisoformat(row["date"])
    last = _date(m.get("last"))
    if last and day - timedelta(days=6) <= last <= day:
        if not previous or last > date.fromisoformat(previous["date"]):
            return "active", "Last shown or observed " + str(last)
    if previous:
        for key in ("reach", "uk_reach", "sightings", "appearances"):
            old, new = previous["metrics"].get(key), m.get(key)
            if type(old) is int and type(new) is int and new > old:
                return "kept", f"{key.replace('_', ' ').capitalize()} increased by {new - old:,}"
    return "unknown", "No new delivery confirmed"


def activity(signal, today):
    # A scope is a series. A new region or different source starts its own baseline.
    series = defaultdict(list)
    for row in signal["history"]:
        series[row["source"], row["scope"]].append(row)
    events, reuse, spans, counts = [], [], [], []
    for (source, scope), rows in series.items():
        if span := duration(rows):
            spans.append(span)
        if source in {"meta", "apple"}:
            for row in rows:
                count = row["metrics"].get("variants")
                if type(count) is int:
                    counts.append(dict(source=source, scope=scope, date=row["date"], count=count,
                                       kind="locale_variants" if source == "apple" else "ads_using_creative"))
                    break
        previous = None
        last_state = None
        misses = 0
        for row in reversed(rows):
            state, reason = _movement(row, previous)
            if row["metrics"].get("active_listing") == "absent":
                consecutive = previous and (date.fromisoformat(row["week"]) - date.fromisoformat(previous["week"])).days == 7
                misses = misses + 1 if consecutive else 1
                state, reason = "not_seen", "Absent from a complete active listing"
                if misses >= 2 and last_state in {"active", "kept", "resumed"}:
                    state, reason = "possibly_dropped", f"Absent from {misses} consecutive weekly active listings"
            else:
                misses = 0
            if state in {"active", "kept"}:
                if last_state in ("dropped", "paused"):
                    state = "resumed"
                elif last_state in ("active", "resumed", "kept"):
                    state = "kept"
            if state not in {"unknown", "not_seen", "possibly_dropped"}:
                last_state = state
            if previous:
                before = previous["metrics"].get("variants")
                after = row["metrics"].get("variants")
                if type(before) is int and type(after) is int and before != after:
                    reuse.append(dict(date=row["date"], scope=scope, before=before, after=after,
                                      kind="Locale variants" if source == "apple" else "Ads using this creative"))
            events.append(dict(date=row["date"], state=state, reason=reason, scope=scope, source=source))
            previous = row

    events.sort(key=lambda e: e["date"], reverse=True)
    latest = [e for e in events if e["date"] == events[0]["date"] and e["state"] != "unknown"]
    state, reason = "unknown", "Awaiting comparable delivery evidence"
    if latest:
        states = {e["state"] for e in latest}
        if len(states) > 1 and states & {"paused", "dropped", "not_seen", "possibly_dropped"}:
            reason = "Delivery differs across scopes"
        else:
            event = next((e for e in latest if e["state"] in {"kept", "resumed"}), latest[0])
            state, reason = event["state"], event["reason"] + " · " + event["scope"]
    if signal["note"] and (not events or signal["checked"] > events[0]["date"]):
        state, reason = "unknown", "Latest check has a gap"
    elif events and (today - date.fromisoformat(events[0]["date"])).days >= 14:
        state, reason = "unknown", "Last observation is stale"
    spans.sort(key=lambda s: s["as_of"], reverse=True)
    return dict(state=state, reason=reason, events=events[:12], durations=spans, reuse_counts=counts,
                reuse=sorted(reuse, key=lambda e: e["date"], reverse=True)[:12])


def _normalize(value):
    return " ".join(value.casefold().split())


def _version(board, item):
    # Ignore tracking links, campaign IDs, assessments and rendered search screenshots.
    text = {**board.get("text", {}), **item["text"]}
    copy = []
    for key, value in sorted(text.items()):
        if key in {"path", "display_url"}:
            continue
        words = tuple(_normalize(s) for s in (value if isinstance(value, list) else [value]) if s.strip())
        if words:
            copy.append((key, words))
    media = () if item["placement"] in {"google_search", "bing_search", "chatgpt_card"} else tuple(item["media_ids"])
    return (tuple(copy), media) if copy or media else None


def annotate(board, performance, discovered, today):
    """Group like-for-like copies within a competitor, provider and market."""
    groups = defaultdict(list)
    for item in board["items"]:
        key = item["id"]
        signal = performance[key]
        family = item.get("creative_family") or item["hook"]
        signal["creative"] = dict(**activity(signal, today), family=family, tracked_since=discovered[key],
                                  versions=0, matching_ids=0, additions=[], related=[])
        if not _normalize(family) or not signal["library_id"]:
            continue
        groups[signal["provider"], item.get("market", ""), _normalize(family)].append(item)

    for members in groups.values():
        # An ad re-used under multiple IDs with identical assets and copy counts once.
        versions = {}
        copies = defaultdict(int)
        starts = defaultdict(set)
        seen = set()
        for item in sorted(members, key=lambda i: discovered[i["id"]]):
            signature = _version(board, item)
            library_id = performance[item["id"]]["library_id"]
            if library_id.startswith("advertiser/"):
                library_id = (library_id, signature)  # Elada advertiser pages contain several cards.
            if signature and library_id not in seen:
                versions.setdefault(signature, item["id"])
                copies[signature] += 1
                seen.add(library_id)
                for span in performance[item["id"]]["creative"]["durations"]:
                    if span["kind"] in {"provider", "active_as_of"}:
                        starts[span["source"], span["scope"]].add(span["first"])
        added = defaultdict(list)
        for key in versions.values():
            day = date.fromisoformat(discovered[key])
            added[str(day - timedelta(days=day.weekday()))].append(key)
        # All versions from the initial observation week form the baseline.
        additions = [dict(week=week, item_ids=ids, count=len(ids)) for week, ids in sorted(added.items())[1:]]
        for item in members:
            key = item["id"]
            info = performance[key]["creative"]
            own = _version(board, item)
            for span in info["durations"]:
                dates = starts[span["source"], span["scope"]]
                if len(versions) > 1 and len(dates) > 1:
                    span["family_first_dates"] = sorted(dates)
            info.update(versions=len(versions), matching_ids=copies[own], additions=additions,
                        related=[i for s, i in versions.items() if s != own])


def summary(performance):
    """Ad IDs for review, counting a new version only once per family."""
    result = {state: [] for state in ("kept", "dropped", "possibly_dropped", "not_seen", "paused", "resumed", "active", "unknown")}
    additions = {}
    for key, signal in performance.items():
        info = signal["creative"]
        result[info["state"]].append(key)
        for batch in info["additions"]:
            for item_id in batch["item_ids"]:
                additions[item_id] = batch["week"]
    return {**result, "new_variations": additions}
