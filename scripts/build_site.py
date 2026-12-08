#!/usr/bin/env python3
"""Cyber Site generator — builds a static GitHub Pages site from the Obsidian
Cyber workspace (daily/monthly digests, story SQLite DB, wiki pages).

Output: <repo>/docs/  (GitHub Pages publishes from the /docs folder of main)
"""
import argparse, base64, calendar, email.utils, glob, hashlib, html, json, math, os, re, shutil, sqlite3, sys, time
from datetime import datetime, date, timedelta, timezone

VAULT = os.path.expanduser("~/Library/Mobile Documents/iCloud~md~obsidian/Documents/Cyber Vault/Cyber")
ROOT  = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # <repo>/
DOCS  = os.path.join(ROOT, "docs")
DB    = os.path.join(VAULT, "Cyber Digest", "cyber-digest.db")

NASSP = os.path.expanduser("~/Desktop/Hermes/Cyber Digest/scripts")

SITE_BASE = "https://cyber.peterjaycox.com"
# Site-wide fallback description. Pages that need their own (dossiers, editions)
# pass it through head(og={"description": ...}).
SITE_DESC = ("Curated sector-by-sector roundup of global cybersecurity developments "
             "with source-reliability indexing, AU/NZ context, and searchable "
             "knowledge base.")

def xml_esc(s):
    """Escape a string for XML text/attributes (fuller than html.escape: also \n)."""
    return html.escape(str(s), quote=True).replace("\n", "&#10;").replace("\r", "&#13;")

def _rfc822(datestr):
    """ISO date -> RFC-822 pubDate ('13 Aug 2026 00:00:00 GMT').

    Uses calendar.timegm (UTC) so the GMT calendar date always equals the
    digest date — time.mktime would convert local midnight to GMT and could
    shift the date by a day on +timezone machines.
    """
    d = datetime.strptime(datestr, "%Y-%m-%d")
    return email.utils.formatdate(calendar.timegm(d.utctimetuple()), usegmt=True)

SECTOR_EMOJI = {
 "Financial Services":"💰","Legal Services":"⚖️","Regulatory & Legal":"⚖️","Defence":"🛰️","Healthcare":"🏥",
 "Education":"🎓","Government":"🏛️","Government & Policy":"🏛️","Energy & Utilities":"⚡","Construction & Property":"🏗️",
 "Retail & Entertainment & Sport":"🛍️","Global (Macro)":"🌐","Transport":"🚚",
 "Technology & AI Governance":"🤖","IT / Technology":"💻","IT":"💻",
 "Legal & Regulatory":"⚖️","General / Cross-Sector":"🌐",
 "Manufacturing & Critical Infrastructure":"🏭","Media & Entertainment":"🎬",
 "Geopolitical & State-Sponsored":"🌐","Cybercrime & Ransomware":"🦠",
 "Transportation & Logistics":"🚚","Government, Policy & Infrastructure Security":"🏛️",
 "Cybercrime & Website Security":"🦠",
}
# raster sector icon filename (in assets/img/icons/) per sector name; falls back to a globe
SECTOR_ICON = {
 "Financial Services":"financial","Legal Services":"legal","Regulatory & Legal":"legal","Defence":"defence","Healthcare":"healthcare",
 "Education":"education","Government":"government","Government & Policy":"government",
 "Government, Policy & Infrastructure Security":"government","Energy & Utilities":"energy",
 "Construction & Property":"general","Retail & Entertainment & Sport":"general","Global (Macro)":"general",
 "Transport":"general","Technology & AI Governance":"general","IT / Technology":"it","IT":"it",
 "Legal & Regulatory":"legal","General / Cross-Sector":"general",
 "Manufacturing & Critical Infrastructure":"manufacturing","Media & Entertainment":"media",
 "Geopolitical & State-Sponsored":"general","Cybercrime & Ransomware":"general",
 "Transportation & Logistics":"general","Cybercrime & Website Security":"general",
}
def _sector_icon_img(name, root=""):
    f = SECTOR_ICON.get(name, "general")
    return f'<img class="sicon" src="{root}assets/img/icons/sector-{f}.png" alt="" loading="lazy">'
# colour tag per sector for badges
SECTOR_TAG = {
 "Financial Services":"cyan","Legal Services":"purple","Regulatory & Legal":"purple","Defence":"blue","Healthcare":"red",
 "Education":"amber","Government":"blue","Government & Policy":"blue","Energy & Utilities":"amber","Construction & Property":"amber",
 "Retail & Entertainment & Sport":"red","Global (Macro)":"purple","Transport":"green","Technology & AI Governance":"cyan",
 "IT / Technology":"vuln","Legal & Regulatory":"purple","General / Cross-Sector":"blue",
 "Manufacturing & Critical Infrastructure":"amber","Media & Entertainment":"red",
 "Geopolitical & State-Sponsored":"vuln","Cybercrime & Ransomware":"red",
}
THREAT_TAG = {
 "Zero-day / Vuln":"vuln","Breach / Data Leak":"red","Ransomware":"red","Regulatory / Policy":"amber",
 "AI Security":"purple","Malware":"purple","Other":"blue","APT / Nation-State":"vuln",
 "Phishing / BEC":"amber","Supply Chain":"purple","OT / ICS":"green","Fraud / Cybercrime":"amber",
}
TIER_LABEL = {1:"Very High",2:"High",3:"Moderate",4:"Low"}
TIER_LBL = TIER_LABEL
CHG_CLS = {"Regulatory":"blue","Technology":"cyan","Thematic":"purple"}
# Threat-rating Layer-1 badge colours (severity / urgency / confidence)
SEV_CLS = {"Low": "green", "Guarded": "amber", "Elevated": "vuln", "Severe": "red", "Critical": "red"}
URG_CLS = {"Observed": "red", "Probable": "vuln", "Possible": "amber", "Not yet observed": "blue"}
CONF_CLS = {"Verified": "green", "Reported": "cyan", "Unverified": "amber"}

def _reports_load():
    """Scan VAULT/Cyber Digest/Reports/*.json -> list of report dicts (newest first)."""
    rdir = os.path.join(VAULT, "Cyber Digest", "Reports")
    reports = []
    if not os.path.isdir(rdir):
        return reports
    for fn in sorted(os.listdir(rdir)):
        if not fn.endswith(".json"): continue
        try:
            d = json.load(open(os.path.join(rdir, fn), encoding="utf-8"))
        except Exception:
            continue
        d["_slug"] = fn[:-5]
        d["_file"] = fn
        reports.append(d)
    reports.sort(key=lambda r: r.get("_file", ""), reverse=True)
    return reports

# ---------------- Monthly markdown parser ----------------
MONTHLY_SRC = None  # set at runtime

# Signal Field briefs replace the legacy long-form monthly from this month on.
# Earlier editions stay byte-identical (no retrofit), so this gate matters.
BRIEF_FROM = os.environ.get("BRIEF_FROM", "2026-11")


def _parse_brief_md(path, m):
    """Metadata for Brief-<month>.md (Signal Field format).

    The brief's front matter is authoritative for story_count — the legacy
    regex at parse_monthly_md counted `**N. ` list items and would report a
    five-section brief as "5 stories".
    """
    info = {
        "story_count": 0, "is_partial": False, "date_range": m, "blurb": "",
        "digest_days": 0, "raw_stories": 0, "top3_sectors": [],
        "source_div_pct": 0, "top3_threats": [], "anz_direct": 0,
        "fact_confirmed": 0, "fact_unverifiable": 0, "fact_contradicted": 0,
        "story_of_month": "", "spotlight_title": "", "sector_count": 0,
        "source_count": 0, "tier1_count": 0, "tier2_count": 0,
    }
    try:
        body = open(path, encoding="utf-8").read()
    except OSError:
        return info
    meta = {}
    if body.startswith("---"):
        end = body.find("\n---", 3)
        if end != -1:
            for line in body[3:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()

    def as_int(key):
        try:
            return int(meta.get(key, "").strip())
        except (TypeError, ValueError):
            return 0

    info["story_count"] = as_int("story_count")
    info["digest_days"] = as_int("digest_days")
    info["raw_stories"] = as_int("raw_stories")
    info["blurb"] = meta.get("blurb", "").strip() or meta.get("headline", "")
    info["is_partial"] = meta.get("partial", "").lower() == "true"
    if info["digest_days"]:
        try:
            dt = datetime.strptime(m, "%Y-%m")
            info["date_range"] = f"1–{info['digest_days']} {dt.strftime('%b')}"
        except ValueError:
            pass

    # The brief's front matter carries no sector/threat/source cut, so a brief
    # month rendered a card with no badges, no source count and no AU/NZ figure
    # beside legacy cards that have all of them. Derive them from the DB.
    try:
        import sqlite3
        con = sqlite3.connect(os.path.join(VAULT, "Cyber Digest", "cyber-digest.db"))
        try:
            info["top3_sectors"] = [
                (r[0], r[1]) for r in con.execute(
                    "select sector, count(*) c from stories "
                    "where substr(digest_date,1,7)=? group by sector order by c desc limit 3",
                    (m,),
                ).fetchall()
            ]
            info["top3_threats"] = [
                (r[0], r[1]) for r in con.execute(
                    "select threat_type, count(*) c from stories "
                    "where substr(digest_date,1,7)=? group by threat_type order by c desc limit 3",
                    (m,),
                ).fetchall()
            ]
            info["source_count"] = con.execute(
                "select count(distinct source_name) from stories "
                "where substr(digest_date,1,7)=?", (m,)
            ).fetchone()[0]
            info["sector_count"] = con.execute(
                "select count(distinct sector) from stories "
                "where substr(digest_date,1,7)=?", (m,)
            ).fetchone()[0]
            info["anz_direct"] = con.execute(
                "select count(*) from stories where substr(digest_date,1,7)=? "
                "and anz_relevance>=4", (m,)
            ).fetchone()[0]
            info["tier1_count"] = con.execute(
                "select count(*) from stories where substr(digest_date,1,7)=? "
                "and reliability_tier=1", (m,)
            ).fetchone()[0]
        finally:
            con.close()
    except Exception:
        pass
    return info


def parse_monthly_md(m):
    """Extract rich metadata from a monthly markdown file.
    Returns dict with: story_count, is_partial, date_range, blurb,
    digest_days, raw_stories, top3_sectors, source_div_pct,
    top3_threats, anz_direct, fact_confirmed, fact_unverifiable,
    fact_contradicted, story_of_month, spotlight_title, sector_count,
    source_count, tier1_count, tier2_count.
    """
    global MONTHLY_SRC
    if MONTHLY_SRC is None:
        MONTHLY_SRC = os.path.join(VAULT, "Cyber Digest", "Monthly")
    mdpath = os.path.join(MONTHLY_SRC, f"Cyber-Digest-Monthly-{m}.md")
    briefpath = os.path.join(MONTHLY_SRC, f"Brief-{m}.md")
    if m >= BRIEF_FROM and os.path.exists(briefpath):
        return _parse_brief_md(briefpath, m)
    info = {
        "story_count": 0, "is_partial": False, "date_range": m, "blurb": "",
        "digest_days": 0, "raw_stories": 0, "top3_sectors": [],
        "source_div_pct": 0, "top3_threats": [], "anz_direct": 0,
        "fact_confirmed": 0, "fact_unverifiable": 0, "fact_contradicted": 0,
        "story_of_month": "", "spotlight_title": "", "sector_count": 0,
        "source_count": 0, "tier1_count": 0, "tier2_count": 0,
    }
    if not os.path.exists(mdpath):
        return info
    body = open(mdpath, encoding="utf-8").read()

    # Basic fields
    info["is_partial"] = "Partial-month" in body
    info["story_count"] = len(re.findall(r"^\*\*\d+\.\s+", body, re.M))
    # That list-item count is only a fallback: every edition carries an explicit
    # deduplicated total, and the two disagree badly (Sep 2026: 75 vs 371), which
    # was publishing the wrong number on the monthly index card.
    m_total = re.search(r"\*\*Total stories[^*]*\*\*\s*\*\*([\d,]+)\*\*", body)
    if m_total:
        info["story_count"] = int(m_total.group(1).replace(",", ""))

    # Date range — prefer the explicit "Digest days covered: N (day, list, Month)" entry
    # so the card shows the true first-to-last coverage (e.g. "1–16 Aug") rather than an
    # arbitrary "N–M Month" token that may appear earlier in the body (e.g. "8–16 August").
    btn_dd = re.search(r"\*\*Digest days(?: covered)?:\*\*\s*\d+\s*\(([^)]+)\)", body)
    if btn_dd:
        inner = btn_dd.group(1)
        days_in = [int(x) for x in re.findall(r"\d+", inner)]
        mn = re.search(r"(August|July|June|May|April|March|January|February|September|October|November|December)", inner, re.I)
        mname = mn.group(1)[:3] if mn else m[5:]
        if len(days_in) >= 2:
            info["date_range"] = f"{min(days_in)}–{max(days_in)} {mname}"
        elif days_in:
            info["date_range"] = f"{days_in[0]} {mname}"
    else:
        dm = re.search(r"(\d+)\s*(?:–|to)\s*(\d+)\s+(August|July|June|May|April|March|January|February|September|October|November|December)", body, re.I)
        if dm:
            info["date_range"] = f"{dm.group(1)}–{dm.group(2)} {dm.group(3)[:3]}"
        else:
            date_nums = re.findall(r"\b(\d{1,2})\s+(?:August|July|June|May|April|March|January|February|September|October|November|December)\b", body, re.I)
            if date_nums:
                mn = re.search(r"(August|July|June|May|April|March|January|February|September|October|November|December)", body, re.I)
                mn = mn.group(1)[:3] if mn else m[5:]
                info["date_range"] = f"{date_nums[0]}–{date_nums[-1]} {mn}"

    # Exec summary blurb
    # Support ### Lead-in headers directly after Executive Summary (e.g. August 2026 format)
    es_match = re.search(r"Executive Summary\s*\n+(?:###[^\n]+\n+)?([^#\n][^#]+?)(?:\.(?:\s|$))", body, re.I | re.DOTALL)
    if es_match:
        raw = es_match.group(1).strip().replace("\n", " ")
        # Strip markdown emphasis/bold markers (**, *, __) so the card summary renders clean
        raw = re.sub(r"\*\*|\*|__", "", raw)
        raw = re.sub(r"\s+", " ", raw).strip()
        info["blurb"] = (raw[:120].rsplit(" ", 1)[0] + "...") if len(raw) > 120 else raw

    # Story of the Month
    som = re.search(r"## 🏆 Story of the Month\s*\n+###\s+(.+)", body)
    if som:
        info["story_of_month"] = som.group(1).strip()

    # Spotlight title
    sp = re.search(r"## 🔦 Spotlight\s*\n+###\s+(.+)", body)
    if sp:
        info["spotlight_title"] = sp.group(1).strip()

    # --- "By the Numbers" section ---
    btn = re.search(r"## 📊 By the Numbers\s*\n(.*?)(?=\n##\s|\Z)", body, re.DOTALL)
    if btn:
        btn_text = btn.group(1)
        # Digest days (handles "Digest days:" and "Digest days covered:")
        dd = re.search(r"\*\*Digest days(?:\scovered)?:\*\*\s*(\d+)", btn_text)
        if dd: info["digest_days"] = int(dd.group(1))
        # Raw stories (may be absent in partial-month editions)
        rs = re.search(r"\*\*Raw stories ingested:\*\*\s*(\d+)", btn_text)
        if rs: info["raw_stories"] = int(rs.group(1))
        # Top sectors — handle both "(count)" and "name N · name N" formats
        ts = re.search(r"\*\*Stories per sector.*?\):\*\*\s*(.+)", btn_text)
        if ts:
            txt = ts.group(1)
            parts = re.findall(r"([^,(·\n]+?)\s*\((\d+)\)", txt)  # "Name (99)" format
            if not parts:
                parts = re.findall(r"([^\d·\n]+?)\s*(\d+)\s*[·|]", txt + "·")  # "Name 99 ·" format
            for name, count in parts[:3]:
                info["top3_sectors"].append((name.strip(), int(count)))
        # Source diversity % — handle "37.3% ⚠️" and "37.3% — above"
        sd = re.search(r"(\d+\.?\d*)%\s*[—–]?\s*(?:above|warning|flag|⚠️|⬆)", btn_text)
        if sd:
            info["source_div_pct"] = float(sd.group(1))
        # Top threats — handle both formats
        tt = re.search(r"\*\*Threat type distribution.*?\):\*\*\s*(.+)", btn_text)
        if tt:
            txt = tt.group(1)
            parts = re.findall(r"([^,(·\n]+?)\s*\((\d+)\)", txt)
            if not parts:
                parts = re.findall(r"([^\d·\n]+?)\s*(\d+)\s*[·|]", txt + "·")
            for name, count in parts[:3]:
                info["top3_threats"].append((name.strip(), int(count)))
        # ANZ direct — handle "Direct AU/NZ impact (18)" and "ANZ-5 (Direct) N"
        anz = re.search(r"(?:Direct AU/NZ impact|ANZ-5\s*\(Direct\))\s*\(?(\d+)\)?", btn_text)
        if anz: info["anz_direct"] = int(anz.group(1))
        # Source count from source diversity line (handle both formats)
        src_line = re.search(r".*?\*\*(?:Stories per source[^:]*|Source diversity[^:]*?):\*\*\s*(.+)", btn_text)
        if src_line:
            src_text = src_line.group(1)
            # Count entries separated by · or ,
            sep = "·" if "·" in src_text else ","
            parts = [p.strip() for p in src_text.split(sep) if p.strip()]
            # Filter to entries that look like source names (start with letter, have a number)
            entries = [p for p in parts if re.match(r'[A-Za-z]', p) and re.search(r'\d', p)]
            if entries:
                info["source_count"] = len(entries)
        # Tier counts
        t1 = re.search(r"\*\*Tier breakdown.*?:\*\*\s*Tier 1\s*\((\d+)\)", btn_text)
        if t1: info["tier1_count"] = int(t1.group(1))
        t2 = re.search(r"\*\*Tier breakdown.*?:\*\*\s*Tier 2\s*\((\d+)\)", btn_text)
        if t2: info["tier2_count"] = int(t2.group(1))

    # --- Fact-Check section ---
    fc = re.search(r"## 🔍 Fact-Check Verification\s*\n(.*?)(?=\n##\s|\Z)", body, re.DOTALL)
    if fc:
        fc_text = fc.group(1)
        cf = re.search(r"✅ Confirmed\s*\|\s*(\d+)", fc_text)
        if cf: info["fact_confirmed"] = int(cf.group(1))
        uv = re.search(r"🟡 Unverifiable\s*\|\s*(\d+)", fc_text)
        if uv: info["fact_unverifiable"] = int(uv.group(1))
        cd = re.search(r"❌ Contradicted\s*\|\s*(\d+)", fc_text)
        if cd: info["fact_contradicted"] = int(cd.group(1))

    # --- Industry Breakdown sector count ---
    ib = re.search(r"## 📊 Industry Breakdown\s*\n(.*?)(?=\n##\s|\Z)", body, re.DOTALL)
    if ib:
        ib_text = ib.group(1)
        info["sector_count"] = len(re.findall(r'"([^"]+)"\s*:\s*\d+', ib_text))

    return info

def slugify(s):
    return re.sub(r"[^A-Za-z0-9]+","-",s).strip("-").lower()

def esc(s):
    return html.escape(str(s), quote=True)

# ---------------- Shared navigation (single source of truth) ----------------
# EVERY page's top nav — shared-chrome pages, the standalone daily/monthly
# editions and the CVE matrix — is rendered from NAV_ITEMS by nav_html().
# Grouped entries render twice from the SAME data:
#   * desktop (>=990px, the measured width the current 7-item row needs on one line):
#     a real <button aria-haspopup="true" aria-expanded> that click-toggles one
#     panel at a time, with Escape / outside-click / focusout / link-select
#     close paths (NAV_JS);
#   * mobile (<=989px): one native <details> menu with a nested <details> per
#     group — toggle, keyboard and screen-reader behaviour come free from the
#     browser, no JS involved. Multi-open by choice: `name` grouping on
#     <details> is not supported in Safari, so no exclusive-collapse is
#     attempted there (see the QA notes).
# The two presentations are CSS-gated to mutually exclusive breakpoints, so
# a link is never wired into two toggle models at once.
NAV_TOOLS_CHILDREN = [
    ("tools/cve-attack-matrix.html",
     "CVE × MITRE ATT&CK / D3FEND matrix",
     "🛰️",
     "Interactive explorer — pick a wiki CVE to see the ATT&CK techniques it uses and the D3FEND countermeasures."),
    ("tools/actor-atlas.html",
     "Actor Atlas",
     "🕸️",
     "33 threat actors resolved to MITRE ATT&CK groups, mapped by the tradecraft they share — every line states its evidence."),
    # Flashcards folded into Tools (user decision 2026-09-18) — the toolbar had
    # grown to seven top-level items; the app itself is unchanged at /flashcards.html.
    ("flashcards.html",
     "Flashcards",
     "🗂️",
     "Flashforge spaced-repetition decks built from the wiki — Cyber Concepts, Entities, Vulnerabilities and Incidents."),
    ("tools/drafts/index.html",
     "Drafts",
     "🧪",
     "Unreleased weekly briefings for board review — draft releases, password-gated, not indexed."),
]
_NAV_REPORTS_CACHE = None

def _nav_reports_children():
    """Reports dropdown entries: Daily, Monthly, then ONE "Sector reviews" entry
    that opens the reviews index — the individual review titles are no longer
    listed in the nav (user decision 2026-09-18, superseding the per-report
    list) because the dropdown had grown to seven entries with truncated
    titles. Every published review is still one click away from
    /reports/index.html, which the trigger itself also targets."""
    global _NAV_REPORTS_CACHE
    if _NAV_REPORTS_CACHE is not None:
        return _NAV_REPORTS_CACHE
    _NAV_REPORTS_CACHE = [
        # "Latest" is the redirect stub (/latest/), not a page of its own: it
        # resolves to whichever daily edition is newest. First in the group
        # because it is the entry most readers actually want, and it costs no
        # extra width at the top level — see the measured breakpoint note in
        # site.css (a 7th -> 8th top-level item would push the row past the
        # 990px mobile cutover and wrap).
        ("latest/", "Latest edition", "🆕", "Jump straight to the newest daily digest."),
        ("daily/", "Daily", "🗓️", "Daily digests, newest first, grouped by month."),
        ("monthly/index.html", "Monthly", "📅", "Monthly editions with sector and threat breakdowns."),
        ("reports/index.html", "Sector reviews", "📄",
         "Sector incident reviews and analysis editions — every published report."),
        # Full-length dossiers. Inside the Reports group because the top-level
        # row is already at seven items and an eighth wraps past the 990px
        # cutover (see the measured note in site.css).
        ("briefings/index.html", "Briefings", "🗂️",
         "Full-length threat-actor and campaign dossiers, with sourcing and judgements."),
    ]
    return _NAV_REPORTS_CACHE

NAV_ITEMS = [
    {"href": "index.html",          "label": "Home",       "icon": "🏠"},
    {"href": "stories.html",        "label": "Story DB",   "icon": "📚"},
    {"href": "globe.html",          "label": "Globe",      "icon": "🌍"},
    # Daily + Monthly live INSIDE this group (order: Daily, Monthly, All reports,
    # then the reviews). `prefixes` keeps the trigger lit for any page in those
    # sections, so a daily/monthly/report page still shows its parent active.
    {"group": "reports", "href": "reports/index.html", "label": "Reports", "icon": "📑",
     "children": _nav_reports_children,
     "prefixes": ("daily/", "monthly/", "reports/", "latest/", "briefings/")},
    {"href": "wiki/index.html",     "label": "Wiki",       "icon": "🧠"},
    # Flashcards is a child of Tools, not a top-level item (user decision
    # 2026-09-18) — its URL is unchanged; `prefixes` keeps the trigger lit on it.
    {"group": "tools",   "href": "tools/cve-attack-matrix.html", "label": "Tools", "icon": "🧰",
     "children": lambda: NAV_TOOLS_CHILDREN,
     "prefixes": ("tools/", "flashcards.html")},
    # The way back up to the hub (peterjaycox.com), matching the AI daily's nav.
    # Absolute href: off-site, so _nav_link leaves it alone. Adding this seventh
    # item moves the single-row breakpoint — see the measured note in site.css.
    {"href": "https://peterjaycox.com", "label": "Hub", "icon": "🏡"},
]

# Dropdown behaviour for the desktop presentation (see @web-desinger's a11y
# spec): single-open accordion, Escape returns focus to the trigger, close on
# outside click / focusout of trigger+panel / link selection. Focus never
# toggles a panel, so Tab and Shift+Tab pass through without surprises.
# Kept as a plain (non-f) string so its braces are never parsed. `cd-nav-shared`
# marks a page as already carrying the shared nav (idempotence guard).
NAV_JS = """<script id="cd-nav-shared-js">
(function(){
  var groups=[].slice.call(document.querySelectorAll('.navgrp'));
  if(!groups.length) return;
  function panel(g){return g.querySelector('.navmenu');}
  function trig(g){return g.querySelector('.navdrop');}
  function close(g){var p=panel(g); if(!p||p.hidden) return; p.hidden=true;
    var t=trig(g); if(t) t.setAttribute('aria-expanded','false'); g.classList.remove('open');}
  function open(g){var p=panel(g); if(!p||!p.hidden) return;
    groups.forEach(function(o){if(o!==g) close(o);});
    p.hidden=false; var t=trig(g); if(t) t.setAttribute('aria-expanded','true'); g.classList.add('open');}
  groups.forEach(function(g){
    var t=trig(g), p=panel(g); if(!t||!p) return;
    t.addEventListener('click',function(e){e.preventDefault(); e.stopPropagation();
      if(p.hidden){open(g);} else {close(g);}});
    t.addEventListener('keydown',function(e){
      if(e.key==='ArrowDown'){e.preventDefault(); open(g); var a=p.querySelector('a'); if(a) a.focus();}});
    p.addEventListener('click',function(e){ if(e.target.closest('a')) close(g); });
    g.addEventListener('keydown',function(e){
      if(e.key==='Escape'&&!p.hidden){e.stopPropagation(); close(g); t.focus();}});
    g.addEventListener('focusout',function(e){ if(!g.contains(e.relatedTarget)) close(g);});
  });
  document.addEventListener('click',function(e){
    groups.forEach(function(g){ if(!g.contains(e.target)) close(g); });});
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape') groups.forEach(close);});
})();
</script>"""


def _nav_css_block(absolute_assets=False):
    """The shared nav CSS, extracted from assets/site.css between the
    NAV-SHARED-CSS markers so it has exactly ONE definition. Pages that ship
    their own <style> (daily/monthly editions, the CVE matrix) can't resolve
    site.css's relative `img/…` refs — pass absolute_assets=True to rewrite
    them against SITE_BASE for those pages."""
    css = _NAV_CSS_CACHE[0]
    if css is None:
        try:
            src = open(os.path.join(ROOT, "assets", "site.css"), encoding="utf-8").read()
        except OSError:
            src = ""
        m = re.search(r"/\* ==NAV-SHARED-CSS-BEGIN==.*?\*/(.*?)/\* ==NAV-SHARED-CSS-END== \*/", src, re.S)
        if not m:
            print("⚠️  nav: NAV-SHARED-CSS markers not found in assets/site.css")
            css = ""
        else:
            css = m.group(1).strip()
        _NAV_CSS_CACHE[0] = css
    if absolute_assets:
        css = css.replace("url('img/", f"url('{SITE_BASE}/assets/img/")
    return css


_NAV_CSS_CACHE = [None]


def _nav_link(href, label, icon, active, base):
    # An absolute href is an off-site link (the hub); everything else is a path
    # inside this site and gets the site base prefixed.
    url = href if href.startswith(("http://", "https://")) else f"{base}/{href}"
    cls = ' class="active"' if href == active else ""
    return f'<a href="{url}"{cls}><span class="t">{icon} {esc(label)}</span></a>'


def _nav_child_links(kids, active, base):
    """<li><a>…</a></li> items for one nav group (shared by the desktop panel
    and the mobile <details> list, so label/order can never drift)."""
    out = []
    for href, label, icon, _desc in kids:
        cls = ' class="active"' if href == active else ""
        out.append(f'<li><a href="{base}/{href}"{cls}><span class="t">{icon} {esc(label)}</span></a></li>')
    return "".join(out)


def nav_html(active="", root=""):
    """Top nav markup for every page (see NAV_ITEMS)."""
    base = SITE_BASE
    desktop, mobile = [], []
    for it in NAV_ITEMS:
        if "children" not in it:
            desktop.append(_nav_link(it["href"], it["label"], it["icon"], active, base))
            mobile.append(f'<li>{_nav_link(it["href"], it["label"], it["icon"], active, base)}</li>')
            continue
        kids = it["children"]()
        gid = f"cdnav-{it['group']}"
        gact = (active == it["href"] or any(k[0] == active for k in kids)
                or any(active.startswith(p) for p in it.get("prefixes", ())))
        links = _nav_child_links(kids, active, base)
        desktop.append(
            f'<div class="navgrp{" active" if gact else ""}">'
            f'<button type="button" class="navdrop" aria-haspopup="true" aria-expanded="false" aria-controls="{gid}">'
            f'<span class="t">{it["icon"]} {esc(it["label"])}</span>'
            f'<span class="caret" aria-hidden="true">▾</span></button>'
            f'<ul class="navmenu" id="{gid}" hidden>{links}</ul></div>'
        )
        mobile.append(
            f'<li><details class="navmob-grp"><summary class="{"active" if gact else ""}">'
            f'<span class="t">{it["icon"]} {esc(it["label"])}</span></summary>'
            f'<ul>{links}</ul></details></li>'
        )
    mobile_menu = (
        '<details class="navmob"><summary aria-label="Open site menu">'
        '<span aria-hidden="true">☰</span><span class="t">Menu</span></summary>'
        '<div class="navmob-panel"><ul class="navmob-list">' + "".join(mobile) + "</ul></div></details>"
    )
    # No-JS visitors would get an inert desktop dropdown; fall back to the
    # native <details> menu at every width.
    noscript = ('<noscript><style>.navgrp{display:none!important}'
                '.navmob{display:block!important}</style></noscript>')
    return (f'<nav class="topnav"><div class="inner">'
            f'<a class="brand" href="{base}/index.html"><span class="brand-logo" aria-hidden="true"></span> Cyber&nbsp;Digest<small>public site</small></a>'
            f'<div class="navlinks">{"".join(desktop)}</div>'
            f'{noscript}{mobile_menu}'
            f'{THEME_TOGGLE}</div></nav>')

SHARE_CSS = "assets/site.css"

def _css_version():
    """Stable cache-buster for the shared stylesheet: a content hash.

    This used to be `datetime.now()` to the minute, so every page carried a fresh
    `?v=` on every build. The result was ~975 files changed per deploy with zero
    content difference, which made each release diff unreviewable. A content hash
    changes only when site.css actually changes.
    """
    try:
        with open(os.path.join(ROOT, SHARE_CSS), "rb") as fh:
            return hashlib.sha1(fh.read()).hexdigest()[:10]
    except OSError:
        return "0"

CSS_VER = _css_version()


def _asset_version(relpath):
    """Cache-buster for a repo asset, by content hash (see _css_version)."""
    try:
        with open(os.path.join(ROOT, relpath), "rb") as fh:
            return hashlib.sha1(fh.read()).hexdigest()[:10]
    except OSError:
        return "0"

# Page-specific CSS blocks, keyed by name. Generators register a block here and
# write_site_css() emits them once, in a fixed order, on top of the source
# stylesheet. See write_site_css() for why this is not done in place.
GEN_CSS = {}


def write_site_css(order=("daily", "wiki")):
    """Write docs/assets/site.css = source stylesheet + registered blocks.

    main() copies assets/ -> docs/assets/ at the start of every build, so the
    built stylesheet must be assembled AFTER that copy and from a known base.
    Two generators used to edit docs/assets/site.css in place instead, which made
    the output a function of the previous build's file rather than of the source:
    the daily block's strip-and-append matched only when BOTH of its markers were
    present (the lookahead marker sits *inside* the block being re-appended), and
    the wiki block was appended only when a marker was already present in the
    file. Depending on history that duplicated blocks or dropped them — e.g.
    `.month-group` rules present in the working tree but absent from the built,
    published stylesheet. One write, one order, no history.
    """
    src = os.path.join(ROOT, SHARE_CSS)
    try:
        with open(src, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        print(f"[css] WARN cannot read {src}: {e}")
        return
    applied = []
    for name in order:
        block = GEN_CSS.get(name)
        if block:
            text = text.rstrip("\n") + "\n" + block.strip("\n") + "\n"
            applied.append(name)
    out = os.path.join(DOCS, SHARE_CSS)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"[css] site.css = source + {' + '.join(applied) if applied else 'no blocks'}")

# Newest date represented in the corpus; set by main() right after load_db().
# The footer reports this instead of a per-build wall clock, for the same
# no-churn reason as CSS_VER.
CONTENT_CURRENT = ""
# JSON-LD structured data injected into every page's <head> ({JSONLD} token).
# Kept as a plain string so its braces are never parsed by head()'s f-string.
JSONLD = """<script type="application/ld+json">
{"@context":"https://schema.org","@type":"WebSite","name":"Cyber Digest","alternateName":"Cyber Digest — public site","url":"https://cyber.peterjaycox.com/","description":"Curated, source-rated roundup of global cybersecurity developments with AU/NZ context.","inLanguage":"en-AU","publisher":{"@type":"Organization","name":"Cyber Digest","url":"https://cyber.peterjaycox.com/"},"potentialAction":{"@type":"SearchAction","target":{"@type":"EntryPoint","urlTemplate":"https://cyber.peterjaycox.com/stories.html?q={search_term_string}"},"query-input":"required name=search_term_string"}}
</script>"""

# ---- Appearance: three states, default = auto (follows the OS appearance).
# Click cycles auto -> a pin -> the other pin -> auto; Shift-click returns to
# auto. A pinned choice lives in localStorage under `cd-theme2`; the legacy
# `cd-theme` key (written by the pre-system-following toggle) is discarded on
# sight so old pins can't silently override the OS.
# Runs here, in <head>, so the correct theme is applied before the first paint.
# Kept as plain (non-f) strings so their braces are never parsed by head().
THEME_HEAD = """<script>
(function(){var d=document.documentElement;
function sys(){try{return (window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches)?'light':'dark';}catch(e){return 'dark';}}
function saved(){try{var s=localStorage.getItem('cd-theme2');return (s==='light'||s==='dark')?s:null;}catch(e){return null;}}
function mode(){return saved()||'auto';}
function save(m){try{if(m==='auto'){localStorage.removeItem('cd-theme2');}else{localStorage.setItem('cd-theme2',m);}}catch(e){}}
function label(m){var b=document.querySelector('.theme-toggle');if(!b){return;}
var t={auto:'Appearance: auto \u2014 follows your system ('+sys()+'). Click to cycle auto \u2192 light \u2192 dark.',
light:'Appearance: light (pinned). Shift-click to follow your system again.',
dark:'Appearance: dark (pinned). Shift-click to follow your system again.'}[m];
if(t){b.setAttribute('title',t);b.setAttribute('aria-label',t);}}
function apply(){var m=mode();d.setAttribute('data-theme',m==='auto'?sys():m);d.setAttribute('data-theme-mode',m);label(m);}
/* Cycle visits all three states, always flipping away from what is on screen
   first: auto -> a pin (the opposite of the current look) -> the other pin ->
   auto. shiftKey jumps straight back to auto. */
function cycle(ev){var m=mode();
if(ev&&ev.shiftKey){save('auto');}
else if(m==='auto'){save(sys()==='dark'?'light':'dark');}
else if(m===sys()){save('auto');}
else{save(m==='light'?'dark':'light');}
apply();}
function followSystem(){if(!saved()){apply();}}
try{localStorage.removeItem('cd-theme');}catch(e){}
window.__cdSysTheme=sys;
window.__cdTheme={cycle:cycle,apply:apply,mode:mode,setAuto:function(){save('auto');apply();}};
apply();
try{var mq=window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)');
if(mq&&mq.addEventListener){mq.addEventListener('change',followSystem);}}catch(e){}
if(document.readyState==='loading'){document.addEventListener('DOMContentLoaded',apply);}
})();
</script>"""
THEME_TOGGLE = ('<div class="theme-toggle" role="button" tabindex="0"'
    ' aria-label="Appearance" title="Appearance"'
    ' onclick="window.__cdTheme.cycle(event)"'
    " onkeydown=\"if(event.key==='Enter'||event.key===' '){event.preventDefault();window.__cdTheme.cycle(event)}\">"
    '<span class="tt-auto" aria-hidden="true">\U0001f317</span>'
    '<span class="tt-light" aria-hidden="true">\u2600\ufe0f</span>'
    '<span class="tt-dark" aria-hidden="true">\U0001f319</span></div>')

def head(title, active="", root="", og=None):
    """`<head>` for one page.

    `og` overrides the site-wide social metadata for a single page —
    description, url, type, image, canonical, jsonld. Everything else inherits
    the site defaults, so an ordinary page emits the same bytes it did before:
    the build is diffed on every deploy, and per-page churn is expensive.
    """
    og = og or {}
    og_type = og.get("type") or "website"
    og_desc = og.get("description") or SITE_DESC
    og_url = og.get("url") or (SITE_BASE + "/")
    og_img = og.get("image") or (SITE_BASE + "/assets/img/og-image.png")
    canonical = og.get("canonical") or ""
    jsonld = og.get("jsonld") or JSONLD
    canon_tag = f'<link rel="canonical" href="{esc(canonical)}">\n' if canonical else ""
    return f'''<!DOCTYPE html><html lang="en" data-theme="dark"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{THEME_HEAD}
<title>{esc(title)}</title>
<link rel="icon" type="image/png" sizes="32x32" href="{root}assets/img/favicon-32.png">
<link rel="icon" type="image/x-icon" href="{root}assets/img/favicon.ico">
<link rel="apple-touch-icon" sizes="180x180" href="{root}assets/img/apple-touch-icon.png">
<link rel="alternate" type="application/rss+xml" title="Cyber Digest" href="https://cyber.peterjaycox.com/feed.xml">
<link rel="alternate" type="application/rss+xml" title="Cyber Digest — Monthly Editions" href="https://cyber.peterjaycox.com/feed-monthly.xml">
{canon_tag}<meta property="og:type" content="{esc(og_type)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(og_desc)}">
<meta property="og:url" content="{esc(og_url)}">
<meta property="og:image" content="{esc(og_img)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
{jsonld}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{root}{SHARE_CSS}?v={CSS_VER}"></head><body>
{nav_html(active, root)}<main class="container">'''

def foot():
    return f'''</main>
<div class="footer">
  <div class="links">
    <a href="https://cyber.peterjaycox.com/index.html">Home</a>
    <a href="https://cyber.peterjaycox.com/latest/">Latest edition</a>
    <a href="https://cyber.peterjaycox.com/stories.html">Story DB</a>
    <!-- Daily + Monthly are dropped from the footer to mirror the toolbar, where
         both now live inside the Reports group (user decision 2026-09-18). -->
    <a href="https://cyber.peterjaycox.com/reports/index.html">Reports</a>
    <a href="https://cyber.peterjaycox.com/wiki/index.html">Wiki</a>
    <a href="https://cyber.peterjaycox.com/tools/cve-attack-matrix.html">Tools</a>
    <a href="https://cyber.peterjaycox.com/feed.xml">RSS</a>
    <a href="https://cyber.peterjaycox.com/privacy.html">Privacy</a>
    <a href="https://cyber.peterjaycox.com/corrections.html">Corrections</a>
    <a href="https://cyber.peterjaycox.com/licensing.html">Licensing</a>
    <a href="https://cyber.peterjaycox.com/security.html">Security</a>
    <a href="https://cyber.peterjaycox.com/about.html">About</a>
  </div>
  Cyber Digest public site · content current to {CONTENT_CURRENT}
</div>
{NAV_JS}
</body></html>'''

# ---------------- SQLite -> data ----------------
def load_db():
    con=sqlite3.connect(DB); con.row_factory=sqlite3.Row
    stories=[dict(r) for r in con.execute(
        "SELECT digest_date,headline,sector,summary,source_name,source_url,story_url,reliability_tier,"
        "story_date,threat_type,geo_region,anz_relevance,score,is_recurring,include_in_monthly,"
        "severity_band,urgency_status,confidence_label "
        "FROM stories ORDER BY digest_date DESC, score DESC")]
    con.close()
    for s in stories:
        s["tier_label"]=TIER_LABEL.get(s.get("reliability_tier"),"")
        # Prefer the backfilled article URL (story_url) over the homepage
        # source_url captured at digest time. story_url is the deep link the
        # user wants on the site.
        s["source_url"] = (s.get("story_url") or "").strip() or (s.get("source_url") or "")
    return stories

# ---------------- Wiki conversion ----------------
MD_TYPES = {  # subdir -> pretty type name
    "concepts":"Concept","entities":"Entity","incidents":"Incident","vulnerabilities":"Vulnerability",
}
def scan_wiki():
    """Return {type: {slug: {path, title, summary, meta}}} and wikilink map {basename: relurl}."""
    wiki=os.path.join(VAULT,"Wiki")
    pages={}; linkmap={}
    def collect(subdir, ptype):
        d=os.path.join(wiki,subdir)
        if not os.path.isdir(d): return
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".md"): continue
            p=os.path.join(d,fn); slug=fn[:-3]
            fm, body = parse_md(open(p,encoding="utf-8").read())
            if str(fm.get("published","")).strip().lower() == "false": continue
            pages.setdefault(ptype,{})[slug]={"path":p,"fm":fm,"body":body,"slug":slug,"file":fn}
            rel=f"wiki/{ptype}/{slug}.html"
            linkmap[slug]=rel
            linkmap[slug.replace("-"," ")]=rel
            # also index by title
            if fm.get("title"): linkmap[fm["title"].strip()]=rel
    for subdir in ("concepts","entities","incidents","vulnerabilities"):
        collect(subdir, subdir)
    # entities/incidents sub-subdir
    sub=os.path.join(wiki,"entities","incidents")
    if os.path.isdir(sub):
        for fn in sorted(os.listdir(sub)):
            if not fn.endswith(".md"): continue
            p=os.path.join(sub,fn); slug=fn[:-3]
            fm,body=parse_md(open(p,encoding="utf-8").read())
            if str(fm.get("published","")).strip().lower() == "false": continue
            pages.setdefault("incidents",{})[slug]={"path":p,"fm":fm,"body":body,"slug":slug,"file":fn}
            rel=f"wiki/incidents/{slug}.html"
            linkmap[slug]=rel; linkmap[slug.replace("-"," ")]=rel
            if fm.get("title"): linkmap[fm["title"].strip()]=rel
    return pages, linkmap

def parse_md(text):
    """Split YAML frontmatter from body; return (meta_dict, body)."""
    if text.startswith("---"):
        parts=text.split("---",2)
        if len(parts)>=3:
            fm=parts[1]; body=parts[2]
            meta={}
            lines=fm.splitlines()
            i=0
            while i < len(lines):
                line=lines[i]
                stripped=line.strip()
                # A YAML block sequence: `key:` alone on a line, then "- item" lines.
                # `sources:` is written this way as often as inline, and a plain
                # `k: v` split turns every item into a junk key like "- https",
                # leaving the page looking unsourced when it is not.
                if ":" in line and not stripped.startswith("- "):
                    k, v = line.split(":", 1)
                    k, v = k.strip(), v.strip()
                    if not v:
                        items = []
                        j = i + 1
                        while j < len(lines) and lines[j].strip().startswith("- "):
                            items.append(lines[j].strip()[2:].strip().strip('"').strip("'"))
                            j += 1
                        meta[k] = items if items else ""
                        i = j if items else i + 1
                        continue
                    # A quoted scalar must be decoded, not just unpeeled: a title
                    # containing "quotes" is written as "he said \"this\"" and a
                    # bare .strip('"') would render the backslashes to the reader.
                    if len(v) > 1 and v[0] == v[-1] == '"':
                        try:
                            v = json.loads(v)
                        except ValueError:
                            v = v[1:-1]
                    elif len(v) > 1 and v[0] == v[-1] == "'":
                        v = v[1:-1]
                    meta[k] = v
                i += 1
            return meta, body
    return {}, text

def load_wiki_summaries():
    """Read the curated one-line summaries from Wiki/index.md (the dashboard).
    Returns {page_basename: summary}. The wiki pages themselves carry no
    `summary` frontmatter key — index.md is the single source of one-liners."""
    idx = os.path.join(VAULT, "Wiki", "index.md")
    m = {}
    if not os.path.exists(idx):
        return m
    pat = re.compile(r"^-\s+(?:🇦🇺\s*)?\[\[([^\]|]+)\]\]\s*(?:—|-)\s*(.*)$")
    for line in open(idx, encoding="utf-8"):
        g = pat.match(line.rstrip("\n"))
        if not g:
            continue
        slug = g.group(1).strip().split("/")[-1]
        summary = (g.group(2) or "").strip()
        # drop the auto-added confidence/severity glyph suffix from the dashboard
        summary = re.sub(r"\s*·\s*(?:●|◐|○|·|🔴|🟠|🟡|🟢|⚪)+$", "", summary)
        if summary and "no summary yet" not in summary:
            m[slug] = summary
    return m


def md_to_html(md, linkmap, mdpath=""):
    """Convert markdown body to HTML with Obsidian wikilink + footnote resolution."""
    # resolve [[...]] wikilinks to internal links
    def wl(m):
        target=m.group(1).split("|")
        slug=target[0].strip(); label=target[1].strip() if len(target)>1 else None
        # strip ".md" and leading paths
        clean=re.sub(r"\.md$","",slug); clean=clean.split("/")[-1]
        rel=linkmap.get(clean) or linkmap.get(clean.replace("-"," "))
        if rel:
            href=os.path.relpath(os.path.join(ROOT,"docs",rel), os.path.dirname(mdpath) or ROOT)
            txt=label or (clean.replace("-"," ").title())
            return f'<a href="{esc(href)}">{esc(txt)}</a>'
        return label or clean.replace("-"," ").title()
    # match one-or-more [[ ... one-or-more ]] (handles doubled/quadrupled nesting)
    md=re.sub(r"\[\[+([^\]]+)\]\]+\s*\.md", r"\1", md)
    md=re.sub(r"\[\[+([^\]]+)\]\]+", wl, md)
    # Source references. `^[raw/digests/Cyber-Digest-YYYY-MM-DD.md]` becomes a real
    # link to the published daily edition rather than dead bracketed text: readers
    # can follow the provenance, and build_wiki_meta() can count it as evidence
    # (`cites`). Anything else in the bracket form stays a dim span.
    def _cite(m):
        ref = m.group(1).strip()
        dm = re.search(r"(\d{4}-\d{2}-\d{2})", ref)
        if "digest" in ref.lower() and dm:
            d = dm.group(1)
            try:
                href = os.path.relpath(os.path.join(DOCS, "daily", f"{d}.html"),
                                       os.path.dirname(mdpath) or ROOT)
            except ValueError:
                href = f"daily/{d}.html"
            return (f'<sup class="cite-wrap"><a class="cite" href="{esc(href)}" '
                    f'title="Sourced from the Cyber Digest of {d}">{d}</a></sup>')
        return f'<span class="fn">({ref})</span>'
    md = re.sub(r"\^\[([^\]]+)\]", _cite, md)
    # process inline code for emphasis
    import markdown as mdk
    body_html=mdk.markdown(md, extensions=["extra","sane_lists","tables","fenced_code"])
    # light CSS for .fn
    return body_html

# ---------------- Threat-rating engine (Layer 2 panel) ----------------
# ---------------- Threat-rating engine (Layer 2 panel) ----------------
# The homepage "Reported Threat Activity" section offers three selectable
# windows (14/30/90 days). All three are precomputed at build time and served
# as stacked panels under a segmented control; a small client-side script
# toggles visibility, persists the choice in localStorage and mirrors it in a
# shareable #14d/#30d/#90d URL hash (default 14-day).
THREAT_WINDOWS = [14, 30, 90]
THREAT_MAX_POINTS = {14: 45, 30: 60, 90: 90}   # chart history depth per window

# Client-side selector script — a PLAIN string (braces are literal); it is
# injected into the page by referencing {THREAT_SEL_JS} inside the f-string.
THREAT_SEL_JS = """<script>
(function(){
  var sels = document.querySelectorAll('.threat-win-sel button');
  var blocks = document.querySelectorAll('.threat-window');
  var WIN = [14,30,90];
  function pick(w){
    for (var i=0;i<sels.length;i++){
      var on = sels[i].getAttribute('data-w') == String(w);
      sels[i].className = on ? 'active' : '';
      sels[i].setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    for (var j=0;j<blocks.length;j++){
      var show = blocks[j].getAttribute('data-window') == String(w);
      if (show){ blocks[j].removeAttribute('hidden'); } else { blocks[j].setAttribute('hidden',''); }
      blocks[j].style.display = show ? '' : 'none';
    }
    try{ localStorage.setItem('cd-threat-win', String(w)); }catch(e){}
    try{ history.replaceState(null, '', '#' + w + 'd'); }catch(e){}
  }
  var w = 0;
  var m = (location.hash || '').match(/^#?(\\d+)d$/);
  if (m && WIN.indexOf(parseInt(m[1],10)) >= 0){ w = parseInt(m[1],10); }
  if (!w){
    try{ var s = parseInt(localStorage.getItem('cd-threat-win') || '0', 10);
         if (WIN.indexOf(s) >= 0){ w = s; } }catch(e){}
  }
  if (WIN.indexOf(w) < 0){ w = WIN[0]; }
  pick(w);
  for (var k=0;k<sels.length;k++){
    sels[k].addEventListener('click', function(ev){
      pick(parseInt(this.getAttribute('data-w'),10));
    });
  }
})();
</script>"""

def _threat_load():
    """Load the rating engine + story rows once. Returns (tr, stories) or (None, None)."""
    try:
        sys.path.insert(0, os.path.expanduser("~/Desktop/Hermes/Cyber Digest/scripts"))
        import threat_rating as tr
        return tr, tr.load_stories(DB)
    except Exception as e:
        print(f"[threat_panel] engine unavailable: {e}")
        return None, None

def _threat_gauge(pct, band):
    """Live SVG gauge dial: needle angle driven by the real index value."""
    gcx, gcy, gr = 90.0, 82.0, 64.0
    ang = math.pi * (1.0 - max(0.0, min(100.0, float(pct))) / 100.0)
    nx, ny = gcx + gr * math.cos(ang), gcy - gr * math.sin(ang)
    def _arc(a0, a1):
        x0, y0 = gcx + gr * math.cos(math.pi * (1 - a0 / 100)), gcy - gr * math.sin(math.pi * (1 - a0 / 100))
        x1, y1 = gcx + gr * math.cos(math.pi * (1 - a1 / 100)), gcy - gr * math.sin(math.pi * (1 - a1 / 100))
        return f'M {x0:.1f} {y0:.1f} A {gr} {gr} 0 0 1 {x1:.1f} {y1:.1f}'
    segs = [(0, 40, "#22c55e"), (40, 55, "#f59e0b"), (55, 70, "#f97316"), (70, 85, "#ef4444"), (85, 100, "#dc2626")]
    return f'''<svg width="180" height="96" viewBox="0 0 180 96" role="img" aria-label="Threat index {pct:.0f} of 100, band {band}" style="flex-shrink:0">
  {''.join(f'<path d="{_arc(a, b)}" stroke="{c}" stroke-width="7" fill="none" stroke-linecap="round" stroke-opacity=".55"/>' for a, b, c in segs)}
  <path d="{_arc(max(0, pct - 2.5), min(100, pct + 2.5)) if pct > 2 else ''}" stroke="var(--accent)" stroke-width="7" fill="none" stroke-linecap="round" style="filter:drop-shadow(0 0 3px var(--accent-glow))"/>
  <line x1="{gcx}" y1="{gcy}" x2="{nx:.1f}" y2="{ny:.1f}" stroke="var(--accent)" stroke-width="2.5" stroke-linecap="round" style="filter:drop-shadow(0 0 3px var(--accent-glow))"/>
  <circle cx="{gcx}" cy="{gcy}" r="4" fill="var(--accent)"/>
  <text x="{gcx}" y="{gcy - 12}" text-anchor="middle" fill="var(--text)" font-size="20" font-weight="800">{pct:.0f}</text>
</svg>'''

def _threat_panel_body(tr, st, w):
    """Panel + trend chart for one window `w`. Returns '' on any failure so a
    single bad window can't take down the homepage build."""
    try:
        idx = tr.compute_index(st, window_days=w)
        band, pct, mom = idx["band"], idx["pct"], idx.get("momentum_pct")
        conf_cls = {"Low": "green", "Guarded": "amber", "Elevated": "red", "Severe": "red", "Critical": "red"}[band]
        asof = date.fromisoformat(idx["as_of"])
        oldest = min((s["_date"] for s in st), default=asof)
        # window start predates the archive -> partial coverage
        partial = (asof - timedelta(days=w - 1)) < oldest
        # momentum needs a comparable prior window: the engine returns None when
        # the prior window is empty, and we also suppress it while THIS window is
        # still partial so it never compares against an underweighted baseline.
        mom_html = ""
        if mom is not None and not partial:
            arrow = "▲" if mom > 0 else "▼"
            mcol = "var(--tag-red-text)" if abs(mom) >= 15 else "var(--text-dim)"
            mom_html = (f'<span style="font-size:13px;color:{mcol}">{arrow} {abs(mom):.0f}% '
                        f'{"rise" if mom > 0 else "fall"} against prior {w} days</span>')
        note = (f'<div style="margin-top:2px">{idx["current_count"]} stories rated this window ({w}-day). '
                f'This measures <strong>reported</strong> activity — frequency and severity of publicly '
                f'reported incidents — not a prediction of attack, and only as current as the last digest. '
                f'<a href="methodology.html" style="color:var(--cyan);font-weight:600">Methodology &amp; caveats →</a></div>')
        if partial:
            note += (f'<div style="margin-top:2px"><span class="tag amber">partial coverage</span> this '
                     f'window begins before the archive started ({oldest.isoformat()}) — the index uses '
                     f'only the stories available.</div>')
        series = threat_trend(st, tr, window_days=w, max_points=THREAT_MAX_POINTS[w])
        chart_html = threat_trend_html(series, window_days=w) if series else ""
        return f'''
<div class="threat-panel" style="display:flex;flex-wrap:wrap;gap:22px;align-items:center;background:var(--card-bg);border:1px solid var(--border);border-radius:14px;padding:20px 24px">
  {_threat_gauge(pct, band)}
  <div style="display:flex;align-items:center;gap:16px;flex:1;min-width:200px">
    <span class="tag {conf_cls}" style="font-size:15px;padding:6px 14px;border-radius:16px"><strong>{band}</strong> · {pct}/100</span>
  </div>
  <div style="font-size:13px;color:var(--text-dim);line-height:1.5;flex:1;min-width:220px">
    {mom_html}
    {note}
  </div>
</div>
{chart_html}'''
    except Exception as e:
        print(f"[threat_panel] window {w}: {e}")
        return ""

def threat_panel_html():
    """Layer-2 Reported Threat Activity index over selectable windows + momentum.
    Precomputes every window (14/30/90) so the client-side selector needs no
    data fetch. Returns '' if the engine isn't available."""
    tr, st = _threat_load()
    if not st:
        return ""
    sel = ('<span class="threat-win-sel" role="group" aria-label="Reporting window">'
           + "".join(
               f'<button type="button" data-w="{w}" class="{"active" if w == THREAT_WINDOWS[0] else ""}" '
               f'aria-pressed="{"true" if w == THREAT_WINDOWS[0] else "false"}">{w} day</button>'
               for w in THREAT_WINDOWS)
           + "</span>")
    blocks = "\n".join(
        f'<div class="threat-window" data-window="{w}"{" hidden" if w != THREAT_WINDOWS[0] else ""}>'
        f'{_threat_panel_body(tr, st, w)}</div>'
        for w in THREAT_WINDOWS)
    return f'''
<div class="section" style="margin-top:6px">
<h2><span class="bar"></span>Reported Threat Activity {sel}<span style="font-size:13px;font-weight:400;color:var(--text-dim)">· as of {date.today().isoformat()}</span></h2>
{blocks}
<div style="font-size:12px;color:var(--text-dim);margin-top:5px">Each window uses a recency decay matched to its own length (half-life = window ÷ 2), so 30- and 90-day views weigh a full span of activity — and the windows are directly comparable. One may read higher or lower than another purely from the reporting trend. <a href="methodology.html" style="color:var(--cyan);font-weight:600">Methodology →</a></div>
{THREAT_SEL_JS}
</div>'''

# ---------------- Threat-index trend series (homepage chart) ----------------
def threat_trend(st=None, tr=None, window_days=14, max_points=45):
    """Daily rolling threat index over time -> [{date, pct, band}, ...].

    Each point is the `window_days`-day index asof that digest date, so both
    the chart's horizon and each point's rolling window follow the selector.
    Pass pre-loaded (tr, st) to avoid re-loading the DB per call; a final point
    is appended for today so the chart's last value matches the panel above it.
    """
    if st is None or tr is None:
        tr, st = _threat_load()
        if not st:
            return []
    dates = sorted({s["_date"] for s in st})
    if not dates:
        return []
    dates = dates[-max_points:]
    series = []
    for d in dates:
        idx = tr.compute_index(st, window_days=window_days, asof=d)
        series.append({"date": d.isoformat(), "pct": idx["pct"], "band": idx["band"]})
    # append today's point so the chart's last value matches the panel above it
    tod = date.today()
    if not series or series[-1]["date"] != tod.isoformat():
        idx = tr.compute_index(st, window_days=window_days, asof=tod)
        series.append({"date": tod.isoformat(), "pct": idx["pct"], "band": idx["band"]})
    return series

def threat_trend_html(series, window_days=14, wrap=False):
    """Inline SVG area chart of the rolling threat index.
    `wrap=False` returns just the card (for embedding under the panel in the
    windowed section); `wrap=True` returns a standalone section with a header.
    The caption names the rolling window so the chart stays self-describing."""
    if not series:
        return ""
    n = len(series)
    W, H, pad = 800, 230, 40
    iw, ih = W - 2 * pad, H - 2 * pad
    xstep = 0 if n <= 1 else iw / (n - 1)
    def X(i): return pad + i * xstep

    # Autoscale the Y axis to the observed data range (with padding) so that
    # day-to-day movement is visible, instead of being squashed against a fixed
    # 0-100 scale. Band gridlines/labels are drawn only where they fall inside
    # the window; the caption notes the zoom so it stays honest.
    vals = [s["pct"] for s in series]
    vmin, vmax = min(vals), max(vals)
    span = (vmax - vmin) or 1.0
    pad_amt = max(2.0, span * 0.12)
    ylo = max(0.0, vmin - pad_amt)
    yhi = min(100.0, vmax + pad_amt)
    if yhi - ylo < 1e-9:
        yhi = min(100.0, ylo + 2.0)
    yspan = (yhi - ylo) or 1.0
    def Y(p):
        p = max(ylo, min(yhi, p))
        return pad + ih - ih * ((p - ylo) / yspan)

    bands = [("Low", "#22c55e", 40), ("Guarded", "#f59e0b", 55),
             ("Elevated", "#f97316", 70), ("Severe", "#ef4444", 85), ("Critical", "#dc2626", 100)]
    grid = "".join(
        f'<line x1="{pad}" y1="{Y(b):.1f}" x2="{pad+iw}" y2="{Y(b):.1f}" '
        f'stroke="currentColor" stroke-opacity="0.07" stroke-dasharray="3 4"/>'
        for _, _, b in bands if ylo < b < yhi)

    pts = " ".join(f"{X(i):.1f},{Y(s['pct']):.1f}" for i, s in enumerate(series))
    area = (f'<polygon points="{pad},{Y(ylo):.1f} {pts} {pad+iw:.1f},{Y(ylo):.1f}" '
            'fill="var(--accent-glow)"/>') if n > 1 else ""
    line = (f'<polyline points="{pts}" fill="none" stroke="var(--accent)" stroke-width="2.5" '
            'stroke-linejoin="round" stroke-linecap="round"/>') if n > 1 else ""
    dot = f'<circle cx="{X(n-1):.1f}" cy="{Y(series[-1]["pct"]):.1f}" r="4" fill="var(--accent)"/>'
    # Label the latest point directly so a boundary-adjacent value doesn't read
    # as the band below it (e.g. 56 = "Elevated" hugging the "Guarded" line).
    band_col = {lbl: col for lbl, col, _ in bands}
    lastval = series[-1]
    lastx, lasty = X(n - 1), Y(lastval["pct"])
    lastlab = (f'<text x="{lastx - 10:.1f}" y="{lasty - 9:.1f}" text-anchor="end" '
               f'fill="{band_col.get(lastval["band"], "var(--accent)")}" font-size="11" '
               f'font-weight="700">{lastval["band"]} · {lastval["pct"]:.0f}</text>')

    step = max(1, n // 7)
    xticks = "".join(
        f'<text x="{X(i):.1f}" y="{H-12}" fill="currentColor" opacity="0.5" font-size="11" '
        f'text-anchor="middle">{int(series[i]["date"][8:10])}/{int(series[i]["date"][5:7])}</text>'
        for i in range(0, n, step))
    blab = "".join(
        f'<text x="{pad+iw+6}" y="{Y(b)+3:.1f}" fill="{col}" font-size="10" opacity="0.75">{label}</text>'
        for label, col, b in bands if ylo < b < yhi)
    yaxis = (f'<text x="{pad-4}" y="{Y(yhi)+3:.1f}" fill="currentColor" opacity="0.5" font-size="10" '
             f'text-anchor="end">{yhi:.0f}</text>'
             f'<text x="{pad-4}" y="{Y(ylo)+3:.1f}" fill="currentColor" opacity="0.5" font-size="10" '
             f'text-anchor="end">{ylo:.0f}</text>')
    last = series[-1]
    caption = (f'Daily {window_days}-day rolling threat index · as of {last["date"]} '
               f'· latest <strong>{last["band"]}</strong> · axis {ylo:.0f}–{yhi:.0f} of 100 (zoomed)')
    chart = f'''<div style="background:var(--card-bg);border:1px solid var(--border);border-radius:14px;padding:16px 20px;margin-top:14px;overflow-x:auto">
<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Reported threat activity index over time" style="display:block;max-width:820px;margin:0 auto;color:var(--text-secondary)">
  <rect x="{pad}" y="{pad}" width="{iw}" height="{ih}" fill="none" stroke="currentColor" stroke-opacity="0.06"/>
  {grid}
  {area}{line}{dot}
  {lastlab}
  {xticks}
  {yaxis}
  {blab}
</svg>
<div style="font-size:12px;color:var(--text-dim);margin-top:6px;text-align:center">{caption}</div>
</div>'''
    if not wrap:
        return chart
    return (f'<div class="section" style="margin-top:6px"><h2><span class="bar"></span>'
            f'Reported Threat Activity <span style="font-size:13px;font-weight:400;color:var(--text-dim)">'
            f'· trend · {window_days}-day rolling window</span></h2>\n{chart}\n</div>')

# ---------------- RSS feed + sitemap ----------------
def build_feed(stories, days):
    """Atom/RSS 2.0 feed of recent daily digests -> docs/feed.xml."""
    from collections import OrderedDict
    by_day = OrderedDict()
    for s in stories:
        d = s.get("digest_date")
        if d:
            by_day.setdefault(d, []).append(s)
    day_dates = sorted(by_day.keys(), reverse=True)[:40]  # newest 40 day-editions
    items = []
    # lastBuildDate = the newest edition in the feed, not the wall clock. RSS
    # defines it as when the content last changed, and a per-build timestamp
    # rewrote feed.xml on every deploy (noise in every release diff).
    newest_rfc = _rfc822(day_dates[0]) if day_dates else email.utils.formatdate(time.time(), usegmt=True)
    for d in day_dates:
        ds = by_day[d]
        top = ""
        best = -1
        for s in ds:
            sc = s.get("score") or 0
            if sc > best:
                best, top = sc, (s.get("headline") or "").strip()
        lis = []
        for s in ds:
            title = (s.get("headline") or "").strip()
            src = (s.get("source_name") or "").strip()
            url = (s.get("source_url") or "").strip()
            link = (f'<a href="{xml_esc(url)}">{xml_esc(src or title)}</a>') if url else xml_esc(src or title)
            lis.append(f"<li><strong>{xml_esc(title)}</strong> &mdash; {link}</li>")
        desc = "<p>" + xml_esc(d) + " — " + str(len(ds)) + " stories.</p><ul>" + "".join(lis) + "</ul>"
        full_title = f"Cyber Digest — {d}" + (f" · {top}" if top else "")
        guid = f"{SITE_BASE}/daily/{d}.html"
        items.append(
            "<item>\n"
            f"  <title>{xml_esc(full_title)}</title>\n"
            f"  <link>{guid}</link>\n"
            f"  <guid isPermaLink=\"true\">{guid}</guid>\n"
            f"  <pubDate>{_rfc822(d)}</pubDate>\n"
            f"  <description>{xml_esc(desc)}</description>\n"
            "</item>")
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "<channel>\n"
        "  <title>Cyber Digest</title>\n"
        f"  <link>{SITE_BASE}/</link>\n"
        "  <description>A curated, sector-by-sector roundup of global cybersecurity developments with source-reliability indexing and Australian &amp; New Zealand context.</description>\n"
        "  <language>en-au</language>\n"
        f"  <atom:link href=\"{SITE_BASE}/feed.xml\" rel=\"self\" type=\"application/rss+xml\"/>\n"
        f"  <lastBuildDate>{newest_rfc}</lastBuildDate>\n"
        + "\n".join(items) +
        "\n</channel>\n</rss>\n")
    open(os.path.join(DOCS, "feed.xml"), "w", encoding="utf-8").write(feed)
    return "feed.xml"

def build_feed_monthly(months):
    """RSS 2.0 feed of monthly editions -> docs/feed-monthly.xml.

    One <item> per month edition, latest first. Title carries the month, link
    points at the edition, description = the exec-summary blurb + story count
    from parse_monthly_md (fallback: generic text if parse fails). pubDate uses
    the month's last calendar day UTC via the same _rfc822 helper.
    """
    items = []
    # Same rule as feed.xml: derive lastBuildDate from content (the newest monthly
    # edition), never from the build clock.
    newest_pub = None
    for m in sorted(months, reverse=True):
        d = {}
        try:
            d = parse_monthly_md(m)
        except Exception:
            d = {}
        title_m = m.replace("-", " ").title()  # "2026-08" -> "2026 08"? -> readable below
        y, mm = "", ""
        try:
            y, mm = m.split("-")
            from calendar import monthrange
            _, last = monthrange(int(y), int(mm))
            pub = f"{y}-{mm}-{last:02d}"
        except Exception:
            pub = f"{m}-01"
        if newest_pub is None:
            newest_pub = pub
        # friendly title e.g. "August 2026"
        _MONTHS = ["January","February","March","April","May","June","July",
                   "August","September","October","November","December"]
        try:
            friendly = f"{_MONTHS[int(mm)-1]} {y}"
        except Exception:
            friendly = title_m
        cnt = d.get("story_count") or ""
        blurb = (d.get("blurb") or "").strip()
        if blurb:
            desc = f"<p>{xml_esc(blurb)}</p>"
            if cnt:
                desc += f"<p>{cnt} {'story' if cnt == 1 else 'stories'}.</p>"
        else:
            desc = f"<p>Monthly Cyber Digest edition for {friendly}.</p>"
        guid = f"{SITE_BASE}/monthly/{m}.html"
        items.append(
            "<item>\n"
            f"  <title>{xml_esc(f'Cyber Digest — {friendly}')}</title>\n"
            f"  <link>{guid}</link>\n"
            f"  <guid isPermaLink=\"true\">{guid}</guid>\n"
            f"  <pubDate>{_rfc822(pub)}</pubDate>\n"
            f"  <description>{xml_esc(desc)}</description>\n"
            "</item>")
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "<channel>\n"
        "  <title>Cyber Digest — Monthly Editions</title>\n"
        f"  <link>{SITE_BASE}/monthly/index.html</link>\n"
        "<description>Aggregated, source-rated monthly analysis of global cybersecurity "
        "developments with sector, threat and AU/NZ breakdowns.</description>\n"
        "  <language>en-au</language>\n"
        f"  <atom:link href=\"{SITE_BASE}/feed-monthly.xml\" rel=\"self\" type=\"application/rss+xml\"/>\n"
        f"  <lastBuildDate>{_rfc822(newest_pub) if newest_pub else email.utils.formatdate(time.time(), usegmt=True)}</lastBuildDate>\n"
        + "\n".join(items) +
        "\n</channel>\n</rss>\n")
    open(os.path.join(DOCS, "feed-monthly.xml"), "w", encoding="utf-8").write(feed)
    return "feed-monthly.xml"

SITEMAP_SECTIONS = ("pages", "daily", "monthly", "reports", "briefings", "wiki")

def _sitemap_urlset(entries):
    """Render a <urlset> document from [(url_path, lastmod), ...]."""
    body = "".join(
        f"  <url><loc>{SITE_BASE}/{xml_esc(u)}</loc><lastmod>{lm}</lastmod></url>\n"
        for u, lm in entries
    )
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + body + '</urlset>\n')

def build_sitemap(days, months, pages, reports):
    """Split XML sitemap + robots.txt -> docs/.

    docs/sitemap.xml is a *sitemap index* pointing at per-section sitemaps
    (sitemap-pages/daily/monthly/reports/wiki.xml). Daily digests use their
    publish date as lastmod; every other page uses the mtime of the underlying
    SOURCE file (vault markdown/JSON) so lastmod reflects real edits rather
    than "today" (the build rewrites all HTML every deploy, which previously
    made lastmod equal the crawl date and therefore a dead signal). Only the
    canonical root / is emitted for the homepage — no duplicate index.html URL.
    All section roots use trailing-slash form for consistency."""
    from datetime import datetime, timezone

    def _mtime(path):
        """ISO-8601 lastmod date for a built file's mtime (section roots)."""
        p = os.path.join(DOCS, path)
        if os.path.exists(p):
            return datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).strftime("%Y-%m-%d")
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _src_mtime(path):
        """ISO-8601 lastmod date for a SOURCE file (vault md/json), so lastmod
        tracks real content edits instead of the HTML rebuild timestamp."""
        if path and os.path.exists(path):
            return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).strftime("%Y-%m-%d")
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    sections = {}   # label -> list[(url_path, lastmod)]

    # Top-level navigation pages. Only the canonical root is emitted — no
    # duplicate index.html URL for the homepage.
    sections["pages"] = [
        ("", _mtime("index.html")),
        ("stories.html", _mtime("stories.html")),
        ("globe.html", _mtime("globe.html")),
        # Tool pages moved out of /wiki/ (which is vault-derived) into /tools/.
        # The old /wiki/cve-attack-matrix.html is a noindex redirect stub and is
        # deliberately absent from every sitemap.
        ("tools/cve-attack-matrix.html", _mtime("tools/cve-attack-matrix.html")),
        ("tools/actor-atlas.html", _mtime("tools/actor-atlas.html")),
        ("methodology.html", _mtime("methodology.html")),
        ("about.html", _mtime("about.html")),
        ("security.html", _mtime("security.html")),
        ("privacy.html", _mtime("privacy.html")),
        ("corrections.html", _mtime("corrections.html")),
        ("licensing.html", _mtime("licensing.html")),
    ]

    # Daily digests: lastmod = publish date; archive index uses build mtime.
    sections["daily"] = [("daily/", _mtime("daily/"))] + [
        (f"daily/{d}.html", d) for d, _ in days
    ]

    # Monthly digests: lastmod from their source markdown.
    monthly_src = os.path.join(VAULT, "Cyber Digest", "Monthly")
    sections["monthly"] = [("monthly/", _mtime("monthly/index.html"))] + [
        (f"monthly/{m}.html",
         _src_mtime(os.path.join(monthly_src, f"Cyber-Digest-Monthly-{m}.md")))
        for m in months
    ]

    # Reports: lastmod from their source JSON.
    reports_src = os.path.join(VAULT, "Cyber Digest", "Reports")
    sections["reports"] = [("reports/", _mtime("reports/index.html"))] + [
        (f"reports/{r['_slug']}.html", _src_mtime(os.path.join(reports_src, r["_file"])))
        for r in reports
    ]

    # Briefings: lastmod from the vault markdown that produced each dossier.
    briefs = _briefings_load()
    if briefs:
        sections["briefings"] = [("briefings/", _mtime("briefings/index.html"))] + [
            (f"briefings/{b['slug']}.html", _src_mtime(b["path"])) for b in briefs
        ]

    # Wiki: lastmod from the source vault markdown for each page.
    # /wiki/ is vault-derived only — non-vault tool pages live under /tools/.
    wiki_entries = [
        ("wiki/", _mtime("wiki/index.html")),
    ]
    for ptype, map_ in pages.items():
        for slug, info in map_.items():
            wiki_entries.append((f"wiki/{ptype}/{slug}.html", _src_mtime(info.get("path"))))
    sections["wiki"] = wiki_entries

    # Write each section sitemap (deduped + sorted by URL).
    for label, entries in sections.items():
        entries = sorted(set(entries))
        sections[label] = entries
        with open(os.path.join(DOCS, f"sitemap-{label}.xml"), "w", encoding="utf-8") as f:
            f.write(_sitemap_urlset(entries))

    # Sitemap index with per-section lastmod = newest entry in that section.
    def _max_lm(entries):
        default = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return max((lm for _, lm in entries), default=default)

    idx = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for label in SITEMAP_SECTIONS:
        if label not in sections:      # e.g. briefings before the first dossier
            continue
        idx.append(
            f'  <sitemap><loc>{SITE_BASE}/sitemap-{label}.xml</loc>'
            f'<lastmod>{_max_lm(sections[label])}</lastmod></sitemap>'
        )
    idx.append('</sitemapindex>')
    open(os.path.join(DOCS, "sitemap.xml"), "w", encoding="utf-8").write("\n".join(idx) + "\n")

    # robots.txt: advertise the index plus each per-section sitemap.
    # Draft releases (/tools/drafts/) are noindexed, absent from every sitemap, and
    # disallowed here — they are working drafts, not a published series.
    robots = ["User-agent: *", "Allow: /", "Disallow: /tools/drafts/", "",
              f"Sitemap: {SITE_BASE}/sitemap.xml"]
    for label in SITEMAP_SECTIONS:
        robots.append(f"Sitemap: {SITE_BASE}/sitemap-{label}.xml")
    open(os.path.join(DOCS, "robots.txt"), "w", encoding="utf-8").write("\n".join(robots) + "\n")

def daily_agg():
    """Per-digest-date aggregates from the DB, shared by the homepage Daily
    Editions section and the Daily archive index: story count, top-scoring
    headline, top sectors/threats/sources, Tier-1 alert count, ANZ count."""
    con=sqlite3.connect(DB); con.row_factory=sqlite3.Row
    rows=con.execute(
        "SELECT digest_date,headline,sector,threat_type,source_name,reliability_tier,anz_relevance,score "
        "FROM stories ORDER BY digest_date DESC, score DESC").fetchall()
    con.close()
    agg={}
    for r in rows:
        dd=r["digest_date"]
        if not dd: continue
        a=agg.setdefault(dd,{"count":0,"top":None,"score":-1,"sectors":{},"threats":{},"sources":{},"tier1":0,"anz":0})
        a["count"]+=1
        sc=r["score"] or 0
        if sc>a["score"]:
            a["score"]=sc; a["top"]=(r["headline"] or "").strip()
        if r["sector"]: a["sectors"][r["sector"]]=a["sectors"].get(r["sector"],0)+1
        if r["threat_type"]: a["threats"][r["threat_type"]]=a["threats"].get(r["threat_type"],0)+1
        if r["source_name"]: a["sources"][r["source_name"]]=a["sources"].get(r["source_name"],0)+1
        if r["reliability_tier"]==1: a["tier1"]+=1
        # DIRECT AU/NZ only (score >=4: an AU/NZ agency/regulator/organisation is
        # named, or the story has direct AU/NZ impact). Score 3 is the Five Eyes
        # bucket, which nearly every global story clears, so counting >=3 made the
        # card tile read like the whole story count. The /stories.html filter keeps
        # the full 3-tier scale — only the summary tile is narrowed.
        if (r["anz_relevance"] or 0)>=4: a["anz"]+=1
    for a in agg.values():
        a["sectors"]=sorted(a["sectors"].items(),key=lambda x:-x[1])[:3]
        a["threats"]=sorted(a["threats"].items(),key=lambda x:-x[1])[:3]
        a["sources"]=sorted(a["sources"].items(),key=lambda x:-x[1])[:3]
    return agg

# --- Daily archive cards (redesign 2026-09-22) -------------------------------
# The old archive card showed the date three times over, a vertically-centred
# date rail, the *top-scoring headline* (the least informative field we hold)
# and an emoji stat run-on. These helpers feed the signal-card design: lead
# judgement from the edition itself, the FULL threat/sector/source mixes for
# the proportional strip and the filter dropdowns.
DAILY_THREAT_COLOUR={
    "Ransomware":"#f43f5e", "Malware":"#f59e0b", "Phishing / BEC":"#8b5cf6",
    "Zero-day / Vuln":"#00b4d8", "Breach / Data Leak":"#10b981",
    "APT / Nation-State":"#ef4444", "AI Security":"#22d3ee",
    "Regulatory / Policy":"#3b82f6", "OT / ICS":"#14b8a6",
    "Supply Chain":"#a855f7", "Fraud / Cybercrime":"#fb923c",
    "Insider Threat":"#c084fc", "Other":"#64748b",
}
_DAILY_LEAD_RE=re.compile(r"##\s*📋\s*Executive Summary(.*?)(?=\n###|\n---)",re.S)
_DAILY_FIRST_ENTRY_RE=re.compile(r"^\*\*\d+\.\s*(.+?)\*\*\s*$",re.M)
_DAILY_LEAD_MAX=240

def _first_sentence(text,limit=_DAILY_LEAD_MAX):
    """Plain text of the first sentence in a markdown blurb, length-capped.

    Bold/italic runs are stripped rather than used as delimiters: these
    summaries emphasise individual words mid-sentence ("...patched on 9
    September is **imminent**"), so the first bold run can be a single word."""
    s=re.sub(r"\[([^\]]+)\]\([^)]*\)",r"\1",text)      # md links -> their label
    s=re.sub(r"[`*_>#]", "",s)
    s=re.sub(r"^\s*[-•]\s*","",s)                      # leading list marker
    s=re.sub(r"\s+"," ",s).strip()
    m=re.match(r"(.+?[.!?])(?:\s|$)",s)
    if m: s=m.group(1)
    if len(s)>limit:
        s=s[:limit].rsplit(" ",1)[0].rstrip(" ,;:")+"…"
    return s

def edition_lead(d,month):
    """Lead text for an archive card: the edition's own opening judgement.

    Editions from ~mid-August onward open with a written Executive Summary —
    use its first sentence. Earlier editions (July / early August) have no
    summary at all, so fall back to the headline of their OWN first entry.
    Never fall back to the DB's top-scoring headline: that is ranked by threat
    score, not editorial order, and on these editions it surfaces fragments
    ("Imminent", "GTG-20006") that read as garbage on a card."""
    p=os.path.join(VAULT,"Cyber Digest","Daily",month,f"Cyber-Digest-{d}.md")
    if not os.path.exists(p): return ""
    try:
        txt=open(p,encoding="utf-8").read()
    except OSError:
        return ""
    m=_DAILY_LEAD_RE.search(txt)
    if m:
        body=m.group(1).strip()
        para=body.split("\n\n")[0] if body else ""
        # _first_sentence() strips the markdown first; the house preamble
        # ("The day's lead is …") is inside a bold run, so strip it afterwards
        s=_first_sentence(para)
        s=re.sub(r"^The day'?s (lead is|lead:|headline is)\s*","",s,flags=re.I).strip()
        if len(s)>=40: return s[:1].upper()+s[1:]
    m2=_DAILY_FIRST_ENTRY_RE.search(txt)
    if m2:
        s=re.sub(r"\s+"," ",re.sub(r"[`*]","",m2.group(1))).strip()
        if s: return s[:1].upper()+s[1:]
    return ""

def page_signals(path):
    """Signals exactly as the PAGE renders them, or None.

    The archive card links to its own edition, so it must never claim an indicator
    badge or an actor that the page does not actually show. Re-deriving the match
    from the DB disagreed with the page on a handful of older editions (the DB
    summary and the vault summary are not the same text), so we read what the page
    produced instead. Also avoids re-running the matchers over the whole corpus
    (~4 minutes).

    Story cards only. Actor pills also appear in the Executive Summary and other
    prose blocks; those are an edition-level mention, not a per-story signal, and
    counting them would inflate every card.

    Returns None when the page is missing or has no story cards, so the caller can
    leave the edition without a signals row rather than assert a wrong one.
    """
    if not os.path.exists(path):
        return None
    try:
        t=open(path,encoding="utf-8",errors="replace").read()
    except OSError:
        return None
    t=re.sub(r"<style[^>]*>.*?</style>","",t,flags=re.S)
    t=re.sub(r"<script[^>]*>.*?</script>","",t,flags=re.S)
    cut=t.find('id="legend"')            # the key carries one swatch of EVERY family
    if cut>0:
        t=t[:cut]
    cards=re.findall(r'<div class="story-card.*?(?=<div class="story-card|</section>)',t,re.S)
    if not cards:
        return None
    ioc_stories=0; fams={}; actors={}
    for c in cards:
        if re.search(r'<span class="iocbadge',c):
            ioc_stories+=1
            for fam in re.findall(r'title="\d+ ([^"]+?) corroborating',c):
                fam=fam.strip()
                fams[fam]=fams.get(fam,0)+1
        # pills are anchors on the page (<a class="actorpill actor-x" ...>Name</a>)
        for frag in c.split('class="actorpill actor-')[1:]:
            band="actor-"+frag.split('"')[0]
            nm=frag.split(">",1)[1].split("<")[0].strip()
            if nm:
                actors.setdefault(nm,band)
    return {"ioc_stories":ioc_stories,"ioc_families":fams,"actors":actors}


def daily_card_data(days):
    """Full per-date mixes + lead judgement for the Daily archive, keyed by date.

    Separate from daily_agg() because that one deliberately caps each mix at
    three entries for the homepage; the archive needs the whole distribution."""
    con=sqlite3.connect(DB); con.row_factory=sqlite3.Row
    rows=con.execute(
        "SELECT digest_date,sector,threat_type,source_name,reliability_tier,"
        "anz_relevance,score,headline FROM stories ORDER BY score DESC").fetchall()
    con.close()
    agg={}
    for r in rows:
        d=r["digest_date"]
        if not d: continue
        a=agg.setdefault(d,{"count":0,"sectors":{},"threats":{},"sources":{},"tier1":0,"anz":0,
                            "top":"","ioc_stories":0,"ioc_families":{},"actors":{}})
        a["count"]+=1
        if not a["top"] and (r["headline"] or "").strip():
            a["top"]=(r["headline"] or "").strip()   # rows arrive score-desc, so first wins
        for k,col in (("sectors","sector"),("threats","threat_type"),("sources","source_name")):
            v=r[col]
            if v: a[k][v]=a[k].get(v,0)+1
        if r["reliability_tier"]==1: a["tier1"]+=1
        # DIRECT AU/NZ only (>=4) — see the note in daily_agg(); the archive tile
        # must agree with the homepage card strip.
        if (r["anz_relevance"] or 0)>=4: a["anz"]+=1
    for d,month in days:
        a=agg.get(d)
        if a is None: continue
        for k in ("sectors","threats","sources"):
            a[k]=sorted(a[k].items(),key=lambda x:-x[1])
        a["lead"]=edition_lead(d,month)
    return agg

# Filter bar behaviour for the Daily archive. Client-side only: every card is in
# the HTML (crawlers and JS-off readers see the full archive), and the facets are
# data-* attributes on the cards, so filtering never refetches anything.
DAILY_FILTER_JS = """<script>
(function(){
  var bar=document.getElementById('daily-filters');
  if(!bar) return;
  var q=document.getElementById('dq'), sec=document.getElementById('dsec'),
      thr=document.getElementById('dthr'), src=document.getElementById('dsrc'),
      clr=document.getElementById('dclear'), counter=document.getElementById('dcounter'),
      sig=document.getElementById('dsig');
  var cards=[].slice.call(document.querySelectorAll('.dcard'));
  var groups=[].slice.call(document.querySelectorAll('details.month-group'));
  var initial=groups.map(function(g){ return g.open; });
  var total=cards.length;
  function has(v){ return ('|'+v+'|'); }
  function isActive(){
    return q.value.trim()!=='' || sec.value!=='' || thr.value!=='' || src.value!==''
        || sig.value!=='';
  }
  function apply(){
    var t=q.value.trim().toLowerCase(), s=sec.value, th=thr.value, so=src.value,
        sg=sig.value, shown=0;
    cards.forEach(function(c){
      var ok=(!t || c.dataset.q.indexOf(t)>-1)
          && (!s  || has(c.dataset.sector).indexOf(has(s))>-1)
          && (!th || has(c.dataset.threat).indexOf(has(th))>-1)
          && (!so || has(c.dataset.source).indexOf(has(so))>-1)
          && (!sg || (sg==='ioc'   && c.dataset.ioc==='1')
                  || (sg==='actor' && c.dataset.actor==='1')
                  || (sg==='both'  && c.dataset.ioc==='1' && c.dataset.actor==='1'));
      c.hidden=!ok;
      if(ok) shown++;
    });
    groups.forEach(function(g){
      g.hidden=g.querySelectorAll('.dcard:not([hidden])').length===0;
      if(isActive()) g.open=true;
    });
    var act=isActive();
    clr.hidden=!act;
    counter.textContent=act? (shown+' of '+total+' editions') : (total+' editions');
  }
  [q,sec,thr,src,sig].forEach(function(el){
    el.addEventListener('input',apply);
    el.addEventListener('change',apply);
  });
  clr.addEventListener('click',function(){
    q.value=''; sec.value=''; thr.value=''; src.value=''; sig.value='';
    cards.forEach(function(c){ c.hidden=false; });
    groups.forEach(function(g,i){ g.hidden=false; g.open=initial[i]; });
    clr.hidden=true; counter.textContent=total+' editions'; q.focus();
  });
  apply();
})();
</script>"""

# Per-date day-of-week lookup (cache)
_DOW_NAMES=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]
_DOW_CACHE={}
def _dow(datestr):
    if datestr not in _DOW_CACHE:
        try:
            import datetime as _dt
            _DOW_CACHE[datestr]=_DOW_NAMES[_dt.datetime.strptime(datestr,"%Y-%m-%d").weekday()]
        except Exception:
            _DOW_CACHE[datestr]=""
    return _DOW_CACHE[datestr]

def _trunc(s,n=82):
    s=(s or "").strip()
    if len(s)<=n: return s
    return s[:n].rsplit(" ",1)[0]+"…"

# ---------------- Homepage: reporting-activity timeline + collection calendar ----------------
# Two linked, dependency-free graphics that sit directly under Reported Threat
# Activity (requested 2026-09-14; prototypes: ~/Desktop/hermes/interactive-elements/).
# Both are SERVER-RENDERED (inline SVG + a CSS grid of cells) so the numbers are in
# the HTML for crawlers and for readers with JS off; a small inline script adds the
# brush, the linked highlight, severity isolation and tooltips. No library, no fetch,
# no new data source — the day series comes from the same vault DB rows the rest of
# the homepage already reads.
ACTIVITY_HORIZON = 120                       # chart horizon, in digest days
SEV_ORDER = ["Guarded", "Elevated", "Severe", "Critical"]
SEV_CSS = {"Guarded": "sev-guarded", "Elevated": "sev-elevated",
           "Severe": "sev-severe", "Critical": "sev-critical"}
SEV_KEY = {"Guarded": "g", "Elevated": "e", "Severe": "s", "Critical": "c"}
CAL_STEPS = 4                                # heat-ramp steps (d1..d4 + empty)
ACTIVITY_JS = """<script>
(function(){
  var svg = document.getElementById('act-svg');
  if (!svg) return;
  var cols = [].slice.call(svg.querySelectorAll('.act-col'));
  if (!cols.length) return;
  var brush = document.getElementById('act-brush'),
      readout = document.getElementById('act-readout'),
      tip = document.getElementById('act-tip'),
      reset = document.getElementById('act-reset'),
      cells = [].slice.call(document.querySelectorAll('.cal-grid .cal-cell[data-d]')),
      MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'],
      KEYS = ['g','e','s','c'],
      NAMES = ['Guarded','Elevated','Severe','Critical'],
      days = [], idx = {}, n = cols.length, a = 0, b = n - 1,
      on = {g:true,e:true,s:true,c:true}, drag = null, moved = false, dragWasSingle = false;
  function num(v){ var x = parseInt(v, 10); return isNaN(x) ? 0 : x; }
  cols.forEach(function(g, i){
    var o = {d: g.getAttribute('data-d'), i: i};
    KEYS.forEach(function(k){ o[k] = num(g.getAttribute('data-' + k)); });
    o.total = o.g + o.e + o.s + o.c;
    days.push(o); idx[o.d] = i;
  });
  function fmt(iso){ var p = iso.split('-'); return parseInt(p[2],10) + ' ' + MON[parseInt(p[1],10)-1] + ' ' + p[0]; }
  function fmtS(iso){ var p = iso.split('-'); return parseInt(p[2],10) + ' ' + MON[parseInt(p[1],10)-1]; }
  function totals(){
    var t = 0, hi = 0;
    for (var i = a; i <= b; i++){
      for (var j = 0; j < 4; j++){
        if (!on[KEYS[j]]) continue;
        var v = days[i][KEYS[j]];
        t += v;
        if (j >= 2) hi += v;
      }
    }
    return {t: t, hi: hi};
  }
  function paint(){
    var narrow = (b - a) < (n - 1), s = totals();
    for (var i = 0; i < n; i++) cols[i].setAttribute('opacity', (i >= a && i <= b) ? '1' : '0.26');
    if (narrow && brush){
      // position from the columns' own layout boxes (exact under any SVG scaling)
      var sr = svg.getBoundingClientRect(),
          c0 = cols[a].getBoundingClientRect(), c1 = cols[b].getBoundingClientRect(),
          k = 1100 / sr.width;
      brush.setAttribute('x', ((c0.left - sr.left) * k).toFixed(1));
      brush.setAttribute('width', Math.max(1, (c1.right - c0.left) * k).toFixed(1));
      brush.style.display = '';
    } else if (brush){ brush.style.display = 'none'; }
    cells.forEach(function(c){
      var i = idx[c.getAttribute('data-d')], inR = (i >= a && i <= b);
      c.classList.toggle('sel', narrow && inR);
      c.classList.toggle('mute', !inR);
    });
    if (!readout) return;
    if (narrow){
      var pct = s.t ? Math.round(s.hi * 100 / s.t) : 0;
      readout.innerHTML = '<b>' + (b - a + 1) + '</b> ' + ((b - a + 1) === 1 ? 'day' : 'days') +
        ' · ' + fmtS(days[a].d) + (a === b ? '' : ' → ' + fmt(days[b].d)) + ' · <b>' + s.t + '</b> stories' +
        (s.t ? ' · ' + pct + '% Severe or Critical' : '') +
        ' <span class="dim">· press Esc or Reset for the whole archive</span>';
    } else {
      readout.innerHTML = '<b>' + n + '</b> digest days · <b>' + s.t + '</b> stories · ' +
        fmt(days[0].d) + ' → ' + fmt(days[n-1].d) +
        ' · drag to select a window · Esc for the whole archive';
    }
  }
  function showTip(e, d){
    if (!tip) return;
    var o = days[idx[d]], parts = [];
    for (var j = 0; j < 4; j++) if (o[KEYS[j]]) parts.push(NAMES[j] + ' ' + o[KEYS[j]]);
    tip.innerHTML = '<b>' + fmt(d) + '</b>' + o.total + ' stories' +
      (parts.length ? '<div class="tm">' + parts.join(' · ') + '</div>' : '') +
      '<div class="tm">' + (o.total ? 'click to isolate this day' : 'no stories this day') + '</div>';
    tip.style.display = 'block';
    var w = tip.offsetWidth, h = tip.offsetHeight, x = e.clientX + 14, y = e.clientY - h - 12;
    if (x + w > window.innerWidth - 10) x = e.clientX - w - 14;
    if (y < 6) y = e.clientY + 16;
    tip.style.left = x + 'px'; tip.style.top = y + 'px';
  }
  function hideTip(){ if (tip) tip.style.display = 'none'; }
  cols.forEach(function(g){
    g.addEventListener('mousedown', function(e){
      drag = num(g.getAttribute('data-i')); moved = false;
      dragWasSingle = (a === b && a === drag);   // snapshot the pre-click state
      e.preventDefault();
    });
    g.addEventListener('mousemove', function(e){
      var i = num(g.getAttribute('data-i'));
      if (drag === null){ showTip(e, days[i].d); return; }
      if (i !== drag) moved = true;
      a = Math.min(drag, i); b = Math.max(drag, i); paint();
      showTip(e, days[i].d);
    });
    g.addEventListener('mouseleave', hideTip);
  });
  svg.addEventListener('mouseleave', hideTip);
  window.addEventListener('mouseup', function(e){
    if (drag === null) return;
    if (!moved){
      // a plain click isolates that day; clicking the isolated day again returns to the default view
      if (dragWasSingle){ a = 0; b = n - 1; } else { a = b = drag; }
    }
    drag = null; paint();
  });
  svg.addEventListener('keydown', function(e){
    var k = e.key, i = b;
    if (k === 'ArrowRight' || k === 'ArrowLeft'){
      if (a === 0 && b === n - 1){ a = b = (k === 'ArrowRight' ? 0 : n - 1); e.preventDefault(); paint(); return; }
      i = Math.max(0, Math.min(n - 1, b + (k === 'ArrowRight' ? 1 : -1)));
      if (e.shiftKey && i > a){ b = i; } else { a = b = i; }
      e.preventDefault(); paint();
    } else if (k === 'Escape'){ a = 0; b = n - 1; paint(); }
  });
  cells.forEach(function(c){
    var date = c.getAttribute('data-d');
    c.addEventListener('click', function(){
      var i = idx[date];
      if (a === b && a === i){ a = 0; b = n - 1; } else { a = b = i; }
      paint();
    });
    c.addEventListener('keydown', function(e){
      if (e.key === 'Enter' || e.key === ' '){ a = b = idx[date]; paint(); e.preventDefault(); }
    });
  });
  document.querySelectorAll('.act-chip').forEach(function(c){
    c.addEventListener('click', function(){
      var k = c.getAttribute('data-sev').charAt(0).toLowerCase();
      on[k] = !on[k];
      svg.classList.toggle('off-g', !on.g); svg.classList.toggle('off-e', !on.e);
      svg.classList.toggle('off-s', !on.s); svg.classList.toggle('off-c', !on.c);
      c.classList.toggle('off', !on[k]);
      c.setAttribute('aria-pressed', on[k] ? 'true' : 'false');
      paint();
    });
  });
  function restore(){
    a = 0; b = n - 1;
    ['g','e','s','c'].forEach(function(k){ on[k] = true; });
    svg.classList.remove('off-g','off-e','off-s','off-c');
    document.querySelectorAll('.act-chip').forEach(function(c){
      c.classList.remove('off'); c.setAttribute('aria-pressed','true'); });
    paint();
  }
  if (reset) reset.addEventListener('click', function(){ restore(); });
  document.addEventListener('keydown', function(e){
    if (e.key !== 'Escape' || drag !== null) return;
    hideTip();
    if (document.activeElement === svg) return;   // the chart's own Esc is handled above
    restore();
  });
  svg.setAttribute('tabindex', '0');
  paint();
})();
</script>"""

_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

def sev_day_series(stories):
    """[(date, {severity: count}), ...] oldest -> newest; rows with no digest date are skipped."""
    per = {}
    for s in stories:
        d = (s.get("digest_date") or "").strip()
        if not d:
            continue
        band = (s.get("severity_band") or "").strip()
        if band not in SEV_ORDER:
            band = "Guarded"
        per.setdefault(d, {})
        per[d][band] = per[d].get(band, 0) + 1
    return sorted(per.items())

def _sev_total(counts):
    """Stories in a per-day severity dict."""
    return sum(counts.values())

def _sev_line(counts):
    """'Guarded 6 · Elevated 4' — only non-zero bands, in severity order."""
    parts = [f"{b} {counts[b]}" for b in SEV_ORDER if counts.get(b)]
    return " · ".join(parts) if parts else "no stories"

def _cal_class(total, mx):
    if not total:
        return "cal-cell"
    step = 1 + min(CAL_STEPS - 1, int((total / float(mx)) * CAL_STEPS))
    return f"cal-cell d{step}"

def _activity_timeline(series):
    """Brushable stacked-severity column chart + the non-JS table fallback."""
    n = len(series)
    W, H, L, R, T, B = 1100, 260, 38, 12, 14, 30
    pw, ph = W - L - R, H - T - B
    colw = pw / float(n or 1)
    totals = [_sev_total(c) for _, c in series]
    mx = max(totals) if totals else 1
    def y(v):
        return T + (1 - v / float(mx)) * ph
    out = [f'<svg id="act-svg" viewBox="0 0 {W} {H}" width="100%" preserveAspectRatio="xMidYMid meet" role="img" '
           f'aria-label="Daily story volume by severity, {n} digest days from {series[0][0]} to {series[-1][0]}. '
           f'Drag across the chart to select a date window; a table of the same figures follows the chart.">']
    for v in (0, int(round(mx / 2.0)), mx):
        out.append(f'<line class="act-grid" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                   f'<text class="act-axis" x="{L - 7}" y="{y(v) + 3.5:.1f}" text-anchor="end">{v}</text>')
    for i, (d, counts) in enumerate(series):
        run = 0.0
        bars = []
        for b in SEV_ORDER:
            c = counts.get(b, 0)
            if not c:
                continue
            prev = run                    # cumulative BEFORE this band — y() decreases as volume grows
            y2, run = y(run + c), run + c
            h = max(1.0, y(prev) - y2)
            bars.append(f'<rect class="{SEV_CSS[b]}" x="{L + i * colw + 0.6:.1f}" y="{y2:.1f}" '
                        f'width="{max(0.8, colw - 1.2):.1f}" height="{h:.1f}" rx="1"/>')
        attrs = " ".join(f'data-{SEV_KEY[b]}="{counts.get(b, 0)}"' for b in SEV_ORDER)
        out.append(f'<g class="act-col" data-d="{d}" data-i="{i}" {attrs} role="listitem">'
                   f'<rect x="{L + i * colw:.1f}" y="{T}" width="{colw:.1f}" height="{ph}" '
                   f'fill="transparent"/><title>{d}: {_sev_line(counts)}</title>{"".join(bars)}</g>')
        if i % 7 == 0 or i == n - 1:
            lbl = f"{int(d[8:10])} {_MON[int(d[5:7]) - 1]}"
            out.append(f'<text class="act-axis" x="{L + i * colw + colw / 2:.1f}" y="{H - 9}" '
                       f'text-anchor="middle">{lbl}</text>')
    out.append(f'<rect id="act-brush" class="act-brush" x="{L}" y="{T}" width="{pw}" height="{ph}" '
               f'pointer-events="none" style="display:none"/>')
    out.append('</svg>')
    # non-JS / screen-reader fallback: the same figures as a real table
    rows = "".join(
        f'<tr><td>{d}</td><td>{_sev_total(c)}</td>'
        + "".join(f'<td>{c.get(b, 0)}</td>' for b in SEV_ORDER) + '</tr>'
        for d, c in reversed(series))
    out.append('<details class="act-table"><summary>View this timeline as a table (accessible fallback)</summary>'
               '<div class="act-tablewrap"><table><thead><tr><th>Digest day</th><th>Stories</th>'
               + "".join(f'<th>{b}</th>' for b in SEV_ORDER)
               + f'</tr></thead><tbody>{rows}</tbody></table></div></details>')
    return "".join(out)

def _activity_calendar(series):
    """Collection heat calendar: one cell per digest day, shaded by volume."""
    totals = {d: _sev_total(c) for d, c in series}
    mx = max(totals.values()) if totals else 1
    from datetime import date as _d
    lead = _d.fromisoformat(series[0][0]).weekday() if series else 0
    cells = ['<div class="cal-cell cal-lead" aria-hidden="true"></div>'] * lead
    for d, counts in series:
        t = totals[d]
        cells.append(f'<div class="{_cal_class(t, mx)}" data-d="{d}" data-t="{t}" '
                     f'role="button" tabindex="0" aria-label="{d}: {t} stories" '
                     f'title="{d} · {t} stories"></div>')
    # month labels: keyed to the grid COLUMN each month first appears in (7 rows/column)
    labels, seen = {}, set()
    for i, (d, _c) in enumerate(series):
        mon = d[5:7]
        if mon in seen:
            continue
        seen.add(mon)
        col = (i + lead) // 7
        if col not in labels:
            labels[col] = _MON[int(mon) - 1]
    ncol = (len(series) + lead + 6) // 7
    mons = "".join(f'<span style="width:18px;flex:0 0 18px">{labels.get(c, "")}</span>' for c in range(ncol))
    mons += '<span class="cal-scale">fewer</span>'
    mons += "".join(f'<span class="cal-sw d{q}"></span>' for q in range(1, CAL_STEPS + 1))
    mons += '<span class="cal-scale">more</span>'
    dows = "".join(f"<div>{x[0]}</div>" for x in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))
    return (f'<div class="cal-months">{mons}</div>'
            f'<div class="cal-body"><div class="cal-dows">{dows}</div>'
            f'<div class="cal-grid">{"".join(cells)}</div></div>'
            f'<div class="cal-note">{len(series)} digest days · one cell per day, shaded by story volume · '
            f'click a day to isolate it on the timeline above</div>')

def activity_section_html(stories):
    """The whole 'Reporting Activity' section (timeline + calendar, one shared brush).
    Returns '' on any failure so a bad dataset can never break the homepage build."""
    try:
        series = sev_day_series(stories)[-ACTIVITY_HORIZON:]
        if not series:
            return ""
        n = len(series)
        first, last = series[0][0], series[-1][0]
        tot = sum(_sev_total(c) for _, c in series)
        chips = "".join(
            f'<button type="button" class="act-chip" data-sev="{b}" aria-pressed="true">'
            f'<span class="dot {SEV_CSS[b]}"></span>{b}</button>' for b in SEV_ORDER)
        return f'''
<div class="section" id="reporting-activity">
<div class="sec-head"><h2><span class="bar"></span>Reporting Activity</h2>
<a class="seeall" href="daily/">Browse the archive →</a></div>
<div class="act-intro">Every digest day's story volume, stacked by severity band — the raw counts behind the
rolling index above. Drag across the chart to select a window, hover a day for its breakdown, or click a
day (or a calendar cell) to isolate it. Full figures in the table under the chart.</div>
<div class="act-wrap">
  <div class="act-bar">
    <div class="act-readout" id="act-readout" aria-live="polite">
      <b>{n}</b> digest days · <b>{tot}</b> stories · {first} → {last} ·
      drag to select a window · Esc for the whole archive
    </div>
    <div class="act-tools">
      <span class="act-legend" role="group" aria-label="Severity bands shown">{chips}</span>
      <button type="button" class="act-reset" id="act-reset">Reset</button>
    </div>
  </div>
  {_activity_timeline(series)}
  <div class="act-sub"><h3>Collection calendar</h3>
    <span>the whole archive at a glance — volume per digest day</span></div>
  {_activity_calendar(series)}
</div>
<div class="act-tip" id="act-tip" role="tooltip"></div>
{ACTIVITY_JS}
</div>'''
    except Exception as e:                       # never break the homepage build
        print(f"[activity] section skipped: {e}")
        return ""

def build_index(stories):
    daily=os.path.join(VAULT,"Cyber Digest","Daily")
    days=[]
    for month in sorted(os.listdir(daily)):
        mpath=os.path.join(daily,month)
        if not os.path.isdir(mpath): continue
        for fn in os.listdir(mpath):
            if fn.startswith("Cyber-Digest-") and fn.endswith(".md"):
                d=fn.replace("Cyber-Digest-","").replace(".md","")
                days.append((d,month))
    days.sort(reverse=True)
    monthly=os.path.join(VAULT,"Cyber Digest","Monthly")
    months=[]
    for fn in os.listdir(monthly):
        if fn.startswith("Cyber-Digest-Monthly-") and fn.endswith(".md"):
            months.append(fn.replace("Cyber-Digest-Monthly-","").replace(".md",""))
        elif fn.startswith("Brief-") and fn.endswith(".md"):
            months.append(fn.replace("Brief-","").replace(".md",""))
    months=sorted(set(months),reverse=True)

    n_stories=len(stories)
    sectors={}
    threats={}
    for s in stories:
        sectors[s.get("sector")]=sectors.get(s.get("sector"),0)+1
        threats[s.get("threat_type")]=threats.get(s.get("threat_type"),0)+1
    top_sectors=sorted(sectors.items(),key=lambda x:-x[1])[:6]
    top_threats=sorted(threats.items(),key=lambda x:-x[1])[:6]
    sources=set(s.get("source_name") for s in stories if s.get("source_name"))
    # DIRECT AU/NZ only, matching the daily-card tiles (see daily_agg()). Score 3
    # is the Five Eyes bucket and is excluded, so this stat cannot drift from the
    # per-day cards.
    anzi=[s for s in stories if (s.get("anz_relevance") or 0)>=4]

    # Per-day aggregation (shared with the Daily archive page) keyed by digest_date
    dag=daily_agg()

    # latest digest card
    if months:
        latest_mo=months[0]
        mo_link=f"monthly/{latest_mo}.html"
    else: latest_mo=None; mo_link="#"
    latest_daily_card=""
    latest_cta=""
    if days:
        d,month=days[0]
        la=dag.get(d,{})
        ln=la.get("count") or 0
        try:
            latest_date=datetime.strptime(d,"%Y-%m-%d")
            latest_date_label=latest_date.strftime("%d %b").lstrip("0")
            latest_date_badge=(f'<div class="daily-date" aria-label="{latest_date.strftime("%-d %B %Y")}">'
                               f'<span>{latest_date.strftime("%b").upper()}</span><b>{latest_date.strftime("%d")}</b></div>')
        except ValueError:
            latest_date_label=d
            latest_date_badge='<div class="daily-date" aria-hidden="true">📅</div>'
        latest_cta=(f'<div class="cta-row"><a class="btn" href="daily/{d}.html">'
                    f'Read the latest digest — {latest_date_label} &rarr;</a>'
                    f'<a class="btn ghost" href="stories.html">Browse {n_stories} stories</a></div>')
        latest_daily_card=f'''<a class="card card-daily-feature" href="daily/{d}.html">
        <div style="display:flex;align-items:flex-start;gap:14px">
          {latest_date_badge}
          <div style="flex:1;min-width:0"><h3>Latest Daily</h3><div class="meta">{d} · {ln} {"story" if ln==1 else "stories"}</div></div>
          <span class="tag cyan">latest</span>
        </div>
        <p class="daily-theme">{_trunc(la.get("top") or "Full sector-by-sector roundup with source reliability indexing and executive summary.")}</p>
        <span class="go">Read →</span></a>'''

    def _tag_badges(items, tagmap):
        if not items: return ""
        return '<div style="display:flex;gap:4px;flex-wrap:wrap;margin:6px 0 0">'+"".join(
            f'<span class="tag {tagmap.get(k,"blue")}" style="font-size:11px">{k} {v}</span>' for k,v in items)+"</div>"

    def _daily_card(d,month):
        a=dag.get(d)
        if not a: a={"count":0,"top":None,"sectors":[],"threats":[],"sources":[],"tier1":0,"anz":0}
        n=a["count"]
        tag=f'<span class="tag green">{n} {"story" if n==1 else "stories"}</span>' if n else ""
        theme=f'<p class="daily-theme">{_trunc(a["top"])}</p>' if a.get("top") else ""
        stats=[]
        if a["sectors"]: stats.append(f'🏷️ {a["sectors"][0][0]}')
        if a["threats"]: stats.append(f'⚠️ {a["threats"][0][0]}')
        if a["sources"]: stats.append(f'📡 {a["sources"][0][0]}')
        if a["tier1"]: stats.append(f'🟥 {a["tier1"]} tier-1')
        if a["anz"]: stats.append(f'🇦🇺 {a["anz"]} ANZ')
        stats_line=f'<div style="font-size:12px;color:var(--text-dim);margin:5px 0 0;line-height:1.4">{" · ".join(stats)}</div>' if stats else ""
        return f'''<a class="card" href="daily/{d}.html">
          <div style="display:flex;align-items:flex-start;gap:12px">
            <div class="dailynum">{_dow(d)}<span>{d[8:10]}</span></div>
            <div style="flex:1;min-width:0"><h3>{d}</h3><div class="meta">{month} 2026</div></div>
            {tag}
          </div>
          {theme}
          {stats_line}
          {_tag_badges(a["sectors"], SECTOR_TAG)}
          <span class="go" style="margin-top:8px">Read →</span>
        </a>'''

    dailylist="".join(_daily_card(d,month) for d,month in days[:12])

    seccards="".join(
        f'<a class="card" href="stories.html?sector={esc(k)}"><h3>{_sector_icon_img(k)} {esc(k)}</h3><span class="tag {SECTOR_TAG.get(k,"blue")}">{v} stories</span><span class="go">Browse →</span></a>'
        for k,v in top_sectors)
    threatcards="".join(
        f'<a class="card" href="stories.html?threat={esc(thr)}"><h3>{esc(thr)}</h3><span class="tag {THREAT_TAG.get(thr,"blue")}">{v}</span><span class="go">Explore →</span></a>'
        for thr,v in top_threats)

    # Build rich monthly cards with full metadata from markdown
    month_cards = []
    for m in months:
        d = parse_monthly_md(m)
        tag_cls = "amber" if d["is_partial"] else "green"
        tag_lbl = "Partial" if d["is_partial"] else "Full month"
        label = f"{d['story_count']} {'story' if d['story_count'] == 1 else 'stories'}" if d["story_count"] else ""

        # Stats line
        stats_parts = []
        if d["digest_days"]: stats_parts.append(f"📆 {d['digest_days']} {'day' if d['digest_days'] == 1 else 'days'}")
        if d["source_count"]: stats_parts.append(f"📡 {d['source_count']} {'source' if d['source_count'] == 1 else 'sources'}")
        if d["sector_count"]: stats_parts.append(f"🏷️ {d['sector_count']} {'sector' if d['sector_count'] == 1 else 'sectors'}")
        if d["anz_direct"]: stats_parts.append(f"🇦🇺 {d['anz_direct']} AU/NZ")
        if d["raw_stories"]: stats_parts.append(f"📥 {d['raw_stories']} raw")
        stats_line = " · ".join(stats_parts) if stats_parts else ""

        # Source diversity warning
        div_warn = ""
        if d["source_div_pct"]:
            pct = d["source_div_pct"]
            if pct >= 40:
                div_warn = f'<span class="tag red" style="font-size:11px">🚩 {pct}% concentration</span>'
            elif pct >= 35:
                div_warn = f'<span class="tag amber" style="font-size:11px">⚠️ {pct}% concentration</span>'
            else:
                div_warn = f'<span class="tag blue" style="font-size:11px">📊 {pct}% top source</span>'

        # Top sectors badges
        sec_badges = ""
        if d["top3_sectors"]:
            badges = []
            for name, count in d["top3_sectors"]:
                cls = SECTOR_TAG.get(name, "blue")
                badges.append(f'<span class="tag {cls}" style="font-size:11px">{_sector_icon_img(name)} {count}</span>')
            sec_badges = '<div style="display:flex;gap:4px;flex-wrap:wrap;margin:4px 0 0">' + "".join(badges) + "</div>"

        # Top threats badges
        thr_badges = ""
        if d["top3_threats"]:
            badges = []
            for name, count in d["top3_threats"]:
                cls = THREAT_TAG.get(name, "blue")
                badges.append(f'<span class="tag {cls}" style="font-size:11px">{name} {count}</span>')
            thr_badges = '<div style="display:flex;gap:4px;flex-wrap:wrap;margin:4px 0 0">' + "".join(badges) + "</div>"

        # Spotlight / Story of Month line
        feature = ""
        if d["story_of_month"]:
            s = esc(d["story_of_month"])
            feature = f'<div style="font-size:12.5px;color:var(--text-muted);margin:4px 0 0;line-height:1.4">🏆 <strong style="color:var(--text)">Story of month:</strong> {s}</div>'
        elif d["spotlight_title"]:
            s = esc(d["spotlight_title"])
            feature = f'<div style="font-size:12.5px;color:var(--text-muted);margin:4px 0 0;line-height:1.4">🔦 <strong style="color:var(--text)">Spotlight:</strong> {s}</div>'

        # Fact-check summary
        fc_line = ""
        if d["fact_confirmed"] or d["fact_unverifiable"]:
            fc_line = f'<div style="font-size:12px;color:var(--text-dim);margin:4px 0 0">✅ Fact-check: {d["fact_confirmed"]} confirmed · 🟡 {d["fact_unverifiable"]} unverifiable'
            if d["fact_contradicted"]:
                fc_line += f' · ❌ {d["fact_contradicted"]} contradicted'
            fc_line += "</div>"

        card = f'''<a class="card card-monthly" href="monthly/{m}.html">
          {f'<img class="mcover" src="assets/img/monthly-{m}.png" alt="" loading="lazy">' if os.path.exists(os.path.join(ROOT,"assets","img",f"monthly-{m}.png")) else ""}
          <div style="display:flex;align-items:flex-start;gap:14px">
            <div style="font-size:2.2rem;line-height:1;flex-shrink:0;margin-top:2px">📅</div>
            <div style="flex:1;min-width:0">
              <h3>Monthly · {m}</h3>
              <div class="meta">{d["date_range"]} · {label}</div>
            </div>
            <span class="tag {tag_cls}" style="flex-shrink:0;margin-top:2px">{tag_lbl}</span>
          </div>
          {f'<p class="card-summary">{esc(d["blurb"])}</p>' if d["blurb"] else ""}
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:4px 0 0;font-size:12px;color:var(--text-dim)">{stats_line}</div>
          {sec_badges}
          {thr_badges}
          {feature}
          {fc_line}
          <span class="go" style="margin-top:8px">Open →</span>
        </a>'''
        month_cards.append(card)
    monthlist = "".join(month_cards)

    # Reports section on homepage (rich cards linking to /reports/)
    rpt_cards = []
    for r in _reports_load():
        rninc = sum(len(s.get("incidents", [])) for s in r.get("sectors", []))
        rnsec = len(r.get("sectors", []))
        rpt_cards.append(
            '<a class="card" href="reports/' + esc(r["_slug"]) + '.html">'
            '<div style="display:flex;align-items:flex-start;gap:14px">'
            '<div style="font-size:2.2rem;line-height:1;flex-shrink:0;margin-top:2px">📑</div>'
            '<div style="flex:1;min-width:0"><h3>' + esc(r["report_title"]) + '</h3>'
            '<div class="meta">' + esc(r.get("period", "")) + ' · ' + str(rnsec) + ' sectors · ' + str(rninc) + ' incidents</div></div>'
            '<span class="tag blue" style="flex-shrink:0;margin-top:2px">Report</span></div>'
            '<p class="card-summary">' + esc(r.get("subtitle", "")) + '</p>'
            '<span class="go">Open →</span></a>'
        )
    rptsec = ('<div class="section"><h2><span class="bar"></span>Reports</h2>'
              '<div class="grid cards grid-monthly">' + "".join(rpt_cards) + '</div></div>') if rpt_cards else ""

    # Dossiers: full-length briefings, surfaced on the homepage because they are
    # the deepest thing on the site and the least discoverable by navigation.
    dossiers = [b for b in _briefings_load()
                if str(b["fm"].get("kind", "")).strip().lower() != "evidence review"][:3]
    if dossiers:
        dcards = []
        for b in dossiers:
            fm = b["fm"]
            bits = [fm.get("date", "")]
            if fm.get("words"):
                bits.append(f"{fm['words']} words")
            if fm.get("sources"):
                bits.append(f"{fm['sources']} sources")
            dcards.append(
                '<a class="card" href="briefings/' + esc(b["slug"]) + '.html">'
                '<h3>' + esc(fm.get("title") or b["slug"]) + '</h3>'
                '<span class="tag blue">dossier</span>'
                '<p class="card-summary">' + esc(fm.get("subtitle", "")) + '</p>'
                '<span class="go">Read \u2192</span></a>')
        dossier_shelf = ('<div class="section"><div class="sec-head">'
                         '<h2><span class="bar"></span>Dossiers</h2>'
                         '<a class="seeall" href="briefings/index.html">All briefings \u2192</a></div>'
                         '<div class="grid cards grid-monthly">' + "".join(dcards) + '</div></div>')
    else:
        dossier_shelf = ""

    # Homepage 3D globe teaser (interactive mini-globe -> full globe.html)
    home_globe = ""
    try:
        home_globe = open(os.path.join(ROOT, "templates", "home-globe.html"),
                          encoding="utf-8").read()
    except OSError:
        print("⚠️ templates/home-globe.html missing; homepage globe skipped")

    activity_section = activity_section_html(stories)

    html= head("Cyber Digest — Home","index.html")+f'''
<div class="hero"><div class="kicker">// independent security intelligence</div>
<h1>Cyber <span class="accent">Digest</span></h1>
<p class="sub">A curated, sector-by-sector roundup of global cybersecurity developments with source-reliability indexing, Australian &amp; New Zealand context, and a searchable knowledge base of every story we've covered.</p>
{latest_cta}</div>

<div class="stats">
<div class="stat"><span class="num">{n_stories}</span><span class="lbl">Stories</span></div>
<div class="stat"><span class="num">{len(days)}</span><span class="lbl">Daily</span></div>
<div class="stat"><span class="num">{len(months)}</span><span class="lbl">Monthly</span></div>
<div class="stat"><span class="num">{len(sources)}</span><span class="lbl">Sources</span></div>
<div class="stat"><span class="num">{len(anzi)}</span><span class="lbl">AU/NZ</span></div>
</div>

<div class="section"><h2><span class="bar"></span>Latest</h2><div class="grid cards">
{latest_daily_card}
<a class="card" href="stories.html"><h3>Story Database</h3><span class="tag blue">searchable</span><p>Filter {n_stories} stories by sector, threat type, geography, AU/NZ relevance and date.</p><span class="go">Browse →</span></a>
<a class="card" href="wiki/index.html"><h3>Cyber Wiki</h3><span class="tag purple">{len(scan_wiki()[0].get('incidents',{}))} pages</span><p>Entities, threat actors, incidents, CVEs and concepts linked from every digest.</p><span class="go">Open →</span></a>
</div></div>

{home_globe}

<div class="section"><h2><span class="bar"></span>Monthly Editions</h2><div class="grid cards grid-monthly">{monthlist}</div></div>

{threat_panel_html()}

{activity_section}

{rptsec}

{dossier_shelf}

<div class="section"><div class="sec-head"><h2><span class="bar"></span>Top Sectors</h2><a class="seeall" href="stories.html">See all →</a></div><div class="grid cards">{seccards}</div></div>
<div class="section"><div class="sec-head"><h2><span class="bar"></span>Top Threat Types</h2><a class="seeall" href="stories.html">See all →</a></div><div class="grid cards">{threatcards}</div></div>

<div class="section"><h2><span class="bar"></span>Daily Editions</h2><div class="grid cards">{dailylist}</div></div>
'''+ foot()
    os.makedirs(DOCS,exist_ok=True)
    open(os.path.join(DOCS,"index.html"),"w",encoding="utf-8").write(html)
    return days, months

# ── IoC family badge (shared rule with the daily generator) ────────────────
# The MATCHING RULE lives in the Cyber Digest project (`ioc_family_match.py`) so
# the daily pages, the Story DB and the wiki apply ONE rule — a family-name match
# is a claim, and two implementations would drift. Degrades to "no badge" when
# the project or its archive is absent, so a site build never fails on it.
_IOC_MATCH = None


def _ioc_matcher():
    global _IOC_MATCH
    if _IOC_MATCH is None:
        try:
            sys.path.insert(0, os.path.expanduser("~/Desktop/Hermes/Cyber Digest/scripts"))
            import ioc_family_match as _m
            _IOC_MATCH = _m
        except Exception as err:
            print(f"\u26a0\ufe0f  ioc_family_match unavailable ({err}); IoC badges skipped")
            _IOC_MATCH = False
    return _IOC_MATCH or None


def ioc_for(text):
    """{"label","tip"} for the top family match, or None. NAME and COUNT only —
    never an indicator value, never a link."""
    m = _ioc_matcher()
    if not m or not text:
        return None
    hit = m.primary(text)
    if not hit:
        return None
    display, count, extra = hit
    return {"label": (display if not extra else f"{display} +{extra}"),
            "tip": m.tooltip(display, count)}


def _ioc_details(text):
    """Pre-rendered defanged indicator block for the Story DB. Rendered here, not
    in JS, so the markup AND the defanging stay in one place (ioc_family_match).
    Inserted raw by the client, so it MUST come from the shared renderer, which
    escapes every value."""
    m = _ioc_matcher()
    if not m or not text:
        return ""
    try:
        return m.indicator_details_html(text)
    except Exception:
        return ""


def build_stories(stories):
    page_data=[{"date":s["digest_date"],"headline":s["headline"],"sector":s["sector"],
        "summary":s["summary"],"source":s["source_name"],"url":s["source_url"],
        "tier":s.get("reliability_tier"),"tier_label":s.get("tier_label"),
        "story_date":s.get("story_date"),"threat":s.get("threat_type"),
        "geo":s.get("geo_region"),"anz":s.get("anz_relevance") or 0,
        "score":s.get("score") or 0,
        "severity":s.get("severity_band") or "","urgency":s.get("urgency_status") or "",
        "confidence":s.get("confidence_label") or "",
        "ioc":ioc_for(((s.get("headline") or "")+" "+(s.get("summary") or ""))),
        "ioc_html":_ioc_details(((s.get("headline") or "")+" "+(s.get("summary") or "")))} for s in stories]
    # write data json for client-side filtering
    os.makedirs(os.path.join(DOCS,"data"),exist_ok=True)
    open(os.path.join(DOCS,"data","stories.json"),"w",encoding="utf-8").write(json.dumps(page_data))
    sectors=sorted({s["sector"] for s in page_data})
    threats=sorted({s["threat"] for s in page_data if s["threat"]})
    geos=sorted({s["geo"] for s in page_data if s["geo"]})
    def opt(v): return f'<option value="{esc(v)}">{esc(v)}</option>'
    sectors_opts="".join(opt(v) for v in sectors)
    threats_opts="".join(opt(v) for v in threats)
    geos_opts="".join(opt(v) for v in geos)

    # JS is a PLAIN string (not f-string) — data injected via tokens
    js_template = r"""<script>
const DATA = __DATA__;
const SECTOR_TAG = __SECTOR_TAG__;
const THREAT_TAG = __THREAT_TAG__;
const SEV_CLS = __SEV_CLS__;
const URG_CLS = __URG_CLS__;
const CONF_CLS = __CONF_CLS__;
function tiercol(t){return t<=1?"green":t===2?"cyan":t===3?"amber":"red";}
function esc(s){const d=document.createElement('div');d.textContent=(s==null?'':String(s));return d.innerHTML;}
function tokSearch(q){
 const t=[];let i=0;
 while(i<q.length){
  const c=q[i];
  if(/\s/.test(c)){i++;continue;}
  if(c==='('||c===')'){t.push({p:c});i++;continue;}
  if(c==='"'){let j=i+1,s='';while(j<q.length&&q[j]!=='"'){s+=q[j];j++;}t.push({phrase:s.toLowerCase()});i=j+1;continue;}
  let j=i,s='';
  while(j<q.length&&!/\s/.test(q[j])&&q[j]!=='('&&q[j]!==')'){s+=q[j];j++;}
  i=j;const lc=s.toLowerCase();
  if(lc==='or'||lc==='and')t.push({op:lc});else t.push({word:lc});
 }
 return t;
}
function buildMatcher(q){
 q=(q||'').trim();if(!q)return null;
 const t=tokSearch(q);let pos=0;
 function parseOr(){
  const parts=[];let f=parseAnd();if(f)parts.push(f);
  while(pos<t.length&&t[pos].op==='or'){pos++;const r=parseAnd();if(r)parts.push(r);}
  if(!parts.length)return()=>true;
  if(parts.length===1)return parts[0];
  return h=>parts.some(f=>f(h));
 }
 function parseAnd(){
  const terms=[];
  while(pos<t.length){
   const x=t[pos];
   if(x.p===')')break;
   if(x.op==='and'){pos++;continue;}
   if(x.op==='or')break;
   pos++;
   if(x.p==='('){terms.push(parseOr());if(t[pos]&&t[pos].p===')')pos++;continue;}
   if(x.phrase!==undefined){const P=x.phrase;terms.push(h=>h.includes(P));continue;}
   let w=x.word;
   if(w.startsWith('-')){
    w=w.slice(1);if(w)terms.push(h=>!h.includes(w));
   }else if(w){terms.push(h=>h.includes(w));}
  }
  if(!terms.length)return null;
  if(terms.length===1)return terms[0];
  return h=>terms.every(f=>f(h));
 }
 return parseOr();
}
function render(){
 const q=(document.getElementById('q').value||'');
 const matcher=buildMatcher(q);
 const sec=document.getElementById('fsector').value;
 const thr=document.getElementById('fthreat').value;
 const geo=document.getElementById('fgeo').value;
 const anz=document.getElementById('fanz').value;
 const fsev=document.getElementById('fsev').value;
 let rows=DATA.filter(s=>{
   if(matcher && !matcher((s.headline+' '+s.summary+' '+s.source).toLowerCase())) return false;
   if(sec && s.sector!==sec) return false;
   if(thr && s.threat!==thr) return false;
   if(geo && s.geo!==geo) return false;
   if(anz && !(anz==='1'? (s.anz>=1): (s.anz===+anz))) return false;
   if(fsev && s.severity!==fsev) return false;
   return true;
 });
 const n=rows.length;
 document.getElementById('count').textContent=n+' of '+DATA.length+' stories';
 let html='';
 rows.forEach(s=>{
   const sectag=SECTOR_TAG[s.sector]||'blue', ttag=THREAT_TAG[s.threat]||'blue';
   const sevcls=SEV_CLS[s.severity]||'blue', urgcls=URG_CLS[s.urgency]||'blue', conff=CONF_CLS[s.confidence]||'amber';
   const sevtag=(s.severity&&s.severity!=='')?('<span class="tag '+sevcls+'" title="Severity">'+esc(s.severity)+'</span>'):'';
   const urgtag=(s.urgency&&s.urgency!=='')?('<span class="tag '+urgcls+'" title="Exploitation status">'+esc(s.urgency)+'</span>'):'';
   const conftag=(s.confidence&&s.confidence!=='')?('<span class="tag '+conff+'" title="Confidence">'+esc(s.confidence)+'</span>'):'';
   const tiershow=s.tier_label?('<span class="tag '+tiercol(s.tier)+'">Tier '+s.tier+' · '+esc(s.tier_label)+'</span>'):'';
   const anzdot=s.anz>=4?'<span class="tag red">AU/NZ</span>':s.anz>=3?'<span class="tag amber">ANZ</span>':'';
   const sem=s.geo?('<span class="meta" style="color:var(--text-dim)">'+esc(s.date)+' · '+esc(s.geo)+'</span>'):('<span class="meta" style="color:var(--text-dim)">'+esc(s.date)+'</span>');
   const ioctag=(s.ioc&&s.ioc.label)?('<span class="tag ioc" title="'+esc(s.ioc.tip)+'">🎯 IOCs · '+esc(s.ioc.label)+'</span>'):'';
   const src=s.url?('<a href="'+esc(s.url)+'" target="_blank" rel="noopener">'+esc(s.source)+'</a>'):(esc(s.source||''));
   const tcl='tier'+((s.tier==null||s.tier>3)?0:s.tier);
   const hlink=s.url?'<a href="'+esc(s.url)+'" target="_blank" rel="noopener" class="st-link">'+esc(s.headline)+'</a>':esc(s.headline);
   html+='<div class="story '+tcl+'"><div class="row1">'
     +'<span class="tag '+sectag+'">'+esc(s.sector)+'</span>'
     +'<span class="tag '+ttag+'">'+esc(s.threat)+'</span>'
     +'<span class="tag sep">·</span>'
     +sevtag+urgtag+conftag+ioctag
     +'<span class="tag sep">·</span>'
     +tiershow+anzdot+sem
     +'</div><h3>'+hlink+'</h3>'
     +'<div class="sum clamp">'+esc(s.summary)+'</div>'
     +'<div class="srcline">Source: '+src+' · ANZ '+s.anz+'/5</div>'
     +(s.ioc_html||'')+'</div>';
 });
 document.getElementById('results').innerHTML=html || '<div class="empty">No stories match your filters.</div>';
 document.querySelectorAll('.sum.clamp').forEach(el=>{
   if(el.scrollHeight>el.clientHeight) el.classList.add('hasmore');
   el.addEventListener('click',function(){this.classList.toggle('expanded');});
 });
}
['q','fsector','fthreat','fgeo','fanz','fsev'].forEach(id=>{
const el=document.getElementById(id); if(el) el.addEventListener('input',render);
});
const p=new URLSearchParams(location.search);
if(p.get('sector')) document.getElementById('fsector').value=p.get('sector');
if(p.get('threat')) document.getElementById('fthreat').value=p.get('threat');
if(p.get('severity')) document.getElementById('fsev').value=p.get('severity');
render();
</script>"""
    js = (js_template
          .replace("__DATA__", json.dumps(page_data))
          .replace("__SECTOR_TAG__", json.dumps(SECTOR_TAG))
          .replace("__THREAT_TAG__", json.dumps(THREAT_TAG))
          .replace("__SEV_CLS__", json.dumps(SEV_CLS))
          .replace("__URG_CLS__", json.dumps(URG_CLS))
          .replace("__CONF_CLS__", json.dumps(CONF_CLS)))

    html_top = head("Story Database","stories.html")+f'''
<div class="hero hero-band"><div class="kicker">// searchable archive</div><h1>Story <span class="accent">Database</span></h1>
<p class="sub">{len(page_data)} stories across all daily digests, each rated for severity, exploitation status and confidence. Filter by keyword, sector, threat type, geography or Australian/NZ relevance (ANZ score 0–5: 5 = direct AU/NZ impact).</p></div>
<div class="filters">
<input type="text" id="q" placeholder="Search stories\u2026">
<select id="fsector"><option value="">All sectors</option>{sectors_opts}</select>
<select id="fthreat"><option value="">All threat types</option>{threats_opts}</select>
<select id="fgeo"><option value="">All regions</option>{geos_opts}</select>
<select id="fanz"><option value="">ANZ relevance</option><option value="5">5 \u00b7 Direct AU/NZ</option><option value="4">4 \u00b7 AU regulation</option><option value="3">3 \u00b7 Five Eyes</option><option value="1">1+ \u00b7 Any</option></select>
<select id="fsev"><option value="">Severity</option><option value="Critical">Critical</option><option value="Severe">Severe</option><option value="Elevated">Elevated</option><option value="Guarded">Guarded</option><option value="Low">Low</option></select>
<button id="btn-fiveeyes" class="tag red" style="cursor:pointer;border:none;font-size:13px;padding:6px 12px" onclick="document.getElementById('fanz').value='3';render()">\U0001F1E6\U0001F1FA Five Eyes</button>
</div>
<div class="legend" id="count"></div>
<div class="srcline" style="margin:0 0 14px;font-size:12px;color:var(--text-dim)">Boolean search: space = <code>AND</code> &middot; <code>OR</code> &middot; <code>-word</code> excludes &middot; <code>&quot;exact phrase&quot;</code> &middot; <code>( )</code> group</div>
<div id="results"></div>
'''
    html = html_top + js + foot()
    open(os.path.join(DOCS,"stories.html"),"w",encoding="utf-8").write(html)

_DAILY_RENDER = None


def _daily_render(date, out):
    """Render one daily edition in-process via daily-html.py's render().

    This used to be an `os.system` per edition: 77 fresh interpreters, each
    re-reading the CVE-severity table, loading the actor registry and parsing
    the 67 KB template — ~30 s of a 43 s build, and its single largest cost.
    daily-html.py's render() is safe to reuse across dates (its module caches
    are date-independent; the one date-keyed lookup queries fresh), so import
    it once and loop.

    Returns False on failure so build_daily keeps its per-edition fallback.
    """
    global _DAILY_RENDER
    if _DAILY_RENDER is None:
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "daily_html_render", os.path.join(NASSP, "daily-html.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _DAILY_RENDER = mod.render
        except Exception as e:
            print(f"[daily] in-process renderer unavailable ({e}); using subprocess")
            _DAILY_RENDER = False
    if _DAILY_RENDER is False:
        # Fallback only if the in-process import fails. Argument list, not a
        # shell string: these paths are internal (NASSP/DOCS), but there is no
        # reason to route them through a shell.
        import subprocess
        return subprocess.run(
            [sys.executable, os.path.join(NASSP, "daily-html.py"),
             "--date", date, "--out", out, "--no-vault"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    try:
        return bool(_DAILY_RENDER(date, out=out, no_vault=True, quiet=True))
    except Exception as e:
        print(f"[daily] render failed for {date}: {e}")
        return False


def build_daily(days):
    os.makedirs(os.path.join(DOCS,"daily"),exist_ok=True)
    daily_src=os.path.join(VAULT,"Cyber Digest","Daily")
    for d,month in days:
        mdpath=os.path.join(daily_src,month,f"Cyber-Digest-{d}.md")
        out=os.path.join(DOCS,"daily",f"{d}.html")
        # reuse daily-html.py generator for faithful rendering — in-process, so
        # the per-edition registry/template/CVE-map setup is paid once per build
        ok=_daily_render(d, out)
        if ok and os.path.exists(out):
            # the daily template ships its own stale nav copy — swap in the
            # shared nav (same data as every other page, incl. the dropdowns)
            inject_shared_nav(out, "daily/")
        if not ok:
            # fallback with styling
            body=open(mdpath,encoding="utf-8").read()
            h=md_to_html(body,{},out)
            css_rel=os.path.relpath(os.path.join(DOCS,"assets","site.css"), os.path.dirname(out))
            open(out,"w",encoding="utf-8").write(f'''<!DOCTYPE html><html lang="en" data-theme="dark"><head><meta charset="utf-8">
{THEME_HEAD}
<title>Cyber Digest — {d}</title><meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="{css_rel}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">
</head><body>{nav_html("", root="../")}<div class="container"><div class="crumb"><a href="../index.html">Home</a> · <a href="index.html">Daily</a></div>
<div class="wiki-body">{h}</div></div></body></html>''')
    # Build enhanced daily index with month groups — current month expanded,
    # previous months nested in collapsible <details> groups so the page stays short.
    # ---- Daily archive index: signal cards + client-side filters -------------
    # Redesign 2026-09-22. Old card: date printed three times, a date rail that
    # floated to the middle of the card, a 4-line truncated top-scoring headline
    # and an emoji stat run-on. New card: the edition's own lead judgement, a
    # proportional threat strip, hard numbers in a fixed-height grid, and the
    # facets (sector/threat/source) wired to a filter bar.
    data=daily_card_data(days)
    # Signals come from the freshly rendered pages (they are written just above),
    # never from a re-derivation, so a card cannot contradict its own edition.
    for _d,_mo in days:
        _sig=page_signals(os.path.join(DOCS,"daily",f"{_d}.html"))
        if _sig and _d in data:
            data[_d].update(_sig)
    seen=set()
    month_order=[mo for d,mo in days if not (mo in seen or seen.add(mo))]
    current_month = month_order[0] if month_order else (days[0][1] if days else None)
    latest_date = days[0][0] if days else None

    def _card(d):
        a=data.get(d) or {}
        count=a.get("count") or 0
        threats=a.get("threats") or []
        sectors=a.get("sectors") or []
        sources=a.get("sources") or []
        lead=a.get("lead") or a.get("top") or ""
        bar="".join(
            f'<span style="flex:{n};background:{DAILY_THREAT_COLOUR.get(t,"#64748b")}" '
            f'title="{esc(t)} — {n}"></span>' for t,n in threats)
        q=" ".join([lead, d] + [k for k,_ in sectors] + [k for k,_ in threats]
                   + [k for k,_ in sources]).lower()
        numz=[(count,"stories",""),(len(sectors),"sectors",""),
              (a.get("tier1") or "\u2013","tier-1",""),
              (a.get("anz") or "\u2013","AU/NZ","hot" if a.get("anz") else "")]
        nums="".join(f'<div class="{cls}"><b>{v}</b><span>{lbl}</span></div>'
                     for v,lbl,cls in numz)
        secs="".join(f'<span class="dsec">{esc(k)}<b>{n}</b></span>' for k,n in sectors[:3])
        pill='<span class="dcard-pill">latest</span>' if d==latest_date else ""
        # ---- A2 signals row -------------------------------------------------
        # Pills are SPANS, never links: the whole card is an <a>, and a nested
        # anchor is invalid HTML. Omitting the row entirely when an edition has
        # neither signal keeps absence silent (the cve-unrated convention).
        iocn=a.get("ioc_stories") or 0
        acts=a.get("actors") or {}
        bits=[]
        if iocn:
            fams=sorted((a.get("ioc_families") or {}).items(),key=lambda x:(-x[1],x[0]))
            named=", ".join(k for k,_ in fams[:2])
            more=(" +%d" % (len(fams)-2)) if len(fams)>2 else ""
            bits.append(
                f'<span class="iocbadge ioc-corroborated" title="{iocn} stor'
                f'{"y" if iocn==1 else "ies"} in this edition carry live abuse.ch '
                f'corroborating indicators for {esc(named)}{esc(more)}. Corroboration '
                f'only \u2014 it does not confirm the claim."><span class="dot"></span>{iocn} IOC'
                f'{"" if iocn==1 else "s"} \u00b7 {esc(named)}{esc(more)}</span>')
        if acts:
            order={"actor-gov":0,"actor-claim":1,"actor-contest":2,"actor-unknown":3}
            names=sorted(acts.items(),key=lambda x:(order.get(x[1],9),x[0]))
            cap=1 if iocn else 2        # the chip already occupies the row
            for nm,band in names[:cap]:
                bits.append(f'<span class="actorpill {band}" title="{esc(nm)}">'
                            f'{esc(nm)}</span>')
            if len(names)>cap:
                rest=", ".join(n for n,_ in names[cap:])
                bits.append(f'<span class="actorpill actor-more" title="{esc(rest)}">'
                            f'+{len(names)-cap}</span>')
        sig=(f'  <div class="dcard-sig">{"".join(bits)}</div>\n') if bits else ""
        return (f'<a class="dcard{" is-latest" if d==latest_date else ""}" href="{d}.html"\n'
                f'      data-q="{esc(q)}" data-sector="{esc("|".join(k for k,_ in sectors))}"\n'
                f'      data-threat="{esc("|".join(k for k,_ in threats))}"\n'
                f'      data-source="{esc("|".join(k for k,_ in sources))}"\n'
                f'      data-ioc="{1 if iocn else 0}" data-actor="{1 if acts else 0}">\n'
                f'  <div class="dcard-bar">{bar}</div>\n'
                f'  <div class="dcard-head"><div class="dcard-day"><b>{d[8:10]}</b>'
                f'<span>{_dow(d)}</span></div><h3>{esc(lead)}</h3>{pill}</div>\n'
                f'{sig}'
                f'  <div class="dcard-foot"><div class="dcard-nums">{nums}</div>'
                f'<div class="dcard-secs">{secs}</div></div>\n</a>')

    cards=""
    for m in month_order:
        mdays=[(d,mo) for d,mo in days if mo==m]
        if not mdays: continue
        n_days=len(mdays)
        n_stories=sum((data.get(d) or {}).get("count") or 0 for d,_ in mdays)
        body="".join(_card(d) for d,_ in mdays)
        head_html=f'<span class="bar"></span>{m} 2026'
        if m==current_month:
            cards+=(f'<div class="section daily-month"><h2>{head_html}'
                    f'<em>{n_days} editions · {n_stories} stories</em></h2>'
                    f'<div class="dgrid">{body}</div></div>')
        else:
            dayword="day" if n_days==1 else "days"
            storyword="story" if n_stories==1 else "stories"
            cards+=(f'<details class="month-group"><summary>{head_html}'
                    f'<span class="month-summary">{n_days} {dayword} · {n_stories} {storyword}</span>'
                    f'</summary><div class="dgrid">{body}</div></details>')

    # Filter facets, ordered by how often they actually appear in the corpus.
    fsec={}; fthr={}; fsrc={}
    for d,_ in days:
        a=data.get(d) or {}
        for k,n in a.get("sectors") or []: fsec[k]=fsec.get(k,0)+1
        for k,n in a.get("threats") or []: fthr[k]=fthr.get(k,0)+1
        for k,n in a.get("sources") or []: fsrc[k]=fsrc.get(k,0)+1
    def _opts(counter,all_label):
        items=sorted(counter.items(),key=lambda x:(-x[1],x[0]))
        return (f'<option value="">{all_label}</option>'
                +"".join(f'<option value="{esc(k)}">{esc(k)} ({n})</option>' for k,n in items))
    filters=f'''<div class="daily-filters" id="daily-filters" role="search">
  <input id="dq" class="dq" type="search" autocomplete="off" aria-label="Search editions"
         placeholder="Search editions — lead, sector, threat, source…">
  <label class="df"><span class="df-l">Sector</span><select id="dsec">{_opts(fsec,"All sectors")}</select></label>
  <label class="df"><span class="df-l">Threat</span><select id="dthr">{_opts(fthr,"All threat types")}</select></label>
  <label class="df"><span class="df-l">Source</span><select id="dsrc">{_opts(fsrc,"All sources")}</select></label>
  <label class="df"><span class="df-l">Signals</span><select id="dsig" aria-label="Filter by signal"><option value="">All editions</option><option value="ioc">Indicators on file</option><option value="actor">Named actors</option><option value="both">Both</option></select></label>
  <button type="button" id="dclear" class="dclear" hidden>Clear filters</button>
  <span class="dcounter" id="dcounter" aria-live="polite">{len(days)} editions</span>
</div>'''

    html=head("Daily Editions","daily/", root="../")+f'''<div class="hero hero-band"><div class="kicker">// archive</div><h1>Daily <span class="accent">Digests</span></h1>
    <p class="sub">Every daily sector-by-sector roundup, newest first.</p></div>
    {filters}
    {cards}'''+foot()+DAILY_FILTER_JS

    # Add daily card CSS
    css_extra='''
/* ===== Daily archive — signal cards + filter bar (redesign 2026-09-22) ===== */
.daily-filters{display:flex;gap:9px;flex-wrap:wrap;align-items:center;margin:0 0 22px;padding:12px 14px;background:var(--surface);border:1px solid var(--border);border-radius:11px}
.daily-filters .dq{flex:1;min-width:220px;font:400 13px Inter,sans-serif;padding:9px 13px;border-radius:8px;background:var(--surface2);border:1px solid var(--border);color:var(--text);transition:border-color .15s}
.daily-filters .dq:focus,.daily-filters select:focus{outline:none;border-color:var(--accent-text)}
.df{display:flex;align-items:center;gap:6px}
.df-l{font-size:10px;font-weight:600;letter-spacing:.9px;text-transform:uppercase;color:var(--text-dim)}
.daily-filters select{font:500 12.5px Inter,sans-serif;padding:8px 10px;border-radius:8px;background:var(--surface2);border:1px solid var(--border);color:var(--text-secondary);max-width:186px;cursor:pointer}
.dclear{font:600 12px Inter,sans-serif;padding:8px 14px;border-radius:8px;background:var(--accent-bg);border:1px solid var(--accent);color:var(--accent-text);cursor:pointer;transition:background .15s,color .15s}
.dclear:hover{background:var(--accent);color:#04222b}
.dcounter{margin-left:auto;font:500 11.5px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--text-dim);white-space:nowrap}
.daily-month h2 em{margin-left:auto;font-size:12px;font-weight:500;color:var(--text-dim)}
.dgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(308px,1fr));gap:14px}
.dcard{position:relative;display:flex;flex-direction:column;text-decoration:none;color:inherit;background:var(--surface);border:1px solid var(--border);border-radius:12px;overflow:hidden;min-height:252px;transition:transform .15s,border-color .15s}
.dcard:hover{transform:translateY(-3px);border-color:var(--border-light);text-decoration:none}
.dcard.is-latest{border-color:var(--accent-text);box-shadow:0 0 20px var(--accent-glow)}
.dcard-bar{display:flex;gap:2px;height:6px;background:var(--surface2);flex-shrink:0}
.dcard-bar span{display:block;min-width:3px}
.dcard-head{display:flex;gap:12px;align-items:flex-start;padding:14px 16px 0}
.dcard-day{flex-shrink:0;min-width:44px;text-align:center;background:var(--surface2);border:1px solid var(--border);border-radius:9px;padding:5px 7px}
.dcard-day b{display:block;font-size:19px;font-weight:800;line-height:1.1;letter-spacing:-.5px;color:var(--text)}
.dcard-day span{font-size:9.5px;letter-spacing:1px;text-transform:uppercase;color:var(--text-dim)}
.dcard-head h3{font-size:14px;font-weight:600;line-height:1.42;margin:0;color:var(--text);display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.dcard-pill{margin-left:auto;flex-shrink:0;font-size:9.5px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--on-accent);background:var(--accent-fill);padding:3px 8px;border-radius:99px}
[data-theme="light"] .dcard-pill{color:var(--on-accent)}
.dcard-foot{margin-top:auto;padding:12px 16px 14px;border-top:1px solid var(--border)}
.dcard-nums{display:flex;gap:16px;margin-bottom:9px}
.dcard-nums b{display:block;font-size:16px;font-weight:800;line-height:1.1;color:var(--text)}
.dcard-nums span{font-size:9.5px;letter-spacing:.7px;text-transform:uppercase;color:var(--text-dim)}
.dcard-nums .hot b{color:var(--accent-text)}
.dcard-secs{display:flex;gap:5px;flex-wrap:wrap}
/* The archive is styled by site.css, NOT by the daily template's inline CSS, so any
   badge class used on a card must be defined HERE as well. .iocbadge lived only in the
   template, so the chip rendered as unstyled text on the archive (the same trap the
   legend swatches hit: a class is not styled just because it is styled elsewhere). */
.iocbadge{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:600;padding:2px 9px;border-radius:999px;border:1px solid transparent;letter-spacing:.02em}
.iocbadge .dot{width:6px;height:6px;border-radius:50%;background:currentColor;flex:0 0 auto}
.iocbadge.ioc-corroborated{color:var(--accent-text);background:var(--accent-bg);border-color:currentColor;border-style:dashed}
.iocbadge.ioc-feedonly{color:var(--text-dim);background:rgba(148,163,184,.12);border-color:rgba(148,163,184,.32)}
/* A2 signals row — indicator chip + actor pills, the digest's own vocabulary */
.dcard-sig{display:flex;flex-wrap:wrap;gap:5px;align-items:center;padding:9px 16px 0}
.dcard-sig .iocbadge{font-size:10.5px;line-height:1.5}
.dcard-sig .actorpill{font-size:10.5px;line-height:1.5;padding:1px 6px}
.dcard-sig .iocbadge .dot{display:inline-block;width:5px;height:5px;border-radius:99px;background:currentColor}
.dsec{font-size:10.5px;color:var(--text-muted);background:var(--surface2);border:1px solid var(--border);padding:1px 7px;border-radius:5px}
.dsec b{color:var(--text);margin-left:4px}
.dcard[hidden],.month-group[hidden]{display:none}
/* Daily archive — collapsible month groups */
.month-group{background:var(--surface);border:1px solid var(--border);border-radius:10px;margin-bottom:16px;overflow:hidden}
.month-group summary{cursor:pointer;list-style:none;display:flex;align-items:center;gap:10px;padding:14px 18px;font-size:17px;font-weight:700;color:var(--text);user-select:none}
.month-group summary::-webkit-details-marker{display:none}
.month-group summary::before{content:'▸';color:var(--accent-text);font-size:13px;flex-shrink:0;transition:transform .15s}
.month-group[open] summary::before{transform:rotate(90deg)}
.month-group summary:hover{background:var(--surface-hover)}
.month-group summary .bar{width:3px;height:18px;background:var(--accent);border-radius:2px;flex-shrink:0}
.month-group .month-summary{margin-left:auto;font-size:12.5px;font-weight:500;color:var(--text-dim);white-space:nowrap}
.month-group .dgrid{padding:0 16px 16px}
@media(max-width:680px){.dgrid{grid-template-columns:1fr}.dcard{height:auto;min-height:230px}.dcounter{width:100%;margin-left:0}.df-l{display:none}}
'''
    # Register the block; write_site_css() emits it once, from the source copy.
    # The previous strip-and-append edit of docs/assets/site.css made the built
    # stylesheet depend on what the last build had left behind (see
    # write_site_css), which is how `.month-group` rules went missing live.
    GEN_CSS["daily"] = css_extra
    open(os.path.join(DOCS,"daily","index.html"),"w",encoding="utf-8").write(html)


# ---------------- /latest — stable pointer to the newest edition ----------------
_LATEST_BODY = '''<!DOCTYPE html><html lang="en" data-theme="dark"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex,nofollow">
<title>Latest Cyber Digest</title>
<noscript><meta http-equiv="refresh" content="0; url=__PREFIX__daily/__LATEST__.html"></noscript>
<link rel="icon" type="image/png" sizes="32x32" href="__PREFIX__assets/img/favicon-32.png">
<link rel="stylesheet" href="__PREFIX__assets/site.css">
<style>
.loc{position:fixed;inset:0;display:grid;place-items:center;padding:24px;background:var(--bg);color:var(--text);font-family:Inter,system-ui,sans-serif;text-align:center}
.loc h1{font-size:19px;font-weight:700;margin:0 0 8px}
.loc p{font-size:13.5px;color:var(--text-secondary);margin:0 0 16px}
.loc .sp{width:26px;height:26px;margin:0 auto 18px;border-radius:50%;border:2px solid var(--border);border-top-color:var(--accent-text);animation:spin .8s linear infinite}
.loc a{color:var(--accent-text);font-weight:600;font-size:13.5px}
.loc .arch{display:block;margin-top:12px;font-weight:500;color:var(--text-dim)}
@keyframes spin{to{transform:rotate(360deg)}}
</style>
<script>
(function(){
  var BAKED="__LATEST__", BASE="__PREFIX__daily/", done=false;
  function go(d){
    // shape check only (YYYY-MM-DD) — no regex, and nothing that could carry a
    // user-controlled path segment into the redirect target
    if(!(d&&d.length===10&&d.charAt(4)==="-"&&d.charAt(7)==="-")){d=BAKED;}
    location.replace(BASE+d+".html");
  }
  // Baked date is correct as of this build; data/latest.json overrides it if a
  // newer edition has been published since (or if this page came from cache).
  var timer=setTimeout(function(){ if(!done){done=true;go(BAKED);} },1400);
  function settle(d){ if(done)return; done=true; clearTimeout(timer); go(d); }
  try{
    fetch("__PREFIX__data/latest.json",{cache:"no-store"})
      .then(function(r){ return r.ok?r.json():null; })
      .then(function(j){ settle((j&&j.date&&j.date>BAKED)?j.date:BAKED); })
      .catch(function(){ settle(BAKED); });
  }catch(e){ settle(BAKED); }
})();
</script></head><body>
<div class="loc"><div><div class="sp"></div>
<h1>Opening the latest edition</h1>
<p>__LATEST_LABEL__</p>
<a href="__PREFIX__daily/__LATEST__.html">Continue to __LATEST_LABEL__ &rarr;</a>
<a class="arch" href="__PREFIX__daily/index.html">All daily editions</a>
</div></div>
</body></html>'''


def build_latest(days):
    """Emit /latest/ and /latest.html — a permanent entry point that lands on
    whichever daily edition is newest.

    GitHub Pages has no server-side redirects, so this is a client-side hop with
    two layers:
      1. fetch data/latest.json — one date string rewritten every build. Correct
         even when the page itself is served from cache, and if only the JSON
         was refreshed since this build.
      2. the same date baked into the markup for the no-fetch case (JS off,
         fetch blocked, offline): a <noscript> meta refresh plus a visible link.
    The date comes from `days`, never the clock, so a no-op rebuild stays
    byte-identical. noindex: a redirect stub has no content of its own and would
    otherwise compete in search with the edition it points at.
    """
    if not days:
        return
    latest = days[0][0]                      # days is newest-first (build_index)
    label = datetime.strptime(latest,"%Y-%m-%d").strftime("%-d %B %Y")
    os.makedirs(os.path.join(DOCS,"data"),exist_ok=True)
    with open(os.path.join(DOCS,"data","latest.json"),"w",encoding="utf-8") as f:
        json.dump({"date":latest,"url":f"{SITE_BASE}/daily/{latest}.html"},
                  f,separators=(",",":"))
        f.write("\n")
    # /latest/ (dir index) and /latest.html (root file) resolve to the same page;
    # each needs its own relative prefix.
    os.makedirs(os.path.join(DOCS,"latest"),exist_ok=True)
    for path,prefix in ((os.path.join(DOCS,"latest","index.html"),"../"),
                        (os.path.join(DOCS,"latest.html"),"")):
        page=(_LATEST_BODY.replace("__PREFIX__",prefix)
                          .replace("__LATEST_LABEL__",label)
                          .replace("__LATEST__",latest))
        open(path,"w",encoding="utf-8").write(page)


def build_monthly(months, stories):
    os.makedirs(os.path.join(DOCS,"monthly"),exist_ok=True)
    monthly_src=os.path.join(VAULT,"Cyber Digest","Monthly")
    # Pre-generated HTML from monthly-html.py (has interactive TOC, Full/Exec toggle, story cards, analytics)
    cybergendir=os.path.expanduser("~/Desktop/Hermes/Cyber Digest/Monthly")
    for m in months:
        out=os.path.join(DOCS,"monthly",f"{m}.html")
        htmlgen=os.path.join(cybergendir,f"Cyber-Digest-Monthly-{m}.html")
        briefgen=os.path.join(cybergendir,f"brief-{m}.html")
        if m >= BRIEF_FROM and os.path.exists(briefgen):
            # Signal Field brief: a complete standalone page. Its own <nav
            # class="topnav"> placeholder gets swapped for the shared nav.
            shutil.copy2(briefgen, out)
            inject_shared_nav(out, "monthly/index.html")
            continue
        if os.path.exists(htmlgen):
            # Use the rich interactive HTML from monthly-html.py
            shutil.copy2(htmlgen, out)
            # monthly reuses the daily template, so it carries the same stale
            # hand-rolled nav — swap in the shared nav (Monthly marked active)
            inject_shared_nav(out, "monthly/index.html")
        else:
            # Fallback: convert markdown to basic HTML (no interactive features)
            mdpath=os.path.join(monthly_src,f"Cyber-Digest-Monthly-{m}.md")
            if os.path.exists(mdpath):
                body=open(mdpath,encoding="utf-8").read()
                h=md_to_html(body,{},out)
                page=f'''{head(f"Monthly Digest {m}", "monthly/", root="../")}
                <div class="crumb"><a href="../index.html">Home</a> · <a href="index.html">Monthly</a> · {m}</div>
                <div class="wiki-body">{h}</div>
                {foot()}'''
                open(out,"w",encoding="utf-8").write(page)
    # Build enriched cards with full metadata from markdown
    cards_parts = []
    for m in months:
        d = parse_monthly_md(m)
        tag_cls = "amber" if d["is_partial"] else "green"
        tag_lbl = "Partial" if d["is_partial"] else "Full month"
        label = f"{d['story_count']} {'story' if d['story_count'] == 1 else 'stories'}" if d["story_count"] else ""

        # Stats line
        stats_parts = []
        if d["digest_days"]: stats_parts.append(f"📆 {d['digest_days']} {'day' if d['digest_days'] == 1 else 'days'}")
        if d["source_count"]: stats_parts.append(f"📡 {d['source_count']} {'source' if d['source_count'] == 1 else 'sources'}")
        if d["sector_count"]: stats_parts.append(f"🏷️ {d['sector_count']} {'sector' if d['sector_count'] == 1 else 'sectors'}")
        if d["anz_direct"]: stats_parts.append(f"🇦🇺 {d['anz_direct']} AU/NZ")
        if d["raw_stories"]: stats_parts.append(f"📥 {d['raw_stories']} raw")
        stats_line = " · ".join(stats_parts) if stats_parts else ""

        # Top sectors badges
        sec_badges = ""
        if d["top3_sectors"]:
            badges = []
            for name, count in d["top3_sectors"]:
                cls = SECTOR_TAG.get(name, "blue")
                badges.append(f'<span class="tag {cls}" style="font-size:11px">{_sector_icon_img(name)} {count}</span>')
            sec_badges = '<div style="display:flex;gap:4px;flex-wrap:wrap;margin:4px 0 0">' + "".join(badges) + "</div>"

        # Top threats badges
        thr_badges = ""
        if d["top3_threats"]:
            badges = []
            for name, count in d["top3_threats"]:
                cls = THREAT_TAG.get(name, "blue")
                badges.append(f'<span class="tag {cls}" style="font-size:11px">{name} {count}</span>')
            thr_badges = '<div style="display:flex;gap:4px;flex-wrap:wrap;margin:4px 0 0">' + "".join(badges) + "</div>"

        # Spotlight / Story of Month line
        feature = ""
        if d["story_of_month"]:
            s = esc(d["story_of_month"])
            feature = f'<div style="font-size:12.5px;color:var(--text-muted);margin:4px 0 0;line-height:1.4">🏆 <strong style="color:var(--text)">Story of month:</strong> {s}</div>'
        elif d["spotlight_title"]:
            s = esc(d["spotlight_title"])
            feature = f'<div style="font-size:12.5px;color:var(--text-muted);margin:4px 0 0;line-height:1.4">🔦 <strong style="color:var(--text)">Spotlight:</strong> {s}</div>'

        # Fact-check summary
        fc_line = ""
        if d["fact_confirmed"] or d["fact_unverifiable"]:
            fc_line = f'<div style="font-size:12px;color:var(--text-dim);margin:4px 0 0">✅ Fact-check: {d["fact_confirmed"]} confirmed · 🟡 {d["fact_unverifiable"]} unverifiable'
            if d["fact_contradicted"]:
                fc_line += f' · ❌ {d["fact_contradicted"]} contradicted'
            fc_line += "</div>"

        # monthly-index page lives at /monthly/index.html -> prefix asset paths with ../
        sec_badges = sec_badges.replace('src="assets/', 'src="../assets/')
        cover = f'<img class="mcover" src="../assets/img/monthly-{m}.png" alt="Monthly {m} cover" loading="lazy">' if os.path.exists(os.path.join(ROOT, "assets", "img", f"monthly-{m}.png")) else ""

        card = f'''<a class="card card-monthly" href="{m}.html">
          {cover}
          <div style="display:flex;align-items:flex-start;gap:14px">
            <div style="font-size:2.2rem;line-height:1;flex-shrink:0;margin-top:2px">📅</div>
            <div style="flex:1;min-width:0">
              <h3>Monthly · {m}</h3>
              <div class="meta">{d["date_range"]} · {label}</div>
            </div>
            <span class="tag {tag_cls}" style="flex-shrink:0;margin-top:2px">{tag_lbl}</span>
          </div>
          {f'<p class="card-summary">{esc(d["blurb"])}</p>' if d["blurb"] else ""}
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:4px 0 0;font-size:12px;color:var(--text-dim)">{stats_line}</div>
          {sec_badges}
          {thr_badges}
          {feature}
          {fc_line}
          <span class="go" style="margin-top:8px">Open →</span>
        </a>'''
        cards_parts.append(card)
    cards = "".join(cards_parts)
    html=head("Monthly Editions","monthly/index.html", root="../")+f'''<div class="hero hero-band"><div class="kicker">// aggregate</div><h1>Monthly <span class="accent">Digests</span></h1>
    <p class="sub">Monthly aggregation, spotlight stories, tradecraft and fact-check reports.</p></div>
    <div class="grid cards grid-monthly">{cards}</div>'''+foot()
    open(os.path.join(DOCS,"monthly","index.html"),"w",encoding="utf-8").write(html)

def cleanup_stale_wiki(pages):
    """Remove orphaned .html pages under docs/wiki/ that no longer have a
    corresponding page (renames/deletions). Keeps index.html and the current slug set.
    Only touches the wiki output directory; leaves daily/, stories/, assets/ etc. alone."""
    wiki_index=os.path.join(DOCS,"wiki")
    if not os.path.isdir(wiki_index): return
    # valid slug -> expected output filename per type
    valid_ptype=os.path.join(wiki_index,"index.html")
    stale=0
    for ptype,map_ in pages.items():
        d=os.path.join(wiki_index,ptype)
        if not os.path.isdir(d): continue
        expected={f"{slug}.html" for slug in map_}
        for fn in os.listdir(d):
            if not fn.endswith(".html"): continue
            if fn in expected: continue
            p=os.path.join(d,fn)
            try: os.remove(p); stale+=1
            except OSError as e: print(f"  [cleanup] skip {p}: {e}")
    if stale:
        print(f"🧹 Removed {stale} stale wiki page(s)")
    return stale


def build_wiki_meta(pages):
    """Emit docs/wiki/wiki-meta.js — the browse index for the wiki entry page.

    Metadata only. Each entry's prose is fetched from its own static page on
    demand, so the corpus is never duplicated into the bundle (the first cut
    bundled every body and was 3.03 MB; this is ~1.2 MB and the page opens
    without waiting for prose nobody has asked for).

    The link graph is read back from the pages this build just wrote, so it is
    the real resolved wikilink set — not a tag-based approximation.
    """
    wiki_dir = os.path.join(DOCS, "wiki")
    KINDS = {"incidents": "incident", "vulnerabilities": "cve",
             "entities": "entity", "concepts": "concept"}
    ENT = {"&amp;": "&", "&#x27;": "'", "&quot;": '"', "&lt;": "<",
           "&gt;": ">", "&#39;": "'", "&nbsp;": " "}

    def unesc(s):
        for a, b in ENT.items():
            s = s.replace(a, b)
        return s

    def plain(h):
        return re.sub(r"\s+", " ", unesc(re.sub("<[^>]+>", " ", h))).strip()

    def wiki_body(raw):
        """Contents of the wiki-body div and nothing after it.

        A greedy `(.*)` fallback here once swallowed the rest of every document,
        dragging the site footer and its inline <script> into all 999 bodies
        (4.2 of 5.4 MB, and the article view executed the theme-toggle code).
        Locate the div and walk the nesting depth instead.
        """
        m = re.search(r'<div class="wiki-body">', raw)
        if not m:
            return ""
        start = m.end()
        depth = 1
        for tag in re.finditer(r"</?div\b[^>]*>", raw[start:]):
            depth += -1 if tag.group(0).startswith("</") else 1
            if depth == 0:
                body = raw[start:start + tag.start()]
                break
        else:
            return ""
        body = re.sub(r"<script\b.*?</script>", "", body, flags=re.S | re.I)
        body = re.sub(r"<style\b.*?</style>", "", body, flags=re.S | re.I)
        return body.strip()

    def parse_fm(meta):
        d = {}
        for part in meta.split("·"):
            if ":" in part:
                k, v = part.split(":", 1)
                k, v = k.strip(), v.strip()
                if k in ("tags", "affected_sectors"):
                    v = [x.strip() for x in v.strip("[]").split(",") if x.strip()]
                d[k] = v
        return d

    meta = {}
    # Frontmatter `sources:` is the wiki's provenance list and is never rendered
    # as links, so the HTML alone cannot see it — read it off the scanned pages.
    fm_by_slug = {}
    for _pt, _m in pages.items():
        for _sl, _info in _m.items():
            fm_by_slug[_sl] = _info.get("fm", {})
    for path in glob.glob(os.path.join(wiki_dir, "*", "*.html")):
        if os.path.basename(path) == "index.html":
            continue
        raw = open(path, encoding="utf-8").read()
        sub = os.path.basename(os.path.dirname(path))
        slug = os.path.basename(path)[:-5]
        t = re.search(r"<title>(.*?)</title>", raw, re.S)
        title = re.sub(r"^\W+", "", unesc(t.group(1))).strip() if t else ""
        m = re.search(r'<div class="frontmatter">(.*?)</div>', raw, re.S)
        fm = parse_fm(plain(m.group(1))) if m else {}
        body = wiki_body(raw)
        body = re.sub(r'<div class="frontmatter">.*?</div>', "", body, flags=re.S).strip()
        body = re.sub(r'<div class="iocblock".*?</div>', "", body, flags=re.S).strip()
        # The rendered Sources block is the frontmatter list re-surfaced as links.
        # Counting it as body links *and* as `prov` scores the same evidence twice
        # and inflates the tier (it pushed briefs 22 -> 40 on its own).
        body = re.sub(r'<section class="wiki-sources">.*?</section>', "", body, flags=re.S).strip()
        paras = [plain(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S)]
        summary = next((p for p in paras if len(p) > 60), paras[0] if paras else "")
        out, sources = [], []
        for href, label in re.findall(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S):
            href = href.strip()
            lab = plain(label)
            if href.startswith(("http://", "https://")):
                if "cyber.peterjaycox.com" not in href:
                    sources.append({"url": href, "label": lab})
            elif href.endswith(".html") and not href.startswith(("#", "mailto")):
                target = os.path.basename(href)[:-5]
                if target != slug:
                    out.append(target)
        meta[slug] = {
            "k": KINDS.get(sub, "?"), "slug": slug, "title": title,
            "created": fm.get("created", ""), "updated": fm.get("updated", ""),
            "confidence": (fm.get("confidence") or "").replace("·", "").strip(),
            "severity": (fm.get("severity") or "").replace("·", "").strip(),
            "au": fm.get("au_impact") == "true",
            "tags": fm.get("tags") or [], "sectors": fm.get("affected_sectors") or [],
            "summary": summary,
            "sections": [plain(h) for h in re.findall(r"<h2[^>]*>(.*?)</h2>", body, re.S)],
            "tables": body.count("<table"), "words": len(plain(body).split()),
            # Citations are internal links to daily editions, so they are counted
            # separately from external `sources` — both feed the depth tier.
            "cites": len(re.findall(r'class="cite"', body)),
            "prov": _prov_count(fm_by_slug.get(slug, {}).get("sources", "")),
            "url": f"{sub}/{slug}.html",
            "out": sorted(set(out)), "sources": sources,
        }

    inb = {}
    for slug, p in meta.items():
        for t in p["out"]:
            if t in meta:
                inb.setdefault(t, set()).add(slug)
    for slug, p in meta.items():
        p["in"] = sorted(inb.get(slug, ()))

    # Depth tier — computed after in/out so connectivity is available.
    bents = _briefing_entities()
    for slug, p in meta.items():
        p["briefing"] = bents[slug]["slug"] if slug in bents else ""
        p["tier"], p["depth"] = _wiki_tier(p)

    counts, sev, sectors, tags, months = {}, {}, {}, {}, {}
    for p in meta.values():
        counts[p["k"]] = counts.get(p["k"], 0) + 1
        if p["severity"]:
            sev[p["severity"]] = sev.get(p["severity"], 0) + 1
        for s in p["sectors"]:
            sectors[s] = sectors.get(s, 0) + 1
        for t in p["tags"]:
            if t not in ("incident", "cve", "entity", "concept"):
                tags[t] = tags.get(t, 0) + 1
        months[p["created"][:7]] = months.get(p["created"][:7], 0) + 1
    fam_edges = {}
    for p in meta.values():
        for t in p["out"]:
            q = meta.get(t)
            if q:
                k = f"{p['k']}>{q['k']}"
                fam_edges[k] = fam_edges.get(k, 0) + 1

    orphans = sorted([p for p in meta.values() if not p["in"] and not p["out"]],
                     key=lambda p: p["created"], reverse=True)
    hubs = sorted(meta.values(), key=lambda p: (-len(p["in"]), -len(p["out"])))[:14]
    threads = sorted([p for p in meta.values() if p["k"] in ("entity", "concept")],
                     key=lambda p: (-(len(p["in"]) + len(p["out"])), p["title"]))[:18]
    items = sorted(meta.values(), key=lambda p: (p["created"] or "", p["title"]), reverse=True)

    data = {
        "generated": date.today().isoformat(),
        "total": len(meta),
        "counts": counts, "severity": sev,
        "sectors": sorted(sectors.items(), key=lambda x: -x[1])[:16],
        "tags": sorted(tags.items(), key=lambda x: -x[1])[:30],
        "months": sorted(months.items()),
        "au": sum(1 for p in meta.values() if p["au"]),
        "updated_max": max((p["updated"] or "") for p in meta.values()),
        "tiers": {t: sum(1 for p in meta.values() if p["tier"] == t)
                  for t in ("dossier", "brief", "stub")},
        "linked": sum(1 for p in meta.values() if p["in"] or p["out"]),
        "orphan_count": len(orphans),
        "edge_count": sum(len(p["out"]) for p in meta.values()),
        "fam_edges": dict(sorted(fam_edges.items(), key=lambda x: -x[1])),
        "hubs": [{"slug": p["slug"], "title": p["title"], "k": p["k"],
                  "in": len(p["in"]), "out": len(p["out"])} for p in hubs],
        "threads": [{"slug": p["slug"], "title": p["title"], "k": p["k"],
                     "in": len(p["in"]), "out": len(p["out"]),
                     "span": p["created"][:10] + "→" + (p["updated"] or p["created"])[:10]}
                    for p in threads],
        "orphans": [{"slug": p["slug"], "title": p["title"], "k": p["k"],
                     "created": p["created"]} for p in orphans[:40]],
        "items": items,
    }
    dest = os.path.join(wiki_dir, "wiki-meta.js")
    with open(dest, "w", encoding="utf-8") as f:
        f.write("window.WIKI_FULL=" + json.dumps(data, separators=(",", ":")) + ";\n")
    print(f"🗺  wiki browse index: {len(meta)} pages · {data['edge_count']} internal links · "
          f"{data['linked']} linked · {len(orphans)} orphans · {os.path.getsize(dest)/1024/1024:.2f} MB")
    return data


def build_wiki_constellation_index(pages):
    """Write docs/wiki/index.html — the Constellation browse and search surface.

    Overlay, not replacement: the individual /wiki/<family>/<slug>.html pages
    stay the canonical, indexed URLs, and this page is the way in. A <noscript>
    block lists every entry as a plain link so the surface degrades to a usable
    index for crawlers and for anyone without JavaScript.
    """
    tdir = os.path.join(ROOT, "templates")
    paths = {ext: os.path.join(tdir, f"wiki-constellation.{ext}") for ext in ("css", "js", "html")}
    missing = [p for p in paths.values() if not os.path.exists(p)]
    if missing:
        for p in missing:
            print(f"⚠️  {os.path.relpath(p, ROOT)} missing; wiki browse index not written")
        return
    with open(paths["css"], encoding="utf-8") as f:
        css = f.read()
    with open(paths["html"], encoding="utf-8") as f:
        markup = f.read()
    with open(paths["js"], encoding="utf-8") as f:
        js = f.read()

    # every entry as a real link, for no-JS readers and for crawlers
    type_names = {"incidents": "Incidents & campaigns", "vulnerabilities": "Vulnerabilities & CVEs",
                  "entities": "Entities & threat actors", "concepts": "Concepts & frameworks"}
    rows = []
    for ptype in ("incidents", "entities", "concepts", "vulnerabilities"):
        if ptype not in pages:
            continue
        rows.append(f"<h3>{esc(type_names[ptype])} ({len(pages[ptype])})</h3><ul>")
        for slug, info in sorted(pages[ptype].items()):
            t = re.sub(r"\[\[+([^\]]+)\]\]+", r"\1", str(info["fm"].get("title") or slug))
            rows.append(f'<li><a href="{ptype}/{slug}.html">{esc(t)}</a></li>')
        rows.append("</ul>")
    total = sum(len(pages[t]) for t in pages)
    noscript = ('<noscript><section class="wx-noscript">'
                f"<h2>All {total} entries</h2>"
                "<p>This browse view needs JavaScript. Every entry is still a normal page:</p>"
                + "".join(rows) + "</section></noscript>")
    markup = markup.replace('<div class="toast" id="toast"></div>',
                            '<div class="toast" id="toast"></div>\n' + noscript, 1)

    # the browse page is the only place the hash routes exist, so it is the one
    # canonical URL for all of them
    h = head("Cyber Wiki — browse and search", "wiki/index.html", root="../")
    h = h.replace("</head>", f'<link rel="canonical" href="{SITE_BASE}/wiki/">\n</head>', 1)
    html = (h + markup
            + f'\n<script src="wiki-meta.js"></script>\n<script>\n{js}</script>\n'
            + foot())

    # Registered for write_site_css(), which emits it into the shared stylesheet.
    GEN_CSS["wiki"] = css + """
/* Non-JS fallback list on the wiki browse page (see build_wiki_constellation_index) */
.wx-noscript{margin:34px 0}
.wx-noscript h2{font-size:20px;margin-bottom:8px}
.wx-noscript h3{font-size:14px;margin:18px 0 6px;color:var(--text-muted);text-transform:uppercase;letter-spacing:.08em}
.wx-noscript ul{list-style:none;columns:3;column-gap:26px}
.wx-noscript li{font-size:13px;line-height:1.7;break-inside:avoid}
@media (max-width:900px){.wx-noscript ul{columns:1}}
"""
    dest = os.path.join(DOCS, "wiki", "index.html")
    with open(dest, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"🗺  wiki browse page: {os.path.getsize(dest)/1024:.0f} KB (+ "
          f"{os.path.getsize(os.path.join(DOCS, 'wiki', 'wiki-meta.js'))/1024:.0f} KB bundle, "
          f"{total} no-JS links)")


def build_wiki(pages):
    wiki_index=os.path.join(DOCS,"wiki")
    os.makedirs(wiki_index,exist_ok=True)
    summap = load_wiki_summaries()
    bents = _briefing_entities()
    type_order=["incidents","entities","concepts","vulnerabilities"]
    type_names={"incidents":"Incidents & Campaigns","entities":"Entities & Threat Actors","concepts":"Concepts & Frameworks","vulnerabilities":"Vulnerabilities & CVEs"}
    type_icons={"incidents":"🔥","entities":"🦠","concepts":"💡","vulnerabilities":"🛡️"}
    # write pages
    for ptype,map_ in pages.items():
        d=os.path.join(wiki_index,ptype)
        os.makedirs(d,exist_ok=True)
        for slug,info in map_.items():
            fm=info["fm"]; body=info["body"]
            title=fm.get("title") or slug.replace("-"," ").title()
            # linkmap resolved relative to this page's directory by md_to_html
            linkmap_rel={k: v for k,v in FLAT_LINKMAP.items()}
            content=md_to_html(body, linkmap_rel, os.path.join(d,slug+".html"))
            meta_lines=[f"{k}: {v}" for k,v in fm.items() if k in ("confidence","au_impact","affected_sectors","type","created","updated","tags","severity")]
            cl=lambda s: re.sub(r"\[\[+([^\]]+)\]\]+", r"\1", s)
            meta_lines=[cl(x) for x in meta_lines]
            meta_block=f'<div class="frontmatter">{" · ".join(esc(x) for x in meta_lines)}</div>' if meta_lines else ''
            # IoC corroboration badge — same shared rule as the daily pages and
            # the Story DB. Name + count only; no indicator value is ever rendered.
            _iocm=_ioc_matcher()
            _iochit=_iocm.primary(title+" "+body) if _iocm else None
            if _iochit:
                _d,_c,_x=_iochit
                _lab=_d if not _x else f"{_d} +{_x}"
                ioc_block=('<div class="iocblock" title="'+esc(_iocm.tooltip(_d,_c))+'">'
                           +'🎯 IOCs · '+esc(_lab)+'</div>'
                           +_iocm.indicator_details_html(title+" "+body))
            else:
                ioc_block=''
            # compute root-relative depth for nav/css links
            rp=os.path.relpath(DOCS, d)
            wiki_root = rp + "/" if not rp.endswith("/") else rp
            if wiki_root == "./": wiki_root = ""
            bf = bents.get(slug)
            if bf:
                brief_block = ('<div class="brief-banner">'
                               '<span class="bb-flag">Dossier</span>'
                               '<span class="bb-t">A full assessment of this actor is published.</span>'
                               f'<a href="{wiki_root}briefings/{bf["slug"]}.html">Read the dossier \u2192</a>'
                               '</div>')
            else:
                brief_block = ''
            # Provenance lives in frontmatter; a reader cannot see it there. Render it
            # as links unless the body already carries its own Source section (many
            # hand-written pages do, and duplicating it would look like a bug).
            srcblock = ""
            if not re.search(r"<h[23][^>]*>\s*(sources?|references)\b", content, re.I):
                items = []
                for s in _sources_list(fm.get("sources")):
                    if not s:
                        continue
                    m_dg = re.match(r"(?:.*/)?raw/digests/Cyber-Digest-(\d{4}-\d{2}-\d{2})\.md$", s)
                    if m_dg:
                        items.append(f'<li><a href="{wiki_root}daily/{m_dg.group(1)}.html">'
                                     f'Cyber Digest, {m_dg.group(1)}</a></li>')
                    elif s.startswith("http"):
                        label = re.sub(r"^https?://(www\.)?", "", s).rstrip("/")
                        items.append(f'<li><a href="{esc(s)}" rel="noopener">{esc(label)}</a></li>')
                if items:
                    srcblock = ('<section class="wiki-sources"><h2>Sources</h2><ul>'
                                + "".join(items) + '</ul></section>')
            page=f'''{head(title,'wiki/index.html', root=wiki_root)}
            <div class="container">
            <div class="crumb"><a href="{wiki_root}index.html">Home</a> · <a href="{wiki_root}wiki/index.html">Wiki</a> · {esc(type_names.get(ptype,ptype))}</div>
            {brief_block}
            <div class="wiki-body">{meta_block}{ioc_block}{content}{srcblock}</div>
            </div>{foot()}'''
            open(os.path.join(d,f"{slug}.html"),"w",encoding="utf-8").write(page)
    # The browse surface (Constellation) replaces the old card index. It is an
    # overlay on the same pages: every /wiki/<family>/<slug>.html keeps its URL.
    build_wiki_meta(pages)
    build_wiki_constellation_index(pages)

FLAT_LINKMAP={}
def exec_summary_html(r):
    """Render the executive summary (analysis narrative + key judgements) at the
    very top of a report page — above Cross-Sector Themes (BLUF, user request
    2026-08-22). Data schema in report JSON:
      "exec_summary": {"narrative": [para, ...],
                       "key_judgements": [{"judgement": "...", "confidence": "High|Moderate|Low"}]}
    Absent field -> renders nothing (older reports stay valid)."""
    es = r.get("exec_summary") or {}
    paras = es.get("narrative", [])
    kjs = es.get("key_judgements", [])
    if not paras and not kjs:
        return ""
    conf_cls = {"High": "green", "Moderate": "amber", "Low": "red"}
    parts = "".join(
        '<p style="margin:0 0 10px;font-size:13.5px;color:var(--text-secondary);line-height:1.6">'
        + esc(p) + '</p>'
        for p in paras
    )
    kj_html = ""
    if kjs:
        rows = []
        for i, k in enumerate(kjs, 1):
            conf = k.get("confidence", "")
            cls = conf_cls.get(conf, "blue")
            rows.append(
                '<div class="story" style="margin-bottom:0;padding:10px 0;border-bottom:1px solid var(--border-light)">'
                '<div style="display:flex;gap:10px;align-items:flex-start">'
                '<span class="tag purple" style="flex-shrink:0;margin-top:2px;border-radius:50%;width:26px;height:26px;justify-content:center;align-items:center;display:inline-flex;font-weight:700">' + str(i) + '</span>'
                '<div style="flex:1;min-width:0">'
                '<p style="margin:0 0 6px;font-size:13.5px;color:var(--text);line-height:1.5">' + esc(k.get("judgement", "")) + '</p>'
                '<span class="tag ' + cls + '" style="font-size:11px">Confidence: ' + esc(conf) + '</span>'
                '</div></div></div>'
            )
        kj_html = '<h3 style="margin:16px 0 8px;font-size:15px;font-weight:650">Key Judgements</h3>' + "".join(rows)
    return ('<div class="section" id="executive-summary">'
            '<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">'
            '<span style="font-size:1.6rem">\U0001F4CB</span>'
            '<h2 style="margin:0;font-size:22px"><span class="bar"></span>Executive Summary</h2>'
            '<span class="tag blue" style="margin-left:auto">Analysis</span></div>'
            + parts + kj_html + '</div>')

def themes_html(r):
    """Render the cross-sector themes list. Placed at the TOP of the report
    page (BLUF — bottom line up front, user request 2026-08-22) so the themes
    lead the page before the sector sections."""
    themes = r.get("cross_sector_themes", [])
    if not themes:
        return ""
    parts = []
    for i, t in enumerate(themes, 1):
        badges = "".join(
            '<span class="tag ' + SECTOR_TAG.get(s, "blue") + '" style="font-size:11px;margin:0 3px 3px 0">'
            + SECTOR_EMOJI.get(s, "") + ' ' + esc(s) + '</span>'
            for s in t.get("sectors", [])
        )
        parts.append(
            '<div class="story" style="margin-bottom:0;padding:14px 0;border-bottom:1px solid var(--border-light)">'
            '<div style="display:flex;gap:12px;align-items:flex-start">'
            '<span class="tag purple" style="flex-shrink:0;margin-top:2px;border-radius:50%;width:28px;height:28px;justify-content:center;align-items:center;display:inline-flex;font-weight:700">' + str(i) + '</span>'
            '<div style="flex:1;min-width:0">'
            '<h3 style="margin:0 0 5px;font-size:15.5px;font-weight:650">' + esc(t.get("title", "")) + '</h3>'
            '<p style="margin:0 0 8px;font-size:13px;color:var(--text-secondary);line-height:1.5">' + esc(t.get("desc", "")) + '</p>'
            '<div style="display:flex;gap:4px;flex-wrap:wrap">' + badges + '</div>'
            '</div></div></div>'
        )
    intro = r.get("theme_intro", "The bottom line up front: these themes cut across every sector-specific incident below, each listing the sectors it touches.")
    return ('<div class="section" id="cross-sector-themes">'
            '<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">'
            '<span style="font-size:1.6rem">\U0001F3AF</span>'
            '<h2 style="margin:0;font-size:22px"><span class="bar"></span>Cross-Sector Themes</h2>'
            '<span class="tag blue" style="margin-left:auto">' + str(len(themes)) + ' themes</span></div>'
            '<p style="margin:0 0 6px;font-size:13.5px;color:var(--text-secondary)">' + esc(intro) + '</p>'
            + "".join(parts) + '</div>')

def _anchor(name):
    """Stable, punctuation-free section anchor (handles 'Global (Macro)')."""
    import re as _re
    return _re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")


def _ev_badge(v):
    cls = {"Confirmed": "green", "Probable": "amber", "Reported": "blue",
           "Claimed": "red", "Thwarted": "blue"}.get(v, "blue")
    return ('<span class="tag ' + cls + '" style="font-size:10.5px">'
            + esc(v) + '</span>') if v else ""


def actors_html(r):
    """Render the actor/campaign roll-up — incidents grouped by who did it rather
    than by who suffered, which is where causation shows up rather than
    coincidence. Data: r['actor_rollup'] = [{actor, attribution, confidence,
    incidents, sectors[], summary}]."""
    rows_in = r.get("actor_rollup") or []
    if not rows_in:
        return ""
    conf_cls = {"High": "green", "Moderate": "amber", "Low": "red"}
    rows = []
    for a in rows_in:
        badges = "".join(
            '<span class="tag ' + SECTOR_TAG.get(s, "blue") + '" style="font-size:10.5px;margin:0 3px 3px 0">'
            + SECTOR_EMOJI.get(s, "") + ' ' + esc(s) + '</span>'
            for s in a.get("sectors", [])
        )
        conf = a.get("confidence", "")
        rows.append(
            '<div class="story" style="margin-bottom:0;padding:12px 0;border-bottom:1px solid var(--border-light)">'
            '<div style="display:flex;gap:10px;align-items:flex-start;flex-wrap:wrap">'
            '<div style="flex:1;min-width:220px">'
            '<h3 style="margin:0 0 3px;font-size:15px;font-weight:650">' + esc(a.get("actor", ""))
            + ' <span class="tag blue" style="font-size:10.5px">' + str(a.get("incidents", 0)) + ' datapoints</span></h3>'
            '<p style="margin:0 0 6px;font-size:13px;color:var(--text-secondary);line-height:1.5">' + esc(a.get("summary", "")) + '</p>'
            '<div style="font-size:11.5px;color:var(--text-dim);margin-bottom:6px">'
            + esc(a.get("attribution", ""))
            + (' &nbsp;' + '<span class="tag ' + conf_cls.get(conf, "blue") + '" style="font-size:10.5px">Confidence: ' + esc(conf) + '</span>' if conf else '')
            + '</div>'
            '<div style="display:flex;gap:4px;flex-wrap:wrap">' + badges + '</div>'
            '</div></div></div>'
        )
    return ('<div class="section" id="actors">'
            '<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">'
            '<span style="font-size:1.6rem">\U0001F3AD</span>'
            '<h2 style="margin:0;font-size:22px"><span class="bar"></span>Actors &amp; Campaigns</h2>'
            '<span class="tag blue" style="margin-left:auto">' + str(len(rows_in)) + ' tracked</span></div>'
            '<p style="margin:0 0 6px;font-size:13.5px;color:var(--text-secondary)">'
            'The same quarter cut by actor rather than by victim sector. Incidents grouped here are separate events attributed to a common actor or campaign.</p>'
            + "".join(rows) + '</div>')


def watchlist_html(r):
    """Render the forward-look watch-list — what to monitor next period and the
    indicator that would confirm it. Data: r['watchlist'] = [{signal, why,
    indicator}]."""
    items = r.get("watchlist") or []
    if not items:
        return ""
    rows = []
    for i, w in enumerate(items, 1):
        rows.append(
            '<div class="story" style="margin-bottom:0;padding:12px 0;border-bottom:1px solid var(--border-light)">'
            '<div style="display:flex;gap:10px;align-items:flex-start">'
            '<span class="tag amber" style="flex-shrink:0;margin-top:2px;border-radius:50%;width:26px;height:26px;justify-content:center;align-items:center;display:inline-flex;font-weight:700">' + str(i) + '</span>'
            '<div style="flex:1;min-width:0">'
            '<h3 style="margin:0 0 4px;font-size:15px;font-weight:650">' + esc(w.get("signal", "")) + '</h3>'
            '<p style="margin:0 0 6px;font-size:13px;color:var(--text-secondary);line-height:1.5">' + esc(w.get("why", "")) + '</p>'
            '<p style="margin:0;font-size:12.5px;color:var(--text-dim)"><strong>Indicator:</strong> ' + esc(w.get("indicator", "")) + '</p>'
            '</div></div></div>'
        )
    return ('<div class="section" id="watchlist">'
            '<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">'
            '<span style="font-size:1.6rem">\U0001F441\uFE0F</span>'
            '<h2 style="margin:0;font-size:22px"><span class="bar"></span>Watch-list</h2>'
            '<span class="tag amber" style="margin-left:auto">Next period</span></div>'
            '<p style="margin:0 0 6px;font-size:13.5px;color:var(--text-secondary)">'
            'Forward indicators for the coming period. Each states what would confirm the direction of travel.</p>'
            + "".join(rows) + '</div>')


def methodology_html(r):
    """Render the methodology / provenance block: collection window, how entries
    were selected and scored, evidence grades, and the pipeline disclosure.
    Data: r['methodology'] = {window, collection, ranking, grading, ai, caveats[]}"""
    m = r.get("methodology") or {}
    if not m:
        return ""
    rows = []
    for k, label in (("window", "Collection window"), ("collection", "Collection"),
                     ("ranking", "Ranking"), ("grading", "Evidence grading"),
                     ("ai", "How this is produced")):
        if m.get(k):
            rows.append('<p style="margin:0 0 9px;font-size:13px;color:var(--text-secondary);line-height:1.55">'
                        '<strong style="color:var(--text)">' + esc(label) + ':</strong> ' + esc(m[k]) + '</p>')
    caveats = m.get("caveats") or []
    cav_html = ""
    if caveats:
        cav_html = ('<p style="margin:12px 0 6px;font-size:13px;font-weight:650;color:var(--text)">Limitations</p>'
                    '<ul style="margin:0;padding-left:18px;font-size:13px;color:var(--text-secondary);line-height:1.55">'
                    + "".join('<li style="margin-bottom:5px">' + esc(c) + '</li>' for c in caveats)
                    + '</ul>')
    return ('<div class="section" id="methodology">'
            '<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">'
            '<span style="font-size:1.6rem">\U0001F4D0</span>'
            '<h2 style="margin:0;font-size:22px"><span class="bar"></span>Methodology &amp; Caveats</h2>'
            '<span class="tag blue" style="margin-left:auto">Provenance</span></div>'
            + "".join(rows) + cav_html + '</div>')


def build_reports(reports):
    """Build /reports/ section: index.html + one styled page per report JSON."""
    if not reports:
        return
    os.makedirs(os.path.join(DOCS, "reports"), exist_ok=True)

    # ---- Individual report pages ----
    for r in reports:
        slug = r["_slug"]
        sectors = r.get("sectors", [])
        total_inc = sum(len(s.get("incidents", [])) for s in sectors)
        full = sum(1 for s in sectors if len(s.get("incidents", [])) >= 3)
        incs_all = [i for s in sectors for i in s.get("incidents", [])]
        n_conf = sum(1 for i in incs_all if i.get("verification") in ("Confirmed", "Probable"))
        n_exp = sum(1 for i in incs_all if i.get("exploited_wild"))
        n_au = sum(1 for i in incs_all if i.get("au_relevance") in ("direct", "indirect"))
        n_folded = sum(len(i.get("folded") or []) for i in incs_all)
        n_also = sum(len(s.get("also_reported") or []) for s in sectors)
        prov = (esc(r.get("period", "")) + ' \u00b7 Generated ' + esc(r.get("generated", "")))
        if n_folded:
            prov += (' \u00b7 ' + str(n_folded + total_inc) + ' digest entries folded into '
                     + str(total_inc) + ' events')

        sec_html = []
        for sec in sectors:
            emoji = SECTOR_EMOJI.get(sec["name"], "\U0001F4CB")
            cls = SECTOR_TAG.get(sec["name"], "blue")
            badge_cls = SECTOR_TAG.get(sec["name"], "blue")
            incs_parts = []
            for i, inc in enumerate(sec.get("incidents", []), 1):
                url = inc.get("url", "")
                tier = int(inc.get("tier", 2))
                tlabel = TIER_LBL.get(tier, "")
                datebit = (' \u00b7 ' + esc(inc.get("date", ""))) if inc.get("date") else ""
                imp = inc.get("impact")
                impbit = (' \u00b7 <strong style="color:var(--accent-text)">Impact ' + esc(str(imp)) + '</strong>') if imp is not None else ""
                aubit = (' <span class="tag green" style="font-size:10px">AU/NZ</span>'
                         if inc.get("au_relevance") == "direct" else
                         (' <span class="tag blue" style="font-size:10px">AU/NZ indirect</span>'
                          if inc.get("au_relevance") == "indirect" else ""))
                note = inc.get("impact_note")
                notebit = ('<div style="font-size:11.5px;color:var(--text-dim);font-style:italic;margin-top:3px">'
                           + esc(note) + '</div>') if note else ""
                folded = inc.get("folded") or []
                foldbit = ""
                if folded:
                    foldbit = ('<div style="font-size:11.5px;color:var(--text-dim);margin-top:4px">'
                               'Also reported as part of this event: '
                               + "; ".join(esc(f.get("headline", "")) + (' (' + esc(f.get("date", "")) + ')' if f.get("date") else "")
                                           for f in folded) + '</div>')
                incs_parts.append(
                    '<div class="story" style="margin-bottom:0;padding:12px 0;border-bottom:1px solid var(--border-light)">'
                    '<div style="display:flex;gap:10px;align-items:flex-start">'
                    '<span class="tag ' + badge_cls + '" style="flex-shrink:0;margin-top:2px;border-radius:50%;width:26px;height:26px;justify-content:center;align-items:center;display:inline-flex;font-weight:700">' + str(i) + '</span>'
                    '<div style="flex:1;min-width:0">'
                    '<h3 style="margin:0 0 4px;font-size:15px;font-weight:600">' + esc(inc["headline"]) + '</h3>'
                    '<p style="margin:0 0 6px;font-size:13px;color:var(--text-secondary);line-height:1.45">' + esc(inc["summary"]) + '</p>'
                    '<div style="font-size:12px;color:var(--text-dim)">Source: '
                    '<a href="' + esc(url) + '" target="_blank" rel="noopener" style="color:var(--accent-text)">' + esc(inc.get("source", "")) + '</a>'
                    ' \u00b7 Tier ' + str(tier) + '/4 \u2014 ' + tlabel + datebit + impbit
                    + ' \u00b7 ' + _ev_badge(inc.get("verification", "")) + aubit +
                    '</div>' + notebit + foldbit + '</div></div></div>'
                )
            incs = "".join(incs_parts)

            chg = sec.get("change", {})
            chg_type = chg.get("type", "Thematic")
            chg_cls = CHG_CLS.get(chg_type, "blue")
            chg_html = ""
            if chg.get("change"):
                chg_src = ('<p style="margin:8px 0 0;font-size:11.5px;font-style:italic;color:var(--text-dim)">Source: ' + esc(chg.get("source", "")) + '</p>') if chg.get("source") else ""
                chg_html = ('<div class="card" style="align-self:start;padding:16px 18px;border-left:3px solid var(--accent)">'
                    '<div style="font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--text-dim);margin-bottom:6px">'
                    '<span class="tag ' + chg_cls + '" style="margin-right:6px">' + esc(chg_type) + '</span>Top ' + esc(chg_type.lower()) + ' change</div>'
                    '<h4 style="margin:0 0 6px;font-size:15px;font-weight:650;color:var(--text)">' + esc(chg.get("change", "")) + '</h4>'
                    '<p style="margin:0;font-size:13px;color:var(--text-secondary);line-height:1.5">' + esc(chg.get("detail", "")) + '</p>'
                    + chg_src + '</div>')

            anchor = _anchor(sec["name"])
            scope = sec.get("scope", "")
            scope_html = ('<p style="margin:0 0 12px;font-size:12.5px;color:var(--text-dim)">'
                          + esc(scope) + '</p>') if scope else ""
            also = sec.get("also_reported") or []
            also_html = ""
            if also:
                also_html = ('<p style="margin:14px 0 0;font-size:12px;color:var(--text-dim);line-height:1.5">'
                             '<strong>Also reported in this window:</strong> '
                             + "; ".join(esc(a.get("headline", "")) for a in also) + '</p>')
            sec_html.append(
                '<div class="section" id="' + esc(anchor) + '">'
                '<div style="display:flex;align-items:center;gap:10px;margin-bottom:10px">'
                '<span style="font-size:1.6rem">' + emoji + '</span>'
                '<h2 style="margin:0;font-size:22px"><span class="bar"></span>' + esc(sec["name"]) + '</h2>'
                '<span class="tag ' + cls + '" style="margin-left:auto">' + str(len(sec.get("incidents", []))) + ' event' + ('s' if len(sec.get("incidents", [])) != 1 else '') + '</span></div>'
                + scope_html +
                '<div class="grid" style="grid-template-columns:1.9fr 1fr;gap:20px;align-items:start">'
                '<div>' + incs + also_html + '</div>' + chg_html + '</div></div>'
            )
        sec_html_s = "".join(sec_html)

        toc_parts = []
        for s in sectors:
            anchor = _anchor(s["name"])
            toc_parts.append(
                '<a href="#' + esc(anchor) + '" class="tag ' + SECTOR_TAG.get(s["name"], "blue") + '" style="text-decoration:none;margin:0 4px 4px 0;display:inline-block">'
                + SECTOR_EMOJI.get(s["name"], "\U0001F4CB") + ' ' + esc(s["name"]) + '</a>'
            )
        toc = "".join(toc_parts)

        jump = ('<a href="#executive-summary" class="tag blue" style="text-decoration:none;margin:0 4px 4px 0;display:inline-block">\U0001F4CB Executive Summary</a>'
                '<a href="#cross-sector-themes" class="tag blue" style="text-decoration:none;margin:0 4px 4px 0;display:inline-block">\U0001F3AF Themes</a>'
                '<a href="#actors" class="tag blue" style="text-decoration:none;margin:0 4px 4px 0;display:inline-block">\U0001F3AD Actors</a>'
                '<a href="#watchlist" class="tag amber" style="text-decoration:none;margin:0 4px 4px 0;display:inline-block">\U0001F441\uFE0F Watch-list</a>'
                '<a href="#methodology" class="tag blue" style="text-decoration:none;margin:0 4px 4px 0;display:inline-block">\U0001F4D0 Methodology</a>')
        page = head(esc(r["report_title"]), "reports/", root="../") + (
            '<div class="hero hero-band"><div class="kicker">// incident review</div>'
            '<h1>' + esc(r["report_title"]) + '</h1>'
            '<p class="sub">' + esc(r.get("subtitle", "")) + '</p>'
            '<p style="margin:10px 0 0;font-size:12.5px;color:var(--text-muted)">' + prov + '</p>'
            '<div class="stats">'
            '<div class="stat"><span class="num">' + str(len(sectors)) + '</span> Sectors</div>'
            '<div class="stat"><span class="num">' + str(total_inc) + '</span> Events</div>'
            '<div class="stat"><span class="num">' + str(n_conf) + '</span> Confirmed or probable</div>'
            '<div class="stat"><span class="num">' + str(n_exp) + '</span> Actively exploited</div>'
            '<div class="stat"><span class="num">' + str(n_au) + '</span> AU/NZ nexus</div>'
            '</div>'
            '<div class="crumb"><a href="../index.html">Home</a> \u00b7 <a href="index.html">Reports</a> \u00b7 ' + esc(r["report_title"]) + '</div>'
            '<div class="section" style="margin-top:6px"><div style="display:flex;gap:6px;flex-wrap:wrap">'
            + jump + toc + '</div></div>'
            '</div>'
            + exec_summary_html(r)
            + themes_html(r)
            + actors_html(r)
            + watchlist_html(r)
            + sec_html_s
            + methodology_html(r)
            + foot()
        )
        open(os.path.join(DOCS, "reports", slug + ".html"), "w", encoding="utf-8").write(page)

    # ---- Reports index page ----
    cards_parts = []
    for r in reports:
        ninc = sum(len(s.get("incidents", [])) for s in r.get("sectors", []))
        nsect = len(r.get("sectors", []))
        unit = "events" if r.get("impact_model") else "incidents"
        cards_parts.append(
            '<a class="card" href="' + esc(r["_slug"]) + '.html">'
            '<h3>' + esc(r["report_title"]) + '</h3>'
            '<div class="meta">' + esc(r.get("period", "")) + ' \u00b7 ' + str(nsect) + ' sectors \u00b7 ' + str(ninc) + ' ' + unit + '</div>'
            '<p class="card-summary">' + esc(r.get("subtitle", "")) + '</p>'
            '<span class="go">Open \u2192</span></a>'
        )
    cards = "".join(cards_parts)
    html = head("Reports", "reports/", root="../") + (
        '<div class="hero hero-band"><div class="kicker">// insights</div>'
        '<h1>Reports</h1>'
        '<p class="sub">Sector incident reviews and analysis editions beyond the daily and monthly digests.</p></div>'
        '<div class="grid cards">' + cards + '</div>'
        + foot()
    )
    open(os.path.join(DOCS, "reports", "index.html"), "w", encoding="utf-8").write(html)

# ---------------- Briefings: long-form dossiers ----------------
# Source of truth is the vault: Wiki/briefings/<slug>.md, one canonical file per
# actor, updated in place (no dated duplicates). The markdown body is the article
# HTML — hero plus sections — so the file stays legible in Obsidian and the build
# supplies only the chrome. Images sit beside it in Wiki/briefings/assets/ and are
# copied through to docs/briefings/assets/.
BRIEFINGS_SUB = "Wiki/briefings"

# A rendered dossier opens with its own <header class="d-hero">, then (formerly)
# a hand-maintained .d-tocstrip, then one <section id="..."> per numbered part.
# The rail is generated from those sections so it cannot drift from the document.
_DOC_SEC_RE = re.compile(r'<section\s+id="([^"]+)"[^>]*>(.{0,900}?</h2>)', re.S)
_DOC_STRIP_RE = re.compile(r'<div class="d-tocstrip">.*?</div>\s*', re.S)

DOSSIER_RAIL_JS = """<script>
(function(){
var nav=document.getElementById('dossier-toc');if(!nav)return;
var btn=document.getElementById('dossier-toc-toggle');
function narrow(){return window.matchMedia('(max-width:1079px)').matches;}
function setToc(open){if(!btn)return;nav.classList.toggle('toc-collapsed',!open);
btn.setAttribute('aria-expanded',open?'true':'false');}
if(btn){
setToc(!narrow());
btn.addEventListener('click',function(){setToc(nav.classList.contains('toc-collapsed'));});
/* Collapsing the block above the content would shift the target by its own
   height, cancelling the browser's anchor scroll: close, force reflow, then
   navigate (same fix the daily rail uses). Desktop stays native. */
Array.prototype.forEach.call(nav.querySelectorAll('#dossier-toc-list a'),function(a){
a.addEventListener('click',function(e){
if(!narrow())return;
var id=(a.getAttribute('href')||'').slice(1);
var el=id&&document.getElementById(id);if(!el)return;
e.preventDefault();setToc(false);void nav.offsetHeight;
if(location.hash==='#'+id){el.scrollIntoView();}else{location.hash='#'+id;}
});
});
}
var secs=[].slice.call(document.querySelectorAll('.d-docmain section[id]'));
var links=[].slice.call(nav.querySelectorAll('#dossier-toc-list a'));
function spy(){
var cur=secs.length?secs[0].id:'';
secs.forEach(function(s){if(s.getBoundingClientRect().top<150)cur=s.id;});
links.forEach(function(l){
var on=l.getAttribute('data-section')===cur;
if(on!==l.classList.contains('active')){
l.classList.toggle('active',on);
if(on){l.setAttribute('aria-current','location');}else{l.removeAttribute('aria-current');}
}});
}
window.addEventListener('scroll',spy,{passive:true});
spy();
})();
</script>
"""


def _dossier_rail(body, tail=""):
    """(pre_sections_html, rail+document wrapper) for a rendered dossier body.

    Everything before the first <section> (the hero, and any intro paragraph a
    dossier wants full-bleed) stays outside the two-column grid; the numbered
    sections go in the right-hand column beside the sticky rail. A body with no
    <section> at all is returned untouched so an unusual dossier still renders.

    `tail` is appended inside the article column, after the last section, so
    end-of-file modules (the cross-reference cards) line up with the prose rather
    than with the rail's left edge.
    """
    body = _DOC_STRIP_RE.sub("", body, count=1)
    first = re.search(r'<section\s+id="', body)
    if not first:
        return body, ""
    pre, rest = body[:first.start()], body[first.start():]
    items = []
    for n, m in enumerate(_DOC_SEC_RE.finditer(rest), start=1):
        sid, head = m.group(1), m.group(2)
        num_m = re.search(r'class="d-secnum">([^<]*)<', head)
        h2_m = re.search(r'<h2[^>]*>(.*?)</h2>', head, re.S)
        num = html.unescape(num_m.group(1)).strip() if num_m else f"{n:02d}"
        title = html.unescape(re.sub(r'<[^>]+>', '', h2_m.group(1))).strip() if h2_m else sid
        items.append(
            f'<a href="#{esc(sid)}" data-section="{esc(sid)}">'
            f'<span class="d-rail-n">{esc(num)}</span>'
            f'<span class="d-rail-label">{esc(title)}</span></a>')
    if not items:
        return body, ""
    rail = ('<nav class="d-rail" id="dossier-toc" aria-label="Table of contents">'
            '<h3>Sections</h3>'
            '<button type="button" id="dossier-toc-toggle" aria-expanded="true" '
            'aria-controls="dossier-toc-list"><span>Contents</span>'
            '<span class="d-rail-chev" aria-hidden="true">\u25be</span></button>'
            '<div id="dossier-toc-list">' + "".join(items) + '</div></nav>')
    return pre, (f'<div class="d-docwrap">{rail}'
                 f'<div class="d-docmain">{rest}{tail}</div></div>')


def _briefings_load():
    """[{slug, path, fm, body}] for every dossier, newest first."""
    d = os.path.join(VAULT, BRIEFINGS_SUB)
    out = []
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".md"):
            continue
        p = os.path.join(d, fn)
        try:
            fm, body = parse_md(open(p, encoding="utf-8").read())
        except OSError:
            continue
        if str(fm.get("published", "")).strip().lower() == "false":
            continue
        out.append({"slug": fn[:-3], "path": p, "fm": fm, "body": body})
    out.sort(key=lambda b: (b["fm"].get("date") or ""), reverse=True)
    return out


def _briefing_css():
    p = os.path.join(ROOT, "templates", "briefing.css")
    try:
        return open(p, encoding="utf-8").read()
    except OSError:
        print("⚠️  templates/briefing.css missing — briefings will render unstyled")
        return ""


def _sources_list(v):
    """Normalise a frontmatter `sources:` value into a list of strings.

    It can arrive as a real list (block sequence), an inline list still wrapped in
    its own brackets, or a quoted single value. Three shapes, one accessor — every
    caller that reaches for `fm["sources"]` should use this.
    """
    if not v:
        return []
    if isinstance(v, (list, tuple)):
        items = list(v)
    else:
        s = str(v).strip()
        if s in ("", "[]"):
            return []
        items = re.findall(r"['\"]([^'\"]+)['\"]", s)
        if not items:
            items = [x.strip() for x in s.strip("[]").split(",") if x.strip()]
    return [str(x).strip().strip('"').strip("'") for x in items if str(x).strip()]


def _prov_count(v):
    """Number of entries in a page's frontmatter `sources:` list.

    The frontmatter parser hands this back as a *stringified* list, e.g.
    "['raw/digests/Cyber-Digest-2026-09-30.md', 'https://example.com/x']", so
    splitting on commas alone leaves the quotes attached and every entry fails
    an `.endswith('.md')` test. Parse the quoted entries first; fall back to a
    plain split for unquoted forms.
    """
    if not v:
        return 0
    if isinstance(v, (list, tuple)):
        return len(v)
    s = str(v).strip()
    if s.isdigit():          # dossiers declare `sources: 88` — a count, not a list
        return int(s)
    items = re.findall(r"['\"]([^'\"]+)['\"]", s)
    if not items:
        items = [x for x in re.split(r"[,\[\]\s]+", s) if x]
    return len(items)


_BRIEF_ENTITY_CACHE: list = [None]


def _briefing_entities():
    """{entity_slug: briefing} keyed by the dossier's own `entity:` frontmatter.

    One briefing per actor is enforced by the data shape: two dossiers claiming
    the same entity would collide here, which is the intended failure.
    """
    if _BRIEF_ENTITY_CACHE[0] is None:
        _BRIEF_ENTITY_CACHE[0] = {b["fm"]["entity"]: b for b in _briefings_load()
                                  if b["fm"].get("entity")}
    return _BRIEF_ENTITY_CACHE[0]


# ---------------- Cross-references between files ----------------
# A dossier body may point at another file of ours — another dossier, a wiki
# entity, an incident record — with a token the build resolves:
#
#     [[dossier:shinyhunters-court-record|what the court record actually says]]
#     [[entity:lapsus|LAPSUS$]]
#
# The token, not a bare href, is the authoring form. A hard-coded
# `href="slug.html"` only resolves while the file sits in the same output
# directory, breaks Obsidian's graph and its link audit, and rots silently when
# a slug is renamed. An unresolved token is a build error, not a dead link in
# production.
# The target half accepts an exact slug (`entity:lapsus`) or a free-text title
# fragment (`incident:salesforce and servicenow portals`). Incident slugs run to
# 80 characters, so requiring the exact slug made the token unusable; a fragment
# is resolved against titles and must match exactly one file, or the build stops.
XREF_RE = re.compile(r"\[\[(dossier|entity|concept|incident|vulnerability):"
                     r"([^\]|\n]+?)\|([^\]\n]+)\]\]")
XREF_GLYPH = '<span class="g" aria-hidden="true">&#8250;</span>'
_WIKI_TYPE_DIR = {"entity": "entities", "concept": "concepts",
                  "incident": "incidents", "vulnerability": "vulnerabilities"}
_XREF_LABEL = {"entity": "Actor / entity file", "incident": "Incident record",
               "concept": "Concept note", "vulnerability": "Vulnerability note"}
_XREF_INDEX_CACHE: list = [None]
WIKI_PAGES = {}          # set by main() so the xref index reuses the scan


def _wiki_dek(body):
    """First prose line of a wiki page, as a card subtitle."""
    for line in (body or "").splitlines():
        s = line.strip()
        if not s or s.startswith(("#", "|", ">", "---")):
            continue
        s = re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", s)
        s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"[*_`]", "", s)
        return (s[:177] + "\u2026") if len(s) > 180 else s
    return ""


_EMOJI_RUN = re.compile(
    "[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u27BF\u2B00-\u2BFF"
    "\u25A0-\u25FF\u2500-\u257F\uFE0F\u20E3]")


def _clean_dek(s, limit=180):
    """A card subtitle that is safe to print.

    `load_wiki_summaries()` strips the dashboard's trailing confidence glyphs
    (`●◐○`), but severity runs are written with emoji (`· 🔴 · 🔴 …`) and survive
    that strip — a vulnerability card then renders a wall of red circles. Remove
    symbol runs, tidy the separators they leave behind, and cut on a word
    boundary so the card never ends mid-word.
    """
    s = _EMOJI_RUN.sub(" ", str(s or ""))
    s = re.sub(r"\s*[\u00b7\u2022\u00b7]\s*(?=[\u00b7\u2022]|$)", " ", s)
    s = re.sub(r"(\s*[\u00b7\u2022]\s*)+$", "", s)
    s = re.sub(r"\s+", " ", s).strip(" -\u2013\u2014,")
    if len(s) > limit:
        cut = s[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
        return cut + "\u2026"
    return s


def _xref_index():
    """{`type:slug` -> card metadata} for every citable file on the site.

    Cards are metadata only — the body prose stays in the source markdown. The
    hover copy is served from docs/data/xref.json, so only the fields a card
    shows travel to the browser.
    """
    if _XREF_INDEX_CACHE[0] is not None:
        return _XREF_INDEX_CACHE[0]
    idx = {}
    for b in _briefings_load():
        fm = b["fm"]
        kind = str(fm.get("kind", "dossier")).strip().lower()
        bits = []
        if fm.get("words"):
            bits.append(f"{fm['words']} words")
        if _prov_count(fm.get("sources")):
            bits.append(f"{_prov_count(fm.get('sources'))} sources")
        idx["dossier:" + b["slug"]] = {
            "url": f"briefings/{b['slug']}.html",
            "k": "Threat actor file" if kind == "threat-actor" else "Dossier",
            "t": fm.get("title") or b["slug"].replace("-", " ").title(),
            "d": fm.get("revised") or fm.get("date") or "",
            "r": fm.get("revised") or "",
            "p": _clean_dek(fm.get("subtitle", "")),
            "m": " \u00b7 ".join(bits),
        }
    pages = WIKI_PAGES or scan_wiki()[0]
    sums = load_wiki_summaries()
    for ttype, subdir in _WIKI_TYPE_DIR.items():
        for slug, p in (pages.get(subdir) or {}).items():
            fm = p["fm"]
            n = _prov_count(fm.get("sources"))
            bits = [f"{n} source{'' if n == 1 else 's'}"] if n else []
            if fm.get("confidence"):
                bits.append(f"{fm['confidence']} confidence")
            idx[f"{ttype}:{slug}"] = {
                "url": f"wiki/{subdir}/{slug}.html",
                "k": _XREF_LABEL[ttype],
                "t": fm.get("title") or slug.replace("-", " "),
                "d": str(fm.get("updated") or fm.get("created") or ""),
                "r": "",
                "p": _clean_dek(sums.get(slug) or _wiki_dek(p["body"])),
                "m": " \u00b7 ".join(bits) or f"Wiki {ttype}",
            }
    _XREF_INDEX_CACHE[0] = idx
    return idx


def _xref_key(ttype, raw, where=""):
    """`type:slug` -> resolved index key, accepting a unique title fragment."""
    raw = re.sub(r"\s+", " ", raw).strip()
    if re.fullmatch(r"[a-z0-9][a-z0-9-]*", raw):
        key = f"{ttype}:{raw}"
        if key in _xref_index():
            return key
        raise SystemExit(f"\u2717 cross-reference target not found: [[{key}]] in {where}")
    needle = raw.lower()
    hits = [k for k, e in _xref_index().items()
            if k.split(":", 1)[0] == ttype and needle in str(e.get("t") or "").lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SystemExit(f"\u2717 no {ttype} page matching \"{raw}\" (from {where})")
    raise SystemExit(f"\u2717 ambiguous cross-reference \"{raw}\" in {where}: {', '.join(hits[:6])}")


def _xref_resolve(html, root, where="", used=None, citing_date=""):
    """Rewrite `[[type:slug|text]]` tokens into resolved, styled links.

    Raises SystemExit on an unknown target: a cross-reference that silently
    renders as plain text is worse than a failed build, because the reader never
    learns the file is missing.
    """
    idx = _xref_index()

    def rep(m):
        key = _xref_key(m.group(1), m.group(2), where)
        ent = idx.get(key)
        if used is not None and key not in used:
            used.append(key)   # ordered by first appearance: card order must be stable
        badge = ""
        if ent.get("r") and citing_date and ent["r"] > str(citing_date):
            badge = '<span class="stale">revised since</span>'
        return (f'<a class="xref" href="{root}{ent["url"]}" data-x="{esc(key)}">'
                f'{m.group(3)}{XREF_GLYPH}</a>{badge}')

    return XREF_RE.sub(rep, html)


def _write_xref_json(idx, keys):
    """docs/data/xref.json — the hover-card copy, for referenced files only."""
    payload = {k: {f: idx[k][f] for f in ("k", "t", "d", "p", "m")}
               for k in sorted(keys) if k in idx}
    out_dir = os.path.join(DOCS, "data")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "xref.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    return len(payload)


def _xref_targets(fm):
    """Dossier frontmatter `companion:` + `related:` as a list of target keys.

    `related` accepts bare slugs (read as dossiers) or explicit `type:slug`.
    """
    out = []
    comp = str(fm.get("companion", "")).strip()
    if comp:
        out.append(comp if ":" in comp else f"dossier:{comp}")
    rel = fm.get("related")
    items = rel if isinstance(rel, (list, tuple)) else re.findall(
        r"[\w:-]+", str(rel or ""))
    for r in items:
        r = str(r).strip().strip("'\"")
        if r and ":" not in r:
            r = f"dossier:{r}"
        if r and r not in out:
            out.append(r)
    return out


def _dossier_thread_html(b, idx, cites, root="../"):
    """End-of-file modules: what this file continues into, and who cites it.

    Both halves are data, not decoration: the outgoing cards come from the
    dossier's own resolved links (plus `companion:`/`related:`), the incoming
    list from the same link graph read backwards.
    """
    cards, seen = [], set()
    for key in _xref_targets(b["fm"]) + list(b["_used"]):
        if key in seen or key not in idx:
            continue
        seen.add(key)
        e = idx[key]
        cards.append(
            f'<a class="xcard" href="{root}{e["url"]}">'
            f'<span class="xk">{esc(e["k"])}</span>'
            f'<span class="xt">{esc(e["t"])}</span>'
            f'<span class="xp">{esc(e["p"])}</span>'
            f'<span class="xm">{esc(e["m"])}</span></a>')
        if len(cards) >= 4:      # four fits the auto-fit grid; a fifth cramps it
            break
    back = [c for c in cites.get("dossier:" + b["slug"], []) if c != b["slug"]]
    if not cards and not back:
        return ""
    out = ['<div class="d-thread">']
    if cards:
        out.append('<div class="d-thread-head"><span>The file continues</span>'
                   '<em>linked from this dossier</em></div>'
                   '<div class="d-thread-grid">' + "".join(cards) + '</div>')
    if back:
        links = "".join(
            f'<a href="{root}briefings/{esc(s)}.html">'
            f'{esc(idx["dossier:" + s]["t"] if "dossier:" + s in idx else s)}</a>'
            for s in back)
        out.append(f'<div class="d-cited"><b>Cited in</b> {links}</div>')
    out.append("</div>")
    return "".join(out)


def _wiki_tier(p):
    """Depth tier for a wiki entry: (tier, score 0-10).

    Evidence is weighted first and length is capped, so padding a page cannot
    promote it. Bands: dossier >= 8, brief >= 5, else stub (no badge).
    Rationale and the measured corpus distribution: mockups/briefings-2026-12/PLAN.md.
    """
    ev = p.get("cites", 0) + len(p.get("sources", [])) + p.get("prov", 0)
    s = 3 if ev >= 8 else 2 if ev >= 5 else 1 if ev >= 2 else 0
    n = len(p.get("sections", []))
    s += 2 if n >= 4 else 1 if n >= 2 else 0
    w = p.get("words", 0)
    s += 2 if w >= 1200 else 1 if w >= 400 else 0
    i = len(p.get("in", []))
    s += 2 if i >= 5 else 1 if i >= 2 else 0
    if p.get("briefing"):
        s += 1
    if ev == 0:
        # No provenance at all. A page can be long and heavily linked and still
        # have nothing behind it — connectivity is not evidence, so it cannot
        # promote. (mitre-attack: 1,046 words, 39 inbound links, 0 sources.)
        return "stub", min(s, 4)
    # A single source is a citation, not depth: without the ev>=2 guard a 195-word
    # entity carrying one MITRE group link reaches "brief" on connectivity alone.
    return ("dossier" if s >= 8
            else "brief" if (s >= 5 and ev >= 2)
            else "stub"), s


# ---- dossier record card ------------------------------------------------
# Eight fixed fields, fixed order, frontmatter-driven. The point is
# comparability: a reader who has learned dossier #1 can read dossier #4 at a
# glance, and the wiki entity page renders the same keys in short form.
_RECORD_CHIP = {"high": "d-high", "moderate": "d-mod", "mod-high": "d-high",
                "moderate-high": "d-high", "low": "d-low"}


def _record_date(v):
    """ISO date -> '5 Dec 2026'. Anything unparseable passes through unchanged."""
    s = str(v or "").strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if not m:
        return s
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%d").strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return s


def _dossier_record(fm, body):
    """The record card that opens a threat-actor dossier.

    Everything is frontmatter: a dossier that omits a key renders one fewer cell
    and the grid reflows, so nothing ever prints an empty label. A non-actor
    file — an evidence review — gets no card at all, because every field would
    be empty by definition.
    """
    if str(fm.get("kind", "")).strip().lower() != "threat-actor":
        return ""
    cells = []

    def cell(label, value, note="", mono=False):
        value = str(value or "").strip()
        if not value:
            return
        cls = "d-rv d-rmono" if mono else "d-rv"
        cells.append('<div class="d-rec"><div class="d-rk">%s</div>'
                     '<div class="%s">%s%s</div></div>'
                     % (esc(label), cls, value,
                        '<small>%s</small>' % note if note else ""))

    cell("Actor class", fm.get("actor_class"), fm.get("actor_note"))
    cell("State sponsor", fm.get("sponsor"), fm.get("sponsor_note"))
    cell("Tracking", fm.get("tracking"), fm.get("tracking_note"), mono=True)
    cell("Operational status", fm.get("status"), fm.get("status_note"))
    cell("First observed", fm.get("first_observed"), fm.get("first_observed_note"))

    n_ledger = body.count('class="d-cx-entry"')
    if n_ledger:
        cell("Attributed incidents", "%d ledger entries" % n_ledger,
             fm.get("ledger_note"))
    elif fm.get("incidents"):
        cell("Attributed incidents", fm.get("incidents"))

    conf = str(fm.get("confidence") or "").strip()
    if conf:
        chip = _RECORD_CHIP.get(conf.lower(), "")
        cell("Confidence", '<span class="d-chip%s">%s</span>'
             % (" " + chip if chip else "", esc(conf)),
             fm.get("confidence_note"))

    reviewed = fm.get("reviewed") or fm.get("revised") or fm.get("date")
    published = fm.get("date")
    cell("Last reviewed", _record_date(reviewed),
         "First published %s" % _record_date(published)
         if published and str(published) != str(reviewed) else "")

    if not cells:
        return ""
    bits = []
    if fm.get("words"):
        bits.append("%s words" % (f"{int(fm['words']):,}" if str(fm["words"]).isdigit()
                                  else fm["words"]))
    if _prov_count(fm.get("sources")):
        bits.append("%d sources" % _prov_count(fm.get("sources")))
    if reviewed:
        bits.append("reviewed %s" % _record_date(reviewed))
    return ('<div class="d-record"><div class="d-record-head">'
            '<span class="d-rt">Record</span><span class="d-rsp"></span>'
            '<span class="d-rrev">%s</span></div>'
            '<div class="d-record-grid">%s</div></div>'
            % (esc(" \u00b7 ".join(bits)), "".join(cells)))


def _dossier_jsonld(fm, slug, title):
    """Article/Report structured data for one dossier.

    The site-wide JSONLD describes the WebSite; a 16,000-word assessment needs
    its own object with a date, or search engines treat it as an undated page.
    """
    kind = str(fm.get("kind", "")).strip().lower()
    url = "%s/briefings/%s.html" % (SITE_BASE, slug)
    obj = {
        "@context": "https://schema.org",
        "@type": "Article" if kind == "evidence review" else "Report",
        "headline": title,
        "description": fm.get("subtitle", ""),
        "url": url,
        "mainEntityOfPage": url,
        "datePublished": fm.get("date", ""),
        "dateModified": fm.get("revised") or fm.get("date", ""),
        "inLanguage": "en-AU",
        "isPartOf": {"@type": "WebSite", "name": "Cyber Digest",
                     "url": SITE_BASE + "/"},
        "publisher": {"@type": "Organization", "name": "Cyber Digest",
                      "url": SITE_BASE + "/"},
    }
    if kind == "threat-actor":
        obj["about"] = {"@type": "Thing", "name": title}
    if str(fm.get("words", "")).isdigit():
        obj["wordCount"] = int(fm["words"])
    obj = {k: v for k, v in obj.items() if v not in ("", None)}
    return ('<script type="application/ld+json">%s</script>'
            % json.dumps(obj, ensure_ascii=False))


BRIEF_INDEX_CSS = """<style>
/* Briefings index — promotion bar + nested companions. Site tokens only, so the
   light/dark switch needs no extra rules. */
.d-promo{margin:26px 0 34px;border:1px solid var(--border-light);background:var(--surface);border-radius:10px;overflow:hidden}
.d-promohead{display:flex;align-items:center;gap:12px;padding:11px 18px;border-bottom:1px solid var(--border);background:var(--surface2)}
.d-promot{font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:.2em;text-transform:uppercase;color:var(--text-dim)}
.d-promosp{flex:1}
.d-promon{font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:.1em;color:var(--text-dim)}
.d-promogrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1px;background:var(--border)}
.d-promocell{background:var(--surface);padding:16px 18px}
.d-promonum{font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:.14em;color:var(--accent-text);margin-bottom:8px}
.d-promocrit{font-size:14px;font-weight:600;letter-spacing:-.1px;margin-bottom:6px}
.d-promothr{display:inline-block;font-family:'JetBrains Mono',monospace;font-size:11px;color:var(--tag-amber-text);background:var(--tag-amber-bg);padding:2px 7px;border-radius:3px;margin-bottom:9px}
.d-promocell p{font-size:12.5px;color:var(--text-muted);line-height:1.5;margin:0}
.d-promofoot{padding:11px 18px;border-top:1px solid var(--border);font-size:12.5px;color:var(--text-dim)}
.d-promofoot b{color:var(--text-secondary);font-weight:600}
.d-shelf-grid{display:flex;flex-direction:column;gap:18px}
.d-shelf p{max-width:80ch}
.d-shelf h3{margin:0 0 2px}
.d-shelf h3 a{color:var(--text)}
.d-shelf.d-feature{border-left:3px solid var(--accent);padding:22px 24px}
.d-cardmeta{font-family:'JetBrains Mono',monospace;font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--text-dim);margin-top:10px}
.d-shelf .go a{color:var(--accent-text)}
.d-comp{margin-top:16px;padding:14px 0 0 32px;border-top:1px solid var(--border);position:relative}
.d-comp::before{content:"\\21b3";position:absolute;left:6px;top:12px;color:var(--text-dim);font-size:14px}
.d-complab{font-family:'JetBrains Mono',monospace;font-size:9.5px;letter-spacing:.18em;text-transform:uppercase;color:var(--text-dim);margin-bottom:5px}
.d-comp h4{font-size:14.5px;font-weight:600;margin:0 0 4px;letter-spacing:-.1px}
.d-comp h4 a{color:var(--text)}
.d-comp p{font-size:12.5px;color:var(--text-muted);line-height:1.5;margin:0;flex:0}
.d-compmeta{font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--text-dim);margin-top:7px}
.d-compmeta a{color:var(--accent-text)}
@media(max-width:860px){.d-promogrid{grid-template-columns:1fr}}
@media print{.d-promo{break-inside:avoid}}
</style>"""


def build_briefings(briefings):
    """docs/briefings/<slug>.html for each dossier, plus the index."""
    if not briefings:
        return
    out_dir = os.path.join(DOCS, "briefings")
    os.makedirs(out_dir, exist_ok=True)
    src_assets = os.path.join(VAULT, BRIEFINGS_SUB, "assets")
    if os.path.isdir(src_assets):
        shutil.copytree(src_assets, os.path.join(out_dir, "assets"), dirs_exist_ok=True)
    css = _briefing_css()
    idx = _xref_index()
    cites = {}                      # target key -> [citing dossier slugs]
    for b in briefings:
        fm = b["fm"]
        used = []
        b["_used"] = used
        b["body"] = _xref_resolve(
            b["body"], "../", where=f"Wiki/briefings/{b['slug']}.md", used=used,
            citing_date=str(fm.get("revised") or fm.get("date") or ""))
        for key in used:
            cites.setdefault(key, []).append(b["slug"])
    for b in briefings:
        fm = b["fm"]
        title = fm.get("title") or b["slug"].replace("-", " ").title()
        page_title = (f"{title} — threat actor dossier"
                      if str(fm.get("kind", "")).strip().lower() == "threat-actor"
                      else f"{title} — {str(fm.get('kind', 'dossier')).replace('-', ' ')}")
        url = f"{SITE_BASE}/briefings/{b['slug']}.html"
        page = head(page_title, "reports/", root="../", og={
            "type": "article",
            "description": fm.get("subtitle", ""),
            "url": url,
            "canonical": url,
            "jsonld": _dossier_jsonld(fm, b["slug"], title),
        })
        page = page.replace("</head>", f"<style>{css}</style>\n</head>", 1)
        pre, docwrap = _dossier_rail(b["body"], tail=_dossier_thread_html(b, idx, cites))
        record = _dossier_record(fm, b["body"])
        if record and "</header>" in pre:
            pre = pre.replace("</header>", "</header>\n" + record, 1)
        page += pre + docwrap
        page += DOSSIER_RAIL_JS
        page += (f'<script src="../assets/xref.js?v={_asset_version("assets/xref.js")}" '
                 f'data-xrefs="../data/xref.json"></script>\n')
        page += foot()
        with open(os.path.join(out_dir, b["slug"] + ".html"), "w", encoding="utf-8") as f:
            f.write(page)
    print(f"🔗 xref: {_write_xref_json(idx, set(cites) | {k for k in idx if k.startswith('dossier:')})} "
          f"card(s) indexed, {sum(len(v) for v in cites.values())} resolved link(s)")
    # A dossier that links nowhere has no way of showing the reader that the rest
    # of the corpus exists. Warn rather than fail: a brand-new dossier may legitimately
    # land before the files it should point at.
    orphan = [b["slug"] for b in briefings if not b["_used"]]
    if orphan:
        print(f"⚠️  dossiers with no cross-references: {', '.join(orphan)}")

    # Coverage, not just resolution. The resolver proves every token points at a
    # real file; it says nothing about the files the prose names without linking
    # to them. Report the gap — a warning, never a failure, because a named
    # subject with no wiki page yet is legitimate.
    for b in briefings:
        text = re.sub(r"<[^>]+>", " ", b["body"])
        linked = set(b["_used"])
        own = {"dossier:" + b["slug"]}
        if b["fm"].get("entity"):
            own.add("entity:" + str(b["fm"]["entity"]).strip())
        hits = []
        for key, e in idx.items():
            if key in linked or key in own:
                continue
            t = str(e.get("t") or "").strip()
            # Wiki titles carry a classifier ("LAPSUS$ — Criminal Threat Actor");
            # the prose only ever names the head of it. A single common word
            # ("Silence") is a false positive in running prose, so keep
            # multi-word names and names carrying a digit or symbol.
            heads = {t} | {t.split(sep, 1)[0].strip()
                           for sep in (" \u2014 ", " \u2013 ", " (", ": ") if sep in t}
            for name in sorted(heads, key=len, reverse=True):
                if len(name) < 4 or not (len(name.split()) >= 2
                                         or any(not c.isalnum() for c in name)):
                    continue
                n = len(re.findall(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text))
                if n:
                    hits.append((n, name))
                    break
        if hits:
            hits.sort(reverse=True)
            print(f"\u2139\ufe0f  xref coverage {b['slug']}: {len(linked)} linked, "
                  f"{len(hits)} named-but-unlinked target(s) \u2014 "
                  + ", ".join(f"{t} \u00d7{n}" for n, t in hits[:6]))

    # ---- index: promotion bar, then one card per subject -------------------
    # A file that names another dossier in `companion:` is a derivative of it —
    # the court-record review belongs to the ShinyHunters dossier. Listing both
    # as peers gave the shelf two cards for one subject and made an evidence
    # review look like a second actor file.
    slugs = {b["slug"] for b in briefings}
    by_slug = {b["slug"]: b for b in briefings}

    def _rank(b):
        """0 = a full dossier, 1 = anything narrower. Used to break the
        mutual `companion:` reference the two ShinyHunters files carry."""
        return 0 if str(b["fm"].get("kind", "")).strip().lower() in ("threat-actor", "dossier") else 1

    parent_of = {}
    for b in briefings:
        c = str(b["fm"].get("companion") or "").strip()
        if c not in slugs or c == b["slug"]:
            continue
        back = str(by_slug[c]["fm"].get("companion") or "").strip() == b["slug"]
        # Both files name each other, so the edge needs a direction: the broader
        # file is the parent, the narrower one is nested inside it.
        if back and _rank(b) <= _rank(by_slug[c]):
            continue
        parent_of.setdefault(c, []).append(b)
    children = {k["slug"] for kids in parent_of.values() for k in kids}

    def _meta(fm):
        bits = [str(fm.get("kind", "")).replace("-", " "), fm.get("date", "")]
        if fm.get("words"):
            bits.append(f"{int(fm['words']):,} words" if str(fm["words"]).isdigit()
                        else f"{fm['words']} words")
        n = _prov_count(fm.get("sources"))
        if n:
            bits.append(f"{n} sources")
        if fm.get("confidence"):
            bits.append(f"{fm['confidence']} confidence")
        return " · ".join(x for x in bits if x)

    def card(b, feature=False):
        fm = b["fm"]
        title = fm.get("title") or b["slug"].replace("-", " ").title()
        kids = "".join(
            '<div class="d-comp"><div class="d-complab">Companion · %s</div>'
            '<h4><a href="%s.html">%s</a></h4><p>%s</p>'
            '<div class="d-compmeta">%s</div></div>'
            % (esc(str(k["fm"].get("kind", "review")).replace("-", " ")),
               esc(k["slug"]), esc(k["fm"].get("title") or k["slug"]),
               esc(k["fm"].get("subtitle", "")),
               esc(_meta(k["fm"]) + " · ") +
               '<a href="%s.html">Read \u2192</a>' % esc(k["slug"]))
            for k in parent_of.get(b["slug"], []))
        return ('<div class="card d-shelf%s">'
                '<h3><a href="%s.html">%s</a></h3>'
                '<p>%s</p><div class="d-cardmeta">%s</div>'
                '<span class="go"><a href="%s.html">Read the dossier \u2192</a></span>%s</div>'
                % (" d-feature" if feature else "", esc(b["slug"]), esc(title),
                   esc(fm.get("subtitle", "")), esc(_meta(fm)), esc(b["slug"]), kids))

    tops = [b for b in briefings if b["slug"] not in children] or briefings
    cards = [card(b, feature=(i == 0 and b["slug"] in parent_of))
             for i, b in enumerate(tops)]

    pages = WIKI_PAGES or scan_wiki()[0]
    n_wiki = sum(len(v) for v in pages.values())
    wiki_line = (f"<b>Everything else lives in the Wiki</b> — {n_wiki:,} entries. "
                 "Dossiers are promoted out of it, never written beside it."
                 if n_wiki else
                 "<b>Everything else lives in the Wiki.</b> Dossiers are promoted "
                 "out of it, never written beside it.")
    crit = [
        ("Scope", "\u2265 3,000 words",
         "A subject that cannot be answered in a wiki entry: an actor's history, "
         "structure and trajectory, not one incident."),
        ("Evidence", "\u2265 12 cited sources, primary or official",
         "Court records, indictments, regulator filings, vendor primary reporting, "
         "ATT&amp;CK. Not a stack of news rewrites."),
        ("Analysis", "Named judgements + confidence",
         "Explicit key judgements, each with a confidence chip, an ATT&amp;CK mapping "
         "and a stated outlook \u2014 the parts a reader can hold you to."),
    ]
    promo = ('<div class="d-promo"><div class="d-promohead">'
             '<span class="d-promot">What qualifies as a dossier</span>'
             '<span class="d-promosp"></span><span class="d-promon">all three required</span>'
             '</div><div class="d-promogrid">'
             + "".join('<div class="d-promocell"><div class="d-promonum">%02d</div>'
                       '<div class="d-promocrit">%s</div><span class="d-promothr">%s</span>'
                       '<p>%s</p></div>' % (i, c, t, w)
                       for i, (c, t, w) in enumerate(crit, 1))
             + '</div><div class="d-promofoot"><span>' + wiki_line + '</span></div></div>')

    idx_url = SITE_BASE + "/briefings/"
    html = head("Briefings — dossiers", "reports/", root="../", og={
        "description": ("Full-length threat-actor and campaign dossiers: sourcing, "
                        "chronology, key judgements and confidence."),
        "url": idx_url,
        "canonical": idx_url,
    }) + (
        '<div class="hero hero-band"><div class="kicker">// dossiers</div>'
        '<h1>Briefings</h1>'
        '<p class="sub">Full-length assessments of the actors behind the incidents — '
        'sourcing, chronology, judgements and confidence.</p></div>'
        + BRIEF_INDEX_CSS + promo +
        '<div class="section"><div class="d-shelf-grid">' + "".join(cards) + '</div></div>'
        + foot())
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"🗂  briefings: {len(briefings)} dossier(s)")


def build_methodology():
    """Build docs/methodology.html — the threat-rating methodology + honest
    caveats, mirroring the engine's actual constants. Linked from the homepage
    threat panel and the story DB page."""
    idx = None
    try:
        sys.path.insert(0, os.path.expanduser("~/Desktop/Hermes/Cyber Digest/scripts"))
        import threat_rating as tr
        idx = tr.compute_index(tr.load_stories(DB), window_days=14)
    except Exception as e:
        print(f"[methodology] engine unavailable: {e}")
    band_html = ""
    if idx:
        mom = idx.get("momentum_pct")
        mom_s = ""
        if mom is not None:
            arrow = "\u25b2" if mom > 0 else "\u25bc"
            mom_s = f"<b>Momentum:</b> {arrow} {abs(mom):.1f}% ({'rise' if mom>0 else 'fall'}) vs the prior 14 days."
        band_html = (
            f'<p>Current (window ending {esc(idx["as_of"])}): '
            f'<span class="tag amber">{esc(idx["band"])} · {idx["pct"]:.0f}/100</span></p>'
            f'<p>{idx["current_count"]} stories in this window. {mom_s}</p>'
        )
    page = head("Methodology & Reading Guide", "stories.html", root="")
    page += (
        '<div class="crumb"><a href="index.html">← Home</a> · '
        '<a href="stories.html">Story DB</a></div>'
        '<div class="wiki-body">'
        '<h1>Methodology &amp; Reading Guide</h1>'
        '<p>Cyber Digest public site · how the per-story threat rating and the homepage '
        'threat index are computed, and how to read the visual vocabulary used across '
        'every digest.</p>'
        + band_html
        + METHODOLOGY_BODY
        + "</div>"
        + foot()
    )
    os.makedirs(DOCS, exist_ok=True)
    open(os.path.join(DOCS, "methodology.html"), "w", encoding="utf-8").write(page)
    return "methodology.html"

METHODOLOGY_BODY = """<h2>What this measures (and what it does not)</h2>
  <p>The threat rating reflects the <b>severity and urgency of publicly reported security incidents</b> in the Cyber Digest corpus. It is a measure of <b>reported threat activity</b>, derived from the same story database that powers the Story DB and monthly editions. It is <b>not</b> a prediction of future attacks, and it is only as current as the last published digest — a quiet score may mean incidents went undetected or unreported, not that none occurred.</p>
  <blockquote>It is an <b>ordinal heuristic</b> using banded words, not a probability and not a measurement of real-world danger. The scale is deliberately coarse, in line with how national threat levels (e.g. Australia’s terrorism threat levels, the UK’s MI5 levels) are presented — banded likelihood words rather than precise numbers.</blockquote>

  <h2>Two layers</h2>
  <p><b>Layer 1 — per-story rating.</b> Every story gets three independent labels, mirroring how CVSS separates intrinsic severity from exploitation status, and how ICD 203 separates likelihood from confidence:</p>
  <table>
    <tr><th>Label</th><th>Values</th><th>What drives it</th></tr>
    <tr><td>Severity</td><td>Guarded · Elevated · Severe · Critical</td><td>CVSS band if cited, kill-chain phase reached, impact class (operational disruption, data exposure volume, OT/physical impact), sector criticality</td></tr>
    <tr><td>Urgency (exploitation)</td><td>Not yet observed · Possible · Probable · Observed</td><td>Observed exploitation (e.g. CISA KEV mentions, "exploited in the wild") overrides static severity, per CISA KEV doctrine</td></tr>
    <tr><td>Confidence</td><td>Verified · Reported · Unverified</td><td>Source reliability tier (1 = official/first-party → Verified; 2 = established journalism → Reported; 3+ or single-source → Unverified)</td></tr>
  </table>
  <p><b>Confidence is the gate:</b> an <code>Unverified</code> story can never be rated <code>Critical</code> severity or <code>Observed</code> urgency — analysts never round up on an unattributed single-source claim.</p>

  <h2>Layer 2 — the homepage threat index</h2>
  <p>A <b>rolling window</b> — selectable on the homepage as <b>14, 30 or 90 days</b> (default 14). Each story’s weight = <code>severity_weight × urgency_weight × confidence_weight × (1 + 0.12 × ANZ relevance) × recency decay</code> — recency decay is <b>matched to the window</b> (half-life = window length ÷ 2, so a story from the far edge of the window keeps about a quarter of its weight) — summed per day and averaged across the days covered. The result maps onto a coarse band:</p>
  <table>
    <tr><th>Band</th><th>Meter /100</th><th>Meaning</th></tr>
    <tr><td>Low</td><td>0–39</td><td>Little severe, actively-exploited reporting</td></tr>
    <tr><td>Guarded</td><td>40–54</td><td>Elevated routine reporting, nothing exceptional</td></tr>
    <tr><td>Elevated</td><td>55–69</td><td>Notable severe / active-incident reporting</td></tr>
    <tr><td>Severe</td><td>70–84</td><td>Widespread critical or observed-exploitation activity</td></tr>
    <tr><td>Critical</td><td>85–100</td><td>Sustained critical-incident reporting</td></tr>
  </table>
  <p><b>Momentum</b> compares the current window against the prior window of equal length (each window decayed relative to its own end, so it is a real trend, not a recency artefact).</p>
  <p><b>Choosing a window.</b> The homepage threat panel lets you switch between the <b>14-, 30- and 90-day</b> views, changing both the index window and the trend chart's horizon. Recency decay is matched to each window (half-life = window ÷ 2), so a 90-day view uses a 45-day half-life and measures a full quarter of reported activity rather than collapsing to the most recent fortnight — and a longer window can legitimately read <em>higher</em> or <em>lower</em> than a shorter one depending on the reporting trend (a heavy quarter shows up in the 90-day score even while the latest fortnight is quiet). The 90-day view is labelled <b>partial coverage</b> while the archive is younger than the window (collection began 7 July 2026), and its momentum line is hidden until a full prior window exists to compare against.</p>

  <h2>How the labels are assigned (auditable rubric)</h2>
  <p>The rules live in <code>threat_rating.py</code> (Cyber Digest project). Signals are matched against headline + summary text; the highest-matching severity band wins, then confidence caps it. Examples: a KEV-listed bug “exploited in the wild” → <code>Critical / Observed</code>; a new zero-day with no exploitation reported → <code>Severe–Elevated / Not yet observed</code>; an unconfirmed single-source claim stays <code>Elevated / Unverified</code>.</p>
  <p>Severity currently starts at <code>Guarded</code> for any reported story (everything in a cybersecurity digest is at least noteworthy). High-severity key signals include: CVSS ≥ 7, “exploited in the wild”, “millions of records”, ransomware, supply-chain compromise, nation-state/APT attribution, and OT/ICS physical impact.</p>

  <h2>Basis in assessment practice</h2>
  <ul>
    <li>Threat / vulnerability / risk definitions and the capability × intent × targeting rating scales — <a href="https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-30r1.pdf" target="_blank" rel="noopener">NIST SP 800-30 Rev 1</a>; opportunity per <a href="https://www.itu.int/rec/T-REC-X.1205-200804-I/en" target="_blank" rel="noopener">ITU-T X.1205</a></li>
    <li>Intrusion event framing with confidence per event — <a href="https://www.activeresponse.org/wp-content/uploads/2013/07/diamond.pdf" target="_blank" rel="noopener">Diamond Model</a> (Caltagirone et al., 2013)</li>
    <li>Severity vs exploitation separation — <a href="https://www.first.org/cvss/v4.0/specification-document" target="_blank" rel="noopener">CVSS v4</a> (FIRST.org); observed-exploitation override — <a href="https://www.cisa.gov/known-exploited-vulnerabilities-catalog" target="_blank" rel="noopener">CISA KEV</a></li>
    <li>Band-based risk language and the warnings against false precision — <a href="https://owasp.org/www-community/OWASP_Risk_Rating_Methodology" target="_blank" rel="noopener">OWASP Risk Rating Methodology</a></li>
    <li>Ability to estimate / confidence discipline and banded estimative language — <a href="https://www.dni.gov/files/documents/ICD/ICD%20203%20Analytic%20Standards.pdf" target="_blank" rel="noopener">ODNI ICD 203 Analytic Standards</a></li>
    <li>National threat-level presentation style — <a href="https://www.nationalsecurity.gov.au/national-threat-level/threat-advisory-system" target="_blank" rel="noopener">Australia’s threat advisory system</a>; <a href="https://www.cyber.gov.au/about-us/reports-and-statistics/asd-cyber-threat-report-july-2022-june-2023" target="_blank" rel="noopener">ASD/ACSC Cyber Threat Report</a></li>
    <li>Kill-chain phase as severity — Lockheed Martin, <a href="https://www.lockheedmartin.com/en-us/capabilities/cyber/cyber-kill-chain.html" target="_blank" rel="noopener">Cyber Kill Chain</a>; TTP vocabulary — <a href="https://attack.mitre.org/" target="_blank" rel="noopener">MITRE ATT&amp;CK</a></li>
  </ul>

  <h2 id="pipeline">How the site is produced (pipeline disclosure)</h2>
  <p>This is a <b>largely automated, single-maintainer operation</b>. The daily digests are
  assembled from publicly-reported sources, then rated and indexed by a Python pipeline
  backed by a SQLite database. The monthly editions and wiki are likewise generated from
  that database and from curated markdown. Some stages are <b>AI-assisted</b> — notably
  drafting, summarising and fact-checking support — but every story is tied to a
  deep-linked source, is rated for source reliability, and the monthly edition carries an
  explicit fact-check pass. Nothing on this site is fabricated or backdated to fill a
  quota; the <a href="stories.html">Story DB</a> and the digest archive are the same data
  you see everywhere else on the site.</p>
  <p>You can audit the pipeline yourself: the build is reproducible from the vault, the
  database is the single source of truth, and every number on the homepage is computed
  from it at build time rather than hand-entered. Corrections and retractions are handled
  under the <a href="corrections.html">corrections policy</a>.</p>

  <h2>Where the homepage numbers come from (provenance)</h2>
  <p>The threat index, story counts, sector and threat breakdowns, and the daily/monthly
  cards are all computed from the <b>published digest archive in the SQLite database</b>
  (the <code>stories</code> and <code>digests</code> tables) at every site build. They are
  <b>not</b> synthetic, hand-entered or backdated figures, and they are not a prediction.
  The rolling index described above is a real computation over the stories
  ingested in that window.</p>
  <p><b>Why the globe count differs from the total.</b> The homepage and full-page 3D
  globes plot a <b>geolocatable subset</b> of the story database — stories that resolve to
  a reliable country-level location. Stories that are global, regional, or lack a
  reliable country are excluded, so the globe's "N stories" is always lower than the
  total in the Story DB. The two numbers answer different questions: the total is "how
  many stories we hold", the globe is "how many we can place on a map".</p>

  <h2>Revision discipline</h2>
  <p>This index is recomputed from the database on every site build. As the corpus grows the calibrations (band thresholds, decay half-life, weights) may be re-tuned — when that happens the values on this page and the homepage will change together, and the change is disclosed here. If a rating looks wrong, the relevant story card links to its source for verification.</p>

  <h2>Changelog</h2>
  <ul>
    <li><b>2026-09-07</b> — Recency decay is now <b>matched to the selected window</b>
        (half-life = window ÷ 2). The 14-day view keeps its ≈7-day half-life; the 30- and
        90-day views now weigh their full span instead of collapsing to the most recent
        fortnight, and are directly comparable with the 14-day view.</li>
    <li><b>2026-09-02</b> — Added pipeline/AI disclosure, threat-index provenance and a
        globe-vs-total count explanation. Added the responsible-disclosure, privacy,
        corrections and licensing policy pages. Vendored the echarts + world-map assets
        locally (no more runtime CDN calls on the map pages). Added a monthly RSS feed.
        Added JSON-LD structured data to every page.</li>
    <li><b>2026-08-31</b> — Site audit; methodology page rewritten to use the shared site
        chrome (previously a standalone document).</li>
  </ul>


<h2>How to read a digest</h2>
<p>Every daily and monthly edition uses the same small visual vocabulary. Two of the tokens are
"pills" — an identifier replaced by a styled, linked chip — and they encode <b>different kinds of
claim</b>. Confusing them is the single easiest mistake to make on this site, so it is worth stating
plainly.</p>

<div class="legend-grid">
  <div class="legend-group">
    <h3>CVE identifiers</h3>
    <ul>
      <li><span class="cvepill cve-critical">CVE-XXXX-NNNN</span><span>Critical · CVSS 9.0+</span></li>
      <li><span class="cvepill cve-high">CVE-XXXX-NNNN</span><span>High · CVSS 7.0&ndash;8.9</span></li>
      <li><span class="cvepill cve-medium">CVE-XXXX-NNNN</span><span>Medium · CVSS 4.0&ndash;6.9</span></li>
      <li><span class="cvepill cve-low">CVE-XXXX-NNNN</span><span>Low · below 4.0</span></li>
      <li><span class="cvepill cve-unrated">CVE-XXXX-NNNN</span><span>No severity resolved — not the same as low</span></li>
    </ul>
  </div>
  <div class="legend-group">
    <h3>Threat actors <small>· MITRE ATT&amp;CK</small></h3>
    <ul>
      <li><span class="actorpill actor-gov">APT29</span><span>State attribution stated by MITRE ATT&amp;CK</span></li>
      <li><span class="actorpill actor-claim">ShinyHunters</span><span>Self-declared, or criminal-reporting attribution</span></li>
      <li><span class="actorpill actor-contest">Transparent Tribe</span><span>Contested — ATT&amp;CK hedges, or two plausible sponsors</span></li>
      <li><span class="actorpill actor-unknown">ZIRCONIUM</span><span>No attribution in MITRE ATT&amp;CK</span></li>
    </ul>
  </div>
</div>

<h3>CVE pills colour severity — a measurement</h3>
<p>A CVE identifier is coloured by its <b>CVSS base band</b> from the National Vulnerability Database:
Critical 9.0 and above, High 7.0–8.9, Medium 4.0–6.9, Low below 4.0. Where a vendor's own label and the
CVSS band disagree, the CVSS band wins. An identifier whose band cannot be resolved renders
<b>neutral and dashed</b> rather than guessing — absence reads as absence, not as "low". Clicking one
opens the CVE in the ATT&amp;CK matrix tool, or its wiki page when the matrix does not hold it.</p>

<h3>Threat-actor pills colour attribution confidence — a claim</h3>
<p>An actor name is drawn from the <b>MITRE ATT&amp;CK</b> intrusion-set registry (191 groups, 811 names
and aliases). There is deliberately <b>no severity colour</b> here: unlike a vulnerability there is no
measured number for how dangerous an actor is, and colouring by sponsor country would make a contested
political claim on a public page. So the colour describes how well-corroborated the <em>naming</em> is.</p>
<p>Where ATT&amp;CK states no attribution, the pill says so instead of guessing, and where ATT&amp;CK hedges, or
two sponsors are equally plausible, it renders contested. A pill links to this wiki's actor page, which
carries the aliases, the ATT&amp;CK identifier and the mapped techniques. Because the same actor carries
several vendor names (ATT&amp;CK, Microsoft, Google TAG, CrowdStrike), the pill shows the name <em>as the
source used it</em> and the page reconciles the aliases.</p>

<h3>Story signals</h3>
<p><b>Reliability tier</b> (1 = official primary, 4 = leads only) grades the source. <b>Verification</b>
records whether a story is corroborated: <em>Verified</em> by a second source or the principal,
<em>Reported</em> when a single outlet carries it or the claim is still in progress, <em>Unverified</em>
where we could not corroborate it. <b>Breach classification</b> separates a breach the victim or a
regulator has acknowledged (<em>Confirmed</em>) from one that is indicated but unacknowledged
(<em>Probable</em>).</p>

<h3>Indicators of compromise</h3>
<p>Where a story names a malware family for which live abuse.ch indicators exist, the card carries an
<b>IOCs</b> badge and a collapsed <em>Indicators of compromise</em> block of <b>defanged</b> values
(<code>hxxp://</code>, <code>evil[.]com</code>). The defanging is deliberate: <b>never click, resolve or
fetch these values</b>, and note that nothing on this site ever requests one. Indicators are third-party
claims — they corroborate a report, they never prove one, and their presence does not mean a story's own
hosts are listed.</p>
"""

def build_globe():
    """Emit docs/data/globe.json (all stories -> lat/lon) + docs/globe.html.

    globe-data.py lives in the project scripts dir (NASSP) and reads DB from
    --db (we point it at the same vault DB the rest of the site uses). The
    page template is a static file in templates/globe.html.
    """
    os.makedirs(os.path.join(DOCS, "data"), exist_ok=True)
    # all args are internal constants (project scripts dir + vault DB path)
    import subprocess
    r = subprocess.run(
        [sys.executable, os.path.join(NASSP, "globe-data.py"),
         "--db", DB, "--out", os.path.join(DOCS, "data", "globe.json")],
        capture_output=True, text=True)
    if r.returncode != 0:
        print("⚠️ globe-data.py failed; globe page will lack data")
        print(r.stderr[-500:] if r.stderr else "")
        return False
    tpl = os.path.join(ROOT, "templates", "globe.html")
    if os.path.exists(tpl):
        html = open(tpl, encoding="utf-8").read()
        open(os.path.join(DOCS, "globe.html"), "w", encoding="utf-8").write(html)
        print("✅ Globe page -> docs/globe.html (from template)")
    else:
        print("⚠️ templates/globe.html missing; globe page not written")
        return False
    return True


def build_flashcards():
    """Copy the standalone (password-gated) Flashforge app to docs/flashcards.html,
    injecting the shared site navigation bar into the __SITE_NAV__ placeholder.

    The seed data (starter glossary + wiki bundle) never ships in the page: it is read from
    seed/*.json, encrypted with the site gate passphrase via ai_weekly.encrypt(), and written
    into #fc-payload for /assets/js/flashcards-gate.js to decrypt in the browser. Same
    mechanism as the drafts pages — one passphrase (kept outside the repo), one crypto
    implementation, one place to reason about.

    With no passphrase the page still ships, locked with no payload, so an unconfigured gate
    cannot leak a deck. Missing seed data aborts the page rather than shipping an app with no
    decks — a silent empty bundle is the failure worth failing loudly on.
    """
    src = os.path.join(ROOT, "templates", "flashcards.html")
    if not os.path.exists(src):
        print("⚠️ templates/flashcards.html missing; flashcards page not written")
        return
    html = open(src, encoding="utf-8").read()

    if "__FC_PAYLOAD__" not in html:
        print("❌ flashcards template carries no __FC_PAYLOAD__ placeholder — the deck data "
              "would be missing from the page; not writing it")
        return

    data = {}
    for key, name in (("starter", "flashcards-starter.json"),
                      ("bundle", "flashcards-bundle.json")):
        try:
            with open(os.path.join(ROOT, "seed", name), encoding="utf-8") as fh:
                data[key] = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"❌ seed data {name} unreadable ({exc}) — not writing the flashcards page "
                  f"rather than ship it with no decks")
            return
    decks = len(data["bundle"].get("decks", [])) if isinstance(data.get("bundle"), dict) else 0

    import ai_weekly
    pw = ai_weekly.passphrase()
    if pw:
        payload = ai_weekly.encrypt(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                                   pw, "Flashforge")
    else:
        payload = json.dumps({"v": 1, "unconfigured": True}, separators=(",", ":"))
    html = html.replace("__FC_PAYLOAD__", payload)

    nav = nav_html("flashcards.html", "")            # Flashcards marked active, absolute URLs
    nav = re.sub(r'<div class="theme-toggle"[^>]*>.*?</div>', '', nav, flags=re.S)  # fixed-dark app: drop site theme toggle
    if "__SITE_NAV__" in html:
        html = html.replace("__SITE_NAV__", nav)
    else:
        html = html.replace('<div class="wrap">', nav + '\n<div class="wrap">', 1)
    open(os.path.join(DOCS, "flashcards.html"), "w", encoding="utf-8").write(html)
    if pw:
        print(f"✅ Flashcards page -> docs/flashcards.html "
              f"(gated, {len(data['starter'])} starter entries + {decks} wiki decks encrypted)")
    else:
        print("⚠️ Flashcards page -> docs/flashcards.html (gate NOT CONFIGURED — no deck "
              "payload shipped; set it with scripts/set-ai-weekly-password.py)")


def build_cve_matrix():
    """Copy the standalone CVE x MITRE ATT&CK/D3FEND matrix to docs/tools/,
    injecting the shared site navigation bar into the __SITE_NAV__ placeholder,
    then write the interim redirect stub at the old /wiki/ path.

    The site is served by GitHub Pages, which cannot emit a server-side 301, so
    the old URL keeps a noindex + canonical + immediate meta-refresh stub until
    the domain's nameservers are delegated to Cloudflare and the approved
    Redirect Rule (/wiki/cve-attack-matrix.html -> /tools/cve-attack-matrix.html,
    301) can be applied zone-wide."""
    src = os.path.expanduser("~/Desktop/Hermes/att-cve-explorer/wiki-cve-attack-matrix.html")
    tools_dir = os.path.join(DOCS, "tools")
    os.makedirs(tools_dir, exist_ok=True)
    if not os.path.exists(src):
        print("⚠️ CVE matrix source missing; docs/tools/cve-attack-matrix.html not written")
        return
    html = open(src, encoding="utf-8").read()
    nav = nav_html("tools/cve-attack-matrix.html", "")   # Tools group marked active
    # The matrix is theme-aware (it ships a light + dark palette and its own
    # .theme-toggle rules), so unlike the fixed-dark apps it KEEPS the shared
    # appearance toggle — and needs the shared pre-paint theme script, or the
    # toggle would render but do nothing and the page would always open dark.
    html = html.replace("<head>", "<head>\n" + THEME_HEAD, 1)
    if "__SITE_NAV__" in html:
        html = html.replace("__SITE_NAV__", nav)
    else:
        print("⚠️ __SITE_NAV__ placeholder missing in matrix source; nav not injected")
    # The matrix ships its own <style> and no site.css, so the shared nav CSS
    # and dropdown behaviour must travel with it.
    nav_css = _nav_css_block(absolute_assets=True)
    html = html.replace("</head>", f'<style id="cd-nav-shared">\n{nav_css}\n</style>\n</head>', 1)
    html = html.replace("</body>", NAV_JS + "\n</body>", 1)
    open(os.path.join(tools_dir, "cve-attack-matrix.html"), "w", encoding="utf-8").write(html)
    print("✅ CVE matrix -> docs/tools/cve-attack-matrix.html (standalone + site nav)")
    build_cve_matrix_stub()


def build_actor_atlas():
    """Emit the threat-actor atlas (ECharts relationship map) to docs/tools/.

    Source of truth is mockups/actor-atlas/ — atlas-map.html (page), atlas-map.js
    (renderer) and plate-data.js (generated graph: 33 resolved actors, 72 edges,
    deterministic node positions). The build only rewires asset paths, swaps in
    the shared site nav, and copies the two data/script files next to the page.

    The page is a fixed-light "plate", so the theme toggle is stripped rather
    than left pointing at a theme this page does not implement.
    """
    src_dir = os.path.join(ROOT, "mockups", "actor-atlas")
    src = os.path.join(src_dir, "atlas-map.html")
    tools_dir = os.path.join(DOCS, "tools")
    os.makedirs(tools_dir, exist_ok=True)

    if not os.path.exists(src):
        print("⚠️  Actor atlas source missing; docs/tools/actor-atlas.html not written")
        return

    html = open(src, encoding="utf-8").read()

    nav = nav_html("tools/actor-atlas.html", "")          # Tools group marked active
    nav = re.sub(r'<div class="theme-toggle"[^>]*>.*?</div>', '', nav, flags=re.S)

    if '<nav class="site">' in html:
        html = re.sub(r'<nav class="site">.*?</nav>', nav, html, count=1, flags=re.S)
    elif "__SITE_NAV__" in html:
        html = html.replace("__SITE_NAV__", nav)
    else:
        print("⚠️  Actor atlas: no nav hook found; nav not injected")

    # assets: page ships its own <style>, so the shared nav CSS travels with it
    html = html.replace('src="vendor/echarts.min.js"', 'src="../assets/vendor/echarts.min.js"')
    html = html.replace('src="plate-data.js"', 'src="actor-atlas-data.js"')
    html = html.replace('src="atlas-map.js"', 'src="actor-atlas.js"')

    nav_css = _nav_css_block(absolute_assets=True)
    html = html.replace("</head>", f'<style id="cd-nav-shared">\n{nav_css}\n</style>\n</head>', 1)
    html = html.replace("</body>", NAV_JS + "\n</body>", 1)

    open(os.path.join(tools_dir, "actor-atlas.html"), "w", encoding="utf-8").write(html)

    for sname, dname in (("atlas-map.js", "actor-atlas.js"),
                         ("plate-data.js", "actor-atlas-data.js")):
        s = os.path.join(src_dir, sname)
        if os.path.exists(s):
            shutil.copyfile(s, os.path.join(tools_dir, dname))

    print("✅ Actor atlas -> docs/tools/actor-atlas.html (standalone + site nav)")


def build_ai_weekly():
    """Emit the password-gated draft releases under docs/tools/drafts/.

    The gate, encryption and index assembly live in scripts/ai_weekly.py; this is only
    the wiring, so the draft pages survive a `--fresh` build (which wipes docs/). The
    edition fragments themselves are content owned by the Cyber Digest project
    (~/Desktop/Hermes/Cyber Digest/Weekly-AI/), not by this repo.
    """
    import ai_weekly
    ai_weekly.publish(DOCS, nav_html, _nav_css_block)


def build_cve_matrix_stub():
    """Interim redirect for the old /wiki/cve-attack-matrix.html path.

    noindex + canonical to the new URL + an immediate client-side redirect
    (meta refresh and location.replace, so it works with JS off). Replaced by
    the Cloudflare 301 once the zone is delegated."""
    new = f"{SITE_BASE}/tools/cve-attack-matrix.html"
    wiki_dir = os.path.join(DOCS, "wiki")
    os.makedirs(wiki_dir, exist_ok=True)
    stub = f'''<!DOCTYPE html><html lang="en-AU"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Moved — CVE × MITRE ATT&amp;CK / D3FEND matrix</title>
<meta name="robots" content="noindex, follow">
<link rel="canonical" href="{new}">
<meta http-equiv="refresh" content="0; url={new}">
<script>location.replace("{new}" + location.hash);</script>
</head><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;background:#0d1117;color:#e6edf3;padding:40px 20px;line-height:1.5">
<p>This page has moved to <a href="{new}" style="color:#58a6ff">/tools/cve-attack-matrix.html</a> — redirecting now…</p>
</body></html>'''
    open(os.path.join(wiki_dir, "cve-attack-matrix.html"), "w", encoding="utf-8").write(stub)
    print("✅ CVE matrix redirect stub -> docs/wiki/cve-attack-matrix.html (noindex + canonical + meta-refresh)")


_NAV_BLOCK_RE = re.compile(r'<nav class="topnav">.*?</nav>', re.S)

# Daily/Monthly sat in the standalone editions' flat footer link list. They now
# live inside the toolbar's Reports group (user decision 2026-09-18), so the
# footer link list mirrors that: drop the two plain-text anchors and make sure
# the Reports entry is present. The nav dropdown's own Daily/Monthly links render
# as `<a …><span class="t">…`, so a plain-anchor match can never hit them.
_FOOTER_DM_RE = re.compile(
    r'\n\s*<a href="https://cyber\.peterjaycox\.com/'
    r'(?:daily/|monthly/index\.html)">(?:Daily|Monthly)</a>')
_LINKS_BLOCK_RE = re.compile(r'(<div class="links">)(.*?)(</div>)', re.S)
_STORYDB_ANCHOR_RE = re.compile(
    r'(\n\s*<a href="https://cyber\.peterjaycox\.com/stories\.html">Story DB</a>)')

def _sync_edition_footer(html):
    """Mirror the toolbar grouping in every edition link list (footer + the
    monthly Source Diversity box): no standalone Daily/Monthly, Reports present."""
    def fix(m):
        body = _FOOTER_DM_RE.sub("", m.group(2))
        if "reports/index.html" not in body:
            body = _STORYDB_ANCHOR_RE.sub(
                r'\1\n  <a href="https://cyber.peterjaycox.com/reports/index.html">Reports</a>',
                body, count=1)
        return m.group(1) + body + m.group(3)
    return _LINKS_BLOCK_RE.sub(fix, html)

def inject_shared_nav(path, active):
    """Swap the stale hand-rolled <nav> in a standalone page (daily/monthly
    editions carry their own copy of the nav CSS + link list) for nav_html(),
    and give the page the shared nav CSS + dropdown JS.

    Keeps the whole site on ONE nav definition; idempotent via the
    `cd-nav-shared` marker. Returns True when the page carries the shared nav."""
    try:
        html = open(path, encoding="utf-8").read()
    except OSError:
        return False
    # Footer sync is idempotent and runs even on a page that already carries the
    # shared nav (an edition built before the Daily/Monthly move still needs it).
    before = html
    html = _sync_edition_footer(html)
    synced = html != before
    injected = not ('id="cd-nav-shared"' in html or 'id="cd-nav-shared-js"' in html)
    html2, n = _NAV_BLOCK_RE.subn(lambda _m: nav_html(active, ""), html, count=1)
    if injected and n == 0:
        print(f"⚠️  nav: no topnav block found in {os.path.basename(path)}; nav not injected")
        if synced:
            open(path, "w", encoding="utf-8").write(html)
        return False
    if injected:
        nav_css = _nav_css_block(absolute_assets=True)
        html2 = html2.replace("</head>", f'<style id="cd-nav-shared">\n{nav_css}\n</style>\n</head>', 1)
        html2 = html2.replace("</body>", NAV_JS + "\n</body>", 1)
    if injected or synced:
        open(path, "w", encoding="utf-8").write(html2 if injected else html)
    return True

# ---------------- security.txt + responsible disclosure ----------------
SECURITY_CONTACT = "flagon_plazas0x@icloud.com"
SECURITY_PAGE = f"{SITE_BASE}/security.html"

def build_securitytxt():
    """RFC 9116 security.txt -> docs/.well-known/security.txt + docs/security.txt.

    Regenerated EVERY build so `Expires:` stays <= 1 year ahead (a static
    committed copy silently rots; Pages can't 301, so we serve both paths
    with a canonical pointer at the well-known one). Requires .nojekyll in
    docs/ (built in main()) or Jekyll drops the dotfile dir and this 404s.
    """
    from datetime import timedelta
    expires = (datetime.now(timezone.utc) + timedelta(days=365)).strftime("%Y-%m-%dT00:00:00Z")
    body = (
        f"Canonical: {SITE_BASE}/.well-known/security.txt\n"
        f"Contact: mailto:{SECURITY_CONTACT}\n"
        "Preferred-Languages: en, en-AU\n"
        f"Policy: {SECURITY_PAGE}\n"
        f"Expires: {expires}\n"
    )
    wk = os.path.join(DOCS, ".well-known")
    os.makedirs(wk, exist_ok=True)
    open(os.path.join(wk, "security.txt"), "w", encoding="utf-8").write(body)
    open(os.path.join(DOCS, "security.txt"), "w", encoding="utf-8").write(body)
    print("✅ security.txt -> docs/.well-known/security.txt + docs/security.txt")
    return "security.txt"

SECURITY_BODY = """<p>If you have found a security issue on this site, thank you — please send a
confidential, plain-text description to <code>mailto:{contact}</code>. Reports are
handled personally; there is <b>no bug-bounty programme</b>, no financial reward, and
no public acknowledgement unless you ask for one.</p>

<h2>What is in scope</h2>
<p>This is a static publishing site (daily/monthly cyber-intelligence digests, a story
database, a wiki and a 3D incident globe) built from public sources. Realistic in-scope
findings include:</p>
<ul>
  <li>Stored or reflected cross-site scripting, broken access control, or injection in
      the client-side app pages (story database, globe, flashcards, CVE matrix).</li>
  <li>Malicious or self-XSS vectors that could affect a reader.</li>
  <li>Supply-chain / dependency integrity gaps in the site's bundled scripts.</li>
  <li>Misconfigurations allowing content tampering or credential exposure in the hosting
      or publishing accounts that feed this site.</li>
</ul>

<h2>Out of scope (by design)</h2>
<ul>
  <li>Provider-managed infrastructure: the site is hosted on GitHub Pages (to be fronted
      by Cloudflare). TLS config, edge security headers and platform access control are
      the provider's responsibility, not a vulnerability of this project.</li>
  <li>Phishing, spam, or abuse of the domain <em>about</em> the site (report those to the
      registrar / mailbox provider).</li>
  <li>Any issue involving attack of this site's readers or of third-party systems.</li>
  <li>Self-XSS (pasting into your own browser), or issues requiring the victim to disable
      security controls.</li>
  <li>Rate-limiting or denial-of-service findings against a static CDN.</li>
</ul>

<h2>What we promise</h2>
<ul>
  <li>We will acknowledge receipt within 7 days and aim for a first response with a
      disposition (accepted / wontfix / needs-verification) within 30 days.</li>
  <li>We will not pursue legal action against good-faith researchers acting within these
      scope rules and not causing harm.</li>
  <li>We ask that you give us a reasonable window to fix and publish before public
      disclosure, and that you avoid actions that disrupt the site or other users.</li>
</ul>

<h2>OPSEC note</h2>
<p>This site names threat actors and incident victims. A few things are fixed policy and
do not constitute a vulnerability to report: incident summaries link to their public
sources, only publicly-reported facts are reproduced, and PII is never unnecessarily
included. Constructive review of the fact-checking pipeline is welcome at the same
contact.</p>
""".format(contact=SECURITY_CONTACT)

def build_security_page():
    """docs/security.html — responsible-disclosure policy, shared chrome."""
    page = head("Responsible Disclosure — Security", "index.html", root="")
    page += (
        '<div class="hero hero-band"><div class="kicker">// responsible disclosure</div>'
        '<h1>Responsible <span class="accent">Disclosure</span></h1>'
        '<p class="sub">How to report a security issue in this site.</p></div>'
        '<div class="wiki-body">'
        + SECURITY_BODY
        + "</div>"
        + foot()
    )
    open(os.path.join(DOCS, "security.html"), "w", encoding="utf-8").write(page)
    print("✅ security.html -> docs/security.html")
    return "security.html"

# ---------------- governance / policy pages (privacy, corrections, licensing) ----------------
# Each body is a module-level string rendered through the shared chrome. Imports
# are high-level; specific figures (cookie/source counts) belong on the pages they
# describe and are sourced from the build where possible.

_ABOUT_BODY = """<h2>What this is</h2>
<p>Cyber Digest is an independent publication covering publicly reported cybersecurity
developments. It publishes a daily sector-by-sector roundup, aggregated monthly editions,
a searchable story database and a reference wiki of incidents, vulnerabilities, actors
and concepts. It is written for practitioners and analysts who need a fast,
source-attributed read on what changed, and why it matters.</p>

<h2>How it is produced</h2>
<p>Everything on the site is generated from one corpus: the published digest archive and
the story database behind it. Collection is largely automated, drafting and fact-checking
support are AI-assisted, and output is reviewed before publication. The full disclosure —
what is automated, what is AI-assisted, and what the ratings mean — is in the
<a href="methodology.html#pipeline">methodology &amp; reading guide</a>.</p>
<p>Nothing here is hand-entered. The homepage threat index, the sector counts, the
reporting-activity charts and every per-story rating are computed from the database at
build time, from the same data the Story DB and the digests publish.</p>

<h2>How sources are treated</h2>
<p>Every item carries a deep link to the specific article it came from — never a homepage
or a syndication redirect — and each source is graded by reliability tier. Confidence is
the gate: a single-source, unattributed claim is labelled <code>Unverified</code> and can
never be rated <i>Critical</i> severity or <i>Observed</i> urgency. Reported-but-not-verified
material is labelled as such rather than smoothed into the narrative.</p>

<h2>What this site does not do</h2>
<ul>
  <li>It does not predict attacks. Ratings describe the severity and urgency of
      <b>already reported</b> activity, and are an ordinal heuristic — not a probability,
      and not a measure of real-world danger.</li>
  <li>It does not give security, legal or investment advice.</li>
  <li>It runs no advertising and no cross-site tracking, and collects no visitor data —
      see the <a href="privacy.html">privacy policy</a>.</li>
  <li>It does not publish an unattributed claim as fact to fill a gap in a quiet news cycle.</li>
</ul>

<h2>Corrections</h2>
<p>Factual errors are fixed and disclosed rather than silently overwritten, with the
original claim recorded alongside the correction — see
<a href="corrections.html">corrections &amp; retractions</a>. If a headline, date, figure or
attribution here is wrong, it will be corrected against the source.</p>

<h2>Rights and reuse</h2>
<p>The site's own analysis, ratings and build code are original; the news being summarised
belongs to the outlets that reported it, and every item links back so attribution and
traffic stay with the source. See <a href="licensing.html">licensing &amp; terms</a>.</p>

<h2>Reporting a security issue</h2>
<p>Vulnerability reports about this site itself go to the address published in
<a href="security.txt">security.txt</a> (RFC 9116) — not through the corrections channel.</p>
"""

_PRIVACY_BODY = """<p><b>In short:</b> this site does not use advertising, cross-site tracking or
analytics cookies, and does not set any persistent personal identifiers on your device
other than a <code>localStorage</code> flag recording your appearance choice — the site
follows your operating system's light/dark setting by default and stores nothing for
that, and only remembers something if you override it (stored on your own machine,
under key <code>cd-theme2</code>, and never sent to us).</p>

<h2>What we collect</h2>
<p>This is a static site: there is no login, no comment system, and no server-side
application of our own. When you view a page, the hosting/edge providers involved may
see standard connection metadata (your IP address, user-agent, requested URL, timestamp)
as part of serving you the page. This site is hosted on GitHub Pages and, in the future,
may be fronted by a CDN such as Cloudflare. Their default access logs and any
privacy-relevant behaviours are governed by their respective privacy policies.</p>

<h2>Cookies and local storage</h2>
<ul>
  <li><b>Appearance preference</b> — the site follows your operating system's
      light/dark setting by default and stores nothing for that. If you override it
      with the appearance button in the navigation bar (auto → light → dark), your
      choice is written to your browser's <code>localStorage</code> under
      <code>cd-theme2</code>. It stays on your device; we never read it server-side.
      No cookie.</li>
  <li><b>No analytics, no trackers, no advertising.</b> There is no web-beacon or
      third-party marketing script on any page. If a privacy-respecting, cookieless
      analytics option (for example, a single maintainer-hosted counter) is ever added,
      this policy will be updated to say so plainly before that happens.</li>
  <li><b>Fonts and CDN assets</b> — pages load the Inter/JetBrains Mono webfonts from
      Google Fonts and, on the map/globe pages, scripts from jsDelivr. Those third
      parties may log the request in the normal course of serving it. We intend to
      vendor the largest assets (echarts, world map) locally to reduce call-outs.</li>
</ul>

<h2>What this site does <em>not</em> do with your data</h2>
<ul>
  <li>No account creation, no email capture, no contact form (reports go to a mailbox,
      not a form).</li>
  <li>No fingerprinting, no profiling, no sale or share of any data.</li>
  <li>The <code>security.txt</code> mailbox is for vulnerability reports only; messages
      are handled personally and not used for marketing.</li>
</ul>

<h2>Email contact</h2>
<p>If you email the security/disclosure address, we receive whatever you send. We treat
reports confidentially and retain only what is needed to triage and fix the issue.</p>

<h2>Changes</h2>
<p>If this policy changes in any material way, the change is noted in the
<a href="methodology.html">methodology changelog</a> and reflected here the same day the
site is rebuilt.</p>
"""

_CORRECTIONS_BODY = """<p>This site curates and re-publishes publicly-reported cybersecurity
developments. Accuracy is the core product: stories are source-linked, rated for
source reliability, and fact-checked as part of the monthly edition process. When we
get something wrong, we fix it and <b>disclose the correction in place</b> rather than
silently editing.</p>

<h2>Types of correction</h2>
<ul>
  <li><b>Fix</b> — a straightforward factual error (wrong date, name, figure, sector, or
      severity) corrected in the affected story or digest, with the change noted.</li>
  <li><b>Clarification</b> — a point that was technically correct but misleading;
      expanded or re-worded, with a note.</li>
  <li><b>Retraction</b> — a story that should not have been published or that was based
      on a source that has since been withdrawn; the story is marked retracted and the
      reason stated, rather than silently removed (we treat the digest archive as an
      immutable record).</li>
</ul>

<h2>How we decide</h2>
<p>Every correction request is assessed against the primary source and, where relevant,
the source's own correction. We weight official/first-party statements over secondary
reporting. When sources disagree, we state both rather than guess. Corrections are
logged with the date applied and (for retractions) the reason.</p>

<h2>How to ask for a correction</h2>
<p>Email the details to the
<a href="security.html">disclosure contact</a>. Include the page/link, the disputed
claim, and your source. We respond to well-founded requests; anonymous or baseless
requests are noted and not acted on.</p>

<h2>Publishing policy</h2>
<p>The daily digest database and wiki are append-only by design. Individual story cards
link to their live source so readers can verify; if a source is later corrected or
taken down, we add a correction note to the affected story card rather than rewriting
history.</p>
"""

_LICENSING_BODY = """<h2>Overview</h2>
<p>Two layers of rights apply to the content on this site:</p>
<ul>
  <li><b>Original commentary, analysis, methodology text and site code</b> — created by
      the site maintainer.</li>
  <li><b>Curated news items and incident summaries</b> — reproduced or summarised from
      publicly-reported sources, each attributed and deep-linked to its origin.</li>
</ul>

<h2>Original content</h2>
<p>Unless otherwise stated, the site's original writing, methodology, and the build
scripts are licensed under the
<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener">
Creative Commons Attribution 4.0 International (CC BY 4.0)</a> licence. You are free to
share and adapt with attribution. This does not cover the third-party material below.</p>

<h2>Curated third-party material</h2>
<p>Headlines, summaries and incident details reproduce or condense facts from the listed
source publications for the purposes of news commentary and education (fair
dealing/<i>fair use</i>). Copyright in the underlying reporting remains with the original
publisher. Each item links to its source; please refer to, and respect, the originating
publisher's own terms. We do not grant any licence to this third-party content beyond
what the original publisher permits.</p>

<h2>Data and abuse</h2>
<p>The site does not include PII of private individuals beyond what appears in the
public reporting we link. If you find content that infringes your rights or personal
privacy, contact us via the
<a href="security.html">disclosure contact</a> and we will review it, including per
applicable takedown provisions, while preserving the site's record-keeping duty.</p>
"""

def build_static_pages(months, reports):
    """docs/privacy.html, docs/corrections.html, docs/licensing.html — shared chrome."""
    specs = [
        ("About", "about.html", "// about", "About <span class=\"accent\">Cyber Digest</span>",
         "What this site is, how it is produced, and how sources are treated.", _ABOUT_BODY, "index.html"),
        ("Privacy Policy", "privacy.html", "// privacy", "Privacy <span class=\"accent\">Policy</span>",
         "What this site does and does not collect from you.", _PRIVACY_BODY, "index.html"),
        ("Corrections & Retractions", "corrections.html", "// corrections", "Corrections <span class=\"accent\">& Retractions</span>",
         "How factual errors are fixed and disclosed.", _CORRECTIONS_BODY, "index.html"),
        ("Content Licensing & Terms", "licensing.html", "// licensing", "L &amp; <span class=\"accent\">Licensing</span>",
         "Rights in the site's own content and in curated news.", _LICENSING_BODY, "index.html"),
    ]
    for title, fn, kicker, h1, sub, body, active in specs:
        page = head(title, active, root="")
        page += (
            f'<div class="hero hero-band"><div class="kicker">{kicker}</div>'
            f'<h1>{h1}</h1><p class="sub">{sub}</p></div>'
            '<div class="wiki-body">' + body + "</div>" + foot()
        )
        open(os.path.join(DOCS, fn), "w", encoding="utf-8").write(page)
        print(f"✅ {fn} -> docs/{fn}")
    return ["privacy.html", "corrections.html", "licensing.html"]

def build_404():
    """Custom 404 page — SIGNAL LOST radar art + site nav."""
    p = os.path.join(DOCS, "404.html")
    html = head("404 — Signal Lost", "index.html") + f'''
<div class="hero hero-404">
  <div class="kicker">// error 404</div>
  <h1 style="font-size:clamp(34px,6vw,58px)">Signal <span class="accent">Lost</span></h1>
  <p class="sub">The page you requested doesn't exist, moved, or was never intercepted.</p>
  <div class="cta-row">
    <a class="btn" href="index.html">Return to base &rarr;</a>
    <a class="btn ghost" href="stories.html">Search the story database</a>
  </div>
</div>''' + foot()
    open(p, "w", encoding="utf-8").write(html)
    print("✅ 404 page -> docs/404.html")

def main():
    global FLAT_LINKMAP
    ap=argparse.ArgumentParser()
    ap.add_argument("--fresh",action="store_true",help="wipe docs/ first")
    a=ap.parse_args()
    if a.fresh and os.path.isdir(DOCS): shutil.rmtree(DOCS)
    os.makedirs(DOCS,exist_ok=True)
    os.makedirs(os.path.join(DOCS,"assets"),exist_ok=True)
    if os.path.exists(os.path.join(ROOT,"assets")):
        shutil.copytree(os.path.join(ROOT,"assets"), os.path.join(DOCS,"assets"), dirs_exist_ok=True)
    # vendored third-party assets (echarts + world.geojson) -> docs/assets/vendor/
    vendor_src=os.path.join(ROOT,"vendor")
    if os.path.isdir(vendor_src):
        shutil.copytree(vendor_src, os.path.join(DOCS,"assets","vendor"), dirs_exist_ok=True)
    # preserve CNAME for custom domain (git-tracked at repo root)
    cname_src=os.path.join(ROOT,"CNAME")
    if os.path.exists(cname_src):
        shutil.copy(cname_src, os.path.join(DOCS,"CNAME"))
    # .nojekyll: without it Jekyll runs over docs/ and drops dotfile dirs
    # (.well-known/) -> security.txt 404s. Tracked at repo root alongside CNAME.
    nj_src=os.path.join(ROOT,".nojekyll")
    if os.path.exists(nj_src):
        shutil.copy(nj_src, os.path.join(DOCS,".nojekyll"))

    stories=load_db()
    # Footer freshness label ("content current to …"): derived from the corpus, not
    # the build clock, so a no-op rebuild produces byte-identical pages.
    global CONTENT_CURRENT
    CONTENT_CURRENT = (max((s.get("digest_date") or "" for s in stories), default="")
                       or datetime.now().strftime("%Y-%m-%d"))
    pages,linkmap=scan_wiki()
    FLAT_LINKMAP=linkmap
    global WIKI_PAGES
    WIKI_PAGES=pages
    reports=_reports_load()
    briefings=_briefings_load()
    days,months=build_index(stories)
    build_stories(stories)
    build_daily(days)
    build_latest(days)
    build_monthly(months, stories)
    build_methodology()
    build_reports(reports)
    build_briefings(briefings)
    build_wiki(pages)
    cleanup_stale_wiki(pages)
    build_globe()
    build_flashcards()
    build_cve_matrix()
    build_actor_atlas()
    build_ai_weekly()
    build_404()
    build_securitytxt()
    build_security_page()
    build_static_pages(months, reports)
    build_feed(stories, days)
    build_feed_monthly(months)
    build_sitemap(days, months, pages, reports)
    # Assemble docs/assets/site.css last: source stylesheet + the blocks the
    # generators registered (daily archive, wiki index). See write_site_css().
    write_site_css()
    print(f"✅ Site built -> {DOCS}")
    print(f"   {len(stories)} stories, {len(days)} daily, {len(months)} monthly, {sum(len(v) for v in pages.values())} wiki pages")

if __name__=="__main__":
    main()
