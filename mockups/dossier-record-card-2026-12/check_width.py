#!/usr/bin/env python3
"""Report document.scrollWidth vs innerWidth at phone width for the dossier pages."""
import pathlib, subprocess, re, time

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DOCS = pathlib.Path("/Users/pcox/Desktop/Hermes/Cyber Site/docs")
PORT = 8097
srv = subprocess.Popen(["/usr/bin/python3", "-m", "http.server", str(PORT), "-d", str(DOCS)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.2)
try:
    for page in ("shinyhunters.html", "shinyhunters-court-record.html", "index.html"):
        src = DOCS / "briefings" / page
        tmp = src.with_name("__w_" + src.name)
        tmp.write_text(src.read_text().replace(
            "</body>",
            "<script>window.addEventListener('load',function(){"
            "var w=document.documentElement.scrollWidth;"
            "var worst='';var max=0;"
            "document.querySelectorAll('body *').forEach(function(e){"
            "var r=e.getBoundingClientRect();if(r.right>max){max=r.right;worst=e.className||e.tagName;}});"
            "document.title='W='+w+' V='+window.innerWidth+' MAX='+Math.round(max)+' EL='+worst;});"
            "</script></body>"))
        out = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--window-size=390,900",
                              "--virtual-time-budget=4000", "--dump-dom",
                              f"http://127.0.0.1:{PORT}/briefings/{tmp.name}"],
                             capture_output=True, text=True).stdout
        m = re.search(r"<title>(.*?)</title>", out)
        print(page, "->", m.group(1) if m else "no title")
        tmp.unlink()
finally:
    srv.terminate()
