/* Campaign ledger explorer — briefing 07.
   Progressive enhancement: the ledger is complete HTML without this file.
   Highlight-only filtering keeps every entry visible and readable. */
(function () {
  'use strict';
  var root = document.querySelector('.d-cx');
  if (!root) return;

  var ledger = root.querySelector('.d-cx-ledger');
  var access = root.querySelector('.d-cx-access');
  var count = root.querySelector('.d-cx-count');
  var jump = root.querySelector('.d-cx-jump');
  var eraBox = root.querySelector('.d-cx-eras');
  if (!ledger || !access || !count || !jump || !eraBox) return;

  var rows = Array.prototype.slice.call(root.querySelectorAll('tr.d-cx-entry'));
  var eras = Array.prototype.slice.call(eraBox.querySelectorAll('button'));
  var era = '';
  var firstMatch = null;

  function tally(attr, value) {
    return rows.filter(function (row) {
      return (row.getAttribute(attr) || '').split(' ').indexOf(value) > -1;
    }).length;
  }

  // Entry counts on the controls so the distribution is visible before clicking.
  eras.forEach(function (button) {
    var key = button.getAttribute('data-era');
    if (!key) return;
    button.textContent += ' \u00b7 ' + rows.filter(function (row) {
      return row.getAttribute('data-era') === key;
    }).length;
  });
  Array.prototype.forEach.call(access.options, function (option) {
    if (!option.value) return;
    option.textContent += ' \u00b7 ' + tally('data-access', option.value);
  });

  function update() {
    var category = access.value;
    var active = !!(era || category);
    var matches = rows.filter(function (row) {
      var okEra = !era || row.getAttribute('data-era') === era;
      var okCat = !category || (row.getAttribute('data-access') || '').split(' ').indexOf(category) > -1;
      var hit = okEra && okCat;
      if (active) {
        row.setAttribute('data-match', hit ? 'yes' : 'no');
      } else {
        row.removeAttribute('data-match');
      }
      return hit;
    });

    eras.forEach(function (button) {
      var key = button.getAttribute('data-era');
      button.setAttribute('aria-pressed', String(!category && key === era));
    });
    access.toggleAttribute('data-active', !!category);

    firstMatch = active ? matches[0] : null;
    count.textContent = active
      ? matches.length + ' of ' + rows.length + ' ledger entries highlighted. Other entries remain visible.'
      : 'All ' + rows.length + ' ledger entries \u00b7 one row may cover multiple organisations.';
    jump.hidden = !firstMatch;
  }

  // Bring the first match to the top of the ledger without touching page scroll.
  function scrollToFirst(moveFocus) {
    if (!firstMatch) return;
    var head = ledger.querySelector('thead');
    var offset = head ? head.getBoundingClientRect().height : 0;
    ledger.scrollTop += firstMatch.getBoundingClientRect().top
      - ledger.getBoundingClientRect().top - offset - 6;
    if (moveFocus) {
      var summary = firstMatch.querySelector('summary');
      (summary || firstMatch).focus({ preventScroll: true });
    }
  }

  eras.forEach(function (button) {
    button.addEventListener('click', function () {
      var key = button.getAttribute('data-era');
      era = key === era ? '' : key;
      access.value = '';
      update();
      scrollToFirst(false);
    });
  });

  access.addEventListener('change', function () {
    era = '';
    update();
    scrollToFirst(false);
  });

  // Same-page jump: scroll the ledger, not the document, and move focus so
  // keyboard and screen-reader users land on the first match.
  jump.addEventListener('click', function () {
    scrollToFirst(true);
  });

  update();
  root.setAttribute('data-ready', '');
})();
