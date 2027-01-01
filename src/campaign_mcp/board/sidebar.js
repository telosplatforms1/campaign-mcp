import { h, icon } from './dom.js';

export const sections = {
  '#past': ['Past ads', 'past'],
  '#competitors': ['Competitor ads', 'compare'],
  'ad-drafts': ['Ad drafts', 'draft'],
  performance: ['Ad performance', 'chart'],
  'aeo-geo': ['AEO/GEO', 'search'],
  backlinks: ['Backlinks', 'chain'],
  content: ['Content', 'file'],
  competitors: ['Competitor research', 'compare'],
  articles: ['Article inclusion', 'article'],
  community: ['Community Answers', 'draft'],
  monitoring: ['Monitoring', 'past'],
  signals: ['Research signals', 'pulse'],
  connectors: ['Connectors', 'plug'],
  wallet: ['Wallet', 'wallet'],
  websites: ['Website setup', 'settings'],
};

const storageKey = 'distribution-factory.sidebar';
const narrow = matchMedia('(max-width: 1080px)');

function group(key, label, ...items) {
  const id = 'df-' + key;
  const links = h('div', { id, class: 'df-links' }, items);
  const preference = storageKey + '.' + key;
  let open = true;
  try { open = localStorage.getItem(preference) !== 'closed'; } catch { /* Private tab. */ }
  // Direct links always reveal the destination, without changing the saved preference.
  if (links.querySelector('[aria-current="page"]')) open = true;
  const caret = icon('downSmall');
  caret.classList.add('df-caret');
  const trigger = h('button', {
    type: 'button', class: 'df-group-toggle', 'aria-controls': id, 'aria-expanded': String(open),
    onclick: () => {
      open = !open;
      trigger.setAttribute('aria-expanded', String(open));
      try { localStorage.setItem(preference, open ? 'open' : 'closed'); } catch { /* Tab only. */ }
    },
  }, label, caret);
  return h('div', { class: 'df-group', role: 'group', 'aria-label': label }, trigger, links);
}

/** One Telos-style navigation panel shared by the board and the private reader.
 * Its links and controls stay mounted when switching between desktop and phone. */
export function sidebar(page, { folders, tools, footer, site, section, standalone = false } = {}) {
  const brand = (variant = 'compact') => h('img', {
    class: 'df-name', src: '/assets/brand/' + variant + '-on-dark.svg', alt: 'Distribution Factory by TelosPlatforms',
  });
  const toggle = h('button', { type: 'button', class: 'df-toggle' });
  const heading = h('div', { class: 'df-heading' }, h('div', {}, brand(), site), toggle);
  const home = !standalone && h('a', {
    id: 'campaigns', href: '/campaigns', title: 'Campaigns', 'aria-label': 'Campaigns',
    'aria-current': section === 'campaigns' && !folders ? 'page' : null,
  }, icon('campaign'), h('span', {}, 'Campaigns'));
  function link(key) {
    const [name, symbol] = sections[key];
    return h('a', { href: '/' + key, title: name, 'aria-label': name, 'aria-current': section === key ? 'page' : null },
      icon(symbol), h('span', {}, name));
  }
  const label = 'HARO inbox';
  const inbox = h(folders ? 'button' : 'a', {
    title: label, 'aria-label': label, href: folders ? null : '/haro/',
    'aria-current': folders || section === 'haro/' ? 'page' : null,
  }, icon('mail'), h('span', {}, label));
  if (folders) {
    const caret = icon('downSmall');
    caret.classList.add('df-caret');
    inbox.append(caret);
    inbox.setAttribute('aria-controls', folders.id);
    inbox.setAttribute('aria-expanded', 'true');
    inbox.onclick = () => {
      folders.hidden = !folders.hidden;
      inbox.setAttribute('aria-expanded', String(!folders.hidden));
    };
    folders.classList.add('df-folders');
  }
  const nav = h('nav', { class: 'df-nav', 'aria-label': 'Navigation' }, standalone ? [inbox, folders, tools] : [
    group('advertising', 'Advertising', home, link('#past'), link('#competitors'), link('ad-drafts'), link('performance')),
    group('research', 'Research', link('aeo-geo'), link('competitors'), link('signals'), link('monitoring')),
    group('content', 'Content & PR', link('content'), link('backlinks'), link('articles'), link('community'), inbox, folders, tools),
    h('div', { class: 'df-setup' }, link('connectors'), link('wallet'), link('websites')),
  ]);
  const panel = h('div', { class: 'df-panel' }, heading, nav, footer);
  const menu = h('button', { type: 'button', 'aria-label': 'Open navigation', 'aria-haspopup': 'dialog' }, icon('menu'));
  const drawer = h('dialog', { class: 'df-drawer', 'aria-label': 'Distribution Factory navigation' });
  const shell = h('aside', { class: 'df-sidebar' }, h('div', { class: 'df-mobile' }, menu, brand('horizontal')), drawer, panel);

  let compact = false;
  try { compact = localStorage.getItem(storageKey) === 'compact'; } catch { /* Private browsing. */ }
  function update() {
    const small = compact && !drawer.open;
    page.classList.toggle('df-compact', small);
    toggle.title = drawer.open ? 'Close navigation' : small ? 'Expand sidebar' : 'Collapse sidebar';
    toggle.setAttribute('aria-label', toggle.title);
    toggle.replaceChildren(icon(drawer.open ? 'close' : small ? 'next' : 'back'));
  }
  toggle.onclick = () => {
    if (drawer.open) return drawer.close();
    compact = !compact;
    try { localStorage.setItem(storageKey, compact ? 'compact' : 'expanded'); } catch { /* Tab only. */ }
    update();
  };
  const onResize = () => { if (!narrow.matches) drawer.close(); };
  menu.onclick = () => {
    drawer.append(panel);
    drawer.showModal();
    narrow.addEventListener('change', onResize);
    update();
    toggle.focus();
    const current = nav.querySelector('[aria-current="page"], [aria-pressed="true"]');
    if (current && current.getBoundingClientRect().bottom > nav.getBoundingClientRect().bottom)
      current.scrollIntoView({ block: 'center' });
  };
  drawer.onclose = () => {
    narrow.removeEventListener('change', onResize);
    shell.append(panel);
    update();
  };
  // Dismiss the drawer before opening an import, mail or topic dialog.
  drawer.addEventListener('click', (event) => {
    const action = event.target.closest('button,a');
    if (event.target === drawer || (action && action !== toggle && !action.hasAttribute('aria-expanded'))) drawer.close();
  }, true);
  update();
  function highlight(key) {
    const next = nav.querySelector('a[href="/' + CSS.escape(key) + '"]');
    if (!next || next.getAttribute('aria-current') === 'page') return;
    nav.querySelector('[aria-current="page"]')?.removeAttribute('aria-current');
    next.setAttribute('aria-current', 'page');
  }
  return { shell, highlight };
}
