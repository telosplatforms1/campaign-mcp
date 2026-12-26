// Include once on the landing route. The host's consent manager controls reuse.
(() => {
  if (window.dfAttribution) return;
  const signup = document.currentScript?.dataset.signupUrl;
  const query = new URLSearchParams(location.search);
  const utms = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content'];
  const clickKeys = ['gclid', 'fbclid', 'ttclid', 'twclid', 'li_fat_id', 'rdt_cid', 'click_id', 'msclkid'];
  const valid = key => query.getAll(key).length === 1 && /^[\w.~-]{1,512}$/.test(query.get(key));
  const clicks = clickKeys.filter(key => query.has(key));
  if (!utms.every(valid) || clicks.length !== 1 || !valid(clicks[0])) return;
  const tags = Object.fromEntries([...utms, clicks[0]].map(k => [k, query.get(k)]));
  const originals = new Map();
  const seen = new Set();
  const panel = document.querySelector('[data-df-consent]');
  let allowed = false;
  function track(kind) {
    if (!allowed) return;
    const id = ['df', kind, tags.utm_content, clicks[0], tags[clicks[0]]].join(':');
    if (seen.has(id)) return;
    try {
      if (sessionStorage.getItem(id)) return;
      sessionStorage.setItem(id, '1');
    } catch { /* In-memory deduplication when storage is unavailable. */ }
    seen.add(id);
    const detail = {event: 'df_' + kind, event_id: id, tags: {...tags}};
    (window.dataLayer ||= []).push(detail);
    window.dispatchEvent(new CustomEvent('df:attribution', {detail}));
  }
  function decorate(link) {
    if (!allowed || !link) return;
    const url = new URL(link.href);
    if (!link.hasAttribute('data-df-signup') &&
        (!signup || url.origin + url.pathname !== signup)) return;
    if (url.protocol !== 'https:' || url.username || url.password) return;
    if (!originals.has(link)) originals.set(link, link.getAttribute('href'));
    for (const key of clickKeys) url.searchParams.delete(key);
    for (const [key, value] of Object.entries(tags)) url.searchParams.set(key, value);
    link.href = url.href;
    return true;
  }
  function consent(value) {
    allowed = value === true;
    if (panel) panel.hidden = true;
    if (allowed) {
      document.querySelectorAll('a[href]').forEach(decorate);
      track('landing');
    } else {
      for (const [link, href] of originals) link.setAttribute('href', href);
      originals.clear();
    }
  }
  window.dfAttribution = {consent, tags: () => allowed ? {...tags} : null};
  document.addEventListener('click', event => {
    if (decorate(event.target.closest?.('a[href]'))) track('cta');
  }, true);
  if (panel) {
    panel.hidden = false;
    panel.querySelector('[data-df-allow]').onclick = () => consent(true);
    panel.querySelector('[data-df-deny]').onclick = () => consent(false);
  }
})();
