import asyncio
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from tests_support import campaign_profile

from campaign_mcp import boards, cli
from campaign_mcp import competitor_signals as signals
from campaign_mcp import competitor_tracking as tracking
from campaign_mcp import signal_sources as sources


def ad(key, copy="Run a coding agent", **kwargs):
    return {"placement": "facebook_post", "library_id": str(key), "hook": "Code demo",
            "text": {"primary_text": copy}, **kwargs}


def reading(source="meta", scope="Worldwide", **metrics):
    return signals.Evidence(source=source, scope=scope, metrics=metrics)


class CreativeHistoryTests(unittest.TestCase):
    def setUp(self):
        campaign_profile(self)
        self.day = date(2026, 12, 15)
        self.enterContext(patch.object(signals, "today", side_effect=lambda: self.day))
        self.bid = self.revision = None

    def save(self, *items):
        board = boards.Board(name="Rival", brand="Rival", competitor_of="Telos", items=list(items))
        result = boards.save_creative_board(board, self.bid, self.revision)
        self.bid, self.revision = result["board_id"], result["revision"]
        self.key = result["board"]["items"][0]["id"]
        return result

    def observe(self, *observations):
        return tracking.record_competitor_signals(self.bid, self.key, self.revision,
                                                  list(observations))["creative"]

    def next_week(self):
        self.day += timedelta(days=7)

    def test_delivery_history_and_same_week_idempotence(self):
        self.save(ad(1))
        active = reading(status="active")
        for _ in range(2):
            self.assertEqual(self.observe(active)["state"], "active")
        for status, state in [("active", "kept"), ("paused", "paused"), ("active", "resumed"),
                              ("ended", "dropped"), ("active", "resumed")]:
            self.next_week()
            self.assertEqual(self.observe(reading(status=status))["state"], state)
        self.assertEqual(len(self.observe(active)["events"]), 6)
        self.assertEqual(boards.get_creative_board(self.bid)["revision"], self.revision)

    def test_gap_stale_and_conflicting_markets_are_unknown(self):
        self.save(ad(1, signals=[reading(status="active")]))
        self.next_week()
        self.assertEqual(self.observe(reading(scope="US", status="active"))["state"], "active")
        self.assertEqual(self.observe(reading(scope="DE", status="ended"))["state"], "unknown")
        self.next_week()
        self.assertEqual(self.observe(reading(scope="US", status="active"))["state"], "kept")
        self.next_week()
        with patch.object(tracking.Collector, "read", return_value=([], "Outside sample")):
            result = asyncio.run(tracking.refresh_competitor_signals(self.bid))
        self.assertEqual(result["creative_changes"]["unknown"], [self.key])
        self.assertFalse(result["creative_changes"]["dropped"])
        self.assertEqual(self.observe(reading(scope="US", status="inactive"))["state"], "dropped")
        self.day += timedelta(days=14)
        self.assertEqual(boards.get_creative_board(self.bid)["creative_changes"]["unknown"], [self.key])

    def test_archived_ads_do_not_count_as_repeated_delivery(self):
        self.save(ad(2, placement="google_search", library_id="AR1/creative/CR2"))
        first = reading("google", last="Dec 15, 2026")
        self.assertEqual(self.observe(first)["state"], "active")
        self.next_week()
        self.assertEqual(self.observe(first)["state"], "unknown")
        self.next_week()
        newer = reading("google", last=str(self.day))
        self.assertEqual(self.observe(newer)["state"], "kept")

    def test_partial_refresh_preserves_items_and_finds_only_distinct_versions(self):
        call = dict(verdict="insufficient_evidence", confidence="low", reason="No results", takeaway="Test copy")
        first = self.save(ad(11, assessment=call, creative_family="Agent demo", signals=[reading(status="active")]))
        original = self.key
        self.assertFalse(first["creative_changes"]["new_variations"])
        self.next_week()
        data = self.save(ad(12, "Run a coding agent   ", creative_family="AGENT demo"),
                         ad(13, "Launch in 30 seconds", hook="Speed", creative_family="Agent demo"),
                         ad(14, "New", creative_family="Agent demo", market="DE"),
                         ad(15, "Ad", creative_family="Agent demo", placement="linkedin_post"))
        items = data["board"]["items"]
        self.assertEqual(len(items), 5)
        info = data["performance"][original]["creative"]
        self.assertEqual(info["versions"], 2)
        self.assertEqual(info["related"], [items[1]["id"]])
        self.assertEqual(data["creative_changes"]["new_variations"], {items[1]["id"]: "2026-12-21"})
        self.assertTrue(data["performance"][original]["assessment"]["needs_review"])
        self.assertEqual(data["performance"][original]["history"][0]["date"], "2026-12-15")
        again = self.save(dict(placement="facebook_post", library_id="11", hook="Code demo"))
        self.assertEqual(len(again["board"]["items"]), 5)
        self.assertEqual(self.key, original)
        self.assertEqual(again["performance"][original]["creative"], info)
        self.assertEqual(boards.list_campaigns()[0]["creative_counts"]["new_variations"], 1)

    def test_reuse_and_locale_counts_are_separate_from_new_versions(self):
        for provider, placement in [("meta", "facebook_post"), ("apple", "apple_search")]:
            self.bid = self.revision = None
            self.save(ad(1, placement=placement))
            self.observe(reading(provider, variants=2))
            self.next_week()
            info = self.observe(reading(provider, variants=5))
            self.assertEqual(info["reuse"][0]["before"], 2)
            self.assertEqual(info["reuse"][0]["after"], 5)
            self.assertEqual(info["versions"], 1)
            self.assertFalse(info["additions"])

    def test_weekly_worker_detects_growth_and_provider_stop(self):
        self.save(ad(1))
        for metrics, state in [({"reach": 5}, "unknown"), ({"reach": 30}, "kept"),
                               ({"status": "removed"}, "dropped")]:
            with patch.object(tracking.Collector, "read", return_value=([reading(**metrics)], "")):
                result = asyncio.run(tracking.due())[0]
            self.assertEqual(result["creative_changes"][state], [self.key])
            self.next_week()
        with patch.object(sources, "today", return_value=self.day):
            stopped = sources.api_observations("meta", {"ad_delivery_stop_time": "2026-12-02T00:00:00Z"})
            self.assertEqual(stopped[0].metrics["status"], "ended")
            scheduled = sources.api_observations("meta", {"ad_delivery_stop_time": "2027-10-10"})
            self.assertNotIn("status", scheduled[0].metrics)

    def test_preserve_source_dates_and_tool_contract(self):
        li = sources.page_observations("linkedin", "Ran from Nov 30, 2026 to Dec 10, 2026")[0]
        self.assertEqual(li.metrics["last"], "Dec 10, 2026")
        elada = sources.page_observations("openai", "Seen 49× · 29 Oct 2026 to 14 Nov 2026")[0]
        self.assertEqual(elada.metrics["appearances"], 49)
        tools = {t.name: t for t in asyncio.run(cli.server.list_tools())}
        schema = tools["save_creative_board"].inputSchema
        self.assertIn("creative_family", schema["$defs"]["BoardItem"]["properties"])
        self.assertIn("creative_changes", tools["find_competitor_ads"].description)
        with self.assertRaises(boards.DraftError):
            boards.save_creative_board(boards.Board(name="Owned", brand="Me", items=[ad(1, creative_family="Trial")]))


    def test_two_consecutive_complete_checks_are_only_a_possible_drop(self):
        self.save(ad(1, signals=[reading(status="active")]))
        missing = reading(active_listing="absent")
        self.next_week()
        self.assertEqual(self.observe(missing)["state"], "not_seen")
        self.assertEqual(self.observe(missing)["state"], "not_seen")
        self.next_week()
        self.next_week()
        self.assertEqual(self.observe(missing)["state"], "not_seen")
        self.next_week()
        self.assertEqual(self.observe(missing)["state"], "possibly_dropped")
        self.assertFalse(boards.get_creative_board(self.bid)["creative_changes"]["dropped"])
        with self.assertRaises(ValueError):
            reading("openai", active_listing="absent")
        with self.assertRaises(ValueError):
            reading(active_listing="absent", status="active")

    def test_initial_versions_are_a_baseline_and_old_boards_can_gain_variations(self):
        saved = self.save(ad(1, signals=[reading(status="active")]), ad(2, "Other", signals=[reading(status="active")]))
        self.assertFalse(saved["creative_changes"]["new_variations"])
        with boards._database() as db:
            db.execute("DELETE FROM competitor_inventory WHERE board=?", (self.bid,))
        self.next_week()
        self.assertEqual(boards.get_creative_board(self.bid)["performance"][self.key]["creative"]["tracked_since"], "2026-12-15")
        new = self.save(ad(3, "Third"))
        self.assertEqual(new["performance"][self.key]["creative"]["versions"], 3)
        self.assertEqual(new["creative_changes"]["new_variations"], {self.key: "2026-12-21"})

    def test_multiple_card_texts_on_same_advertiser_page(self):
        def card(title):
            return ad("", placement="chatgpt_card", text={"headline": title, "description": "Try now"},
                      source_url="https://elada.ai/library/advertiser/example")
        self.save(card("One"))
        self.next_week()
        second = self.save(card("Two"))
        self.assertEqual(second["performance"][self.key]["creative"]["versions"], 2)
        self.assertEqual(len(second["creative_changes"]["new_variations"]), 1)
