/* MLGR — interface language: Ukrainian (the language the pages are written in), English, Italian, Slovak.

   The pages and app.js are written in Ukrainian. For another language every Ukrainian text node and
   attribute is looked up by its Ukrainian text in the dictionary (i18n-dict.js) — while the page is
   parsed and whenever the app inserts or changes something. Lines with {0}, {1} are patterns for
   text with numbers or names in it; the parts in braces are translated too when the dictionary
   has them.

   Not translated: what the user typed, and the document itself (.dv-sheet: the A4 previews are in
   the report's own language — services/locale.py), except the editing controls on the sheets.

   Loaded in <head> before anything else, so nothing shows up in Ukrainian first. */
(function () {
  'use strict';
  const LANGS = { uk: 'Українська', en: 'English', it: 'Italiano', sk: 'Slovenčina' };
  const read = key => { try { return localStorage.getItem(key); } catch { return null; } };
  const write = (key, value) => { try { localStorage.setItem(key, value); } catch { /* private mode */ } };

  function detect() {
    for (const tag of navigator.languages || [navigator.language || '']) {
      const code = String(tag).slice(0, 2).toLowerCase();
      if (code === 'uk' || code === 'ru' || code === 'be') return 'uk';
      if (code === 'it') return 'it';
      if (code === 'sk' || code === 'cs') return 'sk';
      if (code === 'en') return 'en';
    }
    return 'en';
  }

  const stored = read('mlgr_lang');
  const lang = LANGS[stored] ? stored : detect();
  document.documentElement.lang = lang;

  const api = window.i18n = {
    lang,
    names: LANGS,
    locale: { uk: 'uk-UA', en: 'en-GB', it: 'it-IT', sk: 'sk-SK' }[lang],
    missing: new Set(),            // Ukrainian text met without a translation (for checking coverage)
    t: text => text,
    set(next) {
      if (!LANGS[next] || next === lang) return;
      write('mlgr_lang', next);
      location.reload();
    },
  };

  /* ── the language switcher: <span data-lang-switch></span> anywhere on a page ── */
  const GLOBE = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>';
  function mountSwitchers(root) {
    root.querySelectorAll?.('[data-lang-switch]:not([data-mounted])').forEach(slot => {
      slot.dataset.mounted = '1';
      slot.classList.add('lang-switch');
      slot.setAttribute('translate', 'no');
      slot.innerHTML = GLOBE + `<select aria-label="Language / Мова / Lingua">${
        Object.entries(LANGS).map(([code, name]) => `<option value="${code}" ${code === lang ? 'selected' : ''}>${name}</option>`).join('')
      }</select>`;
      slot.querySelector('select').addEventListener('change', e => api.set(e.target.value));
    });
  }

  if (lang === 'uk') {
    new MutationObserver(records => records.forEach(r => r.addedNodes.forEach(n => n.nodeType === 1 && mountSwitchers(n.parentNode || n))))
      .observe(document.documentElement, { childList: true, subtree: true });
    document.addEventListener('DOMContentLoaded', () => mountSwitchers(document));
    return;
  }

  /* ── dictionary ── */
  const CYR = /[А-Яа-яІіЇїЄєҐґ]/;
  const norm = s => String(s).replace(/\s+/g, ' ').trim();
  const column = { en: 1, it: 2, sk: 3 }[lang];     // a row without this language: English
  const exact = new Map();
  const patterns = [];
  for (const row of (window.MLGR_DICT || [])) {
    const key = norm(row[0]);
    const value = row[column] ?? row[1];
    if (!key || value == null) continue;
    if (/\{\d\}/.test(key)) {
      const parts = key.split(/(\{\d\})/);
      const order = [];
      const source = parts.map(part => {
        const m = part.match(/^\{(\d)\}$/);
        if (m) { order.push(Number(m[1])); return '(.+?)'; }
        return part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      }).join('');
      // the more fixed text a pattern has, the earlier it is tried
      patterns.push({ re: new RegExp(`^${source}$`, 's'), order, value, weight: key.replace(/\{\d\}/g, '').length });
    } else {
      exact.set(key, value);
    }
  }
  patterns.sort((a, b) => b.weight - a.weight);

  function translate(text) {
    const key = norm(text);
    if (!key || !CYR.test(key)) return null;
    if (exact.has(key)) return exact.get(key);
    for (const p of patterns) {
      const m = key.match(p.re);
      if (!m) continue;
      let out = p.value;
      p.order.forEach((n, i) => {
        const part = m[i + 1];
        out = out.replace(`{${n}}`, translate(part) ?? part);
      });
      return out;
    }
    api.missing.add(key);
    return null;
  }
  api.t = text => translate(text) ?? text;

  /* ── applying it to the page ── */
  // text inside these is never translated (code, what the user typed, formulas)...
  const SKIP_TEXT = 'script, style, textarea, code, pre, datalist, .katex, [translate="no"], [contenteditable="true"], [contenteditable="plaintext-only"]';
  // ...and these are not looked into at all; the others still get their placeholder / title translated
  const SKIP_TREE = 'script, style, datalist, .katex, [translate="no"]';
  const SHEET = '.dv-sheet';
  // editing controls placed on the document sheets: those are interface
  const SHEET_UI = '.dv-hover, .dv-fig-tools, .dv-note, .dv-pagebreak, .dv-add, .dv-blk-del, .dv-fig-lost, .dv-f-empty, .dv-add-gap';
  // data-type / data-fx-type / data-inline: text the landing page types out or renders with formulas
  const ATTRS = ['placeholder', 'title', 'aria-label', 'alt', 'label', 'data-ph', 'data-words', 'data-tip', 'data-type', 'data-fx-type', 'data-inline'];

  function isDocumentText(el) {
    return el.closest(SHEET) && !el.closest(SHEET_UI);
  }

  function translateText(node) {
    const el = node.parentElement;
    if (!el || el.closest(SKIP_TEXT) || isDocumentText(el)) return;
    const value = node.nodeValue;
    if (!CYR.test(value)) return;
    const out = translate(value);
    if (out == null) return;
    const lead = value.match(/^\s*/)[0], trail = value.match(/\s*$/)[0];
    const next = lead + out + trail;
    if (next !== value) node.nodeValue = next;
  }

  function translateAttrs(el) {
    for (const name of ATTRS) {
      const value = el.getAttribute(name);
      if (!value || !CYR.test(value)) continue;
      if (name === 'title' && isDocumentText(el)) continue;
      const out = name === 'data-words'
        ? value.split('|').map(w => translate(w) ?? w).join('|')
        : translate(value);
      if (out != null && out !== value) el.setAttribute(name, out);
    }
  }

  function translateTree(root) {
    if (root.nodeType === 3) { translateText(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 9) return;
    if (root.nodeType === 1) {
      if (root.closest(SKIP_TREE)) return;
      translateAttrs(root);
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: n => (n.nodeType === 1 && n.matches(SKIP_TREE) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (n.nodeType === 3) translateText(n);
      else translateAttrs(n);
    }
  }

  new MutationObserver(records => {
    for (const r of records) {
      if (r.type === 'childList') {
        r.addedNodes.forEach(n => {
          translateTree(n);
          if (n.nodeType === 1) mountSwitchers(n.parentNode || n);
        });
      } else if (r.type === 'characterData') {
        translateText(r.target);
      } else if (r.type === 'attributes') {
        if (!r.target.closest(SKIP_TREE)) translateAttrs(r.target);
      }
    }
  }).observe(document.documentElement, {
    childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS,
  });

  document.addEventListener('DOMContentLoaded', () => {
    translateTree(document.documentElement);
    mountSwitchers(document);
  });

  // Native dialogs get their text from app.js as a string
  for (const name of ['alert', 'confirm', 'prompt']) {
    const original = window[name].bind(window);
    window[name] = (message, ...rest) => original(api.t(String(message ?? '')), ...rest);
  }
})();
