import os, subprocess, tempfile, time, urllib.request, sys
root = r"C:\Users\rishu\Desktop\AutoCua-main"
tmp = tempfile.mkdtemp(prefix="wg_nr_")
env = dict(os.environ, WINGENT_UI="webview", WINGENT_API_TOKEN="starttest", WINGENT_DATA_DIR=tmp)
p = subprocess.Popen([os.path.join(root, "venv", "Scripts", "python.exe"), os.path.join(root, "wingent.py")],
                     cwd=r"C:\Windows\Temp", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
ok = False
resp = None
try:
    for i in range(120):
        time.sleep(0.5)
        if p.poll() is not None:
            print("EXITED", p.returncode); break
        try:
            r = urllib.request.urlopen("http://127.0.0.1:27321/?token=starttest", timeout=1)
            print("UP", i, r.status, len(r.read(100))); ok = True; break
        except Exception as e:
            resp = str(e)
    if not ok:
        print("NO_UP", resp)
finally:
    p.terminate()
    try:
        out = p.communicate(timeout=5)[0]
    except Exception:
        p.kill(); out = ""
    print("LOG_TAIL", (out or "")[-600:])
    print("NONREPO_OK", ok)
    import shutil; shutil.rmtree(tmp, ignore_errors=True)
