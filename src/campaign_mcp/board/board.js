import { livePanel } from './live.js';
import { editorSection, deliveryFields, placementPlan, spendSummary, setupMode } from './delivery.js';
import { mountCommunity } from './community.js';
import { wording } from './translation.js';
import { manualReview } from './manual.js';
import { instagramReview } from './instagram.js';
import { campaignDetail, landingDestination } from './autopilot.js';
import { sidebar, sections } from './sidebar.js';
import { h, icon } from './dom.js';
import { check, closestRatio, length, list, ratioOf, textOf } from './checks.js';
import { draw } from './templates.js';
import { CampaignList, header, nameField, thumb } from './campaigns.js';

const statusNames = { approved: 'Approved', changes_requested: 'Changes requested' };
const linkedinManualReview = 'Review LinkedIn ad details manually unless automated access is authorized.';
const delivery = {
  kept: 'Kept', dropped: 'Dropped', possibly_dropped: 'Possibly dropped', not_seen: 'Not seen',
  resumed: 'Resumed', paused: 'Paused', active: 'Seen', unknown: 'Unconfirmed',
};
const spanLabels = { provider: 'Reported span', active_as_of: 'Ad age at last active check', sample: 'Sample sightings', observations: 'Observed span' };
const durationText = (span) => spanLabels[span.kind] + ' · ' + span.days + (span.days === 1 ? ' day' : ' days');
const peerMetrics = {
  impressions: 'Impressions', search: 'Search impressions', youtube: 'YouTube impressions',
  reach: 'Reach', uk_reach: 'UK reach', appearances: 'Sample appearances', sightings: 'Sample sightings',
  views_per_person: 'Impressions per person', weeks_seen: 'Weeks seen',
};
function disclosure(label, hint, ...content) {
  return h('details', {},
    h('summary', {}, h('span', {}, label), hint && h('small', {}, hint), icon('downSmall')),
    h('div', { class: 'signal-body' }, content));
}

const dayCount = (value) => value + (String(value) === '1' ? ' day' : ' days');
const adCount = (n) => n + (n === 1 ? ' other ad' : ' other ads');

function peerReview(info) {
  if (!info.peer_comparisons?.length) return info.peer_gap && disclosure('Ad comparison', '', info.peer_gap);
  return disclosure('Ad comparison', '',
    info.peer_comparisons.map((p) => {
      const days = p.metric === 'days';
      const scale = days && Math.max(Number(p.value), Number(p.peer_median));
      const row = (label, value) => [
        h('span', {}, label), h('b', {}, days ? dayCount(value) : value),
        scale > 0 && h('div', { class: 'comparison-bar', 'aria-hidden': 'true', style: { width: 100 * Number(value) / scale + '%' } }),
      ];
      return h('section', { class: 'reading' },
        h('strong', {}, days ? spanLabels[p.kind] : peerMetrics[p.metric]),
        h('div', { class: 'comparison' }, row('This ad', p.value), row('Median of ' + adCount(p.peer_count), p.peer_median)),
        h('small', {}, [[p.lower, 'lower'], [p.higher, 'higher'], [p.equal, 'equal'], [p.overlap, 'overlapping']]
          .filter(([count]) => count).map(([count, label]) => count + ' ' + label).join(' · ')),
        h('small', {}, [p.scope, p.window].filter(Boolean).join(' · ')));
    }),
    h('small', {}, 'Same advertiser, placement and reporting scope. Budgets and audiences can differ.'));
}
const verdicts = {
  likely_performing: 'Performing well',
  likely_underperforming: 'Underperforming',
  still_testing: 'Still testing',
  insufficient_evidence: 'Insufficient evidence',
};
const tagLabels = {
  likely_performing: 'Strong',
  likely_underperforming: 'Weak',
  still_testing: 'Testing',
  insufficient_evidence: 'Unclear',
  stale: 'Review due',
  missing: 'Unrated',
};

function rating(assessment) {
  return assessment?.needs_review ? 'stale' : assessment?.verdict || 'missing';
}

function performanceTag(assessment) {
  const state = rating(assessment);
  const title = state === 'stale' ? 'Reassessment due. The previous rating is out of date.' :
    state === 'missing' ? 'No performance assessment yet.' :
    verdicts[state] + ' · ' + assessment.confidence + ' confidence — ' + assessment.reason;
  return h('span', { class: 'performance-tag ' + state, title, 'aria-label': title }, tagLabels[state]);
}

const still = matchMedia('(prefers-reduced-motion: reduce)');
const narrow = matchMedia('(max-width: 1080px)');

class CreativeBoard extends HTMLElement {
  connectedCallback() {
    if (!this.shadowRoot) {
      const page = h('div', { class: 'page', hidden: true });
      const reveal = () => { page.hidden = false; };
      this.attachShadow({ mode: 'open' }).append(
        h('link', { rel: 'stylesheet', href: new URL('./board.css', import.meta.url).href, onload: reveal, onerror: reveal }), page);
      this.navigation = sidebar(page, { section: this.section() });
      this.outlet = h('div');
      page.append(this.navigation.shell, this.outlet);
      page.addEventListener('click', event => {
        if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        const link = event.target.closest('a[href]');
        if (!link || link.target || link.hasAttribute('download') || link.origin !== location.origin) return;
        const path = link.pathname.slice(1);
        if (path && path !== 'haro/' && !Object.hasOwn(sections, path) && !/^campaigns(?:\/[^/]+)?$/.test(path)) return;
        event.preventDefault();
        if (link.href === location.href) return;
        history.pushState(null, '', link.href);
        this.navigate();
      });
      this.navigate = () => {
        this.view?.dispose();
        const key = this.section();
        // Detail pages get their parent from the response. Keep the previous highlight until then.
        if (!location.pathname.startsWith('/campaigns/')) this.navigation.highlight(key);
        const boardId = this.getAttribute('board') || location.pathname.match(/^\/campaigns\/([^/]+)/)?.[1];
        const route = h('div', { class: 'route listing' }, h('p', { class: 'status', role: 'status' }, 'Loading…'));
        this.outlet.replaceWith(route);
        this.outlet = route;
        window.scrollTo(0, 0);
        if (key === 'community') {
          this.view = null;
          this.community ??= mountCommunity();
          route.replaceChildren(this.community);
          document.title = 'Community Answers · Distribution Factory';
          return;
        }
        if (key === 'haro/') {
          document.title = 'HARO inbox · Distribution Factory';
          // Keep private drafts in memory for this tab, including while visiting other reports.
          if (!this.reader) {
            this.reader = h('div', { class: 'reader' });
            this.loadReader(this.reader);
          }
          route.replaceChildren(this.reader);
          this.view = null;
          return;
        }
        this.view = new BoardView(route, this.getAttribute('api') || '/api', boardId, this.navigation);
        this.view.load(key);
      };
    }
    window.addEventListener('popstate', this.navigate);
    this.navigate();
  }

  section() {
    if (this.hasAttribute('board') || location.pathname.startsWith('/campaigns/')) return 'campaigns';
    if (location.pathname !== '/') return location.pathname.slice(1);
    if (Object.hasOwn(sections, location.hash)) return location.hash;
    return new URLSearchParams(location.hash.slice(1)).has('automation') ? 'campaigns' : 'performance';
  }

  async loadReader(host) {
    const root = host.attachShadow({ mode: 'open' });
    try {
      const [response, { mountInbox }] = await Promise.all([
        fetch('/haro/reader.html'), import('/haro/app.js'),
        new Promise((resolve, reject) => document.head.append(h('script', {
          src: '/haro/topics.js', onload: resolve, onerror: () => reject(new Error('Could not load topic matching.')),
        }))),
      ]);
      if (!response.ok) throw new Error('Could not load the inbox.');
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      root.append(h('link', { rel: 'stylesheet', href: '/haro/app.css' }), ...doc.body.children);
      mountInbox(root);
    } catch (error) {
      root.replaceChildren(h('p', { role: 'alert' }, error.message));
      this.reader = null;
    }
  }

  disconnectedCallback() {
    window.removeEventListener('popstate', this.navigate);
    this.view?.dispose();
  }
}

// One controller per visit. Late responses can only update their own detached route.
class BoardView {
  constructor(page, api, boardId, navigation) {
    Object.assign(this, { page, api, boardId, navigation });
    this.selectedPlatforms = null;
    this.ratingFilter = 'all';
    this.creativeFilter = 'all';
    this.layout = localStorage.getItem('layout') || 'grid';
    this.surface = 'mobile';
    this.theme = 'light';
    this.zones = false;
    this.infos = new Map();
    this.players = new Map();
    this.views = new Map();
    this.translations = new Map();
    this.pending = new Map();
    this.saving = Promise.resolve(true);
  }

  async request(path, options) {
    let response;
    try { response = await fetch(`${this.api}${path}`, options); }
    catch {
      if (path === '/targeting') throw new Error('Targeting lookup unavailable.');
      this.offline = true;
      throw new Error('DF is disconnected. Reopen this campaign from a fresh DF link. Check unsaved changes.');
    }
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw Object.assign(new Error(result.error || 'This page could not be reached. Ask for a new link in your conversation.'), { changed: response.status === 409 });
    }
    return result;
  }

  send(path, method, body) {
    return this.request(`/campaigns/${this.boardId}${path}`, {
      method, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ expected_revision: this.data.revision, ...body }),
    });
  }

  async load(section) {
    try {
      if (section === 'connectors') {
        const { connectors } = await import('./connectors.js');
        if (!this.page.isConnected) return;
        return await connectors(this.page, (options, path = '') => this.request('/connectors' + path, options));
      }
      if (!section.startsWith('#') && Object.hasOwn(sections, section)) {
        const { workspace } = await import('./workspace.js');
        if (!this.page.isConnected) return;
        return await workspace(this.page, section, (path, options) => this.request('/workspace/' + path, options));
      }
      if (!this.boardId) {
        const list = new CampaignList(this.page, (path, options) => this.request(path, options));
        this.watch = setInterval(() => document.hidden || list.load().catch((error) => { list.notice.textContent = error.message; }), 3000);
        return await list.load();
      }
      const [{ placements, translation_clients, spend_plans, spend_schedules, immediate_start, country_codes, provider_drafts, targeting_defaults }, data] = await Promise.all([this.request('/placements'), this.request(`/campaigns/${this.boardId}`)]);
      if (!this.page.isConnected) return;
      this.spendPlans = spend_plans;
      this.spendSchedules = spend_schedules;
      this.immediateStart = immediate_start;
      this.providerDrafts = provider_drafts;
      this.targetingDefaults = targeting_defaults;
      this.countryCodes = country_codes;
      this.translationClients = translation_clients;
      this.placements = new Map(placements.map((spec) => [spec.key, spec]));
      if (data.kind === 'proposal') {
        this.navigation.highlight(data.campaign.status === 'ended' ? '#past' : 'campaigns');
        this.watch = campaignDetail(this.page, (path, options) => this.request(path, options), data, this.placements,
          (current, item) => {
            this.data = current;
            return h('div', { class: 'on-mobile', 'data-item': item.id }, this.drawing(item));
          });
        return;
      }
      this.data = data;
      this.aggregate = data.kind === 'strong_ads';
      this.selected = data.board.items[0]?.id;
      this.page.classList.remove('listing');
      this.navigation.highlight(data.board.competitor_of ? '#competitors' :
        this.launching.length && this.launching.every(item => item.status === 'ran') ? '#past' : 'campaigns');
      this.platformPicker = h('div', { class: 'picker', popover: 'auto', role: 'group', 'aria-label': 'Platforms',
        onbeforetoggle: () => this.placePicker(this.platformPicker, this.platformOpener) });
      this.platformOpener = h('button', { type: 'button', class: 'dropdown-trigger', popoverTargetElement: this.platformPicker },
        this.platformLabel = h('span', {}, 'Platforms'), icon('open'));
      this.page.replaceChildren(
        h('div', { class: 'bar' }, h('div', { class: 'campaign-title' },
          h('div', { class: 'title' },
            this.aggregate && h('a', { href: '/#competitors', 'aria-label': 'All competitor boards' }, icon('back')),
            this.heading = h('h1', { class: this.aggregate ? '' : 'hidden' }),
            !this.aggregate && (this.named = nameField(data.board.name, (name) => name && this.rename(name))),
            data.landing && h('a', {href: data.landing.preview_path, target: '_blank', rel: 'noopener'}, 'Page & tracking kit ↗'),
            this.notice = h('span', { class: 'notice', role: 'status' }), this.approveAll = h('span')),
          this.viewControls = h('div', { class: 'controls view-controls' })),
        this.bar = h('div', { class: 'controls' }, this.platformOpener, this.toolbarOptions = h('div', { class: 'toolbar-options' })),
        this.listPlan = h('div', {class:'list-plan'})),
        this.platformPicker,
        this.picker = h('div', { class: 'picker', popover: 'auto', role: 'group', 'aria-label': 'Placements',
          onbeforetoggle: () => this.placePicker(this.picker, this.opener) }),
        this.grid = h('main', { class: 'grid' }), this.panel = h('aside', { class: 'panel', 'aria-label': 'Selected placement', onfocusin: () => this.showCard() }),
      );
      this.render();
      this.watch = setInterval(() => this.refresh(), this.aggregate ? 30000 : 3000);
    } catch (error) {
      this.page.replaceChildren(h('p', { class: 'status', role: 'alert' }, error.message));
    }
  }

  // Reading the campaign

  get items() { return this.data.board.items; }

  /** What the campaign launches. Skipped items stay in the campaign so they can come back. */
  get launching() { return this.items.filter((item) => item.status !== 'skipped'); }

  /** What the user can still change. Past ads are only shown. */
  get planned() { return this.items.filter((item) => item.status !== 'ran'); }

  /** The list draws its one preview in the side panel, where only the phone size fits. */
  get screen() { return this.layout === 'list' ? 'mobile' : this.surface; }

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

  // Changing the campaign

  async rename(name) {
    if (!await this.save()) return this.render();
    try {
      this.adopt(await this.send('', 'PATCH', { name }));
      this.say('Saved');
    } catch (error) {
      this.say(error.message);
    }
    this.render();
  }

  /** Show the user's change at once, then save it shortly after they stop. */
  change(item, { text, media_ids, spend, targeting }) {
    const waiting = this.pending.get(item.id) || {};
    if (targeting) waiting.targeting = targeting;
    if (spend !== undefined) waiting.spend = spend;
    if (text) waiting.text = { ...waiting.text, ...text };
    if (media_ids) waiting.media_ids = media_ids;
    this.pending.set(item.id, waiting);
    this.applyPending();
    this.renderCard(item);
    if (spend !== undefined) this.renderListPlan();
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
      if (waiting.targeting) item.targeting = waiting.targeting;
      if ("spend" in waiting) item.spend = waiting.spend;
      Object.assign(item.text, waiting.text);
      if (waiting.media_ids) item.media_ids = waiting.media_ids;
      Object.assign(item, { status: 'proposed', note: '' });
    }
  }

  adopt(data) { if (this.data?.revision !== data.revision) this.deliveryStatus?.clear(); this.data = data; this.applyPending(); }

  /** Save in order. Resolves to false when someone else changed the campaign first. */
  save() {
    clearTimeout(this.timer);
    return this.saving = this.saving.then(async () => {
      let current = true;
      while (this.pending.size) {
        const [id, waiting] = this.pending.entries().next().value;
        this.pending.delete(id);
        try {
          this.adopt(await this.send(`/items/${id}`, 'PATCH', waiting));
          if (waiting.targeting && !this.pending.get(id)?.targeting) {
            this.renderBar();
            if (this.selected === id && this.verdict?.isConnected) {
              const mode = this.panel.querySelector('.setup-note');
              if (mode) mode.textContent = setupMode(this, this.current);
              this.verdict.replaceWith(this.verdict = this.renderDecision(this.current));
            }
          }
        } catch (error) {
          if (this.offline) {
            const newer = this.pending.get(id) || {};
            this.pending.set(id, {...waiting, ...newer, text:{...waiting.text, ...newer.text}});
            this.say(error.message);
            return false;
          }
          if (!error.changed) { await this.reload(error.message); return false; }
          current = false;
          const latest = await this.request(`/campaigns/${this.boardId}`);
          // The user's words still apply to a newer revision. A list of media may not.
          if (waiting.text && !waiting.media_ids && latest.board.items.some((item) => item.id === id)) {
            const newer = this.pending.get(id);
            this.pending.set(id, { ...newer, text: { ...waiting.text, ...newer?.text } });
          }
          // Never replay a stale budget over another editor's changes.
          if (("spend" in waiting || waiting.targeting) && this.pending.has(id)) {
            const pending = this.pending.get(id);
            delete pending.spend;
            delete pending.targeting;
            if (!pending.text && !pending.media_ids) this.pending.delete(id);
          }
          this.adopt(latest);
          this.render();
          this.say(('spend' in waiting || waiting.targeting) ? 'Campaign changed elsewhere. Check the placement settings and try again.' : this.pending.size ? 'The campaign was updated while you were typing.' : 'The campaign was updated first, so that change was not saved. Check it and try again.');
        }
      }
      if (current) this.say('Saved');
      return current;
    }).catch((error) => { this.say(error.message); return false; });
  }

  async reload(message) {
    this.adopt(await this.request(`/campaigns/${this.boardId}`));
    this.render();
    this.say(message);
  }

  reviewTargeting(item) {
    this.select(item.id);
    const settings = this.panel.querySelector('.review-settings');
    if (settings) settings.open = true;
    const panel = this.panel.querySelector('.audience-editor');
    if (panel) {
      panel.open = true;
      panel.querySelector('summary').focus();
      panel.scrollIntoView({block:'start'});
    }
    this.say(this.data.targeting_issues?.[item.id] || 'Check targeting before approving.');
  }

  async decide(items, status, note = '') {
    if (!await this.save()) return;
    if (status === 'approved') {
      if (this.data.research_issue) return this.say(this.data.research_issue);
      const blocked = items.find(item => this.data.targeting_issues?.[item.id]);
      if (blocked) return this.reviewTargeting(blocked);
    }
    try {
      this.adopt(await this.send('/decision', 'POST', { item_ids: items.map((item) => item.id), status, note }));
      const approved = status === 'approved' && items.some(item => item.id === this.selected);
      const oldHeight = approved && this.panel.querySelector('.fields')?.offsetHeight;
      this.render();
      const settings = approved && this.panel.querySelector('.review-settings');
      if (settings) {
        this.panel.scrollTop = 0;
        this.verdict.querySelector('.launch-flow')?.focus({preventScroll:true});
        if (oldHeight && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
          const motion = {duration:300, easing:'cubic-bezier(.22,1,.36,1)'};
          const distance = Math.min(oldHeight - settings.offsetHeight, this.panel.clientHeight * .45);
          this.verdict.animate([{transform:'translateY('+distance+'px)',opacity:.2},
            {transform:'translateY(0)',opacity:1}],motion);
          settings.animate([{opacity:0},{opacity:1}],motion);
        }
      }
      const names = new Set(items.map((item) => this.nameOf(item)));
      if (status === 'skipped') this.say(`${names.size === 1 ? [...names][0] : `${names.size} placements`} won't launch. Change this under Placements.`);
      else if (items.length === 1 && items[0].placement === 'instagram_carousel' && status === 'approved')
        this.say('Creative approved. Review the paused campaign below.');
      else if (items.length === 1 && status === 'approved' && this.manual(items[0]))
        this.say('Approved. Check the account and budget before launch.');
      else this.say(this.launching.every((item) => item.status !== 'proposed') ? 'All reviewed. Your assistant continues from here. If it has stopped waiting, tell it you are done.' : 'Saved');
    } catch (error) {
      if (error.changed) await this.reload('The campaign was updated before your decision was saved. Review it and decide again.');
      else this.say(error.message);
    }
  }

  /** Pick up the assistant's new graphics without a reload. */
  async refresh() {
    if (document.hidden || this.pending.size || this.busy) return;
    const { revision } = this.data;
    const latest = await this.request(`/campaigns/${this.boardId}`).catch((error) => ({ error }));
    if (!this.page.isConnected) return;
    if (latest.error) return this.say(latest.error.message);
    if (this.offline) { this.offline = false; this.say('Reconnected. Check your last change.'); }
    if (this.pending.size || this.busy || revision !== this.data.revision) return;
    const namesChanged = JSON.stringify(latest.launches) !== JSON.stringify(this.data.launches) || JSON.stringify(latest.provider_campaign_names) !== JSON.stringify(this.data.provider_campaign_names);
    const researchChanged = latest.research_issue !== this.data.research_issue;
    if (latest.revision === revision && !researchChanged && !namesChanged && JSON.stringify(latest.performance) === JSON.stringify(this.data.performance)
        && JSON.stringify(latest.auction_context) === JSON.stringify(this.data.auction_context)) return;
    this.adopt(latest);
    this.render();
    if (latest.revision !== revision) this.say('Updated from your conversation');
    else if (researchChanged) this.say(latest.research_issue || 'Campaign research complete.');
    else if (!namesChanged) this.say('Weekly signals updated');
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

  dispose() {
    clearInterval(this.watch);
    if (this.pending.size) this.save();
  }

  // Drawing

  render() {
    if (this.advertiser && !this.items.some(item => item.advertiser.brand === this.advertiser)) this.advertiser = '';
    const platforms = [...new Set(this.advertiserItems().map((item) => this.spec(item).platform))];
    if (this.selectedPlatforms?.size) {
      const selected = platforms.filter((platform) => this.selectedPlatforms.has(platform));
      this.selectedPlatforms = selected.length && selected.length < platforms.length ? new Set(selected) : null;
    }
    const visible = this.visible();
    if (!visible.some((item) => item.id === this.selected)) {
      this.selected = visible[0]?.id;
      this.focusItem(false);
    }
    this.renderBar();
    this.renderPlatforms(platforms);
    this.renderPicker();
    this.page.classList.toggle('as-list', this.layout === 'list');
    this.grid.replaceChildren(...visible.length ? this.layout === 'list' ? [this.rows()] : visible.map((item) => this.card(item))
      : this.launching.length ? [h('p', { class: 'none', role: 'status' },
        'No ads match these filters.')]
      : [this.items.length === 0 ? h('p', { class: 'none' }, this.aggregate ? 'No saved competitor ads currently rated Strong.' : this.data.board.competitor_of ? 'No ads saved for this competitor yet.' : 'No previews yet. Your assistant adds them here as it makes them.')
        : h('div', { class: 'empty-grid' }, h('p', {}, 'Nothing is set to launch.'), h('button', { type: 'button', class: 'solid', onclick: () => this.picker.showPopover() }, 'Choose placements'))]);
    this.renderPanel();
  }

  nameOf(item) { const { platform, name } = this.spec(item); return platform === 'Apple' ? 'Apple App Store' : `${platform} ${name.toLowerCase()}`; }

  advertiserItems() {
    return this.advertiser ? this.launching.filter(item => item.advertiser.brand === this.advertiser) : this.launching;
  }

  advertiserMenu() {
    const names = [...new Set(this.items.map(item => item.advertiser.brand))].sort();
    return h('select', { class: 'creative-filter advertiser-filter', 'aria-label': 'Competitor', onchange: event => {
      this.advertiser = event.target.value;
      this.focusItem(false);
      this.render();
      this.bar.querySelector('.advertiser-filter').focus({ preventScroll: true });
    } }, h('option', { value: '' }, 'All competitors'), names.map(name =>
      h('option', { value: name, selected: name === this.advertiser }, name)));
  }

  platformItems() { return this.advertiserItems().filter((item) => !this.selectedPlatforms || this.selectedPlatforms.has(this.spec(item).platform)); }

  visible(filter = this.creativeFilter, selectedRating = this.ratingFilter) {
    return this.platformItems().filter(({ id }) => {
      if (selectedRating !== 'all' && rating(this.data.performance?.[id]?.assessment) !== selectedRating) return false;
      const info = this.data.performance?.[id]?.creative;
      if (filter === 'versions') return info?.versions > 1;
      if (filter === 'added') return Boolean(this.data.creative_changes?.new_variations[id]);
      return filter === 'all' || info?.state === filter;
    });
  }

  performanceFilter() {
    const counts = { all: 0 };
    for (const { id } of this.visible(this.creativeFilter, 'all')) {
      const key = rating(this.data.performance?.[id]?.assessment);
      counts[key] = (counts[key] || 0) + 1;
      counts.all++;
    }
    return h('select', { class: 'rating-filter', 'aria-label': 'Ad rating', onchange: event => {
      this.ratingFilter = event.target.value;
      this.focusItem(false);
      this.render();
      this.bar.querySelector('.rating-filter').focus({ preventScroll: true });
    } }, Object.entries({ all: 'All ratings', ...tagLabels }).map(([value, label]) =>
      h('option', { value, selected: this.ratingFilter === value, disabled: value !== 'all' && !counts[value] },
        label + ' (' + (counts[value] || 0) + ')')));
  }

  creativeMenu() {
    const options = { all: 'All creatives', versions: 'Multiple versions', added: 'Added since baseline', ...delivery };
    return h('select', { class: 'creative-filter', 'aria-label': 'Creative history', onchange: (event) => {
      this.creativeFilter = event.target.value;
      this.focusItem(false);
      this.render();
      this.bar.querySelector('.creative-filter').focus();
    } }, Object.entries(options).map(([value, name]) => {
      const count = this.visible(value).length;
      return h('option', { value, selected: this.creativeFilter === value, disabled: !count && value !== 'all' }, name + ' (' + count + ')');
    }));
  }

  renderBar() {
    const { board } = this.data;
    const ready = this.items.filter((item) => item.status === 'proposed' && item.media_ids.length >= this.spec(item).media.min_items);
    const choice = (label, options, current, pick) => h('div', { class: 'choice', role: 'group', 'aria-label': label },
      options.map(([value, name]) => h('button', { type: 'button', 'aria-pressed': String(value === current), onclick: () => pick(value) }, name)));
    this.heading.textContent = this.aggregate ? board.name + ' (' + this.visible().length + ')' : board.name;
    if (this.page.isConnected) document.title = board.name;
    this.named?.show(board.name);
    const blocked = ready.filter(item => this.data.targeting_issues?.[item.id]);
    this.approveAll.replaceChildren(ready.length && this.data.research_issue
      ? h('small',{role:'status'},this.data.research_issue) : ready.length > 1 ? h('button', {
      type: 'button', class: 'plain', onclick: () => blocked.length
        ? this.reviewTargeting(blocked[0]) : this.decide(ready, 'approved')
    }, blocked.length ? `Fix targeting (${blocked.length})` : `Approve all ${ready.length}`) : '');
    this.bar.hidden = !this.items.length;
    this.toolbarOptions.replaceChildren(...this.items.length ? [
      this.data.auction_context?.length > 0 && h('details', { class: 'auction' },
        h('summary', {}, 'Google Auction Insights · domain only'),
        this.data.auction_context.map((row) => h('section', { class: 'reading' },
          h('strong', {}, row.domain), h('small', {}, row.scope, ' · ', row.date),
          h('dl', {}, row.fields.map(([key, value]) => [h('dt', {}, key), h('dd', {}, value)]))))),
      this.planned.length > 0 && (this.opener = h('button', { type: 'button', class: 'dropdown-trigger', popoverTargetElement: this.picker }, 'Placements', icon('open'))),
      this.aggregate ? this.advertiserMenu() : board.competitor_of && this.performanceFilter(),
      this.data.creative_changes && this.creativeMenu(),
    ].filter(Boolean) : []);
    this.viewControls.hidden = !this.items.length;
    this.viewControls.replaceChildren(...this.items.length ? [
      choice('Layout', [['grid', 'Grid'], ['list', 'List']], this.layout, (value) => { localStorage.setItem('layout', this.layout = value); this.render(); }),
      this.layout === 'grid' && choice('Screen', [['mobile', 'Mobile'], ['desktop', 'Desktop']], this.surface, (value) => { this.surface = value; this.render(); }),
      choice('Appearance', [['light', 'Light'], ['dark', 'Dark']], this.theme, (value) => { this.theme = value; this.render(); }),
      this.screen === 'mobile' && h('label', { class: 'switch' }, h('input', { type: 'checkbox', checked: this.zones, onchange: (event) => { this.zones = event.target.checked; this.render(); } }), 'Safe areas'),
    ].filter(Boolean) : []);
  }

  renderPlatforms(platforms) {
    const focused = this.page.getRootNode().activeElement?.dataset.platformFilter;
    const all = this.selectedPlatforms === null;
    this.platformOpener.hidden = !platforms.length;
    this.platformLabel.textContent = all ? 'Platforms' : `Platforms (${this.selectedPlatforms.size})`;
    const option = (platform, label, checked, change) => h('label', {},
      h('input', { type: 'checkbox', checked, 'data-platform-filter': platform, onchange: (event) => {
        change(event.target.checked);
        this.listScroll = 0;
        this.focusItem(false);
        this.render();
      } }), label);
    const every = option('', 'All platforms', all, (checked) => { this.selectedPlatforms = checked ? null : new Set(); });
    every.firstElementChild.indeterminate = !all && this.selectedPlatforms.size > 0;
    this.platformPicker.replaceChildren(every, ...platforms.map((platform) => option(platform, platform, all || this.selectedPlatforms.has(platform), (checked) => {
      const selected = this.selectedPlatforms ?? new Set(platforms);
      if (checked) selected.add(platform);
      else selected.delete(platform);
      this.selectedPlatforms = selected;
    })));
    if (focused !== undefined) this.platformPicker.querySelector(`[data-platform-filter="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  }

  /** One box for each platform and format. Several versions of a format turn on and off together. */
  renderPicker() {
    const focused = this.page.getRootNode().activeElement?.dataset.pick;
    const groups = new Map();
    for (const item of this.planned) {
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
    this.picker.replaceChildren(...[...groups].map(([platform, formats]) => h('fieldset', {},
      box(platform, h('strong', {}, formats.size > 1 ? platform : this.nameOf([...formats.values()][0][0])), [...formats.values()].flat()),
      formats.size > 1 && h('div', {}, [...formats].map(([key, items]) => box(key, this.placements.get(key).name, items))))));
    if (focused) this.picker.querySelector(`[data-pick="${focused}"]`)?.focus();
  }

  placePicker(picker, opener) {
    const { left, bottom } = opener.getBoundingClientRect();
    picker.style.left = `${Math.max(8, Math.min(left, innerWidth - 280))}px`;
    picker.style.top = `${bottom + 8}px`;
    picker.style.maxHeight = `${Math.max(240, innerHeight - bottom - 24)}px`;
  }

  creativeHistory(info, added) {
    if (!info) return null;
    return [
      peerReview(info),
      disclosure(info.related.length ? 'Compare versions' : 'Creative history',
        info.versions > 1 && info.versions + ' versions',
        h('strong', {}, info.family),
        added && h('small', {}, 'Added week of ' + added),
        (info.reuse_counts || []).map((r) => h('small', {},
          r.count + (r.kind === 'locale_variants' ? ' locale variants' : ' ads using this creative') + ' · ' + r.scope + ' · ' + r.date)),
        info.matching_ids > 1 && h('small', {}, info.matching_ids + ' library IDs with the same saved creative'),
        info.additions.map(({ week, count }) => h('small', {}, 'Week of ' + week + ' · +' + count + ' first observed')),
        info.reuse.map((row) => h('small', {}, row.date + ' · ' + row.kind + ' ' + row.before + ' → ' + row.after + ' · ' + row.scope)),
        info.related.map((id) => {
          const ad = this.items.find((i) => i.id === id);
          if (!ad) return null;
          const text = Object.values(textOf(this.data.board, ad)).flat().find(Boolean);
          return h('button', { type: 'button', class: 'related', onclick: () => {
            if (!this.visible().some((item) => item.id === id)) {
              if (!this.platformItems().some((item) => item.id === id)) this.selectedPlatforms = null;
              this.creativeFilter = 'all';
              if (rating(this.data.performance?.[id]?.assessment) !== this.ratingFilter) this.ratingFilter = 'all';
              this.render();
            }
            this.select(id);
            if (narrow.matches) scrollTo(0, 0);
            else this.showCard();
          } }, this.data.performance[id].creative.tracked_since + ' · ' + (text || ad.hook));
        })),
      disclosure('Delivery history', delivery[info.state],
        info.durations?.length ? info.durations.map((span) => h('section', { class: 'reading' },
          h('strong', {}, durationText(span)),
          h('p', {}, span.first + ' – ' + span.last),
          h('small', {}, span.scope + ' · Checked ' + span.as_of),
          span.family_first_dates?.length > 0 && h('small', {}, 'Related ads first shown on ' + span.family_first_dates.join(', '))))
          : h('small', {}, 'Ad duration unconfirmed'),
        info.events.map((event) => h('section', { class: 'reading' },
          h('strong', {}, event.date + ' · ' + delivery[event.state]),
          h('small', {}, event.reason + ' · ' + event.scope))),
        info.durations?.length > 0 && h('small', {}, 'Calendar spans may include pauses. Sightings cover observed dates only.'))];
  }

  evidence(item) {
    const signal = this.data.performance?.[item.id];
    if (!signal) return null;
    const { history, due, note, checked, assessment } = signal;
    const info = signal.creative;
    const current = assessment && !assessment.needs_review;
    const reading = (row) => h('section', { class: 'reading' },
      h('strong', {}, row.label), h('small', {}, row.scope, ' · ', row.date),
      h('dl', {}, row.fields.map(([key, value]) => [h('dt', {}, key), h('dd', {}, value)])));
    return h('section', { class: 'evidence', 'aria-label': 'Performance signals' },
      h('div', { class: 'signal ' + (current ? 'call ' + assessment.verdict : signal.kind) },
        h('strong', {}, current ? verdicts[assessment.verdict] : signal.title),
        assessment?.needs_review && h('small', { class: 'gap' }, 'Reassessment due'),
        note && note !== linkedinManualReview && h('small', { class: 'gap' }, note)),
      assessment && disclosure(current ? 'Why this rating?' : 'Previous AI assessment', '',
        !current && h('strong', {}, verdicts[assessment.verdict] + ' · ' + assessment.confidence + ' confidence'),
        h('p', {}, assessment.reason),
        assessment.takeaway && [h('strong', {}, 'Hook takeaway'), h('p', {}, assessment.takeaway)]),
      this.creativeHistory(info, this.data.creative_changes?.new_variations[item.id]),
      disclosure('Tracking details', checked
        ? new Date(checked + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
        : 'Pending',
        info && h('small', {}, 'Tracked since ' + info.tracked_since + ' · ' + info.reason),
        current && signal.kind !== 'unknown' && h('strong', {}, signal.title),
        history.map(reading),
        h('small', {}, checked ? (due ? 'Next check due ' + due : 'Checked ' + checked) : 'Weekly tracking · First check pending'),
        signal.runs?.length > 1 && [h('strong', {}, 'Check history'),
          signal.runs.map((r) => h('small', {}, r.date, ' · ', r.gap || 'Evidence recorded'))],
        signal.library_id && h('small', {}, 'Library ID · ' + signal.library_id),
        !info && signal.same_hook > 1 && h('small', {}, signal.same_hook + ' saved ads on this platform share this hook.'),
        !assessment && h('small', {}, 'Public signals cannot establish sales or return on ad spend.')));
  }

  placementStatus(item) {
    return this.deliveryStatus?.get(item.id) || (this.data.launches?.[item.id] ? 'Launched' : statusNames[item.status]);
  }

  card(item) {
    const spec = this.spec(item);
    const surface = this.surfaceOf(spec);
    return h('article', { class: `card on-${surface}`, 'data-item': item.id, 'aria-current': item.id === this.selected ? 'true' : null, onclick: () => this.select(item.id) },
      h('header', {}, h('button', { type: 'button', class: 'name' }, this.aggregate ? item.advertiser.brand : this.nameOf(item)),
        this.data.board.competitor_of ? performanceTag(this.data.performance?.[item.id]?.assessment) :
        statusNames[item.status] ? h('span', { class: `state ${item.status}`, 'data-delivery-id':item.id }, item.status === 'approved' && !this.data.launches?.[item.id] ? icon('check') : null, this.placementStatus(item)) : null,
        h('button', { type: 'button', class: 'add open' }, this.data.launches?.[item.id] ? 'Manage' : item.status === 'ran' ? 'View' : 'Edit'),
        surface !== this.surface ? h('p', {}, 'Phones only') : null,
        item.result && !this.data.board.competitor_of ? h('p', { class: 'outcome' }, item.result) : null,
        item.spend && this.data.launches?.[item.id] && h('p', {class:'card-spend'}, 'Budget · ', h('strong', {}, spendSummary({...item.spend,schedule:null})))),
      !this.data.launches?.[item.id] && placementPlan(item.spend),
      h('div', { class: 'ring' }, this.drawing(item)));
  }

  surfaceOf(spec) { return spec.surfaces.includes(this.screen) ? this.screen : spec.surfaces[0]; }

  drawing(item) {
    const spec = this.spec(item);
    return h('div', { class: 'stage', style: { 'color-scheme': this.theme } }, draw(this.context(item, spec, this.surfaceOf(spec))));
  }

  /** Public evidence stays separate from the advertiser's results. */
  rows() {
    const last = this.data.board.competitor_of ? 'Performance signals' : (this.planned.length ? 'Status' : 'Results');
    return h('div', { class: 'rows ads', role: 'table', 'aria-label': 'Ads' },
      h('div', { role: 'row', class: 'headers' }, h('span', { role: 'columnheader', 'aria-label': 'Preview' }), header('Ad'), header('Placement', 'placement'), header('Hook', 'hook'), last && header(last)),
      this.visible().map((item) => this.row(item)));
  }

  row(item) {
    const text = textOf(this.data.board, item);
    const words = Object.keys(this.spec(item).text).flatMap((key) => list(text[key])).find(Boolean);
    const name = this.data.provider_campaign_names?.[item.id] || words || this.nameOf(item);
    const [file] = this.mediaOf(item);
    return h('div', { role: 'row', 'data-item': item.id, 'aria-current': item.id === this.selected ? 'true' : null, onclick: () => this.select(item.id) },
      h('span', { class: 'thumbs', role: 'cell' }, file && thumb(this.mediaUrl(file.id), file.type)),
      h('span', { class: 'name', role: 'cell' }, h('button', { type: 'button', class: 'pick' }, this.aggregate ? item.advertiser.brand + ' · ' + (words || item.hook) : name)),
      h('small', { class: 'placement', role: 'cell' }, this.nameOf(item)), h('small', { class: 'hook', role: 'cell' }, item.hook),
      this.data.board.competitor_of ? h('div', { class: 'signal', role: 'cell' },
        performanceTag(this.data.performance?.[item.id]?.assessment)) : h('small', { class: `state ${item.status}`, role: 'cell', 'data-delivery-id':item.id }, item.status === 'ran' ? item.result : this.placementStatus(item) || 'To review'));
  }

  renderCard(item) {
    if (this.data.kind === 'proposal') {
      this.page.querySelector(`[data-item="${item.id}"] .stage`)?.replaceWith(this.drawing(item));
      return;
    }
    this.grid?.querySelector(`[data-item="${item.id}"]`)?.replaceWith(this.layout === 'list' ? this.row(item) : this.card(item));
    if (this.layout === 'list' && item.id === this.selected) this.panel.querySelector('.stage')?.replaceWith(this.drawing(item));
  }

  select(id) {
    if (id !== this.selected) {
      this.selected = id;
      for (const card of this.grid.querySelectorAll('[data-item]')) {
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
    const board = item.advertiser || this.data.board;
    const media = this.mediaOf(item);
    if (!this.views.has(item.id)) this.views.set(item.id, { mix: 0, slide: 0 });
    const kept = this.views.get(item.id);
    return { spec, board, text: textOf(board, item), media, surface, view: {
      showZones: this.zones && this.screen === 'mobile', mix: kept.mix, slide: kept.slide,
      info: (index) => media[index]?.info,
      avatar: () => (board.avatar_id ? h('img', { src: this.mediaUrl(board.avatar_id), alt: '' }) : null),
      keepSlide: (position) => { kept.slide = position; },
      nextMix: () => { kept.mix += 1; this.renderCard(item); },
      proposal: this.data.kind === 'proposal',
      landingUrl: this.data.kind === 'proposal' ? landingDestination(this.data.campaign) : null,
      media: (index, options) => this.data.kind === 'proposal' && !media[index] ? null :
        this.frame(item, spec, media[index], index, options),
    } };
  }

  /** One file in its frame. Players survive redraws so a video does not restart while text changes. */
  frame(item, spec, file, index, { ratio, fit, sound, copy = '' }) {
    const frame = h('div', { class: `media ${fit}`, style: { 'aspect-ratio': ratio } });
    if (!file) {
      frame.classList.add('empty');
      frame.append(h('span', {}, item.status === 'ran' ? 'Picture not available' : { video: 'No video yet', any: 'No image or video yet' }[spec.media.type] || 'No image yet'));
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

  renderListPlan() {
    const item = this.current;
    const plan = this.layout === 'list' && item && !this.data.launches?.[item.id] && placementPlan(item.spend);
    this.listPlan.replaceChildren(...(plan ? [plan] : []));
  }

  renderPanel() {
    this.renderListPlan();
    const item = this.current;
    this.panel.classList.toggle('editing', !!item && item.status !== 'ran');
    if (!item) return this.panel.replaceChildren();
    const spec = this.spec(item);
    this.panel.replaceChildren(
      h('button', { type: 'button', class: 'add return', onclick: () => this.focusItem(false) }, icon('back'), 'All placements'),
      ...this.aggregate ? [h('a', { href: '/campaigns/' + item.origin_board }, item.advertiser.brand + ' ads')] : [],
      item.status === 'ran' ? h('h2', {}, this.nameOf(item)) :
        h('header', {class:'placement-title'}, h('h2', {}, this.nameOf(item)), this.hook(item)),
      ...[this.evidence(item)].filter(Boolean),
      ...this.layout === 'list' ? [h('div', { class: `on-${this.surfaceOf(spec)}` }, this.drawing(item))] : [],
      ...item.status === 'ran' ? [item.result && !this.data.board.competitor_of && h('p', { class: 'outcome' }, item.result), wording(this, item, spec),
        item.source_url?.startsWith('https://') && h('a', { class: 'source', href: item.source_url, target: '_blank', rel: 'noreferrer' }, 'Open in the ad library')].filter(Boolean)
        : this.data.launches?.[item.id] ? [livePanel(this,item,this.data.launches[item.id])]
        : [this.fields(item, spec),
            ...(item.placement === 'instagram_carousel' && !this.aggregate && item.status !== 'skipped'
              && !this.data.research_issue ? [instagramReview(this, item)] : []), this.verdict = this.renderDecision(item)],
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

  manual(item) {
    return !this.aggregate && !this.data.board.competitor_of && item.placement !== 'instagram_carousel'
      && item.placement !== 'apple_search';
  }

  renderDecision(item) {
    const research = this.data.research_issue;
    const issue = this.data.targeting_issues?.[item.id];
    const manualOnly = this.manual(item) && this.providerDrafts?.placements &&
      !this.providerDrafts.placements.includes(item.placement);
    const asking = h('form', { class: 'asking', hidden: true, onsubmit: (event) => {
      event.preventDefault();
      this.decide([item], 'changes_requested', note.value.trim());
    } });
    const note = h('textarea', { rows: 3, maxLength: 2000, 'aria-label': 'What should change?', placeholder: 'What should change?' });
    asking.append(note, h('button', { type: 'submit', class: 'solid' }, 'Send request'));
    return h('section', { class: 'decision' },
      research && h('div',{class:'provider-warning',role:'alert'},research),
      issue ? h('div',{class:'provider-warning',role:'alert'},issue)
        : manualOnly && item.status !== 'approved' ? h('small',{},'Creative review only. Set targeting manually in Ads Manager.') : null,
      item.status === 'changes_requested' ? h('p', { class: 'asked' }, h('strong', {}, 'You asked for changes'), item.note ? `: ${item.note}` : '') : null,
      h('div', { class: 'buttons' },
        item.placement === 'instagram_carousel' ? null : issue
          ? h('button', {type:'button',class:'plain',onclick:()=>this.reviewTargeting(item)},'Fix targeting')
          : item.status === 'approved' ? h('p', { class: 'good' }, icon('check'), 'Approved')
          : h('button', { type: 'button', disabled: !!research, class: 'solid', onclick: () => this.decide([item], 'approved') }, icon('check'), 'Approve'),
        h('button', { type: 'button', class: 'plain', onclick: () => { asking.hidden = !asking.hidden; if (!asking.hidden) note.focus(); } }, 'Request changes')),
      asking, !research && !issue && item.status === 'approved' && this.manual(item) ? manualReview(this, item) : null);
  }

  /** Why someone would care about this ad. The assistant chose it, so it is shown but not edited. */
  hook(item) {
    return item.hook ? h('div', { class:'placement-hook' }, 'Hook', h('strong', {}, item.hook)) : null;
  }

  fields(item, spec) {
    const previous = this.panel.querySelector('.fields');
    const open = previous?.dataset.item === item.id && previous.querySelector('.editor-section[open]')?.dataset.section;
    const files = this.mediaOf(item);
    const media = files.length ? (files.length === 1 ? files[0].type : files.length + ' files') : 'Add media';
    const copy = Object.entries(spec.text).filter(([key, rule]) => key !== 'call_to_action' && !rule.per_item)
      .map(([field, rule]) => rule.count ? this.listField(item, field, rule) : this.textField(item, field, rule));
    const preview = h('span');
    const text = copy.length ? editorSection('Ad copy',preview,copy) : null;
    if (text) {
      const update = () => {
        const values = [...text.querySelectorAll('textarea,input')].map(input => input.value.trim());
        preview.textContent = values.find(Boolean) || 'Add text';
      };
      text.addEventListener('input',update);
      update();
    }
    const fields = h('div', {class:'fields','data-item':item.id},
      spec.media.type === 'none' ? null : editorSection('Media',media,this.mediaEditor(item,spec)),
      text,deliveryFields(this,item,spec));
    if (item.status === 'approved' && this.manual(item) && this.providerDrafts?.inline_launch
        && this.providerDrafts.placements?.includes(item.placement)
        && !this.data.research_issue && !this.data.targeting_issues?.[item.id]) {
      return h('details',{class:'review-settings'},
        h('summary',{},'Creative & settings',icon('open')),fields);
    }
    for (const section of fields.querySelectorAll('.editor-section')) {
      if (section.dataset.section === open) section.open = true;
    }
    return fields;
  }

  /** One labelled box with a live count against the platform's limit. */
  box(rule, value, label, store) {
    const limit = rule.max || rule.show;
    const counter = h('small', { class: 'count' });
    const count = (text) => { counter.textContent = limit ? `${length(text)}/${limit}` : ''; counter.classList.toggle('over', Boolean(limit) && length(text) > limit); };
    count(value);
    const input = h(limit > 60 ? 'textarea' : 'input', { 'aria-label': label, placeholder: 'Add ' + label.toLowerCase(), ...(limit > 60 ? { rows: limit > 110 ? 3 : 2 } : { type: 'text' }),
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
    return h('div', { class: several ? 'field files' : 'field files single-file', ...drop() },
      h('div', { class: 'label' }, h('span', {}, { video: 'Video', any: 'Image or video' }[spec.media.type] || (several ? 'Images' : 'Image')), h('small', {class:'ratios', title:'Supported aspect ratios'}, spec.media.ratios.join(' · '))),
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
      others.length ? h('div', { class: 'others' }, h('small', {}, 'In this campaign'), h('div', {}, others.slice(0, 12).map(([id, media], index) => h('button', { type: 'button', 'aria-label': `Use ${media.type} ${index + 1} from this campaign`,
        onclick: () => this.change(this.items.find((one) => one.id === item.id), { media_ids: several && files.length < spec.media.max_items ? [...item.media_ids, id] : [...item.media_ids.slice(0, -1), id] }) },
      media.type === 'video' ? h('video', { src: `${this.mediaUrl(id)}#t=0.1`, muted: true, preload: 'metadata' }) : h('img', { src: this.mediaUrl(id), alt: '' }))))) : null);
  }
}

customElements.define('creative-board', CreativeBoard);
