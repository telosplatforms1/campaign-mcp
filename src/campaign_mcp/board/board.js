import { h, icon } from './dom.js';
import { check, closestRatio, length, list, ratioOf, textOf } from './checks.js';
import { draw } from './templates.js';

const statusNames = { approved: 'Approved', changes_requested: 'Changes requested' };
const still = matchMedia('(prefers-reduced-motion: reduce)');
const narrow = matchMedia('(max-width: 1080px)');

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
    this.pending = new Map();
    this.saving = Promise.resolve(true);
    this.attachShadow({ mode: 'open' }).append(
      h('link', { rel: 'stylesheet', href: new URL('./board.css', import.meta.url).href }),
      this.page = h('div', { class: 'page' }, h('p', { class: 'status', role: 'status' }, 'Loading…')),
    );
    this.load();
  }

  async request(path, options) {
    const response = await fetch(`${this.api}${path}`, options);
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw Object.assign(new Error(result.error || 'The board could not be reached. Ask for a new link in your conversation.'), { changed: response.status === 409 });
    }
    return result;
  }

  send(path, method, body) {
    return this.request(`/boards/${this.boardId}${path}`, {
      method, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ expected_revision: this.data.revision, ...body }),
    });
  }

  async load() {
    try {
      if (!this.boardId) return this.renderIndex((await this.request('/boards')).boards);
      const [{ placements }, data] = await Promise.all([this.request('/placements'), this.request(`/boards/${this.boardId}`)]);
      this.placements = new Map(placements.map((spec) => [spec.key, spec]));
      this.data = data;
      this.selected = data.board.items[0]?.id;
      this.page.replaceChildren(
        this.heading = h('h1', { class: 'hidden' }),
        h('header', { class: 'side-bar' }, this.nav = h('nav', { class: 'nav', 'aria-label': 'Platforms' }),
          h('p', { class: 'approximate' }, 'Previews are approximate.')),
        this.bar = h('div', { class: 'bar' }), this.picker = h('div', { class: 'picker', popover: 'auto', role: 'group', 'aria-label': 'Where this campaign launches', onbeforetoggle: () => this.placePicker() }),
        this.grid = h('main', { class: 'grid' }), this.panel = h('aside', { class: 'panel', 'aria-label': 'Selected placement', onfocusin: () => this.showCard() }),
      );
      this.render();
      this.watch = setInterval(() => this.refresh(), 3000);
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

  /** What the campaign launches. Skipped items stay on the board so they can come back. */
  get launching() { return this.items.filter((item) => item.status !== 'skipped'); }

  spec(item) { return this.placements.get(item.placement); }

  mediaOf(item) { return item.media_ids.map((id) => ({ id, ...this.data.media[id], info: this.info(id) })); }

  problems(item) { return check(this.spec(item), this.mediaOf(item)); }

  /** Measure a file once, then redraw whatever uses it. */
  info(id) {
    if (!this.infos.has(id)) {
      this.infos.set(id, null);
      const video = this.data.media[id]?.type === 'video';
      const probe = document.createElement(video ? 'video' : 'img');
      const done = (info) => {
        this.infos.set(id, info);
        this.items.filter((item) => item.media_ids.includes(id)).forEach((item) => this.renderCard(item));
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

  // Changing the board

  /** Show the user's change at once, then save it shortly after they stop. */
  change(item, { text, media_ids }) {
    const waiting = this.pending.get(item.id) || {};
    if (text) waiting.text = { ...waiting.text, ...text };
    if (media_ids) waiting.media_ids = media_ids;
    this.pending.set(item.id, waiting);
    this.applyPending();
    this.renderCard(item);
    this.renderBar();
    this.verdict.replaceWith(this.verdict = this.renderDecision(item));
    if (media_ids) this.renderPanel();
    this.say('Saving…');
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.save(), media_ids ? 0 : 700);
  }

  applyPending() {
    for (const [id, waiting] of this.pending) {
      const item = this.items.find((one) => one.id === id);
      if (!item) continue;
      Object.assign(item.text, waiting.text);
      if (waiting.media_ids) item.media_ids = waiting.media_ids;
      Object.assign(item, { status: 'proposed', note: '' });
    }
  }

  adopt(data) { this.data = data; this.applyPending(); }

  /** Save in order. Resolves to false when someone else changed the board first. */
  save() {
    clearTimeout(this.timer);
    return this.saving = this.saving.then(async () => {
      let current = true;
      while (this.pending.size) {
        const [id, waiting] = this.pending.entries().next().value;
        this.pending.delete(id);
        try {
          this.adopt(await this.send(`/items/${id}`, 'PATCH', waiting));
        } catch (error) {
          if (!error.changed) { await this.reload(error.message); return false; }
          current = false;
          const latest = await this.request(`/boards/${this.boardId}`);
          // The user's words still apply to a newer board. A list of media may not.
          if (waiting.text && !waiting.media_ids && latest.board.items.some((item) => item.id === id)) this.pending.set(id, { text: { ...waiting.text, ...this.pending.get(id)?.text } });
          this.adopt(latest);
          this.render();
          this.say(this.pending.size ? 'The board was updated while you were typing.' : 'The board was updated first, so that change was not saved. Check it and try again.');
        }
      }
      if (current) this.say('Saved');
      return current;
    }).catch((error) => { this.say(error.message); return false; });
  }

  async reload(message) {
    this.adopt(await this.request(`/boards/${this.boardId}`));
    this.render();
    this.say(message);
  }

  async decide(items, status, note = '') {
    if (!await this.save()) return;
    try {
      this.adopt(await this.send('/decision', 'POST', { item_ids: items.map((item) => item.id), status, note }));
      this.render();
      const names = new Set(items.map((item) => this.nameOf(item)));
      if (status === 'skipped') this.say(`${names.size === 1 ? [...names][0] : `${names.size} placements`} won't launch. Change this under Placements.`);
      else this.say(this.launching.every((item) => item.status !== 'proposed') ? 'All reviewed. Go back to your conversation to continue.' : 'Saved');
    } catch (error) {
      if (error.changed) await this.reload('The board was updated before your decision was saved. Review it and decide again.');
      else this.say(error.message);
    }
  }

  /** Pick up the assistant's new graphics without a reload. */
  async refresh() {
    if (document.hidden || this.pending.size || this.busy) return;
    const { revision } = this.data;
    const latest = await this.request(`/boards/${this.boardId}`).catch((error) => ({ error }));
    if (latest.error) return this.say(latest.error.message);
    if (this.pending.size || this.busy || revision !== this.data.revision || latest.revision === revision) return;
    this.adopt(latest);
    this.render();
    this.say('Updated from your conversation');
  }

  async addFiles(item, files, replaceAt) {
    if (!files.length) return;
    if (files.some((file) => file.size > 200 * 1024 * 1024)) return this.say('Use files of 200 MiB or smaller.');
    const spec = this.spec(item);
    this.busy = true;
    this.say(files.length > 1 ? `Adding ${files.length} files…` : 'Adding the file…');
    try {
      const added = [];
      for (const file of files) {
        const { media_id, ...media } = await this.request('/media', { method: 'POST', body: file });
        this.data.media[media_id] = media;
        added.push(media_id);
      }
      const current = this.items.find((one) => one.id === item.id);
      const ids = [...current.media_ids];
      if (replaceAt !== undefined) ids.splice(replaceAt, 1, ...added);
      else if (spec.media.max_items === 1) ids.splice(0, ids.length, added.at(-1));
      else ids.push(...added);
      this.change(current, { media_ids: ids });
    } catch (error) {
      this.say(error.message);
    } finally {
      this.busy = false;
    }
  }

  say(message) { if (this.notice) this.notice.textContent = message; }

  disconnectedCallback() { clearInterval(this.watch); }

  // Drawing

  render() {
    if (!this.visible().length) this.platform = 'All';
    if (!this.visible().some((item) => item.id === this.selected)) {
      this.selected = this.visible()[0]?.id;
      this.focusItem(false);
    }
    this.renderBar();
    this.renderNav();
    this.renderPicker();
    this.grid.replaceChildren(...this.launching.length ? this.visible().map((item) => this.card(item))
      : [h('div', { class: 'empty-grid' }, h('p', {}, 'Nothing is set to launch.'), h('button', { type: 'button', class: 'solid', onclick: () => this.picker.showPopover() }, 'Choose placements'))]);
    this.renderPanel();
  }

  nameOf(item) { const { platform, name } = this.spec(item); return `${platform} ${name.toLowerCase()}`; }

  visible() { return this.launching.filter((item) => this.platform === 'All' || this.spec(item).platform === this.platform); }

  renderBar() {
    const { board } = this.data;
    const ready = this.items.filter((item) => item.status === 'proposed' && item.media_ids.length >= this.spec(item).media.min_items);
    this.notice ||= h('span', { class: 'notice', role: 'status' });
    const choice = (label, options, current, pick) => h('div', { class: 'choice', role: 'group', 'aria-label': label },
      options.map(([value, name]) => h('button', { type: 'button', 'aria-pressed': String(value === current), onclick: () => pick(value) }, name)));
    this.heading.textContent = document.title = board.name;
    this.bar.replaceChildren(...[
      this.opener = h('button', { type: 'button', class: 'plain opener', popoverTargetElement: this.picker }, 'Placements', icon('open')),
      choice('Screen', [['mobile', 'Mobile'], ['desktop', 'Desktop']], this.surface, (value) => { this.surface = value; this.render(); }),
      choice('Appearance', [['light', 'Light'], ['dark', 'Dark']], this.theme, (value) => { this.theme = value; this.render(); }),
      this.surface === 'mobile' && h('label', { class: 'switch' }, h('input', { type: 'checkbox', checked: this.zones, onchange: (event) => { this.zones = event.target.checked; this.render(); } }), 'Safe areas'),
      this.notice,
      ready.length ? h('button', { type: 'button', class: 'plain', onclick: () => this.decide(ready, 'approved') }, ready.length === 1 ? 'Approve the last one' : `Approve all ${ready.length}`) : null,
    ].filter(Boolean));
  }

  renderNav() {
    const platforms = [...new Set(this.launching.map((item) => this.spec(item).platform))];
    this.nav.replaceChildren(...['All', ...platforms].map((platform) => {
      return h('button', { type: 'button', 'aria-pressed': String(platform === this.platform), onclick: () => {
        this.platform = platform;
        this.render();
        this.listScroll = 0;
        this.focusItem(false);
      } }, platform === 'All' ? 'All platforms' : platform);
    }));
  }

  /** One box for each platform and format. Several versions of a format turn on and off together. */
  renderPicker() {
    const focused = this.shadowRoot.activeElement?.dataset.pick;
    const groups = new Map();
    for (const item of this.items) {
      const { platform } = this.spec(item);
      if (!groups.has(platform)) groups.set(platform, new Map());
      groups.get(platform).set(item.placement, [...groups.get(platform).get(item.placement) || [], item]);
    }
    const box = (key, label, items) => {
      const on = items.filter((item) => item.status !== 'skipped');
      const input = h('input', { type: 'checkbox', 'data-pick': key, checked: on.length > 0, onchange: () => {
        if (input.checked) this.decide(items.filter((item) => item.status === 'skipped'), 'proposed');
        else this.decide(on, 'skipped');
      } });
      input.indeterminate = on.length > 0 && on.length < items.length;
      return h('label', {}, input, label);
    };
    this.picker.replaceChildren(h('p', {}, 'Where this campaign launches'), ...[...groups].map(([platform, formats]) => h('fieldset', {},
      box(platform, h('strong', {}, formats.size > 1 ? platform : this.nameOf([...formats.values()][0][0])), [...formats.values()].flat()),
      formats.size > 1 && h('div', {}, [...formats].map(([key, items]) => box(key, this.placements.get(key).name, items))))));
    if (focused) this.picker.querySelector(`[data-pick="${focused}"]`)?.focus();
  }

  placePicker() {
    const { left, bottom } = this.opener.getBoundingClientRect();
    this.picker.style.left = `${left}px`;
    this.picker.style.top = `${bottom + 8}px`;
    this.picker.style.maxHeight = `${Math.max(240, innerHeight - bottom - 24)}px`;
  }

  card(item) {
    const spec = this.spec(item);
    const surface = spec.surfaces.includes(this.surface) ? this.surface : spec.surfaces[0];
    const select = () => this.select(item.id);
    return h('article', { class: `card on-${surface}`, 'data-item': item.id, 'aria-current': item.id === this.selected ? 'true' : null, onclick: select },
      h('header', {}, h('button', { type: 'button', class: 'name' }, this.nameOf(item)),
        statusNames[item.status] ? h('span', { class: `state ${item.status}` }, item.status === 'approved' ? icon('check') : null, statusNames[item.status]) : null,
        h('button', { type: 'button', class: 'add open' }, 'Edit'),
        h('p', {}, [spec.create ? 'Can create' : 'Preview only', surface !== this.surface && 'Phones only'].filter(Boolean).join(' · '))),
      h('div', { class: 'ring' }, h('div', { class: 'stage', style: { 'color-scheme': this.theme } }, draw(this.context(item, spec, surface)))));
  }

  renderCard(item) {
    this.grid?.querySelector(`[data-item="${item.id}"]`)?.replaceWith(this.card(item));
  }

  select(id) {
    if (id !== this.selected) {
      this.selected = id;
      for (const card of this.grid.children) {
        if (card.dataset.item === id) card.setAttribute('aria-current', 'true'); else card.removeAttribute('aria-current');
      }
      this.renderPanel();
    }
    this.focusItem(true);
  }

  /** Where the window is too narrow for every column, show either all placements or one beside its controls. */
  focusItem(on) {
    if (this.page.classList.contains('focused') === on) return;
    if (on) this.listScroll = scrollY;
    this.page.classList.toggle('focused', on);
    if (narrow.matches) scrollTo(0, on ? 0 : this.listScroll);
  }

  /** Keep the drawing in sight while its controls are in use. */
  showCard() { if (!narrow.matches) this.grid.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest' }); }

  context(item, spec, surface) {
    const { board } = this.data;
    const media = this.mediaOf(item);
    if (!this.views.has(item.id)) this.views.set(item.id, { mix: 0, slide: 0 });
    const kept = this.views.get(item.id);
    return { spec, board, text: textOf(board, item), media, surface, view: {
      showZones: this.zones && this.surface === 'mobile', mix: kept.mix, slide: kept.slide,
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
      frame.append(h('span', {}, { video: 'No video yet', any: 'No image or video yet' }[spec.media.type] || 'No image yet'));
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
    if (!item) return this.panel.replaceChildren('');
    const spec = this.spec(item);
    this.panel.replaceChildren(
      h('button', { type: 'button', class: 'add return', onclick: () => this.focusItem(false) }, icon('back'), 'All placements'),
      h('div', { class: 'heading' }, h('h2', {}, this.nameOf(item)),
        h('button', { type: 'button', class: 'add', onclick: () => this.decide([item], 'skipped') }, 'Don’t launch')),
      this.verdict = this.renderDecision(item),
      this.fields(item, spec),
      h('p', { class: 'quiet source' }, spec.notes, ' ', h('a', { href: spec.source, target: '_blank', rel: 'noreferrer' }, `${spec.platform}'s published limits`), `, checked ${spec.checked}.`),
    );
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

  renderDecision(item) {
    const asking = h('form', { class: 'asking', hidden: true, onsubmit: (event) => {
      event.preventDefault();
      this.decide([item], 'changes_requested', note.value.trim());
    } });
    const note = h('textarea', { rows: 3, maxLength: 2000, 'aria-label': 'What should change?', placeholder: 'What should change?' });
    asking.append(note, h('button', { type: 'submit', class: 'solid' }, 'Send request'));
    return h('section', { class: 'decision' },
      item.status === 'changes_requested' ? h('p', { class: 'asked' }, h('strong', {}, 'You asked for changes'), item.note ? `: ${item.note}` : '') : null,
      h('div', { class: 'buttons' },
        item.status === 'approved' ? h('p', { class: 'good' }, icon('check'), 'Approved')
          : h('button', { type: 'button', class: 'solid', onclick: () => this.decide([item], 'approved') }, 'Approve'),
        h('button', { type: 'button', class: 'plain', onclick: () => { asking.hidden = !asking.hidden; if (!asking.hidden) note.focus(); } }, 'Request changes')),
      asking);
  }

  fields(item, spec) {
    return h('div', { class: 'fields' }, spec.media.type === 'none' ? null : this.mediaEditor(item, spec),
      Object.entries(spec.text).filter(([, rule]) => !rule.per_item).map(([field, rule]) => (rule.count ? this.listField(item, field, rule) : this.textField(item, field, rule))));
  }

  /** One labelled box with a live count against the platform's limit. */
  box(rule, value, label, store) {
    const limit = rule.max || rule.show;
    const counter = h('small', { class: 'count' });
    const count = (text) => { counter.textContent = limit ? `${length(text)}/${limit}` : ''; counter.classList.toggle('over', Boolean(limit) && length(text) > limit); };
    count(value);
    const input = h(limit > 60 ? 'textarea' : 'input', { 'aria-label': label, ...(limit > 60 ? { rows: limit > 110 ? 4 : 2 } : { type: 'text' }),
      oninput: () => { count(input.value); store(input.value); }, onblur: () => { if (this.pending.size) this.save(); } });
    input.value = value;
    return { input, counter };
  }

  textField(item, field, rule) {
    const { input, counter } = this.box(rule, list(textOf(this.data.board, item)[field]).join(' '), rule.label, (value) => this.edit(item, { [field]: value }));
    return h('div', { class: 'field' }, h('div', { class: 'label' }, h('span', {}, rule.label), counter), input);
  }

  listField(item, field, rule) {
    const values = [...list(textOf(this.data.board, item)[field])];
    const store = () => this.edit(item, { [field]: [...values] });
    const redraw = () => { store(); this.renderPanel(); };
    return h('div', { class: 'field' }, h('div', { class: 'label' }, h('span', {}, `${rule.label}s`), h('small', { class: values.length < rule.count[0] ? 'count over' : 'count' }, values.length < rule.count[0] ? `${values.length} of at least ${rule.count[0]}` : `${values.length} of up to ${rule.count[1]}`)),
      values.map((value, index) => {
        const { input, counter } = this.box(rule, value, `${rule.label} ${index + 1}`, (text) => { values[index] = text; store(); });
        return h('div', { class: 'row' }, input, counter, this.tool('remove', `Remove ${rule.label.toLowerCase()} ${index + 1}`, () => { values.splice(index, 1); redraw(); }));
      }),
      values.length < rule.count[1] ? h('button', { type: 'button', class: 'add', onclick: () => { values.push(''); redraw(); [...this.panel.querySelectorAll(`[aria-label="${rule.label} ${values.length}"]`)].at(-1)?.focus(); } }, `Add a ${rule.label.toLowerCase()}`) : null);
  }

  edit(item, text) { this.change(this.items.find((one) => one.id === item.id), { text }); }

  tool(name, label, onclick, disabled = false) {
    return h('button', { type: 'button', class: 'tool', 'aria-label': label, title: label, onclick, disabled }, icon(name));
  }

  mediaEditor(item, spec) {
    const files = this.mediaOf(item);
    const several = spec.media.max_items > 1;
    const perItem = Object.entries(spec.text).find(([, rule]) => rule.per_item);
    const captions = perItem ? list(textOf(this.data.board, item)[perItem[0]]) : [];
    const arrange = (ids, texts) => {
      if (perItem) this.edit(item, { [perItem[0]]: texts });
      this.change(this.items.find((one) => one.id === item.id), { media_ids: ids });
    };
    const move = (from, to) => {
      const swap = (values) => { const next = files.map((_, index) => values[index] ?? ''); next.splice(to, 0, next.splice(from, 1)[0]); return next; };
      arrange(swap(item.media_ids), swap(captions));
    };
    const picker = (label, replaceAt) => {
      const input = h('input', { type: 'file', hidden: true, accept: 'image/png,image/jpeg,video/mp4,video/quicktime,video/webm', multiple: several && replaceAt === undefined,
        onchange: () => this.addFiles(item, [...input.files], replaceAt) });
      return h('span', {}, input, h('button', { type: 'button', class: 'add', onclick: () => input.click() }, label));
    };
    const others = Object.entries(this.data.media).filter(([id, media]) => media && [media.type, 'any'].includes(spec.media.type) && !item.media_ids.includes(id) && id !== this.data.board.avatar_id);
    const drop = (index) => ({
      ondragover: (event) => { event.preventDefault(); event.stopPropagation(); event.currentTarget.classList.add('dropping'); },
      ondragleave: (event) => event.currentTarget.classList.remove('dropping'),
      ondrop: (event) => {
        event.preventDefault(); event.stopPropagation();
        event.currentTarget.classList.remove('dropping');
        this.addFiles(item, [...event.dataTransfer.files], index);
      },
    });
    return h('div', { class: 'field files', ...drop() },
      h('div', { class: 'label' }, h('span', {}, { video: 'Video', any: 'Image or video' }[spec.media.type] || (several ? 'Images' : 'Image')), h('small', {}, spec.media.ratios.join(', '))),
      this.problems(item).map((text) => h('p', { class: 'problem' }, text)),
      this.crops(item, spec),
      files.map((file, index) => {
        const caption = perItem && this.box(perItem[1], captions[index] || '', `${perItem[1].label} ${index + 1}`, (value) => {
          const next = files.map((_, at) => captions[at] || '');
          next[index] = value;
          captions.splice(0, captions.length, ...next);
          this.edit(item, { [perItem[0]]: next });
        });
        return h('div', { class: 'file', ...drop(index) },
          file.type === 'video' ? h('video', { src: `${this.mediaUrl(file.id)}#t=0.1`, muted: true, preload: 'metadata' }) : h('img', { src: this.mediaUrl(file.id), alt: `Image ${index + 1}` }),
          h('div', { class: 'file-main' }, caption ? h('div', { class: 'row' }, caption.input, caption.counter) : null,
            h('div', { class: 'tools' }, picker('Replace', index),
              several ? [this.tool('up', `Move image ${index + 1} earlier`, () => move(index, index - 1), index === 0),
                this.tool('down', `Move image ${index + 1} later`, () => move(index, index + 1), index === files.length - 1),
                this.tool('remove', `Remove image ${index + 1}`, () => arrange(item.media_ids.filter((_, at) => at !== index), captions.filter((_, at) => at !== index)))] : null)));
      }),
      files.length < spec.media.max_items ? h('div', { class: 'dropzone' }, picker({ video: 'Choose a video', any: 'Choose a file' }[spec.media.type] || (several ? 'Add images' : 'Choose an image')), h('small', {}, 'or drop files here')) : null,
      others.length ? h('div', { class: 'others' }, h('small', {}, 'On this board'), h('div', {}, others.slice(0, 12).map(([id, media], index) => h('button', { type: 'button', 'aria-label': `Use ${media.type} ${index + 1} from this board`,
        onclick: () => this.change(this.items.find((one) => one.id === item.id), { media_ids: several && files.length < spec.media.max_items ? [...item.media_ids, id] : [...item.media_ids.slice(0, -1), id] }) },
      media.type === 'video' ? h('video', { src: `${this.mediaUrl(id)}#t=0.1`, muted: true, preload: 'metadata' }) : h('img', { src: this.mediaUrl(id), alt: '' }))))) : null);
  }
}

customElements.define('creative-board', CreativeBoard);
