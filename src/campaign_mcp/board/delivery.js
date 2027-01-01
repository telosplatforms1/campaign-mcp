import { targetingFields } from './targeting.js';
import { h, icon } from './dom.js';
import { list, textOf } from './checks.js';

const currencies = ['USD','CAD','GBP','EUR','AUD','NZD','INR','SGD','BRL','MXN'];
const choices = (values, current, label) => h('select', {'aria-label':label},
  values.map(([value, name]) => h('option', {value, selected:value === current}, name)));

function localInput(iso) {
  if (!iso || iso === 'now') return '';
  const date = new Date(iso);
  return new Date(date.getTime() - date.getTimezoneOffset()*60000).toISOString().slice(0,16);
}

function timing(plan, compact=false) {
  if (!plan?.schedule) return '';
  const {start,end} = plan.schedule;
  const format = iso => iso === 'now' ? 'Right away' : new Date(iso).toLocaleString(undefined, {dateStyle:'medium',timeStyle:'short'});
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (!end && compact) return plan.period === 'total' ? 'Choose an end time for this budget.' : 'Runs until paused.';
  if (!end) return format(start)+' ('+zone+') · '+(plan.period === 'total' ? 'Choose an end time' : 'Ongoing');
  const estimate = spendEstimate(plan);
  if (!estimate) return 'Choose a future end time';
  const {total, amount} = estimate;
  const range = compact ? '' : format(start)+' – '+format(end)+' ('+zone+') · ';
  return range+plan.currency+' '+amount.toFixed(2)+
    (total ? ' per day on average' : ' estimated total');
}

function spendEstimate(plan) {
  const {start, end} = plan.schedule;
  const clock = iso => Date.parse(localInput(iso)+'Z');
  const duration = clock(end)-clock(start === 'now' ? new Date() : start);
  if (duration <= 0) return null;
  const days = Math.ceil(duration/86400000);
  const total = plan.period === 'total';
  const amount = plan.amount_minor / 100 * (total ? 1/days : days);
  return {total, amount};
}

// Keep budget and forecast distinct. Dates use the same local clock as the editor.
export function placementPlan(plan) {
  if (!plan) return null;
  const field = (label, value, detail) => h('div', {}, h('dt', {}, label),
    h('dd', {}, value, detail && h('small', {}, detail)));
  const money = amount => plan.currency + ' ' + amount.toLocaleString('en-US',
    {minimumFractionDigits:2, maximumFractionDigits:2});
  const summary = h('dl', {class:'placement-plan', 'aria-label':'Budget and schedule'},
    field(plan.period === 'daily' ? 'Daily budget' : 'Total budget', money(plan.amount_minor / 100)));
  if (!plan.schedule) return summary;
  const {start, end} = plan.schedule;
  const estimate = end && spendEstimate(plan);
  if (estimate) summary.append(field(estimate.total ? 'Daily average' : 'Estimated total', money(estimate.amount)));
  const date = (label, iso) => {
    const value = new Date(iso);
    return field(label, h('time', {datetime:iso}, value.toLocaleDateString(undefined, {dateStyle:'medium'})),
      value.toLocaleTimeString(undefined, {hour:'numeric', minute:'2-digit', timeZoneName:'short'}));
  };
  summary.append(start === 'now' ? field('Starts','Right away') : date('Starts', start),
    end ? date('Ends',end) : field('Ends',plan.period === 'daily' ? 'When paused' : 'Not set'));
  if (end && !estimate) summary.append(h('div',{class:'problem'},h('dt',{},'Schedule'),h('dd',{},'Choose a future end time')));
  return summary;
}

export const spendSummary = plan => plan.currency + ' ' +
  (plan.amount_minor / 100).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2}) +
  (plan.period === 'daily' ? ' per day' : ' total') + (plan.schedule ? ' · '+timing(plan) : '');

function spendFields(view, item, mode, summary) {
  if (!view.spendPlans) return h('small', {}, 'Open a new Distribution Factory session to plan spend.');
  const fixed = item.placement === 'instagram_carousel';
  const plan = item.spend;
  const currency = choices(currencies.map(code => [code,code]), plan?.currency || (fixed ? 'CAD' : 'USD'), 'Currency');
  const period = choices([['daily','Daily'],['total','Total']], plan?.period || (fixed ? 'total' : 'daily'), 'Budget period');
  currency.disabled = period.disabled = fixed;
  const amount = h('input', {type:'text', inputmode:'decimal', 'aria-label':'Planned spend',
    placeholder:'0.00', value:plan ? (plan.amount_minor / 100).toFixed(2) : ''});
  const note = h('small', {role:'status'});
  const dateField = key => h('input',{type:'datetime-local',value:localInput(plan?.schedule?.[key]),
    style:{width:'100%','min-width':'0'}});
  const start = dateField('start'), end = dateField('end');
  const estimate = h('small',{'aria-live':'polite'},timing(plan,true));
  let immediate = plan?.schedule?.start === 'now';
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const startRow = h('label',{},'Start date and time',start);
  const endRow = h('label',{},'End date and time',end);
  const help = h('small',{},'Starts when the ad is approved and live.');
  function option(now, symbol, title) {
    return h('button',{type:'button',onclick:() => {
      if (immediate === now) return;
      immediate = now;
      syncDates();
      if (now || start.value) commit();
      else {
        const previousEnd = end.value;
        commit();
        end.value = previousEnd;
        note.textContent = 'Pick a start to save the new schedule.';
        start.focus();
      }
    }},icon(symbol),title);
  }
  const rightAway = option(true,'clock','Right away');
  const later = option(false,'calendar','Set a time');
  const dates = h('fieldset',{class:'spend-dates'},
    h('legend',{class:'label'},'Schedule',h('small',{title:zone},zone.split('/').pop().replaceAll('_',' ')+' time')),
    view.immediateStart && !fixed && h('div',{class:'start-choice',role:'group','aria-label':'Start options'},rightAway,later),
    help,startRow,endRow,estimate);
  function syncDates() {
    dates.disabled = !amount.value;
    rightAway.setAttribute('aria-pressed',String(immediate));
    later.setAttribute('aria-pressed',String(!immediate));
    startRow.hidden = immediate;
    help.hidden = !immediate;
    end.disabled = !immediate && !start.value;
    if (fixed) startRow.title = 'Linked carousels require a scheduled start.';
  }
  syncDates();
  function commit() {
    const value = amount.value.trim();
    const cents = Math.round(Number(value) * 100);
    const invalid = value && (!/^(?:[0-9]{1,9}(?:[.][0-9]{0,2})?|[.][0-9]{1,2})$/.test(value) || cents < 1);
    if (invalid) {
      const saved = view.items.find(row => row.id === item.id).spend;
      amount.value = saved ? (saved.amount_minor / 100).toFixed(2) : '';
      note.textContent = 'Amount unchanged. Enter a positive number with up to two decimal places.';
      return;
    }
    note.textContent = '';
    const current = view.items.find(row => row.id === item.id);
    if (!value && !current.spend) return;
    if (!value) { immediate = false; start.value = ''; }
    syncDates();
    if (end.disabled) end.value = '';
    if ((immediate ? [end] : [start,end]).some(input => input.value && localInput(new Date(input.value)) !== input.value)) {
      note.textContent = 'This local time does not exist. Choose another time.';
      return;
    }
    if (end.value && new Date(end.value) <= (immediate ? new Date() : new Date(start.value))) {
      note.textContent = 'Choose an end after the start. These changes are unsaved.';
      return;
    }
    const spend = {amount_minor:cents,currency:currency.value,period:period.value};
    if (immediate || start.value) spend.schedule = {start:immediate ? 'now' : new Date(start.value).toISOString(),end:end.value ? new Date(end.value).toISOString() : null};
    estimate.textContent = timing(spend,true);
    if (!immediate && start.value && new Date(start.value) <= new Date()) note.textContent = 'Choose a future start before sending to the platform.';
    view.change(current, {spend:value ? spend : null});
    mode.textContent = setupMode(view,current);
    summary.textContent = value ? budgetLabel(spend) : 'Not set';
    view.save();
  }
  for (const control of [amount, currency, period, start, end]) control.addEventListener('change', commit);
  amount.addEventListener('keydown', e => { if (e.key === 'Enter') amount.blur(); });
  return h('div',{class:'field'},h('div',{class:'label'},'Planned spend'),
    h('div',{class:'budget-row'},currency,amount,period),view.spendSchedules ? dates : null,note);
}

function actionFields(view, item, spec) {
  const copy = textOf(view.data.board, item);
  const native = !!spec.text.call_to_action;
  const field = native ? 'call_to_action' : ({
    x_post:'headline', google_search:'headlines', bing_search:'headlines',
    linkedin_carousel:'primary_text', chatgpt_card:'description'
  })[item.placement];
  if (!field) return null;
  const rule = spec.text[field];
  const fixed = item.placement === 'instagram_carousel';
  const suggestions = {
    TikTok: ['Learn More','Shop Now','Sign Up','Download'],
    Reddit: ['Learn More','Shop Now','Sign Up','Download','Contact Us'],
    LinkedIn: ['Learn More','Get Quote','Sign Up','Download','Register','Request Demo'],
    YouTube: ['Learn More','Shop Now','Sign Up','Book Now','Download'],
    Google: ['Learn More','Shop Now','Sign Up','Get Quote','Contact Us'],
  };
  const options = fixed ? ['Learn More'] : suggestions[spec.platform] || ['Learn More','Get a Quote','Sign Up','Contact Us','Book Now','Shop Now','Download'];
  const current = list(copy[field]).join(' ');
  const preset = !native && !rule.count && options.find(v => current === v || current.endsWith(' · ' + v));
  const selector = choices([['', native ? 'No button' : preset ? 'Remove call to action' : 'Choose a CTA'], ...options.map(v => [v,v])], '', 'Call to action');
  const message = h('small', {role:'status'});
  if (native && current && !options.includes(current)) selector.append(h('option',{value:current},current));
  selector.value = native ? current : preset || '';
  const custom = native && !fixed ? view.textField(item, field, {...rule,label:'Button text'}) : null;
  if (custom) {
    const input = custom.querySelector('input,textarea');
    input.addEventListener('input', () => { selector.value = input.value; });
  }
  selector.addEventListener('change', () => {
    const value = selector.value;
    if (!native && !value && !preset) return;
    const latest = textOf(view.data.board, view.items.find(row => row.id === item.id));
    const previous = list(latest[field]);
    let next = value;
    if (!native) {
      selector.value = preset || '';
      if (rule.count) {
        if (previous.includes(value)) return;
        next = [...previous.filter(Boolean),value];
        if (next.length > rule.count[1]) { message.textContent = 'Remove a headline first.'; return; }
      } else {
        const text = previous.join(' ').trim();
        const base = preset && text === current ? text.slice(0, -preset.length).replace(/ · $/, '') : text;
        next = [base,value].filter(Boolean).join(' · ');
        if (rule.max && [...next].length > rule.max) { message.textContent = 'Shorten the ' + rule.label.toLowerCase() + ' first.'; return; }
      }
    }
    view.edit(item, {[field]:next});
    view.renderPanel();
    view.save();
    view.panel.querySelector('[aria-label="Call to action"]')?.focus({preventScroll:true});
  });
  return h('div',{class:'field'},h('div',{class:'label'},'Call to action'),selector,
    message, custom);
}

function targetField(view, item) {
  const page = view.data.landing;
  const current = page?.mode === 'reuse' ? page.public_url : '';
  const url = page?.links?.[item.id];
  const input = h('input', {type:'url', placeholder:'https://example.com', value:current,
    'aria-label':'Target URL', required:true, maxLength:2048, spellcheck:false, autocomplete:'off'});
  const status = h('small', {role:'status'});
  const save = h('button', {type:'submit', class:'solid', hidden:true}, 'Save URL');
  const link = url && /^https:\/\//i.test(url) ? h('a', {href:url, target:'_blank', rel:'noopener noreferrer',
    title:url, 'aria-label':'View destination'}, 'View', icon('next')) : null;
  function update() {
    save.hidden = input.value.trim() === current;
    if (link) link.hidden = !save.hidden;
    status.textContent = '';
  }
  input.addEventListener('input', update);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') { input.value = current; update(); }
  });
  const form = h('form', {class:'field target-field'},
    h('div',{class:'label'},view.items.length > 1 ? 'Campaign target URL' : 'Target URL',link),
    h('div',{class:'target-row'},icon('chain'),input),save,status);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (save.hidden || save.disabled) return;
    save.disabled = input.readOnly = true;
    try {
      if (!await view.save() || !form.isConnected) return;
      view.adopt(await view.send('/target','PATCH',{url:input.value.trim()}));
      view.render();
      view.say('Target URL saved');
    } catch (error) {
      if (error.changed) return view.reload('Campaign changed. Check the target URL and try again.');
      status.textContent = error.message;
    } finally {
      save.disabled = input.readOnly = false;
    }
  });
  return form;
}

export function manualReason(view,item) {
  if (view.data?.targeting_issues?.[item.id]) return view.data.targeting_issues[item.id];
  const capability = view.providerDrafts;
  const placement = item.placement;
  if (placement === 'instagram_carousel') return '';
  if (!capability?.placements.includes(placement))
    return placement === 'x_post' && capability?.hosted ? 'Restart Distribution Factory to enable X setup' : 'This format does not support direct delivery yet.';
  const plan = item.targeting || {};
  if (['linkedin_post','chatgpt_card','google_display'].includes(placement)) {
    if (item.spend?.schedule && (item.spend.schedule.start !== 'now' || item.spend.schedule.end) && placement !== 'linkedin_post') return 'This format only supports starting now without an end date.';
    if (item.spend?.period === 'total' && placement !== 'linkedin_post') return 'This format requires an approved daily budget.';
    if (plan.age_min || (placement === 'linkedin_post' ? (plan.language && !['en','english','en_us'].includes(plan.language.toLowerCase())) : plan.language || (plan.terms && placement !== 'chatgpt_card'))) return 'Review unsupported audience filters';
    if (placement === 'linkedin_post' && plan.countries?.some(code => !['US','CA'].includes(code))) return 'LinkedIn delivery currently supports the US and Canada.';

  }
  return '';
}

const accountRequests = new WeakMap();
function loadXAccounts(view, item) {
  const key = view.data.revision + '/' + item.id;
  const pending = accountRequests.get(view);
  if (pending?.key === key) return pending.request;
  const request = view.send('/provider-draft','POST',{action:'accounts',item_id:item.id})
    .finally(() => {
      if (accountRequests.get(view)?.request === request) accountRequests.delete(view);
    });
  accountRequests.set(view,{key,request});
  return request;
}

export function xAccountField(view, item) {
  if (item.placement !== 'x_post' || !view.providerDrafts?.hosted || view.aggregate ||
      view.data.board.competitor_of || item.result || ['skipped','ran'].includes(item.status)) return null;
  const saved = item.x_account;
  const id = a => a.ad_connection_id + '/' + a.account;
  const describe = a => a.label + ' · ' + a.name + ' (' + a.account + ')';
  const select = h('select', {'aria-label':'X ad account', style:{width:'100%','min-width':'0','min-height':'38px'}});
  const status = h('small', {role:'status'});
  const retry = h('button',{type:'button', class:'plain', onclick:load},'Refresh accounts');
  const field = h('div',{class:'field'},h('div',{class:'label'},'X ad account',retry),select,status);
  let accounts = [];
  const reset = () => {
    select.replaceChildren(h('option',{value:'',disabled:true},saved ? describe(saved) : 'Choose an X account'));
    select.disabled = true;
    select.selectedIndex = 0;
  };
  async function load() {
    reset();
    retry.disabled = true;
    status.textContent = 'Checking X accounts…';
    try {
      const result = await loadXAccounts(view,item);
      if (!field.isConnected) return;
      accounts = result.accounts;
      const current = accounts.find(a => saved && id(a) === id(saved));
      if (current) select.replaceChildren();
      for (const a of accounts) select.append(h('option',{value:id(a)},describe(a)));
      select.value = current ? id(current) : '';
      select.disabled = !accounts.length;
      status.textContent = current ? (current.status === 'ACCEPTED' ? 'Ad account approved by X' : 'X account status: ' + current.status)
        : saved ? 'Saved account unavailable. Reconnect or choose another account.'
        : accounts.length ? 'This choice applies only to this placement.' : 'Connect X with ad management access.';
    } catch (e) { status.textContent = e.message; }
    finally { retry.disabled = false; }
  }
  select.addEventListener('change',async () => {
    const choice = accounts.find(a => id(a) === select.value);
    if (!choice) return;
    select.disabled = retry.disabled = true;
    status.textContent = 'Saving X account…';
    try {
      if (!await view.save() || !field.isConnected) return;
      const result = await view.send('/provider-draft','POST',{action:'select_account', item_id:item.id,
        ad_connection_id:choice.ad_connection_id,account:choice.account});
      view.adopt(result);
      view.render();
      view.say('X account saved. Review the placement before approving.');
    } catch (e) {
      if (e.changed) return view.reload('Campaign changed. Review the latest account.');
      select.value = saved ? id(saved) : '';
      status.textContent = e.message;
    } finally { select.disabled = retry.disabled = false; }
  });
  reset();
  setTimeout(() => { if (field.isConnected) load(); },0);
  return field;
}

export function setupMode(view,item) {
  const manual = manualReason(view,item);
  if (!manual && item.placement === 'linkedin_post' && item.spend?.period === 'total' && !item.spend.schedule?.end)
    return 'Choose a start and end for this total budget';
  return item.placement === 'instagram_carousel' ? 'Linked Meta carousel' :
    manual || '';
}

export function editorSection(title, description, ...fields) {
  const summary = typeof description === 'string' ? h('span',{},description) : description;
  summary.classList.add('section-value');
  return h('details',{class:'editor-section',name:'placement-editor','data-section':title},
    h('summary',{},h('strong',{},title),summary,icon('open')),
    h('div',{class:'section-content'},fields));
}

const budgetLabel = plan => plan ? '' : 'Not set';

export function deliveryFields(view,item,spec) {
  if (spec.key === 'apple_search') return null;
  const mode = h('strong',{class:'setup-note'},setupMode(view,item));
  const account = xAccountField(view,item);
  const action = actionFields(view,item,spec);
  const cta = h('span',{},action?.querySelector('select')?.value || 'None');
  action?.addEventListener('input', event => { cta.textContent = event.target.value || 'None'; });
  const budget = h('span',{},budgetLabel(item.spend));
  const target = targetField(view,item);
  const url = target.querySelector('input').value || view.data.landing?.links?.[item.id];
  const domain = url?.match(/^https?:\/\/([^/]+)/i)?.[1] || 'Not set';
  return h('section',{class:'delivery-fields','aria-label':'Placement settings'},
    mode, account && editorSection('Ad account',item.x_account?.name || 'Choose account',account),
    action && editorSection('Call to action',cta,action),
    editorSection('Budget & schedule',budget,spendFields(view,item,mode,budget)),
    editorSection('Destination',domain,target), targetingFields(view,item));
}
