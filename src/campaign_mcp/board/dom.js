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
