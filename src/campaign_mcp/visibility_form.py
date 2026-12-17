"""Self-contained private review page. Dynamic values use textContent or form values."""

FORM = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>Private review · Distribution Factory</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f5;color:#162a26;font:16px/1.45 system-ui,sans-serif}
header{background:#112d29;color:white;padding:16px 6vw;display:flex;align-items:center;gap:12px;font-weight:650}
header svg{width:25px;height:25px}header small{margin-left:auto;color:#bfe8da}
main{width:min(744px,92vw);margin:26px auto 40px}h1{font-size:26px;letter-spacing:-.7px;margin:0 0 12px}
#engine{overflow-wrap:anywhere}#step{float:right;color:#46645c;font-size:15px;padding-top:9px}
p{font-size:14px;margin:8px 0;color:#425c55}section{padding:20px 24px;border-radius:14px;background:white;border:1px solid #d9e2de}
label{font-weight:650;display:block;margin-bottom:6px;font-size:15px}
textarea{font:inherit;display:block;width:100%;border-radius:7px;padding:10px 12px;border:1px solid #a9bcb5;resize:vertical;min-height:58px}
textarea:focus,button:focus-visible,a:focus-visible{outline:3px solid #66a9ed;outline-offset:2px}
#prompt{background:#eaf5f1;border-color:transparent;font-weight:520;line-height:1.35}
button,a{border:1px solid #bfd0ca;border-radius:8px;background:white;color:#18362f;cursor:pointer;font:600 14px system-ui;padding:10px 14px;text-decoration:none}
button:hover,a:hover{background:#ecf3f0}.primary{color:white;background:#08604c;border-color:#08604c}.primary:hover{background:#034c3b}
.row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:12px 0}.row:last-child{margin-bottom:0}
hr{border:0;border-top:1px solid #e0e8e5;margin:16px 0}.hint{font-size:13px;font-weight:400;color:#567169}
#notice{color:#963e23;font-weight:600}#notice:empty{display:none}#stop{margin-left:auto}
</style></head><body>
<header><svg viewBox="0 0 24 24" fill="none" stroke="#84ebbe" stroke-width="2.5" aria-hidden="true"><path d="M3 4h8a8 8 0 0 1 0 16H3M3 12h12M3 16h5"/></svg>Distribution Factory <small>Private review</small></header>
<main>
<span id="step"></span><h1 id="engine"></h1>
<section>
<label for="prompt">1. Ask this question in a new tab</label>
<textarea readonly id="prompt" rows="2"></textarea>
<div class="row"><button id="copy">Copy question</button><a target="_blank" rel="noopener noreferrer" id="open">Copy and open site ↗</a></div>
<p id="mode"></p>
<p>Stay signed out. Confirm the exact question, submit it if needed and return here. Stop if you hit a sign-in screen, verification challenge or rate limit.</p>
<hr>
<form>
<label for="answer">2. Paste the completed answer</label>
<textarea required maxlength="50000" id="answer" rows="4" placeholder="Use the answer text only. Skip missing or incomplete results."></textarea>
<p>Only the question, time, engine, tracked name matches and source links are saved. Leave out sensitive information.</p>
<label for="sources">Cited pages <span class="hint">· optional, one public URL per line</span></label>
<textarea id="sources" rows="2" placeholder="https://example.org/article"></textarea>
<p role="alert" id="notice"></p>
<div class="row"><button type="submit" class="primary">Save and continue</button><button id="skip" type="button">Skip</button><button type="button" id="stop">Stop review</button></div>
</form></section>
<p>Each new question closes both tabs and starts a clean session. Skipped questions stay available for later.</p>
</main><script>
const $ = id => document.getElementById(id);
window.review=null;
function copyQuestion(){
  $('prompt').select();
  const ok=document.execCommand('copy');
  $('copy').textContent=ok?'Copied':'Copy selected text manually';
  return ok;
}
$('copy').onclick=copyQuestion;
$('open').onclick=()=>{
  if(!copyQuestion()) $('notice').textContent='Copy the selected question manually before submitting.';
};
$('skip').onclick=()=>{window.review={action:'skip'}};
$('stop').onclick=()=>{window.review={action:'stopped by user'}};
document.querySelector('form').onsubmit=event=>{
  event.preventDefault();
  const answer=$('answer').value.trim();
  if (!answer){$('notice').textContent='Enter an answer or skip this question.';return}
  const citations=$('sources').value.split(/\\r?\\n/).map(x=>x.trim()).filter(Boolean);
  window.review={action:'save',answer,citations};
};
</script></body></html>"""


def worksheet(site, questions):
    """A portable fallback for manual review. Nothing leaves the file automatically."""
    import json

    encoded = json.dumps(dict(site=site, prompts=questions), ensure_ascii=True).replace("<", "\\u003c")
    page = FORM.split("<main>")[0].replace("Private review", "Answer worksheet")
    return page + """<main>
<span id="step"></span><h1 id="site"></h1>
<p>Keep this sheet open in a normal window. Close all private windows between searches to start fresh. Stop at any login, verification or rate limit.</p>
<section>
<label for="engine">Search engine and market</label>
<input id="engine" style="width:100%;padding:9px;border:1px solid #a9bcb5;border-radius:7px;font:inherit" maxlength="80" placeholder="Engine, model, language and country">
<hr>
<label for="prompt">Question <span id="intent" class="hint"></span></label>
<textarea id="prompt" readonly rows="2"></textarea>
<div class="row"><button id="copy">Copy question</button><button id="prev">Previous</button><button id="next">Next</button></div>
<form>
<label for="answer">Answer from the engine</label>
<textarea id="answer" required rows="4" maxlength="50000" placeholder="Paste only a completed public answer. Leave out private data."></textarea>
<label for="sources" style="margin-top:12px">Cited pages <span class="hint">· one public URL per line</span></label>
<textarea id="sources" rows="2" placeholder="https://example.org/article"></textarea>
<div class="row"><button type="submit" class="primary">Keep answer</button><button id="download" type="button" disabled>Export JSON</button></div>
</form>
<p id="notice" style="color:#46645c" role="status"></p>
</section>
<p>Answers stay in this tab until you export or close it. The exported file contains full answers. Import it with Distribution Factory’s <code>record_answer_samples</code> tool, then remove the file if no longer needed.</p>
</main><script>
const {site,prompts}=""" + encoded + """;
const $=id=>document.getElementById(id);
let i=0;
const saved=new Map();
$('site').textContent=site;
function show(index) {
  if (($('answer').value || $('sources').value) && !confirm('Discard your unsaved changes?')) return;
  i=(index+prompts.length)%prompts.length;
  $('step').textContent=(i+1)+' / '+prompts.length;
  $('intent').textContent='· '+prompts[i].intent;
  $('prompt').value=prompts[i].question;
  $('copy').textContent='Copy question';
  $('answer').value=''; $('sources').value='';
  $('notice').textContent=saved.size+' observations ready for export.';
  $('download').disabled=!saved.size;
}
$('prev').onclick=()=>show(i-1);
$('next').onclick=()=>show(i+1);
$('copy').onclick=()=>{ $('prompt').select(); $('copy').textContent=document.execCommand('copy')?'Copied':'Copy selected text manually'; };
document.querySelector('form').onsubmit=e=>{
  e.preventDefault();
  const engine=$('engine').value.trim(), answer=$('answer').value.trim();
  if(!engine || !answer){$('notice').textContent='Enter an engine and a completed answer.';return}
  const citations=$('sources').value.split(/\\r?\\n/).map(s=>s.trim()).filter(Boolean);
  try {
    if(citations.length>30) throw Error();
    for(const s of citations){
      const u=new URL(s);
      if(!['https:','http:'].includes(u.protocol)||u.username||u.password) throw Error();
    }
  }catch{$('notice').textContent='Check the URLs. Use up to 30 public links.';return}
  const key=JSON.stringify([engine.toLowerCase(),i]);
  if(saved.has(key)&&!confirm('Replace the earlier answer for this engine and question?'))return;
  if(!saved.has(key)&&saved.size>=100){$('notice').textContent='Export your 100 observations and start another worksheet.';return}
  saved.set(key,{question:prompts[i].question,engine,answer,citations,origin:'observed',observed_at:new Date().toISOString()});
  $('answer').value='';$('sources').value='';show(i+1);
};
$('download').onclick=()=>{
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify([...saved.values()],null,2)],{type:'application/json'}));
  a.download=site+'-answers.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);
};
show(0);
</script></body></html>"""
