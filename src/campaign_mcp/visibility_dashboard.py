"""Readable offline evidence report. All externally supplied values are escaped."""
from collections import Counter
from html import escape
from urllib.parse import urlsplit

from . import buyer_intent
from .branding import wordmark

STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f6f7f4;color:#122f30;font:15px/1.55 system-ui,sans-serif}
header{background:#0d3034;color:#fafcf7;padding:36px 0 32px}main,header>div{width:min(1060px,92vw);margin:auto}
header svg{width:min(232px,90vw);height:auto;display:block;margin-bottom:18px}header span{color:#a7e5cb;font-weight:650;font-size:12px;letter-spacing:1.6px}h1{font-size:clamp(24px,4vw,40px);
letter-spacing:-1.3px;margin:14px 0 6px;line-height:1.2}header p{margin:0;color:#c5d7d7}main{padding:26px 0 48px}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}section,details{background:white;
border:1px solid #d8e2df;border-radius:12px;padding:16px 19px;overflow-wrap:anywhere}section b{font-size:30px;
letter-spacing:-1px;display:block}small,.sub{color:#4e6768;font-size:13px}h2{font-size:19px;margin:30px 0 10px}
table{width:100%;border-collapse:collapse;text-align:left;font-size:14px}th{font-weight:600;font-size:12px;color:#4e6768}
td,th{padding:11px 10px;border-bottom:1px solid #dae2e1}td:first-child{font-weight:600}
a{color:#076555;text-decoration-thickness:1px;text-underline-offset:3px}details{padding:0;margin:9px 0}
summary{cursor:pointer;padding:16px 18px;font-weight:610}summary small{font-weight:480;display:block;margin-top:3px}
article{padding:15px 18px;border-top:1px solid #e4ebe8}article p{margin:6px 0}blockquote{margin:14px 0;padding:4px 14px;
border-left:3px solid #7abbac;white-space:pre-line;font-size:14px;color:#395558}ul{padding-left:20px;margin:8px 0}
.table{overflow:auto}.table table{min-width:600px}label{font-size:14px;display:inline-block;margin-right:10px}
input,select{color:inherit;border:1px solid #c2d2cd;border-radius:7px;padding:8px;background:white;font:inherit}
input{width:min(340px,80vw)}input:focus,select:focus,summary:focus{outline:2px solid #16876c}strong{color:#05755e}
@media(max-width:680px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}section{padding:11px}label{margin-bottom:8px;display:block}input{width:72%}h1{overflow-wrap:anywhere}.table{padding:6px}.table table{min-width:670px}}
@media print{details{break-inside:avoid}input,select,label{display:none}header{background:white;color:black}header svg{filter:brightness(0)}}
"""
FILTER = """
const input=document.querySelector('input'), engine=document.querySelector('select');
function update(){
 const q=input.value.toLowerCase().trim();
 for(const group of document.querySelectorAll('details')){
   let shown=false;
   for(const row of group.querySelectorAll('article')){
     const hit=(!engine.value || row.dataset.engine===engine.value) &&
       (group.querySelector('summary').textContent+' '+row.textContent).toLowerCase().includes(q);
     row.hidden=!hit; shown=shown||hit;
   }
   group.hidden=!shown;
 }
}
input.oninput=engine.onchange=update;
"""


def link(url):
    if urlsplit(url).scheme not in ("http","https"):
        return escape(url)
    return f'<a rel="noreferrer noopener" target="_blank" href="{escape(url)}">{escape(url)}</a>'


def dashboard(report, brand, rows, *, excerpts=None, verified=None, notes=""):
    """Render the latest sample for each prompt/engine pair from newest-first evidence."""
    latest = {}
    for r in rows:
        latest.setdefault((r["question"], r["engine"]), r)
    samples = list(latest.values())
    neutral = [r for r in samples if not r["prompted"]]
    included = sum(brand in r["mentions"] for r in neutral)
    urls = {url for r in samples for url in r["citations"]}
    engines = sorted({r["engine"] for r in samples})
    names = Counter(n for r in neutral for n in r["mentions"] if n != brand)
    name = escape(report["site"])
    html = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>{name} · Answer visibility</title><style>{STYLE}</style></head>
<body><header><div>{wordmark(dark=True)}<span>ANSWER VISIBILITY</span>
<h1>{name}</h1><p>{escape(report['origin']).title()} answers · {report['days']} days ending {escape(report['as_of'][:10])} UTC</p>
</div></header><main><div class="grid">"""]
    for title, value in [("Answers",len(samples)),("Engines",len(engines)),
                         ("Mentions in neutral answers",f"{included} / {len(neutral)}" if neutral else "Unknown"),
                         ("Distinct cited URLs",len(urls))]:
        html.append(f'<section><small>{title}</small><b>{value}</b></section>')
    html.append('</div><p class="sub">Latest completed answer per question and engine. Neutral prompts name neither the brand nor a tracked competitor. Counts reflect this sample only. A mention does not establish a recommendation.</p>')
    if report.get("questions"):
        html.append('<h2>Buyer intent</h2><section class="table"><table><thead><tr>'
                    '<th>Score</th><th>Question</th><th>Reason</th></tr></thead><tbody>')
        for q in report["questions"]:
            b = q["buyer_intent"]
            html.append(f"""<tr><td>{buyer_intent.display(b)}</td>
<td>{escape(q['question'])}</td><td>{escape(b['reason'] or '—')}</td></tr>""")
        html.append('</tbody></table><p class="sub">Your model estimates purchase readiness. '
                    'Unscored questions have no assessment yet.</p></section>')
    if notes:
        html.append(f'<p>{escape(notes)}</p>')
    html.append('<h2>Engine comparison</h2><section class="table"><table><thead><tr><th>Engine</th><th>Answers</th><th>Neutral mentions</th><th>Prompted mentions</th><th>Own site cited (complete URLs)</th><th>Cited URLs</th></tr></thead><tbody>')
    def ratio(group):
        return f"{sum(brand in r['mentions'] for r in group)} / {len(group)}" if group else "Unknown"
    for eng in engines:
        group = [r for r in samples if r["engine"] == eng]
        complete = [r for r in group if r.get("citations_complete", True)]
        site_rate = f"{sum(bool(r['own_sources']) for r in complete)} / {len(complete)}" if complete else "Unknown"
        html.append(f"""<tr><td>{escape(eng)}</td><td>{len(group)}</td>
<td>{ratio([r for r in group if not r['prompted']])}</td><td>{ratio([r for r in group if r['prompted']])}</td>
<td>{site_rate}</td><td>{len({u for r in group for u in r['citations']})}</td></tr>""")
    html.append('</tbody></table></section>')
    if names:
        html.append('<h2>Competitors in neutral answers</h2><section>' +
                    ' &nbsp; · &nbsp; '.join(f'{escape(n)} <strong>{k}</strong>' for n,k in names.most_common()) +
                    '</section>')
    if verified:
        html.append('<h2>Cited pages checked for backlinks</h2><section>')
        for url, evidence in verified:
            if url in urls:
                html.append(f'<p>{link(url)}<br><small>{escape(evidence)}</small></p>')
        html.append('</section>')
    html.append('<h2>Question evidence</h2><label>Filter <input type="search" placeholder="Question, competitor or domain"></label>'
                '<label>Engine <select><option value="">All engines</option>' +
                ''.join(f'<option>{escape(e)}</option>' for e in engines) + '</select></label>')
    html.append('<p class="sub">Filters affect the question list. Expand a question to see the evidence. Source links are unverified unless explicitly checked above.</p>')
    for question in dict.fromkeys([p['question'] for p in report['questions']] + [r['question'] for r in samples]):
        entries = [r for r in samples if r["question"] == question]
        if not entries:
            continue
        kind = "Prompted" if entries[0]['prompted'] else "Neutral"
        html.append(f'<details><summary>{escape(question)}<small>{kind} · {len(entries)} answers · {sum(brand in r["mentions"] for r in entries)} brand mentions</small></summary>')
        for r in entries:
            eng = escape(r["engine"])
            html.append(f"""<article data-engine="{eng}"><b>{eng}</b> &nbsp; <small>{escape(r['observed'][:19].replace('T',' '))} UTC · {escape(r.get('collection','legacy'))}</small>
<p>Tracked mentions &nbsp; <strong>{escape(', '.join(r['mentions']) or 'None')}</strong></p>""")
            excerpt = (excerpts or {}).get((question,r["engine"]))
            if excerpt:
                html.append(f'<blockquote>{escape(excerpt)}</blockquote>')
            if r.get("citations_complete") is False:
                html.append("<p>Incomplete source URLs. " + escape(", ".join(r.get("source_labels", []))) + "</p>")
            if r["citations"]:
                html.append('<ul>'+''.join('<li>'+link(u)+'</li>' for u in r['citations'])+'</ul>')
            else:
                html.append('<small>No explicit source URL captured.</small>')
            html.append('</article>')
        html.append('</details>')
    if not samples:
        html.append('<p>No completed observations in this window. Visibility is unknown.</p>')
    return ''.join(html) + '<script>'+FILTER+'</script></main></body></html>'
