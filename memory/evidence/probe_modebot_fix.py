import importlib.util, json, random, socket, subprocess, sys, tempfile, time, base64
from pathlib import Path
ROOT = Path(r"C:\Users\rishu\Desktop\AutoCua-main")
EVID = ROOT / "memory" / "evidence"
spec = importlib.util.spec_from_file_location("lbs", str(EVID / "live_browser_settings_ui.py"))
lbs = importlib.util.module_from_spec(spec); spec.loader.exec_module(lbs)

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

def kill_ud(ud):
    ps = ("$p=Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*%s*' }; "
          "$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" % Path(ud).name)
    subprocess.run(["powershell.exe","-NoProfile","-Command", ps], capture_output=True)
    time.sleep(0.5)

MEASURE = r"""
const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),right:Math.round(b.right),bottom:Math.round(b.bottom)}};
const bot=document.getElementById('modeBot');
const bar=document.querySelector('.left-bar');
const strip=document.getElementById('agentResponseStrip');
const labels=[...document.querySelectorAll('#agentResponseStrip .pick-row *')].filter(e=>e.children.length===0&&(e.innerText||'').trim()).map(e=>({text:e.innerText.trim(),rect:r(e)}));
const heroTitle=document.querySelector('.welcome-hero-title');
let glyph=null;
if(heroTitle){const rg=document.createRange();rg.selectNodeContents(heroTitle);const b=rg.getBoundingClientRect();glyph={x:Math.round(b.x),y:Math.round(b.y),right:Math.round(b.right),bottom:Math.round(b.bottom)};}
const bb=r(bot), br=r(bar), sr=r(strip);
const overlap=(a,b)=>!a||!b?0:Math.max(0,Math.min(a.right,b.right)-Math.max(a.x,b.x))*Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y));
const cs=bot?getComputedStyle(bot):null;
return {bot:bb, bar:br, strip:sr, labels, glyph, botOpacity:cs?cs.opacity:null, botVisibility:cs?cs.visibility:null, hostTransform:cs?cs.transform:null,
  botBehindBar: bb&&br ? Math.max(0, br.right - bb.x) : null,
  botOverStrip: overlap(bb,sr), botOverHeroGlyph: overlap(bb,glyph)};
"""

def run():
    port = free_port()
    ud = tempfile.mkdtemp(prefix="edge_modebotfix_")
    edge = subprocess.Popen([lbs.EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=%d" % port,
        "--user-data-dir=" + ud, "--window-size=1280,800", "--no-first-run",
        lbs.BASE + "/?token=" + lbs.TOKEN], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = {}
    try:
        cdp = lbs.connect_page(port, "127.0.0.1:27321")
        cdp.call("Runtime.enable"); cdp.call("Page.enable")
        for _ in range(30):
            time.sleep(0.4)
            cdp.eval("window.postMessage('splashDone','*'); document.dispatchEvent(new CustomEvent('agentmode:ready')); true")
            if cdp.eval("!!document.getElementById('modeBot') && document.getElementById('modeBot').classList.contains('on')"):
                break
        time.sleep(1.2)
        out["rest"] = cdp.js(MEASURE)
        (EVID / "modebot_after_rest.png").write_bytes(base64.b64decode(cdp.call("Page.captureScreenshot", {"format": "png"})["data"]))
        def click(x, y):
            cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
            cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
        # collapsed rail: bot follows the collapsed bar edge and stays fully visible
        cdp.eval("var t=document.getElementById('leftBarToggle'); if(t) t.click(); true")
        time.sleep(1.1)
        out["collapsed"] = cdp.js(MEASURE)
        (EVID / "modebot_after_collapsed.png").write_bytes(base64.b64decode(cdp.call("Page.captureScreenshot", {"format": "png"})["data"]))
        cdp.eval("var t=document.getElementById('leftBarToggle'); if(t) t.click(); true")
        time.sleep(1.1)
        # open agent mode menu
        cdp.eval("var b=document.querySelector('.agent-btn'); if(b) b.click(); true")
        time.sleep(1.6)
        out["agent_menu_open"] = cdp.js(MEASURE)
        out["agent_menu_open"]["menu"] = cdp.js("""
          const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),right:Math.round(b.right),bottom:Math.round(b.bottom)}};
          const menu=document.querySelector('.agent-menu');
          return {rect:r(menu), cls:menu?menu.className:null};
        """)
        (EVID / "modebot_after_agentmenu.png").write_bytes(base64.b64decode(cdp.call("Page.captureScreenshot", {"format": "png"})["data"]))
        # close agent menu with a click outside, verify closed, then open model dropdown
        click(800, 200)
        time.sleep(0.8)
        out["agent_menu_closed"] = cdp.js("const m=document.querySelector('.agent-menu'); return {cls:m?m.className:null};")
        cdp.eval("var t=document.querySelector('.chat-model-dropdown .model-dropdown-trigger')||document.querySelector('.chat-model-dropdown'); if(t) t.click(); true")
        time.sleep(1.2)
        out["model_open"] = cdp.js(MEASURE)
        out["model_open"]["menu"] = cdp.js("""
          const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),right:Math.round(b.right),bottom:Math.round(b.bottom)}};
          const dd=document.querySelector('.chat-model-dropdown'); return r(dd?dd.querySelector('.model-dropdown-menu'):null);
        """)
    finally:
        subprocess.run(["taskkill","/F","/T","/PID",str(edge.pid)], capture_output=True)
        kill_ud(ud)
    print(json.dumps(out, indent=2))

run()
