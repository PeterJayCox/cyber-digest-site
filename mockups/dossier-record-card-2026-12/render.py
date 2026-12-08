#!/usr/bin/env python3
"""Render the dossier-improvement mockups to PNG (dark + light), trimmed.
Usage: ~/.hermes/bin/python3 render.py
"""
import pathlib, re, subprocess, tempfile
from PIL import Image

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HERE = pathlib.Path(__file__).parent
OUT = HERE / "render"
OUT.mkdir(exist_ok=True)

def trim(path):
    im = Image.open(path).convert("RGB")
    w, h = im.size
    px = im.load()
    bg = px[5, h - 5]          # page background, sampled clear of the sticky mockup bar
    def row_empty(y):
        return all(px[x, y] == bg for x in range(0, w, 7))
    bottom = h - 1
    while bottom > 0 and row_empty(bottom):
        bottom -= 1
    # keep 24px of breathing room
    bottom = min(h, bottom + 25)
    im.crop((0, 0, w, bottom)).save(path)
    return (w, bottom)

for src in ["record-card.html", "briefings-index.html"]:
    html = (HERE / src).read_text()
    for theme in ("dark", "light"):
        body = re.sub(r'data-theme="dark"', f'data-theme="{theme}"', html, count=1)
        tmp = HERE / f"__{theme}.html"
        tmp.write_text(body)
        png = OUT / f"{src.replace('.html','')}-{theme}.png"
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--force-device-scale-factor=2", "--window-size=1240,3000",
                        "--virtual-time-budget=6000",
                        f"--screenshot={png}", f"file://{tmp}"],
                       check=True, capture_output=True)
        print(src, theme, trim(png), png)
        tmp.unlink()
