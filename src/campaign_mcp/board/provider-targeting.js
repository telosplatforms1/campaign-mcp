import {h,icon} from './dom.js';

// The board stores the same labelled filters that launch verification consumes.
const labels = {titles:'Job titles',seniorities:'Seniority',staffCountRanges:'Company sizes',industries:'Industries'};
function decode(text) {
  const groups = {};
  const source = text.replace(/Audience expansion and LinkedIn Audience Network off\.$/,'')
    .replaceAll('Transportation, Logistics, Supply Chain and Storage','Transportation| Logistics| Supply Chain and Storage');
  for (const line of source.trim().split(/\n|\. /).filter(Boolean)) {
    const index = line.indexOf(':');
    const key = index < 0 ? 'titles' : Object.keys(labels).find(k => labels[k].toLowerCase() === line.slice(0,index).trim().toLowerCase());
    if (!key) return null;
    let part = line.slice(index+1).replace(/\.$/,'');
    if (key==='staffCountRanges') part=part.replaceAll(' and ',',');
    (groups[key] ||= []).push(...part.split(',').map(v=>v.trim().replaceAll('|',',')).filter(Boolean));
  }
  return groups;
}

export function linkedInReviewGroups(terms) {
  const groups=decode(terms);
  if (!groups || !Object.keys(groups).length) return null;
  return Object.entries(groups).map(([key,values])=>[labels[key],values]);
}

export function providerControls(view,item,{language,terms,age,countries,country,picker:countryPicker,commit,field}) {
  const channel = item.placement.split('_')[0];
  const linkedin = channel==='linkedin';
  const meta = ['instagram','facebook'].includes(channel);
  const google = ['google','youtube'].includes(channel);
  const fixed = item.placement==='instagram_carousel';
  const refreshers = [];
  const account = h('select',{'aria-label':'Source account',hidden:true});
  const note = h('small',{role:'status'});
  const cache = new Map();
  const request = (facet,query='',plan) => {
    const body = JSON.stringify({placement:item.placement,facet,query,account:account.value,plan});
    if (!cache.has(body)) {
      const fallback = view.targetingDefaults?.[channel]?.[facet];
      const result = view.request('/targeting',{method:'POST',headers:{'Content-Type':'application/json'},body,
        signal:fallback ? AbortSignal.timeout(5000) : undefined})
        .then(data=>fallback && !data?.options?.length ? fallback : data)
        .catch(error=>{if(fallback) return fallback; throw error;});
      cache.set(body,result);
      result.then(data=>{if(data?.fallback) cache.delete(body);},()=>cache.delete(body));
    }
    return cache.get(body);
  };
  const closeAll = [];
  account.onchange=()=>{closeAll.forEach(close=>close());note.textContent='Choose a filter to load options from this account.';};
  function picker(facet,title,choose,{search=false,placeholder}={}) {
    const output = h('div',{class:'provider-results',hidden:true});
    let sequence=0,timer;
    function close() { sequence++; clearTimeout(timer); output.hidden=true; output.replaceChildren(); }
    closeAll.push(close);
    const trigger = search ? h('input',{type:'search',autocomplete:'off',maxLength:100,
      placeholder:placeholder || 'Search '+title.toLowerCase(),'aria-label':title}) :
      h('button',{type:'button',class:'dropdown-trigger',onclick:()=>output.hidden ? load() : close()},placeholder || 'Browse '+title.toLowerCase(),icon('open'));
    const wrap = h('div',{class:'provider-picker'},trigger,output);
    wrap.addEventListener('keydown',event=>{if(event.key==='Escape'){close();trigger.focus();}});
    async function load() {
      closeAll.forEach(close=>close());
      note.textContent='';
      const id=sequence;
      const query=search ? trigger.value.trim() : '';
      if (search && query.length<2) return;
      output.hidden=false;
      const status=h('small',{role:'status'},'Checking provider…');
      output.append(status);
      try {
        const data=await request(facet,query);
        if(id!==sequence || !wrap.isConnected) return;
        if(data.accounts) {
          account.hidden=false;
          account.replaceChildren(h('option',{value:''},'Choose a source account'),...Object.entries(data.accounts).map(([value,label])=>h('option',{value},label)));
          close();account.focus();return;
        }
        status.textContent=data.options.length ? data.source || item.placement.split('_')[0]+' Ads' : 'No matches found';
        const list=h('div',{class:'provider-list'});
        for(const {value,label} of data.options) {
          list.append(h('button',{type:'button',onclick:()=>{
            if(choose(value)===false) return;
            if(search) trigger.value='';
            close();commit();
          }},label));
        }
        if(data.options.length>12) {
          const filter=h('input',{type:'search',placeholder:'Filter results','aria-label':'Filter '+title});
          filter.oninput=()=>{for(const row of list.children) row.hidden=!row.textContent.toLowerCase().includes(filter.value.toLowerCase());};
          output.append(filter);
        }
        output.append(list);
      } catch {
        if(id===sequence) status.textContent='Options unavailable. Check the provider connection or retry.';
      }
    }
    if(search) trigger.oninput=()=>{close();timer=setTimeout(load,450);};
    return {wrap,trigger};
  }

  const controls=[account,note];
  function add(raw,value,single=false) {
    const values=new Set(single?[]:raw.value.split(/[,\n]/).map(x=>x.trim()).filter(Boolean));
    values.add(value);
    const next=[...values].join(', ');
    if(next.length>raw.maxLength){note.textContent='Remove a selection to make room.';return false;}
    raw.value=next;
  }
  if(linkedin) {
    const settings=h('div',{class:'provider-defaults'},
      ...[['Objective','Website visits'],['Language','English'],['Audience expansion','Off']].map(([k,v])=>h('div',{},k,h('strong',{},v))));
    const savedWarning=h('span');
    const old=h('div',{class:'provider-warning'},savedWarning,
      h('button',{type:'button',class:'add',onclick:()=>{age.value=language.value='';commit();}},'Change draft to English and any age'));
    if(item.placement==="linkedin_post") controls.push(settings); controls.push(old);
    const legacy=field('Saved filters',terms);
    const groups=h('div',{class:'provider-groups'});
    controls.push(legacy,groups);
    function update(key,values) {
      const current=decode(terms.value);
      if(!current) return false;
      current[key]=values;
      const next=Object.keys(labels).filter(k=>current[k]?.length)
        .map(k=>labels[k]+': '+current[k].map(v=>v.replaceAll(',','|')).join(', ')).join('\n');
      if(next.length>500){note.textContent='Remove a filter to stay within 500 characters.';return false;}
      terms.value=next;
    }
    for(const [key,title] of Object.entries(labels)) {
      const chips=h('div',{class:'locations'});
      const other=key==='titles'?'seniorities':key==='seniorities'?'titles':null;
      const {wrap,trigger}=picker(key,title,value=>{
        const plan=decode(terms.value);
        if(!plan || plan[other]?.length) return false;
        return update(key,[...new Set([...(plan[key]||[]),value])]);
      },{search:['titles','industries'].includes(key),placeholder:key==='titles'?'Search titles, e.g. CFO':undefined});
      const help=h('small');
      groups.append(field(title,chips,wrap,help));
      refreshers.push(()=>{
        const plan=decode(terms.value);
        legacy.hidden=!!plan;groups.hidden=!plan;
        old.hidden=!age.value && ['','en','english','en_us'].includes(language.value.toLowerCase());
        if(!plan) return;
        trigger.disabled=!!plan[other]?.length;
        help.textContent=trigger.disabled?'Remove '+labels[other].toLowerCase()+' to use this filter.':'';
        chips.replaceChildren(...(plan[key]||[]).map(value=>h('button',{type:'button','aria-label':'Remove '+value,
          onclick:()=>{update(key,plan[key].filter(v=>v!==value));commit();}},value,icon('remove'))));
      });
    }
    const reach=h('span',{role:'status','aria-live':'polite'});
    const estimate=h('button',{type:'button',class:'dropdown-trigger'},'Estimate LinkedIn audience');
    const box=h('div',{class:'provider-defaults'},estimate,reach);
    groups.append(box);
    let version=0;
    const scope=h('small');
    box.append(scope);
    function blocker() {
      if(!countries.size) return 'Select the United States or Canada to estimate reach.';
      if([...countries].some(c=>!['CA','US'].includes(c))) return 'Remove unsupported countries first. Choose the US or Canada.';
      return '';
    }
    function reveal(element) {
      element.scrollIntoView({block:'center',behavior:'instant'});
    }
    estimate.onclick=async()=>{
      const reason=blocker();
      if(reason) {
        reach.textContent=reason;
        if(!countries.size) {
          reveal(country);
          country.focus();
          countryPicker.addEventListener('toggle',function resume(event) {
            if(event.newState!=='closed') return;
            countryPicker.removeEventListener('toggle',resume);
            if(box.isConnected && !blocker()) estimate.click();
          });
          country.click();
        } else {
          reveal(country);
          country.focus();
        }
        return;
      }
      const token=++version;
      estimate.disabled=true;
      reach.textContent='Checking LinkedIn…';
      reveal(box);
      try {
        // Forecast the connector's supported audience without editing the draft.
        const {count}=await request('estimate','',{countries:[...countries],terms:terms.value,language:'English'});
        if(token===version) reach.textContent=Number.isFinite(count)?count.toLocaleString()+' estimated members':'LinkedIn returned no estimate.';
      } catch {
        if(token===version) reach.textContent='LinkedIn couldn’t estimate this audience. Check your filters and try again.';
      } finally {
        if(token===version) estimate.disabled=false;
      }
    };
    refreshers.push(()=>{
      version++;
      estimate.disabled=false;
      const excluded=[age.value && 'minimum age '+age.value+'+',
        !['','en','english','en_us'].includes(language.value.toLowerCase()) && language.value].filter(Boolean);
      savedWarning.textContent='Direct launch requires changing the saved targeting ('+excluded.join(', ')+').';
      scope.hidden=old.hidden;
      scope.textContent=old.hidden ? '' : 'Preview only. LinkedIn uses English and any age for this estimate. Your saved settings stay unchanged.';
      reach.textContent=blocker();
      reach.hidden=!reach.textContent;
    });
    estimate.addEventListener('click',()=>{reach.hidden=false;});
  } else {
    if (google || channel==='x' || meta) controls.push(picker('countries','countries',code=>{countries.add(code);},
      {placeholder:meta?'Recent account locations':'Browse provider countries'}).wrap);
    if(['x','bing','tiktok'].includes(channel) || google || meta && !fixed)
      controls.push(picker('language','languages',value=>add(language,value,true),
        {placeholder:meta?'Recent Meta locales':'Browse provider languages'}).wrap);
    if(!fixed && (meta || google && item.placement!=='google_display' || ['reddit','chatgpt'].includes(channel)))
      controls.push(picker('terms','Communities',value=>add(terms,value),{search:channel==='reddit',
        placeholder:meta?'Recent Meta interests':google?'Account keywords':channel==='reddit'?'Search Reddit communities':'Recent ChatGPT topics'}).wrap);
  }
  return {controls,linkedin,refresh:()=>{refreshers.forEach(fn=>fn());},reset:()=>{closeAll.forEach(close=>close());note.textContent='';}};
}
