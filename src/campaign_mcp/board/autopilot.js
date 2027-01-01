import { h, icon } from './dom.js';
import { copy, dialogForm, field, button, note, strong, bar, row, group, stats, external, select } from './workspace.js';

const modes = { advisory: 'Advisory', supervised: 'Supervised', autonomous: 'Autonomous' };
const stamp = value => new Date(value).toLocaleString(undefined, {
  timeZone: 'America/Toronto', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
const check = (name, text, checked = false) => h('label', { class: 'ws-check' },
  h('input', { name, type: 'checkbox', checked }), text);
const grid = (...content) => h('div', { class: 'ws-options' }, ...content);

const labels = {
  build_required: 'Needs site preview', review: 'Awaiting review', ready: 'Queued for launch', approved: 'Copy approved',
  changes: 'Changes requested', reject: 'Rejected', handoff: 'Handed off', superseded: 'Superseded',
  launching: 'Launching', uncertain: 'Check delivery', active: 'Active', pausing: 'Pausing',
  submitting: 'Submitting', submitted: 'Action submitted', created_paused: 'Created paused',
  check_submission: 'Check submission', checked: 'Submission checked', paused: 'Paused', resuming: 'Resuming', ended: 'Ended',
};
export const reviewStatus = (status, pageStatus) =>
  status === 'review' && pageStatus === 'build_required' ? pageStatus : status;
export const statusLabel = status => labels[status] || status;

function actions(data, request, dialog, onSaved) {
  const form = dialogForm(dialog, onSaved);
  const send = async (action, more = {}) => (await request('/workspace/autopilot', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ site: data.site, action, version: data.version, confirmation: action, ...more })
  })).message;
  return { form, send, request };
}

function settings(data, { form, send }, load) {
  if (data.unavailable) return [note('Open your local Distribution Factory board to use Autopilot.')];
  const { site, settings: cfg, budget, enabled, channels: platforms } = data;
  const execution = data.execution_status || { preference: cfg ? 'local' : 'auto', mode: 'local' };
  const triggers = { heartbeat: 'Agent heartbeat', scheduled: 'Agent schedule', local: 'Local worker', manual: 'Manual', off: 'Off' };
  const money = value => cfg.currency + ' ' + Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const grant = data.authority || {};
  const unresolved = data.posts?.find(p => ['pending', 'uncertain'].includes(p.status));
  function setup() {
    const s = cfg || {};
    const amount = (label, name, value, step = 0.01) => {
      const el = field(label, name, value, { type: 'number' });
      Object.assign(el.lastChild, { step, min: 0 });
      return el;
    };
    const optional = (title, key) => field(title, key, s[key], { optional: true, max: 1500 });
    const guards = [
      check('optimize', 'Allow automatic pauses for spending limits or poor verified returns', s.optimize),
      check('reallocate', 'Use unallocated funds to repeat validated winners at the same or lower cost', s.reallocate)];
    const mode = field('Mode', 'mode', s.mode || 'supervised', { options: Object.entries(modes) });
    const live = h('fieldset', {},
      h('legend', {}, 'Standing permissions'),
      note('Saving allows these actions without further review. Choose Codex or Claude Code. Stop scheduling to revoke access.'),
      check('launch', 'Launch Google Search ads within these limits, including validated repeats if selected above', grant.launch),
      note('Select only Google, provide all Google fields and use an existing live page. Verified tracking is required.'),
      check('publish', 'Publish WordPress articles on ' + site + ' without review', !!grant.posts_daily),
      grid(amount('Posts per day', 'posts_daily', grant.posts_daily || 0, 1),
        amount('WordPress category ID', 'category', grant.category || 0, 1)),
      field('Article topic', 'topic', grant.topic || '', { optional: true, max: 250 }),
      note('Configure DF_WP_SITE, DF_WP_USER and DF_WP_APP_PASSWORD in the local worker. Never paste credentials here.'));
    const showPermissions = () => {
      live.hidden = live.disabled = mode.lastChild.value !== 'autonomous';
    };
    mode.lastChild.addEventListener('change', showPermissions);
    showPermissions();
    form('Autopilot for ' + site, [
      field('Business objective', 'objective', s.objective, { max: 500 }),
      grid(mode,
        field('Model', 'client', s.client || 'chat', { options: [['chat','Current chat only'], ['codex','Codex'], ['claude','Claude Code']] })),
      field('Run reviews', 'execution', execution.preference, { options: [
        ['auto', 'Automatic · prefer agent'], ['local', 'Local worker'], ['manual', 'Manual only']] }),
      note('Automatic uses an agent heartbeat, then a recurring task, with local fallback after 45 minutes offline. With Current chat, a connected agent can prepare private drafts during check-ins. Manual waits for Run now.'),
      note('A signed-in client uses your plan for scheduled drafts and reviews. It receives public profile details, research, targets, feedback and campaign results.'),
      check('web', 'Use the selected client to search the web for public leads', s.web),
      grid(strong('Channels'), Object.entries(platforms).map(([key, name]) => check(key, name, (s.channels || ['google']).includes(key)))),
      grid(field('Currency code', 'currency', s.currency, { max: 3 }),
        amount('Target ROAS (×)', 'target_roas', s.target_roas),
        amount('Monthly limit', 'monthly', s.monthly), amount('Daily limit', 'daily', s.daily),
        amount('Per campaign', 'campaign', s.campaign), amount('Experiments (%)', 'experiment_percent', s.experiment_percent ?? 20, 1),
        amount('Reserve (%)', 'reserve_percent', s.reserve_percent ?? 10, 1)),
      note('Limits cover Autopilot launches for this website only. Each seven-day test reserves its entire cost against each overlapping day. Enter zero for drafts only.'),
      guards,
      grid(optional('Google customer ID', 'account'), optional('Country code', 'country'), optional('Purchase action ID', 'purchase_action')),
      optional('Published landing page URL', 'destination'),
      optional('Signup URL for a new page', 'signup_url'),
      check('test_confirmed', 'The ads are not EU political ads.', s.test_confirmed),
      live,
      note('Leave launch fields blank for planning. New landing pages require separate approval.'),
    ], async v => {
      const settings = { objective: v.objective, client: v.client, mode: v.mode,
        currency: v.currency.toUpperCase(), country: v.country.toUpperCase(), account: v.account.replaceAll('-', ''),
        destination: v.destination, signup_url: v.signup_url || "", purchase_action: v.purchase_action, channels: Object.keys(platforms).filter(k => v[k]),
        review: !v.launch, web: !!v.web, optimize: !!v.optimize, reallocate: !!v.reallocate, test_confirmed: !!v.test_confirmed,
        monthly: v.monthly, daily: v.daily, campaign: v.campaign, target_roas: v.target_roas,
        experiment_percent: Number(v.experiment_percent), reserve_percent: Number(v.reserve_percent) };
      if (!settings.channels.length) throw Error('Select at least one channel.');
      if (v.publish && !(Number(v.posts_daily) > 0)) throw Error('Choose a positive daily post limit.');
      const standing = { launch: !!v.launch, posts_daily: v.publish ? Number(v.posts_daily) : 0,
        category: v.publish ? Number(v.category) : 0, topic: v.publish ? v.topic : '' };
      return send('configure', { settings, execution: v.execution, standing });
    }, enabled ? 'Save settings' : 'Enable Autopilot');
  }

  if (!cfg) return [ h('section', { class: 'ap-panel' },
    h('div', { class: 'wallet-label' }, icon('pulse'), 'Autopilot is off'),
    bar(button('Set up Autopilot', setup, true)))];

  const toggle = (action, title, detail) => button(title, () => form(title, [note(detail)], () => send(action), title));
  const controls = bar(enabled && toggle('disable', 'Stop scheduling',
    'This stops research and optimization. Active ads keep running until paused or their end date.'),
    enabled && !data.running && toggle('run', 'Run now', 'Queue one review with your current settings.'),
    unresolved && toggle('resolve_post', 'I checked WordPress',
      'Look for “' + unresolved.title + '” in WordPress first. This clears the paused submission without sending it again.'),
    enabled && execution.preference === 'auto' && execution.mode === 'local' &&
      copy('Call marketing_check_in for ' + site + ' with your available heartbeat and recurring task capabilities. Follow its registration instructions.', 'Copy agent setup'),
    !data.running && button(enabled ? 'Settings' : 'Resume setup', setup, true));
  const summary = h('section', { class: 'ap-panel' },
    h('div', { class: 'wallet-label' }, icon('pulse'), (enabled ? (modes[cfg.mode] || 'Supervised') : 'Off') + ' · ' +
      (grant.launch ? 'Automatic launches' : 'Launch review on')),
    grant.launch && row(strong('Google Search'), cfg.account + ' · ' + cfg.country +
      (cfg.reallocate ? ' · Validated repeats enabled' : ' · Experiments only')),
    grant.posts_daily > 0 && row(strong('WordPress'), unresolved ? 'Paused · Check submission' :
      grant.posts_daily + ' per day · Category ' + grant.category + ' · ' + grant.topic),
    row(strong('Objective'), cfg.objective),
    row(strong('Execution'), triggers[execution.mode] + (execution.mode === 'heartbeat' || execution.mode === 'scheduled'
      ? ' · ' + execution.host + ' · Last check-in ' + stamp(execution.last_seen) + ' Toronto'
      : execution.preference === 'auto' && enabled ? ' · Waiting for agent check-in' : '')),
    row(strong('Schedule'), (data.running ? 'Review in progress' : data.next_run_at ? 'Next check ' + stamp(data.next_run_at) + ' Toronto' : enabled ? 'On request' : 'Scheduling stopped') +
      (execution.mode === 'local' ? ' · ' + data.worker : '') + ' · ' + cfg.client),
    stats({ 'Monthly limit': money(cfg.monthly), 'Committed': money(budget.committed),
      'Reported spend': budget.awaiting_reports ? 'Incomplete' : money(budget.reported_spend), 'Available for one test': money(budget.available) }),
    h('progress', { max: Number(cfg.monthly) || 1, value: Number(budget.committed), 'aria-label': 'Monthly commitments' }),
    row(strong('Today'), money(budget.daily_committed) + ' reserved of ' + money(cfg.daily) + ' · ' +
      cfg.experiment_percent + '% experiments · ' + cfg.reserve_percent + '% reserve · Target ' + cfg.target_roas + '× ROAS'));
  return [summary, controls,
    data.history.length > 0 && group('Automation history', '', data.history.map(e =>
      row(e.campaign ? h('a', { href: '/campaigns/' + e.campaign }, e.action.replaceAll('_', ' ')) :
        strong(e.action.replaceAll('_', ' ')), e.reason, note(stamp(e.at)))))];
}

function landingEditor(c, send, saved, editing) {
  const error = h('p', { role: 'alert' });
  const input = (name, label, maxLength = 500) => h('textarea', {
    name, 'aria-label': label, rows: 1, required: true, maxLength, spellcheck: true,
  }, c[name]);
  const fields = [input('page_title', 'Landing page headline'), input('page_body', 'Landing page body'),
    input('cta', 'Button text', 60)];
  const save = h('button', { type: 'submit', class: 'ws-primary' }, 'Save changes');
  const cancel = button('Cancel', () => { editor.reset(); update(); });
  const controls = bar(save, cancel);
  function update() {
    error.textContent = '';
    const dirty = fields.some(f => f.value !== f.defaultValue);
    controls.hidden = !dirty;
    editing(dirty);
    fields.forEach(f => f.setCustomValidity(f.value.trim() ? '' : 'Enter some text.'));
  }
  const editor = h('form', { class: 'landing-copy', 'aria-label': 'Landing page copy', oninput: update,
    onsubmit: async e => {
      e.preventDefault();
      if (controls.hidden || save.disabled) return;
      const landing = Object.fromEntries(new FormData(editor));
      for (const el of editor.elements) el.disabled = true;
      try {
        await send('edit_landing', { campaign_id: c.id, landing });
        fields.forEach(f => { f.defaultValue = f.value = f.value.trim(); });
        update();
        await saved('Landing page saved.');
      } catch (err) { error.textContent = err.message; }
      finally { for (const el of editor.elements) el.disabled = false; }
    }
  }, fields, error, controls);
  controls.hidden = true;
  return editor;
}

function adPreview(data, review, { form, send, request }, placements, drawItem) {
  const c = data.campaign;
  const items = data.board.items;
  const preview = h('div', { class: 'review-ad' });
  const show = item => {
    const spec = placements.get(item.placement);
    const kind = spec.media.type;
    const video = kind === 'video';
    const search = spec.template === 'search_result';
    const attached = item.media_ids.length > 0;
    const change = id => send('edit_' + kind, { campaign_id: c.id, [kind + '_id']: id });
    const upload = button((attached ? 'Replace ' : 'Add ') + kind, () => {
      form(upload.textContent, [
        h('label', {}, video ? 'MP4, MOV or WebM' : 'PNG or JPEG', h('input', { name: 'file', type: 'file',
          accept: video ? 'video/mp4,video/quicktime,video/webm' : 'image/png,image/jpeg', required: true }))
      ], async ({ file }) => {
        const limit = video ? 200 : 8;
        if (file.size > limit * 1024 * 1024) throw Error('Choose a file up to ' + limit + ' MiB.');
        const media = await request('/media', { method: 'POST', body: file });
        if (media.type !== kind) throw Error('Choose a valid ' + kind + ' file.');
        return change(media.media_id);
      }, 'Save ' + kind);
    });
    const remove = button('Remove ' + kind, () => form('Remove ' + kind,
      [note('Remove the ' + kind + ' from this draft?')], () => change(null), 'Remove'));
    const placement = items.length > 1 && select('Placement', items.map(i => [i.id,
      placements.get(i.placement).platform + ' feed']), item.id,
      id => show(items.find(i => i.id === id)));
    preview.replaceChildren(...[placement,
      video && !attached ? h('p', {}, item.text.primary_text) : drawItem(data, item),
      search ? note('Google may show a different mix of headlines and descriptions.') :
        !attached ? note('This placement needs ' + (video ? 'a video.' : 'an image.')) : null,
      review && kind !== 'none' && bar(upload, attached && remove)
    ].filter(Boolean));
  };
  show(items[0]);
  return preview;
}

function chooseAction(data, { form, send, request }) {
  const { campaign: c, workflow: { name } } = data;
  const prompt = 'Prepare one ' + name + ' account change for campaign ' + c.id + ' on ' + data.site +
    ' using its reviewed assets and budget. Include one account ID and the exact tagged URL ' +
    (c.url || '(publish and configure the destination first)') +
    ' as top-level arguments. Use the provider’s account_id, ad_account_id, advertiser_id or account ' +
    'and destination_url, landing_page_url, website_url or url fields. Use prepare_' + c.platform + '_ads_action and attach its draft ID ' +
    'and revision with prepare_campaign_ad for my review. Do not approve or execute anything.';
  const choices = h('div', {}, note('Loading Ad drafts…'));
  let pending = [];
  form('Choose a saved ' + name + ' action', [
    choices, note('Need a new action? Give this prompt to your assistant.'), copy(prompt, 'Copy prompt')
  ], ({ draft_id }) => {
    const draft = pending.find(d => d.draft_id === draft_id);
    if (!draft) throw Error('Choose a saved action first.');
    return send('prepare', { campaign_id: c.id, inputs: { draft_id, revision: draft.revision } });
  }, 'Attach for review');
  request('/workspace/ad-drafts').then(({ drafts }) => {
    pending = drafts.filter(d => d.pending_action && d.platforms.includes(c.platform));
    choices.replaceChildren(pending.length ? field('Ad drafts', 'draft_id', '', { options: [
      ['', 'Choose an action'], ...pending.map(d => [d.draft_id,
        [d.pending_action, d.hook, d.draft_id.slice(0, 8)].filter(Boolean).join(' · ')])
    ] }) : note('No unapproved ' + name + ' actions in recent drafts.'));
  }).catch(err => choices.replaceChildren(note(err.message)));
}

function providerControls(data, actions, canSubmit) {
  const { form, send } = actions;
  const { campaign: c, workflow: { kind, name, proposal, stale } } = data;
  const action = kind === 'action';
  const reddit = kind === 'copy';
  const prepare = action ? button(proposal ? 'Change action' : 'Use saved action', () => chooseAction(data, actions)) :
    button(proposal ? 'Change details' : reddit ? 'Prepare paused copy' : 'Prepare ad', () =>
      form('Prepare ' + name + (reddit ? ' copy' : ' ad'), [
        reddit && note('Reddit copies the original post, links and targeting. The draft shown here stays private.'),
        field('Ad account ID', 'account_id'),
        c.platform === 'linkedin' && field('Campaign group ID', 'group_id'),
        reddit && field('Source ad ID', 'source_ad_id')
      ], inputs => send('prepare', { campaign_id: c.id, inputs }), 'Prepare for review'));
  const submit = action ? 'Run once' : reddit ? 'Create paused copy' : 'Create paused ad';
  const review = button(canSubmit ? (action ? 'Review account action' : 'Review submission') : 'View draft', () =>
    form('Review ' + name, [
      action ? strong('This action can change delivery or spend outside Autopilot’s limits.') :
        reddit ? strong('This copies the original Reddit post, links and targeting into the existing ad group.') :
        strong('The campaign starts paused. If you enable it later, its daily budget has no automatic seven-day stop.'),
      c.platform === 'linkedin' && note('LinkedIn will receive the creative for review under the paused campaign.'),
      h('pre', { class: 'provider-review', dir: 'ltr' }, proposal),
      canSubmit && action && h('label', { class: 'ws-check' }, h('input', { type: 'checkbox', required: true }),
        'I authorize this exact account change once.')
    ], () => canSubmit ? send(action ? 'submit_action' : 'submit',
      { campaign_id: c.id, revision: c.delivery.revision }) : '', canSubmit ? submit : 'Close'), canSubmit);
  return [stale && note('The saved ad changed. Prepare it again.'), prepare, proposal && review];
}

export function trackingLabel(status) {
  return { verified: 'Verified', unverified: 'Unverified', broken: 'Broken' }[status] || 'Unverified';
}

function trackingPanel(c, send, saved) {
  const { status, at, issues, scripts } = c.tracking;
  return h('section', { class: 'tracking-panel', 'aria-label': 'Tracking' },
    bar(strong('Tracking'), h('span', { class: 'tracking-state ' + status }, trackingLabel(status)),
      at && note(stamp(at))),
    button('Check tracking', async event => {
      const button = event.currentTarget;
      button.disabled = true;
      try { await saved(await send('check_tracking', { campaign_id: c.id })); }
      catch (error) { await saved(error.message); }
      finally { button.disabled = false; }
    }),
    issues.length > 0 && note('Attribution warning. ' + issues[0] + ' You can continue with normal approvals.'),
    c.tracking.observed?.length > 0 && note('Test events seen · ' + c.tracking.observed.join(' → ')),
    scripts?.length > 0 && note('Found in page scripts · ' + scripts.join(', ')),
    issues.length > 1 && h('details', {}, h('summary', {}, 'View all checks'),
      h('ul', {}, issues.slice(1).map(issue => h('li', {}, issue)))));
}

// Review the staged page before publication. Running ads use the published destination.
export function landingDestination(c) {
  const staged = ['ready', 'review', 'approved', 'changes'].includes(c.status);
  const url = (staged && c.site_preview?.preview_url) || c.url || c.site_preview?.preview_url;
  if (!/^https?:\/\//i.test(url)) return null;
  try { return new URL(url).href; } catch { return null; }
}

function preview(data, actions, saved, onEdit, placements, drawItem) {
  const { form, send } = actions;
  const { campaign: c, settings: cfg, enabled, workflow } = data;
  const search = workflow.kind === 'search';
  const review = ['ready','review','approved'].includes(c.status);
  const details = [workflow.name, c.bucket === 'proven' ? 'Validated repeat' : 'Experiment', (c.currency || cfg.currency) + ' ' + c.amount + ' total', c.start ? c.start + ' – ' + c.end : '7 days',
    search && (c.account || cfg.account), c.country || cfg.country].filter(Boolean).join(' · ');
  const act = (action, title, primary = false) => button(title, () => form(title, [
    strong(details), c.url && external(c.url),
    action === 'approve_copy' && note('Approve this ad and landing page copy. Nothing will be published or spent.'),
    ['validate', 'launch', 'resume'].includes(action) && note('Google Search · Exact match “' + c.keyword +
      '” · Presence in selected country · Maximize clicks. Google receives the text ad only.'),
    action === 'validate' && note('Read the landing page and conversion action, then validate the proposal with Google. This does not create an ad.'),
    action === 'checked' && note('Confirm you checked the provider account. This closes the submission and allows new proposals without retrying this one.'),
    action === 'changes' && field('Requested changes', 'note', '', { rows: 3, max: 500 }),
    ['launch','resume'].includes(action) && note('This turns on live ad delivery and authorizes spending within the displayed total.'),
  ], v => send(action, { campaign_id: c.id, note: v.note || '' }), title), primary);
  const needsPage = data.page_status === 'build_required';
  const tracking = trackingPanel(c, send, saved);
  const canSubmit = !needsPage && enabled && cfg.mode !== 'advisory' && Number(c.amount) > 0;
  const canLaunch = search && canSubmit && cfg.account && cfg.country && cfg.test_confirmed && c.url;
  const decisions = bar(review && !needsPage && c.status !== 'approved' && act('approve_copy', 'Approve copy', !canLaunch),
    review && canLaunch && act('validate', 'Check without launching'),
    review && canLaunch && act('launch', 'Approve and launch', true),
    review && !needsPage && c.url && enabled && !search && providerControls(data, actions, canSubmit),
    review && act('changes', 'Request changes'), review && act('reject', 'Reject'),
    c.status === 'check_submission' && act('checked', 'I checked the account'),
    c.status === 'active' && act('pause', 'Pause ad'), enabled && c.status === 'paused' && act('resume', 'Resume ad'));
  const ad = adPreview(data, review, actions, placements, drawItem);
  const destination = landingDestination(c);
  const back = button('← Back to ad', () => page.close());
  const editor = review ? landingEditor(c, send, saved, dirty => {
    back.disabled = dirty;
    decisions.hidden = dirty;
    tracking.hidden = dirty;
    onEdit(dirty);
  }) : h('article', { class: 'landing-copy' }, strong(c.page_title), h('p', {}, c.page_body), h('b', {}, c.cta));
  const page = h('dialog', { class: 'landing-dialog', 'aria-label': 'Landing page copy',
    oncancel: event => { if (back.disabled) event.preventDefault(); },
  }, bar(back, h('h2', {}, 'Landing page copy')), editor);
  const edit = button(review ? 'Edit landing page copy' : 'View saved copy', () => page.showModal());
  edit.setAttribute('aria-haspopup', 'dialog');
  const viewPage = destination ? external(destination, 'Open landing page ↗') :
    note('No landing page is connected yet.');
  const amount = Number(c.amount).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const period = c.start ? c.start + ' – ' + c.end : '7 days';
  const section = (label, ...content) => h('section', { 'aria-label': label }, content);
  return h('section', { class: 'ap-panel review-panel' },
    h('div', { class: 'review-facts' },
      section('Budget', bar(strong((c.currency || cfg.currency) + ' ' + amount), note((search ? 'total' : 'proposed') + ' · ' + period))),
      section('Platform', bar(strong(workflow.name), note(c.country || cfg.country)))),
    h('div', { class: 'ap-preview' }, section('Ad preview',
      c.delivery && workflow.kind === 'copy' && note('Reddit uses the original post and links. This preview is a concept.'),
      c.delivery && workflow.kind === 'action' && note('Only the saved account action applies. This preview is a concept.'), ad),
      bar(viewPage, edit, data.landing && h('a', {href: data.landing.preview_path, target: '_blank', rel: 'noopener'}, 'Page & tracking kit ↗'), destination && c.url && destination !== c.url && external(c.url, 'Published page ↗')),
      review && needsPage && note('Build this page in the marketing site to enable review.'), page),
    tracking,
    !review && c.metrics && stats({ ...(c.metrics.clicks != null ? { Clicks: c.metrics.clicks } : {}), Spend: c.currency + ' ' + c.metrics.spend, ROAS: c.metrics.roas == null ? 'Unknown' : Number(c.metrics.roas).toFixed(2) + '×',
      Checked: stamp(c.metrics.at) }),
    ['submitting', 'check_submission'].includes(c.status) && note('Check the ad account before continuing. Autopilot won’t retry this submission.'),
    decisions);
}

/** Site-level settings stay on Campaigns. Individual decisions live on the campaign. */
export function automation(request, onSaved, initialSite) {
  const dialog = h('dialog', { 'aria-labelledby': 'ws-action', class: 'automation-dialog' });
  let current = initialSite, generation = 0;
  const open = async () => {
    const id = ++generation;
    dialog.oncancel = null;
    dialog.replaceChildren(bar(h('h2', { id: 'ws-action' }, 'Automation settings'),
      button('Close', () => dialog.close())));
    const body = h('div', {}, note('Loading…'));
    dialog.append(body);
    if (!dialog.open) dialog.showModal();
    try {
      const { sites } = await request('/workspace/websites');
      if (id !== generation || !dialog.open) return;
      const available = sites.filter(s => s.brand);
      if (!available.length) {
        body.replaceChildren(note('Save a website, brand and topics to set up automation.'),
          h('a', { href: '/websites' }, 'Set up website'));
        return;
      }
      current = available.find(s => s.site === current)?.site || available[0].site;
      if (available.length > 1) body.before(select('Website', available.map(s => [s.site, s.site]), current,
        value => { current = value; open(); }));
      else body.before(note(current));
      const data = await request('/workspace/autopilot?' + new URLSearchParams({ site: current }));
      if (id !== generation || !dialog.open) return;
      body.replaceChildren(...settings(data, actions(data, request, dialog, onSaved), open).filter(Boolean));
    } catch (err) {
      body.replaceChildren(h('p', { role: 'alert' }, err.message));
    }
  };
  return { dialog, open, trigger: button('Automation settings', open) };
}

export function campaignDetail(page, request, data, placements, drawItem) {
  const notice = h('div', { class: 'ws-notice', role: 'status' });
  const body = h('div', { class: 'ws-content' });
  let editing = false;
  const saved = async message => { if (await refresh()) notice.textContent = message; };
  const dialog = h('dialog', { 'aria-labelledby': 'ws-action' });
  page.classList.add('listing');
  page.replaceChildren(h('main', { class: 'workspace' },
    h('div', { class: 'ws-top' }, bar(h('a', { href: '/campaigns' }, '← Campaigns'), note(data.site))),
    notice, body, dialog));
  function render() {
    document.title = data.board.name + ' · Campaigns';
    const status = reviewStatus(data.campaign.status, data.page_status);
    body.replaceChildren(bar(h('h1', {}, data.board.name),
      h('span', { class: 'campaign-status ' + status }, statusLabel(status))),
      preview(data, actions(data, request, dialog, saved), saved,
        dirty => { editing = dirty; notice.textContent = ''; }, placements, drawItem));
  }
  async function refresh() {
    if (editing || dialog.open || !page.isConnected) return;
    try {
      const next = await request('/campaigns/' + data.board_id);
      if (editing || dialog.open || !page.isConnected) return;
      if (next.version <= data.version && next.campaign.tracking.status === data.campaign.tracking.status) return true;
      data = next;
      notice.textContent = '';
      render();
      return true;
    } catch (err) { notice.textContent = err.message; }
  }
  render();
  return setInterval(() => document.hidden || refresh(), 3000);
}
