import { h, icon } from './dom.js';
import { closestRatio, length, list, ratioOf } from './checks.js';

/**
 * Simplified drawings of each placement. They copy no platform's artwork: the platform is named in text.
 * Each template receives { spec, board, text, media, surface, view } where view.media(index, options) draws one file.
 */
const templates = {
  vertical_video: verticalVideo, story, feed_card: feedCard, slides, search_result: searchResult, display, chat_card: chatCard,
};

/** The page around a desktop ad: its address, a top bar, and how many placeholder rows sit in each side column. */
const pages = {
  Instagram: { address: 'instagram.com', left: 7, right: 5 },
  Facebook: { address: 'facebook.com', top: true, left: 7, right: 6 },
  TikTok: { address: 'tiktok.com', left: 7 },
  YouTube: { address: 'youtube.com', top: true, left: 6 },
  LinkedIn: { address: 'linkedin.com', top: true, left: 4, right: 5 },
  X: { address: 'x.com', left: 7, right: 4 },
  Reddit: { address: 'reddit.com', top: true, left: 6, right: 4 },
  ChatGPT: { address: 'chatgpt.com', left: 8 },
  Apple: { address: 'apps.apple.com' },
  Google: { address: 'google.com' },
  Microsoft: { address: 'bing.com' },
};
const fullPages = {
  story: { address: 'instagram.com', dark: true },
  display: { address: 'A website that shows Google ads' },
};

export function draw(context) {
  const { spec, surface } = context;
  const ad = templates[spec.template](context);
  if (surface !== 'desktop') return ad;
  const page = fullPages[spec.template] || pages[spec.platform];
  const rows = (amount) => Array.from({ length: amount }, () => h('span', { class: 'row-line' }, h('i'), h('i')));
  const name = h('strong', {}, spec.platform);
  return h('div', { class: `window ${page.dark ? 'dark' : ''}` },
    h('div', { class: 'tabs' }, h('i'), h('i'), h('i'), h('span', {}, page.address)),
    page.top ? h('div', { class: 'site-bar' }, name, h('i'), h('span', {}, h('i'), h('i'), h('i'))) : null,
    h('div', { class: 'site' },
      page.left ? h('div', { class: 'side' }, page.top ? null : name, rows(page.left)) : null,
      h('div', { class: 'main' }, ad),
      page.right ? h('div', { class: 'side right' }, rows(page.right)) : null));
}

const feeds = {
  Apple: { label: 'Ad', actions: [], headlineAsTitle: true },
  Instagram: { label: 'Ad', textBelow: true, actions: ['like', 'comment', 'share'] },
  Facebook: { label: 'Ad', actions: ['like', 'comment', 'share'], words: ['Like', 'Comment', 'Share'] },
  LinkedIn: { label: 'Promoted', actions: ['like', 'comment', 'repost', 'share'], words: ['Like', 'Comment', 'Repost', 'Send'] },
  X: { label: 'Ad', actions: ['comment', 'repost', 'like', 'share'], headlineOnImage: true },
  Reddit: { label: 'Promoted', actions: ['up', 'down', 'comment', 'share'], headlineAsTitle: true },
};

const domain = (url) => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url; } };

/** A headline has no "more" link: what the platform cuts stays hidden. */
function headlineOf({ spec, text }) {
  const rule = spec.text.headline;
  if (!rule || !text.headline) return null;
  const short = rule.show && length(text.headline) > rule.show;
  return h('p', { class: 'copy strong' }, short ? `${[...text.headline].slice(0, rule.show).join('').trimEnd()}…` : text.headline);
}

/** Text as the feed shows it: cut where the platform cuts it, with the rest one tap away. */
function cut(value, show) {
  const text = list(value).join(' ');
  if (!text) return null;
  if (!show || length(text) <= show) return h('p', { class: 'copy' }, text);
  const start = [...text].slice(0, show).join('').trimEnd();
  const body = h('span', {}, `${start}… `);
  const button = h('button', { type: 'button', class: 'more', onclick: (event) => {
    event.stopPropagation();
    const open = button.textContent === 'less';
    body.textContent = open ? `${start}… ` : `${text} `;
    button.textContent = open ? 'more' : 'less';
  } }, 'more');
  return h('p', { class: 'copy' }, body, button);
}

const avatar = ({ board, view }) => h('span', { class: 'avatar' }, view.avatar() || (board.brand.trim()[0] || '?').toUpperCase());
const account = (context, label) => h('div', { class: 'account' }, avatar(context),
  h('span', { class: 'names' }, h('strong', {}, context.board.brand), h('small', {}, label)));
const button = (text) => (text.call_to_action ? h('span', { class: 'cta' }, text.call_to_action) : null);

function safeZone({ spec, view }) {
  const zone = spec.safe_zone;
  if (!zone || !view.showZones) return null;
  return h('div', { class: 'zone', style: { '--top': `${zone.top}%`, '--bottom': `${zone.bottom}%`, '--side': `${zone.side}%` } },
    h('span', {}, zone.estimated ? 'Estimated safe area' : 'Safe area'));
}

function verticalVideo(context) {
  const { spec, text, view, surface } = context;
  const desktop = surface === 'desktop';
  const rail = h('div', { class: 'rail' }, ['like', 'comment', 'share', 'more'].map(icon));
  const video = h('div', { class: `tall video-${spec.platform.toLowerCase()}` },
    view.media(0, { ratio: '9 / 16', fit: 'contain', sound: true }),
    h('div', { class: 'tall-top' }, spec.name),
    desktop ? null : rail,
    h('div', { class: 'tall-bottom' }, account(context, 'Ad'),
      headlineOf(context),
      cut(text.primary_text, spec.text.primary_text.show), button(text)),
    safeZone(context));
  return desktop ? h('div', { class: 'player' }, video, rail) : video;
}

function story(context) {
  const { spec, text, view, surface } = context;
  const card = h('div', { class: 'tall' },
    view.media(0, { ratio: '9 / 16', fit: 'contain', sound: true }),
    h('div', { class: 'tall-top story-top' }, h('div', { class: 'progress' }, h('i'), h('i'), h('i')), account(context, 'Ad')),
    h('div', { class: 'tall-bottom centered' }, headlineOf(context),
      cut(text.primary_text, spec.text.primary_text.show), button(text)),
    safeZone(context));
  return surface === 'desktop' ? h('div', { class: 'player' }, h('i'), card, h('i')) : card;
}

function actions(style) {
  return h('div', { class: 'actions' }, style.actions.map((name, index) => h('span', {}, icon(name), style.words?.[index])));
}

function feedCard(context) {
  const { spec, board, text, view } = context;
  const style = feeds[spec.platform];
  const { name } = closestRatio(spec, view.info(0));
  const copy = spec.text.primary_text ? cut(text.primary_text, spec.text.primary_text.show) : null;
  const headline = headlineOf(context);
  const picture = view.media(0, { ratio: name.replace(':', ' / '), fit: 'cover' });
  let link = h('div', { class: 'link' }, h('span', {}, h('small', {}, domain(board.destination_url)), style.headlineAsTitle ? null : headline), button(text));
  if (style.headlineOnImage && picture) {
    picture.append(text.headline ? h('span', { class: 'on-image' }, text.headline) : '');
    link = h('small', { class: 'from' }, `From ${domain(board.destination_url)}`);
  }
  return h('div', { class: `feed feed-${spec.platform.toLowerCase()}` }, account(context, style.label),
    style.headlineAsTitle ? headline : null, style.textBelow ? null : copy, picture, link, actions(style), style.textBelow ? copy : null);
}

function slides(context) {
  const { spec, board, text, media, view } = context;
  const style = feeds[spec.platform];
  const { name } = closestRatio(spec, view.info(0));
  const titles = list(text.card_headlines);
  const track = h('div', { class: 'track', tabindex: 0, role: 'group', 'aria-label': 'Slides' },
    (media.length ? media : [null]).map((_, index) => h('div', { class: 'slide' },
      view.media(index, { ratio: name.replace(':', ' / '), fit: 'cover' }),
      spec.text.card_headlines ? h('p', { class: 'copy strong' }, titles[index] || ' ') : null)));
  const dots = h('div', { class: 'dots' }, media.map(() => h('i')));
  const count = h('span', { class: 'count' });
  const step = () => (track.children[1]?.offsetLeft ?? track.offsetWidth) - track.children[0].offsetLeft;
  const mark = () => {
    const atEnd = track.scrollLeft + track.clientWidth >= track.scrollWidth - 2;
    const current = atEnd && track.scrollLeft > 0 ? media.length - 1 : Math.round(track.scrollLeft / (step() || 1));
    [...dots.children].forEach((dot, index) => dot.classList.toggle('on', index === current));
    count.parentElement?.classList.toggle('at-start', current === 0);
    count.parentElement?.classList.toggle('at-end', current === media.length - 1);
    count.textContent = `${Math.min(current + 1, media.length)}/${media.length}`;
    view.keepSlide(track.scrollLeft);
  };
  const move = (direction) => (event) => { event.stopPropagation(); track.scrollBy({ left: direction * step(), behavior: 'smooth' }); };
  track.addEventListener('scroll', mark, { passive: true });
  requestAnimationFrame(() => { track.scrollLeft = view.slide; mark(); });
  const copy = spec.text.primary_text ? cut(text.primary_text, spec.text.primary_text.show) : null;
  return h('div', { class: `feed feed-${spec.platform.toLowerCase()}` }, account(context, style.label),
    headlineOf(context), style.textBelow ? null : copy,
    h('div', { class: `slider ${spec.platform === 'LinkedIn' ? 'peek' : ''}` }, track, media.length > 1 ? [
      count,
      h('button', { type: 'button', class: 'arrow back', 'aria-label': 'Previous slide', onclick: move(-1) }, icon('back')),
      h('button', { type: 'button', class: 'arrow next', 'aria-label': 'Next slide', onclick: move(1) }, icon('next')),
    ] : null),
    dots, text.call_to_action && spec.text.call_to_action ? h('div', { class: 'link' }, h('small', {}, domain(board.destination_url)), button(text)) : null,
    actions(style), style.textBelow ? copy : null);
}

function searchResult(context) {
  const { board, text, view } = context;
  const headlines = list(text.headlines).filter(Boolean);
  const descriptions = list(text.descriptions).filter(Boolean);
  const pick = (values, amount) => values.slice(0, amount).map((_, index) => values[(index + view.mix) % values.length]);
  return h('div', { class: 'search' }, h('div', { class: 'search-bar' }, h('i'), icon('next')),
    h('strong', { class: 'sponsored' }, 'Sponsored'),
    h('div', { class: 'account' }, avatar(context), h('span', { class: 'names' }, h('span', {}, board.brand),
      h('small', {}, [domain(board.destination_url), ...list(text.path).filter(Boolean)].join(' › ')))),
    h(view.landingUrl ? 'a' : 'p', view.landingUrl
      ? { class: 'result', href: view.landingUrl, target: '_blank', rel: 'noopener noreferrer' }
      : { class: 'result' }, pick(headlines, 3).join(' | ') || 'Add headlines'),
    h('p', { class: 'copy' }, pick(descriptions, 2).join(' ') || 'Add descriptions'),
    h('div', { class: 'lines' }, h('i'), h('i'), h('i')),
    view.proposal || headlines.length > 3 || descriptions.length > 2
      ? h('button', { type: 'button', class: 'mix', onclick: (event) => { event.stopPropagation(); view.nextMix(); } }, 'Show another combination') : null);
}

function display(context) {
  const { board, text, media, view } = context;
  const nearest = (target) => media.reduce((best, _, index) => {
    const off = (at) => { const info = view.info(at); return info?.width ? Math.abs(Math.log(info.width / info.height / ratioOf(target))) : 9; };
    return off(index) < off(best) ? index : best;
  }, 0);
  const business = text.business_name || board.brand;
  return h('div', { class: 'display' }, h('div', { class: 'lines' }, h('i'), h('i')),
    h('div', { class: 'banner' }, view.media(nearest('1:1'), { ratio: '1 / 1', fit: 'cover' }),
      h('span', {}, h('strong', {}, text.headline || 'Add a headline'), h('small', {}, `Ad · ${business}`)), button(text)),
    h('div', { class: 'lines' }, h('i'), h('i'), h('i')),
    h('div', { class: 'box' }, view.media(nearest('1.91:1'), { ratio: '1.91 / 1', fit: 'cover', copy: 'box' }),
      h('strong', {}, text.long_headline || text.headline || 'Add a long headline'), h('p', { class: 'copy' }, text.description || ''),
      h('div', { class: 'link' }, h('small', {}, `Ad · ${business}`), button(text))),
    h('div', { class: 'lines' }, h('i'), h('i')));
}

function chatCard(context) {
  const { board, text, view } = context;
  return h('div', { class: 'chat' }, h('div', { class: 'bubble' }, h('i'), h('i')), h('div', { class: 'lines' }, h('i'), h('i'), h('i'), h('i')),
    h('div', { class: 'chat-ad' }, h('small', {}, 'Sponsored'), h('div', { class: 'account' }, avatar(context),
      h('span', { class: 'names' }, h('strong', {}, board.brand), h('small', {}, domain(board.destination_url)))),
    h('div', { class: 'chat-body' }, h('span', {}, h('strong', {}, text.headline || 'Add a headline'), h('p', { class: 'copy' }, text.description || '')),
      view.media(0, { ratio: '1 / 1', fit: 'cover' }))));
}
