"""Local-only HARO reader. Reviewed Connectively submissions only."""
from importlib.metadata import entry_points
from urllib.parse import parse_qs, urlsplit

import getpass
import imaplib
import json
import secrets
import ssl
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import distribution, haro_answers
from .haro_digest import LIMIT, decode, parse

ROOT = Path(__file__).with_name("haro_ui")
ASSETS = {"/topics.js": ("topics.js", "text/javascript"), "/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/app.css": ("app.css", "text/css")}
ASSETS["/fonts.css"] = ("fonts.css", "text/css")
# Serve the exact same local navigation files under both private entry points.
for asset in ("sidebar.css", "dropdown.css", "sidebar.js", "dom.js"):
    ASSETS["/assets/" + asset] = ("../board/" + asset, "text/css" if asset.endswith(".css") else "text/javascript")
for logo in ("icon", "compact-on-dark", "horizontal-on-dark"):
    ASSETS[f"/assets/brand/{logo}.svg"] = (f"../board/brand/{logo}.svg", "image/svg+xml")
for weight in ("400", "700"):
    for subset in ("latin", "latin-ext"):
        asset = f"fonts/lato-{weight}-{subset}.woff2"
        ASSETS["/" + asset] = (asset, "font/woff2")
MAIL_SCRIPT = """
const mail = Application('Mail');
const since = new Date(Date.now() - 7 * 86400000);
const recent = mail.inbox.messages.whose({_and: [
    {dateReceived: {_greaterThan: since}},
    {_or: [{sender: {_contains: '@helpareporter.com'}}, {sender: {_contains: '@helpareporter.net'}}]}
]})();
JSON.stringify(recent.slice(0, 30).map(m => m.source()).filter(x => x && x.length <= 3000000));
"""


def apple_mail():
    result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", MAIL_SCRIPT],
                            capture_output=True, timeout=45, check=True)
    return [s.encode() for s in json.loads(result.stdout)]


def imap_mail(host, user, password):
    day = datetime.now(timezone.utc) - timedelta(days=7)
    month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[day.month - 1]
    with imaplib.IMAP4_SSL(host, timeout=20, ssl_context=ssl.create_default_context()) as box:
        box.login(user, password)
        if box.select("INBOX", readonly=True)[0] != "OK":
            raise ValueError("Mailbox unavailable")
        status, matches = box.uid("SEARCH", None, "SINCE", f"{day.day}-{month}-{day.year}",
                                  "SMALLER", str(LIMIT), "OR", "FROM", '"@helpareporter.com"',
                                  "FROM", '"@helpareporter.net"')
        if status != "OK":
            raise ValueError("Search failed")
        results = []
        for uid in matches[0].split()[-30:][::-1]:
            status, data = box.uid("FETCH", uid, "(BODY.PEEK[])")
            if status != "OK" or not data or not isinstance(data[0], tuple):
                raise ValueError("Fetch failed")
            results.append(data[0][1])
        return results


def batch(messages):
    items = {}
    skipped = 0
    for raw in messages:
        try:
            rows = decode(raw, automatic=True)
        except (ValueError, TypeError, UnicodeError, LookupError, RecursionError):
            rows = []
        if not rows:
            skipped += 1
        for row in rows:
            items[row["id"]] = row
    return {"items": list(items.values()), "skipped": skipped}


def example():
    # Deliberately synthetic, with no contact addresses.
    def due(hours):
        return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M UTC")
    return parse(f"""1) Summary: What makes an AI gateway worth switching to?
Media Outlet: Systems Weekly · Example
Deadline: {due(6)}
Query: Which failure mode surprised you when routing requests across model providers? How did you detect it and what changed after the fix?
Requirements: Firsthand engineering experience. No AI responses. Maximum 120 words.
2) Summary: Measuring idle costs in agent sandboxes
Media Outlet: Developer Notebook · Example
Deadline: {due(29)}
Query: How do you decide whether to pause a workspace or rebuild it from scratch? Share a measured example.
Requirements: Up to 150 words. Include the size of the workload.
3) Summary: Testing AI memory across accounts
Media Outlet: Product Journal · Example
Deadline: {due(50)}
Query: How do you verify that a private preference never appears in another user's session?
Requirements: Describe a test you personally ran. No product pitches.""")


def installed_feed():
    for entry in entry_points(group="campaign_mcp.request_sources"):
        try:
            return entry.load()()
        except Exception:
            continue  # A broken optional integration must never disable email.
    return None


class Inbox:
    """One in-memory provider session per local server. Draft text is never persisted."""

    def __init__(self, config, reader=None, feed=None):
        self.config = dict(config, feed=feed.name if feed else "")
        self.reader = reader
        self.feed = feed
        self.lock = threading.Lock()
        self.feed_lock = threading.Lock()
        self.answers = haro_answers.Answers()

    def finish(self, query):
        try:
            with self.feed_lock:
                ok = self.feed and self.feed.finish(parse_qs(query, max_num_fields=20))
        except Exception:
            ok = False
        if ok:
            return 200, "Connected. Return to the Distribution Factory inbox. You can close this tab."
        return 400, "Authorization did not complete. Return to the inbox to retry or import email."

    def post(self, path, raw, callback_url):
        try:
            feed, config, reader = self.feed, self.config, self.reader
            if path == "/config":
                return (200, dict(config, feedState=feed.status if feed else "off",
                                  humanAnswerSubmission=True))
            if path.startswith("/answers/") and feed:
                try:
                    data = json.loads(raw)
                    with self.feed_lock:
                        if feed.status != "connected":
                            return 409, {"error": "Reconnect and refresh the feed."}
                        if path == "/answers/profiles":
                            choices = feed.profiles()
                            self.answers.experts = {p["id"]: p["name"] for p in choices}
                            return 200, {"profiles": choices}
                        if path == "/answers/submit":
                            return self.answers.deliver(feed, data)
                        if path != "/answers/draft":
                            return 404, {}
                        item = self.answers.current(data)
                        if not item or item["human"]:
                            return 409, {"error": "This request is unavailable for drafting. Refresh the feed."}
                    return haro_answers.prepare(item, data)
                except Exception:
                    return 502, {"error": "Could not verify Connectively access. Refresh and try again."}
            if path.startswith("/feed/") and feed:
                try:
                    with self.feed_lock:
                        if path == "/feed/connect":
                            self.answers.reset()
                            value = {"url": feed.begin(callback_url)}
                        elif path == "/feed/status":
                            value = {"state": feed.status}
                        elif path == "/feed/disconnect":
                            self.answers.reset()
                            feed.disconnect()
                            value = {"state": "off"}
                        elif path == "/feed/refresh":
                            value = feed.fetch()
                            self.answers.remember(value["items"])
                        else:
                            return (404, {})
                except Exception:
                    return (502, {"error": "Could not load the free feed. Reconnect or import a digest."})
                return (200, value)
            if path == "/paste":
                return (200, {"items": parse(raw.decode())})
            if path == "/file":
                return (200, {"items": decode(raw)})
            if path == "/example":
                return (200, {"items": example()})
            if path == "/sync" and reader:
                if not self.lock.acquire(blocking=False):
                    return (409, {"error": "Already checking this inbox."})
                try:
                    result = batch(reader())
                finally:
                    self.lock.release()
                return (200, result)
            return (404, {"error": "No mailbox configured."})
        except Exception:
            # Never echo parser exceptions, mailbox data or process output.
            return (400, {"error": (
                "Could not read the inbox. Check Mail permissions or account access, or import a digest."
                if path == "/sync" else "Could not read that digest. Try pasting the full text.")})


def server(config, reader=None, port=0, feed=None):
    token = secrets.token_urlsafe(32)
    inbox = Inbox(config, reader, feed)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(12)

        def respond(self, status, data, mime="application/json"):
            if not isinstance(data, bytes):
                data = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith(("text/", "application/json")) else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                             "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if self.allowed() and feed and urlsplit(self.path).path == "/oauth/callback":
                status, note = inbox.finish(urlsplit(self.path).query)
                return self.respond(status, note.encode(), "text/plain")
            if not self.allowed() or self.path not in ASSETS:
                return self.respond(404, {})
            path, mime = ASSETS[self.path]
            return self.respond(200, (ROOT / path).read_bytes(), mime)

        def do_POST(self):
            if (not self.allowed() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                    or not secrets.compare_digest(self.headers.get("X-Session", "").encode(), token.encode())):
                return self.respond(403, {"error": "Reopen the private link from your launcher."})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 <= length <= LIMIT:
                    return self.respond(413, {"error": "Use a digest under 3 MB."})
                raw = self.rfile.read(length)
            except (ValueError, OSError):
                return self.respond(400, {"error": "Could not read the request."})
            callback = f"http://127.0.0.1:{self.server.server_port}/oauth/callback"
            return self.respond(*inbox.post(self.path, raw, callback))

    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return http, f"http://127.0.0.1:{http.server_port}/#{token}"


def run(args):
    if not 0 <= args.port <= 65535 or bool(args.imap_host) != bool(args.imap_user):
        raise ValueError("Use a valid local port and supply both IMAP options together.")
    info = distribution.distribution_setup(args.website)
    profile = info["profile"] or {}
    reader, source = None, ""
    if args.imap_host:
        password = getpass.getpass("Mailbox app password (used in memory only): ")
        def read():
            return imap_mail(args.imap_host, args.imap_user, password)
        reader, source = read, "IMAP"
    elif sys.platform == "darwin":
        reader, source = apple_mail, "Apple Mail"
    topics = args.topic or profile.get("topics", []) + profile.get("competitors", [])
    http, url = server(dict(site=info["site"], topics=topics, source=source), reader, args.port, feed=installed_feed())
    print(f"HARO inbox — private window link (Ctrl+C to stop)\n{url}", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    with http:
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
