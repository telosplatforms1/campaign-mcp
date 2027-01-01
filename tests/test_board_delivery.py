import json

import pytest

from campaign_mcp import board_delivery as b
from campaign_mcp import (
    boards,
    campaign_research,
    campaign_tracking,
    drafts,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def row(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    with drafts._database() as db:
        image = drafts._save_image(db, b"\x89PNG\r\n\x1a\nexample")["image_id"]
    return {
        "placement": "x_post",
        "name": "Example campaign",
        "hook": "discount",
        "media_ids": [image],
        "text": {
            "primary_text": "Launch",
            "headline": "Sign Up",
            "description": "Start today · Sign Up",
        },
        "url": "https://example.org/?utm_source=x&utm_medium=paid&utm_campaign=test&utm_content=1",
        "spend": {"currency": "USD", "amount_minor": 1234, "period": "daily"},
        "targeting": {
            "countries": ["US"],
            "age_min": 25,
            "terms": "cloud, apps",
            "language": "English",
        },
    }


@pytest.fixture
def cmd():
    return b.Command(
        action="prepare",
        account="12",
        funding="a",
        author="42",
        group="5",
        page="8",
        instagram="10",
        start="2099-01-01T00:00:00Z",
        item_id="item",
        expected_revision="v1",
    )


@pytest.mark.anyio
async def test_x_transfer(row, cmd, monkeypatch):
    monkeypatch.setattr(b.telos_sign_in, "grant", lambda: None)
    monkeypatch.setattr(b, "snapshot", lambda *_: row)
    monkeypatch.setattr(campaign_research, "before_tool", lambda *_: None)
    monkeypatch.setattr(
        campaign_tracking,
        "run",
        lambda card, *_: {
            "binding": campaign_tracking.binding(card),
            "status": "verified",
            "checked": campaign_tracking.jobs._now().timestamp(),
        },
    )
    writes = []
    adapter = b.ads_mcp.PLATFORMS["x"]

    def read(self, name, arguments):
        return {
            "data": {
                "list_funding_instruments": [
                    {"id": "a", "able_to_fund": True, "currency": "USD"}
                ],
                "list_promotable_users": [
                    {"user_id": "42", "promotable_user_type": "FULL"}
                ],
                "search_targeting_locations": [
                    {
                        "country_code": "US",
                        "location_type": "COUNTRIES",
                        "targeting_value": "usa",
                    }
                ],
                "search_targeting_options": [
                    {"name": "English", "targeting_value": "en"}
                ],
                "list_campaigns": [
                    {"id": "c", "entity_status": "DRAFT", "funding_instrument_id": "a"}
                ],
                "list_line_items": [
                    {
                        "id": "l",
                        "campaign_id": "c",
                        "entity_status": "DRAFT",
                        "daily_budget_amount_local_micro": 12340000,
                        "audience_expansion": "NO_EXPANSION",
                    }
                ],
                "list_targeting_criteria": [
                    o["params"] for o in writes[2]["arguments"]["operations"]
                ]
                if len(writes) > 2
                else [],
            }[name]
        }

    def execute(self, draft_id, revision):
        b.ad_creation._delivery_guard("x", draft_id, revision)
        action = drafts.use_approval(draft_id, revision, "x")
        writes.append(action)
        return {
            "data": [
                {"entity_status": "DRAFT", "id": "c"},
                {"entity_status": "DRAFT", "id": "l"},
                [{}],
                {"media_key": "key"},
                {"card_uri": "card"},
                {"id_str": "post"},
                [{"tweet_id": "post", "line_item_id": "l"}],
            ][len(writes) - 1]
        }

    monkeypatch.setattr(type(adapter), "call_tool", read)
    monkeypatch.setattr(
        type(adapter),
        "prepare_action",
        lambda self, **args: drafts.save_proposal("x", args),
    )
    monkeypatch.setattr(type(adapter), "run_approved_action", execute)
    for i in range(7):
        review = await b.transfer("board", cmd)
        assert len(writes) == i
        submit = cmd.model_copy(update={"action": "submit", "token": review["token"]})
        result = await b.transfer("board", submit)
        if not result["done"]:
            with pytest.raises(drafts.DraftError, match="Review"):
                await b.transfer("board", submit)
    assert result["done"]
    assert writes[1]["arguments"]["daily_budget_amount_local_micro"] == 12340000
    assert [
        v["params"]["targeting_value"] for v in writes[2]["arguments"]["operations"]
    ] == [
        "usa",
        "AGE_OVER_25",
        "en",
        "cloud",
        "apps",
    ]
    assert writes[4]["arguments"]["components"][1] == {
        "type": "DETAILS",
        "title": "Sign Up",
        "destination": {"type": "WEBSITE", "url": row["url"]},
    }
    assert len(writes) == 7 and (await b.transfer("board", cmd))["done"]


@pytest.mark.parametrize("platform", ["facebook", "instagram"])
def test_meta(row, cmd, platform):
    row["placement"] = platform + "_post"
    row["text"]["call_to_action"] = "Get a Quote"
    with pytest.raises(drafts.DraftError, match="IDs"):
        b.meta_setup(row, cmd)
    row["targeting"].update(terms="12, 23", language="6")
    state = b.meta_setup(row, cmd)
    assert b.meta_step(row, cmd, state)[1]["campaign_daily_budget"] == 1234
    state["campaign_id"] = "1"
    target = json.loads(b.meta_step(row, cmd, state)[1]["targeting"])
    assert target["publisher_platforms"] == [platform] and target["age_min"] == 25
    assert target["interests"] == [{"id": "12"}, {"id": "23"}] and target[
        "locales"
    ] == [6]
    state.update(adset_id="2", hashes=["img"])
    creative = b.meta_step(row, cmd, state)[1]
    assert (
        creative["call_to_action_type"] == "GET_QUOTE"
        and creative["link_url"] == row["url"]
    )
    row["spend"]["period"] = "total"
    cmd.end = "2099-01-07T00:00:00Z"
    assert b.meta_setup(row, cmd)["budget"] == {"campaign_lifetime_budget": 1234}


@pytest.mark.parametrize("provider", ["google", "linkedin", "openai"])
def test_typed(row, cmd, provider):
    row["placement"] = {
        "google": "google_display",
        "linkedin": "linkedin_post",
        "openai": "chatgpt_card",
    }[provider]
    row["url"] = row["url"].replace("source=x", "source=" + provider)
    row["text"].update(
        call_to_action="Sign Up", business_name="Test", long_headline="Try it out"
    )
    if provider == "google":
        row["media_ids"] *= 2
    with pytest.raises(drafts.DraftError, match="filters"):
        b.typed_request(provider, row, cmd)
    row["targeting"] = {
        "countries": ["US"],
        "terms": "design, games" if provider == "openai" else "",
    }
    request = b.typed_request(provider, row, cmd)
    result = drafts.prepare_ad(
        drafts.AdBrief(**request["brief"]),
        {provider: drafts.AdVariant(**request["platforms"][provider])},
    )
    b.exact_variant(provider, request, result)
    v = result["preview"]["platforms"][provider]
    assert v["placement"]["budget"] == "USD 12.34/day" and v["countries"] == ["US"]
    if provider == "linkedin":
        assert (
            b.linkedin_ads._creative_fields(
                "name", "campaign", v, "owner", "account", "image"
            )["creative"]["inlineContent"]["post"]["contentCallToActionLabel"]
            == "SIGN_UP"
        )
    elif provider == "google":
        ops = b.google._operations(
            result["draft_id"], v, {"US": "geoTargetConstants/1"}, "12340000", "name"
        )
        assert (
            ops[-1]["adGroupAdOperation"]["create"]["ad"]["responsiveDisplayAd"][
                "callToActionText"
            ]
            == "Sign Up"
        )
    else:
        assert v["audience"]["context_hints"] == ["design", "games"] and v[
            "description"
        ].endswith("Sign Up")
    v["countries"] = ["CA"]
    with pytest.raises(drafts.DraftError):
        b.exact_variant(provider, request, result)
    row["spend"]["period"] = "total"
    with pytest.raises(drafts.DraftError, match="start and end" if provider == "linkedin" else "daily"):
        b.typed_request(provider, row, cmd)


@pytest.mark.anyio
async def test_board_revision_and_hosted_limits(row, cmd, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(campaign_research, "before_tool", lambda *_: None)
    monkeypatch.setattr(
        b.telos_sign_in,
        "grant",
        lambda: SimpleNamespace(scopes=[b.telos_sign_in.WRITE_SCOPE]),
    )
    record = boards.save_creative_board(
        boards.Board(
            name="Example",
            brand="example.org",
            destination_url=row["url"],
            landing_page={"site": "example.org"},
            items=[boards.BoardItem(**row)],
        )
    )
    key = record["board_id"]
    cmd.item_id = record["board"]["items"][0]["id"]
    cmd.expected_revision = record["revision"]
    with pytest.raises(drafts.DraftError, match="approved"):
        await b.transfer(key, cmd)
    updated = boards.decide(key, record["revision"], [cmd.item_id], "approved")
    with pytest.raises(boards.BoardChanged):
        await b.transfer(key, cmd)
    cmd.expected_revision = updated["revision"]
    assert b.snapshot(key, cmd)["spend"] == row["spend"]
    assert "x_post" in b.capabilities()["placements"]
    with pytest.raises(drafts.DraftError, match="Select and review"):
        await b.transfer(key, cmd.model_copy(update={"action": "launch"}))


@pytest.mark.anyio
async def test_x_wrong_cap_stops_before_link(cmd):
    state = {
        "campaign_id": "c",
        "line_id": "l",
        "line": {"daily_budget_amount_local_micro": 5000000},
    }

    async def read(name, **args):
        if name == "list_campaigns":
            return [{"id": "c", "entity_status": "DRAFT", "funding_instrument_id": "a"}]
        return [
            {
                "id": "l",
                "campaign_id": "c",
                "entity_status": "DRAFT",
                "daily_budget_amount_local_micro": 50000000,
            }
        ]

    with pytest.raises(drafts.DraftError, match="spending"):
        await b.check_x(cmd, state, read, check_filters=True)


@pytest.mark.anyio
async def test_hosted_x_inspection(row, monkeypatch):
    from campaign_mcp import x_board

    row["x_account"] = dict(account="123", ad_connection_id="personal")
    row["text"].pop("headline")

    async def read(grant, name, payload):
        assert payload["ad_connection_id"] == "personal"
        assert name == "x_ads_call_tool"
        return {
            "data": {
                "list_ads_accounts": [{"id": "123", "approval_status": "UNDER_REVIEW"}],
                "list_funding_instruments": [
                    {"id": "money", "currency": "CAD", "able_to_fund": True}
                ],
                "list_promotable_users": [
                    {"user_id": 45, "promotable_user_type": "FULL"}
                ],
            }[payload["name"]]
        }

    monkeypatch.setattr(b.ig, "_call", read)
    info = await x_board.inspect(object(), row)
    assert info["values"] == {"account": "123", "author": "45"}
    assert all(
        term in " ".join(info["issues"])
        for term in ("CAD", "USD", "UNDER_REVIEW", "headline")
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "failure", ["", "budget", "partial", "extra_ad", "destination", "resume", "line_resume", "immediate"]
)
async def test_x_hosted_launch(row, cmd, monkeypatch, failure):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from campaign_mcp import x_board
    from starlette.concurrency import run_in_threadpool

    monkeypatch.setattr(
        b.telos_sign_in,
        "grant",
        lambda: SimpleNamespace(scopes=[b.telos_sign_in.WRITE_SCOPE]),
    )
    monkeypatch.setattr(b, "snapshot", lambda *_: row)
    monkeypatch.setattr(campaign_research, "before_tool", lambda *_: None)
    monkeypatch.setattr(
        campaign_tracking,
        "run",
        lambda card, *_: dict(
            binding=campaign_tracking.binding(card),
            status="verified",
            checked=campaign_tracking.jobs._now().timestamp(),
        ),
    )
    adapter = b.ads_mcp.PLATFORMS["x"]
    monkeypatch.setattr(
        adapter, "_grant", lambda: SimpleNamespace(scopes=["ads.write", "media.write"])
    )
    writes = []
    campaign = dict(id="c", funding_instrument_id="a", entity_status="DRAFT")
    if failure in ("resume", "line_resume"):
        campaign.update(name=row["name"], currency="USD", budget_optimization="LINE_ITEM",
                        deleted=False, servable=False)
    line = {}
    criteria = []
    ads = [dict(line_item_id="l", tweet_id="p")]
    destination = {"url": row["url"]}

    def read(tool):
        return {
            "list_ads_accounts": [dict(id="12", approval_status="ACCEPTED")],
            "list_funding_instruments": [
                dict(id="a", able_to_fund=True, currency="USD")
            ],
            "list_promotable_users": [dict(user_id="42", promotable_user_type="FULL")],
            "search_targeting_locations": [
                dict(
                    country_code="US", location_type="COUNTRIES", targeting_value="usa"
                )
            ],
            "search_targeting_options": [dict(name="English", targeting_value="en")],
            "list_campaigns": [campaign],
            "list_line_items": [line] if line else [],
            "list_targeting_criteria": criteria,
            "list_cards": [
                dict(
                    card_uri="card",
                    components=[
                        dict(type="MEDIA", media_key="m"),
                        dict(
                            type="DETAILS",
                            title=row["text"]["headline"],
                            destination=destination,
                        ),
                    ],
                )
            ],
            "list_account_posts": [
                dict(id_str="p", text=row["text"]["primary_text"], card_uri="card")
            ],
            "list_promoted_posts": ads,
        }[tool]

    class Session:
        async def call_tool(self, tool, args):
            if tool.startswith(("list_", "search_")):
                data = read(tool)
            else:
                writes.append(tool)
                if failure == "line_resume" and tool == "promote_post":
                    ads.append(dict(line_item_id="l", tweet_id="p"))
                if failure in ("resume", "line_resume") and tool == "create_campaign":
                    raise TimeoutError
                if tool == "create_line_item":
                    line.update(**args, id="l", entity_status="DRAFT")
                    if failure == "line_resume":
                        line.pop("audience_expansion")
                        line.update(currency="USD", goal="LINK_CLICKS", pay_by="IMPRESSION",
                                    advertiser_user_id="42", funding_instrument_id="a",
                                    product_type="PROMOTED_TWEETS")
                        raise TimeoutError
                if tool == "batch_targeting_criteria":
                    criteria.extend(o["params"] for o in args["operations"])
                if tool == "activate_line_item" and failure != "partial":
                    line.update(entity_status="ACTIVE")
                if tool == "activate_campaign":
                    campaign.update(entity_status="ACTIVE")
                data = {
                    "create_campaign": campaign,
                    "create_line_item": line,
                    "batch_targeting_criteria": criteria,
                    "upload_ad_image": {"media_key": "m"},
                    "create_card": {"card_uri": "card"},
                    "create_ad_post": {"id_str": "p"},
                    "promote_post": ads,
                    "activate_line_item": line,
                    "activate_campaign": campaign,
                }[tool]
            return SimpleNamespace(isError=False, model_dump=lambda **_: {"data": data})

    @asynccontextmanager
    async def session(grant):
        yield Session()

    async def catalog(session):
        return [
            SimpleNamespace(
                name=name,
                annotations=SimpleNamespace(
                    readOnlyHint=name.startswith(("list_", "search_"))
                ),
            )
            for name in (
                "list_ads_accounts",
                "list_funding_instruments",
                "list_promotable_users",
                "search_targeting_locations",
                "search_targeting_options",
                "list_campaigns",
                "list_line_items",
                "list_targeting_criteria",
                "list_cards",
                "list_account_posts",
                "list_promoted_posts",
                "create_campaign",
                "create_line_item",
                "batch_targeting_criteria",
                "upload_ad_image",
                "create_card",
                "create_ad_post",
                "promote_post",
                "activate_line_item",
                "activate_campaign",
            )
        ]

    monkeypatch.setattr(adapter, "_session", session)
    monkeypatch.setattr(adapter, "_tools", catalog)
    pending = {}

    personal = "11111111-1111-1111-1111-111111111111"
    if failure == "immediate":
        failure = ""
        row["spend"]["schedule"] = dict(start="now", end="2099-02-03T12:00:00Z")
    elif not failure:
        row["spend"]["schedule"] = dict(start="2099-02-01T12:00:00Z", end="2099-02-03T12:00:00Z")
    cmd.ad_connection_id = personal
    row["x_account"] = dict(account=cmd.account, ad_connection_id=personal)

    async def hosted(grant, name, args):
        if name == "ad_connections":
            return {
                "connections": [
                    dict(
                        connection_id=personal,
                        label="Personal",
                        platform="x",
                        access="read_and_write",
                        status="connected",
                    )
                ]
            }
        if name != "ad_preview_status":
            assert args.pop("ad_connection_id") == personal
        if name == "prepare_x_ads_action":
            assert args["arguments"]["plan"]["ad_connection_id"] == personal
        if name == "x_ads_call_tool":
            return {"data": read(args["name"])}
        if name == "prepare_x_ads_action":
            result = adapter.prepare_action(**args)
            pending.update({k: result[k] for k in ("draft_id", "revision")})
            return dict(
                result,
                review_url="https://app.telosplatforms.com/distribution-factory/connect?ad_draft="
                + result["draft_id"],
            )
        if name == "ad_preview_status":
            return drafts.get_preview(**args)
        assert name == "create_approved_ad"
        return await run_in_threadpool(b.ad_creation.create_approved_ad, **args)

    monkeypatch.setattr(b.ig, "_call", hosted)
    with pytest.raises(drafts.DraftError, match="Select and review"):
        await b.transfer("host", cmd.model_copy(update={"ad_connection_id": ""}))
    for stage, action in [(x_board.BUILD, "submit"), (x_board.LAUNCH, "launch")]:
        review = await b.transfer("host", cmd)
        assert review["step"] == stage
        if not failure:
            assert review["inputs"]["start"] == row["spend"]["schedule"]["start"]
            assert review["inputs"]["end"] == row["spend"]["schedule"]["end"]
        submit = cmd.model_copy(update={"action": action, "token": review["token"]})
        with pytest.raises(drafts.DraftError, match="Approve"):
            await b.transfer("host", submit)
        drafts.approve_ad(**pending, platforms=["x"])
        with pytest.raises(drafts.DraftError, match="Select and review"):
            await b.transfer("host", submit.model_copy(update={"account": "wrong"}))
        if action == "launch":
            with pytest.raises(drafts.DraftError, match="separately"):
                await b.transfer("host", submit.model_copy(update={"action": "submit"}))
            assert len(writes) == 7
            if failure == "destination":
                destination.update(url="https://other.example")
            if failure == "budget":
                line["daily_budget_amount_local_micro"] += 1
            if failure == "extra_ad":
                ads.append(dict(line_item_id="l", tweet_id="other"))
            if failure:
                with pytest.raises(b.ads_mcp.AdsMCPError):
                    await b.transfer("host", submit)
                with pytest.raises(drafts.DraftError, match="already started"):
                    await b.transfer("host", submit)
                assert "activate_campaign" not in writes
                return
        if failure in ("resume", "line_resume"):
            with pytest.raises(b.ads_mcp.AdsMCPError, match="create_campaign"):
                await b.transfer("host", submit)
            plan = drafts.get_preview(pending["draft_id"])["preview"]["platforms"]["x"]["arguments"]["plan"]
            args = dict(plan=plan, resume=dict(draft_id=pending["draft_id"], campaign_id="c"))
            with pytest.raises(drafts.DraftError):
                x_board.prepare(stage, dict(args, plan=dict(plan, account="other")))
            saved = x_board.prepare(stage, args)
            ref = {k: saved[k] for k in ("draft_id", "revision")}
            async def recover():
                return await run_in_threadpool(b.ad_creation.create_approved_ad, **ref, provider="x")
            with pytest.raises(drafts.DraftError):
                await recover()
            drafts.approve_ad(**ref, platforms=["x"])
            line.update(id="occupied")
            with pytest.raises(b.ads_mcp.AdsMCPError):
                await recover()
            line.clear()
            if failure == "line_resume":
                with pytest.raises(b.ads_mcp.AdsMCPError, match="create_line_item"):
                    await recover()
                args = dict(plan=plan, resume=dict(draft_id=ref["draft_id"], campaign_id="c", line_id="l"))
                saved = x_board.prepare(stage, args)
                ref = {k: saved[k] for k in ("draft_id", "revision")}
                drafts.approve_ad(**ref, platforms=["x"])
                with pytest.raises(b.ads_mcp.AdsMCPError):
                    await recover()
                ads.clear()
                line.update(audience_expansion="EXPANDED")
                with pytest.raises(b.ads_mcp.AdsMCPError):
                    await recover()
                line.pop("audience_expansion")
                assert len(writes) == 2
            result = await recover()
            assert result["launch_review"]["resources"]["campaign_id"] == "c"
            assert len(writes) == 7 and writes.count("create_campaign") == 1
            assert not any(w.startswith("activate") for w in writes)
            return
        result = await b.transfer("host", submit)
        if action == "submit":
            assert not result["done"] and not result["active"] and len(writes) == 7
    assert result["active"] and result["done"]
    assert (await b.transfer("host", submit))["active"]
    assert writes[7:] == ["activate_line_item", "activate_campaign"]


@pytest.mark.anyio
async def test_hosted_http_x_review_is_owner_bound(tmp_path, row, cmd, monkeypatch):
    import base64
    import time
    import uuid
    from campaign_mcp import reporting_http, x_board

    key = "test-service-only-" * 3
    owner = str(uuid.uuid4())
    app = reporting_http.create_app(key, state_root=tmp_path / "remote")
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
        "X-Campaign-Grants": base64.urlsafe_b64encode(
            json.dumps(
                {
                    "x": dict(
                        access_token="fixture",
                        expires_at=time.time() + 600,
                        scopes=["ads.read"],
                    )
                }
            ).encode()
        ).decode(),
    }
    async with (
        app.app.router.lifespan_context(app.app),
        b.httpx.AsyncClient(
            transport=b.httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):

        async def call(name, args, actor=owner):
            response = await client.post(
                "/mcp",
                headers={**headers, "X-Campaign-Owner": actor},
                json=dict(
                    jsonrpc="2.0",
                    id=1,
                    method="tools/call",
                    params=dict(name=name, arguments=args),
                ),
            )
            result = response.json()["result"]
            if result.get("isError"):
                return result
            return result.get("structuredContent") or json.loads(
                result["content"][0]["text"]
            )

        image = await call(
            "upload_ad_image",
            dict(
                upload_id="fixture",
                content_base64="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR6YAAAAASUVORK5CYII=",
            ),
        )
        row["media_ids"] = [image["image_id"]]
        plan = x_board.plan("board", cmd, row)
        payload = dict(tool=x_board.BUILD, arguments=dict(plan=plan))
        draft = await call("prepare_x_ads_action", payload)
        assert draft["preview"]["platforms"]["x"] == payload
        ref = dict(draft_id=draft["draft_id"], revision=draft["revision"])
        assert (await call("create_approved_ad", dict(ref, provider="x")))["isError"]
        approval = dict(ref, platforms=["x"])
        assert (await call("approve_ad_revision", approval, str(uuid.uuid4())))[
            "isError"
        ]
        assert (await call("approve_ad_revision", approval))["approved_platforms"] == [
            "x"
        ]
        assert (
            await call(
                "prepare_x_ads_action",
                dict(
                    tool=x_board.LAUNCH,
                    arguments=dict(plan=plan, build_id=ref["draft_id"]),
                ),
            )
        )["isError"]


@pytest.mark.anyio
async def test_x_selector_per_campaign(row, monkeypatch):
    from types import SimpleNamespace

    grant = SimpleNamespace(scopes=[b.telos_sign_in.WRITE_SCOPE])
    monkeypatch.setattr(b.telos_sign_in, "grant", lambda: grant)
    ids = {
        "Default": "00000000-0000-0000-0000-000000000000",
        "Personal": "11111111-1111-1111-1111-111111111111",
    }

    async def gateway(_, name, args):
        if name == "ad_connections":
            return {
                "connections": [
                    dict(
                        platform="x",
                        connection_id=cid,
                        label=label,
                        status="connected",
                        access="read_and_write",
                    )
                    for label, cid in ids.items()
                ]
            }
        assert name == "x_ads_call_tool" and args["name"] == "list_ads_accounts"
        personal = args["ad_connection_id"] == ids["Personal"]
        return {
            "data": [
                dict(
                    id="saad" if personal else "org",
                    name="Saad" if personal else "Telos",
                    approval_status="ACCEPTED" if personal else "UNDER_REVIEW",
                )
            ]
        }

    monkeypatch.setattr(b.ig, "_call", gateway)

    def make():
        return boards.save_creative_board(
            boards.Board(name="X", brand="example.org", items=[boards.BoardItem(**row)])
        )

    board = make()
    other = make()
    key = board["board_id"]
    item = board["board"]["items"][0]["id"]
    rev = boards.decide(key, board["revision"], [item], "approved")["revision"]
    cmd = b.Command(item_id=item, expected_revision=rev, action="accounts")
    assert len((await b.transfer(key, cmd))["accounts"]) == 2
    cmd = cmd.model_copy(
        update=dict(
            action="select_account", account="saad", ad_connection_id=ids["Personal"]
        )
    )
    with pytest.raises(drafts.DraftError, match="unavailable"):
        await b.transfer(key, cmd.model_copy(update={"account": "org"}))
    saved = await b.transfer(key, cmd)
    assert saved["board"]["items"][0]["status"] == "proposed"
    assert (
        boards.get_creative_board(key)["board"]["items"][0]["x_account"]["label"]
        == "Personal"
    )
    assert (
        "x_account"
        not in boards.get_creative_board(other["board_id"])["board"]["items"][0]
    )
    with pytest.raises(boards.BoardChanged):
        await b.transfer(key, cmd)
    del ids["Personal"]
    from campaign_mcp.x_board import check_connection

    with pytest.raises(drafts.DraftError, match="Reconnect"):
        await check_connection(grant, cmd.ad_connection_id)


def test_lifetime_dates_survive_preview(row, cmd):
    window = {"start": cmd.start, "end": "2099-01-04T00:00:00Z"}
    row.update(placement="linkedin_post", targeting={"countries": ["CA"]})
    row["spend"].update(currency="CAD", amount_minor=7000, period="total", schedule=window)
    row["text"]["call_to_action"] = "Learn More"
    request = b.typed_request("linkedin", row, cmd)
    result = drafts.prepare_ad(drafts.AdBrief(**request["brief"]),
                               {"linkedin": drafts.AdVariant(**request["platforms"]["linkedin"])})
    b.exact_variant("linkedin", request, result)
    plan = result["preview"]["platforms"]["linkedin"]["placement"]
    assert plan["schedule"] == window
    delivery = b.linkedin_ads._delivery(plan, "CAD", {"start": 0})
    assert delivery == {"totalBudget": {"amount": "70.00", "currencyCode": "CAD"},
                        "runSchedule": {"start": 4070908800000, "end": 4071168000000}}
    with pytest.raises(b.linkedin_ads.LinkedInAdsError):
        b.linkedin_ads._delivery(plan, "CAD", {"start": 0, "end": 1})
    with pytest.raises(b.linkedin_ads.LinkedInAdsError):
        b.linkedin_ads._delivery(dict(plan, schedule=None), "CAD", {"start": 0})
    with pytest.raises(b.linkedin_ads.LinkedInAdsError):
        b.linkedin_ads._verify_campaign(dict(delivery, runSchedule={}), delivery, window)
    for provider in ("google", "openai"):
        with pytest.raises(drafts.DraftError, match="manual setup"):
            b.typed_request(provider, row, cmd)


def test_right_away_budget_and_expiry(cmd, monkeypatch):
    monkeypatch.setattr(b.linkedin_ads, "time", lambda: 2000)
    window = drafts.Schedule(start="now", end="2099-01-04T00:00:00Z").model_dump(mode="json")
    placement = dict(schedule=window, budget="CAD 70 total")
    result = b.linkedin_ads._delivery(placement, "CAD", {"start": 0})
    assert result["runSchedule"] == {"start": 2000000, "end": 4071168000000}
    assert result["totalBudget"]["amount"] == "70"
    cmd.start = "now"
    cmd.end = "2000-01-01T00:00:00Z"
    with pytest.raises(drafts.DraftError):
        b.schedule(cmd, True)
    with pytest.raises(b.linkedin_ads.LinkedInAdsError):
        b.linkedin_ads._delivery(placement, "CAD", {"start": 4071168000000})


@pytest.mark.anyio
async def test_separate_paid_launch(row,cmd,monkeypatch):
    row.update(placement="linkedin_post", targeting={"countries":["CA"], "language":"English"})
    row["spend"].update(currency="CAD", amount_minor=7000, period="total",
                        schedule={"start":"now","end":"2099-01-04T00:00:00Z"})
    row["text"]["call_to_action"]="Get Quote"
    cmd.review_launch=True
    monkeypatch.setattr(b.telos_sign_in,"grant",lambda:None)
    monkeypatch.setattr(b,"snapshot",lambda *_:row)
    monkeypatch.setattr(campaign_research,"before_tool",lambda *_:None)
    monkeypatch.setattr(b,"verify_plan",lambda *_:{"tracking_check":{"status":"verified"}})
    writes=[]
    def build(*args,**kwargs):
        writes.append("paused")
        return dict(campaign="123",ad="456",campaign_status="PAUSED")
    def activate(variant,args,claim):
        assert args["placement"]["budget"] == "CAD 70.00 total"
        claim()
        writes.append("enabled")
        return dict(campaign="123",active=True)
    monkeypatch.setattr(b.linkedin_ads,"create_paused_ad",build)
    monkeypatch.setattr(b.linkedin_ads,"enable_reviewed",activate)
    review=await b.transfer("board",cmd)
    cmd.action="submit"
    cmd.token=review["token"]
    assert (await b.transfer("board",cmd))["staged"]
    cmd.action="prepare"
    final=await b.transfer("board",cmd)
    assert final["step"]=="enable_reviewed_campaign"
    cmd.action="launch"
    with pytest.raises(drafts.DraftError,match="Review this step"):
        await b.transfer("board",cmd)
    assert writes==["paused"]
    cmd.token=final["token"]
    assert (await b.transfer("board",cmd))["active"]
    assert (await b.transfer("board",cmd))["active"]
    assert writes==["paused","enabled"]


@pytest.mark.parametrize("provider", ["google", "openai"])
@pytest.mark.anyio
async def test_display_launch_review(row, cmd, monkeypatch, provider):
    row.update(placement="google_display" if provider=="google" else "chatgpt_card", targeting={"countries":["US"]})
    if provider=="google":
        with drafts._database() as db:
            row["media_ids"].append(drafts._save_image(db,b"\x89PNG\r\n\x1a\nsquare")["image_id"])
        row["text"].update(business_name="Company",long_headline="Start today")
    adapter=b.google if provider=="google" else b.openai_ads
    monkeypatch.setattr(b.telos_sign_in,"grant",lambda:None)
    monkeypatch.setattr(b,"snapshot",lambda *_:row)
    monkeypatch.setattr(campaign_research,"before_tool",lambda *_:None)
    monkeypatch.setattr(b,"verify_plan",lambda *_:{"tracking_check":{"status":"verified"}})
    monkeypatch.setattr(adapter,"create_paused_ad",lambda *a,**kw:dict(campaign_id="1",ad_id="2",ad_group_id="3",status="paused"))
    def activate(variant,args,claim):
        assert args["placement"]["budget"] == "USD 12.34/day"
        claim()
        return dict(campaign="1",active=True)
    monkeypatch.setattr(adapter,"enable_reviewed",activate)
    cmd.review_launch=True
    cmd.token=(await b.transfer("board",cmd))["token"]
    cmd.action="submit"
    assert (await b.transfer("board",cmd))["staged"]
    cmd.action="prepare"
    cmd.token=(await b.transfer("board",cmd))["token"]
    cmd.action="launch"
    assert (await b.transfer("board",cmd))["active"]


def test_meta_feed_launch_receipts(row,cmd,monkeypatch):
    from campaign_mcp import meta_launch as meta
    row.update(placement="facebook_post",targeting={"countries":["US"],"age_min":23})
    row["text"]["call_to_action"]="Learn More"
    state=b.meta_setup(row,cmd)
    state["hashes"]=["a"*32]
    for num,key in enumerate(("campaign_id","adset_id","creative_id","ad_id"),1):
        tool,arguments=b.meta_step(row,cmd,state)
        variant=dict(tool=tool,arguments=arguments)
        preview=drafts.save_proposal("meta",variant)
        ref=dict(draft_id=preview["draft_id"],revision=preview["revision"])
        meta.remember(**ref,variant=variant,result={key:str(num)})
        state[key]=str(num)
    launch=meta.prepare_feed_launch(**ref,currency="USD",provider="meta")["launch_review"]
    drafts.approve_ad(**launch,platforms=["meta"],require_pending=True)
    live=[dict(id="1",objective="OUTCOME_TRAFFIC",daily_budget={"unit":"USD","value":"12.34"}),
          dict(id="2",campaign_id="1",optimization_goal="LANDING_PAGE_VIEWS",targeting=state["audience"],**state["dates"]),
          dict(id="4",adset_id="2",campaign_id="1",creative_id="3")]
    for obj in live:
        obj["status"]="PAUSED"
    writes=[]
    def call(name,read_only,entity_id,entity_type):
        assert name=="ads_activate_entity" and not read_only
        writes.append(entity_id)
        next(o for o in live if o["id"]==entity_id)["status"]="ACTIVE"
    monkeypatch.setattr(meta,"_request",lambda *_:call)
    monkeypatch.setattr(meta,"_entities",lambda *_:live)
    live[0]["daily_budget"]["value"]="100"
    with pytest.raises(drafts.DraftError,match="budget"):
        b.delivery_launch.launch_approved_delivery(**launch,provider="meta")
    assert not writes
    live[0]["daily_budget"]["value"]="12.34"
    assert b.delivery_launch.launch_approved_delivery(**launch,provider="meta")["active"]
    assert writes==["4","2","1"]


@pytest.mark.anyio
async def test_one_paid_confirmation_for_exact_campaign(row,cmd,monkeypatch):
    row.update(placement="linkedin_post",targeting={"countries":["CA"]})
    row["spend"].update(currency="CAD",amount_minor=7000,period="total",schedule={"start":"now","end":"2099-01-02T05:10:00Z"})
    row["text"]["call_to_action"]="Get Quote"
    cmd.paid_launch=cmd.review_launch=True
    monkeypatch.setattr(b.telos_sign_in,"grant",lambda:None)
    monkeypatch.setattr(b,"snapshot",lambda *_:row)
    monkeypatch.setattr(campaign_research,"before_tool",lambda *_:None)
    monkeypatch.setattr(b,"verify_plan",lambda *_:{"tracking_check":{"status":"verified"}})
    writes=[]
    def create(draft_id,revision,submit_for_review):
        assert submit_for_review is True
        writes.append("create")
        return dict(campaign="123",ad="456",campaign_status="PAUSED")
    def enable(variant,args,claim):
        assert args["placement"]["budget"]=="CAD 70.00 total"
        assert args["campaign"]=="123"
        claim()
        writes.append("enable")
        return dict(active=True,campaign="123",ad="456",serving=False,review_status="PENDING")
    monkeypatch.setattr(b.linkedin_ads,"create_paused_ad",create)
    monkeypatch.setattr(b.linkedin_ads,"enable_reviewed",enable)
    review=await b.transfer("test",cmd)
    assert review["step"]=="prepare_paid_campaign" and not review["authorized"]
    state=json.loads(b.store(json.dumps(["test",cmd.item_id,cmd.expected_revision]),None))
    ref=state["pending"]
    with pytest.raises(drafts.DraftError,match="Explicitly"):
        drafts.approve_ad(**ref,platforms=["linkedin"])
    with pytest.raises(drafts.DraftError,match="Approve"):
        b.delivery_launch.launch_paid_campaign(**ref,provider="linkedin")
    cmd.token=review["token"]
    cmd.action="submit"
    with pytest.raises(drafts.DraftError):
        await b.transfer("test",cmd)
    assert not writes
    cmd.action="launch"
    result=await b.transfer("test",cmd)
    assert result["active"] and not result["serving"] and result["status"]=="PENDING"
    assert (await b.transfer("test",cmd))["done"]
    with pytest.raises(drafts.DraftError,match="already attempted"):
        drafts.approve_ad(**ref,platforms=["linkedin"],approve_paid_launch=True)
    assert writes==["create","enable"]


@pytest.mark.anyio
@pytest.mark.parametrize("edit", [False, True])
async def test_hosted_paid_upgrade_and_check(row,cmd,monkeypatch,edit):
    from types import SimpleNamespace
    grant=SimpleNamespace(scopes={b.telos_sign_in.WRITE_SCOPE})
    monkeypatch.setattr(b.telos_sign_in,"grant",lambda:grant)
    monkeypatch.setattr(b,"snapshot",lambda *_:row)
    monkeypatch.setattr(campaign_research,"before_tool",lambda *_:None)
    monkeypatch.setattr(b,"verify_plan",lambda *_:{"tracking_check":{"status":"broken"}})
    row.update(placement="linkedin_post",targeting={"countries":["CA"]})
    row["spend"].update(currency="CAD",amount_minor=7000,period="total",schedule={"start":"now","end":"2099-01-02T05:10:00Z"})
    row["text"]["call_to_action"]="Get Quote"
    async def modes(*a): return True, True
    monkeypatch.setattr(b.board_launch,"launch_modes",modes)
    launches=[]
    async def call(g,name,args):
        assert g==grant
        if name in ("prepare_paid_campaign","prepare_ad"):
            fn=b.delivery_launch.prepare_paid_campaign if name=="prepare_paid_campaign" else drafts.prepare_ad
            r=fn(drafts.AdBrief(**args["brief"]),{"linkedin":drafts.AdVariant(**args["platforms"]["linkedin"])})
            return dict(r,review_url="https://app.telosplatforms.com/distribution-factory/connect?ad_draft="+r["draft_id"])
        if name=="ad_preview_status":
            return drafts.get_preview(**args)
        if name=="linkedin_ads_check_launch_settings":
            assert args["budget"]=="CAD 70.00 total"
            return {"verified":True}
        if name=="df_board_confirm_spend":
            assert args["provider"]=="linkedin"
            if "code" not in args:
                return {"sent":True}
            assert args["code"]=="12345678"
            drafts.approve_ad(args["draft_id"],args["revision"],["linkedin"],approve_paid_launch=True)
            return {"authorized":True}
        assert name=="launch_paid_campaign"
        launches.append(args)
        return {"campaign":"123","ad":"456","active":True,"review_status":"PENDING","serving":False}
    monkeypatch.setattr(b.ig,"_call",call)
    cmd.review_launch=True
    old=await b.transfer("test",cmd)
    cmd.paid_launch=True
    review=await b.transfer("test",cmd)
    assert review["review"]!=old["review"] and review["tracking"]=="broken"
    cmd.action="options"
    assert (await b.transfer("test",cmd))["pending_paid"]
    cmd.action="prepare"
    assert (await b.transfer("test",cmd))["token"]==review["token"]
    cmd.token=review["token"]
    cmd.action="authorization"
    assert not (await b.transfer("test",cmd))["authorized"]
    cmd.action="launch"
    with pytest.raises(drafts.DraftError,match="Approve"):
        await b.transfer("test",cmd)
    assert not launches
    cmd.action="send_code"
    assert (await b.transfer("test",cmd))=={"sent":True}
    cmd.action="confirm_spend"
    with pytest.raises(drafts.DraftError,match="eight-digit"):
        await b.transfer("test",cmd)
    confirmation=cmd.model_copy(update={"code":"12345678"})
    assert "code" not in confirmation.model_dump()
    assert (await b.transfer("test",confirmation))=={"authorized":True}
    assert not launches
    cmd.action="authorization"
    assert (await b.transfer("test",cmd))["authorized"]
    assert not launches
    if edit:
        cmd.action="edit_review"
        with pytest.raises(drafts.DraftError, match="review has changed"):
            await b.transfer("test",cmd.model_copy(update={"token":"other"}))
        assert (await b.transfer("test",cmd))["detached"]
        stale=cmd.model_copy(update={"action":"launch"})
        with pytest.raises(drafts.DraftError):
            await b.transfer("test",stale)
        cmd.action="prepare"
        cmd.group="55"
        fresh=await b.transfer("test",cmd)
        assert fresh["token"]!=review["token"] and not fresh["authorized"]
        assert fresh["inputs"]["group"]=="55"
        with pytest.raises(drafts.DraftError):
            await b.transfer("test",stale)
        assert not launches
        return
    cmd.action="launch"
    assert (await b.transfer("test",cmd))["done"]
    assert (await b.transfer("test",cmd))["done"]
    assert len(launches)==1

    cmd.action="edit_review"
    with pytest.raises(drafts.DraftError,match="already started"):
        await b.transfer("test",cmd)
