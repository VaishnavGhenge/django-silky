/* Silky shell: theme, accent, layout and sidebar behaviour shared by every page.
   The inline script in base.html applies saved choices before first paint;
   this file wires up the controls and keeps them in sync. */
(function () {
  'use strict';

  var root = document.documentElement;
  var THEMES = ['system', 'light', 'dark'];

  function read(key, fallback) { try { return localStorage.getItem(key) || fallback; } catch (e) { return fallback; } }
  function write(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* private mode */ } }

  function setAttr(name, value, defaultValue) {
    if (value === defaultValue) delete root.dataset[name]; else root.dataset[name] = value;
  }

  var silky = window.silky = {
    read: read,
    write: write,
    theme: function () { return read('silky-theme', 'system'); },
    accent: function () { return read('silky-accent', 'green'); },
    layout: function () { return read('silky-layout', 'sidebar'); },

    setTheme: function (t) { write('silky-theme', t); setAttr('theme', t, 'system'); silky.sync(); },
    setAccent: function (a) { write('silky-accent', a); setAttr('accent', a, 'green'); silky.sync(); },
    setLayout: function (l) { write('silky-layout', l); setAttr('layout', l, 'sidebar'); silky.sync(); },
    setRail: function (on) { write('silky-rail', on ? '1' : '0'); setAttr('rail', on ? '1' : '0', '0'); },

    cycleTheme: function () {
      var next = THEMES[(THEMES.indexOf(silky.theme()) + 1) % THEMES.length];
      silky.setTheme(next);
      silky.toast('Theme: ' + next);
    },

    // Swap the icon drawn by an <svg data-icon> element.
    setIcon: function (svg, name) {
      svg.setAttribute('data-icon', name);
      var use = svg.querySelector('use');
      if (use) use.setAttribute('href', '#i-' + name);
    },

    toast: function (msg) {
      var el = document.getElementById('silky-toast');
      if (!el) return;
      el.textContent = msg;
      el.classList.add('is-on');
      clearTimeout(silky._toastTimer);
      silky._toastTimer = setTimeout(function () { el.classList.remove('is-on'); }, 1600);
    },

    // Reflect current choices in any controls on the page.
    sync: function () {
      document.querySelectorAll('[data-theme-label]').forEach(function (el) { el.textContent = 'Theme: ' + silky.theme(); });
      document.querySelectorAll('[data-set-theme]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.setTheme === silky.theme())); });
      document.querySelectorAll('[data-set-accent]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.setAccent === silky.accent())); });
      document.querySelectorAll('[data-set-layout]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.setLayout === silky.layout())); });
    }
  };
  window.setIcon = silky.setIcon; // used by older page scripts

  // ── Copy to clipboard: <button data-copy-from="#id" data-copy-label="Copied"> ──
  silky.copy = function (text, label) {
    function done() { silky.toast(label || 'Copied'); }
    function fallback() {
      var t = document.createElement('textarea');
      t.value = text; document.body.appendChild(t); t.select();
      try { document.execCommand('copy'); done(); } catch (e) { silky.toast('Copy failed'); }
      t.remove();
    }
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, fallback);
    else fallback();
  };

  // ── Open-in-editor links: <a data-editor-file="/path" data-editor-line="12"> ──
  // The editor and an optional container-to-local path mapping are per-browser preferences.
  // The server lists the editors it knows, and marks those installed when it runs on this computer.
  var EDITORS = JSON.parse((document.getElementById('silky-editors') || {}).textContent || '[]');
  function editorNamed(key) { return EDITORS.filter(function (e) { return e.key === key; })[0]; }
  // The saved choice, or the first installed editor; '' when the reader has to pick.
  silky.editor = function () {
    var installed = EDITORS.filter(function (e) { return e.installed; })[0];
    return read('silky-editor', '') || (installed ? installed.key : '');
  };
  silky.setEditor = function (key) {
    write('silky-editor', key);
    silky.linkEditors();
    document.dispatchEvent(new CustomEvent('silky:editor'));
  };
  function localPath(file) {
    var from = read('silky-path-from', ''), to = read('silky-path-to', '');
    return from && file.indexOf(from) === 0 ? to + file.slice(from.length) : file;
  }
  silky.editorHref = function (file, line) {
    var editor = editorNamed(silky.editor());
    if (!editor) return null;
    file = localPath(file);
    return editor.url.replace(/\{(\w+)\}/g, function (_, key) {
      return { path: encodeURI(file), file: encodeURIComponent(file), line: line }[key];
    });
  };
  silky.linkEditors = function (scope) {
    var editor = editorNamed(silky.editor());
    (scope || document).querySelectorAll('[data-editor-file]').forEach(function (a) {
      var href = silky.editorHref(a.dataset.editorFile, a.dataset.editorLine || 1);
      var off = silky.editor() === 'none';
      if (off) a.removeAttribute('href'); else a.setAttribute('href', href || '#');
      if (!a.classList.contains('btn')) return;
      a.closest('.splitbtn').hidden = off;
      var name = a.querySelector('[data-editor-name]');
      if (editor && name) name.textContent = editor.name;
      if (editor) a.querySelector('use').setAttribute('href', '#i-editor-' + editor.key);
    });
  };
  document.addEventListener('DOMContentLoaded', function () { silky.linkEditors(); });
  document.addEventListener('htmx:afterSettle', function (e) { silky.linkEditors(e.target); });

  // What a click is loading: the region that will change dims and a bar runs along the top of the window.
  // htmx's own class goes on the clicked element, not on the target.
  var loads = 0;
  function loading(e, by) {
    var target = e.detail.target;
    loads = Math.max(0, loads + by);
    document.documentElement.classList.toggle('is-loading', loads > 0);
    if (!target) return;
    if (by > 0) target.setAttribute('aria-busy', 'true');
    else target.removeAttribute('aria-busy');
  }
  document.addEventListener('htmx:beforeSend', function (e) { loading(e, 1); });
  document.addEventListener('htmx:afterRequest', function (e) { if (e.detail.xhr) loading(e, -1); });
  // htmx keeps the page for the back button just before it swaps, while the region is still marked.
  document.addEventListener('htmx:beforeHistorySave', function () {
    document.querySelectorAll('[aria-busy]').forEach(function (el) { el.removeAttribute('aria-busy'); });
  });

  // How much the last load brought in and how long it took: the page, then each panel, list or body after it.
  // The browser measures both. The size is what came over the network, so cached files count as nothing.
  function duration(ms) { return ms < 1000 ? Math.round(ms) + ' ms' : (ms / 1000).toFixed(ms < 10000 ? 2 : 1) + ' s'; }
  function dataSize(bytes) {
    if (bytes < 1000) return bytes + ' B';
    return bytes < 1e6 ? Math.round(bytes / 1000) + ' KB' : (bytes / 1e6).toFixed(1) + ' MB';
  }
  function showLoad(what, bytes, ms, serverMs) {
    document.querySelectorAll('[data-load-info]').forEach(function (el) {
      el.querySelector('[data-load-size]').textContent = dataSize(bytes) + ' in ';
      el.querySelector('[data-load-time]').textContent = duration(ms);
      el.title = what + ': ' + dataSize(bytes) + ' in ' + duration(ms) + ', of which ' + duration(serverMs) + ' waiting for the server';
      el.hidden = false;
    });
  }
  function waited(entry) { return Math.max(0, entry.responseStart - entry.requestStart); }
  window.addEventListener('load', function () {
    var page = performance.getEntriesByType('navigation')[0];
    if (!page) return;
    var bytes = performance.getEntriesByType('resource').reduce(function (sum, r) { return sum + r.transferSize; }, page.transferSize);
    showLoad('This page', bytes, page.loadEventStart, waited(page));
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (r) {
        if (r.initiatorType === 'xmlhttprequest' || r.initiatorType === 'fetch') showLoad('Last load', r.transferSize, r.duration, waited(r));
      });
    }).observe({ type: 'resource' });
  });

  // Dropdown menus: <div class="menu"><button data-menu-toggle>…</button><div class="menu__list" hidden>…</div></div>
  function closeMenus(except) {
    document.querySelectorAll('.menu__list:not([hidden])').forEach(function (list) {
      if (list === except) return;
      list.hidden = true;
      var btn = list.returnTo || list.parentNode.querySelector('[data-menu-toggle]');
      if (btn && btn.hasAttribute('aria-expanded')) btn.setAttribute('aria-expanded', 'false');
    });
  }
  document.addEventListener('click', function (e) {
    // Filter controls: <button data-set-field="type" data-value="SELECT"> writes the form's
    // hidden input (clicking the active value clears it) and resubmits through htmx.
    var setter = e.target.closest('[data-set-field]');
    if (setter) {
      var form = setter.closest('form');
      var input = form && form.querySelector('[name="' + setter.dataset.setField + '"]');
      if (input) {
        input.value = input.value === setter.dataset.value ? '' : setter.dataset.value;
        if (form.requestSubmit) form.requestSubmit(); else form.submit();
      }
      return;
    }
    // Chart cards: <div class="chartcard" data-chart="id"> … <button data-chart-toggle>. Remembered per chart.
    var chartBtn = e.target.closest('[data-chart-toggle]');
    if (chartBtn) {
      // A toggle outside its chart names it with data-chart-for.
      var card = chartBtn.dataset.chartFor ? document.querySelector('[data-chart="' + chartBtn.dataset.chartFor + '"]') : chartBtn.closest('[data-chart]');
      var hide = !card.classList.contains('is-collapsed');
      card.classList.toggle('is-collapsed', hide);
      chartBtn.textContent = (hide ? 'Show' : 'Hide') + (chartBtn.dataset.chartFor ? ' chart' : '');
      var hidden = JSON.parse(read('silky-hidden-charts', '{}'));
      hidden[card.dataset.chart] = hide;
      write('silky-hidden-charts', JSON.stringify(hidden));
      return;
    }
    var copyBtn = e.target.closest('[data-copy-from]');
    if (copyBtn) {
      var src = document.querySelector(copyBtn.dataset.copyFrom);
      if (src) silky.copy(src.value !== undefined && src.tagName === 'TEXTAREA' ? src.value : src.textContent, copyBtn.dataset.copyLabel);
      return;
    }
    var toggle = e.target.closest('[data-menu-toggle]');
    if (toggle) {
      var list = toggle.parentNode.querySelector('.menu__list');
      closeMenus(list);
      list.hidden = !list.hidden;
      toggle.setAttribute('aria-expanded', String(!list.hidden));
      if (!list.hidden) {
        var search = list.querySelector('[data-menu-filter]');
        if (search) { search.value = ''; filterMenu(search); search.focus(); return; }
        var current = list.querySelector('[aria-checked="true"]') || list.querySelector('a, button'); if (current) current.focus();
      }
      return;
    }
    var pick = e.target.closest('[data-editor-pick]');
    if (pick) {
      var wasOpen = pick.getAttribute('aria-expanded') === 'true';
      closeMenus();
      if (!wasOpen) pickEditor(pick.previousElementSibling);
      return;
    }
    if (!e.target.closest('.menu__list') || e.target.closest('a, button')) closeMenus();
  });
  // Searchable menus: <input data-menu-filter> hides items that don't match; items marked data-keep always show.
  function filterMenu(input) {
    var q = input.value.trim().toLowerCase();
    input.closest('.menu__list').querySelectorAll('a, button').forEach(function (item) {
      item.hidden = !!q && !item.hasAttribute('data-keep') && item.textContent.toLowerCase().indexOf(q) < 0;
    });
  }
  document.addEventListener('input', function (e) {
    if (e.target.matches && e.target.matches('[data-menu-filter]')) filterMenu(e.target);
  });
  // ── Choosing an editor: opens under a source link that has no editor yet, or whose editor did not open ──
  var OPEN_WAIT = 1500;
  function item(tag, text, attrs) {
    var el = document.createElement(tag);
    el.textContent = text;
    Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    return el;
  }
  function pickEditor(link, failed) {
    var old = document.getElementById('openwith');
    if (old) old.remove();
    var wrap = item('div', '', { id: 'openwith' }), list = item('div', '', { 'class': 'menu__list openwith', role: 'menu', 'aria-label': 'Open in' });
    var head = item('p', failed ? failed.name + ' did not open' : 'Open in', { 'class': 'openwith__head' });
    if (failed) head.appendChild(item('small', 'It may not be installed, or the browser blocked the link.', {}));
    list.appendChild(head);
    EDITORS.forEach(function (e) {
      var b = item('button', e.name, { type: 'button', role: 'menuitemradio', 'aria-checked': String(e.key === silky.editor()) });
      b.insertAdjacentHTML('afterbegin', '<svg class="silk-icon" aria-hidden="true"><use href="#i-editor-' + e.key + '"></use></svg>');
      if (e.installed) b.appendChild(item('small', 'Installed', {}));
      b.addEventListener('click', function () { silky.setEditor(e.key); openInEditor(link); });
      list.appendChild(b);
    });
    var copy = item('button', 'Copy path', { type: 'button', role: 'menuitem', 'class': 'openwith__more' });
    copy.addEventListener('click', function () { silky.copy(localPath(link.dataset.editorFile) + ':' + (link.dataset.editorLine || 1), 'Path copied'); });
    list.appendChild(copy);
    var nav = JSON.parse(document.getElementById('silky-nav').textContent);
    list.appendChild(item('a', 'Editor and path settings', { href: nav[','] + '#sec-editor', role: 'menuitem' }));
    wrap.appendChild(list);
    document.body.appendChild(wrap);
    var at = link.getBoundingClientRect(), h = list.offsetHeight;
    list.style.left = Math.max(8, Math.min(at.left, root.clientWidth - list.offsetWidth - 8)) + 'px';
    list.style.top = Math.max(8, at.bottom + 6 + h > window.innerHeight ? at.top - h - 6 : at.bottom + 6) + 'px';
    list.returnTo = link.nextElementSibling && link.nextElementSibling.matches('[data-editor-pick]') ? link.nextElementSibling : link;
    if (list.returnTo !== link) list.returnTo.setAttribute('aria-expanded', 'true');
    (list.querySelector('[aria-checked="true"]') || list.querySelector('button')).focus({ preventScroll: true });
  }
  // A page is not told whether an editor link worked. The window losing focus, to the editor
  // or to the browser's own question, is the only sign.
  var openTimer;
  function watchOpen(link) {
    var editor = editorNamed(silky.editor()), left = false;
    function onLeave() { left = true; }
    window.addEventListener('blur', onLeave);
    document.addEventListener('visibilitychange', onLeave);
    silky.toast('Opening in ' + editor.name);
    clearTimeout(openTimer);
    openTimer = setTimeout(function () {
      window.removeEventListener('blur', onLeave);
      document.removeEventListener('visibilitychange', onLeave);
      if (!left && document.hasFocus() && link.isConnected) pickEditor(link, editor);
    }, OPEN_WAIT);
  }
  function openInEditor(link) {
    watchOpen(link);
    window.location.href = silky.editorHref(link.dataset.editorFile, link.dataset.editorLine || 1);
  }
  document.addEventListener('click', function (e) {
    var link = e.target.closest('[data-editor-file]');
    if (!link || silky.editor() === 'none') return;
    if (editorNamed(silky.editor())) { watchOpen(link); return; }
    e.preventDefault();
    pickEditor(link);
  });
  window.addEventListener('scroll', function () { if (document.querySelector('.openwith:not([hidden])')) closeMenus(); }, { passive: true });
  // Forms marked data-autosubmit submit as soon as a field changes.
  document.addEventListener('change', function (e) {
    var form = e.target.closest && e.target.closest('form[data-autosubmit]');
    if (form && e.target.name && form.checkValidity()) { if (form.requestSubmit) form.requestSubmit(); else form.submit(); }
  });
  document.addEventListener('keydown', function (e) {
    var list = e.target.closest && e.target.closest('.menu__list');
    if (!list) return;
    if (e.target.matches('[data-menu-filter]') && e.key === 'Enter') {
      e.preventDefault();
      var first = list.querySelector('a:not([hidden]):not([data-keep]), button:not([hidden]):not([data-keep])');
      if (first) first.click();
      return;
    }
    var items = Array.prototype.slice.call(list.querySelectorAll('a:not([hidden]), button:not([hidden])')), i = items.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    else if (e.key === 'Escape') { closeMenus(); var b = list.returnTo || list.parentNode.querySelector('[data-menu-toggle]'); if (b) b.focus(); }
  });

  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-action], [data-set-theme], [data-set-accent], [data-set-layout]');
    if (!t) return;
    if (t.dataset.setTheme) return silky.setTheme(t.dataset.setTheme);
    if (t.dataset.setAccent) return silky.setAccent(t.dataset.setAccent);
    if (t.dataset.setLayout) return silky.setLayout(t.dataset.setLayout);
    var sidebar = document.getElementById('sidebar'), scrim = document.getElementById('scrim');
    switch (t.dataset.action) {
      case 'cycle-theme': silky.cycleTheme(); break;
      case 'toggle-rail': silky.setRail(root.dataset.rail !== '1'); break;
      case 'toggle-layout': {
        var next = silky.layout() === 'top' ? 'sidebar' : 'top';
        silky.setLayout(next);
        silky.toast(next === 'top' ? 'Layout: top tabs' : 'Layout: sidebar');
        break;
      }
      case 'open-nav': sidebar.classList.add('is-open'); scrim.hidden = false; break;
      case 'close-nav': sidebar.classList.remove('is-open'); scrim.hidden = true; break;
    }
  });
  document.addEventListener('keydown', function (e) {
    var sidebar = document.getElementById('sidebar');
    if (e.key === 'Escape' && sidebar && sidebar.classList.contains('is-open')) {
      sidebar.classList.remove('is-open');
      document.getElementById('scrim').hidden = true;
    }
  });
  silky.applyChartPrefs = function (scope) {
    var hidden = JSON.parse(read('silky-hidden-charts', '{}')), all = read('silky-charts', 'shown') === 'hidden';
    (scope || document).querySelectorAll('[data-chart]').forEach(function (card) {
      var hide = card.dataset.chart in hidden ? hidden[card.dataset.chart] : all;
      card.classList.toggle('is-collapsed', hide);
      var btn = card.querySelector('[data-chart-toggle]');
      if (btn) btn.textContent = hide ? 'Show' : 'Hide';
      var ext = document.querySelector('[data-chart-for="' + card.dataset.chart + '"]');
      if (ext) ext.textContent = hide ? 'Show chart' : 'Hide chart';
    });
  };
  document.addEventListener('htmx:afterSettle', function (e) { silky.applyChartPrefs(e.target); });
  document.addEventListener('DOMContentLoaded', function () {
    silky.sync();
    silky.applyChartPrefs();
    var subbar = document.querySelector('.subbar');
    root.classList.toggle('no-subbar', !subbar || getComputedStyle(subbar).display === 'none');
  });
})();
