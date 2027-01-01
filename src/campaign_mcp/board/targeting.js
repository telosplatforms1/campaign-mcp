import {providerControls, linkedInReviewGroups} from './provider-targeting.js';
import { h, icon } from './dom.js';

const names = new Intl.DisplayNames(['en'], {type:'region'});
const topics = {
  linkedin:'Audience filters', reddit:'Communities', x:'Keywords', google:'Keywords',
  bing:'Keywords', chatgpt:'Topics', youtube:'Topics',
};
const audienceLabel = item => topics[item.placement.split('_')[0]] || 'Interests';

export function audienceText(item) {
  const plan = item.targeting;
  if (!plan) return '';
  return [plan.countries?.map(code => names.of(code)).join(', '),
    plan.age_min && plan.age_min + '+', plan.language,
    plan.terms && (item.placement.startsWith('linkedin_') ? plan.terms : audienceLabel(item) + ' — ' + plan.terms)].filter(Boolean).join(' · ');
}

export function reviewAudience(item) {
  const {countries,language,age_min,terms}=item.targeting;
  const rows=[['Location',countries.map(code=>names.of(code)).join(', ')]];
  if (language) rows.push(['Language',language]);
  if (age_min) rows.push(['Age',age_min+'+']);
  if (terms) {
    const groups=item.placement.startsWith('linkedin_') && linkedInReviewGroups(terms);
    if (groups) rows.push(...groups);
    else rows.push([audienceLabel(item),terms]);
  }
  return rows;
}

export function targetingFields(view, item) {
  if (!view.countryCodes) return null;
  const fixed = item.placement === 'instagram_carousel';
  const plan = item.targeting || {};
  const countries = new Set(plan.countries);
  const selected = h('div', {class:'locations'});
  const summary = h('span', {class:'audience-summary section-value'});
  const search = h('input',{type:'text',placeholder:'Search countries','aria-label':'Search countries',
    autocomplete:'off',autofocus:true});
  const options = (item.placement.startsWith("linkedin_") ? ["US","CA"] : view.countryCodes).map(code => [code,names.of(code)])
    .sort((a,b) => a[1].localeCompare(b[1]))
    .map(([code,name]) => {
      const box = h('input',{type:'checkbox',value:code,onchange:() => {
        if (box.checked) countries.add(code);
        else countries.delete(code);
        commit();
        view.save();
      }});
      return {box, row:h('label',{},box,name), name:name.toLowerCase()};
    });
  const empty = h('div',{role:'status',hidden:true},'No countries found');
  const list = h('div',{class:'country-list'},options.map(option => option.row),empty);
  const picker = h('div',{class:'picker country-picker',popover:'auto',role:'group','aria-label':'Countries'},
    search,list);
  const count = h('span');
  const country = h('button',{type:'button',class:'dropdown-trigger',popoverTargetElement:picker,
    'aria-label':'Select countries'},count,icon('open'));
  function filterCountries() {
    const query = search.value.trim().toLowerCase();
    for (const {row,name,box} of options)
      row.hidden = !name.includes(query) && box.value.toLowerCase() !== query;
    empty.hidden = options.some(({row}) => !row.hidden);
    list.scrollTop = 0;
  }
  search.addEventListener('input',filterCountries);
  picker.addEventListener('beforetoggle',event => {
    if (event.newState !== 'open') return;
    search.value = '';
    filterCountries();
    const {left,top,bottom,width} = country.getBoundingClientRect();
    const above = top > innerHeight - bottom && innerHeight - bottom < 320;
    Object.assign(picker.style,{left:left+'px',width:width+'px',
      top:above ? 'auto' : bottom+4+'px', bottom:above ? innerHeight-top+4+'px' : 'auto',
      maxHeight:Math.min(310,(above ? top : innerHeight-bottom)-12)+'px'});
  });
  const age = h('select', {'aria-label':'Minimum age'}, h('option',{value:''},'Any'),
    Array.from({length:48},(_,i) => h('option',{value:i+18,selected:plan.age_min === i+18},(i+18)+'+')));
  const language = h('input',{type:'text', 'aria-label':'Language', placeholder:'Any', maxLength:60, value:plan.language || ''});
  const meta = ['facebook_post','instagram_post'].includes(item.placement);
  if (meta) language.placeholder = 'Meta locale ID';
  const label = audienceLabel(item);
  const terms = h('textarea',{'aria-label':label,rows:2, maxLength:500, placeholder:meta ? 'Meta interest IDs, separated by commas' : 'Separate with commas'});
  terms.value = plan.terms || '';
  const reset = h('button',{type:'button',class:'add',onclick:() => {
    provider.reset();
    countries.clear();
    age.value = language.value = terms.value = '';
    commit();
    country.focus();
  }},'Clear targeting');

  function draw(current) {
    selected.replaceChildren(...Array.from(countries, code => h('button',{type:'button',
      'aria-label':'Remove '+names.of(code),onclick:() => {
        countries.delete(code);
        commit();
        country.focus();
      }},names.of(code),icon('remove'))));
    for (const {box} of options) box.checked = countries.has(box.value);
    count.textContent = countries.size ? countries.size + ' selected' : 'Select countries';
    const text = audienceText(current);
    summary.textContent = text || 'Any audience';
    summary.title = text;
    reset.hidden = !text;
    provider.refresh();
  }

  function commit() {
    const targeting = {countries:[...countries], age_min:Number(age.value) || null,
      language:language.value.trim(), terms:terms.value.trim()};
    const current = view.items.find(row => row.id === item.id);
    view.change(current,{targeting});
    draw(current);
  }
  age.addEventListener('change',commit);
  for (const input of [language,terms]) {
    input.addEventListener('input',commit);
    input.addEventListener('blur',() => { if (view.pending.size) view.save(); });
  }

  const field = (title, ...controls) => h('div',{class:'field'},h('div',{class:'label'},title),...controls);
  const provider=providerControls(view,item,{language,terms,age,countries,country,picker,commit,field});
  draw(item);
  const panel = h('details',{class:'audience-editor editor-section',name:'placement-editor','data-section':'Targeting'},
    h('summary',{},h('strong',{},'Targeting'),summary,icon('open')),
    h('div',{class:'audience-body'},
      field('Countries',country,picker,selected),
      !provider.linkedin && h('div',{class:'audience-pair'},field('Minimum age',age), !fixed && field('Language',language)),
      !fixed && !provider.linkedin && field(label,terms), ...provider.controls, reset));
  panel.addEventListener('toggle',() => {
    if (!panel.isConnected) return;
    if (panel.open) panel.scrollIntoView({block:'nearest'});
  });
  return panel;
}
