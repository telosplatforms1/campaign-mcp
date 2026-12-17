"""Decode HARO mail as inert text. The caller owns the lifetime of all data."""
import hashlib
import re
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import unquote
from zoneinfo import ZoneInfo

LIMIT = 3_000_000
DOMAINS = ("helpareporter.net", "helpareporter.com")
ADDRESS = re.compile(r"(?<![\w.+-])[a-z0-9_.+-]{1,100}@helpareporter\.(?:net|com)(?![\w.-])", re.I)
FIELDS = re.compile(
    r"(?im)^[ \t]*(?:\d{1,3}[.)][ \t]*)?(summary|subject|category|media outlet|outlet|"
    r"publication|deadline(?: for experts)?|query|question|requirements?|name|"
    r"email(?: address)?|e-mail|reply(?: to)?|source requirements|location|website|"
    r"contact|url)[ \t]*:[ \t]*"
)
MONTHS = {m.lower(): i for i, m in enumerate(
    "January February March April May June July August September October November December".split(), 1)}
ZONES = {"ET": "America/New_York", "CT": "America/Chicago", "MT": "America/Denver",
         "PT": "America/Los_Angeles", "EST": -5, "EDT": -4, "CST": -6, "CDT": -5,
         "MST": -7, "MDT": -6, "PST": -8, "PDT": -7, "UTC": 0, "GMT": 0}


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out = []
        self.skip = 0
        self.address = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in ("p", "br", "li", "div", "tr", "hr", "h2", "h3", "section"):
            self.out.append("\n")
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            if href.lower().startswith("mailto:"):
                addr = unquote(href[7:].split("?")[0])
                self.address = addr if ADDRESS.fullmatch(addr) else ""

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.skip = max(0, self.skip - 1)
        if tag == "a" and self.address and not self.skip:
            self.out.append(" " + self.address)
            self.address = ""

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def decode(raw, *, automatic=False):
    if not raw or len(raw) > LIMIT:
        raise ValueError("Choose a nonempty email under 3 MB.")
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if automatic:
        senders = message.get_all("From", [])
        if len(senders) != 1 or len(senders[0].addresses) != 1:
            return []
        if senders[0].addresses[0].domain.lower() not in DOMAINS:
            return []
    try:
        received = parsedate_to_datetime(str(message.get("Date", "")))
    except (ValueError, TypeError, OverflowError):
        received = None
    body = message.get_body(preferencelist=("plain", "html"))
    if not body:
        return []
    def read(part):
        if part.get_content_type() == "text/html":
            reader = Text()
            reader.feed(part.get_content())
            reader.close()
            return "".join(reader.out)
        return part.get_content()
    result = parse(read(body), received)
    if body.get_content_type() == "text/plain" and (not result or any(not q["address"] for q in result)):
        alternate = message.get_body(preferencelist=("html",))
        if alternate:
            html = parse(read(alternate), received)
            if len(html) >= len(result) and sum(bool(q["address"]) for q in html) >= sum(bool(q["address"]) for q in result):
                return html
    return result


def deadline(raw, received=None):
    # Do not guess ambiguous numerical dates, missing offsets or DST transitions.
    text = raw.upper().replace("[", "").replace("]", "").replace(".", "")
    zone = re.search(r"\b(" + "|".join(ZONES) + r")\b", text)
    clock = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(AM|PM)\b|\b(\d{1,2}):(\d{2})\b", text)
    if not zone or not clock:
        return None
    try:
        h, m, am, h24, m24 = clock.groups()
        if am and not 1 <= int(h) <= 12:
            return None
        hour = int(h) % 12 + (12 if am == "PM" else 0) if am else int(h24)
        minute = int(m or m24 or 0)
        tz = ZONES[zone[1]]
        tz = ZoneInfo(tz) if isinstance(tz, str) else timezone(timedelta(hours=tz))
        base = (received or datetime.now(timezone.utc)).astimezone(tz)
        iso = re.search(r"\b(20\d\d)-(\d{2})-(\d{2})\b", text)
        if iso:
            year, month, day = map(int, iso.groups())
        else:
            text = text[:clock.start()] + " " + text[clock.end():]
            months = "|".join([*MONTHS, *(x[:3] for x in MONTHS), "sept"])
            date = re.search(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+({months})|({months})\s+(\d{{1,2}})(?:st|nd|rd|th)?)\b", text, re.I)
            if not date:
                return None
            month = next(i for k, i in MONTHS.items() if k.startswith((date[2] or date[3]).lower()))
            day = int(date[1] or date[4])
            y = re.search(r"\b20\d\d\b", text)
            year = int(y[0]) if y else base.year + (month == 1 and base.month == 12) - (month == 12 and base.month == 1)
        dt = datetime(year, month, day, hour, minute, tzinfo=tz)
        if dt.utcoffset() == dt.replace(fold=1).utcoffset():
            return dt.isoformat()
    except (ValueError, OverflowError, StopIteration, KeyError):
        pass
    return None


def word_limits(combined):
    span = re.search(r"(?i)\b(\d{1,4})\s*(?:[-–—]|to)\s*(\d{1,4})[ -]+words?\b", combined)
    if span and 0 < int(span[1]) <= int(span[2]):
        return int(span[1]), int(span[2])
    limit = re.search(r"(?i)\b(?:under|max(?:imum)?(?: of)?|up to|limit(?:ed)? to|no more than|at most)\s+(\d{1,4})\s+words?\b|\b(\d{1,4})[ -]words? (?:max|limit|or less|or fewer|maximum)\b", combined)
    words = int(limit[1] or limit[2]) if limit else None
    if limit and limit[0].lower().startswith("under"):
        words -= 1
    return None, words


def parse(text, received=None):
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = re.sub(r"(?m)^[ \t>]*", "", text).replace("**", "")
    text = re.split(r"(?im)^(?:unsubscribe\b|you are receiving this|end of (?:the )?digest\b)", text)[0]
    parts = list(FIELDS.finditer(text))
    starts = [i for i, f in enumerate(parts) if f[1].lower() in ("summary", "subject")]
    if not starts:
        if sum(f[1].lower() in ("query", "question") for f in parts) != 1:
            return []
        starts = [0] if parts else []
    out = {}
    for pos, start in enumerate(starts):
        end = starts[pos+1] if pos+1 < len(starts) else len(parts)
        fields = {}
        for i in range(start, end):
            key = parts[i][1].lower()
            value = text[parts[i].end():parts[i+1].start() if i+1 < len(parts) else None].strip()
            value = re.split(r"(?im)^[-_=]{6,}\s*$|^back to (?:top|index)\b", value)[0].strip()
            fields.setdefault(key, []).append(value)
        def get(*names):
            return "\n".join(v for name in names for v in fields.get(name, []) if v)
        body = get("query", "question")
        if not body:
            continue
        title = (get("summary", "subject") or body).splitlines()[0][:240]
        when = get("deadline", "deadline for experts").replace("\n", " ")[:140]
        contact = get("email", "email address", "e-mail", "reply", "reply to", "contact")
        addresses = set(ADDRESS.findall(contact))
        address = next(iter(addresses)) if len(addresses) == 1 else ""
        outlet = get("media outlet", "outlet", "publication").split(" (http")[0][:110]
        rules = get("requirement", "requirements", "source requirements", "location")
        combined = " ".join((title, body, rules, when, get("category")))
        low, words = word_limits(combined)
        key = hashlib.sha256("\n".join([address, title, outlet, when, body, rules]).encode()).hexdigest()
        out[key] = dict(id=key, title=title, outlet=outlet, body=body, rules=rules,
                        category=get("category")[:100], address=address, when=when,
                        due=deadline(when, received), words=words, minimum=low,
                        human=bool(re.search(r"(?i)\b(?:no (?:generative )?(?:AI|ChatGPT)|human[- ]only|AI.{0,28}(?:not|prohibited|reject|ignored)|do not use (?:AI|ChatGPT))\b", combined)))
    return list(out.values())
