from datetime import datetime, timezone
from email.message import EmailMessage
from threading import Thread
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import pytest

from campaign_mcp import haro
from campaign_mcp.haro_digest import decode, parse, deadline


DIGEST = """HARO Daily
1) AI requests (Journal)
2) Developer tools

1) Summary: Costs for AI teams
Media Outlet: Journal (https://example.org)
Email: query+cost@helpareporter.net
Deadline: [12:00] PM EST – 28 November 2026
Query:
How did you measure costs?
Requirements: No AI responses. Maximum 100 words.
-----------------
2) Summary: Developer tools
Media Outlet: Tools
Email: other@helpareporter.net.example.org
Deadline: 10:30 AM PT - January 5, 2027
Query: What did you measure?
Requirements: Under 50 words.
Unsubscribe here
"""


def mail(sender="digest@helpareporter.com", text=DIGEST):
    msg = EmailMessage()
    msg["From"] = sender
    msg.set_content(text)
    return msg


def test_extract():
    a, b = parse(DIGEST)
    assert a["title"] == "Costs for AI teams" and a["outlet"] == "Journal"
    assert a["address"] == "query+cost@helpareporter.net"
    assert a["body"] == "How did you measure costs?" and a["words"] == 100
    assert a["due"] == "2026-11-28T12:00:00-05:00" and a["human"]
    assert not b["address"] and not b["human"] and b["words"] == 49
    assert b["due"] == "2027-01-05T10:30:00-08:00"
    assert "Unsubscribe" not in b["rules"]
    assert parse(DIGEST.replace("\n","\r\n")) == [a, b]
    assert parse("1) Story title\n2) Second title") == []


def test_dates():
    now = datetime(2026,12,29,tzinfo=timezone.utc)
    assert deadline("5 PM ET - 1 January", now) == "2027-01-01T17:00:00-05:00"
    assert deadline("July 4th, 2026 at 12:05 AM ET") == "2026-07-04T00:05:00-04:00"
    for raw in ("tomorrow", "5 PM 01/02/26", "5 PM ET February 30", "25:00 UTC 2026-11-01", "1:30 AM ET November 1 2026"):
        assert deadline(raw) is None


def test_filter_and_batch():
    raw = mail().as_bytes()
    assert haro.batch([raw, raw]) == {"items": parse(DIGEST), "skipped": 0}
    for sender in ("foo@helpareporter.com.example.org", "help@pretendhelpareporter.net",
                   '"HARO @helpareporter.net" <test@example.org>'):
        assert not decode(mail(sender).as_bytes(), automatic=True)


def test_html_and_mime():
    msg = mail(text="Open the newsletter")
    msg.add_alternative("""<style>tracking</style><p>1) <b>Summary:</b> Sandbox pricing</p>
    <p>Email: <a href="mailto:reply%2Bprice@helpareporter.net?bcc=other@example.org">Reply</a></p>
    <p>Query: Which costs?<script>alert(1)</script><img src="https://invalid.test/x"/></p>""",subtype="html")
    msg.add_attachment(b"Summary: Bad\nQuery: Bad",maintype="text",subtype="plain",filename="other.txt")
    [q] = decode(msg.as_bytes())
    assert q["address"] == "reply+price@helpareporter.net"
    assert q["body"] == "Which costs?"
    assert len(haro.example()) == 3 and not any(x["address"] for x in haro.example())


def test_imap_read_only():
    with patch.object(haro.imaplib, "IMAP4_SSL") as client:
        box = client.return_value.__enter__.return_value
        box.select.return_value = ("OK", [])
        box.uid.side_effect = [("OK",[b"14"]),("OK",[(b"msg",b"body")])]
        assert haro.imap_mail("example.org", "test", "example") == [b"body"]
        box.select.assert_called_once_with("INBOX",readonly=True)
        assert box.uid.call_args.args == ("FETCH",b"14","(BODY.PEEK[])")


def test_private_loopback():
    http, link = haro.server({"site":"example.org"}, lambda:[mail().as_bytes()])
    root, token = link.split("#")
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        headers = {"Origin":root[:-1], "X-Session":token}
        assert urlopen(root).headers["Cache-Control"] == "no-store"
        assert b"lato-400-latin.woff2" in urlopen(root+"fonts.css").read()
        for weight in (400, 700):
            for subset in ("latin", "latin-ext"):
                with urlopen(root+f"fonts/lato-{weight}-{subset}.woff2") as font:
                    assert font.headers["Content-Type"] == "font/woff2"
                    assert font.read(4) == b"wOF2"
        for bad in [{}, {"Origin":"https://evil.invalid"}, {"X-Session":"wrong"}, {"Host":"other.invalid"}]:
            req = Request(root+"sync", data=b"", headers=headers | bad if bad else {})
            with pytest.raises(HTTPError) as exc:
                urlopen(req)
            assert exc.value.code == 403
        assert b"Costs for AI teams" in urlopen(Request(root+"sync", data=b"", headers=headers)).read()
        assert b"Costs for AI teams" in urlopen(Request(root+"file", data=mail().as_bytes(), headers=headers)).read()
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
