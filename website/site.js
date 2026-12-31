// The recorded request in the hero, the page tabs and the copy buttons.
(function () {
  // [start, duration] of each query in ms, as django-silky 1.9.0 recorded a DRF list view on PostgreSQL.
  var BEFORE = [[0.16,0.15],[0.49,0.12],[0.95,0.1],[1.29,0.09],[1.47,0.08],[1.65,0.08],[1.83,0.08],[2.0,0.07],[2.17,0.08],[2.35,0.07],[2.51,0.08],[2.69,0.08],[2.87,0.07],[3.03,0.08],[3.2,0.07],[3.37,0.08],[3.54,0.08],[3.71,0.07],[3.87,0.07],[4.04,0.08],[4.21,0.08],[4.4,0.08],[4.57,0.08],[4.75,0.07],[4.92,0.09],[5.1,0.07],[5.27,0.08],[5.45,0.07],[5.62,0.08],[5.8,0.07],[5.97,0.07],[6.14,0.08],[6.31,0.07],[6.47,0.07],[6.64,0.08],[6.82,0.08],[6.98,0.07],[7.15,0.09],[7.34,0.08],[7.51,0.07],[7.68,0.08],[7.85,0.08],[8.02,0.07],[8.18,0.07],[8.35,0.07],[8.52,0.08],[8.69,0.08],[8.86,0.07],[9.02,0.07],[9.19,0.08],[9.36,0.08],[9.53,0.07]];
  var AFTER = [[0.16,0.19],[0.61,0.22]];
  var TOTAL = { before: 9.7, after: 1.5 };
  var pct = function (ms) { return ms / TOTAL.before * 100; };

  var trace = document.getElementById('trace'), plot = document.getElementById('plot'), readout = document.getElementById('readout');
  var span = document.createElement('div');
  span.className = 'span';
  plot.appendChild(span);
  var bars = BEFORE.map(function (q, row) {
    var bar = document.createElement('i');
    if (row > 1) bar.className = 'rep';
    bar.style.setProperty('--row', row);
    plot.appendChild(bar);
    return bar;
  });

  function describe(row) {
    if (row === 0) return 'SELECT COUNT(*) on shop_order, from OrderViewSet.list';
    if (row > 1) return 'SELECT on shop_customer, from OrderSerializer.customer';
    return (trace.dataset.state === 'after' ? 'SELECT on shop_order with shop_customer' : 'SELECT on shop_order') + ', from OrderViewSet.list';
  }

  function show(state) {
    var after = state === 'after';
    trace.dataset.state = state;
    span.style.setProperty('--w', pct(TOTAL[state]));
    bars.forEach(function (bar, row) {
      var q = after && row < 2 ? AFTER[row] : BEFORE[row];
      bar.style.setProperty('--x', pct(q[0]));
      bar.style.setProperty('--w', pct(q[1]));
      bar.style.setProperty('--row', after && row === 1 ? 3 : row);
    });
    trace.querySelector('[data-ms]').textContent = TOTAL[state] + ' ms';
    trace.querySelector('[data-n]').textContent = (after ? AFTER : BEFORE).length + ' queries';
    trace.querySelector('[data-before]').hidden = after;
    trace.querySelector('[data-after]').hidden = !after;
    rest();
  }

  function rest() {
    bars.forEach(function (b) { b.classList.remove('on'); });
    readout.textContent = trace.dataset.state === 'after' ? 'The same request, drawn to the same scale.' : 'Each line is one query, at the moment it ran.';
  }

  show('before');
  document.getElementById('fix').addEventListener('click', function () { show('after'); document.getElementById('unfix').focus({ preventScroll: true }); });
  document.getElementById('unfix').addEventListener('click', function () { show('before'); document.getElementById('fix').focus({ preventScroll: true }); });
  plot.addEventListener('pointermove', function (e) {
    var after = trace.dataset.state === 'after', y = e.clientY - plot.getBoundingClientRect().top;
    var row = Math.floor((y - 2) / 5.2);
    if (after) row = row < 3 ? 0 : row < 6 ? 1 : -1;
    if (row < 0 || row >= bars.length) { rest(); return; }
    var q = after ? AFTER[row] : BEFORE[row];
    bars.forEach(function (b, i) { b.classList.toggle('on', i === row); });
    readout.textContent = 'Query ' + (row + 1) + ', ' + q[1].toFixed(2) + ' ms: ' + describe(row);
  });
  plot.addEventListener('pointerleave', rest);

  // Put each value next to the end of its bar.
  document.querySelectorAll('.bars td').forEach(function (td) {
    td.querySelector('span').style.setProperty('--at', td.querySelector('i:last-of-type').style.getPropertyValue('--to'));
  });

  // Wide screens show one page at a time, picked by its question. Otherwise the figures stay stacked.
  if (window.matchMedia('(min-width: 901px)').matches) {
    var views = document.getElementById('views'), list = document.createElement('div'), panels = document.createElement('div');
    list.setAttribute('role', 'tablist');
    list.setAttribute('aria-orientation', 'vertical');
    list.setAttribute('aria-labelledby', 'q-title');
    var figures = Array.prototype.slice.call(views.querySelectorAll('figure'));
    var tabs = figures.map(function (figure, i) {
      var tab = document.createElement('button'), panel = document.createElement('div');
      tab.type = 'button';
      tab.id = 'tab-' + i;
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-controls', 'view-' + i);
      while (figure.querySelector('figcaption').firstChild) tab.appendChild(figure.querySelector('figcaption').firstChild);
      panel.id = 'view-' + i;
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', tab.id);
      panel.appendChild(figure.querySelector('picture'));
      list.appendChild(tab);
      panels.appendChild(panel);
      figure.remove();
      return tab;
    });
    var pick = function (n) {
      tabs.forEach(function (tab, i) {
        tab.setAttribute('aria-selected', String(i === n));
        tab.tabIndex = i === n ? 0 : -1;
        panels.children[i].hidden = i !== n;
      });
    };
    list.addEventListener('click', function (e) { var tab = e.target.closest('[role="tab"]'); if (tab) pick(tabs.indexOf(tab)); });
    list.addEventListener('keydown', function (e) {
      var step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      var n = (tabs.indexOf(document.activeElement) + step + tabs.length) % tabs.length;
      pick(n);
      tabs[n].focus();
    });
    views.classList.add('tabs');
    views.append(list, panels);
    pick(0);
  }

  document.addEventListener('click', function (e) {
    var button = e.target.closest('[data-copy]');
    if (!button) return;
    var text = button.dataset.copy || button.parentNode.querySelector('code').textContent;
    navigator.clipboard.writeText(text).then(function () { button.textContent = 'Copied'; }, function () { button.textContent = 'Press Ctrl+C'; })
      .then(function () { setTimeout(function () { button.textContent = 'Copy'; }, 1600); });
  });
})();
