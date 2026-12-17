import { automation, statusLabel } from './autopilot.js';
import { sidebar } from './sidebar.js';
import { h, icon, progress } from './dom.js';

const day = (value) => value && new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });

/** The lists a campaign can be in, by the address that opens each one. */
const views = {
  '': { label: 'Campaigns', empty: 'Ask your assistant to start a campaign. It names it and adds it here, and the previews open when you click it.' },
  '#past': { label: 'Past ads' },
  '#competitors': { label: 'Competitor ads' },
};
const viewOf = ({ competitor_of, items, ran }) => competitor_of ? '#competitors' : items && ran === items ? '#past' : '';

/** Where a campaign stands, as its icon and the words beside it. */
function standing({ kind, status, items, ran, proposed, changes_requested, approved, with_signals }) {
  if (kind === 'proposal') return [status === 'approved' ? 'copy-approved' : status, statusLabel(status)];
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
    this.nav = h('div');
    const { shell, home } = sidebar(page, { extra: this.nav });
    this.home = home;
    const site = new URLSearchParams(location.hash.slice(1)).get('automation');
    const settings = automation(request, async message => { await this.load(); this.notice.textContent = message; }, site);
    this.filter = h('select', { 'aria-label': 'Filter by status', onchange: () => this.render() });
    this.tools = h('div', { class: 'workspace campaign-tools' }, this.filter, settings.trigger, settings.dialog);
    page.replaceChildren(shell,
      h('main', { class: 'campaigns' }, h('div', { class: 'title' }, this.heading = h('h1'), this.notice = h('span', { class: 'notice', role: 'status' }), this.tools),
        this.list = h('div', { onkeydown: (event) => this.move(event) })),
    );
    if (site) {
      history.replaceState(null, '', location.pathname);
      settings.open();
    }
  }

  async load() {
    const { campaigns } = await this.request('/campaigns');
    this.notice.textContent = '';
    if (this.renaming || JSON.stringify(campaigns) === JSON.stringify(this.campaigns) && this.list.hasChildNodes()) return;
    this.campaigns = campaigns;
    this.render();
  }

  render() {
    const focused = this.list.getRootNode().activeElement?.closest('[data-campaign]')?.dataset.campaign;
    const inView = (key) => this.campaigns.filter((campaign) => viewOf(campaign) === key);
    if (!inView(this.view).length) this.view = '';
    const all = inView(this.view);
    const states = new Map(all.map(c => [standing(c)[0], c.kind === 'proposal' ? statusLabel(c.status)
      : c.status === 'review' ? 'Awaiting review' : standing(c)[1]]));
    const selected = this.filter.value;
    this.filter.replaceChildren(h('option', { value: '' }, 'All statuses'),
      ...[...states].map(([key, label]) => h('option', { value: key }, label)));
    if (states.has(selected)) this.filter.value = selected;
    this.filter.hidden = states.size < 2;
    const shown = this.view || !this.filter.value ? all : all.filter(c => standing(c)[0] === this.filter.value);
    // A competitor's board is named after it, so what tells those apart is whose competitor it is.
    this.ownerOf = (campaign) => campaign.competitor_of || campaign.brand;
    this.owners = new Set(shown.map(this.ownerOf)).size;
    this.home.setAttribute('aria-current', this.view ? 'false' : 'page');
    this.nav.replaceChildren(...Object.entries(views).filter(([key]) => key && inView(key).length).map(([key, { label }]) =>
      h('button', { type: 'button', title: label, 'aria-label': label, 'aria-pressed': String(this.view === key), onclick: () => {
        this.view = key;
        history.replaceState(null, '', key);
        this.render();
      } }, icon(key === '#past' ? 'past' : 'compare'), h('span', {}, label))));
    this.tools.hidden = !!this.view;
    this.heading.textContent = document.title = views[this.view].label;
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
    const name = h('span', { class: 'name', role: 'cell' }, link, (this.owners > 1 || campaign.kind === 'proposal') && h('small', {}, this.ownerOf(campaign)));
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
