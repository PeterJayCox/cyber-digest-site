# Actor Atlas — mockup

An interactive threat-actor relationship map for the Cyber site. Nothing here is published; this is a
local product mockup built to be judged, not shipped.

Open `index.html` directly in a browser (no server, no build step, no network).

## What it contains

| File | Purpose |
|---|---|
| `index.html` | Shell: header, filter rail, stage, detail drawer, method sheet |
| `atlas.css` | Dark theme matching the Cyber site palette |
| `app.js` | All logic — map, filters, table, compare, merge register, export |
| `data.js` | Generated graph data (`window.ATLAS`) — do not hand-edit |
| `build-data.py` | Regenerates `data.js` from the wiki + ATT&amp;CK pin |
| `vendor/` | Cytoscape.js 3.35, fCoSE, cose-base, layout-base (MIT) |

## Regenerating the data

```
~/.hermes/bin/python3 build-data.py
```

Sources, both local:

- `~/Library/Mobile Documents/iCloud~md~obsidian/Documents/Cyber Vault/Cyber/Wiki/entities/*.md` — frontmatter (`title`, `attack_id`, `actor_class`, `attribution_band`, `tags`)
- `~/.hermes/attck-pins/enterprise-attack.json` — pinned ATT&amp;CK Enterprise bundle
- `~/Desktop/Hermes/Cyber Site/docs/wiki/wiki-meta.js` — built wiki metadata, used for incident co-occurrence

## The method, in one paragraph

Actors are resolved to ATT&amp;CK groups by `attack_id`, then by exact alias, after dropping revoked groups
(which resolves nine of eleven alias collisions). Edge weight is IDF-weighted Jaccard over technique IDs, so a
technique used by 90 groups contributes almost nothing. Each edge keeps a rarity count — how many shared
techniques are used by eight or fewer groups — and edges with none are drawn faint and flagged as weak signal.
Every pair is trimmed to each actor's three strongest neighbours, with a floor of 0.07.

## Features

- **Map** — hover isolates a neighbourhood, click for detail, filtered by sponsor / class / similarity / documented-only
- **Actors** — sortable register with techniques, relationships, distinctive ties and corpus hits; exports to CSV
- **Compare** — any two actors: weighted similarity, shared techniques rarest-first, and what is unique to each
- **Merge** — the 20 actor-tagged pages with no ATT&amp;CK entry, with low-confidence string suggestions, manual search across 187 groups, duplicate-mapping guards and an undo
- **Method** — the calculation and its limitations, stated in the product rather than a README
- **Export** — map PNG at 2×, CSV, JSON of the current view, permalink

Analyst notes and merge decisions persist in `localStorage` only. Nothing is sent anywhere.

## Known limitations

- Sponsor colour is derived by keyword from ATT&amp;CK description text. It has been wrong (Kimsuky and Silence, both initially wrong) and needs review.
- Only one edge is *documented* — four of 1,156 incident pages cite two actors. The rest are computed similarity.
- No time dimension: neither source carries relationship dates, so a stale relationship looks identical to a fresh one.
- Twenty actors cannot join the graph until someone decides what they are.
- Merged mappings are computed client-side from the shipped group index; they are a mockup of the workflow, not a validated merge.
