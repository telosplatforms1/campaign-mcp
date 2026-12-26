---
name: video-ad-creative
description: Plan and review video ads in Distribution Factory, especially turning an existing static creative into a measurable motion test. Use for ad concepts, storyboards, generation and variants. Skip static-only ads and unrelated video work.
---

# Video Ad Creative

Do not add subheadings. Show one focal point per frame. When the product screen already communicates the action, let it stand alone. Put the CTA on the final hold.

**Required review before saving or sharing.** Inspect every new or revised slide and crop at phone size after rendering. Check animation transitions and the final frame. Keep one focal visual and at most one short headline. Omit footnotes, redundant labels and explanatory lines by default. Leave empty space alone. Move optional details to the caption. Preserve essential qualifications, chart units, necessary labels and accessibility captions. If the creative fails, remove unnecessary text, render again and repeat the check until it passes.

For a Hook + Demo Reel or product walkthrough, load hook-and-demo/SKILL.md through load_writing_skill and use it for capture and assembly.

Use `load_writing_skill` with the exact paths below as work reaches each stage. Skip completed decisions and unrelated stages. For an existing export review, start at QA. Preserve campaign research and approval requirements.

| Stage | Skill | Output |
| --- | --- | --- |
| Brief | video-director/SKILL.md | One outcome, sources and timed beats |
| Shot planning | cinematography/SKILL.md | First frame, movement, light and ending |
| Generated footage | video-prompt-engineering/SKILL.md | Telos operation, prompt, reference inputs and quote |
| Graphics | motion-design/SKILL.md | Safe areas, layer order and cue timing |
| Assembly | video-editing/SKILL.md | Edited preview, sound and captions |
| Review | video-qa/SKILL.md | Verified export or timecoded fixes |

Telos is the only video generation backend. Ignore other provider setup and price examples in creative references. When Telos is unavailable, keep the plan and offer supplied footage or a client with Telos media access. Never replace a requested generated scene with just a moving background without agreement.

## Start with the ad

Inspect the actual source and its layers. Read available BRAND.md and HYPOTHESIS.md through get_brand_profile and DESIGN.md through get_brand_design. Use the user's current brief first. Identify the audience, intended action, one supported benefit, placement and success metric. Label assumptions. Check past results before calling anything a winner. Keep the original ad as a control.

For a static ad, identify the exact headline, logo, focal point, reading order and empty space. Distinguish assets you have from assets you need. Preserve approved wording, colors and logo geometry. Use a clean background for generation and composite the original type and logo separately. If only a flattened image exists, propose a masked edit or request layers before promising a fixed overlay.

## Ask for direction before rendering

Ask “What should happen in the video?” For an existing image, specify what could move and what would stay still. When the user has already described the action, reflect it back and ask only about material gaps.

When direction is open, offer three short, distinct options grounded in the actual image. Recommend one with a reason tied to the objective. Give each a first-second hook, one primary motion, and an ending. Explain what the viewer should notice. A lighting change, a camera move and a product demonstration test different ideas. Keep variants comparable by changing one meaningful variable. For a new message, use the campaign hook workflow. Never invent endorsements, product behavior or price claims.

Wait for the user's direction. A concepts-only test ends here. A previous ad, model choice or budget does not choose the action.

## Turn the choice into a timed storyboard

Check list_placements for the target. Show the opening, change and final hold with time ranges, framing, movement, exact on-screen words and audio cues. Make the benefit clear on mute. Protect platform safe areas. Hold the final message long enough to read. For a demo, use real product footage for UI and show the outcome. For people or testimonials use authorized material. Use a single continuous shot for short ads unless a cut serves the idea.

Get storyboard approval. For generated footage check list_media_models for current operations, supported reference inputs, duration, aspect ratio and price. Honor the requested model when compatible. Explain tradeoffs and recommend the simplest viable production method, including local compositing for precise motion. Quote the total for all paid shots and variants. Obtain separate cost approval before spending. Never interpret creative approval as spending approval.

## Produce and review

For Telos, translate the approved shot into a prompt describing subject, action, camera, timing, light and constraints. Map clean references to the model's input pointers. Use create_media and wait_for_media. Check existing job status before retrying. Stop on ambiguous charges. Add exact lettering, logo, approved CTA and licensed sound in the edit. Flag missing capabilities or assets.

Check first, middle and final frames plus playback at phone size for legibility, visual drift, flicker, cropping, sound balance and accurate claims. Save one preview for review before expanding formats. Launch only with explicit authorization.

Compare against the source at matched audience, placement, spend and timeframe. Pick one primary outcome such as cost per signup, with hold rate or clicks as diagnostics. Record the motion tested and whether the evidence justifies another variant. Never infer a performance lift from appearance alone.
