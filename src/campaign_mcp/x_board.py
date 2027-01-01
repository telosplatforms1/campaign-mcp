"""Two independently reviewed X operations. Only the second can spend."""

import asyncio
import json
from datetime import datetime
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from . import boards, drafts
from .drafts import DraftError

BUILD = "build_x_website_draft"
LAUNCH = "launch_x_website_campaign"


class Plan(BaseModel, extra="forbid"):
    board_id: str
    revision: str
    item_id: str
    account: str
    ad_connection_id: str = Field(
        default="", pattern=r"^(?:[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})?$"
    )
    funding: str
    author: str
    start: str
    end: str
    daily_cap_minor: int | None
    name: str
    image: str = Field(pattern=r"^[0-9a-f]{64}$")
    headline: str = Field(min_length=1, max_length=70)
    post: str = Field(min_length=1, max_length=280)
    destination_url: str
    spend: boards.SpendPlan
    targeting: boards.AudiencePlan
    hook: str

    def unpack(self):
        from .board_delivery import Command

        cmd = Command(
            action="prepare",
            expected_revision=self.revision,
            **self.model_dump(
                include={
                    "item_id",
                    "ad_connection_id",
                    "account",
                    "funding",
                    "author",
                    "start",
                    "end",
                    "daily_cap_minor",
                }
            ),
        )
        row = dict(
            placement="x_post",
            name=self.name,
            media_ids=[self.image],
            text=dict(headline=self.headline, primary_text=self.post),
            url=self.destination_url,
            spend=self.spend.model_dump(mode="json"),
            targeting=self.targeting.model_dump(),
            hook=self.hook,
        )
        return cmd, row


def plan(board_id, cmd, row):
    return Plan(
        board_id=board_id,
        revision=cmd.expected_revision,
        name=row["name"],
        image=row["media_ids"][0],
        headline=row["text"]["headline"],
        post=row["text"]["primary_text"],
        destination_url=row["url"],
        spend=row["spend"],
        targeting=row["targeting"],
        hook=row["hook"],
        **cmd.model_dump(
            include={
                "item_id",
                "ad_connection_id",
                "account",
                "funding",
                "author",
                "start",
                "end",
                "daily_cap_minor",
            }
        ),
    ).model_dump(mode="json")


def receipt(key, *, save=None, claim=False):
    # This lives on the executor, never trust client-supplied X IDs.
    with drafts._database() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS x_builds (id TEXT PRIMARY KEY, result TEXT, claimed INTEGER DEFAULT 0)"
        )
        if save is not None:
            db.execute(
                "INSERT INTO x_builds(id,result) VALUES (?,?)", (key, json.dumps(save))
            )
            return
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT result FROM x_builds WHERE id=? AND claimed=0", (key,)
        ).fetchone()
        if not row:
            raise DraftError("No unspent X draft. Check X before retrying.")
        if claim:
            db.execute("UPDATE x_builds SET claimed=1 WHERE id=?", (key,))
        return json.loads(row[0])


class Recovery(BaseModel, extra="forbid"):
    draft_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    campaign_id: str = Field(pattern=r"^[a-z0-9]{1,32}$")
    line_id: str | None = Field(default=None, pattern=r"^[a-z0-9]{1,32}$")


def recovery(args):
    r = Recovery.model_validate(args["resume"])
    old = drafts.get_preview(r.draft_id)["preview"]["platforms"]["x"]
    expected = {"plan": args["plan"]}
    if r.line_id:
        prior = Recovery.model_validate(old["arguments"]["resume"])
        if prior.line_id or prior.campaign_id != r.campaign_id:
            raise DraftError("Campaign changed during X recovery.")
        expected["resume"] = old["arguments"]["resume"]
    if old != {"tool": BUILD, "arguments": expected}:
        raise DraftError("Review the original X plan and account.")
    with drafts._database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS x_build_attempts (id TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS x_builds (id TEXT PRIMARY KEY, result TEXT, claimed INTEGER DEFAULT 0)")
        if not db.execute(
            "SELECT id FROM x_build_attempts WHERE id=? EXCEPT SELECT id FROM x_builds",
            (r.draft_id,),
        ).fetchone():
            raise DraftError("Only an incomplete X draft can be recovered.")
    return r


async def empty_campaign(p, r, read):
    query = dict(account_id=p.account, campaign_ids=r.campaign_id, with_draft=True)
    rows = await read("list_campaigns", **query)
    expected = dict(id=r.campaign_id, name=p.name, entity_status="DRAFT",
                    funding_instrument_id=p.funding, currency=p.spend.currency,
                    budget_optimization="LINE_ITEM", deleted=False, servable=False)
    if (len(rows) != 1 or any(rows[0].get(k) != v for k, v in expected.items())
            or (not r.line_id and await read("list_line_items", **query))):
        raise DraftError("X did not confirm an empty, matching inactive campaign.")


def prepare(tool, args):
    p = Plan.model_validate(args["plan"])
    url = urlsplit(p.destination_url)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.fragment
    ):
        raise DraftError("Use a public HTTPS destination.")
    with drafts._database() as db:
        drafts._image(db, p.image)
    if tool == BUILD:
        if args.keys() == {"plan", "resume"} and p.ad_connection_id:
            recovery(args)
        elif args.keys() != {"plan"}:
            raise DraftError("Review only the X draft first.")
    elif args != receipt(args["build_id"]):
        raise DraftError("X launch details differ from the saved draft.")
    return drafts.save_proposal("x", {"tool": tool, "arguments": args}, p.hook)


async def eligible(read, account):
    accounts = await read("list_ads_accounts")
    match = [a for a in accounts if a["id"] == account and not a.get("deleted")]
    if len(match) != 1 or match[0].get("approval_status") != "ACCEPTED":
        status = match[0].get("approval_status") if match else "unavailable"
        raise DraftError(
            f"X account status: {status}. X must approve the account before launch."
        )


async def verify_line(cmd, state, read, active=False, *, check_filters):
    from .board_delivery import check_x

    await check_x(cmd, state, read, check_filters=check_filters, active_line=active)
    rows = await read(
        "list_line_items",
        account_id=cmd.account,
        campaign_ids=state["campaign_id"],
        with_draft=True,
    )
    if len(rows) != 1 or rows[0]["id"] != state["line_id"]:
        raise DraftError("The X campaign must contain only the reviewed ad group.")
    line = rows[0]
    for key in ("objective", "bid_strategy", "standard_delivery", "placements"):
        actual = line.get(key)
        if actual != state["line"][key] and actual != [state["line"][key]]:
            raise DraftError(f"X changed {key}. Review the draft again.")
    for key in ("start_time", "end_time"):
        if (datetime.fromisoformat(line[key]) if line.get(key) else None) != (
            datetime.fromisoformat(state["line"][key])
            if state["line"].get(key)
            else None
        ):
            raise DraftError("X changed the schedule.")
    return line


async def verify(cmd, state, read, plan, active=False):
    await verify_line(cmd, state, read, active, check_filters=True)
    ads = await read(
        "list_promoted_posts", account_id=cmd.account, line_item_ids=state["line_id"]
    )
    if (
        len(ads) != 1
        or str(ads[0]["tweet_id"]) != state["post_id"]
        or ads[0]["line_item_id"] != state["line_id"]
        or ads[0].get("deleted")
    ):
        raise DraftError("X did not confirm the exact promoted post.")

    cards = await read(
        "list_cards", account_id=cmd.account, card_uris=state["card_uri"]
    )
    if (
        len(cards) != 1
        or cards[0].get("card_uri") != state["card_uri"]
        or cards[0].get("deleted")
    ):
        raise DraftError("X could not verify the website card.")
    components = cards[0].get("components", [])
    if (
        len(components) != 2
        or components[0].get("type") != "MEDIA"
        or components[0].get("media_key") != state["media_key"]
        or components[1].get("type") != "DETAILS"
        or components[1].get("title") != plan.headline
        or components[1].get("destination", {}).get("url") != plan.destination_url
    ):
        raise DraftError("X returned a different image, headline or destination.")
    posts = await read(
        "list_account_posts",
        account_id=cmd.account,
        user_id=cmd.author,
        tweet_ids=state["post_id"],
        tweet_type="PUBLISHED",
        timeline_type="NULLCAST",
    )
    if (
        len(posts) != 1
        or str(posts[0].get("id_str") or posts[0].get("id")) != state["post_id"]
        or (posts[0].get("full_text") or posts[0].get("text")) != plan.post
        or (posts[0].get("card_uri") or (posts[0].get("card") or {}).get("uri"))
        != state["card_uri"]
    ):
        raise DraftError("X could not verify the promoted post and website card.")


async def unconfigured_line(cmd, state, read, p):
    line = await verify_line(cmd, state, read, check_filters=False)
    expected = dict(name=p.name, currency=p.spend.currency, goal="LINK_CLICKS",
                    pay_by="IMPRESSION", advertiser_user_id=p.author,
                    funding_instrument_id=p.funding, product_type="PROMOTED_TWEETS")
    if any(str(line.get(k)) != v for k, v in expected.items()):
        raise DraftError("X ad group no longer matches the approved plan.")
    for tool in ("list_targeting_criteria", "list_promoted_posts"):
        if await read(tool, account_id=cmd.account, line_item_ids=state["line_id"]):
            raise DraftError("X ad group already has targeting or ads.")


async def execute(adapter, ref, action):
    from . import board_delivery as b
    from .board_instagram import _unpack

    args = action["arguments"]
    p = Plan.model_validate(args["plan"])
    cmd, row = p.unpack()
    launch = action["tool"] == LAUNCH
    grant = adapter._grant()
    if "ads.write" not in grant.scopes or not {"media", "media.write"}.intersection(
        grant.scopes
    ):
        raise DraftError("Connect X with ad management access.")
    async with adapter._session(grant) as session:
        catalog = {tool.name: tool for tool in await adapter._tools(session)}

        async def call(tool, payload, read_only=False):
            if tool not in catalog or b.ads_mcp._read_only(catalog[tool]) != read_only:
                raise DraftError(f"X did not confirm access to {tool}.")
            result = await session.call_tool(tool, payload)
            if result.isError:
                raise DraftError(
                    f"X could not confirm {tool}. Check the account before retrying."
                )
            value = _unpack(
                result.model_dump(mode="json", by_alias=True, exclude_none=True)
            )
            if value.get("errors") or value.get("error"):
                raise DraftError(
                    f"X rejected {tool}. Check the account before retrying."
                )
            return value

        async def read(tool, **payload):
            value = await call(tool, payload, True)
            if value.get("next_cursor") or not isinstance(value.get("data"), list):
                raise DraftError("X returned incomplete account details.")
            return value["data"]

        await eligible(read, cmd.account)
        state = await b.x_setup(row, cmd, read)
        state["line"].update(bid_strategy="AUTO", standard_delivery=True)
        if launch:
            if cmd.start == "now":
                # The paused line already has a concrete timestamp. Verify it against
                # the saved build receipt instead of recomputing it at launch.
                state["line"]["start_time"] = args["line"]["start_time"]
            if args != receipt(args["build_id"]) or args["line"] != state["line"]:
                raise DraftError("Review the exact X draft before launching.")
            state.update(args["resources"])
            await verify(cmd, state, read, p)
        resume = None
        if not launch and "resume" in args:
            resume = recovery(args)
            await empty_campaign(p, resume, read)
            state["campaign_id"] = resume.campaign_id
            if resume.line_id:
                state["line_id"] = resume.line_id
                await unconfigured_line(cmd, state, read, p)
        # Bind the destination check to this exact one-use Telos approval.
        b.verify_plan(p.board_id, cmd, row, "x", ref)
        if drafts.use_approval(**ref, platform="x") != action:
            raise DraftError("X approval changed.")
        if not launch:
            with drafts._database() as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS x_build_attempts (id TEXT PRIMARY KEY)"
                )
                if not db.execute(
                    "INSERT OR IGNORE INTO x_build_attempts VALUES(?)",
                    (ref["draft_id"],),
                ).rowcount:
                    raise DraftError(
                        "X draft already attempted. Check X before retrying."
                    )
                if resume and resume.line_id:
                    db.execute("CREATE TABLE IF NOT EXISTS x_line_recoveries (source TEXT PRIMARY KEY, account TEXT, line TEXT, UNIQUE(account,line))")
                    if not db.execute(
                        "INSERT OR IGNORE INTO x_line_recoveries VALUES (?,?,?)",
                        (resume.draft_id, cmd.account, resume.line_id),
                    ).rowcount:
                        raise DraftError("Ad group recovery already attempted. Check X.")
                elif resume:
                    db.execute("CREATE TABLE IF NOT EXISTS x_recoveries (source TEXT PRIMARY KEY, account TEXT, campaign TEXT, UNIQUE(account,campaign))")
                    if not db.execute(
                        "INSERT OR IGNORE INTO x_recoveries VALUES (?,?,?)",
                        (resume.draft_id, cmd.account, resume.campaign_id),
                    ).rowcount:
                        raise DraftError("Recovery already attempted. Check X.")
            for _ in range(7):
                tool, payload = b.x_step(row, cmd, state)
                if tool in ("batch_targeting_criteria", "promote_post"):
                    await b.check_x(
                        cmd, state, read, check_filters=tool == "promote_post"
                    )
                if tool == "create_ad_post" and resume and resume.line_id:
                    payload.update(name="Ad 1", conversation_settings="MENTIONED_USERS")
                if tool == "create_line_item":
                    for key in ("start_time", "end_time"):
                        if key in payload:
                            payload[key] = payload[key].replace(".000Z", "Z")
                try:
                    result = await call(tool, payload)
                    data = result.get("data")
                    if (tool not in ("batch_targeting_criteria", "promote_post")
                            and isinstance(data, list) and len(data) == 1):
                        result = dict(result, data=data[0])
                    b.record_x(state, tool, result)
                except Exception as exc:
                    raise b.ads_mcp.AdsMCPError(
                        f"X draft stopped at {tool}. Check X before retrying."
                    ) from exc
                if state.get("finished"):
                    break
            if not state.get("finished"):
                raise DraftError("X did not finish the draft.")
            await verify(cmd, state, read, p)
            review = dict(
                plan=args["plan"],
                build_id=ref["draft_id"],
                line=state["line"],
                resources={
                    k: state[k]
                    for k in (
                        "campaign_id",
                        "line_id",
                        "card_uri",
                        "post_id",
                        "media_key",
                    )
                },
            )
            receipt(ref["draft_id"], save=review)
            return {"launch_review": review}

        receipt(args["build_id"], claim=True)
        # The campaign remains DRAFT while the child changes. Never retry an uncertain write.
        for tool, key in (
            ("activate_line_item", "line_item_id"),
            ("activate_campaign", "campaign_id"),
        ):
            ident = state["line_id" if key == "line_item_id" else "campaign_id"]
            result = await call(tool, {"account_id": cmd.account, key: ident})
            data = result.get("data") or {}
            if data.get("id") != ident or data.get("entity_status") != "ACTIVE":
                raise DraftError("X activation unconfirmed. Check X before retrying.")
            if key == "line_item_id":
                await verify(cmd, state, read, p, active=True)
        return {"campaign": state["campaign_id"], "active": True}


async def inspect(grant, row):
    """Only suggest IDs when there is exactly one eligible option."""
    from . import board_instagram as ig

    selected = row["x_account"]

    async def read(name, **args):
        response = ig._unpack(
            await ig._call(
                grant,
                "x_ads_call_tool",
                {
                    "name": name,
                    "arguments": args,
                    "ad_connection_id": selected["ad_connection_id"],
                },
            )
        )
        if (
            response.get("errors")
            or response.get("next_cursor")
            or not isinstance(response.get("data"), list)
        ):
            raise DraftError("Check X account details in Connectors.")
        return response["data"]

    issues = []
    values = {}
    if not row["text"].get("headline"):
        issues.append("Add a website card headline and reapprove the creative.")
    accounts = [
        a
        for a in await read("list_ads_accounts")
        if not a.get("deleted") and a["id"] == selected["account"]
    ]
    if len(accounts) != 1:
        raise DraftError("The selected X account is unavailable.")
    if len(accounts) == 1:
        account = accounts[0]
        values["account"] = account["id"]
        if account.get("approval_status") != "ACCEPTED":
            issues.append(
                f"X account status: {account.get('approval_status', 'unknown')}. Launch requires X approval."
            )
        sources = [
            f
            for f in await read("list_funding_instruments", account_id=account["id"])
            if f.get("able_to_fund") and not f.get("deleted")
        ]
        currency = row["spend"]["currency"]
        matches = [f for f in sources if f["currency"] == currency]
        if len(matches) == 1:
            values["funding"] = matches[0]["id"]
        if not matches:
            available = ", ".join(sorted({f["currency"] for f in sources})) or "none"
            issues.append(
                f"Approved budget is {currency}. Available funding currencies: {available}. Review the budget before proceeding."
            )
        users = [
            u
            for u in await read("list_promotable_users", account_id=account["id"])
            if not u.get("deleted") and u["promotable_user_type"] == "FULL"
        ]
        if len(users) == 1:
            values["author"] = str(users[0]["user_id"])
    return {"values": values, "issues": issues}


async def connections(grant):
    from . import board_instagram as ig

    data = await ig._call(grant, "ad_connections", {"platforms": ["x"]})
    return {
        c["connection_id"]: c["label"]
        for c in data["connections"]
        if c["platform"] == "x"
        and c["status"] == "connected"
        and c["access"] == "read_and_write"
        and c.get("connection_id")
    }


async def check_connection(grant, cid):
    if not cid or cid not in await connections(grant):
        raise DraftError("Reconnect the selected X sign-in with ad management access.")


async def account_options(grant, only=None):
    from . import board_instagram as ig

    available = await connections(grant)

    async def options(cid, label):
        try:
            payload = ig._unpack(
                await ig._call(
                    grant,
                    "x_ads_call_tool",
                    dict(ad_connection_id=cid, name="list_ads_accounts", arguments={}),
                )
            )
            if payload.get("errors") or not isinstance(payload.get("data"), list):
                return []
            return [
                dict(
                    ad_connection_id=cid,
                    label=label,
                    account=a["id"],
                    name=a.get("name") or a["id"],
                    status=a.get("approval_status", "UNKNOWN"),
                )
                for a in payload["data"]
                if not a.get("deleted")
            ]
        except DraftError:
            return []

    groups = await asyncio.gather(
        *(
            options(cid, label)
            for cid, label in available.items()
            if only is None or only == cid
        )
    )
    return [row for group in groups for row in group]


async def select_account(grant, board_id, cmd):
    from . import board_delivery as b

    data = boards.get_creative_board(board_id)
    if data["revision"] != cmd.expected_revision:
        raise boards.BoardChanged("Reload the updated campaign.")
    board = data["board"]
    item = boards._item(board, cmd.item_id)
    if (
        board.get("competitor_of")
        or item["placement"] != "x_post"
        or item.get("result")
        or item["status"] in ("ran", "skipped")
    ):
        raise DraftError("Choose an editable X placement.")
    if cmd.action == "accounts":
        return {"accounts": await account_options(grant)}
    if not cmd.ad_connection_id or not cmd.account:
        raise DraftError("Choose a connected X account.")
    matches = [
        a
        for a in await account_options(grant, cmd.ad_connection_id)
        if a["account"] == cmd.account
    ]
    if len(matches) != 1:
        raise DraftError("This X account is unavailable on the selected sign-in.")
    choice = matches[0]
    if choice == item.get("x_account"):
        return data
    if b.store(json.dumps([board_id, cmd.item_id, cmd.expected_revision]), None):
        raise DraftError(
            "A transfer already exists. Review the existing draft before changing accounts."
        )
    with boards._database() as db:
        board = boards._current(db, board_id, cmd.expected_revision)
        item = boards._item(board, cmd.item_id)
        item.update(
            x_account=choice,
            status="proposed",
            note="",
            user_edited=sorted(set(item["user_edited"]) | {"x_account"}),
        )
        return boards._write(db, board_id, board)
