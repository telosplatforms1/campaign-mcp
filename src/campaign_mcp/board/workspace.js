import { h, icon } from './dom.js';
import { sections } from './sidebar.js';
import './account-trend.js';

const text = (value) => String(value ?? '—').replaceAll('_', ' ');
const count = (n, noun, plural = noun + 's') => n + ' ' + (n === 1 ? noun : plural);
const day = (value) => value && new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
const rate = (value) => value == null ? '—' : new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 }).format(value);
const intentLabel = b => b.score == null ? 'Unscored' : 'Buyer intent ' + b.score + '/100';
const note = (...parts) => h('p', { class: 'ws-note' }, ...parts);
const strong = (label) => h('strong', {}, label);
const button = (label, onclick, primary = false) => h('button', { type: 'button', class: primary ? 'ws-primary' : '', onclick }, label);
const bar = (...items) => h('div', { class: 'ws-bar' }, ...items);
const stats = (pairs) => h('dl', {}, Object.entries(pairs).map(([key, value]) =>
  h('div', {}, h('dt', {}, key), h('dd', {}, value ?? '—'))));
const row = (title, detail, ...actions) => h('div', { class: 'ws-row' },
  h('div', {}, title), detail && h('span', { class: 'ws-value' }, detail), ...actions);
const group = (title, detail, ...content) => h('details', {}, h('summary', {},
  h('div', {}, strong(title)), icon('downSmall')), h('div', { class: 'ws-body' }, detail && h('p', {}, detail), ...content));
const list = (items, empty) => items.length ? items : [note(empty)];
const lines = (value) => [...new Set(value.split(/[\n,]/).map(s => s.trim()).filter(Boolean))];
const jump = (key) => h('a', { href: '/' + key }, sections[key][0]);
const host = (url) => { try { return new URL(url).hostname; } catch { return ''; } };
function external(url, title = url) {
  if (!/^https?:\/\//i.test(url) || !host(url)) return h('span', {}, title);
  return h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, title);
}
function copy(value, label = 'Copy') {
  return button(label, async ({ currentTarget: target }) => {
    try {
      await navigator.clipboard.writeText(value);
      target.textContent = 'Copied';
      setTimeout(() => { target.textContent = label; }, 1600);
    } catch { window.prompt('Copy this text', value); }
  });
}
function select(label, choices, current, onChange) {
  const el = h('select', { 'aria-label': label, onchange: e => onChange?.(e.target.value) },
    choices.map(([value, name]) => h('option', { value }, name)));
  if (current != null) el.value = current;
  return el;
}
function tabs(views, active) {
  const body = h('div', { class: 'ws-list' });
  const buttons = Object.keys(views).map((name, i) => button(name, () => show(i)));
  function show(index) {
    buttons.forEach((b, i) => b.setAttribute('aria-pressed', String(index === i)));
    body.replaceChildren(...Object.values(views)[index]().filter(Boolean));
  }
  show(Math.max(0, Object.keys(views).indexOf(active)));
  return [h('div', { class: 'ws-tabs' }, buttons), body];
}
function field(label, name, value = '', { rows, options, optional, type = 'text', max = 120 } = {}) {
  const input = options ? select(label, options, value) : rows
    ? h('textarea', { rows, maxlength: max }, value) : h('input', { type, value, maxlength: max });
  input.name = name;
  input.required = !optional;
  return h('label', {}, label, input);
}

export { copy, field, button, note, strong, bar, row, group, stats, external, select };

export function dialogForm(dialog, onSaved) {
  return function form(title, fields, save, submit = 'Save') {
    const error = h('p', { role: 'alert' });
    const confirm = h('button', { type: 'submit', class: 'ws-primary' }, submit);
    const cancel = button('Cancel', () => dialog.close());
    const editor = h('form', { onsubmit: async e => {
      e.preventDefault();
      if (confirm.disabled) return;
      confirm.disabled = cancel.disabled = true;
      try {
        const message = await save(Object.fromEntries(new FormData(editor)));
        dialog.close();
        await onSaved(message);
      } catch (err) { error.textContent = err.message; }
      finally { confirm.disabled = cancel.disabled = false; }
    } }, h('h2', { id: 'ws-action' }, title), fields, error, bar(cancel, confirm));
    dialog.replaceChildren(editor);
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
    dialog.oncancel = e => { if (confirm.disabled) e.preventDefault(); };
  };
}

export async function workspace(page, key, request) {
  const performanceQuery = key === 'performance' ? new URLSearchParams(location.search) : new URLSearchParams();
  const campaignId = performanceQuery.get('campaign');
  const draftId = key === 'ad-drafts' ? new URLSearchParams(location.search).get('draft') : null;
  const title = draftId ? 'Ad draft' : sections[key][0];
  document.title = title + ' · Distribution Factory';
  const global = ['signals', 'ad-drafts', 'wallet'].includes(key);
  const controls = bar(), content = h('div', { class: 'ws-content' });
  const notice = h('div', { role: 'status', class: 'ws-notice' });
  const dialog = h('dialog', { 'aria-labelledby': 'ws-action' });
  const main = h('main', { class: 'workspace' },
    h('div', { class: 'ws-top' }, h('h1', {}, title), controls), notice, content, dialog);
  page.classList.add('listing');
  page.replaceChildren(main);
  let profile, sites = [], offset = 0, origin = 'observed', series = '', generation = 0;
  function remember(site) {
    try { sessionStorage.setItem('distribution-factory.site', site); } catch { /* Private tab. */ }
  }
  const form = dialogForm(dialog, async message => {
    offset = 0;
    await load();
    notice.textContent = message;
  });
  const post = (action, data) => request(action, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) });

  function setup(s = {}) {
    const website = field('Website', 'site', s.site, { max: 253 });
    if (s.site) website.lastChild.readOnly = true;
    form(s.site ? 'Website setup' : 'Add website', [website, field('Brand', 'brand', s.brand),
      field('Topics', 'topics', s.topics?.join(', '), { rows: 3, max: 2500 }),
      field('Competitors (optional)', 'competitors', s.competitors?.join(', '), { rows: 2, max: 2500, optional: true }),
      field('Public website audit', 'audit', 'skip', {
        options: [['read', 'Run one audit of up to 24 public pages'], ['skip', 'Save without research']] }),
      field('Connector preference', 'approach', s.approach || '', {
        options: [...(!s.approach ? [['', 'Choose later']] : []), ['telos', 'Telos'], ['open_source', 'Open source']], optional: true }),
      note('Saving a website does not start monitoring. Choose Monitoring to schedule checks. AI research is pay per use. ChatGPT and Gemini are preselected. One question costs up to US$0.04 across both.')],
      async data => {
        const audit = data.audit === 'read';
        if (audit) dialog.querySelector('[type=submit]').textContent = 'Reading website…';
        let saved;
        try {
          saved = await post('websites', { ...data, audit, topics: lines(data.topics), competitors: lines(data.competitors) });
        } finally {
          dialog.querySelector('[type=submit]').textContent = 'Save website';
        }
        remember(saved.site);
        profile = null;
        if (!saved.audit) return 'Website saved.';
        const { read, discovered, coverage, gaps } = saved.audit;
        return 'Website saved. Audit ' + coverage + '. Read ' + read + ' of ' + discovered + ' pages. ' +
          (gaps.length ? gaps[0] : '');
      }, 'Save website');
  }
  function budgetFields(schedule) {
    const budget = field('Monthly budget (USD)', 'budget', (schedule.aeo_budget_micros ?? 150000) / 1e6, { type: 'number' });
    Object.assign(budget.lastChild, { min: '0.02', max: '1000000', step: '0.000001' });
    return [budget, field('Monitoring frequency', 'frequency', schedule.aeo_frequency || 'daily',
      { options: [['daily', 'Daily'], ['weekly', 'Weekly']] }),
      note('Up to three questions per engine. Both defaults together cost at most US$0.12 per check. The cap resets on the first of each month, Toronto time.')];
  }
  function approval(values, engine) {
    return engine ? { visibility_max_cost_micros: engine.unit_micros,
      aeo_budget_micros: Math.round(Number(values.budget) * 1e6), aeo_frequency: values.frequency } : {};
  }
  const engineName = item => item.engine.startsWith('GPT-5 Search via Telos') ? 'ChatGPT · ' + item.engine : item.engine;
  const suggested = (schedule, item) => schedule.engines.length ?
    schedule.engines.includes(item.engine) : !!item.recommended;
  const apiNote = 'Paid API checks cost up to US$0.02 per cited answer per engine. Telos sends public questions to OpenAI or to the selected models through OpenRouter with Exa or Sonar search. Results can differ from the apps.';
  function automation(data) {
    const schedule = data.schedule;
    if (!schedule || !data.questions.length) return null;
    const choices = schedule.engine_choices.filter(e => e.billing && e.available);
    const engine = choices[0];
    if (!engine) return null;
    const active = schedule.enabled && schedule.categories.includes('visibility') && choices.some(e => schedule.engines.includes(e.engine));
    const usage = schedule.aeo_usage;
    const paused = data.collectors.find(e => e.stopped && choices.some(c => c.engine === e.engine))?.stopped;
    const status = !active ? 'Monitoring off' : paused ? 'Paused · ' + paused :
      schedule.aeo_budget_micros ? [text(schedule.aeo_frequency), '$' + usage.used_micros / 1e6 +
        ' used or reserved of $' + schedule.aeo_budget_micros / 1e6 + ' this month',
        usage.exhausted && 'Budget reached'].filter(Boolean).join(' · ') : 'Paused until you approve a budget and frequency';
    const edit = () => form('Automatic AEO for ' + schedule.site, [
      note(apiNote),
      choices.map((item, i) => h('label', { class: 'ws-check' },
        h('input', { type: 'checkbox', name: 'paid-' + i, checked: suggested(schedule, item) }), engineName(item))),
      ...budgetFields(schedule),
      note('Keep the local worker running for local monitoring.'),
      group('Public questions', '', data.questions.map(q => note(q.question)))
    ], async values => {
      const engines = choices.filter((_, i) => values['paid-' + i]).map(e => e.engine);
      if (!engines.length) throw new Error('Select an engine or turn off paid checks in Monitoring.');
      await post('monitoring', { site: schedule.site, enabled: true, engines, aeo_only: true, ...approval(values, engine) });
      return 'Automatic AEO scheduled for ' + schedule.site + '.';
    }, 'Approve budget and frequency');
    const once = () => {
      const request_id = crypto.randomUUID();
      const total = h('strong', { role: 'status' });
      const checks = choices.map(item => h('label', { class: 'ws-check' },
        h('input', { type: 'checkbox', checked: item.recommended }), engineName(item)));
      const selected = () => choices.filter((_, i) => checks[i].firstChild.checked);
      const maximum = () => selected().reduce((sum, item) => sum + item.unit_micros, 0);
      const update = () => {
        total.textContent = 'Maximum charge for this run · US$' + (maximum() / 1e6).toFixed(2);
      };
      checks.forEach(check => check.addEventListener('change', update));
      update();
      const question = field('Public question', 'question', data.questions[0].question,
        { options: data.questions.map((q, i) => [q.question, (i + 1) + '. ' + q.question]) });
      const preview = h('p', { class: 'ws-question', 'aria-live': 'polite' }, data.questions[0].question);
      question.lastChild.addEventListener('change', e => { preview.textContent = e.target.value; });
      form('Run AI research once', [
        question, preview,
        note(apiNote), checks, total,
        note('You pay only for completed answers with citations. This one-time charge is separate from scheduled checks. No subscription or monthly budget required.')
      ], async values => {
        const engines = selected().map(item => item.engine);
        if (!engines.length) throw new Error('Choose at least one engine.');
        const result = await post('research-once', { site: schedule.site, request_id, engines,
          question: values.question, visibility_max_cost_micros: maximum() });
        const amount = (result.charged_micros / 1e6).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 6 });
        series = '';
        return count(result.saved, 'answer') + ' saved · US$' + amount + ' in confirmed charges. ' +
          (result.stopped || 'See Evidence for results.');
      }, 'Approve and run once');
    };
    return [row(strong('Pay per use'), 'Up to US$0.02 per cited answer per engine',
      button('Run once', once, true)),
      row(strong('Optional automatic checks'), status,
        button(active ? 'Edit budget and frequency' : 'Set up automatic AEO', edit))];
  }
  function paginate(items, more) {
    if (!more && !offset) return items;
    const move = delta => { offset += delta; load(); main.scrollIntoView(); };
    return [...items, bar(offset > 0 && button('Previous', () => move(-50)), note('Page ' + (1 + offset / 50)),
      more && button('Next', () => move(50)))];
  }
  function wallet(data) {
    const usd = v => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD',
      minimumFractionDigits: 2, maximumFractionDigits: 6 }).format(v);
    const money = value => usd(value / 1e6);
    const ready = data.connected && !data.unavailable;
    const priced = ready && (data.chatgpt_cost_micros != null || data.visibility_engines?.length > 0);
    const funded = priced && data.status === 'active' && data.balance_micros > 0 &&
      data.balance_micros >= data.max_cost_micros;
    const connect = async action => {
      const tab = action !== 'disconnect' && window.open('about:blank', '_blank', action === 'deposit' ? 'popup,width=550,height=780' : '');
      if (tab) tab.opener = null;
      try {
        const result = await post('wallet?action=' + action, {});
        if (action === 'disconnect') return load();
        if (tab) tab.location.replace(result.url);
        if (tab) {
          const deadline = Date.now() + 300000;
          const poll = setInterval(() => {
            if (!main.isConnected || Date.now() > deadline) return clearInterval(poll);
            if (tab.closed) { clearInterval(poll); load(); }
          }, 750);
        }
        notice.replaceChildren(external(result.url, action === 'deposit' ? 'Continue adding credits' : 'Sign in to Telos'), '');
      } catch (error) {
        if (tab) tab.close();
        notice.textContent = error.message;
      }
    };
    const manage = button('Add credits', () => connect('deposit'), true);
    const amount = ready && data.balance_micros != null ? money(data.balance_micros) :
      data.unavailable ? 'Unavailable' : ready ? 'No credits yet' : 'Connect your wallet';
    const card = h('section', { class: 'wallet-balance' },
      h('div', {}, h('div', { class: 'wallet-label' }, icon('wallet'), 'Telos credits · USD'),
        h('div', { class: 'wallet-amount' }, amount),
        data.unavailable && h('p', { role: 'alert' }, 'Could not load your balance. Reconnect to Telos.')),
      bar(!ready && button(data.connected ? 'Reconnect' : 'Sign in to Telos', () => connect('read')), manage));
    const rate = 'Up to ' + money(data.max_cost_micros);
    const batchSize = 3;
    const status = ready && (!priced ? 'Unavailable for this account' :
      data.reporting_only ? 'Reporting only' : !funded ? 'Check your balance in Telos billing.' : '');
    const price = h('section', { class: 'wallet-price' },
      h('div', {}, strong('AI visibility checks')), status && h('span', {}, status),
      bar(strong(rate + ' per cited answer'),
        h('span', {}, 'Up to ' + money(batchSize * data.max_cost_micros) + ' per engine for ' + batchSize + ' questions'),
        ready && priced && funded && !data.reporting_only && (data.can_collect && (!data.multi || data.search_authorized) ? bar(jump('aeo-geo'), jump('monitoring')) :
          button(data.multi ? 'Authorize AI checks' : 'Authorize GPT-5 Search', () => connect('connect')))));
    const activity = ready && h('section', { class: 'wallet-activity' },
      bar(external(data.billing_url, 'Manage billing')),
      data.entries.map(e => {
        const label = e.feature === 'ai_visibility' ? 'AEO search' :
          e.entry_type === 'debit' && e.feature ? text(e.feature) : text(e.entry_type);
        return row(strong(label.charAt(0).toUpperCase() + label.slice(1)), day(e.created_at),
          e.usage_event_id && copy(e.usage_event_id, 'Copy receipt ID'),
          h('span', { class: 'wallet-delta' }, (e.amount_usd > 0 ? '+' : '') + usd(e.amount_usd)));
      }));
    return [bar(), card,
      !ready && note('Add credits to sign up or sign in. Distribution Factory shares your Telos balance.'),
      ready && data.auto_reload != null && row(strong('Auto-reload'), data.auto_reload ? 'On' : 'Off'),
      ready && (data.status && data.status !== 'active' ? row(strong('Status'), text(data.status)) :
        data.low_balance && h('p', { role: 'alert' }, 'Low balance')), price, activity,
      data.connected && bar(button('Disconnect wallet', () => connect('disconnect')))];
  }

  function reviewDetails(review) {
    const table = h('table', { class: 'comparison-table', 'aria-label': 'Comparison for ' + review.brand },
      h('thead', {}, h('tr', {}, ['Criterion', review.brand, 'Evidence'].map(label =>
        h('th', { scope: 'col' }, label)))),
      h('tbody', {}, review.row.map(c => h('tr', {},
        h('th', { scope: 'row' }, c.column),
        h('td', {}, c.value),
        h('td', {}, c.source ? [h('q', {}, c.quote), ' ', external(c.source, host(c.source))] : '—')))),
      h('tfoot', {},
        review.doc_quote && h('tr', {}, h('th', { scope: 'row' }, external(review.doc_url, review.brand + ' docs')),
          h('td', { colspan: '2' }, h('q', {}, review.doc_quote))),
        h('tr', {}, h('th', { scope: 'row' }, external(review.url, 'Article')),
          h('td', { colspan: '2' }, h('q', {}, review.article_quote)))));
    const draft = review.subject + '\n\n' + review.body;
    return [
      h('p', {}, review.recommendation),
      group('Comparison table', null, h('div', { class: 'comparison-scroll' }, table)),
      group('Outreach draft', null, strong(review.subject),
        h('p', { style: { 'white-space': 'pre-wrap' } }, review.body), copy(draft, 'Copy draft'))
    ];
  }

  function intelligence(data) {
    const names = new Map(data.gaps.map(g => [g.competitor.toLowerCase(), g]));
    const weights = { high: 3, medium: 2, low: 1 };
    for (const ad of data.hooks) {
      const key = ad.competitor.toLowerCase();
      if (!names.has(key)) names.set(key, { competitor: ad.competitor });
    }
    return list(Array.from(names, ([key, gap]) => {
      const name = gap.competitor;
      const findings = [];
      for (const [url, source] of Object.entries(data.insights)) {
        if (source.owner !== name) continue;
        const quotes = Object.entries(source.quotes).map(([field, value]) => {
          const change = source.changes[field];
          if (!change) return h('div', {}, '“' + value + '”');
          return h('div', {}, field === 'pricing' ? 'Pricing copy' : 'Positioning',
            ' · ', day(change.since), ' “', change.before, '” → ', day(change.detected), ' “', value, '”');
        });
        findings.push(row([quotes, source.suggestion && h('p', {}, source.suggestion)],
          external(url, host(url) + ' · ' + day(source.checked))));
      }
      const articles = (data.scan?.pages || []).filter(p => p.names.includes(name))
        .sort((a, b) => (data.reviews[b.url]?.fit_score ?? -1) - (data.reviews[a.url]?.fit_score ?? -1));
      for (const page of articles) {
        const review = data.reviews[page.url];
        findings.push(row([external(page.url, page.title), review && h('p', {}, review.recommendation)],
          review?.fit_score == null ? 'Missing ' + profile.brand : 'Fit ' + review.fit_score + '/100'));
      }
      const local = data.local_gaps.find(g => g.competitor === name);
      for (const example of [...(gap.examples || []), ...(local?.examples || [])]) {
        const finding = example.recommended ? ' recommended ' + name + ' but did not recommend ' :
          ' mentioned ' + name + ' without mentioning ';
        findings.push(row([example.engine + finding + profile.brand + ' for “' + example.question + '”',
          h('p', {}, 'Test a sourced answer to this question on the most relevant ' + profile.brand + ' page.'),
          bar(...example.citations.map(url => external(url, host(url))))], day(example.observed)));
      }
      const hooks = data.hooks.filter(ad => ad.competitor.toLowerCase() === key && ad.hook)
        .sort((a, b) => weights[b.assessment.confidence] - weights[a.assessment.confidence]);
      const seen = new Set();
      for (const ad of hooks) {
        if (seen.has(ad.hook)) continue;
        seen.add(ad.hook);
        findings.push(row([external(ad.source_url, '“' + ad.hook + '”'),
          h('p', {}, ad.assessment.takeaway), note(ad.assessment.reason)],
          'Strong · ' + ad.assessment.confidence + ' confidence'));
        if (seen.size === 3) break;
      }
      const entry = group(name, null, list(findings, 'No findings yet.'));
      entry.classList.add('ws-intelligence');
      entry.firstChild.lastChild.before(h('span', { class: 'ws-value' }, count(findings.length, 'finding')));
      return entry;
    }), 'No competitors saved.');
  }

  function opportunities(data) {
    const scan = data.scan;
    if (!scan) return [];
    const waiting = new Map();
    const id = generation;
    const site = profile.site;
    const articles = [];
    function updateFit() {
      if (!data.fit_ranking) return;
      const score = item => data.reviews[item.url]?.fit_score ?? -1;
      articles.sort((a, b) => score(b.item) - score(a.item));
      articles.forEach(({ item, entry, badge }, index) => {
        const review = data.reviews[item.url];
        badge.textContent = review?.fit_score == null ? '—' : 'Fit ' + review.fit_score + '/100';
        const fit = review?.fit;
        badge.title = fit ? [fit.rationale, 'Audience ' + fit.audience + '/25 · Requirements ' + fit.requirements +
          '/40 · Evidence ' + fit.evidence + '/25 · Differentiation ' + fit.differentiation + '/10'].join('\n') : 'Awaiting AI fit score';
        entry.querySelector('summary strong').textContent = (index + 1) + '. ' + item.title;
        if (entry.parentElement) {
          const target = entry.parentElement.querySelectorAll(':scope > details')[index];
          if (target !== entry) target.before(entry);
        }
      });
    }
    async function refreshReviews() {
      if (!waiting.size || generation !== id || !main.isConnected) return;
      try {
        const result = await request('comparison-reviews?' + new URLSearchParams({ site }));
        if (generation !== id || !main.isConnected) return;
        for (const [url, slot] of waiting) {
          const review = result.reviews[url];
          if (review) {
            data.reviews[url] = review;
            slot.replaceChildren(...reviewDetails(review));
          } else if (result.pending.includes(url)) continue;
          else slot.textContent = 'Review unavailable';
          waiting.delete(url);
        }
        updateFit();
        if (waiting.size) setTimeout(refreshReviews, 5000);
      } catch (err) {
        for (const slot of waiting.values()) slot.textContent = err.message;
      }
    }
    const entries = data.ranked.map((item, i) => {
      const review = data.reviews?.[item.url];
      const slot = h('div', { class: 'comparison-review' });
      if (review) slot.append(...reviewDetails(review));
      else if (item.url && data.automatic) {
        slot.textContent = 'Analyzing…';
        waiting.set(item.url, slot);
      } else slot.textContent = item.action;
      const entry = group((i + 1) + '. ' + item.title, null, slot,
        bar(item.url ? external(item.url, 'Open ' + host(item.url)) : jump('content'),
          !review && !waiting.has(item.url) && copy([item.title, item.url, item.action].filter(Boolean).join('\n'), 'Copy task')));
      const badge = h('span', { class: 'ws-value', title: item.kind + ' priority' }, item.score + '/100');
      entry.firstChild.lastChild.before(badge);
      if (item.url) articles.push({ item, entry, badge });
      return entry;
    });
    updateFit();
    if (waiting.size) setTimeout(refreshReviews, 0);
    return [
      stats({ 'Ranked opportunities': data.ranked.length, 'Pages read': scan.checked ? scan.readable + ' / ' + scan.targets.length : '—',
        'Unprompted answers · 30 days': data.answers }),
      scan.error && note(scan.error),
      ...list(entries, 'No comparison gaps found.')
    ];
  }

  function liveAccounts() {
    const viewGeneration = generation;
    const labels = { google: 'Google Ads', meta: 'Meta Ads', linkedin: 'LinkedIn Ads',
      reddit: 'Reddit Ads', x: 'X Ads', microsoft: 'Microsoft Advertising',
      openai: 'ChatGPT Ads', tiktok: 'TikTok Ads' };
    const campaignsPanel = h('section', { 'aria-live': 'polite' });
    const adsPanel = h('section', { 'aria-live': 'polite' });
    const dashboard = h('section', { class: 'perf-dashboard', 'aria-live': 'polite' });
    const refresh = button('Refresh', update);
    function localDate(offset) {
      const d = new Date();
      d.setDate(d.getDate() + offset);
      return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
    }
    const start = h('input', { type: 'date', 'aria-label': 'Start date', max: localDate(0), value: localDate(-6) });
    const end = h('input', { type: 'date', 'aria-label': 'End date', max: localDate(0), value: localDate(0) });
    const custom = h('span', { hidden: true }, start, ' – ', end);
    const range = select('Date range', [['1', 'Today'], ['yesterday', 'Yesterday'], ['7', 'Last 7 days'],
      ['30', 'Last 30 days'], ['custom', 'Custom dates']], '7', value => {
      custom.hidden = value !== 'custom';
      refresh.textContent = custom.hidden ? 'Refresh' : 'Apply dates';
      if (custom.hidden) update();
      else refresh.disabled = false;
    });
    const views = { Overview: dashboard, Campaigns: campaignsPanel, Ads: adsPanel };
    let active = Object.hasOwn(views, performanceQuery.get('tab')) ? performanceQuery.get('tab') : 'Overview';
    const back = h('a', { href: '/performance' }, '← ' + (active === 'Overview' ? 'Ad performance overview' : active));
    const initial = performanceQuery.get('range');
    if (initial && [...range.options].some(option => option.value === initial)) range.value = initial;
    if (range.value === 'custom') {
      start.value = performanceQuery.get('start') || start.value;
      end.value = performanceQuery.get('end') || end.value;
      custom.hidden = false;
      refresh.textContent = 'Apply dates';
    }
    function adLabel(ad, campaignName) {
      const campaign = [campaignName, ad.campaign].find(name => name?.trim() && name.trim() !== ad.campaign_id);
      const headline = typeof ad.headline === 'string' ? ad.headline.trim() : '';
      return ad.name?.trim() || headline || campaign?.trim() || 'Ad ' + ad.id;
    }
    function adRow(ad, account, campaignName) {
      const details = [ad.campaign, account.name || account.id, ad.status].filter(Boolean).join(' · ');
      const metrics = ad.currency ? totals(ad) : 'No metrics reported';
      const summary = row(h('div', {}, strong(adLabel(ad, campaignName)), note(details)), metrics);
      if (!ad.cards) return summary;
      return h('section', {}, summary, h('dl', { class: 'ws-cards', 'aria-label': 'Link clicks by carousel card' },
        ad.cards.map((clicks, index) => h('div', {}, h('dt', {}, 'Card ' + (index + 1)),
          h('dd', {}, clicks == null ? '—' : count(clicks, 'link click')),
          clicks != null && meter(clicks, Math.max(...ad.cards))))),
        ad.cards.includes(null) && note('— means Meta did not report a count for that card.'));
    }
    const totals = m => [
      new Intl.NumberFormat(undefined, { style: 'currency', currency: m.currency, currencyDisplay: 'code' }).format(m.spend),
      count(m.impressions, 'impression'),
      m.clicks == null ? null : count(m.clicks, m.link_clicks == null ? 'click' : 'link click'),
      m.ctr_pct == null ? null : m.ctr_pct.toFixed(2) + '% CTR',
    ].filter(Boolean).join(' · ');
    function providerLabel(platform) {
      if (!Object.hasOwn(labels, platform)) return platform;
      return h('span', { class: 'perf-provider' }, h('img', {
        src: '/assets/brand/providers/' + platform + '.svg', alt: '',
        width: 20, height: 20, class: platform,
      }), labels[platform]);
    }
    function accountRows(provider) {
      const name = () => strong(providerLabel(provider.platform));
      // Account discovery confirms the connection even when reporting is unavailable.
      const rows = provider.accounts.map(account => row(name(), account.connection_label
        ? [account.connection_label, account.name || account.id].join(' · ') : 'Connected'));
      if (provider.status) rows.push(row(name(), provider.status));
      return rows;
    }
    function meter(value, max) {
      return h('div', { class: 'perf-track', 'aria-hidden': 'true' },
        h('div', { style: { width: (max ? 100 * value / max : 0) + '%' } }));
    }
    const number = n => n.toLocaleString();
    const money = (n, currency) => new Intl.NumberFormat(undefined,
      { style: 'currency', currency, currencyDisplay: 'code' }).format(n);
    const percent = value => value == null ? '—' : value.toFixed(2) + '%';
    let comparison = 'spend';
    function campaignPage(providers, dates) {
      const source = providers.find(p => p.platform === performanceQuery.get('platform'));
      const account = source?.accounts.find(a => a.id === performanceQuery.get('account'));
      const campaign = account?.campaigns?.find(c => c.id === campaignId);
      if (!campaign) {
        dashboard.replaceChildren(note(account?.campaign_warning || source?.status ||
          'No results for this campaign in the selected dates. Try another range.'));
        return;
      }
      if (main.isConnected) {
        main.querySelector('h1').textContent = campaign.name;
        document.title = campaign.name + ' · Ad performance';
      }
      const ads = account.ads.filter(ad => ad.campaign_id === campaignId);
      const unitCost = value => value == null ? '—' : money(value, campaign.currency);
      const summary = stats({
        Spend: money(campaign.spend, campaign.currency), Impressions: number(campaign.impressions),
        Clicks: campaign.clicks == null ? '—' : number(campaign.clicks), CTR: percent(campaign.ctr_pct),
      });
      const details = [note([labels[source.platform] || source.platform, account.name || account.id,
        campaign.status, dates].filter(Boolean).join(' · ')), summary,
        row('Cost per click', unitCost(campaign.cpc)),
        row('Cost per 1,000 impressions', unitCost(campaign.ecpm)),
        row('ROAS', campaign.roas == null ? 'No attributed revenue data' : campaign.roas.toFixed(2) + '× · ' + [campaign.roas_source, campaign.window].filter(Boolean).join(' · '))];
      if (ads.length || account.ad_warning) {
        details.push(h('h2', {}, 'Ads'));
        if (account.ad_warning) details.push(note(account.ad_warning));
        for (const ad of ads) details.push(adRow(ad, account, campaign.name));
      }
      dashboard.replaceChildren(...details);
    }
    const currencyKey = 'distribution-factory.currency.' + (profile?.site || '');
    let preferred = 'CAD';
    try { preferred = localStorage.getItem(currencyKey) || preferred; } catch { /* Storage disabled. */ }
    let platforms = [], chosen = active === 'Overview' ? new Set() : null;
    let otherSelection = active === 'Overview' ? null : new Set();
    const providerName = id => (labels[id] || id).replace(/ (Ads|Advertising)$/, '');
    const providerText = h('span');
    const providerMenu = h('div', { class: 'picker perf-providers', popover: 'auto', role: 'group',
      'aria-label': 'Providers', onbeforetoggle: event => {
        if (event.newState !== 'open') return;
        const { left, bottom } = provider.getBoundingClientRect();
        providerMenu.style.left = Math.max(8, Math.min(left, innerWidth - 228)) + 'px';
        providerMenu.style.top = bottom + 4 + 'px';
        providerMenu.style.maxHeight = Math.max(100, innerHeight - bottom - 16) + 'px';
      } });
    const provider = h('button', { type: 'button', class: 'dropdown-trigger', popoverTargetElement: providerMenu },
      providerText, icon('downSmall'));
    const aggregate = h('input', { type: 'checkbox', checked: true, onchange: () => {
      syncProviders();
      renderSelection();
    } });
    const all = h('input', { type: 'checkbox', onchange: () => {
      chosen = all.checked ? null : new Set();
      if (active === 'Overview') aggregate.checked = all.checked;
      syncProviders();
      renderSelection();
    } });
    const options = h('div');
    providerMenu.append(h('label', {}, all, 'Select all'),
      h('label', {}, aggregate, 'All providers'), options);
    const showAggregate = () => active === 'Overview' && aggregate.checked;
    function syncProviders() {
      const selected = platforms.filter(id => !chosen || chosen.has(id));
      all.checked = selected.length === platforms.length && (active !== 'Overview' || aggregate.checked);
      all.indeterminate = !all.checked && (selected.length > 0 || showAggregate());
      providerText.textContent = showAggregate()
        ? 'All providers' + (selected.length ? ' + ' + selected.length : '')
        : !selected.length ? 'Select providers'
        : selected.length <= 2 ? selected.map(providerName).join(', ') : count(selected.length, 'provider');
      for (const input of options.querySelectorAll('input')) input.checked = selected.includes(input.value);
    }
    function updateProviders(ids) {
      if (ids.join() !== platforms.join()) {
        platforms = ids;
        options.replaceChildren(...ids.map(id => h('label', {}, h('input', {
          type: 'checkbox', value: id, onchange: event => {
            chosen ??= new Set(platforms);
            if (event.target.checked) chosen.add(id);
            else chosen.delete(id);
            if (platforms.every(key => chosen.has(key))) chosen = null;
            syncProviders();
            renderSelection();
          },
        }), providerName(id))));
      }
      syncProviders();
    }
    provider.hidden = true;
    const currency = select('Account currency', [], null, code => {
      preferred = code;
      try { localStorage.setItem(currencyKey, code); } catch { /* Keep the selection in this view. */ }
      renderSelection();
    });
    currency.hidden = true;
    let reportData;
    function renderSelection() {
      const { providers, query, preview } = reportData;
      const selected = providers.filter(p => showAggregate() || !chosen || chosen.has(p.platform));
      if (!selected.length) {
        currency.hidden = true;
        for (const panel of [dashboard, campaignsPanel, adsPanel]) {
          panel.replaceChildren(note(chosen?.size === 0 ? 'Select one or more providers.' : 'Waiting for selected providers…'));
        }
        return;
      }
      const codes = [...new Set(selected.flatMap(p => p.accounts.flatMap(a =>
        a.metrics.map(m => m.currency))))].sort();
      currency.replaceChildren(...codes.map(code => h('option', { value: code }, code)));
      currency.value = codes.includes(preferred) ? preferred : codes[0] || '';
      currency.hidden = !codes.length;
      currency.disabled = false;
      const code = currency.value;
      const matches = item => item.currency === code;
      const filtered = selected.map(p => ({ ...p, accounts: p.accounts.flatMap(a => {
        const metrics = a.metrics.filter(matches);
        if (a.metrics.length && !metrics.length) return [];
        return [{ ...a, metrics, daily: (a.daily || []).filter(matches),
          campaigns: (a.campaigns || []).filter(matches),
          ads: a.ads.filter(ad => matches(ad) || (!ad.currency && metrics.length)) }];
      }) }));
      dashboard.replaceChildren(...overview(filtered, query.start, query.end));
      if (!preview) {
        campaignsPanel.replaceChildren(...campaignList(filtered, query));
        adsPanel.replaceChildren(...adList(filtered, query));
      }
    }
    function overview(providers, first, last) {
      const accounts = providers.flatMap(p => p.accounts.map(a => ({ ...a, providerId: p.platform, platform: labels[p.platform] || p.platform })));
      const reporting = accounts.filter(a => a.metrics.length);
      const metrics = reporting.flatMap(a => a.metrics.map(m => ({ ...m, platform: a.platform, account: a.name || a.id })));
      const sum = (rows, key) => rows.reduce((total, r) => total + r[key], 0);
      const impressions = sum(metrics, 'impressions'), spend = sum(metrics, 'spend');
      const clicks = metrics.length && metrics.every(m => m.clicks != null) ? sum(metrics, 'clicks') : null;
      const cards = stats({
        Spend: metrics.length ? money(spend, currency.value) : '—',
        Impressions: metrics.length ? number(impressions) : '—',
        Clicks: clicks == null ? '—' : number(clicks),
        CPC: clicks > 0 ? money(spend / clicks, currency.value) : '—',
        CTR: percent(clicks != null && impressions > 0 ? 100 * clicks / impressions : null),
      });
      cards.classList.add('perf-overview-stats');
      const chart = h('df-account-trend');
      function draw() {
        chart.render(reporting, first, last, comparison,
          ['spend', 'cpc'].includes(comparison) ? currency.value : null, { aggregate: showAggregate(), chosen });
      }
      const picker = select('Compare accounts by', [['spend', 'Spend'], ['impressions', 'Impressions'],
        ['clicks', 'Clicks'], ['cpc', 'CPC'], ['ctr_pct', 'CTR'], ['roas', 'ROAS']], comparison, value => {
        comparison = value;
        draw();
      });
      draw();
      const content = [cards, h('div', { class: 'perf-compare' },
        bar(h('h2', {}, 'Accounts'), chart.legend, picker), chart),
        group('Account details', null, providers.flatMap(accountRows))];
      return content;
    }
    function coverage(providers, ads = false) {
      const messages = new Set();
      for (const p of providers) {
        const label = labels[p.platform] || p.platform;
        if (p.status) messages.add(label + ' · ' + p.status);
        if (ads && p.platform === 'microsoft') {
          messages.add('Microsoft provides account and campaign reporting only.');
          continue;
        }
        for (const account of p.accounts) {
          const warning = (ads && account.ad_warning) || account.campaign_warning;
          if (warning) messages.add(label + ' · ' + warning);
        }
      }
      return [...messages].map(message => note(message));
    }
    function campaignList(providers, query) {
      const campaigns = providers.flatMap(p => p.accounts.flatMap(a => (a.campaigns || []).map(c => ({
        ...c, platform: p.platform,
        href: '/performance?' + new URLSearchParams({ ...query, tab: 'Campaigns', platform: p.platform, account: a.id, campaign: c.id }),
      }))));
      campaigns.sort((a, b) => a.currency.localeCompare(b.currency) || b.spend - a.spend);
      const table = h('div', { class: 'perf-table' }, h('table', { 'aria-label': 'Campaign performance' },
        h('thead', {}, h('tr', {}, ['Campaign', 'Platform', 'Status', 'Spend', 'Impressions', 'Clicks', 'CPC', 'CTR', 'ROAS']
          .map(label => h('th', { title: label === 'Clicks' ? 'Meta uses link clicks.' : undefined }, label)))),
        h('tbody', {}, campaigns.map(c => h('tr', {},
          h('th', { scope: 'row' }, h('a', { href: c.href }, c.name)), h('td', {}, providerLabel(c.platform)),
          h('td', { class: 'perf-status' }, c.status ? text(c.status).toLowerCase() : '—'),
          h('td', {}, money(c.spend, c.currency)), h('td', {}, number(c.impressions)),
          h('td', {}, c.clicks == null ? '—' : number(c.clicks)),
          h('td', {}, c.cpc == null ? '—' : money(c.cpc, c.currency)), h('td', {}, percent(c.ctr_pct)),
          h('td', { title: [c.roas_source, c.window].filter(Boolean).join(' · ') }, c.roas == null ? '—' : c.roas.toFixed(2) + '×'))))));
      const warnings = coverage(providers);
      if (!campaigns.length) return warnings.length ? warnings : [note('No campaign activity reported for these dates.')];
      return [table, ...warnings, ...(campaigns.some(c => c.roas == null)
        ? [note('— means no spend or no attributed purchase data.')] : [])];
    }
    function adList(providers, query) {
      const rows = providers.flatMap(p => p.accounts.flatMap(account => account.ads.map(ad => {
        const campaign = account.campaigns?.find(c => c.id === ad.campaign_id);
        const href = campaign && '/performance?' + new URLSearchParams({
          ...query, tab: 'Ads', platform: p.platform, account: account.id, campaign: campaign.id,
        });
        return { ...ad, href, label: adLabel(ad, campaign?.name), platform: p.platform };
      })));
      const warnings = coverage(providers, true);
      if (!rows.length) return warnings.length ? warnings : [note('No ads reported for these dates.')];
      rows.sort((a, b) => (b.impressions || 0) - (a.impressions || 0));
      const headers = ['Ad', 'Platform', 'Spend', 'Impressions', 'Clicks', 'CPC', 'CTR'];
      const table = h('div', { class: 'perf-table' }, h('table', { 'aria-label': 'Ad performance' },
        h('thead', {}, h('tr', {}, headers.map(label => h('th', {
          title: label === 'Clicks' ? 'Meta uses link clicks.' : undefined,
        }, label)))),
        h('tbody', {}, rows.map(ad => h('tr', {},
          h('th', { scope: 'row' }, ad.href ? h('a', { href: ad.href }, ad.label) : ad.label),
          h('td', {}, providerLabel(ad.platform)), h('td', {}, ad.currency ? money(ad.spend, ad.currency) : '—'),
          h('td', {}, ad.impressions?.toLocaleString() ?? '—'), h('td', {}, ad.clicks?.toLocaleString() ?? '—'),
          h('td', {}, ad.currency && ad.cpc != null ? money(ad.cpc, ad.currency) : '—'),
          h('td', {}, percent(ad.ctr_pct)))))));
      return [table, ...warnings];
    }
    function message(...parts) {
      for (const view of Object.values(views)) view.replaceChildren(note(...parts));
    }
    function renderReport(data, query, preview = false) {
      if (!data.providers?.length) {
        message(data.message || 'No connected ad accounts.');
        for (const view of Object.values(views)) view.append(jump('connectors'));
        provider.hidden = currency.hidden = true;
        reportData = null;
        return;
      }
      if (campaignId) {
        const dates = query.start === query.end ? query.start : query.start + ' – ' + query.end;
        campaignPage(data.providers, dates);
        return;
      }
      reportData = { providers: data.providers, query, preview, pending: data.pending_platforms || [] };
      updateProviders([...new Set([...data.providers.map(p => p.platform), ...reportData.pending])].sort());
      provider.hidden = false;
      renderSelection();
    }
    let refreshVersion = 0;
    let visiblePath;
    async function update() {
      const version = ++refreshVersion;
      const current = () => main.isConnected && generation === viewGeneration && version === refreshVersion;
      const preset = range.value;
      const first = preset === 'custom' ? start.value : localDate(preset === 'yesterday' ? -1 : 1 - Number(preset));
      const last = preset === 'custom' ? end.value : localDate(preset === 'yesterday' ? -1 : 0);
      if (!first || !last || first > last || last > localDate(0) || Date.parse(last) - Date.parse(first) > 30 * 86400000) {
        notice.textContent = 'Choose up to 31 days ending today or earlier.';
        refresh.disabled = false;
        return;
      }
      const query = { site: profile?.site || '', start: first, end: last, range: preset };
      const params = new URLSearchParams(query);
      const url = new URLSearchParams(params);
      url.set('tab', active);
      back.href = '/performance?' + url;
      if (campaignId) {
        for (const field of ['platform', 'account', 'campaign']) url.set(field, performanceQuery.get(field) || '');
      }
      if (main.isConnected) history.replaceState(null, '', '/performance?' + url);
      const path = 'live-accounts?' + params;
      notice.textContent = '';
      refresh.disabled = true;
      refresh.textContent = 'Refreshing…';
      if (visiblePath !== path) {
        visiblePath = undefined;
        provider.hidden = currency.hidden = true;
        message(campaignId ? 'Loading campaign…' : 'Loading connected accounts…');
      }
      let overviewTimer, finished = false;
      try {
        if (!visiblePath) {
          const cached = await request(path + '&cached=1').catch(() => null);
          if (!current()) return;
          // Older board servers respond directly with live data.
          if (cached?.providers) {
            renderReport(cached, query);
            visiblePath = path;
            return;
          }
          if (cached?.report?.providers) {
            renderReport(cached.report, query);
            visiblePath = path;
          }
        }
        const live = request(path);
        if (!visiblePath && !campaignId) {
          // Give the full request time to register its shared refresh.
          overviewTimer = setTimeout(async () => {
            let revision = 0;
            while (!finished && current()) {
              const progress = await request(path + '&overview=1&after=' + revision).catch(() => null);
              if (finished || !current() || !progress?.report?.providers?.length) return;
              renderReport(progress.report, query, true);
              campaignsPanel.replaceChildren(note('Loading campaign performance…'));
              adsPanel.replaceChildren(note('Loading ad performance…'));
              visiblePath = path;
              const pending = progress.report.pending_platforms || [];
              notice.textContent = pending.length
                ? 'Partial totals. Waiting for ' + pending.map(platform => labels[platform] || platform).join(', ') + '…'
                : 'Loading campaign, ad, and ROAS details…';
              if (progress.finished || !pending.length || progress.version <= revision || !progress.version) return;
              revision = progress.version;
            }
          }, 250);
        }
        const data = await live;
        if (!current()) return;
        if (!data.providers && visiblePath) throw new Error(data.message);
        renderReport(data, query);
        visiblePath = data.providers ? path : undefined;
        notice.textContent = '';
      } catch (error) {
        if (!current()) return;
        if (visiblePath && reportData?.preview) {
          notice.textContent = reportData.pending.length
            ? 'Showing partial account totals. Live refresh failed. Use Refresh to retry.'
            : 'Showing account totals. Details failed to load. Use Refresh to retry.';
          campaignsPanel.replaceChildren(note('Campaign performance unavailable.'));
          adsPanel.replaceChildren(note('Ad performance unavailable.'));
        } else if (visiblePath) notice.textContent = 'Showing the saved report. Live refresh failed.';
        else message(error.message);
      } finally {
        finished = true;
        clearTimeout(overviewTimer);
        if (current()) {
          refresh.disabled = false;
          refresh.textContent = custom.hidden ? 'Refresh' : 'Apply dates';
        }
      }
    }
    update();
    controls.prepend(refresh);
    const toolbar = bar(provider, providerMenu, range, custom, currency);
    toolbar.classList.add('perf-toolbar');
    if (campaignId) return [back, toolbar, dashboard];
    function show(name) {
      if (active !== name && (active === 'Overview' || name === 'Overview')) {
        [chosen, otherSelection] = [otherSelection, chosen];
      }
      const changed = active !== name;
      active = name;
      aggregate.parentElement.hidden = name !== 'Overview';
      if (changed && reportData) {
        syncProviders();
        renderSelection();
      }
      const url = new URL(location.href);
      url.searchParams.set('tab', name);
      history.replaceState(null, '', url);
      return [toolbar, views[name]];
    }
    return tabs({
      Overview: () => show('Overview'),
      Campaigns: () => show('Campaigns'),
      Ads: () => show('Ads'),
    }, active);
  }

  function report(data) {
    const top = bar();
    switch (key) {
      case 'wallet': return wallet(data);
      case 'monitoring': {
        const stamp = value => new Date(value).toLocaleString(undefined, { timeZone: data.timezone,
          month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
        const site = data.site;
        // Keep pre-existing schedules editable without offering other engines at launch.
        const engines = data.engine_choices.filter(item =>
          (item.billing || data.engines.includes(item.engine)) && (item.available || item.guided));
        const selected = engines.filter(item => data.engines.includes(item.engine));
        const update = async (enabled, run_now = false) => {
          try {
            await post('monitoring', { site, enabled, run_now });
            await load();
          } catch (err) { notice.textContent = err.message; }
        };
        function settings() {
          const check = (name, label, checked) => h('label', { class: 'ws-check' },
            h('input', { type: 'checkbox', name, checked }), label);
          const choices = Object.entries(data.sections);
          const ads = ['google', 'reddit', 'linkedin', 'openai', 'meta', 'x', 'microsoft', 'tiktok'];
          const visibility = check('visibility', 'AEO/GEO', data.categories.includes('visibility'));
          const paid = engines.filter(e => e.billing && e.available);
          const approve = check('approve-paid', 'I approve recurring Telos charges up to this monthly budget.', false);
          approve.firstChild.required = true;
          const budget = h('div', {}, budgetFields(data), approve);
          const engineList = h('div', { class: 'ws-engines' },
            note('For a single question, use Run once in ', jump('aeo-geo'), '. Select engines here only for recurring checks. ', apiNote),
            engines.some(e => e.available) && strong('Automatic checks'),
            engines.map((item, i) => item.available && check('engine-' + i,
              engineName(item), data.engines.includes(item.engine))),
            paid.length > 0 && budget,
            !engines.some(e => e.billing) && note('Authorize AI checks in Wallet to enable scheduled searches. You can still report on saved answers.'),
            [...new Set(engines.filter(e => e.available && !e.billing).map(e => 'Up to ' + count(e.limit, 'question') + ' per batch. Each answer stays current for ' +
              count(e.days, 'day') + '.'))].map(message => note(message)),
            engines.some(e => e.guided) && strong('Guided checks'),
            engines.some(e => e.guided) && note('Questions stay in AEO/GEO → Engines until you open them. Some providers require permission or an account.'),
            h('div', {class: 'ws-options'}, engines.map((item, i) =>
              item.guided && h('div', {}, check('engine-' + i, item.engine, data.engines.includes(item.engine)),
                item.review?.reason && note(item.review.reason)))));
          const toggle = () => {
            engineList.hidden = !visibility.firstChild.checked;
            budget.hidden = engineList.hidden || !engines.some((e, i) =>
              e.billing && engineList.querySelector('[name="engine-' + i + '"]')?.checked);
            budget.querySelectorAll('input, select').forEach(el => { el.disabled = budget.hidden; });
          };
          engineList.addEventListener('change', toggle);
          visibility.firstChild.addEventListener('change', toggle);
          toggle();
          form('Monitor ' + site, [
            note('11 AM and 4 PM Toronto time. Leave the local app or research worker running. Reports stay private.'),
            data.source === 'managed' ? note('Telos manages research for this workspace.') : field('Web research', 'source', data.source, { options: [
              ['public', 'Public pages and saved results'], ['codex', 'My Codex subscription'],
              ['claude', 'My Claude Code subscription']] }),
            data.source !== 'managed' && note('AI search shares your public website, topics and competitors with your signed-in local client and uses plan limits. No API key fallback.'),
            [0, 1, 7].map(days => h('div', { class: 'ws-options' },
              strong(({0: 'Every report', 1: 'Daily', 7: 'Weekly'})[days]),
              choices.filter(([, s]) => s.days === days).map(([id, s]) =>
                id === 'visibility' ? visibility : check(id, s.name, data.categories.includes(id))),
              days === 1 && engineList)),
            note('HARO requires a connected feed. No replies or ads are published.'),
            data.source !== 'managed' && group('Live ad reports', 'Uncheck to use only the selected platforms.',
              [check('connected_reports', 'All connected reporting platforms', data.connected_reports ?? !data.platforms.length),
              ...ads.map(id => check(id, ({google:'Google', reddit:'Reddit', linkedin:'LinkedIn', openai:'ChatGPT Ads',
                meta:'Meta', x:'X', microsoft:'Microsoft', tiktok:'TikTok'})[id], data.platforms.includes(id)))]),
          ], async values => {
            await post('monitoring', { site, enabled: true, source: values.source,
              categories: choices.map(([id]) => id).filter(id => values[id]),
              ...approval(values, values.visibility && engines.find((e, i) => e.billing && values['engine-' + i])),
              engines: values.visibility ? engines.filter((_, i) => values['engine-' + i]).map(e => e.engine) : [],
              connected_reports: !!values.connected_reports,
              platforms: values.advertising && !values.connected_reports ? ads.filter(id => values[id]) : [] });
            return 'Monitoring scheduled for ' + site + '.';
          }, data.enabled ? 'Save changes' : 'Enable monitoring');
        }
        if (data.enabled) top.append(button('Pause', () => update(false)));
        else top.append(button('Run report once', () => form('Run one public report?', [
          note('Check public pages and saved evidence for website health, content, competitors and backlinks. This does not start a schedule or use AI credits.')
        ], async () => {
          await post('report-once', { site });
          return 'Report saved. Automatic monitoring is off.';
        }, 'Run report'), true));
        if (data.status !== 'running') top.append(button(data.enabled ? 'Edit checks' : 'Set up monitoring', settings));
        const pages = {research:'signals', competitors:'competitors', competitor_ads:'competitors', visibility:'aeo-geo',
          articles:'articles', backlinks:'backlinks', website:'websites', content:'content', advertising:'performance'};
        const digest = r => [
          note(stamp(r.created_at) + ' · Toronto · ' +
            ({codex:'Codex', claude:'Claude Code', managed:'Telos', public:'Public pages'}[r.source]) + ' · ' + (r.previous ?
            r.changes.length ? 'Changed since last report — ' + r.changes.join(', ') : 'No changes detected' : 'First report for these settings')),
          r.actions.length > 0 && h('ol', { class: 'ws-actions' }, r.actions.slice(0, 3).map(a => h('li', {}, a))),
          ...r.sections.map(s => group(s.name + ' · ' + (s.carried ? 'carried forward' : s.state), s.summary,
            s.checked && note((s.carried ? 'Carried forward from ' : 'Checked ') + stamp(s.checked) + ' Toronto'),
            s.comparison && note(s.comparison), s.previous && note('Previous report · ' + s.previous), s.action && note(s.action),
            s.action && ['telos', 'open_source'].includes(s.metrics?.connector) &&
              h('a', { href: '/connectors#' + s.metrics.connector }, 'Review connections'),
            s.metrics?.engines?.map(e => row(strong(e.engine), e.status + (e.prospects && !s.carried ?
              ' · ' + count(e.prospects, 'new backlink prospect') : ''),
              e.policy && external(e.policy, 'Policy'),
              (s.carried ? 'Prior check' : e.instruction && !e.sessions ? 'No automatic search' : count(e.saved, 'new answer')) +
                (e.due == null ? '' : ' · ' + e.due + ' due'))),
            s.metrics?.ads && typeof s.metrics.ads === 'object' && Object.entries(s.metrics.ads).map(([name, n]) => row(name, count(n, 'saved ad'))),
            s.metrics?.totals && Object.entries(s.metrics.totals).map(([currency, stats]) => row(currency + ' ' + text(stats.spend),
              text(stats.impressions) + ' impressions · ' + text(stats.clicks) + ' clicks · ' + text(stats.ctr_pct) + '% CTR')),
            s.metrics?.coverage && Object.entries(s.metrics.coverage).map(([platform, status]) => row(platform, text(status))),
            s.links.map(l => row(external(l.url, l.title || l.url), l.detail,
              s.new_sources?.includes(l.url) && strong('New in sample'))),
            s.key === 'haro' && h('a', { href: '/haro/' }, 'Open HARO inbox'),
            pages[s.key] && jump(pages[s.key])))];
        const [latest, ...older] = data.reports;
        return [top, row(strong(data.enabled ? 'Monitoring ' + data.status : 'Monitoring off'),
          data.enabled ? '11 AM and 4 PM Toronto time' + (data.next_run_at ? ' · Next slot ' + stamp(data.next_run_at) : '') : 'Choose Set up monitoring to schedule recurring checks.'),
          data.enabled && data.categories.includes('visibility') && row(strong('AI answer engines'),
            selected.length ? count(selected.filter(e => e.available).length, 'automatic engine') + ' · ' +
              count(selected.filter(e => e.guided).length, 'guided check') : 'Saved answers only. Edit checks to select engines.', jump('aeo-geo')),
          data.last_error && note(data.last_error),
          ...(latest ? digest(latest) : []),
          older.length > 0 && group('Earlier reports', count(older.length, 'report'),
            older.map(r => group(stamp(r.created_at), r.source, ...digest(r))))];
      }
      case 'aeo-geo': {
        const m = data.current;
        top.append(select('Answer source', [['observed', 'Public engines'], ['local', 'Local models']], origin,
          value => { origin = value; series = ''; offset = 0; load(); }), origin !== 'local' && jump('wallet'), jump('monitoring'));
        const resume = e => form('Resume ' + e.engine + '?', [note(e.stopped),
          note('Confirm the issue is resolved and you have permission to resume. This restores the next scheduled check.')],
          async () => {
            await post('resume-engine', { site: profile.site, engine: e.engine });
            return 'Engine resumed for the next check.';
          }, 'Resume engine');
        const showSeries = value => { series = value; offset = 0; load(); };
        const versions = [...new Set(data.history.map(r => r.version))];
        const priorVersions = [...new Set(data.history.filter(e => !e.active).map(e => e.version))];
        const versionName = value => !priorVersions.includes(value) ? 'Current profile' :
          'Earlier profile ' + (priorVersions.indexOf(value) + 1);
        const views = {
          Questions: () => !data.questions.length ? [copy(
            `Generate and score buyer questions for ${data.site} using Distribution Factory. Read distribution_setup, follow query_generation and save buyer_plan. Use only public site evidence unless I authorize Search Console. Skip paid searches.`,
            'Copy to agent')] : data.questions.map(q => row(strong(q.question),
            [q.buyer_intent.score == null ? q.intent_stage : intentLabel(q.buyer_intent) + ' · ' + q.buyer_intent.reason,
             q.brand_mentions != null && count(q.brand_mentions, 'brand mention'), q.engines.join(', ')].filter(Boolean).join(' · '))),
          Google: () => !data.google?.rankings?.length ? [copy(
            `Preview research_google_rankings for ${data.site}. Show me the market and estimated cost before running paid checks.`,
            'Copy to agent')] : [
            note([data.google.market.location_code === 2840 ? 'US' : 'Market ' + data.google.market.location_code,
              data.google.market.language_code, data.google.market.device,
              data.google.weekly ? 'Weekly checks enabled' : 'One-time check'].join(' · ')),
            ...data.google.rankings.map(r => group(r.keyword,
              [r.position ? 'Google #' + r.position : r.status === 'outside_top_10' ? 'Outside top 10' : r.status === 'likely_outside_top_10' ? 'Likely outside top 10' : r.status === 'partial' ? 'Partial results' : 'Position unavailable',
                r.monthly_searches != null && r.monthly_searches.toLocaleString() + ' est. searches/month',
                day(r.checked_at)].filter(Boolean).join(' · '),
              r.score != null && note('Opportunity score · ' + r.score + '/100'),
              r.question && note(r.question), r.url && external(r.url),
              r.competitor_positions?.length > 0 && note(r.competitor_positions.map(
                result => result.domain + ' #' + result.position).join(' · ')),
              r.ahead?.length > 0 && note((r.status === 'partial' ? 'Top results · ' : 'Ranking ahead · ') + r.ahead.map(domain => r.inferred_publishers?.some(p => p.domain === domain) ? domain + ' (inferred)' : domain).join(', ')),
              ...r.history.slice(1).map(h => row(day(h.checked_at),
                h.position ? '#' + h.position : h.status === 'outside_top_10' ? 'Outside top 10' : h.status === 'likely_outside_top_10' ? 'Likely outside top 10' : h.status === 'partial' ? 'Partial results' : 'Unavailable'))))
          ],
          Recommendations: () => list(data.content_briefs.map(b => row(strong(b.topic),
            text(b.action) + ' · ' + b.question, b.target && external(b.target))), 'No topics yet.'),
          History: () => list(versions.map(version => {
            const entries = data.history.filter(r => r.version === version);
            const total = entries.reduce((sum, r) => sum + r.answers, 0);
            return group(versionName(version) + ' · ' + count(total, 'answer'), 'Last measured ' + day(entries[0].last_seen),
              entries.map(e => row(strong(e.engine), count(e.answers, 'answer') + ' · ' + e.neutral + ' unprompted · ' +
                e.cited + ' citing this site')), button('View saved answers', () => showSeries(version)));
          }), 'No saved observations for this source.'),
          Evidence: () => [series && bar(strong(versionName(series) + ' · all saved dates'), button('Back to current window', () => showSeries(''))),
            ...paginate(list(data.evidence.map(e => group(e.question, e.engine + ' · ' + day(e.observed),
            note('Mentions · ' + (e.mentions.join(', ') || 'None')), e.citations_complete === false && note('Incomplete source URLs · ' + (e.source_labels || []).join(', ')),
            e.citations.map(url => row(external(url))))),
            'No completed answers in this window.'), data.next_offset != null)],
          Engines: () => [
            ...data.collectors.map(e => {
              const restricted = ['permission', 'account'].includes(e.review?.method);
              const status = e.stopped || ({collect:'Ready for the next batch', current:'Up to date',
                review: restricted ? 'Access required' : 'Guided review', running:'Running'}[e.next]);
              return row(strong(e.engine), [status, e.due != null && count(e.due, 'question') + ' due'].filter(Boolean).join(' · '),
                e.review?.reason && external(e.review.policy, 'Policy'),
                e.can_resume && button('Resume', () => resume(e)));
            }),
            ...list(Object.entries(data.by_engine).map(([engine, m]) => row(
              strong((data.collectors.find(e => e.engine.toLowerCase() === engine)?.engine || engine) + ' · 30 days'),
            count(m.answers, 'answer') + ' · ' + m.neutral_answers + ' unprompted', 'Brand inclusion ' + rate(m.brand_inclusion))), 'No engine results yet.')],
          Citations: () => list(data.citation_sources.map(s => row(external(s.url), s.engines.join(', '), count(s.answers, 'answer'))),
            'No external citations recorded yet.'),
        };
        const metrics = stats({ Questions: data.questions.length, Answers: m.answers, 'Brand inclusion': rate(m.brand_inclusion),
          'Site citation rate': rate(m.site_citation_rate) });
        metrics.title = 'Last 30 days · ' + count(m.neutral_answers, 'unprompted answer') +
          ' · ' + count(m.citation_answers, 'answer') + ' with complete source URLs';
        return [top, metrics, automation(data),
          ...tabs(views, offset || series ? 'Evidence' : 'Questions')];
      }
      case 'backlinks':
        return [top, stats({ 'Referring pages': data.pages, 'Confirmed links': data.live, 'Lost links': data.lost, 'To review': data.actionable }),
          ...tabs({
            Pages: () => paginate(list(data.items.map(i => row(external(i.source), [text(i.state), i.channel, i.last_check === 'unavailable' ? 'Unavailable' : '', i.review,
              i.cited_answers_30d ? count(i.cited_answers_30d, 'citation') : ''].filter(Boolean).join(' · '))),
              'No referring pages found.'), data.has_more),
            'Search queries': () => Object.entries(data.queries).map(([channel, queries]) =>
              group(text(channel), count(queries.length, 'search', 'searches'), queries.map(q => row(q, '', copy(q))))),
            Changes: () => list(data.recent_changes.map(c => row(external(c.source), text(c.event) + ' · ' + day(c.recorded))), 'No link changes yet.'),
          })];
      case 'content':
        return [top, ...tabs({
          'Content briefs': () => data.briefs.map(b => {
            const draft = ['# ' + b.topic, b.question, ...b.outline.map(o => '- ' + o), b.target, ...b.competitor_examples].filter(Boolean).join('\n\n');
            return group(b.topic, intentLabel(b.buyer_intent) + ' · ' + text(b.action) + ' · ' + b.question, b.target && external(b.target),
              h('ol', {}, b.outline.map(o => h('li', {}, o))), b.competitor_examples.map(url => row(external(url), 'Competitor example')),
              b.sources_to_check.map(s => row(external(s.url), 'Cited source')), copy(draft, 'Copy brief'));
          }),
          'Page audits': () => list(data.pages.map(p => group(p.url, (p.competitor || profile.brand) + ' · ' + day(p.checked),
            external(p.url, 'Open page'), note('Topics answered · ' + (p.answered_topics.join(', ') || 'None detected')),
            p.actions.map(action => h('p', {}, action)))), 'No page audits yet.'),
        })];
      case 'competitors':
        top.append(jump('websites'));
        return [top,
          ...tabs({
            'Comparison gaps': () => profile.competitors.length ? opportunities(data) : [note('Add competitors in Website setup to start.')],
            'Competitor intelligence': () => intelligence(data),
            'Strong hooks': () => list((data.hooks || []).map(item =>
              group(item.hook, null, h('p', {}, item.assessment.takeaway), external(item.source_url, item.competitor))),
              'No rated hooks yet.'),
            'Competitor ads': () => list(data.boards.map(b => row(h('a', { href: '/campaigns/' + b.board_id }, b.name),
              b.competitor_of + ' · ' + b.platforms.join(', '), b.with_signals + ' of ' + b.items + ' with signals')),
              'No competitor ad boards saved in this local profile.'),
          }, location.hash === '#intelligence' ? 'Competitor intelligence' : undefined)];
      case 'articles': {
        top.append(jump('backlinks'));
        const targets = data.groups.flatMap(g => g.articles.filter(a => Object.keys(a.competitor_links || {}).length));
        return [top, stats({ Publishers: data.publishers, Articles: data.articles, 'Due for review': data.queue.due }),
          ...tabs({
            Publishers: () => paginate(list(data.groups.map(g => group(g.publisher, text(g.stage) + ' · ' + count(g.articles.length, 'article'),
              h('p', {}, g.next_step), g.blocks.map(reason => note(reason)), g.articles.map(a => row(external(a.source, a.title || a.source),
                [text(a.stage), a.author, day(a.checked)].filter(Boolean).join(' · '))),
              g.articles.filter(a => a.draft).map(a => row(a.draft.entry, external(a.draft.proof, 'Check evidence'), copy(a.draft.entry))))),
              'No publishers found.'), data.next_offset != null),
            'Outreach drafts': () => list(data.groups.flatMap(g => g.articles.flatMap(a => {
              const draft = data.reviews?.[a.source];
              return draft ? [group(a.title || g.publisher, null, strong(draft.subject),
                h('p', { style: { 'white-space': 'pre-wrap' } }, draft.body),
                bar(external(a.source, g.publisher), copy(draft.subject + '\n\n' + draft.body, 'Copy draft')))] : [];
            })), 'No drafts yet.'),
            'Competitor links': () => list(targets.map(a => row(external(a.source, a.title || a.source),
              a.publisher + ' · ' + Object.keys(a.competitor_links).join(', '))),
              'No links to tracked competitor domains on this page of publishers.'),
            'Review queue': () => list(data.queue.pages.map(a => row(external(a.source), text(a.state))),
              'No eligible pages are due.'),
          })];
      }
      case 'signals':
        return tabs({
          Opportunities: () => list(data.opportunities.map(o => group(o.title, o.topic + ' · ' + day(o.detected_at),
            h('p', {}, o.summary), o.sources.map(s => row(external(s.url || s, s.title || s.url || String(s)))))),
            'No saved opportunities. Your research worker’s findings will appear here.'),
          Topics: () => list(data.topics.map(t => row(strong(t.topic), 'Next scheduled check · ' + day(t.next_run_at))),
            'No research topics are scheduled for this profile.'),
          ...(data.monitoring?.length ? { Monitoring: () => data.monitoring.map(r =>
            row(strong(r.site), day(r.created_at) + ' · ' + (r.actions[0] || 'Report ready'),
              h('a', { href: '/monitoring', onclick: () => remember(r.site) }, 'View report'))) } : {}),
        });
      case 'ad-drafts':
        if (draftId) {
          const back = h('a', { href: '/ad-drafts' }, '← All ad drafts');
          const draft = data.drafts.find(d => d.draft_id === draftId);
          if (!draft) return [back, note('This draft is unavailable.')];
          const headline = draft.headline || draft.draft_id;
          if (main.isConnected) document.title = headline + ' · Ad draft';
          return [back, h('h2', {}, headline), h('p', {}, draft.hook),
            note('Platforms · ' + draft.platforms.join(', ')),
            note('Approved platforms · ' + (draft.approved_platforms.join(', ') || 'None')),
            ...Object.entries(draft.links).map(([name, link]) => row(strong(name), external(link))),
            copy(draft.draft_id, 'Copy draft ID')];
        }
        if (!data.drafts.length && !data.proposals?.length) return [note('No saved drafts. ', h('a', { href: '/campaigns' }, 'Open Campaigns'), ' to review ads.')];
        return [...(data.proposals || []).map(c => row(h('a', { href: '/campaigns/' + c.board_id }, c.name),
          c.brand, text(c.status))), ...data.drafts.map(d =>
            h('a', { class: 'ws-row ws-draft', href: '/ad-drafts?draft=' + encodeURIComponent(d.draft_id) },
              h('div', {}, strong(d.headline || d.draft_id)), d.platforms.join(', '), icon('next'))),
          data.drafts.length === 50 && note('Showing the latest 50 drafts across all websites.')];
      case 'performance':
        return liveAccounts();
      case 'websites':
        top.append(button('Add website', () => setup(), true));
        return [top, ...list(sites.map(s => row(strong(s.site), null,
          s.brand && h('a', { href: '/monitoring', onclick: () => remember(s.site) }, 'Monitoring'),
          s.approach && h('a', { href: '/connectors#' + s.approach },
            s.approach === 'telos' ? 'Telos connectors' : 'Open source connectors'),
          button(s.brand ? 'Edit' : 'Finish setup', () => setup(s)))), 'Add your website and topics to start research.')];
    }
  }

  async function load() {
    const id = ++generation;
    notice.textContent = 'Loading…';
    try {
      if (global) controls.replaceChildren();
      if (!global) {
        const result = await request('websites');
        if (generation !== id) return;
        sites = result.sites;
        let recent;
        try { recent = sessionStorage.getItem('distribution-factory.site'); } catch { /* Private tab. */ }
        profile = sites.find(s => s.site === (profile?.site || performanceQuery.get('site') || recent)) || sites.find(s => s.brand) || sites[0];
        controls.replaceChildren();
        if (key !== 'websites') {
          const picker = select('Website', sites.map(s => [s.site, s.site]), profile?.site, value => {
            remember(value);
            if (campaignId) {
              const params = new URLSearchParams(location.search);
              for (const name of ['campaign', 'platform', 'account']) params.delete(name);
              params.set('site', value);
              location.assign('/performance?' + params);
              return;
            }
            series = '';
            profile = sites.find(s => s.site === value);
            offset = 0;
            content.replaceChildren();
            load();
          });
          if (sites.length) controls.append(picker);
          if (!profile?.brand && key !== 'performance') {
            notice.textContent = '';
            content.replaceChildren(note('Save your website, brand and topics to open this report.'),
              button('Set up website', () => setup(profile), true));
            return;
          }
        }
      }
      const query = new URLSearchParams({ site: profile?.site || '', origin, offset, series });
      if (draftId) query.set('draft', draftId);
      const data = ['performance', 'websites'].includes(key) ? {} : await request(key + '?' + query);
      if (generation !== id) return;
      const parts = report(data);
      if (key === 'monitoring' && ['queued', 'running'].includes(data.status)) {
        const refresh = () => {
          if (generation !== id || !main.isConnected) return;
          if (dialog.open || document.hidden) setTimeout(refresh, 5000);
          else load();
        };
        setTimeout(refresh, 5000);
      }
      // Keep the report actions beside the website picker.
      if (parts[0].classList.contains('ws-bar')) controls.append(parts.shift());
      notice.textContent = '';
      content.replaceChildren(...parts.flat().filter(Boolean));
    } catch (err) {
      if (generation !== id) return;
      notice.textContent = err.message;
      content.replaceChildren(button('Try again', load));
    }
  }
  if (key === 'wallet') {
    const updateWallet = () => {
      if (!main.isConnected) window.removeEventListener('focus', updateWallet);
      else if (!dialog.open) load();
    };
    window.addEventListener('focus', updateWallet);
  }
  await load();
}
