// Request and response bodies: the first lines with "Show more", and JSON blocks that fold.
// Works on the formatted text line by line. JSON.parse would change what was recorded:
// 10.0 becomes 10, and ids above 2^53 are rounded.
(function () {
  var FIRST = 60, MORE = 500;
  var CHARS = 20000;   // loaded at first; each further load asks for ten times what is there
  var LINE = /^(\s*)("(?:[^"\\]|\\.)*")?(\s*:\s*)?(.*)$/;
  var states = new WeakMap();

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function setText(st, text, complete) {
    st.complete = complete;
    st.text = text;
    st.lines = text.split('\n');
    // A cut text can end halfway through a line.
    if (!complete && st.lines.length > 1) st.lines.pop();
    st.json = /^[{[]/.test(text);
    st.close = {};
    st.items = {};
    var open = [];
    if (st.json) st.lines.forEach(function (line, i) {
      var closes = /^\s*[}\]]/.test(line);
      if (closes) st.close[open.pop()] = i;
      else if (open.length) st.items[open[open.length - 1]]++;
      if (/[{[]$/.test(line)) { open.push(i); st.items[i] = 0; }
    });
  }

  function value(row, text) {
    var end = /,?$/.exec(text)[0], v = end ? text.slice(0, -1) : text;
    var cls = /^"/.test(v) ? 'j-str' : /^-?\d/.test(v) ? 'j-num' : /^(true|false|null)$/.test(v) ? 'j-lit' : '';
    row.appendChild(el('span', cls, v));
    if (end) row.appendChild(document.createTextNode(end));
  }

  function lineRow(st, i) {
    var row = el('span', 'bl'), line = st.lines[i];
    if (!st.json) { row.textContent = line; return row; }
    var folded = st.folded.has(i);
    if (i in st.items) {
      var b = el('button', 'bl__fold');
      b.type = 'button';
      b.dataset.bodyFold = i;
      b.setAttribute('aria-expanded', String(!folded));
      b.setAttribute('aria-label', (folded ? 'Expand ' : 'Collapse ') + (line.trim().replace(/[:\s]*[{[]$/, '') || 'block'));
      row.appendChild(b);
    }
    var m = LINE.exec(line);
    row.appendChild(document.createTextNode(m[1]));
    if (m[2] && m[3]) {
      row.appendChild(el('span', 'j-key', m[2]));
      row.appendChild(document.createTextNode(m[3]));
      value(row, m[4]);
    } else value(row, line.slice(m[1].length));
    if (folded) {
      var closed = st.close[i] !== undefined, n = st.items[i];
      row.appendChild(el('span', 'bl__count', n + (closed ? '' : '+') + (n === 1 && closed ? ' item' : ' items')));
      if (closed) row.appendChild(document.createTextNode(st.lines[st.close[i]].trim()));
    }
    return row;
  }

  function render(box) {
    var st = states.get(box), out = document.createDocumentFragment(), n = 0, i = 0;
    while (i < st.lines.length && n < st.shown) {
      out.appendChild(lineRow(st, i));
      n++;
      if (st.folded.has(i)) i = st.close[i] === undefined ? st.lines.length : st.close[i] + 1;
      else i++;
    }
    st.atEnd = i >= st.lines.length;
    var code = box.querySelector('code');
    code.replaceChildren(out);
    var foot = box.querySelector('.body__foot'), rest = i < st.lines.length || !st.complete;
    foot.hidden = !rest && st.shown === FIRST;
    foot.replaceChildren();
    if (rest) {
      foot.appendChild(el('span', '', i < st.lines.length && st.complete ? (st.lines.length - i).toLocaleString('en') + ' more lines' : 'More to load'));
      var more = el('button', 'btn btn--sm', 'Show more');
      more.type = 'button'; more.dataset.bodyMore = ''; foot.appendChild(more);
    }
    if (st.shown > FIRST) {
      var less = el('button', 'btn btn--sm', 'Show less');
      less.type = 'button'; less.dataset.bodyLess = ''; foot.appendChild(less);
    }
    var all = box.querySelector('[data-body-fold-all]');
    all.hidden = Object.keys(st.items).length < 2;
    all.textContent = st.folded.size ? 'Expand all' : 'Collapse all';
  }

  // The first `limit` characters, or everything.
  function load(box, limit) {
    var st = states.get(box);
    if (st.complete) return Promise.resolve();
    return fetch(box.dataset.bodyUrl + (limit ? '&limit=' + limit : ''), { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text().then(function (text) { setText(st, text, !r.headers.has('X-Silk-Body-Cut')); });
    });
  }

  // A large body is formatted on the server only when its section is on screen: a hidden tab never asks.
  function loadLater(box) {
    var foot = box.querySelector('.body__foot');
    box.setAttribute('aria-busy', 'true');
    foot.hidden = false;
    foot.textContent = 'Loading the body…';
    load(box, CHARS).then(function () {
      box.querySelector('pre').hidden = false;
      box.querySelector('code').classList.add('nohighlight');
      render(box);
    }, function () {
      var again = el('button', 'btn btn--sm', 'Try again');
      again.type = 'button'; again.dataset.bodyRetry = '';
      foot.replaceChildren(el('span', '', 'Could not load the body.'), again);
    }).then(function () { box.removeAttribute('aria-busy'); });
  }
  var onScreen = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      onScreen.unobserve(e.target);
      loadLater(e.target);
    });
  });

  function busy(button, promise) {
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
    return promise.finally(function () { button.disabled = false; button.removeAttribute('aria-busy'); });
  }

  function failed() { window.silky.toast('Could not load the body'); }

  function init(scope) {
    (scope || document).querySelectorAll('[data-body]').forEach(function (box) {
      if (states.has(box)) return;
      var code = box.querySelector('code'), st = { folded: new Set(), shown: FIRST };
      setText(st, code.textContent, !box.hasAttribute('data-body-cut'));
      states.set(box, st);
      if (box.hasAttribute('data-body-later')) { st.complete = false; onScreen.observe(box); return; }
      // Short text that is not JSON stays as it is, for the syntax highlighter.
      if (!st.json && st.complete && st.lines.length <= FIRST) return;
      code.classList.add('nohighlight');
      render(box);
    });
  }

  document.addEventListener('click', function (e) {
    var box = e.target.closest('[data-body]');
    if (!box) return;
    var st = states.get(box), t = e.target.closest('button');
    if (!t) return;
    if (t.dataset.bodyFold !== undefined) {
      var i = Number(t.dataset.bodyFold);
      if (!st.folded.delete(i)) st.folded.add(i);
      render(box);
      box.querySelector('[data-body-fold="' + i + '"]').focus();
    } else if (t.dataset.bodyFoldAll !== undefined) {
      if (st.folded.size) st.folded.clear();
      else Object.keys(st.items).forEach(function (k) { if (k !== '0') st.folded.add(Number(k)); });
      render(box);
    } else if (t.dataset.bodyMore !== undefined) {
      var want = st.shown + MORE;
      busy(t, st.atEnd || want > st.lines.length ? load(box, st.text.length * 10) : Promise.resolve()).then(function () { st.shown = want; render(box); }, failed);
    } else if (t.dataset.bodyRetry !== undefined) {
      loadLater(box);
    } else if (t.dataset.bodyLess !== undefined) {
      st.shown = FIRST;
      render(box);
      box.scrollIntoView({ block: 'nearest' });
    } else if (t.dataset.bodyCopy !== undefined) {
      busy(t, load(box)).then(function () { window.silky.copy(st.text, t.dataset.bodyCopy); }, failed);
    }
  });
  init();
  document.addEventListener('htmx:afterSettle', function (e) { init(e.target); });
  // The page htmx keeps for the back button has the lines as elements, without their text: load it again then.
  document.addEventListener('htmx:beforeHistorySave', function () {
    document.querySelectorAll('[data-body]:has(.bl)').forEach(function (box) { box.setAttribute('data-body-later', ''); });
  });
})();
