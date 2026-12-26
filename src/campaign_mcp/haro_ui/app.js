import { sidebar } from "/assets/sidebar.js";
if (document.getElementById("app")) mountInbox(document);

export function mountInbox(root) {
const $ = id => root.getElementById(id);
const inBoard = root !== document;
if (inBoard) {
  const desk = root.querySelector(".desk");
  desk.querySelector("header").after($("navigation"));
  root.querySelector(".df-foot").remove();
} else {
  const { shell } = sidebar($("app"), {
    folders: $("tabs"), tools: root.querySelector(".tools"),
    site: $("site"), footer: root.querySelector(".df-foot"), standalone: true,
  });
  $("navigation").replaceWith(shell);
}
const token = inBoard ? "" : location.hash.slice(1);
if (!inBoard) history.replaceState(null, "", location.pathname);
let cfg, selected, timer, toastTimer, mode, busy = false, generation = 0;
let tab = "Inbox", sample = false;
let lastFeed=null, feedState="off", checking=false, feedTimer, authTimer, feedVersion=0;
const rows = new Map();
const draft = $("draft");
const formatButtons = [...$("formatAnswer").querySelectorAll("button")];
const node = (tag, text, cls="") => {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
};
async function request(path, data="") {
  const res = await fetch((inBoard ? "/haro/" : "./")+path, {method:"POST", headers:inBoard ? {} : {"X-Session":token}, body:data});
  const info = await res.json();
  if (!res.ok) throw Object.assign(new Error(info.error || "Could not read the digest."),{server:true});
  return info;
}
function notify(text) {
  $("toast").textContent=text;
  $("toast").hidden=false;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>$("toast").hidden=true,3200);
}
const expiry = q => q.due ? Date.parse(q.due) : Infinity;
const expired = q => q.withdrawn || expiry(q) <= Date.now();
const state = q => q.done ? "Done" : expired(q) ? "Expired" : q.edited && q.draft.trim() ? "Drafts" : "Inbox";
const matches = q => topicMatches(q, cfg.topics);
function due(q) {
  if (q.withdrawn) return "No longer listed";
  if (!q.due) return "Verify deadline";
  const min = Math.ceil((expiry(q)-Date.now())/60000);
  if (min<=0) return "Expired";
  return "Due in " + (min<60 ? min+"m" : min<1440 ? Math.floor(min/60)+"h "+(min%60)+"m" : Math.floor(min/1440)+"d "+Math.floor(min%1440/60)+"h");
}
function icon(name) {
  const ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg");
  svg.setAttribute("aria-hidden","true");
  const use=document.createElementNS(ns,"use");
  use.setAttribute("href","#i-"+name);
  svg.append(use);
  return svg;
}
function tabs(){
  for (const name of ["Inbox","Drafts","Done","Expired"]){
    const id="tab"+name;
    let b=$(id);
    if(!b){
      b=node("button","");
      b.id=id;
      b.append(icon(name.toLowerCase()),node("span",name),node("span","","number"));
      b.onclick=()=>{
        tab=name;selected=null;
        $("workspace").classList.remove("reading");
        render();
      };
      $("tabs").append(b);
    }
    b.lastChild.textContent=[...rows.values()].filter(q=>state(q)===name).length;
    b.title=name+" "+b.lastChild.textContent;
    b.setAttribute("aria-label",b.title);
    b.setAttribute("aria-pressed",tab===name);
    b.disabled=!rows.size;
  }
}
function mailButton(text){
  $("syncText").textContent=text;
  $("sync").title=text;
}
function openReader(q){
  if(selected!==q)$("reader").scrollTop=0;
  selected=q;
  $("workspace").classList.add("reading");
  render();
  if(matchMedia("(max-width: 760px)").matches){
    $("back").focus({preventScroll:true});
    window.scrollTo(0,0);
  }
}
function render() {
  $("app").classList.toggle("empty",!rows.size);
  $("welcome").hidden=!!rows.size;
  $("workspace").hidden=!rows.size;
  $("clear").hidden=!rows.size && !timer && feedState==="off";
  feedControls();
  $("banner").hidden=!sample;
  $("banner").textContent="Example requests";
  $("clear").title=sample?"Exit example":"Clear session";
  $("clear").querySelector("span").textContent=$("clear").title;
  $("import").hidden=inBoard;
  $("import").disabled=sample;
  $("sync").disabled=busy||sample;
  tabs();
  $("backLabel").textContent="Back to "+tab;
  const text=$("search").value.toLowerCase().trim();
  const items=[...rows.values()].filter(q=>state(q)===tab && (!$("match").checked || matches(q).length)
    && [q.title,q.body,q.outlet,q.category,q.rules].join(" ").toLowerCase().includes(text));
  items.sort((a,b)=>($("sort").value==="fit" && matches(b).length-matches(a).length) || expiry(a)-expiry(b));
  if(!items.includes(selected)) selected=items[0];
  const list=$("list");
  const focused=[...list.children].indexOf(root.activeElement);
  const buttons=items.map(q=>{
    const button=node("button","",q===selected?"active":"");
    button.setAttribute("aria-current",q===selected?"true":"false");
    const meta=node("span","","row meta");
    meta.append(node("strong",q.outlet||"Unknown outlet"),node("span",due(q).replace("Due in ",""),"time"));
    button.append(meta,node("span",q.title,"summary"));
    const fit=matches(q);
    if(fit.length) {
      const line=node("span",fit[0],"match");
      line.prepend(icon("topics"));
      button.append(line);
    }
    button.onclick=()=>openReader(q);
    return button;
  });
  list.replaceChildren(...buttons);
  if(focused>=0) buttons[focused]?.focus({preventScroll:true});
  if(!items.length) {
    const filtered=text||$("match").checked;
    const msg=filtered?"No questions match these filters.":({
      Inbox:"You’ve reviewed every request in this inbox.",
      Drafts:"Start writing in the inbox to see your drafts here.",
      Done:"Requests you mark done will appear here.",
      Expired:"No expired requests."
    })[tab];
    list.append(node("p",msg,"fine"));
    if(filtered){
      const reset=node("button","Clear filters","quiet");
      reset.onclick=()=>{$("search").value="";$("match").checked=false;render()};
      list.append(reset);
    }
    $("workspace").classList.remove("reading");
  }
  $("blank").hidden=!!selected;
  $("reader").hidden=!selected;
  answerControls();
  if(!selected) { draft.replaceChildren(); $("facts").value=""; $("result").textContent=""; return }
  const q=selected;
  $("outlet").textContent=q.outlet||"Unknown outlet";
  // A feed may supply only one long passage. Never repeat its first line as a heading.
  const showTitle=!q.feed || q.title===q.body || (!q.title.endsWith("…") && q.body.startsWith(q.title+"\n"));
  $("title").hidden=!showTitle;
  $("title").textContent=showTitle?q.title:"";
  $("body").textContent=showTitle && q.body.startsWith(q.title)?q.body.slice(q.title.length).trim():q.body;
  $("body").hidden=!$("body").textContent;
  $("original").hidden=!q.url;
  $("original").removeAttribute("href");
  if(q.url) {
    $("original").href=q.url;
    $("original").replaceChildren("Open on "+q.feed,icon("link"));
  }
  $("instruction").textContent=q.withdrawn?"No longer listed.":expired(q)?"Closed for replies."
    :sample?"This is a fictional request.":q.url?"":"Verify the original request before replying by email.";
  $("rules").textContent=q.rules;
  $("requirements").hidden=!q.rules;
  $("tags").replaceChildren();
  if(q.human) {
    const restriction=node("span","No AI responses","warn");
    restriction.prepend(icon("shield"));
    $("tags").append(restriction);
  }

  $("address").hidden=!!q.url||sample;
  $("address").textContent=q.address || (sample?"Example · no recipient":"Check the reply address in the original digest");
  $("copyAddress").hidden=!q.address || expired(q);
  if(q.human || expired(q)) { q.suggestion=""; if(!q.edited) q.draft=""; }
  if(!q.edited && q.suggestion) q.draft=q.suggestion;
  if(q.draftHtml) {
    if(draft.innerHTML!==q.draftHtml) draft.innerHTML=q.draftHtml;
  } else if(draft.children.length || draft.textContent!==q.draft) {
    draft.textContent=q.draft;
  }
  const readOnly=expired(q)||!!q.sending||!!q.delivery;
  draft.contentEditable=String(!readOnly);
  draft.setAttribute("aria-readonly",String(readOnly));
  for(const button of formatButtons) button.disabled=readOnly;
  updateCount();
}
function updateCount(){
  const q=selected;
  const n=q.draft.trim().split(/\s+/).filter(Boolean).length;
  const over=(q.words!=null && n>q.words) || (q.minimum!=null && n<q.minimum);
  $("count").textContent=n+(q.words!=null?" / "+(q.minimum?q.minimum+"–":"")+q.words:"")+" words";
  $("count").classList.toggle("over",!!n && over);
  $("copy").disabled=!n || over || expired(q);
  $("copyLabel").textContent=q.feed==="Connectively" && q.url?"Copy answer & open Connectively":"Copy answer";
  const size=Array.from(q.draft.trim()).length;
  if(canSubmit(q))$("count").textContent+=" · "+size+" chars";
  $("send").disabled=!canSubmit(q)||(q.human && q.aiDraft)||!$("expert").value||over||size<100||size>2500||drafting;
}
draft.oninput=()=>{
  if (!selected) return;
  const old=tab;
  selected.version++;selected.edited=true;selected.draft=draft.innerText;
  selected.draftHtml=selected.draft.trim()?draft.innerHTML:"";
  if(!selected.draft.trim())selected.aiDraft=false;
  tab=state(selected);
  if(tab!==old) render(); else updateCount();
};
// Pasted and dropped HTML must never enter the stored draft.
draft.onpaste=event=>{
  event.preventDefault();
  if(draft.isContentEditable && event.clipboardData) {
    document.execCommand("insertText",false,event.clipboardData.getData("text/plain"));
  }
};
draft.ondrop=event=>event.preventDefault();
for(const button of formatButtons) {
  button.onmousedown=event=>event.preventDefault();
  button.onclick=()=>{
    if(!draft.isContentEditable)return;
    draft.focus();
    document.execCommand(button.dataset.format);
  };
}
$("done").onclick=()=>{selected.done=!selected.done;selected=null;render()};
$("back").onclick=()=>{
  $("workspace").classList.remove("reading");
  $("list").querySelector(".active")?.focus();
};
$("search").oninput=$("match").onchange=$("sort").onchange=render;
async function copy(value, html="") {
  if(expired(selected)) {render();return}
  try{
    if(html && typeof ClipboardItem==="function" && navigator.clipboard.write) {
      await navigator.clipboard.write([new ClipboardItem({
        "text/plain":new Blob([value],{type:"text/plain"}),
        "text/html":new Blob([html],{type:"text/html"})
      })]);
    } else {
      await navigator.clipboard.writeText(value);
    }
    notify("Copied to clipboard");
  }
  catch{notify("Select the text and copy it manually.")}
}
$("copy").onclick=()=>{
  const q=selected;
  if(!q || expired(q)) {render();return}
  copy(q.draft.trim(),q.draftHtml);
  if(q.feed==="Connectively" && q.url) $("original").click();
};
$("copyAddress").onclick=()=>copy(selected.address);
let drafting=false;
const canSubmit=q=>q.feed && q.questionId && q.due && !expired(q) &&
  !q.done && !q.delivery && !q.sending && feedState==="connected" && (!q.human || cfg.humanAnswerSubmission);
const eligible=q=>canSubmit(q) && !q.human;
const candidates=()=>[...rows.values()].filter(q=>eligible(q) && !q.edited && matches(q).length)
  .sort((a,b)=>matches(b).length-matches(a).length || expiry(a)-expiry(b)).slice(0,5);
const postAnswer=(action,data)=>request("answers/"+action,JSON.stringify(data));
function answerControls(){
  $("batch").hidden=feedState!=="connected" || sample;
  const count=candidates().length;
  $("prepare").textContent=drafting?"Drafting…":"Draft matches"+(count?" ("+count+")":"");
  $("prepare").disabled=drafting || !count;
  $("client").disabled=drafting;
  const q=selected;
  if(!q)return;
  $("assist").hidden=!eligible(q);
  $("delivery").hidden=!canSubmit(q);
  $("humanDelivery").hidden=!q.human;
  $("humanDelivery").textContent=q.aiDraft?
    "Clear the Humanizer draft and write your own answer before submitting.":
    "For this request, submit an answer you wrote without AI assistance.";
  $("facts").value=q.notes||"";
  $("generate").disabled=drafting;
  $("generate").textContent=(q.draft?"Redraft":"Draft")+" with Humanizer";
  $("result").textContent=q.delivery==="sent"?"Submitted to Connectively.":q.delivery==="unknown"?
    "Delivery unconfirmed. Check submitted answers on Connectively before trying again.":q.message||"";
  $("done").disabled=!!q.delivery || !!q.sending;
  $("done").textContent=q.delivery==="sent"?"Submitted":q.done?"Reopen":"Mark done";
}
$("facts").oninput=()=>{selected.notes=$("facts").value;selected.version++};
async function prepare(list){
  if(drafting || !list.length)return;
  const client=$("client").value, version=feedVersion, site=cfg.site||"";
  const jobs=list.map(q=>({q,revision:q.revision,edit:q.version,topics:matches(q).join(", ")}));
  const labels=list.map(q=>q.title).join("\n\n");
  if(!confirm("Share these questions, outlets, matching topics, site ("+(site||"none")+
    ") and your notes with "+$("client").selectedOptions[0].text+"? This uses your plan. Humanizer will edit each draft. Nothing will be sent to reporters.\n\n"+
    labels+(list.some(q=>q.draft)?"\n\nReplace the current draft if successful?":"")))return;
  drafting=true;
  let ready=0;
  try{
    for(const [i,{q,revision,edit,topics}] of jobs.entries()){
      if(version!==feedVersion || site!==(cfg.site||"") || !$("app").isConnected)break;
      if(!eligible(q)||q.version!==edit||q.revision!==revision)continue;
      $("progress").textContent="Drafting "+(i+1)+" of "+jobs.length+"…";
      q.message="Preparing a draft with Humanizer…";answerControls();if(selected)updateCount();
      try{
        const r=await postAnswer("draft",{client,share:true,id:q.id,revision,site,topics,notes:q.notes||""});
        if(version!==feedVersion || !eligible(q)||q.version!==edit||q.revision!==revision || site!==(cfg.site||"")){
          q.message="Question or notes changed. Draft discarded.";continue;
        }
        q.draft=r.answer;q.draftHtml="";q.aiDraft=true;q.edited=true;q.version++;ready++;
        q.message="Humanizer draft"+(site?" for "+site:"")+" · Verify claims before submitting.";
        if(jobs.length===1 && selected===q)tab="Drafts";
      }catch(e){q.message=e.message}
      render();
    }
  }finally{
    drafting=false;
    $("progress").textContent=version===feedVersion?ready+" of "+jobs.length+" ready in Drafts.":"";
    render();
  }
}
$("prepare").onclick=()=>prepare(candidates());
$("generate").onclick=()=>prepare([selected]);
$("profiles").onclick=async()=>{
  const version=feedVersion;
  $("profiles").disabled=true;
  try{
    const {profiles}=await postAnswer("profiles",{});
    if(version!==feedVersion)return;
    if(!profiles.length)throw new Error("No active expert profiles available.");
    $("expert").replaceChildren(new Option("Choose expert",""),...profiles.map(p=>new Option(p.name,p.id)));
    $("expert").hidden=false;$("profiles").hidden=true;if(selected)updateCount();
  }catch(e){notify(e.message)}
  finally{$("profiles").disabled=false}
};
$("expert").onchange=updateCount;
$("send").onclick=async()=>{
  const q=selected, answer=q.draft.trim(), profile=Number($("expert").value);
  if(!canSubmit(q)||!profile||$("send").disabled)return;
  const authorship=q.human?"\n\nBy confirming, you attest that you wrote this answer without AI assistance.":"";
  if(!confirm("Submit to "+q.outlet+" as "+$("expert").selectedOptions[0].text+" on Connectively?"+authorship+"\n\n"+q.body+"\n\nYour answer\n\n"+answer))return;
  if(!canSubmit(q))return;
  q.sending=true;q.message="Submitting…";render();
  try{
    const result=await postAnswer("submit",{approved:true,humanWritten:!!q.human,id:q.id,revision:q.revision,profile,answer});
    q.delivery=result.delivery;
  }catch(e){
    if(e.server)q.message=e.message;
    else q.delivery="unknown";
  }finally{
    q.sending=false;
    if(q.delivery==="sent"){q.done=true;if(selected===q)tab="Done"}
    render();
  }
};
function suggest(q){
  const topic=matches(q)[0];
  if(!topic || sample || q.human || expired(q) || q.draft || !cfg.site) return;
  const answer=cfg.comments?.[cfg.site]?.[topic];
  if(!answer || (q.words && answer.split(/\s+/).length>q.words)) return;
  q.suggestion="Hello,\n\nRegarding “"+q.title.slice(0,120)+"” — "+answer+"\n\nhttps://"+cfg.site;
}
function add(items){
  let count=0;
  for(const item of items) if(!rows.has(item.id)){
    const row={...item,draft:"",version:0,done:item.delivery==="sent"};
    rows.set(item.id,row);count++;
    if(!row.feed)suggest(row);
  }
  return count;
}
function panel(kind, title, confirm){
  mode=kind;
  for(const id of ["paste","topic","sync","feed"]) $(id+"Pane").hidden=id!==kind;
  $("dialogTitle").textContent=title;
  $("confirm").textContent=confirm;
  $("notice").textContent="";
  $("terms").value=cfg.topics.join(", ");
  $("sites").value=cfg.site;
  $("dialog").showModal();
}
$("import").onclick=()=>panel("paste","Import a digest","Import questions");
$("start").onclick=()=>$(cfg.feed && feedState==="off" ? "feed" : "import").click();
$("topics").onclick=()=>panel("topic","Topics to match","Apply topics");
$("sites").onchange=()=>{
  const profile=cfg.sites.find(s=>s.site===$("sites").value);
  $("terms").value=(profile?.topics||[]).join(", ");
};
$("close").onclick=()=>$("dialog").close();
$("dialog").onclose=()=>{$("paste").value="";$("file").value=""};
$("demo").onclick=async()=>{
  try {
    const result=await request("example");
    if(rows.size||busy||timer||checking||feedState!=="off"||$("dialog").open) return;
    sample=true;add(result.items);render();
    $("status").textContent="";
  } catch(e){notify(e.message)}
};
function stop(){
  clearInterval(timer);timer=null;
  mailButton("Connect "+cfg.source);
}
async function sync(){
  if(busy||sample) return;
  const version=generation;
  busy=true;
  $("demo").disabled=true;
  $("sync").disabled=true;
  $("status").textContent="Checking "+cfg.source+"…";
  try{
    const result=await request("sync");
    if(version!==generation) return;
    const count=add(result.items);
    $("status").textContent="Checked "+cfg.source+" at "+new Date().toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"})+" · "+
      (result.items.length ? count+" new questions" : "No readable digests found")+
      (result.skipped?" · "+result.skipped+" skipped, check the original inbox":"")+(timer?" · Every 15 min":"");
  } catch(e){if(version===generation){stop();$("status").textContent=e.message}}
  finally{busy=false;$("demo").disabled=!!timer;render()}
}
$("sync").onclick=()=>{
  if(timer){stop();$("demo").disabled=false;$("status").textContent="Automatic checks stopped.";render();return}
  panel("sync","Connect "+cfg.source,"Connect");
};
$("confirm").onclick=async()=>{
  $("confirm").disabled=true;
  const version=generation;
  try{
    if(mode==="feed"){
      $("dialog").close();
      await connectFeed();
    }else if(mode==="topic"){
      if(!$("sites").hidden) {
        cfg.site=$("sites").value;
        $("site").textContent=cfg.site;
      }
      cfg.topics=[...new Set($("terms").value.split(",").map(s=>s.trim()).filter(Boolean))];
    }else if(mode==="sync"){
      if($("auto").checked){timer=setInterval(() => { if ($("app").isConnected) sync(); },900000);mailButton("Stop auto-check")}
      $("dialog").close();
      await sync();return;
    }else{
      const jobs=[...$("file").files].map(f=>[f.name.toLowerCase().endsWith(".txt")?"paste":"file",f]);
      if($("paste").value.trim()) jobs.push(["paste",$("paste").value]);
      if(!jobs.length) throw new Error("Paste a digest or choose an email file.");
      const items=[];let skipped=0;
      for(const [path,body] of jobs){
        const result=await request(path,body);
        if(!result.items.length) skipped++;
        items.push(...result.items);
      }
      if(version!==generation || !$("dialog").open || sample) return;
      if(!items.length) throw new Error("No HARO questions found. Include the Summary: and Query: sections from the original digest.");
      const count=add(items);
      $("search").value="";$("match").checked=false;
      tab=items.every(expired)?"Expired":"Inbox";
      $("status").textContent=count+" new questions · "+(items.length-count)+" already here"+(skipped?" · "+skipped+" unreadable digests":"");
    }
    $("dialog").close();render();
  }catch(e){$("notice").textContent=e.message}
  finally{$("confirm").disabled=false}
};
function unsaved(){return [...rows.values()].some(q=>q.edited && q.draft.trim())}
$("clear").onclick=()=>{
  if(unsaved()&&!confirm("Remove all questions and unsaved drafts?"))return;
  if(feedState!=="off"||checking) disconnectFeed();
  generation++;stop();rows.clear();selected=null;sample=false;tab="Inbox";
  $("search").value="";$("match").checked=false;$("demo").disabled=false;
  $("status").textContent="Session cleared.";
  $("workspace").classList.remove("reading");
  $("original").removeAttribute("href");
  for(const id of ["title","outlet","body","rules","address","tags"]) $(id).replaceChildren();
  render();
};
window.addEventListener("beforeunload",e=>{if(unsaved()){e.preventDefault();e.returnValue=true}});
function feedControls(){
  if(!cfg.feed) return;
  const active=feedState==="connected", pending=feedState==="pending";
  const dock=!rows.size && !active ? $("startDock") : $("feedDock");
  if($("feed").parentElement!==dock)dock.prepend($("feed"));
  $("feed").hidden=sample||active;
  $("feed").classList.toggle("primary",!rows.size && !active);
  $("feed").disabled=sample||checking||pending;
  $("feed").textContent=pending?"Waiting for sign-in":"Sign in with "+cfg.feed;
  $("feedPanel").hidden=feedState==="off" && !$("feedInfo").textContent;
  $("feedName").textContent=cfg.feed;
  if(active && !checking && lastFeed){
    const items=[...rows.values()].filter(q=>q.feed && !q.withdrawn);
    const fits=items.filter(q=>matches(q).length && !expired(q)).length;
    $("feedInfo").textContent=lastFeed.size+" HARO requests · "+fits+" topic matches · "+lastFeed.count+" new"+
      (lastFeed.skipped?" · "+lastFeed.skipped+" unreadable":"")+" · "+lastFeed.time;
  }
  $("pollLabel").hidden=true;
  $("loginLink").hidden=!pending||!$("loginLink").hasAttribute("href");
  $("logout").hidden=feedState==="off";
  $("logout").textContent=pending?"Cancel":"Disconnect";
  $("start").hidden=true;
  $("start").disabled=checking;
  $("demo").disabled=busy||!!timer||checking||active||pending;
  $("explain").hidden = !active;
  $("explain").textContent = active ? "No open requests." : "";
}
function pauseFeed(){
  $("expert").replaceChildren();$("expert").hidden=true;$("profiles").hidden=false;
  $("progress").textContent="";
  lastFeed=null;clearInterval(feedTimer);feedTimer=null;clearTimeout(authTimer);
  $("poll").checked=false;
  $("loginLink").removeAttribute("href");
}
function feedFailed(){
  pauseFeed();
  feedState="off";
  $("feedInfo").textContent="Connection unavailable. Try again or import an email digest.";
}
async function disconnectFeed(){
  const version=++feedVersion;
  pauseFeed();
  feedState="off";checking=true;
  $("feedInfo").textContent="Disconnecting…";
  feedControls();
  try{
    await request("feed/disconnect");
    $("feedInfo").textContent="";
  }catch{ $("feedInfo").textContent="Could not disconnect. Stop the local server to end this session." }
  finally{ if(version===feedVersion){checking=false;render()} }
}
async function refreshFeed(){
  if(checking||sample||feedState!=="connected")return;
  if (!feedTimer) feedTimer=setInterval(()=>{if ($("app").isConnected) refreshFeed()},900000);
  const version=feedVersion;
  checking=true;
  $("feedInfo").textContent="Checking open HARO questions…";
  feedControls();
  try{
    const result=await request("feed/refresh");
    if(version!==feedVersion)return;
    const current=new Map(result.items.map(q=>[q.id,q]));
    const count=add(result.items);
    for(const [id, q] of rows){
      if(!q.feed)continue;
      if(current.has(id)){
        const next=current.get(id);
        if(q.revision!==next.revision && q.edited)q.message="Question updated. Review the original and your draft again.";
        Object.assign(q,next,{withdrawn:false,delivery:next.delivery||q.delivery});
        if(q.delivery==="sent")q.done=true;
      }
      else if(!result.skipped)q.withdrawn=true;
    }
    lastFeed={size:result.items.length,count,skipped:result.skipped,
      time:new Date().toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"})};
  }catch{if(version===feedVersion)feedFailed()}
  finally{if(version===feedVersion){checking=false;render()}}
}
async function awaitConsent(version){
  if(version!==feedVersion)return;
  try{
    const res=await request("feed/status");
    if(version!==feedVersion)return;
    if(res.state==="pending"){
      authTimer=setTimeout(()=>awaitConsent(version),1800);
      return;
    }
    pauseFeed();
    feedState=res.state;
    if(feedState==="connected"){await refreshFeed();return}
    feedFailed();
  }catch{if(version===feedVersion)feedFailed()}
  render();
}
async function connectFeed(){
  const version=++feedVersion;
  const popup=window.open("about:blank","_blank");
  if(popup)popup.opener=null;
  checking=true;
  $("feedInfo").textContent="Preparing secure sign-in…";
  feedControls();
  try{
    const res=await request("feed/connect");
    if(version!==feedVersion){if(popup)popup.close();return}
    const url=new URL(res.url);
    if(url.protocol!=="https:")throw new Error();
    feedState="pending";
    $("feedInfo").textContent="Finish sign-in in your browser.";
    $("loginLink").href=url.href;
    if(popup&&!popup.closed)popup.location.replace(url.href);
    awaitConsent(version);
  }catch{
    if(popup)popup.close();
    if(version===feedVersion)feedFailed();
  }finally{if(version===feedVersion){checking=false;render()}}
}
$("feed").onclick=()=>{
  if(feedState==="connected")return refreshFeed();
  $("authText").textContent="Read open HARO requests with your free account. Access lasts until you disconnect or stop the local server.";
  panel("feed","Connect "+cfg.feed,"Continue to "+cfg.feed);
};
$("logout").onclick=disconnectFeed;
$("poll").onchange=()=>{
  clearInterval(feedTimer);
  if($("poll").checked)feedTimer=setInterval(() => { if ($("app").isConnected) refreshFeed(); },900000);
};
request("config").then(info=>{
  cfg=info;
  $("sort").value="fit";
  $("auto").checked=true;
  $("start").hidden=inBoard;
  if(inBoard && cfg.sites?.length){
    let site;
    try{site=sessionStorage.getItem("distribution-factory.site")}catch{}
    const selectedSite=cfg.sites.find(s=>s.site===site)||cfg.sites[0];
    cfg.site=selectedSite.site;
    cfg.topics=selectedSite.topics;
  }
  feedState=cfg.feedState||"off";
  $("app").hidden=false;
  if(cfg.sites?.length>1){
    $("sites").hidden=false;
    $("sites").add(new Option("Custom topics",""));
    for(const profile of cfg.sites) $("sites").add(new Option(profile.site,profile.site));
  }
  $("site").textContent=cfg.site;
  $("sync").hidden=!cfg.source;
  mailButton("Connect "+cfg.source);
  $("permission").textContent=cfg.source==="Apple Mail"?"Allow access to Mail on this Mac when prompted. Only use this if your HARO subscription arrives in a configured inbox.":"This uses the IMAP account configured at launch in read-only mode.";
  render();
  if(feedState==="connected")refreshFeed();
  if(feedState==="pending")awaitConsent(feedVersion);
  setInterval(()=>{if(rows.size){if(selected&&expired(selected)&&tab!=="Done")tab="Expired";render()}},30000);
}).catch(e=>{$("error").hidden=false;$("error").textContent=e.message+" If the server stopped, restart the app."});
}
