// Server only. Call from authenticated signup and verified payment handlers.
// Public parameters identify the click only. Never trust them for account, amount or consent.
import {createHash} from 'node:crypto';

const keys = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content'];
const clicks = ['gclid', 'fbclid', 'ttclid', 'twclid', 'li_fat_id', 'rdt_cid', 'click_id', 'msclkid'];
export function capture(url, consent) {
  if (consent !== true) return null;
  const params = new URL(url).searchParams;
  const present = clicks.filter(k => params.has(k));
  if (present.length !== 1) return null;
  const tags = {};
  for (const k of [...keys, present[0]]) {
    if (params.getAll(k).length !== 1 || !/^[\w.~-]{1,512}$/.test(params.get(k))) return null;
    tags[k] = params.get(k);
  }
  return tags;
}

// enqueue must atomically insert on a unique event_id in your durable outbox.
export async function conversion({kind, accountId, tags, consent, payment}, enqueue) {
  if (consent !== true || !tags) return;
  if (!accountId || !['signup', 'purchase'].includes(kind)) throw Error('Missing account or event');
  const clean = capture('https://local.invalid/?' + new URLSearchParams(tags), true);
  if (!clean) throw Error('Invalid campaign attribution');
  const event_id = createHash('sha256').update(JSON.stringify(['df', kind, String(accountId)])).digest('hex');
  const event = {kind, event_id, tags: clean};
  if (kind === 'purchase') {
    if (payment?.settled !== true || payment?.first !== true) return;
    if (!Number.isFinite(payment.value) || payment.value <= 0 || !/^[A-Z]{3}$/.test(payment.currency)) {
      throw Error('Require positive settled amount and currency');
    }
    Object.assign(event, {value: payment.value, currency: payment.currency});
  }
  await enqueue(event);
  return event_id;
}
