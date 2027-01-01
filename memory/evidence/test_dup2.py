import os, subprocess, sys, time, socket
from pathlib import Path
ROOT = Path(r"C:\Users\rishu\Desktop\AutoCua-main")
EVID = ROOT / "memory/evidence"
PY = str(ROOT / "venv/Scripts/python.exe")
env = os.environ.copy(); env.update({"WINGENT_UI": "webview", "PYTHONUNBUFFERED": "1"}); env.pop("WINGENT_APP_PORT", None)
def wait_port(port, timeout=30):
    end = time.time()+timeout
    while time.time()<end:
        try:
            s=socket.create_connection(("127.0.0.1",port),timeout=0.3); s.close(); return True
        except OSError: time.sleep(0.3)
    return False
def kill_tree(pid):
    subprocess.run(["taskkill","/F","/T","/PID",str(pid)],capture_output=True); time.sleep(0.4)
procs=[]; files=[]
try:
    f1=open(EVID/"dup2_p1.out","w",encoding="utf-8"); f1e=open(EVID/"dup2_p1.err","w",encoding="utf-8"); files += [f1,f1e]
    p1=subprocess.Popen([PY,str(ROOT/"wingent.py")],cwd=str(ROOT),env=env,stdout=f1,stderr=f1e); procs.append(p1)
    print("P1_PORT", wait_port(27321,35)); time.sleep(2.0)
    print("P1_POLL_BEFORE_P2", p1.poll())
    f2=open(EVID/"dup2_p2.out","w",encoding="utf-8"); f2e=open(EVID/"dup2_p2.err","w",encoding="utf-8"); files += [f2,f2e]
    p2=subprocess.Popen([PY,str(ROOT/"wingent.py")],cwd=str(ROOT),env=env,stdout=f2,stderr=f2e); procs.append(p2)
    for i in range(1,7):
        time.sleep(1.0)
        print(i, "p1.poll=", p1.poll(), "p2.poll=", p2.poll())
    for f in files:
        try: f.flush(); f.close()
        except Exception: pass
    print("P1ERR", (EVID/"dup2_p1.err").read_text(encoding="utf-8",errors="replace"))
    print("P2ERR", (EVID/"dup2_p2.err").read_text(encoding="utf-8",errors="replace"))
finally:
    for p in procs:
        try: kill_tree(p.pid)
        except Exception: pass
    for p in procs:
        try: p.kill()
        except Exception: pass
    for f in files:
        try: f.close()
        except Exception: pass
print("CLEAN")
