import importlib.util, json, random, subprocess, time, tempfile
from pathlib import Path
ROOT = Path(r"C:\Users\rishu\Desktop\AutoCua-main")
EVID = ROOT / "memory" / "evidence"
spec = importlib.util.spec_from_file_location("lbs", str(EVID / "live_browser_settings_ui.py"))
lbs = importlib.util.module_from_spec(spec); spec.loader.exec_module(lbs)
port = random.randint(29860, 29990)
ud = tempfile.mkdtemp(prefix="edge_cssdebug_")
edge = subprocess.Popen([lbs.EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=%d" % port,
    "--user-data-dir=" + ud, "--window-size=1280,800", "--no-first-run", lbs.BASE + "/?token=" + lbs.TOKEN],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    cdp = lbs.connect_page(port, "127.0.0.1:27321")
    cdp.call("Runtime.enable"); cdp.call("Page.enable")
    time.sleep(2.0)
    print(cdp.js("return {href:location.href, sheets:[...document.styleSheets].map(s=>s.href), css: [...document.styleSheets].filter(s=>s.href&&s.href.includes('mode_bot')).map(s=>{try{return [...s.cssRules].slice(0,30).map(r=>r.cssText).join('\\n')}catch(e){return String(e)}})}"))
    print(cdp.eval("fetch('chat_input/mode_bot.css',{cache:'no-store'}).then(r=>r.text()).then(t=>t.slice(0,600))"))
finally:
    edge.terminate()
