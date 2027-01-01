"""Live Remote Control proof: viewer click + keyboard hit a real Tk window and audio track streams.

Uses an isolated WINGENT_DATA_DIR, a real RemoteService on Direct HTTPS/HTTP,
Edge headless viewer over WebRTC, and a centered topmost Tk window with an Entry.
The Entry starts unfocused: the remote click must focus it, then remote key
events must type a marker into it. Also verifies the host audio track exists and
produces frames (silent fallback when soundcard loopback is not installed).
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "memory" / "evidence"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
os.chdir(str(ROOT))
sys.path.insert(0, str(ROOT))

import requests
import urllib3
urllib3.disable_warnings()

spec = importlib.util.spec_from_file_location("live_remote_ui_test", str(EVIDENCE / "live_remote_ui_test.py"))
lrt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lrt)


TK_TARGET = r'''
import json, sys, time
import tkinter as tk
out = sys.argv[1]
root = tk.Tk()
root.title("WinGent Remote Input Proof")
w, h = 560, 160
sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2)
root.geometry("%dx%d+%d+%d" % (w, h, x, y))
root.attributes("-topmost", True)
entry = tk.Entry(root, font=("Segoe UI", 20))
entry.pack(fill="both", expand=True)
state = {"clicked": False, "focused": False, "events": []}
def write():
    state["text"] = entry.get()
    try:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
    except Exception:
        pass
def on_click(e):
    state["clicked"] = True
    state["events"].append({"type": "click", "x": e.x, "y": e.y, "ts": time.time()})
    write()
def on_focus(e):
    state["focused"] = True
    state["events"].append({"type": "focus", "ts": time.time()})
    write()
def on_key(e):
    state["events"].append({"type": "key", "char": e.char, "keysym": e.keysym, "ts": time.time()})
    write()
entry.bind("<Button-1>", on_click, add="+")
entry.bind("<FocusIn>", on_focus, add="+")
entry.bind("<KeyRelease>", on_key, add="+")
def tick():
    write()
    root.after(100, tick)
root.after(80, lambda: (root.focus_force(), root.lift(), root.attributes("-topmost", True)))
root.after(50, write)
root.after(100, tick)
root.mainloop()
'''


def read_json(path):
    for _ in range(5):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:
            time.sleep(0.1)
    return {}


def click_coords(cdp):
    data = json.loads(cdp.eval(
        "JSON.stringify((function(){var r=document.getElementById('screen').getBoundingClientRect();"
        "return {x:r.left+r.width/2,y:r.top+r.height/2,w:r.width,h:r.height,"
        "stage:(function(){var s=document.getElementById('stage').getBoundingClientRect();return {x:s.left,y:s.top,w:s.width,h:s.height};})()};})())"))
    return float(data["x"]), float(data["y"]), data


def main():
    tmp = tempfile.mkdtemp(prefix="wg_input_audio_")
    data_dir = os.path.join(tmp, "data")
    os.makedirs(data_dir, exist_ok=True)
    ud = os.path.join(tmp, "edge")
    os.makedirs(ud, exist_ok=True)
    target_file = os.path.join(tmp, "tk_target.json")
    target_py = os.path.join(tmp, "tk_target.py")
    Path(target_py).write_text(TK_TARGET, encoding="utf-8")
    os.environ["WINGENT_DATA_DIR"] = data_dir

    from WinGent.remote.server import RemoteService
    svc = RemoteService()
    edge = tk_proc = None
    cdp = None
    try:
        assert svc.set_host(True).get("ok")
        res = svc.set_direct(enabled=True, port=7444)
        assert res.get("ok"), res
        st = svc.status()
        port = st["direct"]["port"]
        code = st["direct"]["passcode"]
        print("REMOTE_DIRECT", port, st["direct"]["share_url"], flush=True)
        base = "https://127.0.0.1:%d" % port
        share_url = base + "/T/" + code

        tk_proc = subprocess.Popen([sys.executable, target_py, target_file], cwd=tmp,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.4)
        target = read_json(target_file)
        print("TK_READY", json.dumps({k: target.get(k) for k in ("clicked", "focused", "text")}), flush=True)
        assert target and target.get("text") == "" and not target.get("focused"), target

        edge = subprocess.Popen([
            EDGE, "--headless", "--disable-gpu", "--ignore-certificate-errors",
            "--remote-debugging-port=29225", "--user-data-dir=" + ud,
            "--window-size=1220,780", "--no-first-run",
            "--autoplay-policy=no-user-gesture-required", share_url,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp = lrt.connect_page(29225, "127.0.0.1:%d" % port, timeout=25)
        cdp.call("Runtime.enable")
        cdp.call("Page.enable")

        video_info = None
        for i in range(60):
            time.sleep(0.5)
            try:
                info = json.loads(cdp.eval(
                    "JSON.stringify({w:(document.getElementById('screen')||{}).videoWidth||0,"
                    "h:(document.getElementById('screen')||{}).videoHeight||0,"
                    "rs:(document.getElementById('screen')||{}).readyState||0,"
                    "connHidden:(document.getElementById('connection')||{}).hidden})"))
                if info["w"] > 0 and info["rs"] >= 2:
                    video_info = info
                    break
            except Exception:
                pass
        print("VIEWER_VIDEO", json.dumps(video_info), flush=True)
        assert video_info, "viewer video did not start"

        # Wait for WebRTC session and audio track
        sess = None
        for i in range(30):
            time.sleep(0.4)
            sessions = svc.status().get("sessions") or []
            if sessions and sessions[0].get("connected"):
                sess = sessions[0]
                break
        print("SESSION_READY", json.dumps(sess), flush=True)
        assert sess, "viewer session not connected"

        # Audio track + frames (silent fallback if no loopback device)
        audio_a = sess.get("audioFrames", 0)
        audio_eval = cdp.eval(
            "(function(){var v=document.getElementById('screen');v.muted=false;var p=v.play&&v.play();"
            "if(p&&p.catch)p.catch(function(){});var ts=(v.srcObject&&v.srcObject.getAudioTracks)?v.srcObject.getAudioTracks():[];"
            "return JSON.stringify({tracks:ts.length,state:ts[0]?ts[0].readyState:'',muted:v.muted,"
            "decoded:v.webkitAudioDecodedByteCount||0});})()")
        print("VIEWER_AUDIO_INIT", audio_eval, flush=True)
        time.sleep(2.5)
        st_audio = svc.status().get("sessions") or []
        sess_audio = st_audio[0] if st_audio else {}
        audio_b = sess_audio.get("audioFrames", 0)
        audio_after = cdp.eval(
            "(function(){var v=document.getElementById('screen');var ts=(v.srcObject&&v.srcObject.getAudioTracks)?v.srcObject.getAudioTracks():[];"
            "return JSON.stringify({tracks:ts.length,state:ts[0]?ts[0].readyState:'',enabled:ts[0]?ts[0].enabled:false,"
            "muted:v.muted,decoded:v.webkitAudioDecodedByteCount||0});})()")
        print("AUDIO_STATS", json.dumps({"ready": sess_audio.get("audioReady"), "loopback": sess_audio.get("audioLoopback"),
                                        "frames_before": audio_a, "frames_after": audio_b,
                                        "viewer": json.loads(audio_after)}), flush=True)
        assert sess_audio.get("audioReady") is True, sess_audio
        assert audio_b > audio_a, (audio_a, audio_b)
        assert json.loads(audio_after).get("tracks", 0) >= 1, audio_after

        # Click center of the video -> should land on the centered Tk Entry.
        x, y, rect = click_coords(cdp)
        print("CLICK_POINT", round(x, 1), round(y, 1), json.dumps(rect), flush=True)
        cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        time.sleep(0.25)
        cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        time.sleep(0.08)
        cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})
        time.sleep(1.2)
        sess_click = (svc.status().get("sessions") or [{}])[0]
        target_click = read_json(target_file)
        print("CLICK_RESULT", json.dumps({"inputCounts": sess_click.get("inputCounts"),
                                         "tk": {k: target_click.get(k) for k in ("clicked", "focused", "text")}}), flush=True)
        assert target_click.get("clicked") is True, target_click
        assert target_click.get("focused") is True, target_click
        assert sess_click.get("inputCounts", {}).get("down", 0) >= 1, sess_click.get("inputCounts")
        assert sess_click.get("inputCounts", {}).get("up", 0) >= 1, sess_click.get("inputCounts")

        # Keyboard input through viewer -> should type into the focused Entry.
        marker = "wingent"
        cdp.eval("document.getElementById('stage').focus(); true")
        for ch in marker:
            code = "Key" + ch.upper()
            vk = ord(ch.upper())
            cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "code": code, "key": ch,
                                                 "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk})
            time.sleep(0.04)
            cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "code": code, "key": ch,
                                                 "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk})
            time.sleep(0.05)
        time.sleep(1.2)
        sess_keys = (svc.status().get("sessions") or [{}])[0]
        target_keys = read_json(target_file)
        print("KEY_RESULT", json.dumps({"inputCounts": sess_keys.get("inputCounts"),
                                       "tk_text": target_keys.get("text"),
                                       "events": target_keys.get("events", [])[-8:]}), flush=True)
        assert target_keys.get("text") == marker, target_keys
        assert sess_keys.get("inputCounts", {}).get("key", 0) >= len(marker), sess_keys.get("inputCounts")
        print("AUDIO_BEHAVIOR", "loopback" if sess_audio.get("audioLoopback") else "silent-fallback", flush=True)
        cdp.screenshot("wingent-remote-input-proof.png")
        print("LIVE_REMOTE_INPUT_AUDIO_ALL_OK", flush=True)
    finally:
        try:
            if cdp:
                cdp.s.close()
        except Exception:
            pass
        for proc in (edge, tk_proc):
            if proc:
                try:
                    proc.terminate()
                    proc.wait(2)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        try:
            svc.set_host(False)
        except Exception:
            pass
        try:
            svc.shutdown()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
