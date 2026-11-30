import json, os, re, math, glob, itertools, collections, difflib

B = os.path.expanduser("~/.hermes/attck-pins/enterprise-attack.json")
W = os.path.expanduser("~/Library/Mobile Documents/iCloud~md~obsidian/Documents/Cyber Vault/Cyber/Wiki/entities")
OUT = os.path.expanduser("~/Desktop/Hermes/Cyber Site/mockups/actor-atlas/data.js")

objs = json.load(open(B, encoding="utf-8"))["objects"]
by = {o["id"]: o for o in objs if "id" in o}
def ext(o):
    return next((r["external_id"] for r in o.get("external_references", []) if r.get("source_name") == "mitre-attack"), None)

G = {}
for o in objs:
    if o.get("type") == "intrusion-set" and not o.get("revoked"):
        G[o["id"]] = {"gid": ext(o), "name": o.get("name"), "aliases": o.get("aliases", []),
                      "desc": o.get("description", ""), "tech": {}, "mal": set(),
                      "created": o.get("created", "")[:7]}
for o in objs:
    if o.get("type") == "relationship" and o.get("relationship_type") == "uses" and o.get("source_ref") in G:
        t = by.get(o.get("target_ref"), {}); e = ext(t)
        if t.get("type") == "attack-pattern" and e:
            tac = ""
            kc = t.get("kill_chain_phases") or []
            if kc: tac = kc[0].get("phase_name", "")
            G[o["source_ref"]]["tech"][e] = (t.get("name"), tac)
        elif t.get("type") in ("malware", "tool"):
            G[o["source_ref"]]["mal"].add(t.get("name"))

N = len(G)
df = collections.Counter()
for g in G.values():
    for t in g["tech"]: df[t] += 1
idf = {t: math.log(N / d) for t, d in df.items()}
tool_df = collections.Counter()
for g in G.values():
    for m in g["mal"]: tool_df[m] += 1
RARE_TOOL_DF, RARE_TECH_DF = 6, 8

def sponsor_of(desc, cls):
    d = desc[:600]
    if cls == "ecrime" and not re.search(r"state-sponsored|state-backed|state linked", d): return "Criminal"
    if re.search(r"DPRK|Democratic People's Republic of Korea|North Korea", d): return "North Korea"
    if re.search(r"\bPRC\b|People's Republic of China|China-nexus|China-based|China-linked|out of China|\bChina\b|Chinese", d): return "China"
    if re.search(r"Iran|IRGC", d): return "Iran"
    if re.search(r"Russian|Russia-based|Russia-nexus|originating in Russia|\bGRU\b|\bFSB\b|\bSVR\b", d): return "Russia"
    if re.search(r"Türkiye|Turkey|Pakistani|Pakistan-based|Syria|Lebanon|Hezbollah|Vietnam|India|Israel", d): return "Other state"
    if cls == "ecrime" or re.search(r"cyber ?criminal|financially motivated|ransomware", d, re.I): return "Criminal"
    return "Unattributed"

# ---------- wiki entities ----------
ents = {}
for f in sorted(glob.glob(os.path.join(W, "*.md"))):
    t = open(f, encoding="utf-8").read()
    fm = t.split("---")[1] if t.startswith("---") else ""
    d = {}
    for line in fm.splitlines():
        if ":" in line:
            k, v = line.split(":", 1); d[k.strip()] = v.strip()
    ents[os.path.basename(f)[:-3]] = {"title": d.get("title", "").split("—")[0].strip(),
                                      "gid": d.get("attack_id", "").strip('"'), "cls": d.get("actor_class", ""),
                                      "band": d.get("attribution_band", ""),
                                      "tags": re.findall(r"[a-z0-9-]+", d.get("tags", ""))}

alias = collections.defaultdict(list)
for g in G.values():
    for a in set(g["aliases"]) | {g["name"]}: alias[a.lower().strip()].append(g)
gid2 = {g["gid"]: g for g in G.values()}

resolved, unresolved = {}, []
for slug, e in ents.items():
    g = gid2.get(e["gid"]) if e["gid"] else None
    if not g:
        c = alias.get(e["title"].lower().strip(), [])
        g = c[0] if len(c) == 1 else None
    if g: resolved[slug] = (e, g)
    else: unresolved.append((slug, e))
ACTOR_TAGS = {"apt-group", "cybercrime-group", "ransomware-group", "hacktivist", "nation-state"}
unresolved = [(s, e) for s, e in unresolved if set(e["tags"]) & ACTOR_TAGS]

# ---------- corpus links ----------
meta = open(os.path.expanduser("~/Desktop/Hermes/Cyber Site/docs/wiki/wiki-meta.js"), encoding="utf-8").read()
D = json.loads(meta[meta.index("{"):meta.rindex("}") + 1])
ent_slugs = {p["slug"] for p in D["items"] if p["k"] == "entity"}
incidents = []
for p in D["items"]:
    if p["k"] != "incident": continue
    linked = sorted({o for o in p["out"] if o in ent_slugs})
    if linked:
        incidents.append({"slug": p["slug"], "title": p["title"], "date": p.get("created", ""),
                          "url": f"https://cyber.peterjaycox.com/wiki/incidents/{p['slug']}.html",
                          "actors": linked})

nodes = []
for slug, (e, g) in sorted(resolved.items()):
    inc = [{"t": i["title"], "u": i["url"], "d": i["date"]} for i in incidents if slug in i["actors"]]
    nodes.append({"id": slug, "label": g["name"], "gid": g["gid"], "cls": e["cls"] or "unknown",
                  "band": e["band"] or "unknown", "sponsor": sponsor_of(g["desc"], e["cls"]),
                  "tech": sorted(g["tech"], key=lambda t: (df[t], t)),
                  "mal": sorted(g["mal"]), "aliases": [a for a in g["aliases"] if a.lower() != g["name"].lower()][:8],
                  "created": g["created"], "inc": inc,
                  "url": f"https://cyber.peterjaycox.com/wiki/entities/{slug}.html", "resolved": True})
for slug, e in sorted(unresolved):
    nodes.append({"id": slug, "label": e["title"], "gid": "", "cls": e["cls"] or "unknown",
                  "band": e["band"] or "unknown", "sponsor": "Unattributed", "tech": [], "mal": [],
                  "aliases": [], "created": "", "inc": [],
                  "url": f"https://cyber.peterjaycox.com/wiki/entities/{slug}.html", "resolved": False})

# ---------- edges ----------
def sim(a, b):
    A, Bb = set(a["tech"]), set(b["tech"])
    inter = sum(idf[t] for t in A & Bb); union = sum(idf[t] for t in A | Bb)
    return (inter / union if union else 0.0), (A & Bb)

R = list(resolved)
cand = {}
for x, y in itertools.combinations(R, 2):
    ga, gb = resolved[x][1], resolved[y][1]
    s, shared = sim(ga, gb)
    rare_t = [t for t in shared if df[t] <= RARE_TECH_DF]
    rare_m = [t for t in sorted(ga["mal"] & gb["mal"]) if tool_df[t] <= RARE_TOOL_DF]
    if s <= 0 and not rare_m: continue
    cand[(x, y)] = {"s": round(s, 4), "sh": sorted(shared, key=lambda t: (df[t], t)),
                    "tools": sorted(ga["mal"] & gb["mal"]), "rare": rare_m, "rt": rare_t}

FLOOR, K = 0.07, 3
keep, by_node = set(), collections.defaultdict(list)
for (x, y), c in cand.items():
    strength = c["s"] + 0.02 * len(c["rare"]) + 0.004 * len(c["rt"])
    by_node[x].append((strength, (x, y))); by_node[y].append((strength, (x, y)))
for n, lst in by_node.items():
    for strength, pair in sorted(lst, reverse=True)[:K]:
        if strength >= FLOOR or cand[pair]["rare"]: keep.add(pair)

cites = collections.defaultdict(list)
for i in incidents:
    a = [x for x in i["actors"] if x in resolved]
    if len(a) >= 2:
        for x, y in itertools.combinations(sorted(a), 2):
            pair = (x, y) if (x, y) in cand else (y, x)
            keep.add(pair); cites[pair].append({"t": i["title"], "u": i["url"], "d": i["date"]})

elist = []
for pair in sorted(keep):
    c = cand.get(pair, {"s": 0.0, "sh": [], "tools": [], "rare": [], "rt": []})
    doc = bool(cites.get(pair))
    elist.append({"id": "e%d" % len(elist), "s": pair[0], "t": pair[1], "w": c["s"], "doc": doc,
                  "sh": c["sh"], "tools": c["tools"], "rare": c["rare"], "rt": len(c["rt"]),
                  "cites": cites.get(pair, [])})

# ---------- merge proposals for unresolved actors ----------
def norm(s):
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower().replace("$", "s")).strip()

def propose(title, k=2):
    nt = norm(title)
    best = []
    for g in G.values():
        names = [g["name"]] + list(g["aliases"])
        sc = max(difflib.SequenceMatcher(None, nt, norm(n)).ratio() for n in names if n)
        # token containment bonus (e.g. "JungleBamboo (APT31 / Violet Typhoon)" vs "Violet Typhoon")
        for n in names:
            toks = [t for t in norm(n).split() if len(t) > 3]
            if toks and all(t in nt for t in toks): sc = max(sc, 0.92)
        if sc >= 0.55: best.append((round(sc, 3), g))
    best.sort(key=lambda x: -x[0])
    out = []
    for sc, g in best[:k]:
        gid = g["gid"]
        if not gid: continue
        # precompute the edges this merge would add
        links = []
        for other, (e2, g2) in resolved.items():
            A, Bb = set(g["tech"]), set(g2["tech"])
            if not A or not Bb: continue
            inter = sum(idf[t] for t in A & Bb); union = sum(idf[t] for t in A | Bb)
            if not union: continue
            s = inter / union
            if s >= 0.10:
                links.append({"to": other, "w": round(s, 3), "n": len(A & Bb)})
        links.sort(key=lambda x: -x["w"])
        out.append({"gid": gid, "name": g["name"], "score": sc, "techs": len(g["tech"]),
                    "links": links[:4]})
    return out

proposals = {}
for slug, e in unresolved:
    p = propose(e["title"])
    if p: proposals[slug] = p

# ---------- technique catalogue ----------
tech = {}
for o in objs:
    if o.get("type") == "attack-pattern":
        i = ext(o)
        if i: tech[i] = o.get("name")
used = set()
for e in elist: used |= set(e["sh"])
for n in nodes: used |= set(n["tech"])
catalogue = {t: [tech.get(t, t), df[t]] for t in sorted(used)}

TACTIC_LABEL = {"reconnaissance":"Reconnaissance","resource-development":"Resource development","initial-access":"Initial access",
  "execution":"Execution","persistence":"Persistence","privilege-escalation":"Privilege escalation","defense-evasion":"Defence evasion",
  "credential-access":"Credential access","discovery":"Discovery","lateral-movement":"Lateral movement","collection":"Collection",
  "command-and-control":"Command and control","exfiltration":"Exfiltration","impact":"Impact"}

# tactic per technique (first phase)
tac = {}
for o in objs:
    if o.get("type") == "attack-pattern":
        i = ext(o)
        if i:
            kc = o.get("kill_chain_phases") or []
            if kc: tac[i] = kc[0].get("phase_name", "")

data = {
  "meta": {"built": "2026-11-30", "pin": "enterprise-attack 2026-11-30", "groups": N,
           "resolved": len(resolved), "unresolved": len(unresolved), "edges": len(elist),
           "documented": sum(1 for e in elist if e["doc"]),
           "incidents": sum(1 for p in D["items"] if p["k"] == "incident"),
           "rareTechDf": RARE_TECH_DF, "rareToolDf": RARE_TOOL_DF, "floor": FLOOR, "k": K},
  "tactics": TACTIC_LABEL,
  "tech": catalogue, "ta": {k: tac.get(k, "") for k in catalogue},
  "nodes": nodes, "edges": elist, "proposals": proposals,
  "groups": {g["gid"]: [g["name"], sorted(g["tech"])] for g in G.values() if g["gid"]},
}
open(OUT, "w", encoding="utf-8").write("window.ATLAS=" + json.dumps(data, separators=(",", ":")) + ";")
print(f"wrote {OUT} {os.path.getsize(OUT)/1024:.0f} KB")
print(data["meta"])
print("catalogue", len(catalogue), "| proposals", len(proposals))
for k, v in list(proposals.items())[:6]:
    print("  ", k, "->", [(p["gid"], p["name"], p["score"]) for p in v])
print("unresolved:", [n["label"] for n in nodes if not n["resolved"]])
