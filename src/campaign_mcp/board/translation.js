import { h } from './dom.js';
import { list, textOf } from './checks.js';

const names = { codex: 'Codex', claude: 'Claude Code' };

// Without a browser model, hide the action only for clear English phrases in every line.
function englishPhrases(lines) {
  const common = /\b(the|your|you|our|with|for|from|and|get|try|start|save|learn|shop|buy|free|today|now|more|this|that|are|how|can|we|to)\b/gi;
  return lines.every(line => /^[\x00-\x7f’“”–—…]+$/.test(line) && line.match(common)?.length >= 2);
}

// Never trigger a model download to decide whether to show a button.
async function knownEnglish(lines) {
  const detector = globalThis.LanguageDetector;
  if (!detector || await detector.availability() !== 'available') return englishPhrases(lines);
  const model = await detector.create();
  try {
    for (const line of new Set(lines)) {
      const [top] = await model.detect(line);
      if (top?.detectedLanguage !== 'en' || top.confidence < 0.9) return false;
    }
    return true;
  } finally { model.destroy(); }
}

export function wording(view, item, spec) {
  const text = textOf(view.data.board, item);
  const fields = Object.entries(spec.text).map(([key, rule]) =>
    [rule.count ? rule.label + 's' : rule.label, list(text[key])]).filter(([, values]) => values.length);
  if (item.hook) fields.unshift(['Hook', [item.hook]]);
  const lines = fields.flatMap(([, values]) => values).filter(value => /\p{L}/u.test(value));
  const box = h('div', { class: 'fields' });
  const key = JSON.stringify([view.data.revision, item.id]);
  const state = view.translations.get(key) || {};
  view.translations.set(key, state);
  const clients = view.translationClients || [];

  async function translate(client) {
    state.client = client;
    state.error = '';
    state.busy = true;
    render();
    try {
      const result = await view.send('/items/' + encodeURIComponent(item.id) + '/translate', 'POST', { client });
      state.english = new Map(result.lines);
      state.show = true;
    } catch (error) { state.error = error.message; }
    finally { state.busy = false; state.render(); }
  }

  function render() {
    const controls = h('div', { class: 'translation', role: 'group', 'aria-label': 'Ad translation' });
    if (!view.translationClients) {
      controls.append(h('small', {}, 'To translate to English, reopen this board from a new coding agent session.'));
    } else if (state.english) {
      controls.append(h('button', { type: 'button', class: 'plain', onclick: () => {
        state.show = !state.show;
        render();
        box.querySelector('button')?.focus();
      } }, state.show ? 'Show original' : 'Show English'),
      h('small', {}, state.show ? 'Translated by ' + names[state.client] : 'Original copy'));
    } else if (state.busy) {
      controls.append(h('small', { role: 'status' }, 'Translating with ' + names[state.client] + '…'));
    } else {
      if (clients.length > 1) controls.append(h('strong', {}, 'Translate to English'));
      for (const client of clients) {
        controls.append(h('button', { type: 'button', class: 'plain', onclick: () => translate(client) },
          clients.length > 1 ? names[client] : 'Translate to English'));
      }
      if (state.error) controls.append(h('small', { role: 'alert' }, state.error));
    }
    box.replaceChildren(...((!view.translationClients || clients.length) && lines.length && !state.hide ? [controls] : []),
      ...fields.map(([label, values]) => h('div', { class: 'field' },
        h('div', { class: 'label' }, h('span', {}, label)),
        values.map(value => h('p', state.show ? { lang: 'en' } : {}, state.show ? state.english.get(value) ?? value : value)))));
  }
  state.render = render;
  render();
  if ((!view.translationClients || clients.length) && lines.length && !state.checked) {
    state.checked = true;
    knownEnglish(lines).catch(() => englishPhrases(lines)).then(english => {
      if (english && !state.client) { state.hide = true; state.render(); }
    });
  }
  return box;
}
