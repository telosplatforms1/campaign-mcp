import { sidebar } from "/assets/sidebar.js";
const $ = id => document.getElementById(id);
const inBoard = location.pathname === "/haro/";
const { shell } = sidebar($("app"), {
  folders: $("tabs"), tools: document.querySelector(".tools"),
  site: $("site"), footer: document.querySelector(".df-foot"), standalone: !inBoard,
});
$("navigation").replaceWith(shell);
const token = inBoard ? "" : location.hash.slice(1);
if (!inBoard) history.replaceState(null, "", location.pathname);
let cfg, selected, timer, toastTimer, mode, busy = false, generation = 0;
let tab = "Inbox", sample = false;
let lastFeed=null, feedState="off", checking=false, feedTimer, authTimer, feedVersion=0;
const rows = new Map();
const node = (tag, text, cls="") => {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
};
async function request(path, data="") {
  const res = await fetch("./"+path, {method:"POST", headers:inBoard ? {} : {"X-Session":token}, body:data});
  const info = await res.json();
  if (!res.ok) throw new Error(info.error || "Could not read the digest.");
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
const state = q => q.done ? "Done" : expired(q) ? "Expired" : q.draft.trim() ? "Drafts" : "Inbox";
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
  const focused=[...list.children].indexOf(document.activeElement);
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
  if(!selected) { $("draft").value=""; return }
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
  $("instruction").textContent=expired(q)?"Closed for replies.":sample?"This is a fictional request.":q.url
    ?"Submit your answer on "+q.feed+".":"Verify the original request before replying by email.";
  $("rules").textContent=q.rules;
  $("requirements").hidden=!q.rules;
  $("tags").replaceChildren();
  if(q.human) {
    const restriction=node("span","No AI responses","warn");
    restriction.prepend(icon("shield"));
    $("tags").append(restriction);
  }
  const absolute=q.due?new Date(q.due).toLocaleString(undefined,{month:"short",day:"numeric",
      year:new Date(q.due).getFullYear()!==new Date().getFullYear()?"numeric":undefined,
      hour:"numeric",minute:"2-digit",timeZoneName:"short"}):"";
  $("deadline").textContent=q.withdrawn?"No longer listed":absolute
    ?(expired(q)?"Closed ":"Due ")+absolute:q.when||"Verify deadline";
  $("deadline").title=q.when||"Check the original request";
  $("done").textContent=q.done?"Reopen":"Mark done";
  $("address").hidden=!!q.url||sample;
  $("address").textContent=q.address || (sample?"Example · no recipient":"Check the reply address in the original digest");
  $("copyAddress").hidden=!q.address || expired(q);
  if($("draft").value!==q.draft) $("draft").value=q.draft;
  $("draft").readOnly=expired(q);
  updateCount();
}
function updateCount(){
  const q=selected;
  const n=q.draft.trim().split(/\s+/).filter(Boolean).length;
  const over=(q.words!=null && n>q.words) || (q.minimum!=null && n<q.minimum);
  $("count").textContent=n+(q.words!=null?" / "+(q.minimum?q.minimum+"–":"")+q.words:"")+" words";
  $("count").classList.toggle("over",!!n && over);
  $("copy").disabled=!n || over || expired(q);
}
$("draft").oninput=()=>{
  if (!selected) return;
  const old=tab;
  selected.draft=$("draft").value;
  tab=state(selected);
  if(tab!==old) render(); else updateCount();
};
$("done").onclick=()=>{selected.done=!selected.done;selected=null;render()};
$("back").onclick=()=>{
  $("workspace").classList.remove("reading");
  $("list").querySelector(".active")?.focus();
};
$("search").oninput=$("match").onchange=$("sort").onchange=render;
async function copy(value) {
  if(expired(selected)) {render();return}
  try{await navigator.clipboard.writeText(value);notify("Copied to clipboard")}
  catch{notify("Select the text and copy it manually.")}
}
$("copy").onclick=()=>copy(selected.draft.trim());
$("copyAddress").onclick=()=>copy(selected.address);
function add(items){
  let count=0;
  for(const item of items) if(!rows.has(item.id)){
    rows.set(item.id,{...item,draft:"",done:false});count++;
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
  mailButton("Check "+cfg.source);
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
  panel("sync","Check "+cfg.source,"Check inbox");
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
      if($("auto").checked){timer=setInterval(sync,900000);mailButton("Stop auto-check")}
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
function unsaved(){return [...rows.values()].some(q=>q.draft.trim())}
$("clear").onclick=()=>{
  if(unsaved()&&!confirm("Remove all questions and unsaved drafts?"))return;
  if(feedState!=="off"||checking) disconnectFeed();
  generation++;stop();rows.clear();selected=null;sample=false;tab="Inbox";
  $("search").value="";$("match").checked=false;$("demo").disabled=false;
  $("status").textContent="Session cleared.";
  $("workspace").classList.remove("reading");
  $("original").removeAttribute("href");
  for(const id of ["title","outlet","body","rules","address","deadline","tags"]) $(id).replaceChildren();
  render();
};
window.addEventListener("beforeunload",e=>{if(unsaved()){e.preventDefault();e.returnValue=true}});
function feedControls(){
  if(!cfg.feed) return;
  const active=feedState==="connected", pending=feedState==="pending";
  const dock=!rows.size && !active ? $("startDock") : $("feedDock");
  if($("feed").parentElement!==dock)dock.prepend($("feed"));
  $("feed").hidden=sample;
  $("feed").classList.toggle("primary",!rows.size && !active);
  $("feed").disabled=sample||checking||pending;
  $("feed").textContent=active?"Refresh questions":pending?"Waiting for sign-in":"Sign in with "+cfg.feed;
  $("feedPanel").hidden=feedState==="off" && !$("feedInfo").textContent;
  $("feedName").textContent=cfg.feed;
  if(active && !checking && lastFeed){
    const items=[...rows.values()].filter(q=>q.feed && !q.withdrawn);
    const fits=items.filter(q=>matches(q).length && !expired(q)).length;
    $("feedInfo").textContent=lastFeed.size+" HARO requests · "+fits+" topic matches · "+lastFeed.count+" new"+
      (lastFeed.skipped?" · "+lastFeed.skipped+" unreadable":"")+" · "+lastFeed.time;
  }
  $("pollLabel").hidden=!active;
  $("loginLink").hidden=!pending||!$("loginLink").hasAttribute("href");
  $("logout").hidden=feedState==="off";
  $("logout").textContent=pending?"Cancel":"Disconnect";
  $("start").hidden=!active;
  $("start").disabled=checking;
  $("demo").disabled=busy||!!timer||checking||active||pending;
  $("explain").textContent=active?"No open HARO questions yet. Refresh later or import a digest.":
    "Use your free "+cfg.feed+" account to find journalist requests that match your topics.";
}
function pauseFeed(){
  lastFeed=null;clearInterval(feedTimer);clearTimeout(authTimer);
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
      if(current.has(id))Object.assign(q,current.get(id),{withdrawn:false});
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
  if($("poll").checked)feedTimer=setInterval(refreshFeed,900000);
};
request("config").then(info=>{
  cfg=info;
  feedState=cfg.feedState||"off";
  $("app").hidden=false;
  if(cfg.sites?.length>1){
    $("sites").hidden=false;
    $("sites").add(new Option("Custom topics",""));
    for(const profile of cfg.sites) $("sites").add(new Option(profile.site,profile.site));
  }
  $("site").textContent=cfg.site;
  $("sync").hidden=!cfg.source;
  mailButton("Check "+cfg.source);
  $("permission").textContent=cfg.source==="Apple Mail"?"Allow access to Mail on this Mac when prompted. Only use this if your HARO subscription arrives in a configured inbox.":"This uses the IMAP account configured at launch in read-only mode.";
  if(cfg.source) $("explain").textContent="Check "+cfg.source+" or import a HARO digest to find relevant requests.";
  render();
  if(feedState==="connected")refreshFeed();
  if(feedState==="pending")awaitConsent(feedVersion);
  setInterval(()=>{if(rows.size){if(selected&&expired(selected)&&tab!=="Done")tab="Expired";render()}},30000);
}).catch(e=>{$("error").hidden=false;$("error").textContent=e.message+" If the server stopped, restart the app."});
