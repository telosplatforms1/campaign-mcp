"""Connectively's MCP question feed and reviewed answers. All identity state is per reader process."""
import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
from datetime import datetime
from urllib.parse import urlencode, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ORIGIN = "https://www.connectively.us"
RESOURCE = ORIGIN + "/api/mcp"
SCOPE = "openid mcp offline_access"
TOOL = "questions_listOpen"


def _records(payload):
    for _ in range(4):
        if isinstance(payload, list):
            return payload
        if not isinstance(payload, dict):
            break
        if "question" in payload or "isHaroQuery" in payload:
            return [payload]
        payload = next((payload[k] for k in ("questions", "data", "results", "items", "result", "questionList")
                        if isinstance(payload.get(k), (dict, list))), None)
    raise ValueError("Unknown feed format")


def _url(value):
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"[\\\s\x00-\x1f]", value):
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if parsed.scheme != "https" or parsed.netloc.lower() not in ("connectively.us", "www.connectively.us"):
        return ""
    return value if parsed.path.strip("/") else ""


def _item(row):
    link = _url(row.get("publicLink"))
    text = row.get("question")
    if not link or not isinstance(text, str) or not text.strip() or len(text) > 50000:
        return None
    when = row.get("due_date") or row.get("closeDate")
    due = None
    if isinstance(when, str):
        try:
            dt = datetime.fromisoformat(when)
            if dt.tzinfo:
                due = dt.isoformat()
        except ValueError:
            pass
    category = row.get("categories")
    if isinstance(category, list):
        category = ", ".join(x for x in category if isinstance(x, str))
    ident = row.get("featuredQuestionId")
    key = str(ident) if type(ident) in (int, str) and ident else link
    text = text.strip()
    title = text.splitlines()[0]
    return dict(id="connectively:" + hashlib.sha256(key.encode()).hexdigest(),
                title=title[:107].rstrip()+"…" if len(title)>110 else title,
                questionId=ident if type(ident) is int and ident > 0 else None,
                body=text, address="", outlet=str(row.get("source") or "")[:180],
                category=category[:400] if isinstance(category, str) else "",
                when=str(when or "")[:140], due=due, url=link, feed="Connectively",
                human=row.get("rejectsAi") is not False or bool(re.search(
                    r"\b(no (?:generative )?(?:AI|ChatGPT)|human[- ]only|(?:do not|don't|never) use (?:AI|ChatGPT)"
                    r"|(?:AI|ChatGPT).{0,40}(?:not allowed|prohibited|not accepted|rejected|ignored))\b", text, re.I)),
                rules="Check the original requirements." if row.get("rejectsAi") is None else "")


def normalize(result):
    if result.isError:
        raise ValueError("Provider declined the read")
    if result.structuredContent is not None:
        rows = _records(result.structuredContent)
    else:
        blocks = [block.text for block in result.content if block.type == "text"]
        if not blocks:
            raise ValueError("Missing question data")
        rows = [row for text in blocks for row in _records(json.loads(text))]
    items, skipped, other = {}, 0, 0
    for row in rows:
        if not isinstance(row, dict) or type(row.get("isHaroQuery")) is not bool:
            skipped += 1
        elif not row["isHaroQuery"]:
            other += 1
        elif item := _item(row):
            items[item["id"]] = item
        else:
            skipped += 1
    if skipped and not items and not other:
        raise ValueError("No recognized feed entries")
    return {"items": list(items.values()), "skipped": skipped, "other": other}


async def _call(access_token, tool, arguments, *, transport=None):
    async with asyncio.timeout(45):
        async with httpx.AsyncClient(headers={"Authorization": "Bearer " + access_token},
                                     timeout=30, transport=transport, follow_redirects=False) as client:
            async with streamable_http_client(RESOURCE, http_client=client) as (rx, tx, _):
                async with ClientSession(rx, tx) as session:
                    await session.initialize()
                    return await session.call_tool(tool, arguments=arguments)


async def read_open(access_token, *, transport=None):
    return normalize(await _call(access_token, TOOL, {}, transport=transport))


def profiles(result):
    if result.isError:
        raise ValueError("Profile lookup failed")
    data = result.structuredContent
    if data is None:
        data = json.loads(next(b.text for b in result.content if b.type == "text"))
    for _ in range(4):
        if isinstance(data, list):
            break
        data = next(data[k] for k in ("profileList", "profiles", "data", "result") if k in data)
    choices = []
    for row in data:
        key = row.get("profileId")
        if type(key) is int and key > 0 and row.get("isActive", True) and not row.get("isFlagged"):
            name = " ".join(str(row.get(k) or "") for k in ("firstName", "lastName")).strip()
            choices.append({"id": key, "name": f"{name or 'Expert'} (#{key})"})
    return choices


def accepted(result):
    if result.isError:
        return False
    data = result.structuredContent
    if data is None:
        data = next((b.text.strip() for b in result.content if b.type == "text"), "")
        try:
            data = json.loads(data)
        except ValueError:
            pass
    if isinstance(data, dict):
        if "success" in data:
            return data["success"] is True
        data = data.get("result")
    return isinstance(data, str) and data.strip().lower() == "success"


class Feed:
    name = "Connectively"

    def __init__(self):
        self.client_id = None
        self.disconnect()

    def disconnect(self):
        self.pending = None
        self.access = self.refresh = None
        self.expires = 0

    @property
    def status(self):
        if self.pending and self.pending[2] <= time.monotonic():
            self.pending = None
        return "pending" if self.pending else "connected" if self.access else "off"

    def begin(self, callback):
        self.disconnect()
        with httpx.Client(timeout=12) as client:
            if not self.client_id:
                meta = client.get(ORIGIN+"/.well-known/oauth-authorization-server").raise_for_status().json()
                # Discovery must never redirect account credentials to a third party.
                for field in ("authorization", "token", "registration"):
                    endpoint = urlsplit(meta[field+"_endpoint"])
                    if endpoint.scheme != "https" or endpoint.netloc != "www.connectively.us":
                        raise ValueError("Unexpected provider")
                self.authorize = meta["authorization_endpoint"]
                self.token_url = meta["token_endpoint"]
                reg = client.post(meta["registration_endpoint"], json={
                    "client_name": "Distribution Factory", "redirect_uris": [callback],
                    "token_endpoint_auth_method": "none", "response_types": ["code"],
                    "grant_types": ["authorization_code", "refresh_token"], "scope": SCOPE,
                }).raise_for_status().json()
                self.client_id = reg["client_id"]
        verifier = secrets.token_urlsafe(48)
        state = secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        self.pending = state, verifier, time.monotonic()+600, callback
        return self.authorize + "?" + urlencode(dict(response_type="code", client_id=self.client_id,
            redirect_uri=callback, scope=SCOPE, state=state, resource=RESOURCE,
            code_challenge=challenge, code_challenge_method="S256"))

    def finish(self, params):
        state = params.get("state", [])
        if self.status != "pending" or len(state)!=1 or not secrets.compare_digest(self.pending[0].encode(), state[0].encode()):
            return False
        _, verifier, _, callback = self.pending
        self.pending = None
        code = params.get("code", [])
        if "error" in params or len(code)!=1 or not code[0]:
            return False
        self._exchange(grant_type="authorization_code", code=code[0],
                       code_verifier=verifier, redirect_uri=callback)
        return True

    def _exchange(self, **data):
        response = httpx.post(self.token_url, data=dict(data, client_id=self.client_id,
                              resource=RESOURCE), timeout=15).raise_for_status().json()
        token = response["access_token"]
        if not isinstance(token,str) or not token or response.get("token_type","bearer").lower() != "bearer":
            raise ValueError("Invalid token")
        self.expires = time.monotonic()+int(response.get("expires_in",3600))-45
        self.refresh = response.get("refresh_token") or self.refresh
        self.access = token

    def _token(self):
        if self.status != "connected":
            raise ValueError("Connect first")
        if time.monotonic() >= self.expires:
            if not self.refresh:
                self.disconnect()
                raise ValueError("Reconnect")
            try:
                self._exchange(grant_type="refresh_token", refresh_token=self.refresh)
            except Exception:
                self.disconnect()
                raise
        return self.access

    def profiles(self):
        return profiles(asyncio.run(_call(self._token(), "profiles_list", {})))

    def submit(self, question, profile, answer):
        args = {"featuredQuestionId": question, "profileId": profile, "answer": answer}
        result = asyncio.run(_call(self._token(), "questions_submitAnswer", args))
        if result.isError:
            return "declined"
        return "sent" if accepted(result) else "unknown"

    def fetch(self):
        try:
            return asyncio.run(read_open(self._token()))
        except Exception:
            # An invalid session should never silently fall through to mailbox access.
            self.disconnect()
            raise
