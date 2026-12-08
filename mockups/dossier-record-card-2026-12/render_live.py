#!/usr/bin/env python3
"""Screenshot the built dossier + briefings index, dark and light, from a local server."""
import pathlib, subprocess, time, os, re
from PIL import Image

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DOCS = pathlib.Path("/Users/pcox/Desktop/Hermes/Cyber Site/docs")
OUT = pathlib.Path("/Users/pcox/Desktop/Hermes/Cyber Site/mockups/dossier-record-card-2026-12/render")
OUT.mkdir(exist_ok=True)
PORT = 8099

def shot(url, png, w, h, theme="dark"):
    src = DOCS / url.split(str(PORT) + "/", 1)[1]
    html = src.read_text()
    html = html.replace("</body>",
                        "<script>try{localStorage.setItem('cd-theme2','%s')}catch(e){}"
                        "document.documentElement.setAttribute('data-theme','%s');"
                        "document.documentElement.setAttribute('data-theme-mode','%s');</script></body>"
                        % (theme, theme, theme))
    tmp = src.with_name("__shot_" + src.name)
    tmp.write_text(html)
    url = url.replace("/" + src.name, "/__shot_" + src.name)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    "--force-device-scale-factor=2", f"--window-size={w},{h}",
                    "--virtual-time-budget=5000", f"--screenshot={png}", url],
                   check=True, capture_output=True)
    if tmp:
        tmp.unlink()
    im = Image.open(png)
    print(png.name, im.size)

srv = subprocess.Popen(["/usr/bin/python3", "-m", "http.server", str(PORT), "-d", str(DOCS)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.2)
try:
    base = f"http://127.0.0.1:{PORT}"
    shot(f"{base}/briefings/shinyhunters.html", OUT / "live-dossier-dark.png", 1280, 1500, "dark")
    shot(f"{base}/briefings/shinyhunters.html", OUT / "live-dossier-light.png", 1280, 1500, "light")
    shot(f"{base}/briefings/index.html", OUT / "live-index-dark.png", 1280, 1300, "dark")
    shot(f"{base}/briefings/index.html", OUT / "live-index-light.png", 1280, 1300, "light")
finally:
    srv.terminate()
