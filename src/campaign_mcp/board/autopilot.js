import { h, icon } from './dom.js';
import { sidebar } from './sidebar.js';
import { dialogForm, field, button, note, strong, bar, row, group, stats, external, select } from './workspace.js';

const platforms = { google: 'Google Search', linkedin: 'LinkedIn', reddit: 'Reddit', openai: 'ChatGPT Ads',
  meta: 'Meta', x: 'X', tiktok: 'TikTok' };
const modes = { advisory: 'Advisory', supervised: 'Supervised', autonomous: 'Autonomous' };
const stamp = value => new Date(value).toLocaleString(undefined, {
  timeZone: 'America/Toronto', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
const check = (name, text, checked = false) => h('label', { class: 'ws-check' },
  h('input', { name, type: 'checkbox', checked }), text);
const grid = (...content) => h('div', { class: 'ws-options' }, ...content);

const labels = {
  review: 'Awaiting review', ready: 'Queued for launch', approved: 'Copy approved',
  changes: 'Changes requested', reject: 'Rejected', handoff: 'Handed off', superseded: 'Superseded',
  launching: 'Launching', uncertain: 'Check delivery', active: 'Active', pausing: 'Pausing',
  paused: 'Paused', resuming: 'Resuming', ended: 'Ended',
};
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
  const { site, settings: cfg, budget, enabled } = data;
  const money = value => cfg.currency + ' ' + Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  function setup() {
    const s = cfg || {};
    const amount = (label, name, value, step = 0.01) => {
      const el = field(label, name, value, { type: 'number' });
      Object.assign(el.lastChild, { step, min: 0 });
      return el;
    };
    const optional = (title, key) => field(title, key, s[key], { optional: true, max: 1500 });
    const guards = [check('review', 'Review each campaign before launch', s.review ?? true),
      check('optimize', 'Allow automatic pauses for tracking failures or poor returns', s.optimize),
      check('reallocate', 'Use unallocated funds to repeat validated winners at the same or lower cost', s.reallocate)];
    form('Autopilot for ' + site, [
      field('Business objective', 'objective', s.objective, { max: 500 }),
      grid(field('Mode', 'mode', s.mode || 'supervised', { options: Object.entries(modes) }),
        field('Model', 'client', s.client || 'chat', { options: [['chat','Current chat only'], ['codex','Codex'], ['claude','Claude Code']] })),
      note('Chat prepares drafts on request. A signed-in client uses your plan for scheduled drafts and reviews. It receives public profile details, research, targets, feedback and campaign results.'),
      check('web', 'Use the selected client to search the web for public leads', s.web),
      grid(strong('Channels'), Object.entries(platforms).map(([key, name]) => check(key, name, (s.channels || ['google']).includes(key)))),
      note('Only Google Search can launch here. Other channels use the regular campaign workflow.'),
      grid(field('Currency code', 'currency', s.currency, { max: 3 }),
        amount('Target ROAS (×)', 'target_roas', s.target_roas),
        amount('Monthly limit', 'monthly', s.monthly), amount('Daily limit', 'daily', s.daily),
        amount('Per campaign', 'campaign', s.campaign), amount('Experiments (%)', 'experiment_percent', s.experiment_percent ?? 20, 1),
        amount('Reserve (%)', 'reserve_percent', s.reserve_percent ?? 10, 1)),
      note('Limits cover Autopilot launches for this website only. Each seven-day test reserves its entire cost against each overlapping day. Enter zero for drafts only.'),
      strong('Launch controls'), guards,
      note('Advisory only recommends. Supervised requires review. Turning review off in Autonomous authorizes recurring Google Search launches within these limits. Pausing Autopilot leaves ads running.'),
      grid(optional('Google customer ID', 'account'), optional('Country code', 'country'), optional('Purchase action ID', 'purchase_action')),
      optional('Published landing page URL', 'destination'),
      check('test_confirmed', 'I tested this page, signup and purchase attribution. This action measures actual paid revenue. The ads are not EU political ads.'),
      note('Leave launch fields blank for planning. Page publication always requires separate approval.'),
    ], async v => {
      const settings = { objective: v.objective, client: v.client, mode: v.mode,
        currency: v.currency.toUpperCase(), country: v.country.toUpperCase(), account: v.account.replaceAll('-', ''),
        destination: v.destination, purchase_action: v.purchase_action, channels: Object.keys(platforms).filter(k => v[k]),
        review: !!v.review, web: !!v.web, optimize: !!v.optimize, reallocate: !!v.reallocate, test_confirmed: !!v.test_confirmed,
        monthly: v.monthly, daily: v.daily, campaign: v.campaign, target_roas: v.target_roas,
        experiment_percent: Number(v.experiment_percent), reserve_percent: Number(v.reserve_percent) };
      if (!settings.channels.length) throw Error('Select at least one channel.');
      if (!settings.review && !window.confirm('Authorize repeated live Google Search launches for ' + site +
        ' without per-campaign review? Account ' + settings.account + ' · ' + settings.currency + ' ' +
        settings.monthly + '/month · ' + settings.daily + '/day · ' + settings.campaign + ' per campaign.')) throw Error('Settings unchanged.');
      return send('configure', { settings });
    }, enabled ? 'Save settings' : 'Enable Autopilot');
  }

  if (!cfg) return [ h('section', { class: 'ap-panel' },
    h('div', { class: 'wallet-label' }, icon('pulse'), 'Autopilot is off'),
    h('h2', {}, 'Plan campaigns for ' + site),
    note('Start with your buyer questions and research. Review an ad and landing page together, set spending limits and track what happens after launch.'),
    bar(button('Set up Autopilot', setup, true)))];

  const toggle = (action, title, detail) => button(title, () => form(title, [note(detail)], () => send(action), title));
  const controls = bar(button('Refresh', load), enabled && toggle('disable', 'Stop scheduling',
    'This stops research and optimization. Active ads keep running until paused or their end date.'),
    enabled && !data.running && toggle('run', 'Run now', 'Review current results and refresh research using your saved settings.'),
    !data.running && button(enabled ? 'Settings' : 'Resume setup', setup, true));
  const summary = h('section', { class: 'ap-panel' },
    h('div', { class: 'wallet-label' }, icon('pulse'), (enabled ? modes[cfg.mode] : 'Off') + ' · ' +
      (cfg.review ? 'Launch review on' : 'Preauthorized launches')),
    h('h2', {}, cfg.objective),
    note((data.running ? 'Review in progress' : data.next_run_at ? 'Next check ' + stamp(data.next_run_at) + ' Toronto' : 'Scheduling stopped') +
      ' · ' + data.worker + ' · ' + cfg.client),
    stats({ 'Monthly limit': money(cfg.monthly), 'Committed': money(budget.committed),
      'Reported spend': budget.awaiting_reports ? 'Incomplete' : money(budget.reported_spend), 'Available for one test': money(budget.available) }),
    h('progress', { max: Number(cfg.monthly) || 1, value: Number(budget.committed), 'aria-label': 'Monthly commitments' }),
    note('Today ' + money(budget.daily_committed) + ' reserved of ' + money(cfg.daily) + ' · ' +
      cfg.experiment_percent + '% experiments · ' + cfg.reserve_percent + '% reserve · Target ' + cfg.target_roas + '× ROAS'));
  return [summary, controls, data.history[0] && note('Latest · ' + data.history[0].reason),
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

function preview(data, actions, saved, onEdit, placements, drawItem) {
  const { form, send } = actions;
  const { campaign: c, settings: cfg, enabled } = data;
  const review = ['ready','review','approved'].includes(c.status);
  const details = [platforms[c.platform], c.bucket === 'proven' ? 'Validated repeat' : 'Experiment', (c.currency || cfg.currency) + ' ' + c.amount + ' total', c.start ? c.start + ' – ' + c.end : '7 days',
    c.account || cfg.account, c.country || cfg.country].filter(Boolean).join(' · ');
  const act = (action, title, primary = false) => button(title, () => form(title, [
    strong(details), c.url && external(c.url),
    action === 'approve_copy' && note('Approve this ad and landing page copy. Nothing will be published or spent.'),
    ['validate', 'launch', 'resume'].includes(action) && note('Google Search · Exact match “' + c.keyword +
      '” · Presence in selected country · Maximize clicks. Google receives the text ad only.'),
    action === 'validate' && note('Read the landing page and conversion action, then validate the proposal with Google. This does not create an ad.'),
    action === 'changes' && field('Requested changes', 'note', '', { rows: 3, max: 500 }),
    ['launch','resume'].includes(action) && note('This turns on live ad delivery and authorizes spending within the displayed total.'),
    action === 'handoff' && note('Continue in chat. This closes this proposal without launching or reserving money. External campaigns are outside this budget.')
  ], v => send(action, { campaign_id: c.id, note: v.note || '' }), title), primary);
  const canLaunch = enabled && c.platform === 'google' && cfg.mode !== 'advisory' && cfg.account &&
    cfg.country && cfg.purchase_action && cfg.test_confirmed && c.url && Number(c.amount) > 0;
  const decisions = bar(review && c.status !== 'approved' && act('approve_copy', 'Approve copy', !canLaunch),
    review && canLaunch && act('validate', 'Check without launching'),
    review && canLaunch && act('launch', 'Approve and launch', true),
    review && act('changes', 'Request changes'), review && act('reject', 'Reject'),
    review && c.platform !== 'google' && act('handoff', 'Continue in chat'),
    c.status === 'active' && act('pause', 'Pause ad'), enabled && c.status === 'paused' && act('resume', 'Resume ad'));
  const ad = adPreview(data, review, actions, placements, drawItem);
  const landing = review ? landingEditor(c, send, saved, dirty => {
    decisions.hidden = dirty;
    ad.querySelectorAll('.ws-bar button, select').forEach(el => { el.disabled = dirty; });
    onEdit(dirty);
  }) : h('div', { class: 'landing-copy' }, strong(c.page_title), h('p', {}, c.page_body), h('b', {}, c.cta));
  const amount = Number(c.amount).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const period = c.start ? c.start + ' – ' + c.end : '7 days';
  const section = (label, ...content) => h('section', { 'aria-label': label }, h('h2', {}, label), content);
  return h('section', { class: 'ap-panel review-panel' },
    h('div', { class: 'review-facts' },
      section('Budget', bar(strong((c.currency || cfg.currency) + ' ' + amount), note('total · ' + period))),
      section('Platform', bar(strong(platforms[c.platform]), note(c.country || cfg.country)))),
    h('div', { class: 'ap-preview' }, section('Ad preview', ad),
      section('Landing page', landing, c.url && external(c.url, c.url))),
    !review && c.metrics && stats({ Spend: c.currency + ' ' + c.metrics.spend, ROAS: c.metrics.roas == null ? 'Unknown' : Number(c.metrics.roas).toFixed(2) + '×',
      Tracking: c.metrics.tracking, Checked: stamp(c.metrics.at) }),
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
  page.replaceChildren(sidebar(page).shell, h('main', { class: 'workspace' },
    h('div', { class: 'ws-top' }, bar(h('a', { href: '/' }, '← Campaigns'), note(data.site))),
    notice, body, dialog));
  function render() {
    document.title = data.board.name + ' · Campaigns';
    const status = data.campaign.status;
    body.replaceChildren(bar(h('h1', {}, data.board.name),
      h('span', { class: 'campaign-status ' + status }, statusLabel(status))),
      preview(data, actions(data, request, dialog, saved), saved,
        dirty => { editing = dirty; notice.textContent = ''; }, placements, drawItem));
  }
  async function refresh() {
    if (editing || dialog.open || !page.isConnected) return;
    try {
      const next = await request('/campaigns/' + data.board_id);
      if (editing || dialog.open) return;
      if (next.version <= data.version) return true;
      data = next;
      notice.textContent = '';
      render();
      return true;
    } catch (err) { notice.textContent = err.message; }
  }
  render();
  return setInterval(() => document.hidden || refresh(), 3000);
}
