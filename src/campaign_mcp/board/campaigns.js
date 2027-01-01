import { automation, reviewStatus, statusLabel, trackingLabel } from './autopilot.js';
import { button, dialogForm, field, note } from './workspace.js';
import { h, icon, progress } from './dom.js';

const day = (value) => value && new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });

/** The lists a campaign can be in, by the address that opens each one. */
const views = {
  '': { label: 'Campaigns', empty: 'No campaigns yet.' },
  '#past': { label: 'Past ads', empty: 'No past ads yet.' },
  '#competitors': { label: 'Competitor ads', empty: 'No competitor ads saved yet.' },
};
const viewOf = ({ competitor_of, items, ran }) => competitor_of ? '#competitors' : items && ran === items ? '#past' : '';

/** Where a campaign stands, as its icon and the words beside it. */
function standing({ kind, status, page_status, items, ran, proposed, changes_requested, approved, with_signals }) {
  if (kind === 'proposal') {
    const state = reviewStatus(status, page_status);
    return [state === 'approved' ? 'copy-approved' : state, statusLabel(state)];
  }
  if (with_signals !== undefined && !items) return ['draft', 'No ads saved yet'];
  if (with_signals !== undefined) return ['past', with_signals + ' of ' + items + ' with signals'];
  if (!items) return ['draft', 'Draft'];
  if (ran === items) return ['past', `${ran} ${ran === 1 ? 'ad' : 'ads'}`];
  if (changes_requested) return ['changes', 'Changes requested'];
  if (proposed) return ['review', `${proposed} to review`, approved / (items - ran)];
  return ['approved', 'Approved'];
}

/** A campaign's name as text that can be edited in place. Enter or leaving saves it, Escape puts it back. */
export function nameField(name, save) {
  let saved = name;
  const input = h('input', { type: 'text', class: 'name-field', 'aria-label': 'Campaign name', maxLength: 120, autocomplete: 'off', spellcheck: false,
    onkeydown: (event) => {
      if (event.key === 'Escape') input.value = saved;
      if (event.key === 'Enter' || event.key === 'Escape') input.blur();
    },
    onblur: () => {
      const next = input.value.trim();
      input.value = next || saved;
      const changed = next && next !== saved;
      if (changed) saved = next;
      save(changed ? next : null);
    } });
  input.value = name;
  input.show = (latest) => { if (input.getRootNode().activeElement !== input) input.value = saved = latest; };
  return input;
}

/** A small picture of one file, for a row. */
export const thumb = (src, type) => type === 'video' ? h('video', { src: `${src}#t=0.1`, muted: true, preload: 'metadata' }) : h('img', { src, alt: '', loading: 'lazy' });

export const header = (label, name) => h('small', { role: 'columnheader', class: name }, label);

/** Every campaign in one list. Opening one shows its previews. */
export class CampaignList {
  constructor(page, request) {
    Object.assign(this, { page, request, view: location.hash in views ? location.hash : '', campaigns: [] });
    page.classList.add('listing');
    const site = new URLSearchParams(location.hash.slice(1)).get('automation');
    const settings = automation(request, async message => { await this.load(); this.notice.textContent = message; }, site);
    this.filter = h('select', { 'aria-label': 'Filter by status', onchange: () => this.render() });
    this.tools = h('div', { class: 'workspace campaign-tools' }, this.filter, settings.trigger, settings.dialog);
    this.refreshGeneration = 0;
    page.replaceChildren(
      h('main', { class: 'campaigns' }, h('div', { class: 'title' }, this.heading = h('h1'), this.notice = h('span', { class: 'notice', role: 'status' }), this.tools,
        this.view === '#competitors' && h('div', { class: 'campaign-tools' },
          this.refreshNotice = h('span', { class: 'notice', role: 'status' }),
          this.addButton = h('button', { type: 'button', class: 'plain', 'aria-haspopup': 'dialog', onclick: () => this.addCompetitor() }, 'Add competitor'),
          this.refreshButton = h('button', { type: 'button', class: 'plain', disabled: true, onclick: () => this.refreshCompetitors() }, 'Refresh'),
          h('a', { class: 'strong-link', href: '/campaigns/likely-strong' }, 'All strong ads', icon('next')))),
        this.view === '#competitors' && h('div', { class: 'workspace' }, this.addDialog = h('dialog', { 'aria-labelledby': 'ws-action' })),
        this.view === '#competitors' && (this.addNotice = h('div', { class: 'notice', role: 'status' })),
        this.list = h('div', { onkeydown: (event) => this.move(event) })),
    );
    if (site) {
      history.replaceState(null, '', '/campaigns');
      settings.open();
    }
  }

  async addCompetitor() {
    this.addButton.disabled = true;
    this.addNotice.replaceChildren();
    try {
      const { sites } = await this.request('/workspace/websites');
      const options = sites.filter(s => s.brand).map(s => [s.site, s.site]);
      if (!options.length) {
        this.addNotice.replaceChildren('First, add your website in ', h('a', { href: '/websites' }, 'Website setup'), '.');
        return;
      }
      let site;
      try { site = sessionStorage.getItem('distribution-factory.site'); } catch { /* Private tab. */ }
      if (!options.some(([key]) => key === site)) site = options[0][0];
      const post = (action, data) => this.request('/workspace/' + action, {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ site, ...data }),
      });
      const dialog = this.addDialog;
      const confirm = dialogForm(dialog, async message => {
        this.addNotice.textContent = message;
        await this.load().catch(error => { this.notice.textContent = error.message; });
      });
      const check = dialogForm(dialog, ({ name, domain, description, logo, mismatch, token, x_handle, x_configured }) => {
        const status = h('p', { class: 'ws-note', role: 'status' },
          'Confirm to add this competitor and search public ad libraries once.');
        const back = button('Change URL', () => enter(domain));
        confirm('Confirm competitor', [
          h('div', { class: 'ws-row' }, logo && h('img', { src: logo, alt: '', style: { maxWidth: '110px', maxHeight: '48px' } }),
            h('div', {}, h('strong', {}, name), note(domain)), back),
          description && note(description),
          !x_configured ? note('To include X, set up X Ads Repository in ',
            h('a', { href: '/connectors#open_source' }, 'Connectors'), ' before adding this competitor.')
            : x_handle ? note('X @' + x_handle + ' · Germany, France and Ireland · Last 7 complete days. X API credits may apply.')
            : note('X will be skipped because the website does not identify a unique account.'),
          mismatch && h('p', { role: 'alert' }, 'The company name differs from the domain. Check that this is the right company.'),
          status,
        ], async () => {
          back.disabled = true;
          status.textContent = 'Adding ' + name + ' and searching public ad libraries…';
          try {
            const result = await post('add-competitor', { token });
            const saved = name + ' added. ';
            const detail = result.x_status ? ' ' + result.x_status : '';
            if (result.failed) return saved + 'Some public ad searches could not finish.' + detail;
            return saved + (result.found ? result.found + (result.found === 1 ? ' ad saved.' : ' ads saved.') : 'No matching ads were saved.') + detail;
          } catch (error) {
            status.textContent = '';
            back.disabled = false;
            throw error;
          }
        }, 'Confirm and search');
        dialog.querySelector('h2').tabIndex = -1;
        dialog.querySelector('h2').focus();
      });
      function enter(domain = '') {
        const status = h('p', { class: 'ws-note', role: 'status' }, 'Review the company before adding it.');
        const input = field('Competitor website', 'domain', domain, { max: 2048 });
        const url = input.querySelector('input');
        url.placeholder = 'example.com';
        url.inputMode = 'url';
        const owner = options.length > 1 && field('Your website', 'site', site, { options });
        check('Add competitor', [
          owner, input, status,
        ], async data => {
          site = data.site || site;
          status.textContent = 'Checking the company website…';
          if (owner) owner.querySelector('select').disabled = true;
          url.readOnly = true;
          try { return await post('preview-competitor', { domain: data.domain }); }
          finally {
            status.textContent = '';
            url.readOnly = false;
            if (owner) owner.querySelector('select').disabled = false;
          }
        }, 'Check website');
        url.focus();
      }
      enter();
    } catch (error) { this.addNotice.textContent = error.message; }
    finally { this.addButton.disabled = false; }
  }

  async load() {
    const generation = this.refreshGeneration;
    const [{ campaigns }, refresh] = await Promise.all([
      this.request('/campaigns'),
      this.refreshButton && this.request('/competitor-refresh').catch(() => null),
    ]);
    this.notice.textContent = '';
    if (!this.renaming && (JSON.stringify(campaigns) !== JSON.stringify(this.campaigns) || !this.list.hasChildNodes())) {
      this.campaigns = campaigns;
      this.render();
    }
    if (refresh && !this.refreshPending && generation === this.refreshGeneration) this.showRefresh(refresh);
  }

  showRefresh({ status, checked, observations, failed_boards }) {
    this.refreshButton.disabled = status === 'running' || !this.campaigns.some(campaign => campaign.competitor_of && campaign.items);
    let message = '';
    if (status === 'running') message = 'Refreshing saved competitor ads…';
    if (status === 'failed') message = 'Could not complete the refresh. Try again.';
    if (status === 'complete') {
      message = `Checked ${checked} ${checked === 1 ? 'ad' : 'ads'} · ${observations} ${observations === 1 ? 'observation' : 'observations'}`;
      if (failed_boards) message += ` · ${failed_boards} ${failed_boards === 1 ? 'board' : 'boards'} could not be refreshed`;
    }
    if (this.refreshNotice.textContent !== message) this.refreshNotice.textContent = message;
  }

  async refreshCompetitors() {
    this.refreshGeneration++;
    this.refreshPending = true;
    this.showRefresh({ status: 'running' });
    try {
      this.showRefresh(await this.request('/competitor-refresh', { method: 'POST' }));
    } catch (error) {
      this.showRefresh({ status: 'failed' });
      this.refreshNotice.textContent = error.message;
    } finally {
      this.refreshPending = false;
    }
  }

  render() {
    const focused = this.list.getRootNode().activeElement?.closest('[data-campaign]')?.dataset.campaign;
    const inView = (key) => this.campaigns.filter((campaign) => viewOf(campaign) === key);
    const all = inView(this.view);
    const states = new Map(all.map(c => [standing(c)[0], c.kind !== 'proposal' && c.status === 'review' ? 'Awaiting review' : standing(c)[1]]));
    const selected = this.filter.value;
    this.filter.replaceChildren(h('option', { value: '' }, 'All statuses'),
      ...[...states].map(([key, label]) => h('option', { value: key }, label)));
    if (states.has(selected)) this.filter.value = selected;
    this.filter.hidden = states.size < 2;
    const shown = this.view || !this.filter.value ? all : all.filter(c => standing(c)[0] === this.filter.value);
    // A competitor's board is named after it, so what tells those apart is whose competitor it is.
    this.ownerOf = (campaign) => campaign.competitor_of || campaign.brand;
    this.owners = new Set(shown.map(this.ownerOf)).size;
    this.tools.hidden = !!this.view;
    this.heading.textContent = views[this.view].label;
    if (this.page.isConnected) document.title = this.heading.textContent;
    this.list.replaceChildren(shown.length ? h('div', { class: 'rows', role: 'table', 'aria-label': this.heading.textContent }, this.headers(), shown.map((campaign) => this.row(campaign)))
      : h('p', { class: 'none' }, views[this.view].empty));
    if (focused) this.list.querySelector(`[data-campaign="${focused}"] a`)?.focus();
  }

  headers() {
    return h('div', { role: 'row', class: 'headers' }, h('span', { 'aria-hidden': 'true' }), header('Name'), header('Platforms', 'platforms'),
      header('Previews', 'thumbs'), header(this.view === '#competitors' ? 'Evidence' : 'Status'), header(this.view === '#competitors' ? 'Latest signal' : 'Last changed', 'day'), h('span', { role: 'columnheader', 'aria-label': 'Rename' }));
  }

  row(campaign) {
    const [state, label, share] = standing(campaign);
    const changes = campaign.creative_counts;
    const activity = changes && [['kept', 'kept'], ['dropped', 'dropped'], ['resumed', 'resumed'], ['new_variations', 'added']]
      .filter(([key]) => changes[key]).map(([key, title]) => changes[key] + ' ' + title).join(' · ');
    const link = h('a', { href: `/campaigns/${campaign.board_id}` }, campaign.name);
    const name = h('span', { class: 'name', role: 'cell' }, link, (this.owners > 1 || campaign.kind === 'proposal') && h('small', {}, this.ownerOf(campaign)),
      this.view === '#past' && campaign.results?.map(result => h('small', { class: 'past-result' }, result)),
      campaign.tracking && h('small', { class: 'tracking-state ' + campaign.tracking }, 'Tracking · ' + trackingLabel(campaign.tracking)));
    const edit = h('button', { type: 'button', class: 'tool', 'aria-label': `Rename ${campaign.name}`, title: 'Rename', onclick: () => {
      this.renaming = true;
      const field = nameField(campaign.name, (next) => this.rename(campaign, next));
      name.replaceChildren(field);
      field.select();
    } }, icon('edit'));
    return h('div', { role: 'row', 'data-campaign': campaign.board_id }, progress(state === 'copy-approved' ? 'approved' : state, share), name,
      h('small', { class: 'platforms', role: 'cell' }, campaign.platforms.join(', ')),
      h('span', { class: 'thumbs', role: 'cell' }, campaign.kind === 'proposal' && !campaign.media.length && h('small', {}, 'Ad + landing page'), campaign.media.map(({ id, type }) => type && thumb(`/api/media/${id}`, type))),
      h('small', { class: `standing ${state}${this.view ? "" : " campaign-status"}`, role: 'cell' }, label,
        activity && h('span', { class: 'movement' }, activity)), h('small', { class: 'day', role: 'cell' }, campaign.competitor_of ? day(campaign.latest_signal && campaign.latest_signal + 'T12:00:00') || '—' : day(campaign.updated_at)), h('span', { role: 'cell' }, edit));
  }

  async rename(campaign, name) {
    let problem = '';
    if (name) {
      campaign.name = name;
      await this.request(`/campaigns/${campaign.board_id}`, { method: 'PATCH', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ name }) })
        .catch((error) => { problem = error.message; });
    }
    this.renaming = false;
    this.render();
    await this.load().catch((error) => { problem = error.message; });
    if (problem) this.notice.textContent = problem;
  }

  /** Arrow keys move between campaigns, and Enter opens the one in focus. */
  move(event) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step || event.target.matches('input')) return;
    const links = [...this.list.querySelectorAll('.rows a')];
    const at = links.indexOf(event.target.closest('[data-campaign]')?.querySelector('a'));
    links[at + step]?.focus();
    event.preventDefault();
  }
}
