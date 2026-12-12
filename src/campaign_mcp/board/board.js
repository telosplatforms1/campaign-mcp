import { h, icon } from './dom.js';
import { check, closestRatio, length, list, ratioOf, textOf } from './checks.js';
import { templates } from './templates.js';

const statusNames = { proposed: 'To review', approved: 'Approved', changes_requested: 'Changes requested' };
const still = matchMedia('(prefers-reduced-motion: reduce)');

class CreativeBoard extends HTMLElement {
  connectedCallback() {
    if (this.shadowRoot) return;
    this.api = this.getAttribute('api') || '/api';
    this.boardId = this.getAttribute('board') || location.pathname.match(/\/boards\/([^/]+)/)?.[1];
    this.platform = 'All';
    this.surface = 'mobile';
    this.theme = 'light';
    this.zones = false;
    this.infos = new Map();
    this.players = new Map();
    this.views = new Map();
    this.attachShadow({ mode: 'open' }).append(
      h('link', { rel: 'stylesheet', href: new URL('./board.css', import.meta.url).href }),
      this.page = h('div', { class: 'page' }, h('p', { class: 'status', role: 'status' }, 'Loading…')),
    );
    this.load();
  }

  async request(path, options) {
    const response = await fetch(`${this.api}${path}`, options);
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || 'The board could not be reached. Ask for a new link in your conversation.');
    return result;
  }

  async load() {
    try {
      if (!this.boardId) return this.renderIndex((await this.request('/boards')).boards);
      const [{ placements }, data] = await Promise.all([this.request('/placements'), this.request(`/boards/${this.boardId}`)]);
      this.placements = new Map(placements.map((spec) => [spec.key, spec]));
      this.data = data;
      this.selected = data.board.items[0]?.id;
      this.page.replaceChildren(
        this.bar = h('header', { class: 'bar' }), this.nav = h('nav', { class: 'nav', 'aria-label': 'Platforms' }),
        this.grid = h('main', { class: 'grid' }), this.panel = h('aside', { class: 'panel', 'aria-label': 'Selected placement' }),
      );
      this.render();
    } catch (error) {
      this.page.replaceChildren(h('p', { class: 'status', role: 'alert' }, error.message));
    }
  }

  renderIndex(boards) {
    this.page.replaceChildren(h('section', { class: 'index' }, h('h1', {}, 'Creative boards'),
      boards.length ? h('ul', {}, boards.map((board) => h('li', {}, h('a', { href: `/boards/${board.board_id}` }, board.name),
        h('small', {}, `${board.brand} · ${board.approved} of ${board.items} approved`))))
        : h('p', {}, 'No boards yet. Start a campaign in your conversation to make one.')));
  }

  // Reading the board

  get items() { return this.data.board.items; }

  spec(item) { return this.placements.get(item.placement); }

  mediaOf(item) { return item.media_ids.map((id) => ({ id, ...this.data.media[id], info: this.info(id) })); }

  warnings(item) { return check(this.spec(item), textOf(this.data.board, item), this.mediaOf(item)); }

  /** Measure a file once, then redraw whatever uses it. */
  info(id) {
    if (!this.infos.has(id)) {
      this.infos.set(id, null);
      const video = this.data.media[id]?.type === 'video';
      const probe = document.createElement(video ? 'video' : 'img');
      const done = (info) => {
        this.infos.set(id, info);
        this.items.filter((item) => item.media_ids.includes(id)).forEach((item) => this.renderCard(item));
        this.renderNav();
        if (this.current?.media_ids.includes(id)) this.renderPanel();
      };
      probe.addEventListener(video ? 'loadedmetadata' : 'load', () => done(video
        ? { width: probe.videoWidth, height: probe.videoHeight, duration: probe.duration }
        : { width: probe.naturalWidth, height: probe.naturalHeight }));
      probe.addEventListener('error', () => done({ failed: true }));
      probe.src = this.mediaUrl(id);
    }
    return this.infos.get(id);
  }

  mediaUrl(id) { return `${this.api}/media/${id}`; }

  get current() { return this.items.find((item) => item.id === this.selected); }

  // Drawing

  render() {
    this.renderBar();
    this.renderNav();
    this.grid.replaceChildren(...this.visible().map((item) => this.card(item)));
    this.renderPanel();
  }

  visible() { return this.items.filter((item) => this.platform === 'All' || this.spec(item).platform === this.platform); }

  renderBar() {
    const { board } = this.data;
    const approved = this.items.filter((item) => item.status === 'approved').length;
    const choice = (label, options, current, pick) => h('div', { class: 'choice', role: 'group', 'aria-label': label },
      options.map(([value, name]) => h('button', { type: 'button', 'aria-pressed': String(value === current), onclick: () => pick(value) }, name)));
    this.bar.replaceChildren(
      h('div', { class: 'title' }, h('h1', {}, board.name), h('small', {}, `${board.brand} · ${approved} of ${this.items.length} approved`)),
      choice('Screen', [['mobile', 'Mobile'], ['desktop', 'Desktop']], this.surface, (value) => { this.surface = value; this.render(); }),
      choice('Appearance', [['light', 'Light'], ['dark', 'Dark']], this.theme, (value) => { this.theme = value; this.render(); }),
      h('label', { class: 'switch' }, h('input', { type: 'checkbox', checked: this.zones, onchange: (event) => { this.zones = event.target.checked; this.render(); } }), 'Safe areas'),
    );
  }

  renderNav() {
    const platforms = [...new Set(this.items.map((item) => this.spec(item).platform))];
    this.nav.replaceChildren(...['All', ...platforms].map((platform) => {
      const items = this.items.filter((item) => platform === 'All' || this.spec(item).platform === platform);
      const flagged = items.filter((item) => this.warnings(item).length).length;
      return h('button', { type: 'button', 'aria-pressed': String(platform === this.platform), onclick: () => {
        this.platform = platform;
        if (!this.visible().some((item) => item.id === this.selected)) this.selected = this.visible()[0]?.id;
        this.render();
      } }, h('span', {}, platform === 'All' ? 'All platforms' : platform),
      flagged ? h('span', { class: 'flag', title: `${flagged} to check` }, flagged) : null);
    }));
  }

  card(item) {
    const spec = this.spec(item);
    const surface = spec.surfaces.includes(this.surface) ? this.surface : spec.surfaces[0];
    const warnings = this.warnings(item);
    const select = () => this.select(item.id);
    return h('article', { class: `card on-${surface}`, 'data-item': item.id, 'aria-current': item.id === this.selected ? 'true' : null, onclick: select },
      h('header', {}, h('button', { type: 'button', class: 'name' }, `${spec.platform} ${spec.name.toLowerCase()}`,
        h('small', {}, spec.create ? 'Can create' : 'Preview only')),
        h('span', { class: `state ${item.status}` }, statusNames[item.status])),
      h('div', { class: 'stage', style: { 'color-scheme': this.theme } }, templates[spec.template](this.context(item, spec, surface))),
      h('footer', {}, h('small', {}, 'Approximate preview'),
        warnings.length ? h('span', { class: 'flag' }, `${warnings.length} to check`) : null));
  }

  renderCard(item) {
    this.grid?.querySelector(`[data-item="${item.id}"]`)?.replaceWith(this.card(item));
  }

  select(id) {
    if (id === this.selected) return;
    this.selected = id;
    for (const card of this.grid.children) {
      if (card.dataset.item === id) card.setAttribute('aria-current', 'true'); else card.removeAttribute('aria-current');
    }
    this.renderPanel();
  }

  context(item, spec, surface) {
    const { board } = this.data;
    const media = this.mediaOf(item);
    if (!this.views.has(item.id)) this.views.set(item.id, { mix: 0, slide: 0 });
    const kept = this.views.get(item.id);
    return { spec, board, text: textOf(board, item), media, surface, view: {
      showZones: this.zones, mix: kept.mix, slide: kept.slide,
      info: (index) => media[index]?.info,
      avatar: () => (board.avatar_id ? h('img', { src: this.mediaUrl(board.avatar_id), alt: '' }) : null),
      keepSlide: (position) => { kept.slide = position; },
      nextMix: () => { kept.mix += 1; this.renderCard(item); },
      media: (index, options) => this.frame(item, spec, media[index], index, options),
    } };
  }

  /** One file in its frame. Players survive redraws so a video does not restart while text changes. */
  frame(item, spec, file, index, { ratio, fit, sound, copy = '' }) {
    const frame = h('div', { class: `media ${fit}`, style: { 'aspect-ratio': ratio } });
    if (!file) {
      frame.classList.add('empty');
      frame.append(h('span', {}, spec.media.type === 'video' ? 'No video yet' : 'No image yet'));
    } else if (file.type === 'video') {
      const key = `${item.id}:${index}:${copy}:${file.id}`;
      let player = this.players.get(key);
      if (!player) {
        player = h('video', { src: this.mediaUrl(file.id), loop: true, playsInline: true, preload: 'auto' });
        player.muted = true;
        this.players.set(key, player);
      }
      frame.append(player);
      if (!still.matches) queueMicrotask(() => player.play().catch(() => {}));
      if (sound) {
        const toggle = h('button', { type: 'button', class: 'sound', onclick: (event) => {
          event.stopPropagation();
          player.muted = !player.muted;
          player.play().catch(() => {});
          draw();
        } });
        const draw = () => { toggle.replaceChildren(icon(player.muted ? 'muted' : 'sound')); toggle.setAttribute('aria-label', player.muted ? 'Play with sound' : 'Mute'); };
        draw();
        frame.append(toggle);
      }
    } else {
      frame.append(h('img', { src: this.mediaUrl(file.id), alt: `${spec.platform} ${spec.name.toLowerCase()} image ${index + 1}` }));
    }
    return frame;
  }

  renderPanel() {
    const item = this.current;
    if (!item) return this.panel.replaceChildren(h('p', {}, 'Choose a placement.'));
    const spec = this.spec(item);
    this.panel.replaceChildren(
      h('h2', {}, `${spec.platform} ${spec.name.toLowerCase()}`),
      h('p', { class: 'quiet' }, spec.create ? 'Distribution Factory can create this ad after a separate approval.' : 'Preview only. Post this one yourself.'),
      this.checks = this.renderChecks(item),
      this.crops(item, spec),
      this.fields(item, spec),
      h('p', { class: 'quiet' }, spec.notes, ' ', h('a', { href: spec.source, target: '_blank', rel: 'noreferrer' }, `${spec.platform}'s published limits`), `, checked ${spec.checked}.`),
    );
  }

  renderChecks(item) {
    const warnings = this.warnings(item);
    return h('div', { class: 'checks' }, warnings.length ? h('ul', {}, warnings.map((text) => h('li', {}, text))) : h('p', { class: 'good' }, 'Fits this placement.'));
  }

  /** The whole picture with the part the platform keeps left bright. */
  crops(item, spec) {
    return h('div', { class: 'crops' }, this.mediaOf(item).map((file, index) => {
      const ratio = closestRatio(spec, file.info);
      if (ratio.fits || file.type !== 'image' || !file.info?.width || ['vertical_video', 'story'].includes(spec.template)) return null;
      const actual = file.info.width / file.info.height;
      const kept = ratioOf(ratio.name) / actual;
      return h('figure', { class: 'crop' }, h('div', {}, h('img', { src: this.mediaUrl(file.id), alt: '' }),
        h('i', { style: { width: `${Math.min(1, kept) * 100}%`, height: `${Math.min(1, 1 / kept) * 100}%` } })),
      h('figcaption', {}, `${this.mediaOf(item).length > 1 ? `Image ${index + 1}: ` : ''}the bright part stays at ${ratio.name}`));
    }));
  }

  fields(item, spec) {
    const text = textOf(this.data.board, item);
    return h('dl', { class: 'fields' }, Object.entries(spec.text).map(([field, rule]) => [h('dt', {}, rule.label),
      (list(text[field]).length ? list(text[field]) : ['None']).map((value) => h('dd', {}, value, ' ', this.counter(rule, value)))]));
  }

  counter(rule, value) {
    const limit = rule.max || rule.show;
    return limit ? h('small', { class: length(value) > limit ? 'count over' : 'count' }, `${length(value)}/${limit}`) : null;
  }
}

customElements.define('creative-board', CreativeBoard);
