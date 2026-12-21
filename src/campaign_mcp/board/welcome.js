const telos = document.querySelector('#telos');
const local = document.querySelector('#local');
const fallback = document.querySelector('#fallback');
const status = document.querySelector('[role=status]');
const endpoint = location.pathname;
let signedIn = false;
let timer;

async function post(path, data) {
  const response = await fetch(path, { method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(data || {}) });
  if (!response.ok) throw new Error('Could not reach setup. Start Distribution Factory again.');
  return response.json();
}

function failed(error) {
  clearTimeout(timer);
  status.textContent = error.message;
  telos.disabled = local.disabled = false;
}

async function choose(mode) {
  clearTimeout(timer);
  telos.disabled = local.disabled = true;
  const result = await post(endpoint + '?choice=' + mode);
  location.replace('/connectors#' + result.choice);
}

async function check() {
  const state = await post(endpoint);
  if (state.choice) return location.replace('/connectors#' + state.choice);
  signedIn = state.signed_in;
  document.querySelector('#access-choice').hidden = signedIn || state.reporting_only;
  document.querySelector('#access').value = state.reporting_only ? 'read' : 'ads';
  if (signedIn) {
    telos.textContent = 'Continue with Telos';
  }
  status.textContent = '';
  telos.disabled = local.disabled = false;
}

local.onclick = () => {
  if (!signedIn) return choose('open_source').catch(failed);
  // Reviewing local setup must not switch the active account or save a preference.
  window.open('/connectors#open_source', '_blank', 'noopener,noreferrer');
  status.textContent = 'To switch, sign out in the Open source tab of Connectors, then return here and choose Set up apps locally.';
};
window.addEventListener('focus', async () => {
  if (!signedIn || local.disabled) return;
  try {
    const state = await post(endpoint);
    if (!state.signed_in) location.reload();
  } catch (error) { failed(error); }
});
telos.onclick = async () => {
  if (signedIn) return choose('telos').catch(failed);
  const tab = window.open('about:blank', '_blank');
  if (tab) tab.opener = null;
  telos.disabled = true;
  try {
    const {url} = await post('/api/connectors', { action:'telos_login', read_only:document.querySelector('#access').value === 'read' });
    if (tab && !tab.closed) tab.location.replace(url);
    else { fallback.href = url; fallback.hidden = false; }
    status.textContent = 'Finish signing in with Telos in the new tab. Setup will continue automatically.';
    const deadline = Date.now() + 600000;
    async function poll() {
      const state = await post(endpoint);
      if (state.choice) return;
      if (state.signed_in) return choose('telos');
      if (Date.now() > deadline || tab?.closed) {
        telos.disabled = false;
        status.textContent = 'Sign-in is unfinished. Try again or choose local setup.';
        return;
      }
      timer = setTimeout(() => poll().catch(failed), 1000);
    }
    await poll();
  } catch (error) {
    tab?.close();
    failed(error);
  }
};
check().catch(failed);
