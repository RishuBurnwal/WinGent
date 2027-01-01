import importlib.util, json, random, subprocess, sys, tempfile, time, base64
from pathlib import Path
ROOT = Path(r"C:\Users\rishu\Desktop\AutoCua-main")
EVID = ROOT / "memory" / "evidence"
spec = importlib.util.spec_from_file_location("lbs", str(EVID / "live_browser_settings_ui.py"))
lbs = importlib.util.module_from_spec(spec); spec.loader.exec_module(lbs)
port = random.randint(29700, 29850)
ud = tempfile.mkdtemp(prefix="edge_modebot_")
edge = subprocess.Popen([lbs.EDGE, "--headless", "--disable-gpu", "--remote-debugging-port=%d" % port,
    "--user-data-dir=" + ud, "--window-size=1280,800", "--no-first-run",
    lbs.BASE + "/?token=" + lbs.TOKEN], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    cdp = lbs.connect_page(port, "127.0.0.1:27321")
    cdp.call("Runtime.enable"); cdp.call("Page.enable")
    for _ in range(25):
        time.sleep(0.5)
        cdp.eval("window.postMessage('splashDone','*'); document.dispatchEvent(new CustomEvent('agentmode:ready')); true")
        if cdp.eval("!!document.getElementById('modeBot') && document.getElementById('modeBot').classList.contains('on')"):
            break
    time.sleep(1.0)
    open_info = cdp.js("""
      const btn=document.querySelector('.agent-btn')||document.querySelector('#agentModeWrap button');
      if(btn){btn.click();}
      return {clicked:!!btn, btnText:btn?btn.innerText:null};
    """)
    time.sleep(0.6)
    info2 = cdp.js("""
      const menu=document.querySelector('.agent-menu');
      const bot=document.getElementById('modeBot');
      const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),right:Math.round(b.right),bottom:Math.round(b.bottom)}};
      return {menu:r(menu), menuOpen:menu?menu.className:null, bot:r(bot), botOpacity:bot?getComputedStyle(bot).opacity:null};
    """)
    cdp.eval("document.querySelector('.agent-btn') && document.querySelector('.agent-btn').click(); true")
    time.sleep(0.3)
    model_probe = cdp.js("""
      const tr=document.querySelector('.chat-model-dropdown .model-dropdown-trigger')||document.querySelector('.chat-model-dropdown');
      if(tr) tr.click();
      const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),right:Math.round(b.right),bottom:Math.round(b.bottom)}};
      return {trigger:r(tr)};
    """)
    time.sleep(0.5)
    model_info = cdp.js("""
      const dd=document.querySelector('.chat-model-dropdown');
      const menu=dd?dd.querySelector('.model-dropdown-menu'):null;
      const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),right:Math.round(b.right),bottom:Math.round(b.bottom)}};
      return {ddClass:dd?dd.className:null, menu:r(menu), menuDisplay:menu?getComputedStyle(menu).display:null};
    """)
    print("MODEL_PROBE", json.dumps({"trigger": model_probe, "after": model_info}, indent=2))
    print("MENU_PROBE", json.dumps({"open": open_info, "after": info2}, indent=2))
    info = cdp.js("""
      const bot=document.getElementById('modeBot');
      const bar=document.querySelector('.left-bar');
      const strip=document.getElementById('agentResponseStrip');
      const box=document.querySelector('#chatWrapper .input-area-wrapper');
      const r=e=>{if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),right:Math.round(b.right),bottom:Math.round(b.bottom)}};
      const cs=bot?getComputedStyle(bot):null;
      const kids=strip?[...strip.querySelectorAll('*')].filter(e=>e.children.length===0&&(e.innerText||'').trim()).map(e=>({cls:e.className,id:e.id,text:(e.innerText||'').trim().slice(0,40),rect:r(e)})):[];
      const hero=document.querySelector('.welcome-hero');
      const hit=bot?document.elementsFromPoint(300, 500).slice(0,4).map(e=>e.id||e.className||e.tagName):[];
      const heroKids=hero?[...hero.querySelectorAll('*')].filter(e=>e.children.length===0&&(e.innerText||'').trim()).map(e=>{const b=e.getBoundingClientRect();const rg=document.createRange();rg.selectNodeContents(e);const rr=rg.getBoundingClientRect();return {tag:e.tagName,cls:e.className,id:e.id,text:(e.innerText||'').trim().slice(0,40),rect:r(e),glyph:{x:Math.round(rr.x),y:Math.round(rr.y),w:Math.round(rr.width),h:Math.round(rr.height)}}}):[];
      const barKids=[...bar.querySelectorAll('button,a,.chat-item,.left-bar-footer')].filter(e=>e.getClientRects().length).slice(0,12).map(e=>({cls:e.className,id:e.id,text:(e.innerText||'').trim().slice(0,25),rect:r(e)}));
      return {bot:r(bot), bar:r(bar), strip:r(strip), box:r(box), stripKids:kids, stripText:strip?strip.innerText.trim().slice(0,200):null, hero:r(hero), heroText:hero?hero.innerText.trim().slice(0,120):null, hitAt300_500:hit, heroKids:heroKids.slice(0,12), barKids:barKids, botOn:bot?bot.className:null, z:cs?cs.zIndex:null, left:cs?cs.left:null, opacity:cs?cs.opacity:null, transform:bot&&bot.querySelector('.mb-bot')?getComputedStyle(bot.querySelector('.mb-bot')).transform:null};
    """)
    print(json.dumps(info, indent=2))
    shot = cdp.call("Page.captureScreenshot", {"format": "png"})
    (EVID / "modebot_before.png").write_bytes(base64.b64decode(shot["data"]))
    print("SHOT", EVID / "modebot_before.png")
finally:
    edge.terminate()
    try: edge.wait(timeout=5)
    except Exception: edge.kill()
