// Chart tooltips, for anything with data-tip and for text cut off with an ellipsis,
// and zoom for the flame graph.
// Listeners sit on the document so charts swapped in by htmx work too.
(function () {
  var tip;

  function show(mark) {
    if (!tip) {
      tip = document.createElement('div');
      tip.className = 'tip';
      tip.setAttribute('role', 'tooltip');
      document.body.appendChild(tip);
    }
    tip.textContent = '';
    (mark.dataset.tip ? [['b', mark.dataset.tip], ['span', mark.dataset.tipName], ['small', mark.dataset.tipMore]] : [['span', mark.textContent.trim()]]).forEach(function (part) {
      if (!part[1]) return;
      var el = document.createElement(part[0]);
      el.textContent = part[1];
      tip.appendChild(el);
    });
    tip.hidden = false;
    var m = mark.getBoundingClientRect(), t = tip.getBoundingClientRect();
    var left = Math.max(m.left, 0) + (Math.min(m.right, innerWidth) - Math.max(m.left, 0)) / 2 - t.width / 2;
    tip.style.left = Math.max(8, Math.min(innerWidth - t.width - 8, left)) + 'px';
    tip.style.top = (m.top - t.height - 8 > 0 ? m.top - t.height - 8 : m.bottom + 8) + 'px';
  }
  function hide() { if (tip) tip.hidden = true; }
  function isCutOff(el) {
    return el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).textOverflow === 'ellipsis' && !el.closest('[title]');
  }
  // A row's link lies over its whole row, so look at everything under the pointer, not only the top element.
  function markAt(x, y) {
    var stack = document.elementsFromPoint(x, y);
    for (var i = 0; i < stack.length && i < 8; i++) {
      var mark = stack[i].closest('[data-tip]') || (isCutOff(stack[i]) ? stack[i] : null);
      if (mark) return mark;
    }
    return null;
  }
  var current = null, queued = false, at = null;
  function track(e) {
    at = e;
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () {
      queued = false;
      var mark = markAt(at.clientX, at.clientY);
      if (mark === current) return;
      current = mark;
      if (mark) show(mark); else hide();
    });
  }
  document.addEventListener('pointermove', track, { passive: true });
  document.addEventListener('pointerdown', track, { passive: true });
  document.documentElement.addEventListener('pointerleave', function () { current = null; hide(); });
  document.addEventListener('focusin', function (e) {
    var mark = e.target.matches(':focus-visible') && e.target.closest('[data-tip]');
    if (mark) show(mark);
  });
  document.addEventListener('focusout', hide);
  document.addEventListener('scroll', function () { current = null; hide(); }, true);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });

  // Frames keep their place in percent of the whole; zooming rescales them to the clicked one.
  function zoom(root, x, w) {
    root.querySelectorAll('.flame__f').forEach(function (f) {
      var left = +f.dataset.x, width = +f.dataset.w;
      var lo = Math.max(left, x), hi = Math.min(left + width, x + w);
      f.hidden = hi - lo < w * 0.0005;
      f.style.left = (lo - x) / w * 100 + '%';
      f.style.width = (hi - lo) / w * 100 + '%';
      f.classList.toggle('is-parent', width > w * 1.0001);
    });
    root.querySelector('[data-flame-reset]').hidden = w > 99.99;
  }
  document.addEventListener('click', function (e) {
    var frame = e.target.closest('.flame__f'), reset = e.target.closest('[data-flame-reset]');
    if (frame) { zoom(frame.closest('[data-flame]'), +frame.dataset.x, +frame.dataset.w); hide(); }
    if (reset) zoom(reset.closest('[data-flame]'), 0, 100);
  });
})();
