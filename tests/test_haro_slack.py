import base64
from email.message import EmailMessage
from uuid import uuid4

import pytest

from campaign_mcp import designs, distribution, haro_slack as flow, managed
from campaign_mcp.storage import database, use_campaign_file

SITE = "example.org"


def digest():
    msg = EmailMessage()
    msg["From"] = "digest@helpareporter.com"
    msg.set_content("\n".join(f"""Summary: {title}
Media Outlet: Example
Email: query+{n}@helpareporter.com
Deadline: 12:00 PM EST - November 28, 2099
Query: How do you use AI?
Requirements: {rules}
-----------------""" for n, (title, rules) in enumerate([
        ("Relevant", "AI allowed"), ("Manual", "No AI replies"),
        ("Unrelated", "Biologists only")])))
    return {"id": "abc123", "raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}


@pytest.fixture
def owner(tmp_path, monkeypatch):
    monkeypatch.setenv("DF_HARO_DELIVERY_ENABLED", "1")
    path = managed.owner_file(tmp_path, uuid4())
    with use_campaign_file(path):
        designs._save_reference(designs._design_path(SITE).parent / "PRODUCT.md", "Public product evidence")
        distribution.distribution_setup(SITE, brand="Example", topics=["AI"], competitors=[],
                                        daily=True, haro="galileo")
        monkeypatch.setattr(distribution, "_discover", lambda *a: [])
        yield path


def test_daily_and_replies(owner, monkeypatch):
    dms, drafts = [], []
    mailbox = "test@example.org"
    def transport(action, **args):
        if action == "inbox":
            return dict(mailbox=mailbox, messages=[digest()])
        if action == "dm":
            dms.append(args["text"])
            return {"thread": str(len(dms))}
        if action == "original":
            return dict(mailbox=mailbox, **digest())
        assert action == "model"
        assert args["data"]["files"]["PRODUCT.md"] == "Public product evidence"
        if "questions" in args["data"]:
            return {"matches": [{"index": i, "human": False} for i, q in enumerate(args["data"]["questions"]) if q["title"] != "Unrelated"]}
        if "question" in args["data"]:
            drafts.append(args["data"]["question"]["title"])
            return {"answer": "Proposed words"}
        return {"signature": "Pat, Example"}
    monkeypatch.setattr(flow, "call", transport)
    distribution.run_due()
    flow.run_pending()
    assert len(dms) == 1 and "Pat, Example" in dms[0]
    assert "Reply Approve" in flow.handle_thread("1", "claim", "hi")["notice"]
    assert "approved" in flow.handle_thread("1", "claim", "Approve")["notice"]
    flow.run_pending()
    assert drafts == ["Relevant"]
    assert len(dms) == 3 and "Proposed words" in dms[1]
    assert "Human answer required" in dms[2] and "Proposed words" not in dms[2]
    with database(owner) as db:
        db.execute("UPDATE distribution_sites SET due=0")
    distribution.run_due()
    flow.run_pending()
    assert len(dms) == 3
    with use_campaign_file(owner.with_name("other.sqlite3")):
        assert "address" not in flow.handle_thread("2", "claim")
    claim = flow.handle_thread("2", "claim")
    assert claim["address"] == "query+0@helpareporter.com"
    assert claim["signature"] == "Pat, Example"
    assert "address" not in flow.handle_thread("2", "claim")
    flow.handle_thread("2", "sent")
    with database(owner) as db:
        db.execute("UPDATE haro_threads SET expires=0 WHERE thread='3'")
    assert "address" not in flow.handle_thread("3", "claim")
    distribution.distribution_setup(SITE, haro="off")
    assert "address" not in flow.handle_thread("3", "claim")


def test_off_cancels_queued_access(owner, monkeypatch):
    distribution.distribution_setup(SITE, haro="off")
    monkeypatch.setattr(flow, "call", lambda *a, **k: pytest.fail("unexpected access"))
    flow.run_pending()


def test_disabled_by_default_blocks_pending_jobs_and_claims(owner, monkeypatch):
    monkeypatch.delenv("DF_HARO_DELIVERY_ENABLED")
    monkeypatch.setattr(flow, "call", lambda *a, **k: pytest.fail("unexpected access"))
    with database(owner) as db:
        assert "paused" in flow.setup(db, SITE, True)
        db.execute("INSERT INTO haro_threads VALUES ('test', ?, '1', 'message', 'open', 9999999999)", (SITE,))
    flow.run_pending()
    assert "address" not in flow.handle_thread("1", "claim")
    with database(owner) as db:
        assert db.execute("SELECT state FROM haro_threads WHERE thread='1'").fetchone()[0] == "open"
        assert db.execute("SELECT pending FROM haro_settings WHERE site=?", (SITE,)).fetchone()[0] == 0
