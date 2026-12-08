#!/usr/bin/env python3
"""Phone-width check for the record card and the promotion bar (390px)."""
import pathlib, subprocess, time

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DOCS = pathlib.Path("/Users/pcox/Desktop/Hermes/Cyber Site/docs")
OUT = pathlib.Path("/Users/pcox/Desktop/Hermes/Cyber Site/mockups/dossier-record-card-2026-12/render")
PORT = 8098

srv = subprocess.Popen(["/usr/bin/python3", "-m", "http.server", str(PORT), "-d", str(DOCS)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.2)
try:
    for page, png, h in (("shinyhunters.html", "mobile-dossier.png", 1700),
                         ("index.html", "mobile-index.png", 1900)):
        src = DOCS / "briefings" / page
        tmp = src.with_name("__m_" + src.name)
        tmp.write_text(src.read_text().replace(
            "</body>",
            "<script>try{localStorage.setItem('cd-theme2','dark')}catch(e){}"
            "document.documentElement.setAttribute('data-theme','dark');</script></body>"))
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--force-device-scale-factor=2", "--window-size=500,%d" % h,
                        "--virtual-time-budget=5000", f"--screenshot={OUT / png}",
                        f"http://127.0.0.1:{PORT}/briefings/{tmp.name}"],
                       check=True, capture_output=True)
        tmp.unlink()
        print(png)
finally:
    srv.terminate()
