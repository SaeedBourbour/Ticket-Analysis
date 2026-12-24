/**
 * Auto text direction for note / free-text fields and displayed notes.
 *
 * Rule (explicit product requirement):
 *   - If text contains ANY Persian/Arabic letter → RTL (right-aligned)
 *   - Otherwise → LTR (left-aligned)
 *
 * Covers: input[type=text|search|…], textarea (incl. readonly), contenteditable,
 * and display containers such as .row-value / .auto-dir (e.g. Service Description).
 */
(function () {
  'use strict';

  /* Persian + Arabic letters (enough to detect FA words in mixed notes) */
  var PERSIAN_OR_ARABIC = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/;

  var SKIP_INPUT_TYPES = {
    button: 1, submit: 1, reset: 1, checkbox: 1, radio: 1,
    file: 1, hidden: 1, image: 1, range: 1, password: 1,
    number: 1, email: 1, url: 1, tel: 1, date: 1, time: 1,
    datetime: 1, 'datetime-local': 1, month: 1, week: 1, color: 1
  };

  var SKIP_CLOSEST = [
    'nav', '.navbar', '.dropdown-menu', '.pagination',
    '.btn-group', 'button', '.modal-footer',
    '.form-progress', '.progress-step', '.progress-step-label',
    '[data-no-auto-dir]', '.no-auto-dir'
  ].join(',');

  var DISPLAY_SELECTOR = [
    'div.row-value', 'div.sd-info-value', 'span.sd-info-value',
    'div.form-control-plaintext',
    'div.auto-dir', 'span.auto-dir', 'p.auto-dir', 'td.auto-dir',
    '.text-auto-dir', '.auto-dir',
    '#service_description',
    '[id$="_description"]',
    'td'
  ].join(', ');

  function containsPersian(text) {
    if (text == null) return false;
    return PERSIAN_OR_ARABIC.test(String(text));
  }

  /**
   * @returns {'rtl'|'ltr'}
   * Empty / digits-only / English-only → ltr
   * Any Persian/Arabic letter anywhere in the text → rtl
   */
  function detectDir(text) {
    return containsPersian(text) ? 'rtl' : 'ltr';
  }

  function shouldSkip(el) {
    if (!el || el.nodeType !== 1) return true;
    if (el.hasAttribute('data-no-auto-dir') || el.classList.contains('no-auto-dir')) return true;
    try {
      if (el.closest && el.closest(SKIP_CLOSEST)) return true;
    } catch (e) { /* ignore */ }
    return false;
  }

  function isTextInput(el) {
    if (!el || el.nodeType !== 1) return false;
    if (shouldSkip(el)) return false;
    var tag = el.tagName;
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      var type = (el.getAttribute('type') || 'text').toLowerCase();
      if (SKIP_INPUT_TYPES[type]) return false;
      return true;
    }
    if (el.isContentEditable) return true;
    return false;
  }

  function getFieldText(el) {
    if (el.isContentEditable) return el.textContent || '';
    if (typeof el.value === 'string') return el.value;
    return el.textContent || '';
  }

  function applyDir(el, dir) {
    el.setAttribute('dir', dir);
    el.style.setProperty('direction', dir);
    el.style.setProperty('text-align', dir === 'rtl' ? 'right' : 'left');
    el.style.setProperty('unicode-bidi', 'plaintext');
  }

  function applyToTextField(el) {
    if (!isTextInput(el)) return;
    applyDir(el, detectDir(getFieldText(el)));
  }

  function applyToDisplay(el) {
    if (!el || el.nodeType !== 1) return;
    if (shouldSkip(el)) return;
    if (isTextInput(el)) return;

    var tag = el.tagName;
    var force =
      el.classList.contains('row-value') ||
      el.classList.contains('sd-info-value') ||
      el.classList.contains('auto-dir') ||
      el.classList.contains('text-auto-dir') ||
      el.id === 'service_description' ||
      /description/i.test(el.id || '');

    if (!force) {
      if (tag === 'TD' || tag === 'P' || tag === 'SPAN' || tag === 'DIV') {
        /* only plain-ish text holders */
        if (el.children && el.children.length > 2) return;
        if (el.querySelector && el.querySelector('input, textarea, select, table, .btn, button, img, svg, canvas, video, iframe, .row, [class*="col-"]')) {
          return;
        }
      } else {
        return;
      }
    }

    var text = (el.textContent || '').trim();
    if (!text || text === '—' || text === '-') return;
    if (text.length > 8000) return;

    applyDir(el, detectDir(text));
  }

  function scan(root) {
    root = root || document;
    if (!root) return;

    if (root.nodeType === 1) {
      if (isTextInput(root)) applyToTextField(root);
      else applyToDisplay(root);
    }
    if (!root.querySelectorAll) return;

    var fields = root.querySelectorAll(
      'input, textarea, [contenteditable="true"], [contenteditable=""]'
    );
    var i;
    for (i = 0; i < fields.length; i++) applyToTextField(fields[i]);

    var nodes = root.querySelectorAll(DISPLAY_SELECTOR);
    for (i = 0; i < nodes.length; i++) applyToDisplay(nodes[i]);
  }

  function onEditableEvent(e) {
    var el = e.target;
    if (isTextInput(el)) applyToTextField(el);
  }

  function patchJQueryVal() {
    if (typeof window.jQuery === 'undefined' || !window.jQuery.fn) return;
    if (window.jQuery.fn._autoDirValPatched) return;
    var original = window.jQuery.fn.val;
    window.jQuery.fn.val = function () {
      var result = original.apply(this, arguments);
      if (arguments.length > 0) {
        this.each(function () {
          if (isTextInput(this)) applyToTextField(this);
        });
      }
      return result;
    };
    window.jQuery.fn._autoDirValPatched = true;
  }

  function init() {
    patchJQueryVal();
    scan(document);

    document.addEventListener('input', onEditableEvent, true);
    document.addEventListener('change', onEditableEvent, true);
    document.addEventListener('keyup', onEditableEvent, true);
    document.addEventListener('paste', function (e) {
      var el = e.target;
      if (!isTextInput(el)) return;
      setTimeout(function () { applyToTextField(el); }, 0);
    }, true);

    if (typeof MutationObserver !== 'undefined' && document.body) {
      var timer = null;
      var obs = new MutationObserver(function (mutations) {
        var pending = [];
        for (var i = 0; i < mutations.length; i++) {
          var m = mutations[i];
          if (m.type === 'childList') {
            for (var j = 0; j < m.addedNodes.length; j++) {
              var n = m.addedNodes[j];
              if (n.nodeType === 1) pending.push(n);
            }
          } else if (m.type === 'characterData' && m.target && m.target.parentElement) {
            pending.push(m.target.parentElement);
          }
        }
        if (!pending.length) return;
        if (timer) clearTimeout(timer);
        timer = setTimeout(function () {
          for (var k = 0; k < pending.length; k++) scan(pending[k]);
        }, 40);
      });
      obs.observe(document.body, { childList: true, subtree: true, characterData: true });
    }

    document.addEventListener('shown.bs.modal', function (e) {
      if (e.target) scan(e.target);
    });

    /* Late AJAX fills (catalog / tree descriptions) */
    setTimeout(function () { scan(document); }, 300);
    setTimeout(function () { scan(document); }, 1200);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  window.AutoTextDirection = {
    scan: scan,
    detectDir: detectDir,
    containsPersian: containsPersian,
    applyToTextField: applyToTextField,
    applyToDisplay: applyToDisplay
  };
})();
