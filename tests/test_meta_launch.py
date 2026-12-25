import copy
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

import pytest

from campaign_mcp import drafts, meta_launch, meta_paused

TARGET = {"age_min": 18, "geo_locations": {"countries": ["CA", "US"]}, "publisher_platforms": ["instagram"],
          "instagram_positions": ["stream"], "targeting_automation": {"advantage_audience": 1}}
# The shape Meta returned for a live ad set on 24 December 2026.
LIVE = {"age_min": 18, "age_max": 65, "age_range": [18, 65],
        "geo_locations": {"countries": ["US", "CA"], "location_types": ["frequently_in", "home", "recent"]},
        "page_types": ["instagramstream", "instagramwebfeed"], "publisher_platforms": ["instagram"],
        "effective_publisher_platforms": ["instagram"], "instagram_positions": ["stream"],
        "effective_instagram_positions": ["stream"], "effective_device_platforms": ["mobile", "desktop"],
        "dt_consolidation_state": ["v2"], "targeting_optimization": "expansion_all",
        "targeting_automation": {"advantage_audience": 1},
        "effective_brand_safety_content_filter_levels": ["FACEBOOK_RELAXED", "AN_RELAXED", "FEED_RELAXED"]}


@pytest.mark.parametrize("change, named", [
    ({}, []),
    ({"targeting_optimization": "none"}, []),
    ({"geo_locations": {"countries": ["US", "CA", "GB"], "location_types": ["home", "recent"]}}, ["geo_locations"]),
    ({"geo_locations": {"countries": ["US", "CA"], "location_types": ["travel_in"]}}, ["geo_locations"]),
    ({"publisher_platforms": ["instagram", "facebook"], "facebook_positions": ["feed"]},
     ["facebook_positions", "publisher_platforms"]),
    ({"instagram_positions": ["stream", "reels"]}, ["instagram_positions"]),
    ({"age_max": 40}, ["age_max"]),
    ({"age_range": [30, 50]}, ["age_range"]),
    ({"flexible_spec": [{"interests": [{"id": 1}]}]}, ["flexible_spec"]),
    ({"targeting_automation": {"advantage_audience": 0}}, ["targeting_automation"]),
])
def test_only_real_audience_changes_are_named(change, named):
    assert meta_paused.audience_changes({**LIVE, **change}, TARGET) == named


def test_missing_audience_is_never_a_match():
    for unread in (None, {}, "{}", []):
        assert meta_paused.audience_changes(unread, TARGET) == ["targeting"]


@pytest.fixture
def carousel(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
    dates = {"start": start.isoformat(), "end": (start + timedelta(days=7)).isoformat()}
    ad = {"format": meta_paused.FORMAT, "delivery_state": "paused", "account_id": "1", "headline": "Carousel",
          "countries": ["CA", "US"], "audience": TARGET, "image_ids": [str(i) * 64 for i in range(5)],
          "placement": {"action": "reuse", "campaign_id": "10", "campaign_name": "C", "group_id": "11", "group_name": "G"},
          "extra_creative": {"status": "PAUSED", "currency": "CAD", "objective": "OUTCOME_TRAFFIC",
                             "optimization_goal": "LANDING_PAGE_VIEWS", "call_to_action": "LEARN_MORE",
                             "instagram_user_id": "2", "page_id": "3", "campaign_lifetime_budget": 7000,
                             "flight_days": 7, **dates}}
    zero = {"value": 0, "unit": "CAD"}
    live = {"campaign": {"id": "10", "name": "C", "status": "PAUSED", "objective": "OUTCOME_TRAFFIC",
                         "lifetime_budget": {"value": 70, "unit": "CAD"}, "daily_budget": zero},
            "adset": {"id": "11", "name": "G", "status": "PAUSED", "campaign_id": "10", "targeting": copy.deepcopy(LIVE),
                      "optimization_goal": "LANDING_PAGE_VIEWS", "start_time": dates["start"], "end_time": dates["end"]},
            "ad": {"id": "12", "name": "Carousel", "status": "PAUSED", "campaign_id": "10", "adset_id": "11",
                   "creative_id": "13"}}
    activated = []

    def call(name, read_only=True, **args):
        if name == "ads_activate_entity":
            activated.append(args["entity_type"])
            live[{"ad_set": "adset"}.get(args["entity_type"], args["entity_type"])]["status"] = "ACTIVE"
            return {}
        if args.get("object_state") == "draft":
            return {"ad_drafts": []}
        # Meta returns only the requested fields.
        return {"ad_entities": [{key: live[args["level"]][key] for key in args["fields"] if key in live[args["level"]]}]}

    state = {"verified": True, "ad_id": "12", "creative_id": "13"}
    monkeypatch.setattr(meta_launch, "_job", lambda *_: (ad, state))
    monkeypatch.setattr(meta_launch, "_request", lambda *_: call)
    monkeypatch.setattr(meta_paused, "_save", lambda *_: None)
    monkeypatch.setattr(meta_paused, "_write_job", lambda *_: None)
    monkeypatch.setattr(drafts, "change_hosted_draft", nullcontext)
    return live, activated


def test_an_unchanged_audience_launches_one_object_at_a_time(carousel):
    _, activated = carousel
    review = meta_launch.prepare_instagram_carousel_launch("job", "rev", "meta")
    launch = (review["draft_id"], review["revision"], "meta")
    assert meta_launch.launch_approved_instagram_carousel(*launch) == {"status": "awaiting_approval"} and not activated
    drafts.approve_ad(*launch[:2], ["meta"])
    for _ in range(3):
        assert meta_launch.launch_approved_instagram_carousel(*launch) == {"status": "verifying_activation"}
    assert activated == ["campaign", "ad_set", "ad"]
    assert meta_launch.launch_approved_instagram_carousel(*launch)["status"] == "enabled"


@pytest.mark.parametrize("started", [0, 1])
def test_an_audience_changed_after_approval_stops_the_launch(carousel, started):
    live, activated = carousel
    review = meta_launch.prepare_instagram_carousel_launch("job", "rev", "meta")
    launch = (review["draft_id"], review["revision"], "meta")
    drafts.approve_ad(*launch[:2], ["meta"])
    for _ in range(started):
        meta_launch.launch_approved_instagram_carousel(*launch)
    live["adset"]["targeting"]["geo_locations"]["countries"].append("GB")
    with pytest.raises(drafts.DraftError, match="audience differs from the approved one: geo_locations"):
        meta_launch.launch_approved_instagram_carousel(*launch)
    assert len(activated) == started
