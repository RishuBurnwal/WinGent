# Snapshot of the user's Chrome: main process command line, extension renderer count, windows.
$procs = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'chrome.exe' }
$mains = @($procs | Where-Object { $_.CommandLine -notmatch '--type=' })
foreach ($m in $mains) {
    "MAIN {0} :: {1}" -f $m.ProcessId, ($m.CommandLine -replace '\s+', ' ')
}
$ext = @($procs | Where-Object { $_.CommandLine -match '--extension-process' })
"EXTENSION_RENDERER_COUNT={0}" -f $ext.Count
$taken = @($mains | Where-Object { $_.CommandLine -match '--disable-extensions-except=' })
"TAKEN_BY_WINGENT_COUNT={0}" -f $taken.Count
# Extension IDs listed as unpacked / installed in the profile's Secure Preferences
$prefs = Join-Path $env:LOCALAPPDATA 'Google\Chrome\User Data\Default\Secure Preferences'
if (Test-Path $prefs) {
    try {
        $j = Get-Content -Raw -Path $prefs | ConvertFrom-Json
        $settings = $j.extensions.settings
        if ($settings) {
            $ids = @($settings.PSObject.Properties | Where-Object { $_.Value.state -ne 0 -or $_.Value.location -ne 0 } | ForEach-Object { $_.Name })
            "PREF_EXTENSION_ENTRIES={0}" -f $ids.Count
            foreach ($p in $settings.PSObject.Properties) {
                $loc = $p.Value.location
                $state = $p.Value.state
                $path = $p.Value.path
                "  EXT {0} location={1} state={2} path={3}" -f $p.Name, $loc, $state, $path
            }
        }
    } catch { "PREF_READ_ERROR $_" }
}
# Open top-level Chrome windows
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class W {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  public static System.Collections.Generic.List<string> Tabs() {
    var r = new System.Collections.Generic.List<string>();
    EnumWindows((h, l) => {
      if (!IsWindowVisible(h)) return true;
      var c = new StringBuilder(64); GetClassName(h, c, 64);
      if (!c.ToString().StartsWith("Chrome_WidgetWin")) return true;
      var t = new StringBuilder(512); GetWindowText(h, t, 512);
      if (t.Length > 0) r.Add(t.ToString());
      return true;
    }, IntPtr.Zero);
    return r;
  }
}
"@
$titles = [W]::Tabs()
"CHROME_WINDOWS={0}" -f $titles.Count
foreach ($t in $titles) { "  WINDOW {0}" -f $t }
