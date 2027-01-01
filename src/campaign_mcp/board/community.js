import { h, icon } from './dom.js';

const bar = (...items) => h('div', { class: 'ws-bar' }, ...items);
const note = text => h('p', { class: 'ws-note' }, text);
const button = (label, onclick, primary = false) =>
  h('button', { type: 'button', onclick, class: primary ? 'ws-primary' : '' }, label);
const link = (href, label) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, label);
function select(name, options) {
  return h('select', { 'aria-label': name }, options.map(([value, label]) => h('option', { value }, label)));
}

async function request(data) {
  const response = await fetch('/api/community', data && {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  });
  if (!response.headers.get('content-type')?.includes('application/json')) throw Error('Could not load the queue.');
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'Try again.');
  return result;
}

export function mountCommunity() {
  const status = h('p', { role: 'status', class: 'ws-notice' }, 'Loading questions…');
  const main = h('main', { class: 'workspace community' }, status);
  const content = h('div', { class: 'ws-content' });
  const client = select('Local client', [['', 'Choose AI client'], ['codex', 'Codex'], ['claude', 'Claude Code']]);
  const index = select('Quora search', [['client', 'Quora · local client'], ['perplexity', 'Quora · Perplexity (paid)']]);
  const focus = h('input', { type: 'checkbox' });
  const matchesOnly = h('input', { type: 'checkbox' });
  const affiliated = h('input', { type: 'checkbox' });
  const goal = h('input', { type: 'checkbox', disabled: true });
  const mode = select('Discovery mode', [['both', 'Reddit and Quora'], ['reddit', 'Reddit only']]);
  const engines = { client: 'Web search via client', reddit_api: 'Reddit Data API',
    parallel: 'Parallel', exa: 'Exa', combined: 'Parallel + Exa' };
  const provider = select('Reddit source', Object.entries(engines));
  const access = select('Search access', [['public', 'Public search · rate limited'], ['api', 'API keys · uses credits']]);
  const searchNote = note('Search providers receive public queries and audience context. Commercial use requires Reddit approval. The local client checks threads and community rules.');
  function updateSource() {
    access.hidden = searchNote.hidden = !['parallel', 'exa', 'combined'].includes(provider.value);
    if (access.hidden) access.value = 'public';
    updateWatch();
  }
  provider.onchange = updateSource;
  access.onchange = updateWatch;
  const number = (label, value, min, max) => h('input', { type: 'number', value, min, max, required: true, 'aria-label': label });
  const age = number('Maximum age in days', 30, 1, 90);
  const comments = number('Maximum comments', 50, 0, 100000);
  comments.required = false;
  comments.placeholder = 'Any';
  const threshold = number('Qualification score', 80, 0, 100);
  const perGroup = number('Per subreddit', 1, 1, 10);
  const groups = number('Subreddit limit', 100, 1, 200);
  const includeComments = h('input', { type: 'checkbox', checked: true });
  const competitors = h('input', { type: 'checkbox', checked: true });
  const adjacent = h('input', { type: 'checkbox', checked: true });
  const createDrafts = h('input', { type: 'checkbox', checked: true });
  const cadence = number('Check every hours', 6, 1, 24);
  const approval = h('input', { type: 'checkbox' });
  const startWatch = button('Start monitoring', () => load('monitor'));
  const objectives = { demand: 'Demand capture', expert: 'Expert participation',
    reputation: 'Reputation management', visibility: 'Search visibility' };
  const lanes = Object.entries(objectives).map(([value, name]) =>
    h('label', {}, h('input', { type: 'checkbox', value }), ' ' + name));
  const requireSeller = h('input', { type: 'checkbox' });
  const workflows = h('fieldset', {}, h('legend', {}, 'Reddit workflows'),
    bar(...lanes), h('label', {}, requireSeller, ' Only match demand where seller replies are permitted'),
    note('Demand capture ranks buyer needs and product fit. Private drafts show reply restrictions separately. Search visibility can include older open questions. Leave all workflows clear for standard discovery.'));
  const selectedWorkflows = () => workflows.hidden ? [] : lanes.filter(l => l.firstChild.checked).map(l => l.firstChild.value);
  const watchControls = h('div', {}, h('strong', {}, 'Monitor eligible subreddits'),
    note('Check once to test without scheduling. With no workflows selected, Parallel screens communities first. Selected workflows check rules per discussion. Uses public search and local plan limits while DF or its worker is running.'),
    bar(button('Check once', () => load('screen')), h('label', {}, 'Check every ', cadence, ' hours'), startWatch),
    h('label', {}, approval, ' I have Reddit’s written approval for commercial monitoring.'));
  const watchRow = h('div', { hidden: true });
  let watchEnabled = false;
  function updateWatch() {
    workflows.hidden = provider.value !== 'parallel' || access.value !== 'public';
    watchControls.hidden = watchEnabled || workflows.hidden;
  }
  function showWatch(watch) {
    watchEnabled = !!watch?.enabled;
    watchRow.hidden = !watchEnabled;
    watchRow.replaceChildren();
    updateWatch();
    if (!watchEnabled) return;
    const next = watch.next ? new Date(watch.next * 1000).toLocaleString() : 'Queued';
    watchRow.append(bar(h('strong', {}, 'Reddit monitor · every ' + watch.interval_hours + 'h'),
      button('Refresh results', () => load('list')), button('Pause monitoring', () => load('pause_monitor'))),
      note((watch.auto_draft ? 'Drafts' : 'Shortlist') + ' · ' + (watch.stage || 'Next check ' + next)),
      ...(watch.outcome ? [note(watch.outcome)] : []));
  }
  updateSource();
  const options = h('details', { hidden: true }, h('summary', {}, 'Reddit discovery settings'),
    bar(provider, access, h('label', {}, createDrafts, ' Draft qualified answers')), searchNote,
    bar(h('label', {}, 'Days ', age), h('label', {}, 'Max comments ', comments),
      h('label', {}, 'Minimum score ', threshold), h('label', {}, 'Per subreddit ', perGroup),
      h('label', {}, 'Subreddit limit ', groups)),
    bar(h('label', {}, includeComments, ' Read comments'), h('label', {}, competitors, ' Competitors'),
      h('label', {}, adjacent, ' Related needs')),
    workflows, watchControls,
    note('Leave max comments empty for any size thread. Reddit Data API requires approved read access in Connectors. The selected client receives public questions, replies and rules for analysis. No publishing.'));
  const distinct = h('input', { type: 'checkbox', checked: true, disabled: true });
  const target = h('input', { type: 'number', value: 5, min: 1, max: 10, disabled: true, 'aria-label': 'Qualified drafts' });
  const rounds = h('input', { type: 'number', value: 5, min: 1, max: 8, disabled: true, 'aria-label': 'Round limit' });
  function updateGoal() {
    const reddit = mode.value === 'reddit';
    index.disabled = reddit;
    goal.disabled = reddit || !affiliated.checked;
    if (goal.disabled) goal.checked = false;
    distinct.disabled = !goal.checked;
    target.disabled = rounds.disabled = !reddit && !goal.checked;
    options.hidden = !reddit;
    automatic.textContent = reddit && !createDrafts.checked ? 'Find opportunities' : 'Find & draft';
  }
  mode.onchange = createDrafts.onchange = affiliated.onchange = goal.onchange = updateGoal;
  const facts = h('div');
  function showFacts(products) {
    facts.replaceChildren();
    if (!products.brand) return;
    facts.append(h('details', {}, h('summary', {}, products.brand + ' · ' + products.facts.length +
      ' sourced facts · ' + products.checked, icon('downSmall')),
      products.facts.map(f => h('p', {}, link(f.url, f.claim)))));
  }
  const research = button('Research product', () => run('Checking official product pages…', async () => {
    const result = await request({ action: 'research', site: site.value, client: client.value || null, topics: topics.value });
    showFacts(result.products);
    return 'Check the evidence below before using a product mention.';
  }));
  const lastRun = h('div');
  function showReport(report) {
    lastRun.replaceChildren();
    if (!report) return;
    const total = report.drafted.length;
    lastRun.append(h('details', { open: !total || !!report.errors.length }, h('summary', {},
      'Last run · ' + report.date + ' · ' + report.found + ' found · ' + total + ' drafted · ' +
      report.skipped.length + ' skipped', icon('downSmall')),
      report.target && h('strong', {}, (report.selected?.length ?? total) + '/' + report.target + ' qualified · ' + report.rounds + '/' +
        report.max_rounds + ' rounds · ' + report.duplicates + ' duplicates · ' + report.stop),
      report.distinct_communities && note('Communities with drafts · ' + (report.communities.join(', ') || 'None yet')),
      report.provider && note((engines[report.provider] || report.provider) +
        ' · ' + report.subreddits.length + ' subreddits · Qualified in ' + (report.communities.join(', ') || 'none')),
      report.workflow_counts && note(Object.entries(report.workflow_counts).map(([k,v]) => objectives[k] + ' ' + v).join(' · ') +
        ' · ' + report.recommendations + ' recommendations drafted'),
      report.reply_permissions && note('Reply permissions · ' + Object.entries(report.reply_permissions).map(([k,v]) => k + ' ' + v).join(' · ')),
      report.monitor && h('details', { open: !report.eligible.length }, h('summary', {}, report.eligible.length + ' eligible communities from ' +
        report.policies.length + ' checked'), report.policies.map(p => h('p', {},
          link(p.source || p.url, 'r/' + p.subreddit), ' · ' + p.decision + ' · ' + p.evidence))),
      report.source_counts && note(Object.entries(report.source_counts).map(([key, count]) =>
        engines[key] + ' · ' + count + ' distinct threads from ' +
        report.provider_calls.filter(call => call.provider === key && !call.error).length + ' successful searches').join(' / ')),
      report.checks?.length ? h('details', {}, h('summary', {}, 'Thread checks'),
        report.checks.map(c => h('p', {}, 'Round ' + c.round + ' · ' + c.returned + '/' + c.attempted +
          ' threads assessed. ' + c.note))) : null,
      report.verification && note('Rechecked ' + report.verification.checked + ' uncertain threads · ' +
        report.verification.confirmed + ' active before product review'),
      report.verification?.notes.map(note),
      note('Additional product facts found during review · ' + report.expanded),
      report.errors.map(note), report.searches.map(s => h('p', {},
        h('strong', {}, (report.target ? 'Round ' + s.round + ' · ' : '') + s.platform + ' · ' + s.lane + ' · ' + s.count + ' results '),
        s.error || s.limitation, note(s.queries.join(' · ')))),
      report.skipped.map(s => h('p', {}, link(s.url, s.question), ' · ' + s.reason,
        s.detail && h('span', {}, ' — ' + s.detail)))));
  }
  const automatic = button('Find & draft', () => load('run'), true);
  const topics = h('input', { placeholder: 'Topics or competitors, separated by commas', maxLength: 2000,
    'aria-label': 'Public topics', class: 'ca-topics' });
  const platform = select('Platform', [['', 'Both platforms'], ['Reddit'], ['Quora']].map(([v, l]) => [v, l || v]));
  const indexed = h('input', { type: 'checkbox', checked: true });
  const minimum = h('input', { type: 'number', min: 0, max: 100, value: 75, 'aria-label': 'Minimum score' });
  const tabs = h('div', { class: 'ws-tabs' });
  const list = h('div', { class: 'ws-list' });
  const edits = new Map();
  let site, rows = [], active = 'Open', busy = false;

  async function run(message, work) {
    if (busy) return;
    busy = site.disabled = content.inert = true;
    status.textContent = message;
    try { status.textContent = await work() || ''; }
    catch (error) { status.textContent = error.message; }
    finally { busy = site.disabled = content.inert = false; }
  }

  function entry(row) {
    const id = JSON.stringify([site.value, row.key]);
    const edit = edits.get(id) || { draft: row.draft, notes: '', style: 'Auto', permalink: '' };
    const held = row.private_review && row.reply_permission !== 'allowed';
    const permission = held ? 'Private only · ' + (row.reply_permission || 'unknown') : 'Seller reply permitted';
    const details = h('details', {}, h('summary', {},
      h('div', {}, note(row.platform + (row.posted ? ' · ' + row.posted : '') + (row.review ? ' · ' + row.review.strategy : row.requirement ? ' · Product match' : '') + (row.indexed ? ' · Index only' : '') + ' · ' + row.intent + (row.private_review ? ' · ' + permission : '')), h('strong', {}, row.question)),
      h('strong', { class: 'ca-score' }, row.score == null ? 'Unscored' : row.score + '/100'), icon('downSmall')));
    const body = h('div', { class: 'ws-body' },
      row.private_review && h('strong', {}, permission),
      row.private_review && note('Seller replies · ' + (row.seller_policy || 'unknown') + ' / AI replies · ' + (row.ai_policy || 'unknown').replaceAll('_',' ')),
      row.buyer_request && note('Buyer need · ' + row.buyer_request),
      row.destination && note('Destination · ' + row.destination),
      row.requirement && h('strong', {}, row.requirement),
      row.evidence?.map(f => link(f.url, f.claim)),
      !row.private_review && row.promotion === 'unknown' && note('Promotion rules unverified. Check before using a brand mention.'),
      h('p', {}, row.reason), note(row.discussion),
      row.sources?.length && note('Found by ' + row.sources.map(key => engines[key] || key).join(' + ')),
      row.workflow && note(row.timing + ' · ' + (row.workflow === 'demand' ? 'Disclosed recommendation' :
        row.workflow === 'reputation' ? 'Disclosed support only' : 'Advice only · omit the brand')),
      row.brand_fit && row.workflow === 'expert' && note('Potential product fit. A first-party recommendation did not qualify.'),
      row.workflow && row.rank && note('Parallel result #' + row.rank + ' for “' + row.query + '”'),
      row.rules_url && link(row.rules_url, 'Community rules'),
      row.rule_evidence && note(row.rule_evidence),
      row.score_parts && note(Object.entries(row.score_parts).map(([k,v]) => k.replaceAll('_', ' ') + ' ' + v).join(' · ')),
      row.score != null && !row.score_parts && note('Estimated fit ' + row.fit + ' · Buyer intent ' + row.buying + ' · Visibility ' + row.visibility +
        ' · Answer gap ' + row.gap + ' · Activity ' + row.activity),
      link(row.url, 'Read on ' + row.platform + ' ↗'));
    details.append(body);
    function change(action) {
      return run('Saving…', async () => {
        const result = await request({ action, site: site.value, key: row.key, revision: row.revision,
          draft: edit.draft, permalink: edit.permalink });
        rows = result.rows;
        edits.delete(id);
        render(action === 'save' ? row.key : null);
        return { save: 'Draft saved.', dismiss: 'Dismissed.', restore: 'Returned to open questions.',
          answer: 'Marked answered.' }[action];
      });
    }
    if (active !== 'Open') {
      body.append(row.answered_at ? note('Marked answered on ' + new Date(row.answered_at).toLocaleDateString()) : '',
        row.permalink ? link(row.permalink, 'View answer ↗') : '', h('p', { class: 'ca-answer' }, row.draft),
        bar(button('Restore', () => change('restore'))));
      return details;
    }

    function bind(field, name) {
      field.value = edit[name];
      field.oninput = () => { edit[name] = field.value; edits.set(id, edit); };
      return field;
    }
    const editor = bind(h('textarea', { rows: 7, maxLength: 10000, placeholder: 'Write or generate a reply',
      'aria-label': 'Answer draft' }), 'draft');
    const style = bind(select('Approach', ['Auto', 'Educational', 'Recommendation', 'Comparison'].map(s => [s, s])), 'style');
    if (row.workflow) {
      style.disabled = true;
      style.title = 'This reply follows the selected Reddit workflow.';
    }
    const notes = bind(h('textarea', { rows: 2, maxLength: 4000, 'aria-label': 'Draft notes',
      placeholder: 'Verified details, your affiliation, voice and community rules' }), 'notes');
    const permalink = bind(h('input', { type: 'url', placeholder: 'Direct link to your reply (optional)',
      'aria-label': 'Reply link', class: 'ca-topics' }), 'permalink');
    const explanation = h('div');
    function explain(result) {
      if (!result) return;
      explanation.replaceChildren(note(result.strategy + ' · ' + result.rationale),
        result.sources.map(f => h('p', {}, link(f.url, f.claim))));
    }
    explain(edit.review || row.review);
    const generate = button(edit.draft ? 'Regenerate' : 'Draft reply', () => {
      if (edit.draft && !confirm('Replace the current draft?')) return;
      run('Writing a reply…', async () => {
        const result = await request({ action: 'draft', site: site.value, client: client.value || null,
          key: row.key, revision: row.revision, notes: notes.value, style: style.value, affiliated: affiliated.checked });
        edit.review = result;
        explain(result);
        editor.value = result.draft;
        editor.oninput();
        generate.textContent = 'Regenerate';
        return 'Review the draft and save it before reloading.';
      });
    });
    async function copy() {
      if (!editor.value.trim()) return editor.focus();
      try {
        const copied = navigator.clipboard.writeText(editor.value);
        window.open(row.url, '_blank', 'noopener,noreferrer');
        await copied;
        status.textContent = 'Copied. Post on the source site, then mark answered here.';
      } catch {
        editor.select();
        status.textContent = 'Clipboard unavailable. Copy the selected text manually.';
      }
    }
    body.append(note(held ? 'Private review only. Do not post this draft.' : 'Check the discussion and rules before replying. Disclose any affiliation.'),
      notes, bar(style, generate), explanation, editor,
      bar(button('Save draft', () => change('save')), !held && button('Copy & open ↗', copy, true),
        button('Dismiss', () => change('dismiss'))),
      ...(held ? [] : [bar(permalink, button('Mark answered', () => change('answer')))]));
    return details;
  }

  function render(expand) {
    const matches = rows.filter(r => (!matchesOnly.checked || r.requirement) && (!platform.value || r.platform === platform.value));
    const eligible = state => matches.filter(r => r.status === state &&
      (state !== 'Open' || matchesOnly.checked || r.score == null || (r.indexed && indexed.checked) || r.score >= Number(minimum.value) || r.draft));
    minimum.disabled = indexed.disabled = active !== 'Open' || matchesOnly.checked;
    tabs.replaceChildren(...['Open', 'Answered', 'Dismissed'].map(state => {
      const tab = button(state + ' (' + eligible(state).length + ')', () => { active = state; render(); });
      tab.setAttribute('aria-pressed', String(active === state));
      return tab;
    }));
    const visible = eligible(active);
    list.replaceChildren(...visible.map(row => {
      const item = entry(row);
      item.open = row.key === expand;
      return item;
    }));
    if (!visible.length) list.append(note(!rows.length ? 'Find public questions or add one by link.'
      : 'No questions match this view. Try another platform, tab or minimum score.'));
  }

  const url = h('input', { type: 'url', placeholder: 'Reddit or Quora URL', 'aria-label': 'Question URL', maxLength: 600 });
  const question = h('input', { placeholder: 'Question title', 'aria-label': 'Question title', maxLength: 1000 });
  const manual = h('details', {}, h('summary', {}, 'Add a question by link', icon('downSmall')),
    bar(url, question, button('Add question', () => load('add'))));

  function load(action) {
    const starting = action === 'monitor';
    const once = action === 'screen';
    if (once) action = 'run';
    const reddit = mode.value === 'reddit' && ['run','search','monitor'].includes(action);
    const drafting = (starting || action === 'run') && createDrafts.checked;
    if (reddit && !starting) action = 'run';
    return run(action === 'search' ? 'Searching Reddit and Quora…' : 'Loading…', async () => {
      if (starting && (!cadence.reportValidity() || !approval.checked)) throw Error('Choose an interval and confirm the written approval.');
      if (reddit && drafting && !affiliated.checked && (starting || !selectedWorkflows().length || selectedWorkflows().some(k => ['demand','reputation'].includes(k)))) throw Error('Confirm affiliation or turn off drafting in Reddit discovery settings.');
      if (reddit && [target, rounds, age, comments, threshold, perGroup, groups].some(el => !el.checkValidity())) {
        options.open = true;
        throw Error('Check the Reddit discovery settings and target limits.');
      }
      if (action === 'run' && goal.checked && (!target.reportValidity() || !rounds.reportValidity() ||
          !target.value || !rounds.value)) throw Error('Choose 1–10 drafts and 1–8 rounds.');
      let result = await request({ site: site.value, action,
        ...(starting && { commercial_approval: approval.checked, interval_hours: Number(cadence.value) }),
        ...((starting || action === 'run') && { client: client.value || null, affiliated: affiliated.checked, quora_index: index.value,
          ...(reddit && { platform: 'reddit', max_rounds: Number(rounds.value), topics: action === 'run' && drafting ? '' : topics.value,
            discovery: { provider: provider.value, eligible_first: (starting || once) && !selectedWorkflows().length, workflows: selectedWorkflows(), require_seller_permission: selectedWorkflows().includes('demand') && requireSeller.checked, search_access: access.value, max_subreddits: Number(groups.value), analyze_comments: includeComments.checked,
              include_competitor_queries: competitors.checked, include_adjacent_needs: adjacent.checked },
            filters: { max_age_days: Number(age.value), max_comments: comments.value === '' ? null : Number(comments.value) },
            output: { target_opportunities: Number(target.value), minimum_score: Number(threshold.value),
              max_per_subreddit: Number(perGroup.value), auto_draft: drafting } }),
          ...(goal.checked && { target: Number(target.value), max_rounds: Number(rounds.value),
            distinct_communities: distinct.checked }) }),
        ...(action === 'search' && { product_focus: focus.checked, quora_index: index.value, topics: topics.value, client: client.value || null }),
        ...(action === 'add' && { url: url.value, question: question.value }) });
      if (starting || action === 'pause_monitor') {
        showWatch(result.watch);
        approval.checked = false;
        return starting ? 'Recurring checks are on. Refresh results to see progress.' : 'Monitoring paused. Saved drafts remain available.';
      }
      let elapsed = 0;
      while (result.running) {
        status.textContent = result.stage + '… ' + Math.floor(elapsed) + 's. You can return to this page later.';
        await new Promise(resolve => setTimeout(resolve, 1500));
        elapsed += 1.5;
        result = await request({ action: 'check', site: site.value });
      }
      showWatch(result.watch);
      showReport(result.report);
      rows = result.rows;
      showFacts(result.products);
      matchesOnly.checked = action === 'search' && focus.checked;
      active = 'Open';
      platform.value = reddit ? 'Reddit' : '';
      if (reddit) minimum.value = threshold.value;
      render();
      if (action === 'run' && result.report?.reply_permissions) return result.report.selected.length + '/' + result.report.target +
        ' matched · ' + result.report.reply_permissions.allowed + ' seller replies permitted. Nothing posted.';
      if (action === 'run' && result.report?.target) return (result.report.selected?.length ?? result.report.drafted.length) + '/' +
        result.report.target + ' qualified · ' + result.report.stop + '. Nothing posted.';
      if (action === 'run') return result.report?.drafted.length + ' drafts saved for review. Nothing posted.';
      if (action === 'add') {
        if (!result.added) return 'Already saved. Check the score filter, Answered or Dismissed.';
        url.value = question.value = '';
        manual.open = false;
        return 'Question added.';
      }
      if (action === 'search') return result.added + ' new questions saved before score filtering. ' +
        'Reddit · ' + result.coverage.Reddit + ' / Quora · ' + result.coverage.Quora + ' (index only).';
    });
  }

  matchesOnly.onchange = indexed.onchange = platform.onchange = minimum.onchange = () => render();
  request().then(({ profiles }) => {
    site = select('Website', [...profiles.map(p => [p.site, p.site]), ['', 'Custom topics']]);
    site.onchange = () => {
      url.value = question.value = '';
      rows = [];
      focus.checked = false;
      showReport(null);
      approval.checked = false;
      showWatch(null);
      automatic.disabled = focus.disabled = research.disabled = affiliated.disabled = !site.value;
      affiliated.checked = false;
      updateGoal();
      showFacts({});
      render();
      topics.value = (profiles.find(p => p.site === site.value)?.topics || []).join(', ').slice(0, 2000);
      load('list');
    };
    content.append(bar(client, mode, index, h('label', {}, affiliated, ' I work at this company'), automatic), options,
      bar(h('label', {}, goal, ' Target recommendations'), h('label', {}, 'Qualified drafts ', target),
        h('label', {}, 'Round limit ', rounds), h('label', {}, distinct, ' One draft per community')),
      note('Reddit only uses the target and limits above. It runs up to six searches per round and reviews up to 30 threads. In combined mode, one draft per community counts each subreddit separately and Quora once.'),
      note('Find & draft starts from the selected website. It uses several searches, checks service areas and deadlines, researches missing facts and saves up to 10 new drafts. This can take several minutes.'),
      watchRow, lastRun, bar(topics, button('Find questions', () => load('search'))),
      note('Search and research share public topics and the website with your client. Product searches also share today’s sourced facts. Optional Perplexity sends search terms to its paid API (up to three requests for a general run or one per targeted round). Drafts share the question, summary, notes and relevant product facts.'),
      bar(research, h('label', {}, focus, ' Search for product recommendations')),
      facts, note('Auto uses official sources researched today and your confirmed affiliation for brand mentions. Otherwise it writes an educational answer. Posting is manual.'),
      manual, bar(platform, h('label', {}, matchesOnly, ' Product matches only'), h('label', {}, 'Minimum score ', minimum), h('label', {}, indexed, ' Include indexed questions below minimum')), tabs, list);
    main.prepend(h('header', { class: 'ws-top' }, h('h1', {}, 'Community Answers'), site));
    main.append(content);
    site.onchange();
  }).catch(error => { status.textContent = error.message; });
  return main;
}
