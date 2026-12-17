import { h, icon } from './dom.js';
import { sidebar } from './sidebar.js';
import { dialogForm, field, button, note, strong, bar, row, group, stats, copy, external, select } from './workspace.js';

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
  return { form, send };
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

function preview(data, { form, send }) {
  const { campaign: c, site, settings: cfg, enabled } = data;
  const review = ['ready','review','approved'].includes(c.status);
  const details = [platforms[c.platform], c.bucket === 'proven' ? 'Validated repeat' : 'Experiment', (c.currency || cfg.currency) + ' ' + c.amount + ' total', c.start ? c.start + ' – ' + c.end : '7 days',
    c.account || cfg.account, c.country || cfg.country].filter(Boolean).join(' · ');
  const act = (action, title, primary = false) => button(title, () => form(title, [
    strong(details), note(c.headlines.join(' · ')), c.url && external(c.url),
    action === 'approve_copy' && note('Approve this ad and landing page copy. Nothing will be published or spent.'),
    action === 'validate' && note('Read the landing page and conversion action, then validate the proposal with Google. This does not create an ad.'),
    action === 'changes' && field('Requested changes', 'note', '', { rows: 3, max: 500 }),
    ['launch','resume'].includes(action) && note('This turns on live ad delivery and authorizes spending within the displayed total.'),
    action === 'handoff' && note('Continue in chat. This closes this proposal without launching or reserving money. External campaigns are outside this budget.')
  ], v => send(action, { campaign_id: c.id, note: v.note || '' }), title), primary);
  const canLaunch = enabled && c.platform === 'google' && cfg.mode !== 'advisory' && cfg.account &&
    cfg.country && cfg.purchase_action && cfg.test_confirmed && c.url && Number(c.amount) > 0;
  const preview = h('div', { class: 'ap-preview' },
    h('div', {}, note(platforms[c.platform] + ' · ' + c.keyword), strong(c.headlines.join(' · ')), h('p', {}, c.descriptions.join(' '))),
    h('div', {}, note('Landing page draft'), strong(c.page_title), h('p', {}, c.page_body), h('b', {}, c.cta)));
  return h('section', { class: 'ap-panel' },
    bar(h('span', { class: 'campaign-status ' + c.status }, statusLabel(c.status)), note(details)),
    preview,
    c.url && external(c.url, c.url),
    c.metrics && stats({ Spend: c.currency + ' ' + c.metrics.spend, ROAS: c.metrics.roas == null ? 'Unknown' : Number(c.metrics.roas).toFixed(2) + '×',
      Tracking: c.metrics.tracking, Checked: stamp(c.metrics.at) }),
    c.resource && note(c.resource),
    review && note(canLaunch ? 'Google Search only · Exact keyword · Presence in selected country · Maximize clicks. We check the page and recent primary purchases before launch.' :
      Number(c.amount) === 0 ? 'Draft only. No budget allocated. Approving copy won’t launch an ad.' :
      'Draft only. Check the budget, account, tested page and purchase tracking in Automation settings.'),
    bar(review && c.status !== 'approved' && act('approve_copy', 'Approve copy', !canLaunch),
      review && canLaunch && act('validate', 'Check without launching'),
      review && canLaunch && act('launch', 'Approve and launch', true),
      review && act('changes', 'Request changes'), review && act('reject', 'Reject'),
      review && act('handoff', 'Continue in chat'),
      c.status === 'active' && act('pause', 'Pause ad'), enabled && c.status === 'paused' && act('resume', 'Resume ad'),
    ),
    group('Landing page files', 'Connect signup and tracking before publishing.',
      bar(h('a', { href: '/api/workspace/autopilot-page?' + new URLSearchParams({site, campaign: c.id}), download: 'landing-page-draft.html' }, 'Download page draft'),
      copy('Use Autopilot proposal ' + c.id + ' for ' + site + '. Read autopilot_landing_page and adapt it with my brand design and actual signup path in my project, test tracking and show me the preview. Keep it private.', 'Copy page request'))));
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

export function campaignDetail(page, request, data) {
  const notice = h('div', { class: 'ws-notice', role: 'status' });
  const body = h('div', { class: 'ws-content' });
  const saved = async message => { await refresh(); notice.textContent = message; };
  const { dialog, trigger } = automation(request, saved, data.site);
  page.classList.add('listing');
  page.replaceChildren(sidebar(page).shell, h('main', { class: 'workspace' },
    h('div', { class: 'ws-top' }, bar(h('a', { href: '/' }, '← Campaigns'), note(data.site)), trigger),
    notice, body, dialog));
  function render() {
    const c = data.campaign;
    document.title = data.board.name + ' · Campaigns';
    const opened = new Set([...body.querySelectorAll('details[open]')].map(el => el.querySelector('strong').textContent));
    body.replaceChildren(h('h1', {}, data.board.name), preview(data, actions(data, request, dialog, saved)),
      h('section', { class: 'ap-panel' }, h('h2', {}, 'Research'),
        strong(c.audience), h('p', {}, c.reason),
        c.questions?.length > 0 && group('Buyer questions', c.coverage,
          c.questions.map(q => row(strong(q.question), q.buyer_intent?.reason))),
        c.sources.length > 0 && group('Sources (' + c.sources.length + ')', '',
          c.sources.map(s => row(external(s.url, s.title), s.detail))),
        row(strong('Expected outcome'), c.expected), row(strong('Stop rule'), c.stop_rule)),
      group('Decision history', data.history.length ? 'Last updated ' + stamp(data.history[0].at) : '',
        data.history.map(e => row(strong(e.action.replaceAll('_', ' ')),
          [e.reason, e.expected, e.actual && 'Spend ' + (c.currency || data.settings.currency) + ' ' + e.actual.spend]
            .filter(Boolean).join(' · '), note(stamp(e.at))))));
    body.querySelectorAll('details').forEach(el => { el.open = opened.has(el.querySelector('strong').textContent); });
  }
  async function refresh() {
    if (dialog.open || !page.isConnected) return;
    try {
      const next = await request('/campaigns/' + data.board_id);
      if (dialog.open || next.version <= data.version) return;
      data = next;
      notice.textContent = '';
      render();
    } catch (err) { notice.textContent = err.message; }
  }
  render();
  return setInterval(() => document.hidden || refresh(), 3000);
}
