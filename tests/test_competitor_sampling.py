import asyncio
import unittest

from tests_support import campaign_profile

from campaign_mcp import boards, cli, competitor_ads, competitor_sampling as sampling
from campaign_mcp.drafts import DraftError


def ad(n, concept="demo", place="facebook_post", **kw):
    return boards.BoardItem(placement=place, library_id=str(n), hook=concept,
                            text={"primary_text": f"Version {n}"}, **kw)


class SamplingTests(unittest.TestCase):
    def setUp(self):
        campaign_profile(self)

    def test_provider_contract_and_novelty_past_eight(self):
        placements = dict(meta="facebook_post", google="google_search", bing="bing_search",
                          linkedin="linkedin_post", reddit="reddit_post", tiktok="tiktok_video",
                          apple="apple_search", x="x_post", openai="chatgpt_card")
        for provider, placement in placements.items():
            with self.subTest(provider=provider):
                items = [ad(n, f"concept {n // 4}", placement) for n in range(13)]
                result = sampling.review_competitor_sample(provider, items)
                self.assertEqual(result["selected"], 13)
                self.assertEqual(result["new_concept_indexes"], [0, 4, 8, 12])
                self.assertEqual(result["next_batch_size"], 3)
                self.assertEqual(result["new_concepts_per_batch"], [1, 1, 1])

    def test_two_quiet_batches_keep_variants_and_stop_before_unreviewed_ads(self):
        items = [ad(n, f"new hook {n}", creative_family="Same  IDEA") for n in range(17)]
        r = sampling.review_competitor_sample("meta", items)
        self.assertEqual(r["stop_reason"], "concept_saturation")
        self.assertEqual(r["selected_indexes"], list(range(12)))
        self.assertEqual(r["new_concepts_per_batch"], [1, 0, 0])
        self.assertFalse(r["continue_review"])

    def test_novelty_resets_streak_and_partial_batch_does_not_count(self):
        items = [ad(i, "A" if i < 10 else "B") for i in range(19)]
        result = sampling.review_competitor_sample("meta", items)
        self.assertEqual(result["new_concepts_per_batch"], [1, 0, 1, 0])
        self.assertEqual(result["next_batch_size"], 1)
        self.assertTrue(result["continue_review"])

    def test_history_sits_outside_budget_and_stays_unchanged(self):
        saved = boards.save_creative_board(boards.Board(brand="Rival", name="Rival", competitor_of="brand",
                                                       items=[ad(i) for i in range(30)]))
        items = [ad(i) for i in range(40)]
        result = sampling.review_competitor_sample("meta", items, saved["board_id"])
        self.assertEqual(result["previously_saved"], 30)
        self.assertEqual(result["new_concepts"], 0)
        self.assertEqual(result["selected_indexes"], list(range(30, 38)))
        self.assertEqual(boards.get_creative_board(saved["board_id"])["revision"], saved["revision"])

    def test_dedupe_copies_and_provider_ids_but_preserve_market_and_art_changes(self):
        items = [ad(1), ad(1, "duplicate"), ad(2), ad(3, market="GB"), ad(4, media_ids=["different"])]
        for i in (1, 2, 3, 4):
            items[i].text = {"primary_text": " VERSION   1 "}
        items[1].text = {"primary_text": "edited"}
        r = sampling.review_competitor_sample("meta", items)
        self.assertEqual(r["duplicates"], 2)
        self.assertEqual(r["selected_indexes"], [0, 3, 4])
        self.assertEqual(r["new_concepts"], 2)

    def test_same_directory_url_distinct_elada_cards(self):
        items = [ad("advertiser/acme", place="chatgpt_card") for _ in range(3)]
        items[1].text = {"headline": "Second idea"}
        result = sampling.review_competitor_sample("openai", items)
        self.assertEqual(result["selected_indexes"], [0, 1])

    def test_gaps_caps_and_exhaustion_are_distinct(self):
        call = sampling.review_competitor_sample
        self.assertEqual(call("meta", [], coverage_gap="Consent")["stop_reason"], "coverage_gap")
        self.assertEqual(call("meta", [], more_available=False)["stop_reason"], "sample_exhausted")
        items = [ad(i, str(i)) for i in range(27)]
        self.assertEqual(call("meta", items)["selected"], 24)
        self.assertEqual(call("meta", items, max_new=5)["selected_indexes"], list(range(5)))
        self.assertEqual(call("meta", [ad(1)] * 120)["stop_reason"], "scan_limit")

    def test_bad_provider_identity_or_content_rejected(self):
        for item in (ad(1, place="linkedin_post"), ad(""), ad(2, " ")):
            with self.assertRaises(DraftError):
                sampling.review_competitor_sample("meta", [item])

    def test_competition_tools_expose_the_sampler(self):
        tools = {t.name: t for t in asyncio.run(cli.server.list_tools())}
        self.assertTrue(tools["review_competitor_sample"].annotations.readOnlyHint)
        self.assertIn("review_competitor_sample", tools["find_competitor_ads"].description)
        result = competitor_ads._result("Rival", "rival.com", {}, []).structuredContent
        self.assertEqual(result["sampling"]["batch_size"], 4)
        self.assertIn("review_competitor_sample", result["sampling"]["instructions"])
