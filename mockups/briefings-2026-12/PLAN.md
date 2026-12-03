# Briefings + Dossier tier: integration plan for cyber.peterjaycox.com

**Status:** proposal — nothing built yet. Mockup exists at `mockups/briefings-2026-12/index.src.html`.
**Author:** Hermes · **Date:** 3 December 2026

**Goal:** make the long-form threat-actor briefings a first-class section of the public
cyber site, and give wiki entries a defensible way to advertise that a full assessment
sits behind them — without pretending the rest of the corpus is deeper than it is.

---

## 1. What I measured before designing anything

I read the build, the wiki metadata bundle and the existing reports pipeline. Four
findings shape the whole design.

| Measure | Value | Source |
|---|---|---|
| Wiki entries | 1,638 | `docs/wiki/wiki-meta.js` → `total` |
| Median entry length | **175 words** | computed from `items[].words` |
| 90th percentile | 277 words | " |
| Longest entry | 3,200 words (`clickfix`) | " |
| Entries ≥ 600 words | **12** | " |
| Entries ≥ 1,200 words **and** ≥ 5 cited sources | **0** | " |
| ShinyHunters entry | 897 words · 6 sections · 7 inbound links · **0 parsed sources** | " |

**Finding 1 — the corpus is a reference index, not a library.** At a 175-word median the
wiki is a glossary that happens to be very good at linking. Any "spotlight the best
entries" feature will, on today's data, highlight 12 pages out of 1,638. That is a
workable shelf, but it must be built to surface an *exception*, not to rank a field.

**Finding 2 — sourcing is invisible to the build, so no entry can ever earn a quality
score.** `build_wiki_meta()` counts sources by scanning `<a href="http…">`. The wiki's
actual citation convention is Obsidian-style `^[raw/digests/Cyber-Digest-2026-08-28.md]`,
which is not a link. Result: the ShinyHunters entry cites four digests and parses as
**zero** sources. Every page in the corpus scores the same on evidence — zero. This is
the single highest-value fix in the plan: it makes sourcing computable, visible to
readers, and a real quality signal.

**Finding 3 — deep reports already have a home, but the wrong shape.** `_reports_load()`
reads `Cyber Digest/Reports/*.json` and `build_reports()` renders each into a fixed
schema: sectors → incidents → themes → actors → watchlist → methodology. That is a
sector-incident-review format. A narrative briefing with figures, photographs and an
arrest chronology does not fit it, and bending it to fit would damage both.

**Finding 4 — the nav is full.** `NAV_ITEMS` has seven top-level entries and there is a
measured comment in `site.css` noting that a seventh→eighth item pushes the row past the
990 px cutover and wraps. **Briefings must therefore live inside the Reports dropdown,
not as a new top-level item.**

---

## 2. The model: one artefact, three surfaces

The briefing is not a page — it is the top of a stack. The wiki entry is the summary;
the briefing is the evidence; the tier is the pointer between them.

```
  Obsidian vault                          Public site
  ─────────────                           ───────────
  Wiki/briefings/shinyhunters.md   ──►    /briefings/shinyhunters.html   ← long-form, 15k words
        │                                         ▲
        │ frontmatter: briefing: shinyhunters     │ "Read the full assessment →"
        ▼                                         │
  Wiki/entities/shinyhunters.md    ──►    /wiki/entities/shinyhunters.html  ← 900-word canonical entry
        │                                         │
        └── tier: dossier ──────────────────────► │  badge + constellation marker
                                                  ▼
                                          /wiki/ (browse) + homepage shelf
```

**Rule:** one briefing per entity, one entity per briefing. The wiki page stays the
canonical short answer and keeps its URL and its inbound links; the briefing is the
long-form companion. Neither duplicates the other.

---

## 3. The Dossier tier — definition

A computed 0–10 score, stored per entry in `wiki-meta.js`, with a manual override in
frontmatter (`tier: dossier`) so editorial judgement can beat arithmetic.

| Signal | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| **Cited sources** (external links) | 0–1 | 2–4 | 5–7 | 8+ |
| **Sections** (`<h2>`) | 0–1 | 2–3 | 4–5 | 6+ |
| **Length** | < 400 w | 400–799 | 800–1,199 | 1,200+ |
| **Inbound links** | 0–1 | 2–4 | 5+ | — |
| **Linked briefing** | — | — | — | +1 bonus |

**Bands:** `dossier` ≥ 8 · `brief` 5–7 · `stub` < 5 (no badge, no change to the UI).

Worked example — the ShinyHunters entry:

| | today | after the briefing lands |
|---|---|---|
| Sources | 0 → **0 pts** | 12 → **3 pts** |
| Sections | 6 → **2 pts** | 6 → **2 pts** |
| Length | 897 → **1 pt** | 897 → **1 pt** |
| Inbound | 7 → **2 pts** | 7 → **2 pts** |
| Briefing | none → **0** | yes → **+1** |
| **Total** | **5 (brief)** | **9 (dossier)** |

The rubric is deliberately weighted toward evidence over length. A 3,200-word essay with
no citations should not outrank a tight 1,000-word entry with twelve sources — that is
the failure mode of every "content quality score" ever shipped.

**Honest projection:** on current data, three to five entries reach `dossier` once their
citations parse (ShinyHunters, Scattered Spider, LAPSUS$, TeamPCP, MITRE ATT&CK). That
is the right number for a shelf. If it ever exceeds ~12, the bar is too low.

---

## 4. Spotlight surfaces

Four placements, in order of value per unit of work.

**1. The wiki entry itself (highest value).** Above the body: a slim banner —
`DOSSIER · 15,400 words · 76 sources · read the full assessment →`. Plus a metadata rail
on the right at ≥1100 px carrying sources, related incidents and dates. This is what
makes a page *feel* deeper, more than any badge.

**2. The homepage shelf.** A "Dossiers" row of 3–4 cards under the existing Latest /
Story DB / Wiki trio, reusing `.card`. Each card: title, one-line description, and a
mono meta line (`15,400 words · 76 sources · Nov 2026`).

**3. The wiki browse surface.** A `Dossiers only` filter chip beside the existing
type/severity filters, and a small filled ring on the node in the constellation so a
dossier is distinguishable at a glance without reading a label.

**4. The Reports index.** A "Briefings" strip above the sector reviews, because a reader
who lands on `/reports/` looking for analysis should find the deepest thing first.

**Rejected:** a numeric "quality score" on every card. It invites comparison across
incomparable entry types (a CVE stub vs an actor profile), and the site's voice is
editorial, not gamified.

---

## 5. Restyle specification

The current briefing uses Fraunces + IBM Plex Mono on near-black with an amber accent.
It reads as a government product. The site is Inter + JetBrains Mono on navy with a cyan
accent and 12 px radii. Porting is mostly token substitution, but three things need
design decisions rather than find-and-replace.

**Tokens**

| | current | site |
|---|---|---|
| Background | `#0a0d12` | `#0a0e1a` (`--bg`) |
| Panel | `#111721` | `#111827` (`--surface`) |
| Accent | amber `#e0a94a` | cyan `#00b4d8` (`--accent`) |
| Secondary | teal `#52c7bd` | `#22d3ee` (`--tag-blue-text`) |
| Alert | `#d95c5c` | `#ef4444` (`--red`) |
| Tertiary | violet `#9b8cd8` | `#8b5cf6` (`--purple`) |
| Display font | Fraunces (serif) | Inter 700/800 |
| Mono | IBM Plex Mono | JetBrains Mono |
| Radius | 0 | 12 px cards · 999 px pills · 6 px kicker |

**Decisions, not substitutions:**

- **Hero.** Use `.hero.hero-band` per the house rule for sub-pages, with the content
  constrained to 700 px and a soft radial scrim so the band graphic never collides with
  text. Stat pills sit *below* the hero on the page background — the homepage pattern —
  because inside the hero they run into the illustration.
- **Keep the serif?** No. But a dossier should still feel heavier than a digest page, so
  the differentiation moves to *structure*: a full-width band, a `DOSSIER` flag, a larger
  type scale (17 px body vs the site's 16 px), and numbered section markers.
- **Light theme.** The site ships an auto/light/dark toggle. The briefing's palette is
  dark-only today; it needs a `[data-theme="light"]` block or it will be unreadable for
  half the readers. This is a real task, not a footnote.

**Retained as-is:** the seven hand-authored SVG figures (recoloured to site tokens), the
photo gallery, the confidence chips, the sources list with its counter fix, and the
print stylesheet.

---

## 6. Implementation

Ten steps, ordered so each one is independently verifiable and nothing is deployed until
step 10. Every command is run from `~/Desktop/Hermes/Cyber Site` with the project
interpreter (`~/.hermes/bin/python3` on this Mac; the AGENTS.md venv path no longer
exists).

### Step 1 — Register the section (no content yet)

**Files:** `scripts/build_site.py`
- `SITEMAP_SECTIONS` (line ~1114): add `"briefings"`.
- `_nav_reports_children()` (line ~284): append
  `("briefings/index.html", "Briefings", "🗂️", "Full-length threat-actor and campaign dossiers.")`.
- `NAV_ITEMS` Reports entry `prefixes`: add `"briefings/"`.

**Verify:** `~/.hermes/bin/python3 -c "import sys; sys.path.insert(0,'scripts'); import build_site as b; print([x[1] for x in b._nav_reports_children()])"`
**Expected:** `['Latest edition', 'Daily', 'Monthly', 'Sector reviews', 'Briefings']`

### Step 2 — A briefings loader and renderer

**Files:** `scripts/build_site.py` — new `_briefings_load()` and `build_briefings()`.
Reads `VAULT/Wiki/briefings/*.md`, splits frontmatter with the existing `parse_md()`,
converts with the existing `md_to_html()`, wraps in `head()` + `foot()`, writes
`docs/briefings/<slug>.html` plus an index at `docs/briefings/index.html`.

Frontmatter contract:

```yaml
---
title: ShinyHunters
subtitle: A data-theft and extortion brand that has outlived three arrest waves
date: 2026-11-28
kind: threat-actor          # threat-actor | campaign | incident | sector
entity: shinyhunters        # links back to wiki/entities/shinyhunters.html
confidence: high
words: 15400
figures: 7
---
```

**Verify:** build, then `ls docs/briefings/`
**Expected:** `index.html  shinyhunters.html`

### Step 3 — Port the ShinyHunters report into the vault

**Files:** create `…/Cyber Vault/Cyber/Wiki/briefings/shinyhunters.md` (body converted
from `report.html`), and `…/briefings/assets/` for the four photographs.
Figures stay as inline SVG in the markdown body, recoloured: amber `#e0a94a` → `#00b4d8`,
teal `#52c7bd` → `#22d3ee`, red `#d95c5c` → `#ef4444`, violet `#9b8cd8` → `#8b5cf6`,
panel `#111721` → `#111827`.

**Verify:** `grep -c "#e0a94a" docs/briefings/shinyhunters.html`
**Expected:** `0`

### Step 4 — Make citations parseable (the unlock)

**Files:** `scripts/build_site.py` — extend `md_to_html()` to convert
`^[raw/digests/Cyber-Digest-YYYY-MM-DD.md]` into
`<a class="cite" href="…/daily/YYYY-MM-DD.html">Cyber Digest, DD Mon YYYY</a>`.

This is what turns `sources: 0` into `sources: 12` and makes the tier meaningful. It also
improves every existing wiki page for free — the single highest-leverage change here.

**Verify:** rebuild, then
`~/.hermes/bin/python3 -c "import re,json;d=json.loads(re.search(r'(\{.*\})',open('docs/wiki/wiki-meta.js').read(),re.S).group(1));print(len([i for i in d['items'] if i['sources']]))"`
**Expected:** a four-digit number (today it is near zero)

### Step 5 — Compute the tier

**Files:** `scripts/build_site.py` — `compute_tier(item)` implementing §3; call it inside
`build_wiki_meta()` and emit `tier` on each item; honour a frontmatter `tier:` override.

**Verify:** the count of dossiers
`… -c "…;print(sum(1 for i in d['items'] if i.get('tier')=='dossier'))"`
**Expected:** `3`–`5` (not 0, not 40)

### Step 6 — Surface it on the entry page

**Files:** `scripts/build_site.py` `build_wiki()`, `assets/site.css`.
Above `.wiki-body`: a `.dossier-banner` when `tier == dossier`, carrying the flag, the
word/source counts and the link. Add `.dossier-flag`, `.dossier-banner`, `.dossier-rail`.

**Verify:** screenshot `/wiki/entities/shinyhunters.html` at 1440 px in both themes.

### Step 7 — Homepage shelf

**Files:** `scripts/build_site.py` `build_index()`.
A "Dossiers" row of up to four cards, sourced from the briefings list, inserted after the
Latest/Story DB/Wiki trio. Reuse `.card`; add `.badge-dossier`.

**Verify:** `grep -c "badge-dossier" docs/index.html` → `1`–`4`.

### Step 8 — Constellation filter

**Files:** `templates/wiki-constellation.js`, `templates/wiki-constellation.css`.
A `Dossiers` chip beside the existing filters, plus a filled ring on dossier nodes.

**Verify:** load `/wiki/`, toggle the chip, confirm the count matches step 5.

### Step 9 — Sitemap and feed

**Files:** `scripts/build_site.py` `build_sitemap()`.
Briefings are indexable (unlike the CV); each gets a `<url>` with `changefreq=monthly`.

**Verify:** `grep -c "briefings/" docs/sitemap.xml` → ≥ number of briefings.

### Step 10 — Build and deploy

```bash
bash ~/.hermes/scripts/cyber-site-deploy.sh
```

**Expected:** four gates pass (`index.html`/`.dailynum`, no `storys` typo,
`verify_css_refs`, `verify_storydb_boolean`), commit pushed, Pages rebuilt.

---

## 7. Files likely to change

| File | Change |
|---|---|
| `scripts/build_site.py` | nav child, sitemap section, `_briefings_load`, `build_briefings`, `compute_tier`, citation parser, `build_wiki` banner, `build_index` shelf, `main()` wiring |
| `assets/site.css` | `.dossier-flag`, `.dossier-banner`, `.dossier-rail`, `.badge-dossier`, `.pillrow`, light-theme overrides |
| `templates/wiki-constellation.js` | dossier filter + node marker |
| `templates/wiki-constellation.css` | chip and marker styling |
| `AGENTS.md` | document the briefings pipeline and the tier rule |
| `…/Cyber/Wiki/briefings/*.md` | new content (vault, not repo) |
| `…/Cyber/Wiki/entities/shinyhunters.md` | add `briefing: shinyhunters` to frontmatter |

---

## 8. Risks and how each is handled

- **Nav overflow.** An eighth top-level item wraps the toolbar at the 990 px cutover
  (measured, noted in `site.css`). Briefings goes inside Reports. Non-negotiable.
- **`--fresh` wipes `docs/`.** Any new root-level artefact must be emitted from `main()`
  or it disappears on the next build. Step 2 must write through the build, never by hand.
- **Light theme.** A dark-only briefing is unreadable for anyone whose OS is light, which
  is the site's default state on a fresh visit. Step 6 includes the override block.
- **Tier gaming.** Word count is capped at 3 points out of 10 and evidence is weighted
  first, so padding a page cannot promote it. A frontmatter override exists for editorial
  calls, and should be rare — if it becomes routine the tier means nothing.
- **Photographs and licensing.** The Kurtaj/Jubair/Flowers images are police releases; the
  Dubrovsky image is press. The site has a `/licensing.html` page and it must name them.
- **Standalone shell.** `AGENTS.md` forbids hand-rolled HTML with its own `<style>` and no
  nav. The ported briefing must go through `head()`/`foot()`, which is exactly why step 3
  is a conversion rather than a file copy.

---

## 9. Decisions taken (3 December 2026)

All four were settled by the site owner:

1. **Briefings are indexable.** They go in the sitemap with `changefreq=monthly`. The CV
   remains the only `noindex` section.
2. **One canonical briefing per threat actor.** Updated in place, with a changelog
   section — no dated duplicates.
3. **Both surfaces.** A Dossiers shelf on the homepage *and* a `/briefings/` index.
4. **The wiki entry does not shrink.** It stays at ~900 words as the fast answer.

Still open: whether the prototype in `mockups/briefings-2026-12/` is signed off for
the build steps, or needs another pass.

---

## 10. What "done" looks like

- `/briefings/shinyhunters.html` renders in site chrome, both themes, 1440 px and 390 px.
- The wiki entity page carries a dossier banner linking to it.
- `wiki-meta.js` reports a non-zero source count for most entries and 3–5 dossiers.
- The homepage shows a Dossiers shelf; `/wiki/` can filter to dossiers.
- Four deploy gates pass; the sitemap lists the briefing.

