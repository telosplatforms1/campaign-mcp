import asyncio
import unittest
from datetime import date
from unittest.mock import patch

from tests_support import campaign_profile
from campaign_mcp import boards, cli, competitor_signals, creative_history as history, signal_sources


def row(source="meta", scope="Worldwide", day="2026-12-15", **metrics):
    return dict(source=source, scope=scope, date=day, week=competitor_signals.week(date.fromisoformat(day)), metrics=metrics)


class DurationTests(unittest.TestCase):
    def test_provider_and_sample_dates(self):
        for source in competitor_signals.SOURCES:
            with self.subTest(source=source):
                d = history.duration([row(source, first="2026-11-30", last="2026-12-15")])
                self.assertEqual(d["days"], 16)
                self.assertEqual(d["kind"], "sample" if source in {"openai", "reddit", "inspiration"} else "provider")

    def test_date_formats_and_inclusive_days(self):
        for start in ("Dec 1, 2026", "December 1, 2026", "1 Dec 2026", "1 December 2026",
                      "2026-12-01T03:15:20+00:00", 20261201):
            with self.subTest(start=start):
                self.assertEqual(history.duration([row(first=start, last="2026-12-01")])["days"], 1)

    def test_active_stops_at_observation_and_samples_do_not_extrapolate(self):
        reading = row(day="2026-12-03", first="2026-12-01", status="active", last="2027-01-01")
        span = history.duration([reading])
        self.assertEqual((span["kind"], span["days"], span["last"]), ("active_as_of", 3, "2026-12-03"))
        for source in ("openai", "reddit", "inspiration"):
            self.assertIsNone(history.duration([dict(reading, source=source)]))

    def test_single_bound_unknown_invalid_reversed_and_scheduled(self):
        for m in [dict(last="Dec 15, 2026"), dict(first="2026-11-01"), dict(first="2026-10-01", status="paused"),
                  dict(first="2026-12-12", last="2026-11-13"), dict(first="2027-01-01", status="active"),
                  dict(first="not a date", last="2026-12-01"), dict(first="2026-12-01", last="2027-01-01")]:
            self.assertIsNone(history.duration([row(**m)]))

    def test_repeat_sightings_and_partial_refresh(self):
        old = row(day="2026-12-08", last="2026-12-07")
        self.assertIsNone(history.duration([row(last="2026-12-07"), old]))
        span = history.duration([row(last="2026-12-13"), old])
        self.assertEqual((span["kind"], span["days"]), ("observations", 7))
        old = row(day="2026-12-08", first="2026-11-01", status="active")
        self.assertEqual(history.duration([row(status="active"), old])["days"], 45)
        self.assertEqual(history.duration([row(active_listing="absent"), old])["days"], 38)

    def test_scopes_are_separate_reuse_is_not_duration(self):
        rows = [row("google", "Worldwide", last="Dec 15, 2026"),
                row("google", "France", first="2026-10-27", last="2026-12-15"),
                row("google", "Germany", first="2026-10-01")]
        data = history.activity(dict(history=rows, note=""), date(2026, 12, 15))
        self.assertEqual([(s["scope"], s["days"]) for s in data["durations"]], [("France", 50)])
        for provider, label in [("meta", "ads_using_creative"), ("apple", "locale_variants")]:
            info = history.activity(dict(history=[row(provider, variants=3)], note=""), date(2026, 12, 15))
            self.assertEqual(info["reuse_counts"][0]["kind"], label)
            self.assertFalse(info["durations"])

    def test_x_ad_fields_and_tiktok_top_ads(self):
        period = "2026-12-01,2026-12-10"
        def metrics(names):
            return signal_sources.x_report(f"Post ID,Impressions,{names}\n42,20,{period}", "42", "GB")[0].metrics
        self.assertNotIn("first", metrics("Start Date,End Date"))
        self.assertEqual(history.duration([row("x", **metrics("First shown,Last shown"))])["days"], 10)
        parsed = signal_sources.page_observations("top_ads", "First shown: 2026-12-01\nLast shown: 2026-12-10")
        self.assertEqual(history.duration([row("top_ads", **parsed[0].metrics)])["days"], 10)

    def test_board_evidence_and_review_invalidation(self):
        campaign_profile(self)
        self.enterContext(patch.object(competitor_signals, "today", return_value=date(2026, 12, 15)))
        def item(key, copy, first):
            return dict(placement="facebook_post", library_id=str(key), hook="Fast demo", text={"primary_text":copy},
                        signals=[dict(source="meta", scope="US", metrics=dict(first=first, status="active"))])
        def save(items, **kw):
            return boards.save_creative_board(boards.Board(brand="Rival", name="Rival", competitor_of="Acme", items=items), **kw)
        first = item(1, "original", "2026-11-01")
        first["assessment"] = dict(verdict="insufficient_evidence", confidence="low", reason="One creative", takeaway="Test")
        b = save([first])
        key = b["board"]["items"][0]["id"]
        self.assertNotIn("assessment_needed", b)
        b = save([item(2,"new","2026-12-01"), item(3,"original","2026-11-01")],
                 board_id=b["board_id"], expected_revision=b["revision"])
        c = b["performance"][key]["creative"]
        self.assertEqual((c["versions"], c["matching_ids"]), (2, 2))
        self.assertEqual(c["durations"][0]["family_first_dates"], ["2026-11-01","2026-12-01"])
        self.assertIn(key,b["assessment_needed"])
        tools = {t.name:t for t in asyncio.run(cli.server.list_tools())}
        for name in ("find_competitor_ads","get_creative_board","record_competitor_signals"):
            self.assertIn("creative.durations",tools[name].description)
