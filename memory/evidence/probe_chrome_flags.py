"""Probe which Chrome flags load the staged WinGent extension without hiding other extensions."""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.request

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EXT = os.path.expanduser(r"~\.WinGent\WinGentBridge")
PORT = 9334


def probe(name, args):
    profile = os.path.join(tempfile.gettempdir(), "chromeflagtest-" + name)
    shutil.rmtree(profile, ignore_errors=True)
    cmd = [CHROME, f"--user-data-dir={profile}", f"--remote-debugging-port={PORT}",
           "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
           *args, "about:blank"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(4)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=5) as r:
                targets = json.load(r)
        except Exception as e:
            print(name, "no cdp", type(e).__name__, e)
            return
        ext_targets = sorted({t.get("url", "") for t in targets if "chrome-extension://" in t.get("url", "")})
        print(name, "targets:", len(targets), "ext targets:", ext_targets)
        # read Preferences written in this profile to see unpacked/command-line ext entries
        for fn in ("Preferences", "Secure Preferences"):
            fp = os.path.join(profile, "Default", fn)
            if not os.path.exists(fp):
                continue
            try:
                d = json.load(open(fp, encoding="utf-8"))
            except Exception:
                continue
            for k, v in ((d.get("extensions") or {}).get("settings") or {}).items():
                path = str(v.get("path", ""))
                if "WinGent" in path or k == "olpplbfbjlmdbgchkfedcnknkadjcici":
                    print(" ", fn, k, "path=", path, "loc=", v.get("location"), "name=", (v.get("manifest") or {}).get("name"))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        time.sleep(1)
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    probe("load_extension_feature", [f"--load-extension={EXT}", "--disable-features=DisableLoadExtensionCommandLineSwitch"])
    probe("load_extension_only", [f"--load-extension={EXT}"])
    probe("except_only", [f"--disable-extensions-except={EXT}", "--disable-features=SkiaGraphite,DisableDisableExtensionsExceptCommandLineSwitch"])
    probe("load_and_except", [f"--load-extension={EXT}", f"--disable-extensions-except={EXT}", "--disable-features=DisableLoadExtensionCommandLineSwitch,DisableDisableExtensionsExceptCommandLineSwitch"])
