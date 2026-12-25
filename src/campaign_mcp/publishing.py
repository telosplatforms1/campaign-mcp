"""Publish approved articles to WordPress."""

import html
import re
from urllib.parse import urlsplit
import httpx
from pydantic import BaseModel, ConfigDict, Field
from . import connector_store


class Article(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=5, max_length=140)
    body: str = Field(min_length=150, max_length=8000)


def credentials(site):
    # A single local process can only post to its explicitly provisioned domain.
    values = connector_store.bundle("wordpress")
    user = values.get("DF_WP_USER")
    password = values.get("DF_WP_APP_PASSWORD")
    if (
        not user
        or not password
        or values.get("DF_WP_SITE") != site
        or not re.fullmatch(r"[a-z0-9.-]+[.][a-z]+", site)
    ):
        raise ValueError(
            "Configure WordPress credentials for this exact site in the local worker."
        )
    return user, password


def _validate(article):
    # Only literal text. No raw HTML, blocks, embedded media, shortcodes or external links.
    text = article.title + "\n" + article.body
    if re.search(r"[<>\[\]]|://|www\.|\S+@\S+", text, re.I):
        raise ValueError("Only plain text is supported.")


def _post(site, category, article):
    body = "".join(
        "<p>" + html.escape(p) + "</p>" for p in article.body.splitlines() if p.strip()
    )
    payload = {"title": article.title, "content": body, "status": "publish"}
    resource = "pages" if category is None else "posts"
    if category is not None:
        payload["categories"] = [category]
    response = httpx.post(
        "https://" + site + "/wp-json/wp/v2/" + resource,
        json=payload,
        auth=credentials(site),
        timeout=20,
        follow_redirects=False,
        trust_env=False,
    )
    result = response.json()
    link = urlsplit(result["link"])
    if (
        response.status_code != 201
        or result["status"] != "publish"
        or link.scheme != "https"
        or link.netloc != site
        or (category is not None and result["categories"] != [category])
        or (category is None and result.get("type") != "page")
    ):
        raise ValueError("Verify the post in WordPress.")
    return result["link"]
