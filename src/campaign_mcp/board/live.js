import { h, icon } from './dom.js';
import { audienceText } from './targeting.js';
import { spendSummary } from './delivery.js';

function metrics(data) {
  const number = (value, digits=0, suffix='') => Number.isFinite(value) ?
    value.toLocaleString(undefined,{minimumFractionDigits:digits,maximumFractionDigits:digits})+suffix : '—';
  const money = value => Number.isFinite(value) ? data.currency+' '+number(value,2) : '—';
  const pairs = [
    ['Spend',money(data?.spend)],['Impressions',number(data?.impressions)],
    ['Clicks',number(data?.clicks)],['Click rate',number(data?.ctr_pct,2,'%')],
    ['Cost per click',money(data?.cpc)],['CPM',money(data?.ecpm)]
  ];
  return pairs.map(([label,value])=>h('div',{},h('dt',{},label),h('dd',{},value)));
}

export function livePanel(board,item,launch) {
  const revision=board.data.revision;
  const platform=board.spec(item).platform;
  const status=h('span',{class:'delivery-pill',role:'status'},board.deliveryStatus?.get(item.id)||'Checking delivery');
  const range=h('select',{'aria-label':'Reporting period'},
    [1,7,30].map(days=>h('option',{value:String(days)},days===1?'Today':'Last '+days+' days')));
  board.reportPeriods ??= new Map();
  range.value=board.reportPeriods.get(item.id)||'7';
  const refresh=h('button',{type:'button',class:'plain'},'Refresh');
  const totals=h('dl',{class:'delivery-metrics'},metrics());
  const note=h('p',{class:'delivery-note','aria-live':'polite'});
  const time=h('small');
  const detail=(title,value)=>h('div',{},h('dt',{},title),h('dd',{},value));
  const spend=item.spend;
  const end=spend?.schedule?.end;
  const url=board.data.landing?.links?.[item.id];
  const link=(href,label)=>h('a',{href,target:'_blank',rel:'noopener noreferrer'},label,h('span',{'aria-hidden':'true'},'↗'));
  const copy=h('button',{type:'button',class:'plain',onclick:async()=>{
    try {await navigator.clipboard.writeText(launch.campaign);copy.textContent='Copied';}
    catch {copy.textContent='Select ID to copy';}
  }},'Copy ID');
  const root=h('section',{class:'delivery-dashboard','aria-label':'Ad delivery'},
    h('div',{class:'delivery-line'},status,time),
    h('dl',{class:'delivery-info'},
      spend && detail('Budget',spendSummary({...spend,schedule:null})),
      detail('Ends',end ? new Date(end).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'}) : 'Ongoing')),
    h('div',{class:'delivery-line'},h('h3',{},launch.platform==='linkedin'?'Ad performance':'Campaign performance'),range),
    totals,note,
    h('div',{class:'delivery-line'},h('a',{href:'/performance'},'Full report',icon('next')),refresh),
    h('section',{class:'delivery-controls'},h('h3',{},'Campaign controls'),
      h('div',{class:'delivery-line'},h('span',{},'Campaign ',launch.campaign),copy),
      launch.manager && link(launch.manager[1],'Open '+launch.manager[0]),
      launch.platform==='linkedin' && h('small',{},'Pause, resume or adjust the budget in Campaign Manager.'),
      url && /^https:\/\//i.test(url) && link(url,'View landing page')),
    item.targeting && h('details',{class:'editor-section'},h('summary',{},h('strong',{},'Targeting at launch'),icon('open')),
      h('p',{},audienceText(item))));
  let serial=0;
  async function load() {
    const id=++serial;
    const current=()=>root.isConnected && board.data.revision===revision && id===serial;
    if (!current()) return;
    refresh.disabled=true;
    note.textContent='Checking '+platform+'…';
    time.textContent='';
    totals.replaceChildren(...metrics());
    try {
      const result=await board.send('/delivery','POST',{item_id:item.id,days:Number(range.value)});
      if (!current()) return;
      status.textContent=result.status;
      totals.replaceChildren(...metrics(result.metrics));
      note.textContent=result.unavailable?'Report unavailable. Check reporting access.':
        !result.metrics?'No data reported for this period.':launch.platform==='linkedin'?'Reporting dates in UTC.':'';
      time.textContent='Updated '+new Date().toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'});
    } catch(error) {
      if(!current()) return;
      status.textContent='Status unavailable';
      note.textContent=error.message;
    }
    if (!current()) return;
    status.classList.toggle('serving',status.textContent==='Live');
    board.deliveryStatus ??= new Map();
    board.deliveryStatus.set(item.id,status.textContent);
    const badge=board.grid.querySelector('[data-delivery-id="'+CSS.escape(item.id)+'"]');
    if (badge) badge.textContent=status.textContent;
    refresh.disabled=false;
  }
  range.onchange=()=>{board.reportPeriods.set(item.id,range.value);load();};
  refresh.onclick=load;
  setTimeout(load,0);
  return root;
}
