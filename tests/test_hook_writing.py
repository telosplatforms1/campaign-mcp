import asyncio
import unittest
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError

from campaign_mcp.cli import server


class HookWritingTests(unittest.TestCase):
    def test_render_review_reaches_generation_and_save_instructions(self):
        tools = {tool.name: tool.description for tool in asyncio.run(server.list_tools())}
        for instructions in (self.creative_workflow(), server.instructions, tools["prepare_ad"],
                             tools["create_media"], tools["save_creative_board"]):
            self.assertIn("inspect every rendered slide and crop at phone size", instructions)
            self.assertIn("Keep essential qualifications", instructions)
            self.assertIn("render again and repeat the check", instructions)

    def setUp(self):
        from tests_support import campaign_profile
        campaign_profile(self)
        from campaign_mcp import designs, onboarding
        for doc in onboarding.AUDIT[:-1]:
            designs.save_brand_profile("example.com", doc, "Saved")
        designs.save_brand_design("example.com", "Saved")

    def creative_workflow(self):
        from campaign_mcp.catalog import _campaign_plan
        kickoff = asyncio.run(server.get_prompt("campaign", {})).messages[0].content.text
        self.assertIn("record_campaign_research", kickoff)
        self.assertNotIn("Generate the graphics", kickoff)
        return _campaign_plan("")

    def test_hook_demo_is_discoverable_without_paid_generation(self):
        prompt = self.creative_workflow()
        tools = {tool.name: tool.description for tool in asyncio.run(server.list_tools())}
        path = "hook-and-demo/SKILL.md"
        for entry in (prompt, server.instructions, tools["load_writing_skill"], tools["save_creative_board"],
                      tools["create_media"], tools["list_media_models"]):
            self.assertIn(path, entry)
        for name in ("hook-and-demo/../humanizer/SKILL.md", "hook-and-demo/private.md"):
            with self.assertRaises(ToolError):
                asyncio.run(server.call_tool("load_writing_skill", {"document": name}))

    def test_video_direction_comes_before_cost_approval(self):
        prompt = self.creative_workflow()
        tools = {tool.name: tool.description for tool in asyncio.run(server.list_tools())}
        for instructions in (prompt, server.instructions, tools["list_media_models"], tools["create_media"]):
            self.assertIn("load_writing_skill for video-ad-creative/SKILL.md", instructions)
            self.assertIn("What should happen in the video?", instructions)
            self.assertIn("what should move and what should stay still", instructions)
            self.assertLess(instructions.index("wait for the user’s answer"),
                            instructions.index("ask separately for approval of the estimated cost"))

    def test_campaign_and_direct_copy_load_full_skills_in_order(self):
        prompt = self.creative_workflow()
        tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
        for instructions in (prompt, server.instructions, tools["prepare_ad"].description):
            with self.subTest(entry=instructions[:40]):
                self.assertIn("load_writing_skill", instructions)
                self.assertLess(instructions.index("ad-creative/SKILL.md"), instructions.index("hook-system.md"))
                self.assertLess(instructions.index("hook-system.md"), instructions.index("humanizer/SKILL.md"))
                self.assertIn("entire batch", instructions)
                self.assertIn("approved taglines verbatim", instructions)
        self.assertIn("compare_ad_results by hook and by tagline", prompt)
        self.assertIn("Save the chosen tagline's hook", prompt)

    def test_static_concepts_pair_copy_with_visuals_before_rendering(self):
        prompt = self.creative_workflow()
        tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
        for instructions in (prompt, server.instructions, tools["prepare_ad"].description):
            self.assertIn("4–9 words", instructions)
            self.assertIn("primary ad copy, off the graphic", instructions)
            self.assertIn("Do not add subheadings", instructions)
            self.assertNotIn("Write a separate supporting line", instructions)
            self.assertLess(instructions.index("one-line visual idea"), instructions.index("humanizer/SKILL.md"))
        self.assertLess(prompt.index("agree the tagline and visual idea"), prompt.index("Generate the graphics"))
        self.assertNotIn("describe pictures yet", prompt)
        self.assertNotIn("tagline alone", prompt)
        for instructions in (prompt, tools["create_media"].description, tools["save_creative_board"].description):
            self.assertIn("Keep primary ad copy in the caption or body", instructions)
            self.assertIn("legible at phone size", instructions)
            self.assertIn("Do not add subheadings", instructions)
            self.assertNotIn("Include the supporting line", instructions)

    def test_static_logo_guidance_reaches_campaign_and_direct_tools(self):
        prompt = self.creative_workflow()
        tools = {tool.name: tool.description for tool in asyncio.run(server.list_tools())}
        for entry, instructions in {
            "campaign": prompt, "server": server.instructions, "prepare": tools["prepare_ad"],
            "media": tools["create_media"], "board": tools["save_creative_board"],
        }.items():
            with self.subTest(entry=entry):
                self.assertIn("one small, legible brand logo", instructions)
                self.assertIn("official logo asset", instructions)
                self.assertIn("unless the placement forbids it", instructions)
                self.assertIn("Composite it after generation", instructions)

    def test_full_documents_over_mcp(self):
        root = Path(__file__).parents[1] / "src/campaign_mcp/writing_skills"
        for name in ("hook-and-demo/SKILL.md", "video-ad-creative/SKILL.md", "ad-creative/SKILL.md", "humanizer/SKILL.md", "ad-creative/references/hook-system.md"):
            self.assertTrue((root / name).is_file())
        for path in root.rglob("*.md"):
            name = path.relative_to(root).as_posix()
            result = asyncio.run(server.call_tool("load_writing_skill", {"document": name}))
            self.assertEqual(result[0][0].text, path.read_text(encoding="utf-8"))

    def test_rejects_unbundled_paths(self):
        for name in ("../catalog.py", "/etc/passwd", "ad-creative/references/../../../catalog.py"):
            with self.assertRaisesRegex(ToolError, "Choose a bundled document"):
                asyncio.run(server.call_tool("load_writing_skill", {"document": name}))
