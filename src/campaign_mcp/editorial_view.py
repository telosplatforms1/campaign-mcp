"""CLI and offline review exports for editorial research."""

import csv
import json
from html import escape
from io import StringIO
from pathlib import Path

from .branding import wordmark
from . import backlinks
from . import editorial as ed


def add_cli(commands):
    parser = commands.add_parser(
        "editorial", help="Research articles, verify evidence and track reviews"
    )
    parser.add_argument("website")
    modes = parser.add_subparsers(dest="operation", required=True)
    for name in ("plan", "scan", "import", "report", "dashboard", "csv", "decision"):
        sub = modes.add_parser(name)
        if name in ("plan", "scan"):
            sub.add_argument("--days", type=int, default=7)
            sub.add_argument("--limit", type=int, default=30)
        if name in ("scan", "import"):
            sub.add_argument("--settings", type=Path)
        if name == "scan":
            src = sub.add_mutually_exclusive_group(required=True)
            src.add_argument(
                "--from-queue",
                action="store_true",
                help="Read due public citation and backlink URLs",
            )
            src.add_argument(
                "--sources",
                type=Path,
                help="Public URL list or CSV with Source URL column",
            )
            sub.add_argument("--skip-policies", action="store_true")
        if name in ("report", "dashboard", "csv", "decision"):
            sub.add_argument("--publisher", required=name == "decision")
        if name == "decision":
            sub.add_argument(
                "--action",
                required=True,
                choices=["approved", "submitted", "hold", "reopen"],
            )
            sub.add_argument("--revision", required=True)
            sub.add_argument("--route")
            sub.add_argument("--confirm", action="store_true")
    return parser


def _sources(args):
    if not args.sources:
        return [
            p["source"]
            for p in ed.editorial_plan(args.website, args.days, args.limit)["pages"]
        ]
    with args.sources.open(encoding="utf-8-sig", newline="") as handle:
        if args.sources.suffix.lower() == ".csv":
            rows = csv.DictReader(handle)
            if "Source URL" not in (rows.fieldnames or []):
                raise ValueError("Expected a Source URL column")
            raw = [row["Source URL"] for row in rows]
        else:
            raw = handle.read().splitlines()
    urls = list(
        dict.fromkeys(backlinks._url(u.strip()) for u in raw if u and u.strip())
    )
    if not 1 <= len(urls) <= args.limit <= 100:
        raise ValueError("Use 1–100 public URLs within --limit")
    return urls


def _save(site, pages, settings):
    result = {"saved": 0, "checks": ed.Counter()}
    for page in pages:
        saved = ed.record_editorial_research(site, [page], settings)
        result["saved"] += 1
        result["checks"].update(saved["checks"])
    result["next"] = "editorial_report"
    return result


def command(args, stdin):
    site = args.website
    mode = args.operation
    if mode == "plan":
        data = ed.editorial_plan(site, args.days, args.limit)
    elif mode in ("scan", "import"):
        settings = (
            ed.Settings.model_validate_json(args.settings.read_text(encoding="utf-8"))
            if args.settings
            else ed.Settings()
        )
        if mode == "scan":
            from .editorial_scan import collect

            canonical = ed.vis._site(site)
            with ed.database(ed._path()) as db:
                profile, _ = ed._prepare(db, canonical)
            ed._validate(canonical, profile, settings)
            urls = _sources(args)
            if any(
                backlinks._belongs(backlinks._host(url), canonical)
                or (args.sources and not url.startswith("https://"))
                for url in urls
            ):
                raise ValueError("Only use external public HTTPS pages")
            data = _save(site, collect(urls, not args.skip_policies), settings)
        else:
            data = ed.record_editorial_research(site, json.load(stdin), settings)
    elif mode == "decision":
        data = ed.editorial_decision(
            site, args.publisher, args.revision, args.action, args.route, args.confirm
        )
    else:
        with ed.database(ed._path()) as db:
            db.execute("BEGIN")
            data = ed._report(db, ed.vis._site(site), args.publisher)
        if mode == "dashboard":
            return dashboard(data)
        if mode == "csv":
            return table(data)
    return json.dumps(data, indent=2, ensure_ascii=False)


def _cell(value):
    value = str(value or "")
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def table(data):
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Publisher",
            "Stage",
            "Next step",
            "Blocks",
            "Source URL",
            "Title",
            "Author",
            "Topic",
            "Direct competitors",
            "Citing answers",
            "Engines",
            "Questions",
            "Link check",
            "Destination",
            "Rel",
            "Comparison fields",
            "Suggested fact",
            "First-party source",
            "Verify",
            "Policy",
            "Policy signal",
            "Routes to verify",
            "Approved route",
            "Revision",
            "Checked UTC",
        ]
    )
    for g in data["groups"]:
        for a in g["articles"]:
            d = a.get("draft") or {}
            writer.writerow(
                map(
                    _cell,
                    [
                        g["publisher"],
                        g["stage"],
                        g["next_step"],
                        " | ".join(g["blocks"]),
                        a["source"],
                        a.get("title"),
                        a.get("author"),
                        a.get("topic"),
                        ", ".join(a.get("competitor_links", {})),
                        str(a["citations"]),
                        " | ".join(a["engines"]),
                        " | ".join(a["questions"]),
                        a["check"],
                        a.get("target"),
                        a.get("rel"),
                        " | ".join(a.get("fields", [])),
                        d.get("entry"),
                        d.get("proof"),
                        " | ".join(d.get("verify", [])),
                        a.get("policy_url"),
                        a.get("policy_signal"),
                        " | ".join(
                            r["kind"] + " " + (r["url"] or "listed on page")
                            for r in a.get("routes", [])
                        ),
                        g["route"],
                        g["revision"],
                        a["checked"],
                    ],
                )
            )
    return buf.getvalue().rstrip()


STYLE = """
*{box-sizing:border-box}body{background:#f5f6f1;color:#162d2c;font:15px/1.5 system-ui;margin:0;overflow-wrap:anywhere}
main{max-width:1030px;margin:auto;padding:45px 22px}h1{font:normal clamp(32px,5vw,52px)/1.1 Georgia;margin:10px 0 16px}
strong,summary{font-weight:600}header,small{color:#516966}header svg{display:block;width:min(232px,85vw);height:auto;margin-bottom:18px}header{letter-spacing:.15em;font-size:12px;font-weight:700}
section{display:grid;gap:12px;grid-template-columns:repeat(4,1fr);margin:24px 0}
section div{background:#16433e;color:#deefe7;padding:16px 19px;border-radius:10px;font-size:14px}
section b{display:block;font-size:30px;color:white}
nav,summary{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
input,select{font:inherit;background:white;color:inherit;border:1px solid #c0cfc9;border-radius:8px;padding:10px;min-width:0}
input{flex:1}nav{margin:25px 0 18px}
details{background:white;border:1px solid #d7e0db;margin:9px 0;border-radius:10px;overflow:hidden}
summary{cursor:pointer;padding:17px}summary:before{content:'+';color:#287d6a;font-size:19px}details[open] summary:before{content:'−'}
summary span{flex:1;min-width:0}summary small{font-weight:400;display:block}
em{font:600 13px system-ui;color:#14574a;background:#e3f4ed;border-radius:20px;padding:6px 12px}
[data-stage=paid] em,[data-stage=evidence] em,[data-stage=hold] em{color:#85511a;background:#fff1d9}
aside,article,footer{padding:14px 24px;border-top:1px solid #d7e0db}aside{background:#f2f8f5}
a{color:#09634f;text-underline-offset:3px}h3{font-size:17px;margin:8px 0}p{margin:8px 0}footer{font-size:13px}
@media(max-width:650px){section{grid-template-columns:1fr 1fr}main{padding:28px 14px}nav>*{width:100%}input{flex:auto}summary{gap:8px;padding:12px}summary small{font-size:12px}em{font-size:11px;padding:5px 7px}aside,article,footer{padding:12px}}
"""
LABELS = {
    "research": "Check criteria or byline",
    "route_needed": "Find editorial route",
    "evidence": "Proof needed",
    "paid": "Paid signal",
    "approved": "Approved",
    "submitted": "Submitted",
    "recheck": "Recheck",
    "review": "Review route",
    "hold": "On hold",
    "monitor": "Monitor",
}


def _link(url, label):
    return f'<a href="{escape(url)}" rel="noopener noreferrer" target="_blank">{escape(label)}</a>'


def _article(a):
    d = a.get("draft")
    body = [f"<article><h3>{_link(a['source'], a.get('title') or a['source'])}</h3>"]
    status = {
        "not_seen": "No direct link seen in static HTML",
        "unavailable": "Unavailable",
        "found": "Direct link found",
        "absent": "Confirmed absent",
    }[a["check"]]
    body.append(
        f"<small>{escape(a.get('author') or 'No byline found')} · {escape(a['stage'])} · {status} · {escape(a['checked'][:10])}</small>"
    )
    if a.get("target"):
        body.append(
            "<p>"
            + _link(a["target"], a["target"])
            + " "
            + escape(a.get("rel") or "")
            + "</p>"
        )
    if a.get("competitor_links"):
        body.append(
            "<p><strong>Links to</strong> "
            + " · ".join(_link(u, n) for n, u in a["competitor_links"].items())
            + "</p>"
        )
    if a.get("fields"):
        body.append(
            "<p><strong>Compare</strong> " + escape(" · ".join(a["fields"])) + "</p>"
        )
    if a.get("published_criteria"):
        body.append("<p>Selection criteria detected. Check the original wording.</p>")
    if a["questions"]:
        body.append(
            "<p><strong>Retest</strong> "
            + escape(" / ".join(a["questions"]))
            + " · "
            + escape(", ".join(a["engines"]))
            + "</p>"
        )
    if d:
        body.append(
            "<p><strong>Proposed fact for review</strong> "
            + escape(d["entry"])
            + " "
            + _link(d["proof"], "Check source")
            + "</p>"
        )
        body.extend("<p>□ " + escape(c) + "</p>" for c in d["verify"])
    if a.get("policy_url"):
        body.append(
            "<p>"
            + _link(a["policy_url"], "Publisher policy")
            + " · "
            + escape(a.get("policy_signal") or a["terms"])
            + "</p>"
        )
    for r in a.get("routes", []):
        if r["kind"] in ("service", "correction", "commercial", "policy"):
            continue
        label = r["kind"] + " · " + (r["label"] or r["url"] or "on page")
        body.append(
            "<p>Unverified "
            + (_link(r["url"], label) if r["url"] else escape(label))
            + "</p>"
        )
    return "".join(body) + "</article>"


def dashboard(data):
    groups = data["groups"]
    count = sum(a["check"] == "found" for g in groups for a in g["articles"])
    stats = [
        ("Articles", data["articles"]),
        ("Publishers", len(groups)),
        ("Direct links found", count),
        ("Approved", data["stages"].get("approved", 0)),
    ]
    cards = "".join(f"<div><b>{v}</b>{k}</div>" for k, v in stats)
    filters = "".join(
        f'<option value="{k}">{LABELS[k]} ({n})</option>'
        for k, n in data["stages"].items()
    )
    rows = []
    for g in groups:
        stage = g["stage"]
        topics = " · ".join(
            sorted({a.get("topic") or "Check fit" for a in g["articles"]})
        )
        n = len(g["articles"])
        rows.append(f"""<details data-stage="{stage}"><summary><span>{escape(g["publisher"])}
        <small>{n} article{"s" if n != 1 else ""} · {escape(topics)}</small></span><em>{LABELS[stage]}</em></summary>
        <aside><strong>{escape(g["next_step"])}</strong> {escape(" · ".join(g["blocks"]))}</aside>""")
        rows.extend(_article(a) for a in g["articles"])
        route = (
            _link(g["route"], "Reviewed route") if g["route"] else "No approved route"
        )
        rows.append(
            f"<footer>Revision <code>{g['revision']}</code> · {route}</footer></details>"
        )
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(data["brand"])} · Editorial review</title><style>{STYLE}</style>
<main><header>{wordmark(dark=False)}EDITORIAL REVIEW</header>
<h1>{escape(data["brand"])} article opportunities</h1>
<p>{escape(data["review"])}</p><section>{cards}</section>
<nav><input type="search" aria-label="Search articles" placeholder="Search publishers, competitors or questions">
<select aria-label="Filter by stage"><option value="">All publishers</option>{filters}</select><output aria-live="polite"></output></nav>
{"".join(rows)}<p>Static snapshot. Recheck the publisher and current revision before taking action. General links and author profiles are research leads only.</p></main>
<script>
const select=document.querySelector('select'),search=document.querySelector('input');
function filter(){{
 let count=0;
 for(const row of document.querySelectorAll('details')){{
 row.hidden=!!((select.value&&row.dataset.stage!==select.value)||!row.textContent.toLowerCase().includes(search.value.toLowerCase().trim()));
 if(!row.hidden)count++;
 }}
 document.querySelector('output').textContent=count+' shown';
}}
select.onchange=search.oninput=filter;filter();
</script></html>"""
