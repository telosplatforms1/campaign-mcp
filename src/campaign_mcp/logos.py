"""Discover header marks and composite the original artwork into private ad drafts."""
import hashlib
import ipaddress
import json
import re
import socket
from io import BytesIO
from typing import Literal
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

import httpx
import resvg_py
from bs4 import BeautifulSoup
from PIL import Image, ImageOps, ImageStat

from . import designs, drafts
from .storage import sandbox_file

_FALLBACK = "No reliable header logo. Ask for an official transparent PNG and pass its uploaded image ID."
_LIMIT = 3 * 1024 * 1024


def _fetch(url: str) -> tuple[str, bytes]:
    # Check every redirect and connect to the checked address, keeping TLS hostname validation.
    with httpx.Client(trust_env=False, timeout=8) as client:
        for _ in range(4):
            target = httpx.URL(url)
            if target.scheme != "https" or not target.host or target.userinfo or target.port not in (None, 443):
                raise ValueError("Use a public HTTPS website.")
            addresses = [ipaddress.ip_address(info[4][0]) for info in
                         socket.getaddrinfo(target.host, 443, type=socket.SOCK_STREAM)]
            if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
                raise ValueError("Use a public HTTPS website.")
            ip = min(addresses, key=lambda addr: addr.version)
            host = target.raw_host.decode("ascii")
            with client.stream("GET", target.copy_with(host=str(ip)), headers={"Host": host, "Accept-Encoding": "identity"},
                               extensions={"sni_hostname": host}) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes(65536):
                    data.extend(chunk)
                    if len(data) > _LIMIT:
                        raise ValueError("Website or logo exceeds 3 MiB.")
                return url, bytes(data)
    raise ValueError("Too many website redirects.")


def _discover(website: str, brand: str) -> dict[str, tuple[str, bytes]]:
    url, html = _fetch(website)
    page = BeautifulSoup(html, "html.parser")
    candidates = []
    for node in page.select("header img, header svg, nav img, nav svg, [role=banner] img, [role=banner] svg"):
        link = node.find_parent("a")
        home = bool(link and link.get("href") and urljoin(url, link["href"]) == urljoin(url, "/"))
        label = " ".join([node.get("alt", ""), node.get("aria-label", ""), node.get("src", ""),
                          " ".join(node.get("class", [])), link.get_text(" ", strip=True) if link else ""]).lower()
        if not home and ("logo" not in label or (link and link.get("href") and brand.split(".")[0] not in label)):
            continue
        score = 4 * home + 2 * ("logo" in label) + (brand.split(".")[0] in label)
        tone = re.search(r"(?:^|[-_/ ])(light|dark)(?=[-_. /]|$)", label)
        candidates.append((score, node, tone[1] if tone else "original"))
    found = {}
    for _, node, tone in sorted(candidates, key=lambda item: -item[0])[:4]:
        if tone in found or (found and tone == "original"):
            continue
        if node.name == "svg":
            node.attrs["xmlns"] = "http://www.w3.org/2000/svg"
            if "viewbox" in node.attrs:
                node.attrs["viewBox"] = node.attrs.pop("viewbox")
            found[tone] = url, str(node).encode()
        elif node.get("src") and not node["src"].startswith("data:"):
            found[tone] = _fetch(urljoin(url, node["src"]))
        if "original" in found or len(found) == 2:
            break
    if found:
        return found
    raise ValueError(_FALLBACK)


def _open(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("Image is too large.")
        return ImageOps.exif_transpose(image).convert("RGBA")


def _png(image: Image.Image) -> bytes:
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _variants(data: bytes) -> dict[str, bytes]:
    if data.startswith(b"\x89PNG"):
        image = _open(data)
        if image.getextrema()[3][0] != 0 or not image.getbbox():
            raise ValueError(_FALLBACK)
        return {"original": data}
    # Restrict SVG to standalone geometry. Never persist active markup or load external resources.
    if len(data) > 256_000 or b"<!" in data or b"\x00" in data:
        raise ValueError(_FALLBACK)
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise ValueError(_FALLBACK) from None
    if root.tag.split("}")[-1] != "svg":
        raise ValueError(_FALLBACK)
    allowed = {"svg", "g", "path", "circle", "rect", "line", "ellipse", "polygon", "polyline", "title", "desc"}
    for node in root.iter():
        if node.tag.split("}")[-1] not in allowed:
            raise ValueError(_FALLBACK)
        for key, value in node.attrib.items():
            if key.lower().startswith("on") or key.endswith("href") or "url(" in value.lower() or key == "style":
                raise ValueError(_FALLBACK)
    svg = data.decode("utf-8")
    if not root.get("xmlns") and root.tag == "svg":
        root.set("xmlns", "http://www.w3.org/2000/svg")
        svg = ET.tostring(root, encoding="unicode")
    colors = {"light": "#ffffff", "dark": "#101010"} if "currentcolor" in svg.lower() else {"original": None}
    results = {}
    for name, color in colors.items():
        artwork = re.sub("currentColor", color, svg, flags=re.I) if color else svg
        png = resvg_py.svg_to_bytes(svg_string=artwork, width=768, height=768, skip_system_fonts=True)
        image = _open(png)
        if not image.getbbox():
            raise ValueError(_FALLBACK)
        results[name] = _png(image.crop(image.getbbox()))
    return results


def extract_brand_logo(brand: str, website: str = "", image_id: str = "") -> dict:
    """During onboarding, find the public HTTPS site's header logo and cache it for future ads.
    Reuse existing assets. Only if detection fails, supply the user's uploaded transparent PNG image_id.
    """
    path = designs._design_path(brand).with_name("logo.json")
    try:
        return json.loads(designs._read_reference(path))
    except FileNotFoundError:
        pass
    if not website and not image_id:
        raise ValueError("Call extract_brand_logo with the brand website first.")
    if image_id:
        with drafts._database() as db:
            _, data = drafts._image(db, image_id)
        sources = {"original": ("upload:" + image_id, data)}
    else:
        try:
            sources = _discover(website, path.parent.name)
        except (httpx.HTTPError, OSError) as error:
            raise ValueError(f"Could not retrieve the website logo. {_FALLBACK}") from error
    variants = {}
    for tone, (_, data) in sources.items():
        rendered = _variants(data)
        if "original" not in rendered:
            variants = rendered
            break
        variants[tone] = rendered["original"]
    source, data = next(iter(sources.values()))
    with drafts._database() as db:
        ids = {name: drafts._save_image(db, png)["image_id"] for name, png in variants.items()}
    info = {"source": source, "variants": ids, "sha256": hashlib.sha256(data).hexdigest()}
    if len(sources) > 1:
        info["sources"] = {tone: url for tone, (url, _) in sources.items()}
    if not sandbox_file():
        folder = path.parent / "assets"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name, png in variants.items():
            file = folder / f"logo-{name}-{ids[name][:12]}.png"
            if not file.exists():
                with file.open("xb") as asset:
                    asset.write(png)
        info["assets"] = str(folder)
    designs._save_reference(path, json.dumps(info, indent=2))
    return info


def apply_brand_logo(brand: str, image_id: str,
                     corner: Literal["top-left", "top-right", "bottom-left", "bottom-right"] = "top-left",
                     width_percent: float = 6, margin_percent: float = 5) -> dict:
    """Add the saved mark once to an uploaded, logo-free static layout. Return a NEW draft image ID.
    Choose an empty corner per DESIGN.md. Check the final preview before using the new ID on the board.
    """
    if not 1 <= width_percent <= 30 or not 0 <= margin_percent <= 25:
        raise ValueError("Use width 1–30% and margins 0–25%.")
    info = extract_brand_logo(brand)
    with drafts._database() as db:
        canvas = _open(drafts._image(db, image_id)[1])
        logos = {key: _open(drafts._image(db, value)[1]) for key, value in info["variants"].items()}
        margin = round(min(canvas.size) * margin_percent / 100)

        def placement(mark):
            scale = min(canvas.width * width_percent / 100 / mark.width, canvas.height * .15 / mark.height)
            w, h = max(1, round(mark.width * scale)), max(1, round(mark.height * scale))
            x = margin if corner.endswith("left") else canvas.width - w - margin
            y = margin if corner.startswith("top") else canvas.height - h - margin
            return x, y, w, h

        # File names sometimes describe the background instead of the ink.
        def contrast(key):
            mark = logos[key]
            x, y, w, h = placement(mark)
            background = canvas.crop((x, y, x + w, y + h)).convert("L")
            ink = ImageStat.Stat(mark.convert("L"), mask=mark.getchannel("A")).mean[0]
            return abs(ink - ImageStat.Stat(background).mean[0])

        variant = max(logos, key=contrast)
        x, y, w, h = placement(logos[variant])
        canvas.alpha_composite(logos[variant].resize((w, h), Image.Resampling.LANCZOS), (x, y))
        result = drafts._save_image(db, _png(canvas))
        return {**result, "variant": variant, "box": [x, y, w, h]}
