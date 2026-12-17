"""Render a private, portable first draft. Never inject model HTML or executable brand files."""

import re
from html import escape

from . import designs, drafts


def render(site, card):
    from .autopilot import _profile

    profile, _ = _profile(site)
    brand = escape(profile["brand"])
    design = designs.get_brand_design(site).get("content", "")
    # Only consume a literal six-digit brand color. Keep the CTA text legible on it.
    accent = "#125846"
    for color in re.findall(r"#[\da-fA-F]{6}\b", design):
        rgb = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        lum = sum(
            weight * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
            for weight, v in zip((0.2126, 0.7152, 0.0722), rgb)
        )
        if lum < 0.18:
            accent = color
            break
    target = drafts._tagged("https://" + site + "/", card["platform"], site, card["keyword"], card["id"])
    heading, body, cta = (escape(card[key]) for key in ("page_title", "page_body", "cta"))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{heading} · {brand}</title>
<style>
* {{box-sizing:border-box}}
body {{margin:0;font:18px/1.6 system-ui,sans-serif;color:#162923;background:#fafaf7;overflow-wrap:anywhere}}
main {{margin:auto;max-width:65rem;padding:5vh 6vw}}
header {{color:{accent};font-weight:750;border-bottom:1px solid #d7dfdc;padding-bottom:1rem}}
h1 {{font-size:clamp(2.4rem,6vw,5rem);letter-spacing:-.05em;line-height:1.04;margin:10vh 0 1.5rem}}
p {{font-size:clamp(1.1rem,2vw,1.4rem);max-width:52ch}}
a {{display:inline-block;background:{accent};color:white;border-radius:.6rem;padding:.85rem 1.4rem;
font-weight:bold;text-decoration:none;margin-top:1.2rem}}
a:hover,a:focus-visible {{text-decoration:underline}}
</style></head><body><main><header>{brand}</header><h1>{heading}</h1><p>{body}</p>
<a href="{escape(target)}">{cta} →</a></main></body></html>"""
