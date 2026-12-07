/* Cross-reference hover cards for dossier pages.
 *
 * Progressive enhancement only: the links are real <a href> elements rendered by
 * build_site.py. If this file fails to load, 404s, or the JSON fetch fails, every
 * link still navigates — the reader loses the preview, not the reference.
 *
 * Card copy lives in docs/data/xref.json, keyed by "type:slug" and named in each
 * link's data-x attribute, so N links cost one small fetch rather than N inline
 * blobs of HTML.
 */
(function () {
  var script = document.currentScript ||
    (function () { var s = document.getElementsByTagName('script'); return s[s.length - 1]; })();
  var src = script && script.getAttribute('data-xrefs');
  var links = [].slice.call(document.querySelectorAll('a.xref[data-x]'));
  if (!src || !links.length) return;

  var card = null, timer = null, owner = null, data = null;

  function build() {
    card = document.createElement('div');
    card.id = 'xcard';
    card.setAttribute('role', 'tooltip');
    card.setAttribute('aria-hidden', 'true');
    /* Static skeleton only — every value below is injected with textContent,
       never interpolated into markup, so card copy cannot carry HTML. */
    card.innerHTML =
      '<div class="k"><span class="k1"></span><em class="k2"></em></div>' +
      '<span class="t"></span><span class="p"></span><span class="m"></span>';
    document.body.appendChild(card);
  }

  function place(el) {
    var r = el.getBoundingClientRect();
    var w = card.offsetWidth || 312;
    var h = card.offsetHeight || 170;
    var x = Math.min(Math.max(12, r.left), window.innerWidth - w - 12);
    var y = r.bottom + 8;
    if (y + h + 12 > window.innerHeight) y = Math.max(12, r.top - h - 8);
    card.style.left = x + 'px';
    card.style.top = y + 'px';
  }

  function show(el) {
    var d = data && data[el.getAttribute('data-x')];
    if (!d) return;
    card.querySelector('.k1').textContent = d.k || 'Cross-reference';
    card.querySelector('.k2').textContent = d.d || '';
    card.querySelector('.t').textContent = d.t || '';
    card.querySelector('.p').textContent = d.p || '';
    card.querySelector('.m').textContent = d.m || '';
    card.querySelector('.p').style.display = d.p ? '' : 'none';
    card.querySelector('.m').style.display = d.m ? '' : 'none';
    card.classList.add('on');
    card.setAttribute('aria-hidden', 'false');
    owner = el;
    place(el);
  }

  function hide() {
    if (!card) return;
    card.classList.remove('on');
    card.setAttribute('aria-hidden', 'true');
    owner = null;
  }

  function arm(el) {
    el.addEventListener('mouseenter', function () { clearTimeout(timer); show(el); });
    el.addEventListener('mouseleave', function () { timer = setTimeout(hide, 110); });
    el.addEventListener('click', function () { hide(); });
  }

  function start(json) {
    data = json;
    build();
    /* Hover cards are a pointer affordance: on touch, a tap is the navigation
       and a preview that appears as the page unloads is noise. Focus/blur still
       arms for keyboards either way. */
    var canHover = !window.matchMedia || window.matchMedia('(hover: hover)').matches;
    links.forEach(function (el) {
      el.addEventListener('focus', function () { clearTimeout(timer); show(el); });
      el.addEventListener('blur', hide);
      if (canHover) arm(el);
    });
    if (card) {
      card.addEventListener('mouseenter', function () { clearTimeout(timer); });
      card.addEventListener('mouseleave', function () { timer = setTimeout(hide, 110); });
    }
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });
    /* A keyboard focus scrolls the link into view, which fires scroll before the
       card has settled — hiding it made the card unreachable by Tab. When the
       card was opened by focus, keep it and move it with the link instead. */
    function settle() {
      if (owner && owner === document.activeElement) { place(owner); return; }
      hide();
    }
    window.addEventListener('scroll', settle, { passive: true });
    window.addEventListener('resize', settle);
  }

  if (window.fetch) {
    fetch(src, { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { if (j) start(j); })
      .catch(function () { /* links still work */ });
  }
})();
