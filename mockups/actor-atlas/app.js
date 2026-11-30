/* Actor Atlas — mockup application */
(function () {
  'use strict';

  const D = window.ATLAS;
  if (window.cytoscapeFcose) cytoscape.use(window.cytoscapeFcose);

  const COL = { China: '#f87171', Russia: '#a78bfa', Iran: '#fbbf24', 'North Korea': '#f472b6',
                'Other state': '#34d399', Criminal: '#22d3ee', Unattributed: '#94a3b8' };
  const SPORDER = ['China', 'Russia', 'Iran', 'North Korea', 'Other state', 'Criminal', 'Unattributed'];
  const RARE = D.meta.rareTechDf;

  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tid = t => 'https://attack.mitre.org/techniques/' + (t.indexOf('.') > 0 ? t.split('.').join('/') : t) + '/';
  const tname = t => (D.tech[t] && D.tech[t][0]) || t;
  const tdf = t => (D.tech[t] ? D.tech[t][1] : 0);
  const ttac = t => D.ta[t] || '';

  /* ---------------- persistence ---------------- */
  const LS = 'atlas.mock.v2';
  let store = { accepted: {}, dismissed: [], notes: {} };
  try { Object.assign(store, JSON.parse(localStorage.getItem(LS) || '{}')); } catch (e) {}
  const save = () => { try { localStorage.setItem(LS, JSON.stringify(store)); } catch (e) {} };

  /* ---------------- effective graph ---------------- */
  const NODES = D.nodes.map(n => {
    const gid = store.accepted[n.id] || n.gid;
    const mapped = !n.resolved && !!store.accepted[n.id];
    const tech = mapped ? ((D.groups[gid] || [])[1] || []) : n.tech;
    return Object.assign({}, n, { gid, mapped, tech, resolved: n.resolved || mapped });
  });
  const NMAP = new Map(NODES.map(n => [n.id, n]));

  function weightedSim(a, b) {
    if (!a.tech.length || !b.tech.length) return [0, []];
    const A = new Set(a.tech), B = new Set(b.tech);
    let inter = 0, uni = 0;
    A.forEach(t => { const w = Math.log(D.meta.groups / Math.max(tdf(t), 1)); uni += w; if (B.has(t)) inter += w; });
    B.forEach(t => { if (!A.has(t)) uni += Math.log(D.meta.groups / Math.max(tdf(t), 1)); });
    const sh = a.tech.filter(t => B.has(t));
    return [uni ? inter / uni : 0, sh];
  }

  function buildEdges() {
    const es = D.edges.map(e => Object.assign({}, e, {
      rareT: e.sh.filter(t => tdf(t) <= RARE).length
    }));
    const have = new Set(es.map(e => e.s + '|' + e.t).concat(es.map(e => e.t + '|' + e.s)));
    // edges for actors mapped through the register
    NODES.filter(n => n.mapped).forEach(n => {
      const cand = [];
      NODES.filter(o => o.resolved && o.id !== n.id).forEach(o => {
        const [w, sh] = weightedSim(n, o);
        if (w > 0.02) cand.push({ o, w, sh });
      });
      cand.sort((a, b) => b.w - a.w);
      cand.slice(0, 3).forEach((c, i) => {
        const key = n.id + '|' + c.o.id;
        if (have.has(key)) return;
        have.add(key);
        es.push({ id: 'm' + n.id + i, s: n.id, t: c.o.id, w: Math.round(c.w * 1e4) / 1e4, doc: false,
                  sh: c.sh, tools: [], rare: [], cites: [], rareT: c.sh.filter(t => tdf(t) <= RARE).length, synth: true });
      });
    });
    return es;
  }
  let EDGES = buildEdges();

  function degreeOf(id) {
    let d = 0, rare = 0;
    EDGES.forEach(e => {
      if (e.s === id || e.t === id) { d++; if (e.rareT >= 2 || e.doc) rare++; }
    });
    return [d, rare];
  }

  /* ---------------- state ---------------- */
  const S = {
    mode: 'map',
    sel: null, selKind: null,
    cmpA: 'volt-typhoon', cmpB: 'salt-typhoon',
    q: '',
    tblSort: { key: 'tech', dir: -1 },
    filters: {
      sp: new Set(SPORDER), cls: new Set(['state', 'ecrime', 'unknown']),
      minW: 0.07, docOnly: false, commodity: false, hideIsolated: false, ghosts: false
    }
  };

  const $ = s => document.querySelector(s);
  const $$ = s => Array.from(document.querySelectorAll(s));

  /* ---------------- cytoscape ---------------- */
  const cy = cytoscape({
    container: $('#cy'),
    style: [
      { selector: 'node', style: {
        'background-color': n => COL[n.data('sponsor')] || '#94a3b8',
        'background-opacity': 0.2,
        'border-width': 1.6,
        'border-color': n => COL[n.data('sponsor')] || '#94a3b8',
        'border-opacity': 0.9,
        'label': 'data(label)', 'color': '#c9d6e6',
        'font-family': 'Inter, sans-serif', 'font-size': 11, 'font-weight': 500,
        'text-valign': 'bottom', 'text-halign': 'center', 'text-margin-y': 6,
        'text-outline-width': 3, 'text-outline-color': '#0a0e1a', 'text-outline-opacity': 0.95,
        'min-zoomed-font-size': 9,
        'width': 'data(size)', 'height': 'data(size)',
        'underlay-color': n => COL[n.data('sponsor')] || '#94a3b8',
        'underlay-opacity': 0.07, 'underlay-padding': 7, 'underlay-shape': 'ellipse',
        'transition-property': 'background-opacity, border-width, opacity', 'transition-duration': '150ms'
      }},
      { selector: 'node.cstate', style: { shape: 'hexagon' } },
      { selector: 'node.cecrime', style: { shape: 'round-rectangle' } },
      { selector: 'node.notech', style: { 'border-style': 'dotted', 'border-width': 2, 'border-opacity': 0.75, 'background-opacity': 0.12 } },
      { selector: 'node.ghost', style: { 'background-opacity': 0.05, 'border-opacity': 0.4, 'color': '#64748b', 'border-style': 'dashed' } },
      { selector: 'node.hl', style: { 'background-opacity': 0.45, 'border-width': 2.6 } },
      { selector: 'node.sel', style: { 'border-width': 3, 'border-color': '#ffffff', 'background-opacity': 0.45 } },
      { selector: 'node.hit', style: { 'border-width': 3, 'border-color': '#ffffff' } },
      { selector: 'edge', style: {
        'width': 'data(w)', 'line-color': '#5b6b82', 'opacity': 0.42, 'curve-style': 'bezier',
        'line-style': 'dashed', 'line-dash-pattern': [4, 4],
        'transition-property': 'opacity, line-color', 'transition-duration': '150ms'
      }},
      { selector: 'edge.commodity', style: { opacity: 0.09, width: 0.8 } },
      { selector: 'edge.strong', style: { opacity: 0.5, 'line-color': '#7c8ea8' } },
      { selector: 'edge.doc', style: { 'line-color': '#f59e0b', 'line-style': 'solid', opacity: 0.9, width: 2.4 } },
      { selector: 'edge.hl', style: { opacity: 0.95, 'line-color': '#cbd5e1' } },
      { selector: 'edge.doc.hl', style: { 'line-color': '#fbbf24', width: 3 } },
      { selector: '.dimmed', style: { opacity: 0.06 } }
    ],
    wheelSensitivity: 0.2, minZoom: 0.2, maxZoom: 3,
    layout: { name: 'preset' }
  });

  function classesFor(n) {
    return [n.resolved ? '' : 'ghost', n.tech.length === 0 ? 'notech' : '',
            n.cls === 'state' ? 'cstate' : n.cls === 'ecrime' ? 'cecrime' : 'cunknown'].filter(Boolean).join(' ');
  }

  function rebuild(keepView) {
    const els = [];
    NODES.forEach(n => els.push({ group: 'nodes', classes: classesFor(n),
      data: { id: n.id, label: n.label, sponsor: n.sponsor, techs: n.tech.length,
              size: 15 + 3.4 * Math.sqrt(n.tech.length) } }));
    EDGES.forEach(e => els.push({ group: 'edges', classes: (e.doc ? 'doc ' : '') + (e.rareT >= 2 ? 'strong' : 'commodity'),
      data: { id: e.id, source: e.s, target: e.t, w: 1 + Math.min(e.w, 0.32) * 9 } }));

    cy.elements().remove();
    cy.add(els);

    const n = cy.nodes().length;
    cy.nodes().forEach((nd, i) => { const a = (i / n) * Math.PI * 2; nd.position({ x: Math.cos(a) * 340, y: Math.sin(a) * 340 }); });

    runLayout(true);
    applyFilters();
  }

  function runLayout(fit) {
    cy.layout({
      name: S.layout || 'fcose', quality: 'default', randomize: false, animate: true, animationDuration: 600,
      nodeRepulsion: 42000, idealEdgeLength: 185, edgeElasticity: 0.38, gravity: 0.17, gravityRange: 2.7,
      numIter: 3000, tile: true, packComponents: false, nodeSeparation: 220,
      nodeDimensionsIncludeLabels: true,
      concentric: nd => nd.degree(false), levelWidth: () => 3, minNodeSpacing: 40, spacingFactor: 1.2
    }).run();
    cy.one('layoutstop', () => {
      if (fit) {
        const conn = cy.nodes().filter(nd => nd.connectedEdges().length > 0 && nd.style('display') !== 'none');
        const iso = cy.nodes().filter(nd => nd.connectedEdges().length === 0 && nd.style('display') !== 'none');
        if (iso.length && conn.length) {
          const bb = conn.boundingBox();
          iso.forEach((nd, i) => nd.position({ x: bb.x2 + 70, y: bb.y1 + 30 + i * 80 }));
        }
        cy.fit(cy.elements(':visible'), 45);
        updateStatus(visibleSet());
      }
    });
  }

  /* ---------------- filtering ---------------- */
  function matches(n, q) {
    const s = q.toLowerCase();
    if (!s) return true;
    return n.label.toLowerCase().indexOf(s) >= 0 || n.id.indexOf(s) >= 0 ||
      (n.gid || '').toLowerCase().indexOf(s) >= 0 ||
      n.aliases.some(a => a.toLowerCase().indexOf(s) >= 0) ||
      n.tech.some(t => t.toLowerCase() === s || tname(t).toLowerCase().indexOf(s) >= 0);
  }

  function isVisibleNode(n) {
    if (!n.resolved) return false;
    if (!S.filters.sp.has(n.sponsor)) return false;
    if (!S.filters.cls.has(n.cls)) return false;
    if (!matches(n, S.q)) return false;
    return true;
  }

  function visibleSet() {
    const nodes = NODES.filter(isVisibleNode);
    let edges = EDGES.filter(e => {
      if (!nodes.some(n => n.id === e.s) || !nodes.some(n => n.id === e.t)) return false;
      if (e.w < S.filters.minW) return false;
      if (S.filters.docOnly && !e.doc) return false;
      if (!S.filters.commodity && e.rareT === 0 && !e.doc) return false;
      return true;
    });
    let keep = new Set(nodes.map(n => n.id));
    if (S.filters.hideIsolated) {
      const live = new Set();
      edges.forEach(e => { live.add(e.s); live.add(e.t); });
      keep = new Set([...keep].filter(id => live.has(id)));
      edges = edges.filter(e => keep.has(e.s) && keep.has(e.t));
    }
    return { nodes, edges, keep };
  }

  function applyFilters() {
    const v = visibleSet();
    cy.nodes().forEach(nd => nd.style('display', v.keep.has(nd.id()) ? 'element' : 'none'));
    cy.edges().forEach(e => {
      const id = e.id();
      const vis = v.edges.some(x => x.id === id);
      e.style('display', vis ? 'element' : 'none');
    });
    const hidden = NODES.filter(n => n.resolved).length - v.nodes.length;
    const note = $('#hidden-note');
    note.textContent = hidden > 0 ? hidden + ' actor' + (hidden === 1 ? '' : 's') + ' hidden by filters' : '';
    note.classList.toggle('on', hidden > 0);
    updateStatus(v);
    if (S.mode === 'table') renderTable(v);
  }

  function updateStatus(v) {
    const sel = S.sel ? (S.selKind === 'node' ? (NMAP.get(S.sel) || {}).label : 'relationship') : '—';
    $('#status').innerHTML =
      '<span><b>' + v.nodes.length + '</b> of ' + NODES.filter(n => n.resolved).length + ' actors</span>' +
      '<span><b>' + v.edges.length + '</b> relationships</span>' +
      '<span><b>' + v.edges.filter(e => e.doc).length + '</b> documented</span>' +
      '<span class="right"><span>selected <b>' + esc(sel) + '</b></span>' +
      '<span>' + D.meta.groups + ' ATT&amp;CK groups</span><span>pin ' + esc(D.meta.pin.replace('enterprise-attack ', '')) + '</span></span>';
  }

  /* ---------------- rail ---------------- */
  function countBy(fn) {
    const m = {};
    NODES.filter(n => n.resolved).forEach(n => { const k = fn(n); m[k] = (m[k] || 0) + 1; });
    return m;
  }

  function renderRail() {
    const spCount = countBy(n => n.sponsor);
    const clCount = countBy(n => n.cls);
    const spHtml = SPORDER.filter(s => spCount[s]).map(s =>
      '<label class="facet ' + (S.filters.sp.has(s) ? '' : 'off') + '">' +
      '<input type="checkbox" data-sp="' + esc(s) + '" ' + (S.filters.sp.has(s) ? 'checked' : '') + '>' +
      '<i style="background:' + COL[s] + '"></i>' + esc(s) + '<b>' + spCount[s] + '</b></label>').join('');
    const clHtml = ['state', 'ecrime', 'unknown'].filter(c => clCount[c]).map(c =>
      '<label class="facet ' + (S.filters.cls.has(c) ? '' : 'off') + '">' +
      '<input type="checkbox" data-cls="' + c + '" ' + (S.filters.cls.has(c) ? 'checked' : '') + '>' +
      { state: 'State-sponsored', ecrime: 'Criminal', unknown: 'Unknown' }[c] +
      '<b>' + clCount[c] + '</b></label>').join('');

    $('#rail').innerHTML =
      '<h4>Sponsor</h4>' + spHtml +
      '<h4>Class (as recorded)</h4>' + clHtml +
      '<h4>Minimum similarity</h4>' +
      '<input class="slider" type="range" id="minw" min="0.07" max="0.30" step="0.01" value="' + S.filters.minW + '">' +
      '<div class="slider-val"><span>0.07</span><span id="minwv">' + S.filters.minW.toFixed(2) + '</span><span>0.30</span></div>' +
      '<h4>Edges</h4>' +
      '<label class="facet ' + (S.filters.docOnly ? '' : 'off') + '"><input type="checkbox" id="doconly" ' + (S.filters.docOnly ? 'checked' : '') + '>Documented only</label>' +
      '<label class="facet ' + (S.filters.commodity ? '' : 'off') + '"><input type="checkbox" id="commodity" ' + (S.filters.commodity ? 'checked' : '') + '>Include commodity overlap</label>' +
      '<h4>Nodes</h4>' +
      '<label class="facet ' + (S.filters.hideIsolated ? '' : 'off') + '"><input type="checkbox" id="hideiso" ' + (S.filters.hideIsolated ? 'checked' : '') + '>Hide isolated actors</label>' +
      '<h4>Layout</h4>' +
      '<select id="layoutsel">' +
      ['fcose', 'concentric', 'circle', 'grid'].map(l => '<option value="' + l + '" ' + (S.layout === l ? 'selected' : '') + '>' + (l === 'fcose' ? 'fCoSE (force)' : l) + '</option>').join('') +
      '</select>' +
      '<button class="reset" id="resetfilters">Reset filters</button>';

    $$('#rail input[data-sp]').forEach(el => el.addEventListener('change', () => {
      const s = el.getAttribute('data-sp');
      el.checked ? S.filters.sp.add(s) : S.filters.sp.delete(s);
      renderRail(); applyFilters();
    }));
    $$('#rail input[data-cls]').forEach(el => el.addEventListener('change', () => {
      const c = el.getAttribute('data-cls');
      el.checked ? S.filters.cls.add(c) : S.filters.cls.delete(c);
      renderRail(); applyFilters();
    }));
    $('#minw').addEventListener('input', ev => {
      S.filters.minW = parseFloat(ev.target.value);
      $('#minwv').textContent = S.filters.minW.toFixed(2);
      applyFilters();
    });
    $('#doconly').addEventListener('change', ev => { S.filters.docOnly = ev.target.checked; applyFilters(); });
    $('#commodity').addEventListener('change', ev => { S.filters.commodity = ev.target.checked; applyFilters(); });
    $('#hideiso').addEventListener('change', ev => { S.filters.hideIsolated = ev.target.checked; applyFilters(); });
    $('#layoutsel').addEventListener('change', ev => { S.layout = ev.target.value; runLayout(false); cy.fit(cy.elements(':visible'), 45); });
    $('#resetfilters').addEventListener('click', () => {
      S.filters = { sp: new Set(SPORDER), cls: new Set(['state', 'ecrime', 'unknown']), minW: 0.07,
                    docOnly: false, commodity: false, hideIsolated: false, ghosts: false };
      S.q = ''; $('#q').value = '';
      renderRail(); applyFilters(); runLayout(true);
    });
  }

  /* ---------------- drawer ---------------- */
  function pill(text, colour) { return '<span class="pill" style="color:' + colour + '">' + esc(text) + '</span>'; }

  function renderIntro() {
    const top = EDGES.slice().sort((a, b) => b.w - a.w).slice(0, 5);
    const busiest = NODES.filter(n => n.resolved).map(n => ({ n, d: degreeOf(n.id)[0] })).sort((a, b) => b.d - a.d).slice(0, 4);
    $('#drawer').innerHTML =
      '<div class="kick">Overview</div>' +
      '<h2>Actor relationships</h2>' +
      '<p class="sub">Every edge is either <b style="color:#fbbf24">documented</b> (an incident record in this wiki cites both actors) or <b style="color:#cbd5e1">computed</b> (their ATT&amp;CK technique sets overlap more than the corpus baseline predicts). Solid amber lines are evidence. Dashed grey lines are an argument.</p>' +
      (function () {
        const v = visibleSet();
        const total = NODES.filter(n => n.resolved).length;
        const filt = v.nodes.length < total;
        return '<div class="kv"><div><b>' + v.nodes.length + '</b><span>actors' + (filt ? ' of ' + total : '') + '</span></div>' +
          '<div><b>' + v.edges.length + '</b><span>relationships' + (filt ? ' shown' : '') + '</span></div>' +
          '<div><b>' + v.edges.filter(e => e.doc).length + '</b><span>documented</span></div></div>' +
          (filt ? '<p class="sub" style="font-size:11px;color:#64748b">Filters are narrowing the view — <a href="#" id="intro-reset">reset them</a>.</p>' : '');
      })() +
      '<h3>Strongest relationships</h3>' +
      top.map(e => {
        const a = NMAP.get(e.s), b = NMAP.get(e.t);
        return '<div class="nbr" data-edge="' + esc(e.id) + '"><i style="background:' + (COL[a.sponsor] || '#94a3b8') + '"></i>' +
          esc(a.label) + ' <span style="color:#3f4f66">·</span> ' + esc(b.label) +
          '<em>' + (e.doc ? 'cited' : e.w.toFixed(2)) + '</em></div>';
      }).join('') +
      '<h3>Most connected</h3>' +
      busiest.map(x => '<div class="nbr" data-node="' + esc(x.n.id) + '"><i style="background:' + (COL[x.n.sponsor] || '#94a3b8') + '"></i>' +
        esc(x.n.label) + '<em>' + x.d + '</em></div>').join('') +
      '<div class="note"><b>Start here:</b> click any edge to see the exact techniques behind it. ' +
        'If the shared list is all commodity techniques, the line is probably noise.</div>' +
      '<div class="btns"><button class="btn" data-method="1">How this is built</button></div>' +
      foot();
    const ir = document.getElementById('intro-reset');
    if (ir) ir.addEventListener('click', ev => { ev.preventDefault(); document.getElementById('resetfilters').click(); });
    bindDrawer();
  }

  function foot() {
    return '<div class="sub" style="margin-top:20px;padding-top:12px;border-top:1px solid #1e293b;font-size:10.5px;color:#556577">' +
      'Mockup only — nothing published. Data: wiki frontmatter + MITRE ATT&amp;CK pin ' + esc(D.meta.pin) +
      '. Cytoscape.js 3.35 + fCoSE.</div>';
  }

  function renderNode(id) {
    const n = NMAP.get(id);
    if (!n) return renderIntro();
    const [deg, rareDeg] = degreeOf(id);
    const ink = EDGES.filter(e => e.s === id || e.t === id).sort((a, b) => b.w - a.w);
    const sig = n.tech.slice(0, 10);
    // tactic breakdown
    const tacCount = {};
    n.tech.forEach(t => { const k = ttac(t) || 'other'; tacCount[k] = (tacCount[k] || 0) + 1; });
    const tacs = Object.entries(tacCount).sort((a, b) => b[1] - a[1]);
    const maxT = tacs.length ? tacs[0][1] : 1;

    $('#drawer').innerHTML =
      '<div class="kick">' + pill(n.sponsor, COL[n.sponsor] || '#94a3b8') +
        '<span>' + esc(n.cls) + ' · ' + esc(n.band) + '</span>' +
        (n.mapped ? '<span style="color:#f59e0b">mapped in register</span>' : '') + '</div>' +
      '<h2>' + esc(n.label) + '</h2>' +
      '<p class="sub">' + (n.gid
        ? '<a href="https://attack.mitre.org/groups/' + esc(n.gid) + '/" target="_blank" rel="noopener">' + esc(n.gid) + '</a>'
        : 'no ATT&amp;CK entry') +
        ' · <a href="' + esc(n.url) + '" target="_blank" rel="noopener">wiki page ↗</a></p>' +
      '<div class="kv"><div><b>' + n.tech.length + '</b><span>techniques</span></div>' +
        '<div><b>' + deg + '</b><span>relationships</span></div>' +
        '<div><b>' + n.inc.length + '</b><span>corpus hits</span></div></div>' +
      (n.aliases.length ? '<h3>Vendor aliases</h3><div class="alias">' + n.aliases.map(a => '<span>' + esc(a) + '</span>').join('') + '</div>' : '') +
      (tacs.length ? '<h3>Technique mix by tactic</h3><div class="tac">' + tacs.slice(0, 7).map(([k, v]) =>
        '<div class="t"><span>' + esc(D.tactics[k] || k) + '</span><div><i style="width:' + (v / maxT * 100).toFixed(0) + '%"></i></div><b>' + v + '</b></div>').join('') + '</div>' : '') +
      (sig.length ? '<h3>Signature TTPs <span style="text-transform:none;letter-spacing:0;color:#4a5a70">(rarest first)</span></h3><table>' +
        sig.map(t => '<tr><td class="id"><a href="' + tid(t) + '" target="_blank" rel="noopener">' + esc(t) + '</a></td>' +
          '<td>' + esc(tname(t)) + '</td><td class="df">' + tdf(t) + '/' + D.meta.groups + '</td></tr>').join('') + '</table>' : '') +
      (n.tech.length > 10 ? '<details style="margin-top:8px"><summary class="sub" style="cursor:pointer;color:#7d8ea6">All ' + n.tech.length + ' techniques</summary><table>' +
        n.tech.map(t => '<tr><td class="id">' + esc(t) + '</td><td>' + esc(tname(t)) + '</td><td class="df">' + tdf(t) + '</td></tr>').join('') + '</table></details>' : '') +
      (ink.length ? '<h3>Relationships</h3>' + ink.map(e => {
        const other = NMAP.get(e.s === id ? e.t : e.s);
        return '<div class="nbr" data-edge="' + esc(e.id) + '"><i style="background:' + (COL[other.sponsor] || '#94a3b8') + '"></i>' +
          esc(other.label) + '<em>' + (e.doc ? 'cited' : e.w.toFixed(2)) + (e.rareT ? ' ·' + e.rareT + 'r' : '') + '</em></div>';
      }).join('') : '') +
      '<h3>Corpus coverage</h3>' +
      (n.inc.length ? n.inc.map(i => '<div class="nbr" style="cursor:default"><i style="background:#f59e0b"></i><a href="' + esc(i.u) + '" target="_blank" rel="noopener">' + esc(i.t) + '</a><em>' + esc(i.d) + '</em></div>').join('')
        : '<p class="sub">No incident page in this wiki cites this actor. Absence of coverage is not absence of activity — it is a gap in the corpus.</p>') +
      '<h3>Analyst note</h3>' +
      '<textarea id="note" placeholder="Local only — saved in this browser">' + esc(store.notes[id] || '') + '</textarea>' +
      '<div class="btns">' +
        '<button class="btn primary" data-compare="' + esc(id) + '">Compare</button>' +
        '<button class="btn" data-focus="' + esc(id) + '">Focus</button>' +
        '<button class="btn" data-clear="1">Clear</button>' +
      '</div>' +
      (n.tech.length === 0 && n.resolved ? '<div class="ghostline">ATT&amp;CK publishes no techniques for this actor, so no similarity can be computed. The absence of edges is a data gap, not an assessment that it works alone.</div>' : '') +
      foot();

    const ta = $('#note');
    if (ta) ta.addEventListener('input', () => { store.notes[id] = ta.value; save(); });
    bindDrawer();
  }

  function renderEdge(id) {
    const e = EDGES.find(x => x.id === id);
    if (!e) return renderIntro();
    const a = NMAP.get(e.s), b = NMAP.get(e.t);
    const shared = e.sh.slice().sort((x, y) => tdf(x) - tdf(y));
    const rareN = shared.filter(t => tdf(t) <= RARE).length;
    const signal = shared.length ? rareN / shared.length : 0;

    $('#drawer').innerHTML =
      '<div class="kick">' + (e.doc ? pill('documented', '#f59e0b') + '<span>incident record</span>'
        : pill('computed', '#94a3b8') + '<span>' + (e.rare.length >= 2 ? 'shared rare tooling' : 'technique overlap') + '</span>') +
        (e.synth ? '<span style="color:#f59e0b">via register mapping</span>' : '') + '</div>' +
      '<h2>' + esc(a.label) + ' <span style="color:#475569">↔</span> ' + esc(b.label) + '</h2>' +
      '<p class="sub">' + (e.doc
        ? 'Both actors are cited in the same incident record in this wiki.'
        : 'Their technique sets overlap more than the ATT&amp;CK baseline would predict.') + '</p>' +
      (e.doc ? '' :
        '<div class="bar' + (signal < 0.15 ? ' warn' : '') + '"><i style="width:' + Math.min(100, e.w / 0.30 * 100).toFixed(0) + '%"></i></div>' +
        '<div class="sub mono" style="font-size:11px;margin-top:0;display:flex;justify-content:space-between">' +
        '<span>similarity ' + e.w.toFixed(3) + '</span><span>' + rareN + ' rare of ' + shared.length + ' shared</span></div>' +
        (signal < 0.15 ? '<div class="note"><b>Weak signal:</b> almost all overlap here is commodity technique — ' +
          'techniques used across a large share of ATT&amp;CK groups. Treat this as a candidate lead, not a relationship.</div>' : '')) +
      (e.doc ? '<h3>Citation</h3>' + e.cites.map(c =>
        '<div class="nbr" style="cursor:default"><i style="background:#f59e0b"></i><a href="' + esc(c.u) + '" target="_blank" rel="noopener">' + esc(c.t) + '</a><em>' + esc(c.d) + '</em></div>').join('') : '') +
      (shared.length ? '<h3>Shared techniques <span style="text-transform:none;letter-spacing:0;color:#4a5a70">(rarest first)</span></h3><table>' +
        shared.slice(0, 14).map(t => '<tr><td class="id"><a href="' + tid(t) + '" target="_blank" rel="noopener">' + esc(t) + '</a></td>' +
          '<td>' + esc(tname(t)) + '</td><td class="df">' + tdf(t) + '/' + D.meta.groups + '</td></tr>').join('') + '</table>' +
        (shared.length > 14 ? '<p class="sub" style="font-size:11px">+' + (shared.length - 14) + ' more</p>' : '') : '') +
      (e.rare.length ? '<h3>Rare shared tooling</h3><div class="alias">' + e.rare.map(t => '<span>' + esc(t) + '</span>').join('') + '</div>' : '') +
      '<div class="note"><b>What this does not mean:</b> shared technique and tool overlap is a lead for analysis, ' +
        'not proof of shared tasking, shared infrastructure or a common operator.</div>' +
      '<div class="btns"><button class="btn" data-compare2="' + esc(a.id) + ',' + esc(b.id) + '">Compare these two</button>' +
      '<button class="btn" data-clear="1">Clear</button></div>' +
      foot();
    bindDrawer();
  }

  function bindDrawer() {
    $$('#drawer [data-node]').forEach(el => el.addEventListener('click', () => select('node', el.getAttribute('data-node'))));
    $$('#drawer [data-edge]').forEach(el => el.addEventListener('click', () => select('edge', el.getAttribute('data-edge'))));
    $$('#drawer [data-clear]').forEach(el => el.addEventListener('click', () => { select(null); renderIntro(); }));
    $$('#drawer [data-focus]').forEach(el => el.addEventListener('click', () => focusNode(el.getAttribute('data-focus'))));
    $$('#drawer [data-method]').forEach(el => el.addEventListener('click', openMethod));
    $$('#drawer [data-compare]').forEach(el => el.addEventListener('click', () => {
      const v = el.getAttribute('data-compare');
      S.cmpA = v; if (S.cmpB === v) S.cmpB = (NODES.find(n => n.resolved && n.id !== v) || {}).id;
      setMode('compare');
    }));
    $$('#drawer [data-compare2]').forEach(el => el.addEventListener('click', () => {
      const p = el.getAttribute('data-compare2').split(',');
      S.cmpA = p[0]; S.cmpB = p[1]; setMode('compare');
    }));
  }

  /* ---------------- selection ---------------- */
  function clearHighlight() { cy.elements().removeClass('dimmed'); cy.elements().removeClass('hl'); cy.elements().removeClass('sel'); }

  function select(kind, id) {
    S.sel = id; S.selKind = kind;
    clearHighlight();
    if (kind === 'node') {
      const el = cy.getElementById(id);
      if (el && el.length) {
        el.addClass('sel');
        el.closedNeighborhood().removeClass('dimmed');
        cy.elements().not(el.closedNeighborhood()).addClass('dimmed');
        el.closedNeighborhood().addClass('hl');
        renderNode(id);
      }
    } else if (kind === 'edge') {
      const el = cy.getElementById(id);
      if (el && el.length) {
        el.addClass('hl');
        el.connectedNodes().addClass('hl');
        cy.elements().not(el.connectedNodes().union(el)).addClass('dimmed');
        renderEdge(id);
      }
    }
    updateStatus(visibleSet());
  }

  function focusNode(id) {
    const el = cy.getElementById(id);
    if (!el || !el.length) return;
    select('node', id);
    cy.animate({ center: { eles: el }, zoom: Math.max(cy.zoom(), 1.25) }, { duration: 300 });
  }

  cy.on('mouseover', 'node', ev => {
    if (S.sel) return;
    const n = ev.target;
    cy.elements().not(n.closedNeighborhood()).addClass('dimmed');
    n.closedNeighborhood().addClass('hl');
  });
  cy.on('mouseout', 'node', () => { if (!S.sel) clearHighlight(); });
  cy.on('mouseover', 'edge', ev => {
    if (S.sel) return;
    const e = ev.target;
    cy.elements().not(e.connectedNodes().union(e)).addClass('dimmed');
    e.addClass('hl');
  });
  cy.on('mouseout', 'edge', () => { if (!S.sel) clearHighlight(); });
  cy.on('tap', 'node', ev => select('node', ev.target.id()));
  cy.on('tap', 'edge', ev => select('edge', ev.target.id()));
  cy.on('tap', ev => { if (ev.target === cy) { S.sel = null; clearHighlight(); renderIntro(); updateStatus(visibleSet()); } });

  /* ---------------- modes ---------------- */
  function setMode(m) {
    S.mode = m;
    $$('.tabs button').forEach(b => b.classList.toggle('on', b.getAttribute('data-mode') === m));
    $('#cy').classList.toggle('off', m !== 'map');
    document.body.classList.toggle('wide', m !== 'map');
    $$('.view').forEach(v => v.classList.toggle('on', v.id === 'view-' + m));
    $$('.map-only').forEach(el => el.style.display = m === 'map' ? '' : 'none');
    if (m === 'table') renderTable(visibleSet());
    if (m === 'compare') renderCompare();
    if (m === 'register') renderRegister();
    if (m === 'map') { cy.resize(); }
  }

  /* ---------------- table ---------------- */
  function renderTable(v) {
    const rows = v.nodes.map(n => {
      const [d, r] = degreeOf(n.id);
      return { n, d, r };
    });
    const k = S.tblSort.key, dir = S.tblSort.dir;
    rows.sort((a, b) => {
      let x, y;
      if (k === 'label') { x = a.n.label.toLowerCase(); y = b.n.label.toLowerCase(); return x < y ? -dir : x > y ? dir : 0; }
      if (k === 'sponsor') { x = a.n.sponsor; y = b.n.sponsor; return x < y ? -dir : x > y ? dir : 0; }
      x = k === 'tech' ? a.n.tech.length : k === 'deg' ? a.d : k === 'rare' ? a.r : k === 'inc' ? a.n.inc.length : a.n.tech.length;
      y = k === 'tech' ? b.n.tech.length : k === 'deg' ? b.d : k === 'rare' ? b.r : k === 'inc' ? b.n.inc.length : b.n.tech.length;
      return (x - y) * dir;
    });
    const th = (key, label, cls) => '<th data-k="' + key + '" class="' + (cls || '') + '">' + label +
      (S.tblSort.key === key ? (S.tblSort.dir > 0 ? ' ↑' : ' ↓') : '') + '</th>';
    $('#view-table').innerHTML =
      '<div class="vh"><h2>Actor register</h2><p>' + rows.length + ' actors in scope · click a row for detail · ' +
      'sorted by ' + esc(S.tblSort.key) + '</p></div>' +
      '<table class="tbl"><thead><tr>' + th('label', 'Actor') + th('sponsor', 'Sponsor') +
      th('tech', 'Techniques', 'num') + th('deg', 'Relationships', 'num') + th('rare', 'Distinctive ties', 'num') +
      th('inc', 'Corpus hits', 'num') + '<th class="num">ATT&amp;CK</th></tr></thead><tbody>' +
      rows.map(r => '<tr data-node="' + esc(r.n.id) + '">' +
        '<td><span style="display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:7px;background:' + (COL[r.n.sponsor] || '#94a3b8') + '"></i>' + esc(r.n.label) + '</td>' +
        '<td style="color:#8a9cb6">' + esc(r.n.sponsor) + '</td>' +
        '<td class="num">' + r.n.tech.length + '</td><td class="num">' + r.d + '</td>' +
        '<td class="num">' + r.r + '</td><td class="num">' + r.n.inc.length + '</td>' +
        '<td class="num" style="color:#00b4d8">' + esc(r.n.gid || '—') + '</td></tr>').join('') +
      '</tbody></table>';
    $$('#view-table tr[data-node]').forEach(tr => tr.addEventListener('click', () => {
      setMode('map'); select('node', tr.getAttribute('data-node')); focusNode(tr.getAttribute('data-node'));
    }));
    $$('#view-table th[data-k]').forEach(t => t.addEventListener('click', () => {
      const key = t.getAttribute('data-k');
      S.tblSort = { key, dir: S.tblSort.key === key ? -S.tblSort.dir : -1 };
      renderTable(visibleSet());
    }));
  }

  /* ---------------- compare ---------------- */
  function renderCompare() {
    const opts = NODES.filter(n => n.resolved).sort((a, b) => a.label.localeCompare(b.label))
      .map(n => '<option value="' + esc(n.id) + '" ' + (S.cmpA === n.id ? 'selected' : '') + '>' + esc(n.label) + '</option>').join('');
    const optsB = NODES.filter(n => n.resolved).sort((a, b) => a.label.localeCompare(b.label))
      .map(n => '<option value="' + esc(n.id) + '" ' + (S.cmpB === n.id ? 'selected' : '') + '>' + esc(n.label) + '</option>').join('');
    const A = NMAP.get(S.cmpA), B = NMAP.get(S.cmpB);
    let body = '';
    if (A && B && A.id !== B.id) {
      const [w, shared] = weightedSim(A, B);
      const setA = new Set(A.tech), setB = new Set(B.tech);
      const onlyA = A.tech.filter(t => !setB.has(t));
      const onlyB = B.tech.filter(t => !setA.has(t));
      const sh = shared.slice().sort((x, y) => tdf(x) - tdf(y));
      const rareN = sh.filter(t => tdf(t) <= RARE).length;
      body =
        '<div class="grid2">' +
        '<div class="card"><h4>Similarity</h4><div class="score">' + w.toFixed(3) + '</div>' +
        '<p class="sub" style="margin-top:4px">IDF-weighted Jaccard · ' + sh.length + ' shared techniques · ' +
        rareN + ' rare</p><div class="bar"><i style="width:' + Math.min(100, w / 0.35 * 100).toFixed(0) + '%"></i></div></div>' +
        '<div class="card"><h4>Edge on the map?</h4><p class="sub" style="margin-top:0">' +
        (EDGES.some(e => (e.s === A.id && e.t === B.id) || (e.s === B.id && e.t === A.id))
          ? 'Yes — this pair is drawn.'
          : 'No — similarity is below the drawing threshold or the pair is outside each node\'s top three.') +
        '</p><p class="sub" style="color:#64748b">Threshold ' + D.meta.floor + ' · top ' + D.meta.k + ' neighbours per actor.</p></div>' +
        '</div>' +
        '<div class="grid2" style="grid-template-columns:1fr 1fr">' +
        '<div class="card"><h4>Only ' + esc(A.label) + ' (' + onlyA.length + ')</h4><div class="alias" style="max-height:150px;overflow:auto">' +
        onlyA.slice(0, 24).map(t => '<span class="tchip" title="' + esc(t) + ' · ' + esc(tname(t)) + '">' + esc(t) + ' <em>' + esc(tname(t)) + '</em></span>').join('') + '</div></div>' +
        '<div class="card"><h4>Only ' + esc(B.label) + ' (' + onlyB.length + ')</h4><div class="alias" style="max-height:150px;overflow:auto">' +
        onlyB.slice(0, 24).map(t => '<span class="tchip" title="' + esc(t) + ' · ' + esc(tname(t)) + '">' + esc(t) + ' <em>' + esc(tname(t)) + '</em></span>').join('') + '</div></div>' +
        '</div>' +
        '<div class="card" style="margin-top:14px"><h4>Shared, rarest first</h4><table>' +
        sh.slice(0, 18).map(t => '<tr><td class="id"><a href="' + tid(t) + '" target="_blank" rel="noopener">' + esc(t) + '</a></td>' +
          '<td>' + esc(tname(t)) + '</td><td class="df">' + tdf(t) + '/' + D.meta.groups + '</td></tr>').join('') + '</table></div>';
    } else {
      body = '<p class="sub">Pick two different actors.</p>';
    }
    $('#view-compare').innerHTML =
      '<div class="vh"><h2>Compare</h2><p>What two actors actually have in common — and what is only theirs.</p></div>' +
      '<div class="cmp-pick"><select id="cmpA">' + opts + '</select>' +
      '<button class="btn" id="swap">⇄</button>' +
      '<select id="cmpB">' + optsB + '</select></div>' + body;

    $('#cmpA').addEventListener('change', ev => { S.cmpA = ev.target.value; renderCompare(); });
    $('#cmpB').addEventListener('change', ev => { S.cmpB = ev.target.value; renderCompare(); });
    $('#swap').addEventListener('click', () => { const t = S.cmpA; S.cmpA = S.cmpB; S.cmpB = t; renderCompare(); });
  }

  /* ---------------- register ---------------- */
  function gidOwner(gid, exceptSlug) {
    const n = NODES.find(x => x.resolved && x.gid === gid && x.id !== exceptSlug);
    return n ? n.label : null;
  }

  function applyMap(slug, gid) {
    const owner = gidOwner(gid, slug);
    if (owner) { flashReg(slug, 'G-ID ' + gid + ' is already represented by ' + owner + ' — mapping would duplicate it.'); return; }
    store.accepted[slug] = gid;
    store.dismissed = store.dismissed.filter(x => x !== slug);
    save(); refreshAll(); renderRegister();
  }

  function flashReg(slug, msg) {
    const el = document.querySelector('#view-register [data-warn="' + slug + '"]');
    if (el) { el.textContent = msg; el.style.display = 'block'; }
  }

  function renderRegister() {
    const un = NODES.filter(n => !n.resolved || n.mapped);
    const mapped = un.filter(n => n.mapped).length;
    const open = D.nodes.filter(n => !n.resolved && !store.accepted[n.id] && !store.dismissed.includes(n.id));

    const row = n => {
      const props = (D.proposals[n.id] || []);
      return '<div class="reg" data-row="' + esc(n.id) + '">' +
        '<div class="who"><b>' + esc(n.label) + '</b>' +
        '<small>' + esc(n.cls) + ' · ' + esc(n.band) + ' · no ATT&amp;CK match</small>' +
        '<div class="sugg" style="align-items:center">' +
        (props.length ? props.map(p => '<button class="' + (p.score < 0.75 ? 'low' : '') + '" data-map="' + esc(n.id) + '|' + esc(p.gid) + '">' +
          esc(p.name) + ' <em>' + esc(p.gid) + ' ' + (p.score * 100).toFixed(0) + '%</em>' +
          (gidOwner(p.gid, n.id) ? ' <em style="color:#f87171">dup</em>' : '') + '</button>').join('')
          : '<span style="font-size:11px;color:#64748b">no string candidate above 55% — map manually</span>') +
        '<div class="reg-search"><input placeholder="Search 187 groups…" data-q="' + esc(n.id) + '"></div>' +
        '</div>' +
        '<div class="sugg" data-res="' + esc(n.id) + '"></div>' +
        '<div class="warnline" data-warn="' + esc(n.id) + '" style="display:none"></div>' +
        '</div>' +
        '<button class="btn" data-dismiss="' + esc(n.id) + '">Leave off map</button>' +
        '</div>';
    };

    $('#view-register').innerHTML =
      '<div class="vh"><h2>Merge register</h2><p>' + (open.length + mapped) + ' actor-tagged pages have no ATT&amp;CK ID · ' +
      mapped + ' mapped · ' + open.length + ' open</p></div>' +
      '<div class="note" style="margin-bottom:16px"><b>Why this exists:</b> string similarity is not attribution. ' +
      'Nine of eleven alias collisions in ATT&amp;CK resolve automatically because one side is marked revoked; the rest need a human. ' +
      'Every mapping here is a judgement call you own, and the site should record who made it.</div>' +
      (mapped ? '<h3 style="font-size:9.5px;letter-spacing:.13em;text-transform:uppercase;color:#4a5a70">Mapped in this browser</h3>' +
        NODES.filter(n => n.mapped).map(n => '<div class="reg"><div class="who"><b>' + esc(n.label) + '</b>' +
          '<small>→ ' + esc(n.gid) + ' ' + esc((D.groups[n.gid] || [])[0] || '') + '</small></div>' +
          '<button class="btn danger" data-unmap="' + esc(n.id) + '">Undo</button></div>').join('') : '') +
      '<h3 style="font-size:9.5px;letter-spacing:.13em;text-transform:uppercase;color:#4a5a70;margin-top:18px">Unresolved</h3>' +
      (open.length ? open.map(row).join('') : '<p class="sub">Nothing left open in this browser.</p>');

    $$('#view-register [data-map]').forEach(b => b.addEventListener('click', () => {
      const parts = b.getAttribute('data-map').split('|');
      applyMap(parts[0], parts[1]);
    }));
    $$('#view-register [data-dismiss]').forEach(b => b.addEventListener('click', () => {
      const slug = b.getAttribute('data-dismiss');
      if (!store.dismissed.includes(slug)) store.dismissed.push(slug);
      save(); renderRegister();
    }));
    $$('#view-register [data-unmap]').forEach(b => b.addEventListener('click', () => {
      delete store.accepted[b.getAttribute('data-unmap')];
      save(); refreshAll(); renderRegister();
    }));
    $$('#view-register input[data-q]').forEach(inp => {
      const slug = inp.getAttribute('data-q');
      inp.addEventListener('input', () => {
        const q = inp.value.trim().toLowerCase();
        const res = document.querySelector('#view-register [data-res="' + slug + '"]');
        if (q.length < 2) { res.innerHTML = ''; return; }
        const hits = Object.entries(D.groups).filter(([gid, g]) => g[0].toLowerCase().indexOf(q) >= 0 || gid.toLowerCase() === q).slice(0, 6);
        res.innerHTML = hits.map(([gid, g]) => '<button data-map="' + esc(slug) + '|' + esc(gid) + '">' +
          esc(g[0]) + ' <em>' + esc(gid) + ' ' + g[1].length + ' t</em></button>').join('') ||
          '<span style="font-size:11px;color:#64748b">no match</span>';
        res.querySelectorAll('[data-map]').forEach(b => b.addEventListener('click', () => {
          const parts = b.getAttribute('data-map').split('|');
          applyMap(parts[0], parts[1]);
        }));
      });
    });
  }

  /* ---------------- rebuild after mapping ---------------- */
  function refreshAll() {
    // recompute node tech lists and edges from the store
    NODES.forEach(n => {
      const base = D.nodes.find(x => x.id === n.id);
      const gid = store.accepted[n.id] || base.gid;
      n.gid = gid;
      n.mapped = !base.resolved && !!store.accepted[n.id];
      n.resolved = base.resolved || n.mapped;
      n.tech = n.mapped ? ((D.groups[gid] || [])[1] || []) : base.tech;
    });
    EDGES = buildEdges();
    rebuild(false);
    applyFilters();
    updateStatus(visibleSet());
    if (S.mode === 'map') cy.fit(cy.elements(':visible'), 45);
  }

  /* ---------------- export ---------------- */
  function download(name, text, mime) {
    const b = new Blob([text], { type: mime || 'text/plain' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(b); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
  }

  function exportCSV() {
    const v = visibleSet();
    const rows = [['actor', 'gid', 'sponsor', 'class', 'band', 'techniques', 'relationships', 'distinctive', 'corpus_hits']];
    v.nodes.forEach(n => {
      const [d, r] = degreeOf(n.id);
      rows.push([n.label, n.gid, n.sponsor, n.cls, n.band, n.tech.length, d, r, n.inc.length]);
    });
    download('actor-atlas.csv', rows.map(r => r.map(x => '"' + String(x).replace(/"/g, '""') + '"').join(',')).join('\n'), 'text/csv');
  }

  function exportJSON() {
    const v = visibleSet();
    download('actor-atlas.json', JSON.stringify({
      meta: D.meta, nodes: v.nodes.map(n => ({ id: n.id, label: n.label, gid: n.gid, sponsor: n.sponsor, techniques: n.tech })),
      edges: v.edges.map(e => ({ source: e.s, target: e.t, weight: e.w, documented: e.doc, shared: e.sh, rareTools: e.rare }))
    }, null, 2), 'application/json');
  }

  function exportPNG() {
    const wasMap = S.mode === 'map';
    if (!wasMap) setMode('map');
    setTimeout(() => {
      const url = cy.png({ full: true, scale: 2, bg: '#0a0e1a' });
      const a = document.createElement('a');
      a.href = url; a.download = 'actor-atlas.png'; document.body.appendChild(a); a.click(); a.remove();
      if (!wasMap) setMode('table');
    }, 120);
  }

  function permalink() {
    return location.origin + location.pathname + '#n=' + (S.selKind === 'node' ? S.sel : '');
  }

  /* ---------------- method sheet ---------------- */
  function openMethod() { $('#method').classList.add('on'); }
  function closeMethod() { $('#method').classList.remove('on'); }

  /* ---------------- hash routing ---------------- */
  function routeHash() {
    const h = (location.hash || '').replace('#', '');
    if (h.indexOf('n=') === 0) { const id = h.slice(2); if (NMAP.get(id)) { select('node', id); return true; } }
    if (h.indexOf('e=') === 0) { const id = h.slice(2); if (EDGES.some(e => e.id === id)) { select('edge', id); return true; } }
    return false;
  }

  /* ---------------- boot ---------------- */
  function boot() {
    renderRail();
    rebuild(true);
    renderIntro();
    updateStatus(visibleSet());

    $$('.tabs button').forEach(b => b.addEventListener('click', () => setMode(b.getAttribute('data-mode'))));

    let t;
    $('#q').addEventListener('input', ev => {
      S.q = ev.target.value;
      clearTimeout(t);
      t = setTimeout(() => {
        applyFilters();
        if (S.mode === 'table') renderTable(visibleSet());
      }, 90);
    });
    document.addEventListener('keydown', ev => {
      if (ev.key === '/' && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {
        ev.preventDefault(); $('#q').focus();
      }
      if (ev.key === 'Escape') { closeMethod(); $('#exportmenu').classList.remove('on'); }
    });

    $('#exportbtn').addEventListener('click', ev => { ev.stopPropagation(); $('#exportmenu').classList.toggle('on'); });
    document.addEventListener('click', () => $('#exportmenu').classList.remove('on'));
    $('#exp-png').addEventListener('click', exportPNG);
    $('#exp-csv').addEventListener('click', exportCSV);
    $('#exp-json').addEventListener('click', exportJSON);
    $('#exp-link').addEventListener('click', () => {
      navigator.clipboard && navigator.clipboard.writeText(permalink());
    });
    $('#aboutbtn').addEventListener('click', openMethod);
    $('#method-close').addEventListener('click', closeMethod);
    $('#method').addEventListener('click', ev => { if (ev.target.id === 'method') closeMethod(); });
    $('#zoomin').addEventListener('click', () => cy.zoom({ level: cy.zoom() * 1.25, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } }));
    $('#zoomout').addEventListener('click', () => cy.zoom({ level: cy.zoom() * 0.8, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } }));
    $('#zoomfit').addEventListener('click', () => cy.fit(cy.elements(':visible'), 45));

    const qp = new URLSearchParams(location.search);
    if (qp.get('v')) setMode(qp.get('v'));
    if (qp.get('m')) openMethod();
    window.addEventListener('hashchange', () => { if (!routeHash()) renderIntro(); });
    if (!routeHash()) setTimeout(() => {}, 0);
    setTimeout(routeHash, 900);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
