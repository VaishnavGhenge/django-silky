// The Silky fish, the logo on the landing page and in the docs: it wakes up, swims a lap around the title and becomes the logo again.
// Once per visit, and when you point at it.
(function () {
  // The logo as cubic curves, the head at 20,4 and the tail at the lower left. All lengths are in units of its 24 by 24 box.
  var SHAPE = [[4,17],[7,16],[9,14],[10,11],[11,8],[13,5],[20,4],[19,11],[16,13],[13,14],[10,15],[8,17],[7,20]];
  var EYE = [16.2, 7.8], BODY = 20.5, WAKE = 450, CROUCH = 350, LAP = 2700, SETTLE = 900;
  var ROOT2 = Math.SQRT2, SVG = 'http://www.w3.org/2000/svg';

  // How far a point lies behind the head, and how far beside the line through the body.
  function along(p) { return ((20 - p[0]) + (p[1] - 4)) / ROOT2; }
  function beside(p) { return ((p[0] - 20) + (p[1] - 4)) / ROOT2; }
  function ease(x) { return x < 0 ? 0 : x > 1 ? 1 : x * x * (3 - 2 * x); }

  // A closed track around the title. It starts on the line the logo lies on, so the lap ends exactly where it began.
  function trackAround(svg, title) {
    var box = svg.getBoundingClientRect(), text = title.getBoundingClientRect(), unit = box.width / 24;
    var edge = (document.documentElement.clientWidth - box.left) / unit - 6;
    var right = Math.min((text.right - box.left) / unit + 13, edge);
    var path = document.createElementNS(SVG, 'path');
    path.setAttribute('d', 'M5.34 18.66L20 4C25-1 28-6 36-6H' + (right - 17) + 'A17 20 0 0 1 ' + (right - 17) + ' 34H11.7A9 9 0 0 1 5.34 18.66Z');
    return path;
  }

  function lap(link) {
    var svg = link.querySelector('.fish'), body = svg.querySelector('path'), rest = body.getAttribute('d');
    var track = trackAround(svg, link.querySelector('span')), length = track.getTotalLength();
    var home = Math.hypot(20 - 5.34, 18.66 - 4), start = null, last = 0, stroke = 0;
    var eye = document.createElementNS(SVG, 'ellipse');
    eye.setAttribute('style', 'fill: currentColor; stroke: none; color: ' + getComputedStyle(body).stroke);
    svg.appendChild(eye);
    svg.style.overflow = 'visible';
    svg.style.pointerEvents = 'none';

    function at(distance) { return track.getPointAtLength(((distance % length) + length) % length); }

    // Puts a point of the logo on the track, with the wave of the swimming body added.
    function place(p, head, wave) {
      var back = along(p), here = at(head - back), a = at(head - back - .4), b = at(head - back + .4);
      var dx = b.x - a.x, dy = b.y - a.y, size = Math.hypot(dx, dy) || 1;
      var side = beside(p) + wave * Math.pow(Math.max(back, 0) / BODY, 1.4) * Math.sin(stroke - back * .2);
      return [here.x - dy / size * side, here.y + dx / size * side];
    }

    function frame(now) {
      if (start === null) start = now;
      var t = now - start, swim = t - WAKE - CROUCH, done = swim - LAP;
      if (done > SETTLE) {
        body.setAttribute('d', rest);
        eye.remove();
        svg.removeAttribute('style');
        link.swimming = false;
        return;
      }
      // Back up a little, shoot off, glide a bit too far and drift back.
      var offset = swim < 0 ? -2.5 * ease((t - WAKE) / CROUCH)
        : done < 0 ? -2.5 + (length + 4.5) * ease(Math.pow(swim / LAP, .9))
        : length + 2 * (1 - ease(done / 500));
      var speed = Math.abs(offset - last);
      last = offset;
      stroke += .12 + speed * .085;
      var wave = t < WAKE ? 0 : 2.6 * ease((t - WAKE) / 300) * (1 - ease(done / 500));
      var points = SHAPE.map(function (p) { return place(p, home + offset, wave).map(function (v) { return v.toFixed(2); }).join(' '); });
      body.setAttribute('d', 'M' + points[0] + 'C' + points.slice(1).join(' '));

      // The eye opens, blinks once before the start and once at the end, and closes.
      var blink = Math.min(Math.abs(t - 330), Math.abs(done - 350)) / 70;
      var open = Math.min(ease(t / 160), ease(blink), 1 - ease((done - 700) / 180));
      var spot = place(EYE, home + offset, wave);
      eye.setAttribute('cx', spot[0]);
      eye.setAttribute('cy', spot[1]);
      eye.setAttribute('rx', 1.25 * ease(open * 3));
      eye.setAttribute('ry', 1.25 * open);
      requestAnimationFrame(frame);
    }
    link.swimming = true;
    requestAnimationFrame(frame);
  }

  document.querySelectorAll('a:has(> .fish)').forEach(function (link) {
    var still = matchMedia('(prefers-reduced-motion: reduce)');
    function play() { if (!still.matches && !link.swimming) lap(link); }
    link.addEventListener('pointerenter', play);
    link.addEventListener('focus', function () { if (link.matches(':focus-visible')) play(); });
    var seen = false;
    try { seen = sessionStorage.getItem('silky-fish'); } catch (e) { /* storage is blocked */ }
    if (seen) return;
    // In the docs on a phone the logo is in a closed menu.
    new IntersectionObserver(function (entries, observer) {
      if (!entries[0].isIntersecting) return;
      observer.disconnect();
      try { sessionStorage.setItem('silky-fish', '1'); } catch (e) { /* storage is blocked */ }
      document.fonts.ready.then(function () { setTimeout(play, 500); });
    }).observe(link);
  });
})();
