# Dossier improvements — record card + promotion bar (mockup, 2026-12-08)

Two proposals for the `/briefings/` dossier format, rendered in the site's own tokens.
Nothing here is wired into `build_site.py`; these are standalone mockups for review.

- `record-card.html` — the standard opener, plus the same component on a wiki entity page.
- `briefings-index.html` — the promotion bar and companion nesting on the Briefings index.
- `render.py` — headless-Chrome render to `render/*.png` (dark + light, device scale 2).
  Run: `~/.hermes/bin/python3 render.py`

## 1. Record card

Eight fixed fields between the deck and the KPI strip, so every dossier can be read
against every other one at a glance:

| # | Field | Source today |
|---|---|---|
| 1 | Actor class | `d-metaline` (hand-authored) |
| 2 | State sponsor | `d-metaline` |
| 3 | Tracking (ATT&CK ID + campaign) | `d-metaline` |
| 4 | Operational status | `d-metaline` |
| 5 | First observed | **new** — needs a frontmatter key |
| 6 | Attributed incidents | computed from the campaign ledger (`d-cx-entry` count) |
| 7 | Confidence | lifted from the prose chips; needs one authoritative value |
| 8 | Span (words / sources / last reviewed) | `words`/`sources` in frontmatter; **`reviewed:` is new** |

New frontmatter keys needed: `actor_class`, `sponsor`, `tracking`, `status`,
`first_observed`, `confidence`, `reviewed`. Existing dossiers can be backfilled by hand
once; after that the card renders itself.

Implementation sketch: `_dossier_record(b)` in `build_site.py`, called from
`build_briefings()` immediately after the `<header class="d-hero">` block; CSS lives in
`templates/briefing.css` (`.d-record*`). Wiki entity pages read the same frontmatter
through `load_wiki_summaries()` — one source of truth, no second edit.

Why it matters beyond tidiness: fields 5 and 8 are the two facts a reader of a
six-month-old assessment actually needs (how long has this been going, have you checked
it since), and neither is answerable from the page today.

## 2. Briefings index

- **Promotion bar**: states the three-question bar a page has to clear to be a dossier —
  scope (≥3,000 words, actor/campaign not incident), evidence (≥12 primary or official
  sources), analysis (named judgements with confidence + ATT&CK). Thresholds are the
  proposal; they are set so the two existing dossiers pass and the court-record review
  correctly does not.
- **Companion nesting**: `companion:` already exists in the frontmatter and
  `build_site.py` ignores it. Render the child inside the parent card (indented, ↳,
  "evidence review" label) instead of as a peer card, and drop `kind: evidence review`
  from the top-level shelf filter.

Both are confined to `build_briefings()` / the index builder and `templates/briefing.css`.

## Known mockup placeholders

Field 5 (first observed) and the durable-link line in field 8 are invented for the mock;
everything else on the record card is read from the live `shinyhunters.md` and its rendered
HTML (23 ledger entries, 88 sources, 16,400 words).
