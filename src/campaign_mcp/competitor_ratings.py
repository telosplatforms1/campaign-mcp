"""Conservative judgments from saved public evidence after a weekly check."""

from datetime import date

from . import competitor_peers
from .competitor_signals import Assessment


def _clear_lead(peer):
    """Require a sizeable gap and support from several distinct peer ads."""
    own = competitor_peers.bounds(peer["value"])
    median = competitor_peers.bounds(peer["peer_median"])
    count = peer["peer_count"]
    return (peer["position"] == "above" and count >= 3 and peer["lower"] * 3 >= count * 2
            and own and median and median[1] > 0 and own[0] >= 1.5 * median[1])


def weekly_assessment(signal, day):
    """Use corroborated public signals and preserve the latest hook takeaway."""
    previous = signal.get("assessment") or {}
    takeaway = previous.get("takeaway") or "Test the hook against another creative with the same audience and offer."
    verdict = "insufficient_evidence"
    history = signal["history"]
    creative = signal["creative"]
    peers = creative["peer_comparisons"]
    if signal["note"]:
        reason = f"The latest check could not confirm delivery. {signal['note']}"
    elif not history or (day - date.fromisoformat(history[0]["date"])).days >= 14:
        reason = "There is no recent verified observation to support a performance judgment."
    else:
        reason = "The latest public signals do not establish a clear performance difference."
        if not peers:
            reason = f"{creative['peer_gap']}. The saved observations do not establish relative performance."
        for peer in peers:
            if peer["metric"] != "days" or not _clear_lead(peer):
                continue
            comparison = f"{peer['value']} days versus a median of {peer['peer_median']} across {peer['peer_count']} peers"
            scope = (peer["source"], peer["scope"], peer["week"])
            if peer["kind"] == "sample":
                repeat = next((p for p in peers if p["metric"] in {"appearances", "sightings"}
                               and p["kind"] == "sample" and (p["source"], p["scope"], p["week"]) == scope
                               and _clear_lead(p)), None)
                if repeat:
                    verdict = "likely_performing"
                    reason = (f"The public sample spans {comparison} and shows {repeat['value']} sightings "
                              f"versus a peer median of {repeat['peer_median']}.")
                    break
            if peer["kind"] in {"provider", "active_as_of"}:
                reuse = next((r for r in creative["reuse_counts"] if r["kind"] == "ads_using_creative"
                              and (r["source"], r["scope"]) == scope[:2] and r["count"] > 1
                              and (day - date.fromisoformat(r["date"])).days < 14), None)
                if reuse:
                    verdict = "likely_performing"
                    reason = f"The reported span is {comparison}, and the provider shows {reuse['count']} ads using this creative."
                    break
    return Assessment(verdict=verdict, confidence="low", reason=reason[:400], takeaway=takeaway)
