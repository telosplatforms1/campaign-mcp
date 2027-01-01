import { h } from './dom.js';

const methods = { reddit: 'Developer app', linkedin: 'Native OAuth', google: 'Google Cloud', x: 'Developer app',
  meta: 'Developer app', openai: 'Advertiser API key', tiktok: 'Browser sign-in' };
const access = { read: 'Reporting only', read_and_write: 'Reporting and ads', api_key: 'API key' };
const states = {
  connected: 'Connected', configured: 'Key configured', not_connected: 'Not connected', expiring: 'Expiring soon',
  reconnect: 'Reconnect needed', managed_outside: 'Managed externally', setup_required: 'Unavailable',
  unknown: 'Unchecked', no_ad_accounts: 'No ad accounts', signed_out: 'Sign-in needed', expired: 'Expired',
  access_denied: 'Access denied', unauthorized: 'Check credentials', unverified: 'Check failed',
};
const button = (text, onclick, primary = false) => h('button', { type: 'button', class: primary ? 'ws-primary' : '', onclick }, text);
const note = (...parts) => h('p', { class: 'ws-note' }, ...parts);
const external = (href, label) => h('a', { href, class: 'cx-link', target: '_blank', rel: 'noopener noreferrer' }, label);

export async function connectors(page, request) {
  document.title = 'Connectors · Distribution Factory';
  const content = h('div', { class: 'ws-content' });
  const notice = h('p', { class: 'cx-notice', role: 'status' });
  const dialog = h('dialog', { 'aria-labelledby': 'cx-heading' });
  // A closed dialog must not retain a copy of a user-entered credential.
  dialog.addEventListener('close', () => { if (!dialog.open) dialog.replaceChildren(); });
  const onReturn = () => {
    if (!main.isConnected) window.removeEventListener('focus', onReturn);
    else if (!dialog.open && !busy) run(() => load(hosted));
  };
  window.addEventListener('focus', onReturn);
  const browse = button('Setup guides', () => guideDialog());
  const localTab = button('Open source', () => select(false));
  const telosTab = button('Telos', () => select(true));
  const panel = h('div');
  const main = h('main', { class: 'workspace connectors' },
    h('div', { class: 'ws-top' }, h('h1', {}, 'Connectors'), h('div', { class: 'cx-actions' }, browse)), content, dialog);
  page.classList.add('listing');
  page.replaceChildren(main);
  content.append(h('div', { class: 'ws-tabs', role: 'group', 'aria-label': 'Ad account setup' }, telosTab, localTab), notice, panel);

  let names, data, hosted, remote, busy = false;
  // The tab is a display preference only. A deep link must never start consent.
  if (location.hash === '#telos' || location.hash === '#open_source') hosted = location.hash === '#telos';
  const checks = new Map();
  const post = (action, options = {}) => request({ method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ action, ...options }) });

  async function run(task, message = 'Checking connections…') {
    if (busy) return;
    busy = true;
    panel.inert = true;
    browse.disabled = localTab.disabled = telosTab.disabled = true;
    notice.textContent = message;
    try {
      const result = await task();
      notice.textContent = result || '';
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
      panel.inert = false;
      browse.disabled = localTab.disabled = telosTab.disabled = false;
    }
  }

  async function load(checkTelos = false) {
    data = await request();
    if (!data.guides) throw new Error('Open the latest Distribution Factory app to use Setup guides.');
    names = Object.fromEntries(Object.values(data.guides).flatMap(group =>
      Object.values(group).map(g => [g.provider, g.name])));
    if (hosted == null) {
      const preferences = data.preferences || {};
      const sites = Object.keys(preferences);
      let site;
      try { site = sessionStorage.getItem('distribution-factory.site'); } catch { /* Private tab. */ }
      const mode = preferences[site] || (sites.length === 1 && preferences[sites[0]]);
      hosted = mode !== 'open_source';
    }
    remote = null;
    checks.clear();
    render();
    if (checkTelos && data.telos.signed_in) {
      remote = (await post('telos_status')).connections;
      render();
    }
  }

  function select(value) {
    if (!data) return;
    hosted = value;
    history.replaceState(null, '', value ? '#telos' : '#open_source');
    notice.textContent = '';
    render();
  }

  function show(title, body, action, cancel = 'Cancel') {
    const dismiss = button(cancel, () => dialog.close());
    dialog.replaceChildren(h('h2', { id: 'cx-heading' }, title), ...body.filter(Boolean),
      h('div', { class: 'ws-bar' }, dismiss, action));
    if (!dialog.open) dialog.showModal();
    dismiss.focus();
    dialog.scrollTop = 0;
  }

  function guideBody(guide, inline = false) {
    const links = h('div', { class: 'cx-portals' }, guide.links.map(({ label, url }) =>
      h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, label)));
    const steps = h('ol', {}, guide.steps.map(step => h('li', {}, step)));
    const extra = h('div', { class: 'cx-advice' }, note(guide.access), note(guide.cost),
      note(h('strong', {}, 'Troubleshooting'), ' · ', guide.troubleshooting));
    const callback = guide.callback && h('div', { class: 'cx-callback' },
      h('code', {}, guide.callback), button('Copy', async e => {
        const target = e.currentTarget;
        try {
          await navigator.clipboard.writeText(guide.callback);
          target.textContent = 'Copied';
        } catch { target.textContent = 'Select URL to copy'; }
      }));
    return h('div', { class: 'cx-guide' }, links,
      inline ? h('details', {}, h('summary', {}, 'Step-by-step instructions'), steps) : steps,
      callback, inline ? h('details', {}, h('summary', {}, 'Access, costs and troubleshooting'), extra) : extra);
  }

  function guideDialog(provider) {
    const guides = data.guides[hosted ? 'telos' : 'open_source'];
    const list = Object.values(guides);
    const picker = h('select', { 'aria-label': 'Provider guide' }, list.map(g =>
      h('option', { value: g.provider }, g.name)));
    picker.value = provider || list[0].provider;
    const body = h('div');
    const go = h('button', { type: 'button', class: 'ws-primary' });
    function update() {
      const key = picker.value;
      const guide = guides[key];
      body.replaceChildren(guideBody(guide));
      const row = !hosted && (data.local.find(r => r.platform === key) ||
        (data.research.keys[key] && { ...data.research.keys[key], platform: key }));
      const canEdit = row && (row.saved.length || row.environment.length < Object.keys(guide.fields).length);
      go.hidden = !canEdit;
      go.textContent = canEdit ? (row.saved.length ? 'Manage credentials' : 'Open setup') : '';
      go.onclick = canEdit ? () => setup(row) : null;
    }
    picker.onchange = update;
    update();
    show((hosted ? 'Telos' : 'Open source') + ' setup guide', [picker, body], go, 'Close');
    picker.focus();
  }

  function guideButton(key, label = names[key]) {
    return h('button', { type: 'button', class: 'cx-help', title: 'Setup guide for ' + names[key],
      onclick: () => guideDialog(key) }, label);
  }

  function forget(platform) {
    const name = names[platform];
    const title = name ? 'Disconnect ' + name + '?' : 'Sign out of Telos on this device?';
    show(title, [note(name
      ? 'This removes the saved sign-in from this local profile. Revoke the app separately in your platform settings.'
      : 'Ad tools will use your local credentials. Your connections in Telos will stay in place.')],
    button(name ? 'Disconnect' : 'Sign out', () => {
      dialog.close();
      run(async () => {
        await post(name ? 'disconnect' : 'telos_logout', { platform, confirm: true });
        await load();
        return name ? name + ' disconnected locally.' : 'Signed out of Telos on this device.';
      });
    }, true));
  }

  function telosLogin(read_only, platform, target = {}) {
    // Reserve a tab synchronously so browser popup protection allows a single-click handoff.
    const tab = window.open('about:blank', '_blank');
    if (tab) tab.opener = null;
    run(async () => {
      try {
        const { url, status } = await post(platform ? 'telos_connect' : 'telos_login', { platform, read_only, ...target });
        if (status === 'connected') {
          tab?.close();
          await load(true);
          return names[platform] + ' is already connected.';
        }
        if (tab && !tab.closed) {
          tab.location.replace(url);
        if (tab) {
          const deadline = Date.now() + 300000;
          const poll = setInterval(() => {
            if (!main.isConnected || Date.now() > deadline) return clearInterval(poll);
            if (tab.closed) { clearInterval(poll); onReturn(); }
          }, 750);
        }
        } else {
          const link = external(url, 'Continue in Telos');
          link.onclick = () => dialog.close();
          show('Continue in your browser', [note('Your browser blocked the new tab.')], link);
        }
        return 'After approving access, return here.';
      } catch (error) {
        tab?.close();
        throw error;
      }
    }, 'Opening Telos…');
  }

  function levelSelect(allowAds) {
    return h('select', { 'aria-label': 'Access' }, h('option', { value: 'read' }, 'Reporting only'),
      allowAds && !data.reporting_only && h('option', { value: 'ads', selected: hosted }, 'Reporting and ads'));
  }

  function login(platform, previousAccess, connectionId, adding = false) {
    const label = adding && h('input', { required: true, maxLength: 80, placeholder: 'Personal' });
    const level = levelSelect(!hosted || data.telos.can_write);
    if (previousAccess === 'read') level.value = 'read';
    if (previousAccess === 'read_and_write' && level.options.length > 1) level.value = 'ads';
    const apiKey = hosted && platform === 'openai';
    show((adding ? 'Add account for ' : 'Connect ') + names[platform], [
      label && h('label', {}, 'Account label', label), note(hosted
      ? apiKey ? 'Enter your advertiser API key on the Telos page.' : 'Approve this platform in Telos, then return here.'
      : 'Approve access in your browser. The sign-in is saved in this local profile.'),
    !apiKey && h('label', {}, 'Access', level), note('Creating ads still requires separate approval.')],
    button('Continue', () => {
      const readOnly = level.value === 'read';
      if (label) {
        const name = label.value.trim().toLowerCase();
        const taken = name === 'default' || remote.some(r => r.platform === platform && r.label?.toLowerCase() === name);
        label.setCustomValidity(!name || taken ? 'Enter a unique account label.' : '');
        if (!label.reportValidity()) return;
      }
      dialog.close();
      if (hosted) telosLogin(readOnly, platform, adding ? { add_label: label.value.trim() } : { connection_id: connectionId });
      else check(platform, 'connect', readOnly);
    }, true));
  }

  function check(platform, action = 'verify', read_only = true) {
    run(async () => {
      const { status } = await post(action, { platform, read_only });
      data = await request();
      checks.set(platform, status);
      render();
      return names[platform] + ' · ' + (status === 'connected' ? 'Access verified' : states[status]);
    }, action === 'verify' ? 'Checking ' + names[platform] + ' access…' : 'Finish sign-in in your browser within three minutes.');
  }

  const edit = (platform, action, values, confirm = false) => request({
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ platform, action, values, confirm }),
  }, '/credentials');

  function removeCredentials(row) {
    const p = row.platform;
    show('Remove ' + names[p] + ' credentials?', [note('This removes the saved credentials from ' + data.store +
      ' and clears the related local sign-in. Access granted at the provider stays in place.')],
    button('Remove', () => {
      dialog.close();
      run(async () => {
        await edit(p, 'remove', undefined, true);
        await load();
        return names[p] + ' credentials removed.';
      }, 'Removing credentials…');
    }, true));
  }

  function setup(row) {
    const p = row.platform;
    const saved = row.saved.length > 0;
    const grant = !row.external && ['connected', 'expiring', 'reconnect'].includes(row.status);
    const inputs = new Map();
    const controls = Object.entries(data.guides.open_source[p].fields).map(([key, label]) => {
      if (row.environment.includes(key)) return note(label + ' is managed by your environment.');
      const visible = key.endsWith('_ID') || ['DF_WP_SITE', 'DF_WP_USER', 'DF_POSTHOG_SITE', 'DF_AD_ACCOUNTS', 'DF_POSTHOG_REGION'].includes(key);
      const input = h('input', { type: visible ? 'text' : 'password', required: true,
        autocomplete: key.endsWith('_ID') ? 'off' : 'new-password', spellcheck: false, autocapitalize: 'none',
        maxlength: 1024, placeholder: saved ? 'Enter a replacement' : '' });
      inputs.set(key, input);
      return h('label', {}, label, input);
    });
    const error = h('p', { role: 'alert', class: 'cx-error' });
    const form = h('form', { autocomplete: 'off' }, controls);
    const save = button(p === 'google' ? 'Continue to Google' : saved ? 'Replace credentials' : 'Save credentials',
      () => form.requestSubmit(), true);
    const clear = () => inputs.forEach(input => { input.value = ''; });
    form.onsubmit = async event => {
      event.preventDefault();
      if (save.disabled || !inputs.size) return;
      const values = {};
      for (const [key, input] of inputs) {
        let value = input.value.trim();
        if (key === 'DF_AD_ACCOUNTS') {
          try { value = JSON.stringify(JSON.parse(value)); }
          catch { error.textContent = 'Enter the account list as JSON.'; return; }
        }
        if (!value || (key === 'REDDIT_DATA_USER_AGENT' ? /[^ -~]/ : /[^!-~]/).test(value)) {
          error.textContent = 'Enter each credential without spaces or line breaks.';
          input.focus();
          return;
        }
        values[key] = value;
      }
      error.textContent = '';
      const buttons = dialog.querySelectorAll('button, input');
      buttons.forEach(el => { el.disabled = true; });
      dialog.oncancel = e => e.preventDefault();
      const label = save.textContent;
      save.textContent = p === 'google' ? 'Waiting for Google…' : 'Saving…';
      try {
        const pending = edit(p, 'save', values, saved || grant);
        clear();
        await pending;
      } catch (e) {
        error.textContent = e.message;
        return;
      } finally {
        dialog.oncancel = null;
        buttons.forEach(el => { el.disabled = false; });
        save.textContent = label;
      }
      dialog.close();
      await run(async () => {
        await load();
        const current = data.local.find(item => item.platform === p);
        if (current?.ready) login(p);
        return names[p] + ' credentials saved in ' + data.store + '.';
      });
    };
    const actions = [saved && button('Remove credentials', () => removeCredentials(row)), inputs.size > 0 && save];
    show(names[p] + ' setup', [
      guideBody(data.guides.open_source[p], true),
      form, inputs.size > 0 && note('Saved on this device in ' + data.store + '.'),
      grant && note('Saving new credentials replaces the current local sign-in.'),
      error,
    ], actions, 'Cancel');
    inputs.values().next().value?.focus({ preventScroll: true });
  }

  function platformRow(local) {
    const p = local.platform;
    const row = hosted && !remote ? undefined : local;
    const saved = ['connected', 'expiring', 'reconnect'].includes(row?.status);
    const status = hosted ? row?.status || 'unknown' : checks.get(p) || row.status;
    const actions = [];
    if (hosted) {
      if (saved && row.connection_id && remote.find(r => r.platform === p) === row) {
        actions.push(button('Add account', () => login(p, 'read', null, true)));
      }
      if (row && ['not_connected', 'reconnect', 'expiring'].includes(status)) {
        actions.push(button(saved ? 'Reconnect' : 'Connect', () => login(p, saved ? row.access : null, row.connection_id)));
      } else if (row?.access === 'read' && data.telos.can_write && !data.reporting_only) {
        actions.push(button('Change access', () => login(p, null, row.connection_id)));
      }
    } else {
      if (row.ready) actions.push(button(saved ? 'Reconnect' : 'Connect', () => login(p, saved ? row.access : null)));
      if (row.saved.length || row.environment.length < Object.keys(data.guides.open_source[p].fields).length)
        actions.push(button(row.saved.length ? 'Manage' : 'Setup', () => setup(row)));
      if (saved && !row.external) actions.push(button('Disconnect', () => forget(p)));
    }
    const method = !hosted && row.saved.length && !saved ? data.store : row?.automatic ? 'Auto-renews' : row?.expires ? 'Expires ' + row.expires
      : hosted ? p === 'openai' ? 'Advertiser API key' : 'Via Telos' : methods[p];
    return h('tr', {}, h('th', { scope: 'row' }, guideButton(p), hosted && row?.label && note(row.label)),
      h('td', {}, h('span', { class: 'cx-state', 'data-state': status },
        !hosted && !checks.has(p) && status === 'connected' ? 'Sign-in saved' : states[status])),
      h('td', { 'data-label': 'Access' }, status === 'not_connected' ? '—' : row?.access === 'read_and_write' && (data.reporting_only || (hosted && !data.telos.can_write))
        ? 'Reporting only (account supports ads)' : access[row?.access] || '—'),
      h('td', { 'data-label': 'Sign-in' }, method),
      h('td', {}, h('div', { class: 'cx-actions' }, actions)));
  }

  function sources() {
    const { research, telos } = data;
    const details = (key, action, title, state) => h('div', { class: 'ws-row' },
      h('div', {}, guideButton(key, title)), state && h('span', {}, state), action);
    const open = (href, text) => h('a', { href }, text);
    const keyRow = platform => {
      const row = { ...research.keys[platform], platform };
      const managed = (['wordpress', 'ad_export', 'reddit_data'].includes(platform) && row.environment.length > 0) || row.environment.length === Object.keys(data.guides.open_source[platform].fields).length;
      const state = managed ? 'Managed by environment' : row.saved.length ? 'Key saved' : '';
      return details(platform, (!managed || row.saved.length) &&
        button(row.saved.length ? 'Manage' : 'Setup', () => setup(row)), undefined, state);
    };
    const hostedSetup = (key) => telos.origin && external(data.guides.telos[key].links[0].url, 'Open in Telos');
    return h('section', { class: 'cx-sources', 'aria-label': 'Other connectors' },
      hosted && telos.signed_in && (telos.isolated || telos.can_write && !data.reporting_only) && telos.manage_url &&
        external(telos.manage_url, 'Manage in Telos'),
      hosted && telos.origin && external(telos.origin + '/platform/connectors', 'All Telos connectors'),
      hosted ? details('github', hostedSetup('github'))
        : details('github', button('Setup', () => guideDialog('github')), 'Project files'),
      hosted ? details('posthog', hostedSetup('posthog'))
        : details('posthog', button('Setup', () => guideDialog('posthog')), 'Analytics & revenue'),
      details('research', open('/signals', 'View signals')),
      !hosted && [keyRow('xai'), keyRow('perplexity'), research.keys.parallel && keyRow('parallel'), research.keys.exa && keyRow('exa'), keyRow('dataforseo'), keyRow('x_library'), research.keys.reddit_data && keyRow('reddit_data'), research.keys.ad_export && keyRow('ad_export'), research.keys.wordpress && keyRow('wordpress')],
      details('ai_search', open('/wallet', 'Wallet')),
      details('haro', open('/haro/', 'HARO inbox')));
  }

  function render() {
    const { signed_in, isolated } = data.telos;
    localTab.setAttribute('aria-pressed', String(!hosted));
    telosTab.setAttribute('aria-pressed', String(hosted));
    const testControls = hosted && isolated && h('div', { class: 'cx-intro' },
      note('Test profile. Connect through Telos with reporting access. Previous campaign history stays separate.'),
      signed_in && button('Sign out of test profile', () => forget()));
    const upgrade = hosted && signed_in && !isolated && !data.reporting_only && !data.telos.can_write &&
      h('div', { class: 'cx-intro' },
        note('This DF session has reporting access only. To prepare ads, authorize ad management in Telos. Each ad still requires approval.'),
        button('Enable ad management', () => telosLogin(false)));
    const title = hosted ? (signed_in ? 'Signed in to Telos' : 'Connect through Telos') : 'Ad accounts on this device';
    const level = levelSelect(!isolated);
    const controls = hosted && !signed_in && h('div', { class: 'cx-actions' },
      !isolated && !data.reporting_only && level,
      button('Sign in to Telos', () => telosLogin(level.value === 'read'), true));
    const headers = ['Platform', 'Status', 'Access', 'Sign-in', 'Actions'];
    const providers = hosted ? remote || [...data.local, { platform: 'microsoft' }] : data.local;
    panel.replaceChildren(...[testControls, controls, upgrade,
      !hosted && !isolated && signed_in && h('div', { class: 'cx-intro' },
        note('Telos is active. Sign out to use local credentials.'), button('Sign out', () => forget())),
      hosted && !signed_in
        ? h('ul', { class: 'cx-providers' }, providers.map(({ platform }) => h('li', {}, guideButton(platform))))
        : h('table', { 'aria-label': title }, h('thead', {}, h('tr', {}, headers.map(label => h('th', { scope: 'col' }, label)))),
          h('tbody', {}, providers.map(platformRow))),
      sources()].filter(Boolean));
  }
  await run(() => load(true));
}
