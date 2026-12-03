/* Actor Atlas — network map, rendered with Apache ECharts.
   Depends on: echarts (vendored), plate-data.js (generated, carries x/y and degree). */
(function () {
  'use strict';

  var P = window.PLATE, N = P.nodes, E = P.edges, TECH = P.tech;
  var NSP = P.meta.groups, FLOOR = P.meta.floor;
  var SPCOL = {
    'China': '#a13b2e', 'Russia': '#544785', 'Iran': '#8a6a1c', 'North Korea': '#96376a',
    'Other state': '#2b6a58', 'Criminal': '#1d5f7d', 'Unattributed': '#6d6555'
  };
  var MAXW = E.reduce(function (m, e) { return Math.max(m, e[2]); }, 0);

  // node tuple: [id,label,sponsor,gid,techCount,url,x,y,deg]
  function nodeAt(i) { return N[i]; }

  var state = { sp: null, q: '', selected: null };
  var el = document.getElementById('map');
  var chart = echarts.init(el, null, { renderer: 'canvas' });

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function matches(n) {
    if (state.sp && n[2] !== state.sp) return false;
    if (!state.q) return true;
    var q = state.q.toLowerCase();
    return n[1].toLowerCase().indexOf(q) >= 0 || (n[3] || '').toLowerCase().indexOf(q) >= 0;
  }

  function edgeOpacity(w, doc) {
    if (doc) return 0.85;
    return 0.10 + 0.42 * Math.min(1, (w - FLOOR) / (MAXW - FLOOR));
  }

  function buildOption() {
    var W = el.clientWidth, H = el.clientHeight;
    // on a phone the labels need ~1:1 scale to stay readable; the map is then
    // larger than the viewport and the reader pans it, which is the right trade
    var small = W < 700;
    var zoom = small ? 0.82 : Math.max(0.45, Math.min(1.15, Math.min(W / 1000, H / 700)));

    var nodes = N.map(function (n, i) {
      var on = matches(n);
      return {
        name: n[1], x: n[6], y: n[7],
        symbolSize: 7 + Math.sqrt(n[8] || 1) * 4.4,
        itemStyle: {
          color: SPCOL[n[2]] || '#6d6555',
          borderColor: '#f6f3ea', borderWidth: 2,
          opacity: on ? 1 : 0.13
        },
        label: { show: on, opacity: on ? 1 : 0.12 },
        idx: i,
        value: n[8]
      };
    });

    var links = E.map(function (e, i) {
      var a = N[e[0]], b = N[e[1]];
      var on = matches(a) && matches(b);
      return {
        source: e[0], target: e[1], eidx: i,
        lineStyle: {
          color: e[4] ? '#a8541a' : '#0f5f66',
          width: e[4] ? 1.6 : 0.5 + 1.3 * Math.min(1, (e[2] - FLOOR) / (MAXW - FLOOR)),
          opacity: on ? edgeOpacity(e[2], e[4]) : 0.03,
          curveness: 0.14
        }
      };
    });

    return {
      animationDuration: 350,
      animationEasingUpdate: 'cubicOut',
      textStyle: { fontFamily: 'Inter, sans-serif' },
      tooltip: {
        trigger: 'item',
        backgroundColor: 'rgba(251,249,243,.97)',
        borderColor: '#ded6c4',
        borderWidth: 1,
        padding: [9, 12],
        textStyle: { color: '#17150f', fontSize: 12 },
        extraCssText: 'box-shadow:0 6px 22px rgba(20,18,12,.10);border-radius:3px;',
        formatter: function (p) {
          if (p.dataType === 'edge') {
            var e = E[p.data.eidx], a = N[e[0]], b = N[e[1]];
            return '<b>' + esc(a[1]) + '</b> ↔ <b>' + esc(b[1]) + '</b>' +
              '<div style="font-family:ui-monospace,monospace;font-size:10.5px;color:#6d6555;margin-top:4px">' +
              e[2].toFixed(3) + ' · ' + e[5].length + ' shared' + (e[4] ? ' · documented' : '') + '</div>';
          }
          var n = N[p.data.idx];
          return '<b>' + esc(n[1]) + '</b>' +
            '<div style="font-family:ui-monospace,monospace;font-size:10.5px;color:#6d6555;margin-top:4px">' +
            esc(n[2]) + ' · ' + esc(n[3]) + ' · ' + n[8] + ' relationships</div>';
        }
      },
      series: [{
        type: 'graph',
        layout: 'none',
        roam: true,
        draggable: true,
        center: [500, 350],
        zoom: zoom,
        left: 0, top: 0, right: 0, bottom: 0,
        data: nodes,
        links: links,
        edgeSymbol: ['none', 'none'],
        label: {
          show: true,
          position: 'right',
          formatter: '{b}',
          fontSize: 10,
          color: '#17150f',
          distance: 5,
          textBorderColor: '#f6f3ea',
          textBorderWidth: 3
        },
        labelLayout: { hideOverlap: true, moveOverlap: 'shiftY' },
        emphasis: {
          focus: 'adjacency',
          scale: 1.25,
          label: { show: true, fontWeight: 500 },
          itemStyle: { borderColor: '#17150f', borderWidth: 2 },
          lineStyle: { width: 2 }
        },
        blur: {
          itemStyle: { opacity: 0.12 },
          lineStyle: { opacity: 0.05 },
          label: { opacity: 0.1 }
        },
        itemStyle: { shadowBlur: 0 },
        lineStyle: { opacity: 1 }
      }]
    };
  }

  function render(preserve) {
    var opt = buildOption();
    if (!preserve) { opt.series[0].animationDuration = 0; }
    chart.setOption(opt, { notMerge: true });
  }

  // ---- detail panel ------------------------------------------------------
  var detail = document.getElementById('detail');

  function metric(v, label, hot) {
    return '<div><b' + (hot ? ' style="color:var(--doc)"' : '') + '>' + v + '</b><span>' + label + '</span></div>';
  }

  function showEdge(i) {
    var e = E[i], a = N[e[0]], b = N[e[1]];
    var sh = e[5].slice(0, 8).map(function (t) {
      var rec = TECH[t] || [t, 0];
      return '<li><code>' + esc(t) + '</code>' + esc(rec[0]) +
        '<em' + (rec[1] <= P.meta.rareDf ? ' class="rare"' : '') + '>df ' + rec[1] + '/' + NSP + '</em></li>';
    }).join('');
    var tools = (e[6] || []).map(function (t) { return '<span class="tool">' + esc(t) + '</span>'; }).join('');
    var cites = (e[7] || []).map(function (c) {
      var u = (typeof c === 'string') ? c : (c.u || '');
      var t = (typeof c === 'string') ? u : (c.t || u);
      var d = (c && c.d) ? ' <span style="color:var(--faint);font-family:var(--mono);font-size:9.5px">' + esc(c.d) + '</span>' : '';
      return '<li><a href="' + esc(u) + '">' + esc(t) + '</a>' + d + '</li>';
    }).join('');

    detail.innerHTML = '<div class="inner">' +
      '<div class="dh">' +
        '<div class="names">' + esc(a[1]) + '<span class="x">↔</span>' + esc(b[1]) + '</div>' +
        '<span class="spon" style="background:' + (SPCOL[a[2]] || '#6d6555') + '">' + esc(a[2]) + '</span>' +
        (a[2] === b[2] ? '' : '<span class="spon" style="background:' + (SPCOL[b[2]] || '#6d6555') + '">' + esc(b[2]) + '</span>') +
        '<span class="gid">' + esc(a[3]) + ' · ' + esc(b[3]) + '</span>' +
        '<div class="metric">' + metric(e[2].toFixed(3), 'similarity') +
          metric(e[5].length, 'shared') + metric(e[3], 'distinctive', e[3] > 0) + '</div>' +
      '</div>' +
      (e[4] ? '<p class="docnote"><b>Documented.</b> Both actors are named in the same incident record' +
        (cites ? ' — see sources below.' : '.') + '</p>' : '') +
      '<div class="dbody">' +
        '<div class="dcol"><h4>Rarest shared techniques</h4><ul class="tlist">' + sh + '</ul></div>' +
        '<div class="dcol">' +
          (tools ? '<h4>Shared tooling</h4><div class="tools">' + tools + '</div>' : '') +
          (cites ? '<h4>Sources</h4><ul class="srclist">' + cites + '</ul>' : '') +
          '<h4>Profiles</h4><ul class="srclist">' +
            '<li><a href="' + esc(a[5]) + '">' + esc(a[1]) + ' — wiki</a></li>' +
            '<li><a href="' + esc(b[5]) + '">' + esc(b[1]) + ' — wiki</a></li>' +
            '<li><a href="https://attack.mitre.org/groups/' + esc(a[3]) + '/">' + esc(a[3]) + ' — MITRE ATT&amp;CK</a></li>' +
            '<li><a href="https://attack.mitre.org/groups/' + esc(b[3]) + '/">' + esc(b[3]) + ' — MITRE ATT&amp;CK</a></li>' +
          '</ul>' +
        '</div>' +
      '</div></div>';
  }

  function showNode(i) {
    var n = N[i];
    var nbrs = E.map(function (e, k) { return { e: e, k: k }; })
      .filter(function (o) { return o.e[0] === i || o.e[1] === i; })
      .sort(function (x, y) { return y.e[2] - x.e[2]; });

    var list = nbrs.map(function (o) {
      var e = o.e, other = N[e[0] === i ? e[1] : e[0]];
      return '<li><a href="#" data-edge="' + o.k + '">' + esc(other[1]) + '</a>' +
        '<em' + (e[4] ? ' class="rare"' : '') + '>' + e[2].toFixed(3) + (e[4] ? ' · doc' : '') + '</em></li>';
    }).join('') || '<li style="color:var(--faint)">no relationships above the floor</li>';

    detail.innerHTML = '<div class="inner">' +
      '<div class="dh">' +
        '<div class="names">' + esc(n[1]) + '</div>' +
        '<span class="spon" style="background:' + (SPCOL[n[2]] || '#6d6555') + '">' + esc(n[2]) + '</span>' +
        '<span class="gid">' + esc(n[3]) + '</span>' +
        '<div class="metric">' + metric(n[8], 'relationships') + metric(n[4], 'techniques') + '</div>' +
      '</div>' +
      '<div class="dbody" style="grid-template-columns:1fr 1fr">' +
        '<div class="dcol"><h4>Connected to</h4><ul class="tlist nbr">' + list + '</ul></div>' +
        '<div class="dcol"><h4>Profiles</h4><ul class="srclist">' +
          '<li><a href="' + esc(n[5]) + '">' + esc(n[1]) + ' — wiki</a></li>' +
          '<li><a href="https://attack.mitre.org/groups/' + esc(n[3]) + '/">' + esc(n[3]) + ' — MITRE ATT&amp;CK</a></li>' +
        '</ul></div>' +
      '</div></div>';
  }

  detail.addEventListener('click', function (ev) {
    var a = ev.target.closest('[data-edge]');
    if (!a) return;
    ev.preventDefault();
    showEdge(+a.getAttribute('data-edge'));
  });

  // ---- interaction -------------------------------------------------------
  chart.on('click', function (p) {
    if (p.dataType === 'edge') { showEdge(p.data.eidx); return; }
    if (p.dataType === 'node') { showNode(p.data.idx); return; }
  });

  chart.on('mouseover', function (p) {
    if (p.dataType === 'node') document.getElementById('map').style.cursor = 'pointer';
    else if (p.dataType === 'edge') document.getElementById('map').style.cursor = 'pointer';
  });

  // ---- chips and search --------------------------------------------------
  (function chips() {
    var box = document.getElementById('chips');
    var counts = {};
    N.forEach(function (n) { counts[n[2]] = (counts[n[2]] || 0) + 1; });
    function make(label, sp, count) {
      var b = document.createElement('button');
      b.className = 'chip'; b.type = 'button';
      b.setAttribute('aria-pressed', sp === state.sp ? 'true' : 'false');
      b.innerHTML = (sp ? '<span class="sw" style="background:' + (SPCOL[sp] || '#6d6555') + '"></span>' : '') +
        esc(label) + (count ? ' <span class="c">' + count + '</span>' : '');
      b.addEventListener('click', function () {
        state.sp = (state.sp === sp) ? null : sp;
        box.querySelectorAll('.chip').forEach(function (c) { c.setAttribute('aria-pressed', 'false'); });
        if (state.sp) b.setAttribute('aria-pressed', 'true');
        render(true);
      });
      box.appendChild(b);
    }
    make('All actors', null, N.length);
    P.sponsors.forEach(function (sp) { if (counts[sp]) make(sp, sp, counts[sp]); });
  })();

  var q = document.getElementById('q');
  q.addEventListener('input', function () {
    state.q = q.value.trim();
    render(true);
  });

  window.addEventListener('resize', function () { chart.resize(); render(true); });

  render(false);

  // permalink: #apt41 opens that actor, #apt41,apt28 opens the pair
  (function hash() {
    var h = decodeURIComponent(location.hash.replace(/^#/, ''));
    if (!h) return;
    var parts = h.split(',');
    function find(slug) {
      for (var i = 0; i < N.length; i++) if (N[i][0] === slug.trim()) return i;
      return -1;
    }
    var a = find(parts[0]);
    if (a < 0) return;
    if (parts.length > 1) {
      var b = find(parts[1]);
      if (b < 0) return;
      for (var k = 0; k < E.length; k++) {
        if ((E[k][0] === a && E[k][1] === b) || (E[k][0] === b && E[k][1] === a)) { showEdge(k); return; }
      }
    }
    showNode(a);
  })();
})();
