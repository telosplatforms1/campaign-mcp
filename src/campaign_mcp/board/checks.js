/** Measuring text and pictures against a placement's published limits. */

export const ratioOf = (name) => { const [width, height] = name.split(':').map(Number); return width / height; };
const distance = (one, two) => Math.abs(Math.log(one / two));
export const length = (text) => [...text].length;
export const list = (value) => (Array.isArray(value) ? value : value ? [value] : []);

/** The published ratio closest to a picture, and whether the picture already fits it. */
export function closestRatio(spec, info) {
  const names = spec.media.ratios || [];
  if (!info?.width || !names.length) return { name: names[0], fits: true };
  const actual = info.width / info.height;
  const name = names.reduce((best, next) => (distance(ratioOf(next), actual) < distance(ratioOf(best), actual) ? next : best));
  return { name, fits: distance(ratioOf(name), actual) < 0.03 };
}

/** The item's own text, with the board's shared text behind it. */
export const textOf = (board, item) => ({ ...board.text, ...item.text });

/** Reasons the platform may refuse the files. Cuts and crops are left out, because the drawing shows them. */
export function check(spec, media) {
  const found = [];
  const { platform } = spec;
  const wanted = spec.media.type;
  const noun = wanted === 'video' ? 'video' : 'image';
  const one = { video: 'a video', image: 'an image', any: 'an image or video' }[wanted];

  if (wanted !== 'none') {
    if (media.length < spec.media.min_items) {
      found.push(spec.media.min_items === 1 ? `Add ${one}.`
        : `Add at least ${spec.media.min_items} ${noun}s. This has ${media.length}.`);
    }
    if (media.length > spec.media.max_items) found.push(`${platform} shows up to ${spec.media.max_items} ${noun}s here. This has ${media.length}.`);
  }
  media.forEach(({ type, info }, index) => {
    const which = media.length > 1 ? `Slide ${index + 1}` : type === 'video' ? 'The video' : 'The image';
    if (wanted === 'video' && type === 'image') found.push('Shown as a still image. This placement plays video.');
    if (wanted === 'image' && type === 'video') found.push(`${media.length > 1 ? `Slide ${index + 1} is a video. ` : ''}This placement uses images, not video.`);
    if (info?.failed) { found.push(`${which} cannot be played in this browser.`); return; }
    if (!info?.width) return;
    const [width, height] = spec.media.minimum || [0, 0];
    if (Math.min(info.width, info.height) < Math.min(width, height)) {
      found.push(`${which} is too small at ${info.width} × ${info.height}. The minimum is ${width} × ${height}.`);
    }
    if (spec.media.max_seconds && info.duration > spec.media.max_seconds) {
      found.push(`The video runs ${Math.round(info.duration)} seconds. The limit is ${spec.media.max_seconds}.`);
    }
  });
  if (spec.media.every_ratio && media.length && media.every(({ info }) => info?.width)) {
    for (const name of spec.media.ratios) {
      if (!media.some(({ info }) => distance(info.width / info.height, ratioOf(name)) < 0.03)) found.push(`Add a ${name} image.`);
    }
  }
  return found;
}
