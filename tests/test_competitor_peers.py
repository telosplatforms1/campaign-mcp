import asyncio
import math
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from tests_support import campaign_profile
from campaign_mcp import boards, cli, competitor_peers as peers, competitor_signals as signals
from campaign_mcp.competitor_tracking import record_competitor_signals


def ad(key, source="linkedin", placement="linkedin_post", market="", scope="Library", **metrics):
    return dict(placement=placement, library_id=str(key), market=market, hook=f"Concept {key}",
                text={"primary_text": f"Copy {key}"},
                signals=[dict(source=source, scope=scope, metrics=metrics)])


def comparisons(board, index=0):
    key = board["board"]["items"][index]["id"]
    return {p["metric"]: p for p in board["performance"][key]["creative"]["peer_comparisons"]}


class PeerTests(unittest.TestCase):
    def setUp(self):
        campaign_profile(self)
        self.day = date(2026, 12, 15)
        self.enterContext(patch.object(signals, "today", side_effect=lambda: self.day))
        self.window = dict(window_first="2026-12-01", window_last="2026-12-14")

    def save(self, *items):
        return boards.save_creative_board(boards.Board(name="Rival", brand="Rival", competitor_of="Telos", items=items))

    def test_bounds_preserve_ambiguity(self):
        for value, expected in [("1.5K–2M", (1500, 2_000_000)), ("0–1K", (0, 1000)),
                                ("<1k", (0,1000)), ("5K+", (5000, math.inf)), ("1,000 to 1,200", (1000,1200)),
                                ("10–1", None), ("~1K", None), ("2,4", None), (0, (0,0))]:
            self.assertEqual(peers.bounds(value),expected)
        r = peers._summarize((20,30), [(10,20),(30,40),(20,30)])
        self.assertEqual((r["overlap"],r["position"]), (3,"overlap"))
        self.assertEqual(peers._summarize((0,0),[(0,0)])["equal"],1)

    def test_leave_one_out_median_and_overlap(self):
        b = self.save(*(ad(i, impressions=x, **self.window) for i,x in enumerate(["30K–50K","5K–10K","10K–20K"])))
        first = comparisons(b)["impressions"]
        self.assertEqual((first["value"], first["peer_count"], first["peer_median"]),("30,000–50,000",2,"7,500–15,000"))
        self.assertEqual(first["lower"],2)
        self.assertEqual(comparisons(b,1)["impressions"]["overlap"],1)

    def test_all_providers_can_compare_verified_reports(self):
        for source, placement in [("meta","facebook_post"), ("linkedin","linkedin_post"), ("bing","bing_search"),
                                  ("apple","apple_search"), ("google","google_search"), ("x","x_post"),
                                  ("openai","chatgpt_card"), ("reddit","reddit_post"), ("tiktok","tiktok_video")]:
            with self.subTest(source=source):
                b=self.save(*(ad(i,source,placement,first=f"2026-12-0{i}",last="2026-12-14",
                                 impressions=i*100,appearances=i*2,**self.window) for i in (1,2,3)))
                self.assertEqual(set(comparisons(b)),{"impressions","days","appearances"})
                self.assertEqual(comparisons(b)["days"]["lower"],2)
                self.assertEqual(comparisons(b)["appearances"]["position"],"below")

    def test_sources_scopes_markets_and_placements_stay_separate(self):
        def meta(i, **kw):
            return ad(i,"meta",kw.pop("placement","facebook_post"),first="2026-12-01",status="active",**kw)
        b=self.save(meta(1),meta(2,market="CA"),meta(3,scope="Canada"),meta(4,placement="instagram_story"))
        self.assertFalse(comparisons(b))

    def test_distinct_windows_and_single_dates_do_not_rank(self):
        b=self.save(ad(1,first="2026-12-01",last="2026-12-14",impressions=100),
                    ad(2,first="2026-12-02",last="2026-12-14",impressions=200),
                    ad(3,last="2026-12-14",impressions=100))
        self.assertEqual(set(comparisons(b)),{"days"})
        self.assertFalse(comparisons(b,2))
        with self.assertRaises(ValueError):
            signals.Evidence(source="meta",scope="World",metrics={"window_first":"2026-12-01"})

    def test_weekly_x_report_dates_do_not_invent_ad_age(self):
        from campaign_mcp import signal_sources
        r=signal_sources.x_report("Post ID,Impressions,Reach\n42,44,22", "42", "GB · 2026-12-01 – 2026-12-07")
        self.assertEqual(r[0].metrics["window_first"],"2026-12-01")
        self.assertNotIn("first",r[0].metrics)

    def test_verified_id_required_and_duplicate_is_not_a_peer(self):
        b=self.save(ad(1,impressions=10,**self.window),ad(1,impressions=10,**self.window),
                    ad(2,impressions=40,**self.window),ad("",impressions=999,**self.window))
        self.assertEqual(comparisons(b,2)["impressions"]["peer_count"],1)
        self.assertFalse(comparisons(b,3))

    def test_x_frequency_stays_distinct_from_reach_and_zero_is_unknown(self):
        b=self.save(*(ad(i,"x","x_post",impressions=100,reach=r,**self.window) for i,r in enumerate([10,20,0])))
        self.assertEqual(comparisons(b)["views_per_person"]["peer_median"],"5")
        self.assertNotIn("views_per_person", comparisons(b,2))
        self.assertEqual(comparisons(b)["reach"]["peer_count"],2)

    def test_sample_frequency_excludes_other_windows(self):
        b=self.save(ad(1,"reddit","reddit_post",sightings=30,**self.window),
                    ad(2,"reddit","reddit_post",sightings=10,**self.window),
                    ad(3,"reddit","reddit_post",sightings=50,window_first="2026-11-01",window_last="2026-11-30"))
        self.assertEqual(comparisons(b)["sightings"]["peer_count"],1)
        self.assertFalse(comparisons(b,2))

    def test_weekly_recurrence_and_stale_checks(self):
        b=self.save(ad(1,status="active"),ad(2,status="active"))
        self.assertFalse(comparisons(b))
        self.day+=timedelta(days=7)
        for item,state in zip(b["board"]["items"],("paused","active")):
            record_competitor_signals(b["board_id"],item["id"],b["revision"],[
                signals.Evidence(source="linkedin",scope="Library",metrics={"status":state})])
        now=boards.get_creative_board(b["board_id"])
        self.assertEqual(comparisons(now)["weeks_seen"]["peer_median"],"2")
        self.day+=timedelta(days=14)
        self.assertFalse(comparisons(boards.get_creative_board(b["board_id"])))

    def test_peer_measurement_triggers_review_without_changing_original(self):
        a=ad(1,impressions=123,**self.window)
        a["assessment"]=dict(verdict="insufficient_evidence",confidence="low",reason="No signal",takeaway="Test")
        b=self.save(a,ad(2,impressions=234,**self.window))
        key,peer=[it["id"] for it in b["board"]["items"]]
        self.assertNotIn(key,b.get("assessment_needed",[]))
        record_competitor_signals(b["board_id"],peer,b["revision"],[
            signals.Evidence(source="linkedin",scope="Library",metrics=dict(impressions=20,**self.window))])
        updated=boards.get_creative_board(b["board_id"])
        self.assertIn(key,updated["assessment_needed"])
        self.assertEqual(updated["performance"][key]["history"],b["performance"][key]["history"])
        tools={t.name:t for t in asyncio.run(cli.server.list_tools())}
        for name in ("find_competitor_ads","get_creative_board","record_competitor_signals"):
            self.assertIn("creative.peer_comparisons",tools[name].description)
