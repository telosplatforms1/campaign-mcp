[Distribution Factory](../README.md) / [Guides](README.md)

# Campaigns and ad previews

[Plan a test](#find-and-test-wedges) · [Start a campaign](#start-a-campaign) · [Previews](#your-campaigns) · [Approvals](#prepare-a-shared-ad-preview) · [Google display ads](#create-a-paused-google-responsive-display-ad) · [Landing pages](#build-a-landing-page-from-a-reference-site)

## Compare competitor ads

Open **Competitor ads → All likely strong ads** to see current matches across the local profile. Filter by advertiser or platform and select a preview to inspect the assessment. The gallery excludes outdated ratings and mixes advertisers without ranking them.

Ask your agent to “Compare the strongest Facebook ads across our competitors. Show the evidence for each pattern and suggest one test.” The read-only MCP tool `analyze_strong_competitor_ads` accepts `competitor_of` (your brand), `competitor`, `platform`, `limit` and `offset`. It reads saved observations. Counts include creative variants. Follow `next_offset` for more examples. Use `open_creative_board(board_id="likely-strong")` to open the full gallery.

Look at confidence and dates before choosing a test. Public ad activity alone cannot establish sales or return on ad spend.

## Find and test wedges

A wedge is the first group of buyers you want to reach, the problem they'll pay to solve and the offer you'll test. Say **“Help me find a wedge”** or run **Find a wedge**. Talk through what you know. The agent uses your audit and past results to ask one question at a time and flags the parts you're still guessing about.

Together, choose where to reach those buyers, what to say and which number to watch. Agree on what would prove or disprove the idea and when you'll decide.

The agent saves the test in `HYPOTHESIS.md`. The file starts with your ideal customer profile (ICP). It describes the company, who feels the problem, who pays, why they're looking now, where you can reach them and who's a poor fit. Each detail shows whether you proved it, stated it yourself or are still guessing.

The rest of the file tracks your wedges and assumptions about buyers, problems, offers, messages, channels, prices and competitors. Each entry includes the evidence and a status of idea, testing, proven or disproven.

When ad results, research or something you tell the agent meets the criteria you agreed on, it updates the status, tells you what changed and revises any plans that depended on it. If the evidence is mixed, it asks. Campaigns use wedges you've proven or are testing and avoid ones you've ruled out.

Ask **“What have we proven so far?”** to review the evidence. Saving a test doesn't create ads or spend money.

## Start a campaign

In a connected chat, say **campaign** or **start a campaign**. If you registered `distribution-factory` in Claude Code, you can also run `/mcp__distribution-factory__campaign`.

1. **Choose a message.** Tell the agent what you're promoting. It checks for `DESIGN.md` and an example landing page and asks only for what's missing. It suggests concepts based on `BRAND.md`. For each static ad, you'll see a headline (usually 4–9 words), a visual idea, a conversational caption and a line about one verified benefit. Pick a concept, edit it or write your own. The caption stays off the graphic. The benefit can go on it if it's readable on a phone.
2. **Review the ads.** Choose one or more platforms. For a slide sequence, approve the storyboard first. The agent makes one image for the tagline. Once you approve it on the [campaign's page](#your-campaigns), it makes the rest. You can edit and approve each one in a preview of its placement.
3. **Review the landing page.** Once you approve the graphics, the agent builds the page with Impeccable and shows it to you.
4. **Confirm where to publish.** Approve the page and its destination. The agent publishes it and checks the live URL.

Uploading ads and turning them on require separate approval.

### Set the brand's creative direction

Your brand's voice lives in `BRAND.md`. It covers recurring themes, what you talk about, one or two of the 12 brand archetypes and where your voice falls on four tone scales. The agent starts with your website and draws on past ads when you connect an account or share examples.

Tell it what you want to change, such as “no mascots” or “lead with price.” The Direction section keeps these preferences across updates and gives them priority over the defaults.

Colors, fonts, logo placement, layout and image treatment belong in `DESIGN.md`. Ads, slides and landing pages use the same fonts.

## Your campaigns

When you start a campaign, the agent names it and sends you a private link to the campaign page on your computer. You can rename the campaign there. The list shows which items still need your review. You don't need a Telos account.

Open a campaign to see how your work will look in each placement. Previews cover reels, shorts, TikTok videos, stories, feed posts, slides, a Google search result, display ads and a ChatGPT card.

Switch between mobile and desktop or light and dark mode. On mobile, turn on safe areas to see where buttons and captions might cover your work. Desktop previews show the ad inside the platform's page. Facebook stories only run on phones, so they always use the phone preview. Look for cropped images and cut-off text. The counters show each platform's published limits.

Edit the copy, replace an image or video, or reorder the slides. For each placement, approve the work or request changes. Once you've reviewed them all, the agent continues automatically. It waits about 25 minutes. If you need longer, tell it when you're done.

Open **Placements** to turn off an entire platform or just one format, such as Instagram stories. You can turn it back on later.

### Who makes the images and videos

If your assistant has an image tool, as Codex and ChatGPT do, it uses that tool. Otherwise, Telos can generate the images. Telos handles all generated videos. You can skip Telos and supply your own images and clips.

Try “Turn this static ad into three video concepts.” Your assistant loads the bundled [Video Ad Creative skill](../src/campaign_mcp/writing_skills/video-ad-creative/SKILL.md) through `load_writing_skill`. Choose a direction and review a timed storyboard. Once the video is ready, compare it with the original ad using one campaign metric.

For a product Reel, try “Open with my existing ad, show how to find pricing in the product, then close with the link.” The assistant also loads [Hook + Demo](../src/campaign_mcp/writing_skills/hook-and-demo/SKILL.md) to plan a real screen recording, edit it and show you a private preview. It uses the recording and rendering tools available on your system or footage you supply.

Before generating a video, the assistant asks what should happen and waits for your answer. If you start from an image, explain what should move and what should stay still. If you've already described the action, the assistant confirms it. You'll approve the cost separately.

The local app uses your active Telos CLI workspace. Check it with `telos account status`. If needed, run `telos account login --scope inference:write` once. Signing in through a browser alone doesn't grant CLI access.

Each tool call checks the current sign-in without saving a second copy of your credential. If you set `CAMPAIGN_MCP_TELOS_API_KEY`, it takes precedence. Custom origins require this key. Sandboxes never read your CLI sign-in.

The agent shows you the estimated cost before you approve a batch. Telos charges your balance and saves the finished files on your computer.

To import files or open the board yourself, run the commands you need below.

```sh
uv run campaign-mcp import-ad-image /path/to/post.png
uv run campaign-mcp import-ad-video /path/to/reel.mp4
uv run campaign-mcp board
```

You can import MP4, MOV or WebM videos up to 200 MiB. Your local Distribution Factory folder holds the media and campaigns. The private link opens only in a browser on your computer.

Previews are approximate. The agent tells you which placements it can create and which ones you'll need to post yourself. Approving a preview only signs off on the creative. Creating the ad requires the separate approval below.

The file `src/campaign_mcp/placements.json` lists each platform's published limits, the source page and the date it was checked. TikTok and YouTube don't publish numerical safe areas, so the previews estimate them.

## Check creative references before making ads

Before writing copy, generating images, preparing a preview or creating an ad (even a paused copy), the agent looks for two references. It needs a usable `DESIGN.md` and a working example of the advertiser's landing page.

The agent checks the brand library with `get_brand_design`, then looks in the project and any references you've shared. If a reference is missing or unusable, it asks you for it. If you can't supply it, the agent checks your public marketing site unless you've declined browsing. It asks for the URL only if it doesn't already have it. Work on the ad starts once both references are ready.

By default, the agent expects a new ad to have a landing page. If you haven't requested one or given a destination, it asks once whether to build one, along with any questions about missing references.

Use `save_example_landing_page` to save a verified URL or absolute local path beside the brand's `DESIGN.md`. The page can stay on your computer. Publish it only when requested.

## Prepare a shared ad preview

Import the original image and any variations into the local preview store. Pass the image IDs it returns to the MCP tools.

```sh
uv run campaign-mcp import-ad-image /path/to/minimax-m4.png
```

Call `prepare_ad` with the shared image, headline, description, destination URL, countries and audience brief. For each account, specify the format, exact audience and which campaign or group to create or reuse. You can vary images and headlines by platform.

Show the JSON preview and render the images with `ad_preview_image` before asking the advertiser to review them. On Reddit, `reddit_ads_list_ad_groups` shows the targeting for existing groups.

Supply the plain destination URL. Each platform gets a link with `utm_source`, `utm_medium`, `utm_campaign` and a `utm_content` value that identifies the hook and ad, such as `discount-3f9a1c20`. The app preserves existing tags. A paused copy of a Reddit ad keeps its original link.

To trace a signup back to an ad, match its `utm_content` to a link in `list_ad_drafts`.

In an interactive terminal, enter the draft ID, revision and platforms you want to approve. The command shows each proposal and asks you to confirm.

```sh
uv run campaign-mcp approve-ad DRAFT_ID REVISION reddit meta google linkedin
```

Check approvals with `ad_preview_status`. To edit a preview, call `prepare_ad` with the draft ID and expected revision. If an edit changes what the app will send to a platform, you'll need to approve that platform again. The local configuration directory holds previews, imported images and approvals.

For an existing Reddit post and audience, use the [Reddit copy tools](ad-accounts.md#connect-reddit-ads) to make a paused ad. Uploading new creative is a separate step.

## Create a paused Google Responsive Display ad

Connect your ad account using the [Google Ads setup](ad-accounts.md#google-ads-in-campaign-mcp)
or the [hosted Distribution Factory](hosting.md#shared-distribution-factory-in-galileo-instinct-and-claude).

Choose `Responsive Display` in the Google preview. Propose a new campaign and ad group with an average daily budget in the account currency, such as `CAD 10/day`.

Set the audience to `{"location_mode": "presence", "optimized_targeting": false}` and list the countries in the shared brief. Supply `business_name` and `long_headline`. In `extra_creative`, enter the approved asset IDs as `landscape_image_id` and `square_image_id`. Include both images in the Google variant's image list.

Call `google_ads_create_paused_ad` with the draft ID and revision. By default, this call only validates the preview. Review and approve that exact version, then call again with `validate_only=false`.

One Google Ads API request creates the campaign, ad group and ad, all paused. Distribution Factory checks all three statuses, the location settings and the destination. If the connection fails, retry with the same preview so the tool can check for an existing campaign first.

## Use Ads Manager when an MCP action is unavailable

When you connect, Distribution Factory gives your agent instructions to try the platform's MCP tools first. If a step is missing, the agent can use its browser to open the platform's official Ads Manager. For example, it can upload a Google creative through MCP and attach it to the ad in Google Ads Manager.

The agent needs browser access and any required approvals. It must keep the account, creative, targeting, budget and requested draft or live status unchanged. If a request might have succeeded, check the platform before retrying. Verify the result there afterward.

## Build a landing page from a reference site

The first time you build a landing page, Distribution Factory uses the GitHub CLI (`gh`) to download a pinned version of the [Impeccable skill](https://impeccable.style/docs/new-work/). It verifies the archive checksum and saves a copy in your profile for future pages.

Use the skill and the brand's `DESIGN.md` to build a page that delivers what the ad promises. If the audience, hook, offer, main action or destination is unclear, ask a specific question before drafting. Keep the copy short.

1. Open with the hook, a background image and the main call to action (CTA).
2. Give visitors the details they need in one short section.
3. Close with a banner that repeats the same CTA.

Check that visitors can read the text over the image. Test the CTA on desktop and mobile.

Use [Check tracking](campaign-tracking.md) on the campaign to test attribution through signup and the first payment. The agent checks what your site already tracks and fills in the gaps. It carries the link tags and click ID to the signup form and saves them with the account. With the visitor's consent, your server reports signups and first payments through each platform's conversion API.

The agent lists any access tokens you'll need to add to your server settings. If you can't change the server code, it uses link tags and the platform's browser tag. This can miss some signups.

Give the agent your brand, the goal of the page, the project where it belongs and a reference URL. It calls `get_brand_design` with a consistent brand identifier such as `telos`. If there's no saved design, it checks the reference site at desktop and mobile sizes. It uses `save_brand_design` to record the URL, design patterns and anything it couldn't verify.

The Markdown file lives at `$XDG_CONFIG_HOME/campaign-mcp/brands/BRAND/DESIGN.md` (default `~/.config/campaign-mcp/brands/BRAND/DESIGN.md`). The `save_brand_design` tool won't overwrite an existing file. Edit the file directly to revise it.

### Add the page to an existing marketing site

Start with the closest campaign or marketing page in the project. Follow the project's instructions and routing or content configuration to choose the file location and URL. Check that the URL is free and follow the site's conventions for language, navigation and indexing. If the project doesn't make the site or URL clear, ask.

Reuse the site's layout, sections, design tokens, buttons and forms. Use its metadata and tracking helpers where needed. Run the project checks and open the new URL directly on desktop and mobile. Share the file location and preview URL for review. Once the user approves publication, follow the site's normal deployment process.

Try “Build a landing page for our MiniMax campaign in this project. Use brand `telos` and https://telosplatforms.com/ as the reference.”
