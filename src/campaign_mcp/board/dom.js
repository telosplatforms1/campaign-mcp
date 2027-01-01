/** Build an element. Strings always become text, never HTML. */
export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith('on')) element.addEventListener(name.slice(2), value);
    else if (name === 'style') for (const [key, part] of Object.entries(value)) element.style.setProperty(key, part);
    else if (name in element && typeof value !== 'string') element[name] = value;
    else element.setAttribute(name, value === true ? '' : value);
  }
  element.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return element;
}

const paths = {
  clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
  calendar: 'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2M7 3v4M17 3v4M3 10h18',
  wallet: 'M20 8V6a2 2 0 0 0-2-2H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H5a2 2 0 0 1-2-2V6m18 6h-5a2 2 0 1 0 0 4h5m-5-2h.1',
  plug: 'M14 3v4m5-4v4M11 7h11M12 7v3a4.5 4.5 0 0 0 9 0V7M16.5 15v1a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5v-3m-2 0h4V9H2z',
  draft: 'M14 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-9M17 3a2.8 2.8 0 0 1 4 4L12 16l-5 1 1-5Z',
  chart: 'M3 3v18h18M7 14l5-5 4 3 5-7M16 5h5v5',
  search: 'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM16 16l6 6M10 6v8M6 10h8',
  chain: 'M10 13a5 5 0 0 0 7 .5l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7-.5l-3 3a5 5 0 0 0 7 7l2-2',
  file: 'M14 2H5v20h14V7ZM14 2v6h5M9 12h6M9 16h6',
  article: 'M5 5H2v14a2 2 0 0 0 2 2h15a2 2 0 0 0 2-2V3H6v16a2 2 0 0 1-2 2M10 7h7M10 12h7M10 16h4',
  pulse: 'M2 12h5l3-9 4 18 3-9h5',
  settings: 'M2 6h4m4 0h12M2 18h12m4 0h4M6 4h4v4H6zM14 16h4v4h-4z',
  campaign: 'M3 9h5l12-5v16L8 15H3zM8 9v6l2 6H6l-2-6',
  mail: 'M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM3 7l9 6 9-6',
  past: 'M3 12a9 9 0 1 0 2-6L3 8m0-5v5h5m4 0v5l3 2',
  compare: 'M3 19h18M6 15V9m6 6V4m6 11v-4',
  menu: 'M3 5h18M3 12h18M3 19h18',
  downSmall: 'M6 9l6 6 6-6',
  close: 'M6 6l12 12M6 18L18 6',
  like: 'M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z',
  comment: 'M4 5h16v11H10l-5 4v-4H4z',
  share: 'M5 12v7h14v-7M12 15V4M8 8l4-4 4 4',
  save: 'M7 4h10v16l-5-4-5 4z',
  repost: 'M5 9l3-3 3 3M8 6v10h6M19 15l-3 3-3-3M16 18V8h-6',
  up: 'M12 5l7 8h-4v6H9v-6H5z',
  down: 'M12 19l7-8h-4V5H9v6H5z',
  next: 'M9 5l7 7-7 7',
  open: 'M6 9l6 6 6-6',
  back: 'M15 5l-7 7 7 7',
  sound: 'M4 10v4h4l5 4V6L8 10zM16 9a4 4 0 0 1 0 6M18 6a8 8 0 0 1 0 12',
  muted: 'M4 10v4h4l5 4V6L8 10zM17 10l4 4M21 10l-4 4',
  remove: 'M6 6l12 12M18 6L6 18',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  edit: 'M5 19l1-4L16 5l3 3L9 18zM14 7l3 3',
  more: 'M6 12h.01M12 12h.01M18 12h.01',
};

export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.classList.add('icon');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', paths[name]);
  svg.append(path);
  return svg;
}

const svg = (name, props) => {
  const element = document.createElementNS('http://www.w3.org/2000/svg', name);
  for (const [key, value] of Object.entries(props)) element.setAttribute(key, value);
  return element;
};

/** A small circle for where a campaign stands. In review, it fills as graphics are approved. */
export function progress(state, share = 0) {
  const mark = svg('svg', { viewBox: '0 0 16 16', class: `mark ${state}`, 'aria-hidden': 'true' });
  const solid = state === 'approved';
  mark.append(svg('circle', { cx: 8, cy: 8, r: 6.5, class: solid ? 'fill' : 'edge' }));
  if (state === 'review') mark.append(svg('circle', { cx: 8, cy: 8, r: 2.25, class: 'pie', pathLength: 100, 'stroke-dasharray': `${share * 100} 100` }));
  if (solid || state === 'past') mark.append(svg('path', { d: 'M5 8.2l2.1 2.1L11 6.2', class: 'tick' }));
  if (state === 'changes') mark.append(svg('path', { d: 'M8 4.8v3.8M8 11h.01', class: 'tick' }));
  return mark;
}
