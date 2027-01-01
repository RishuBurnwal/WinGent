//! The bridge to WinGentBridge: the agent side of extension mode.
//!
//! A localhost websocket server the extension dials. `config.json` in the staged
//! copy of the extension (stage_bridge.rs) carries the port and a per-launch token;
//! the handshake is refused without the token in the path, and from any origin but
//! the extension's own. Over it the agent asks the extension for what it would
//! otherwise do over a debugging port: the scan (element.js) and the browser half of
//! every tool (tools.js). One request is in flight at a time, answered with
//! `{id, result}` or `{id, error}`; what the extension sends on its own in between
//! (a `notice` about a dialog it answered or a page that crashed, the Scan button's
//! `save`) is kept aside for whoever reads it.
//!
//! `ScannerInner` holds one of these in extension mode (`BrowserScanner.over_bridge`),
//! and the Python-facing `Bridge` class wraps the same one, so a test or a launcher
//! can stage the extension, start Chrome with it and wait for it to dial in. The
//! hand test (bridge_test.rs) shares the launch and the handshake guard.
//!
//! The Chrome launch finds the browser the way the debugging-port mode does
//! (browser.rs find_chrome) and starts it itself, on macOS, Windows and Linux;
//! `take_chrome` is how a run gets the person's own Chrome on the line.
//!
//! The desktop app keeps a line of its own open for as long as it is open, runs
//! or no runs (`idle_bridge_start`, ui/service.py), listed in config.json as the
//! app's (`"app": true`): the line the extension's chat panel always reaches the
//! app on. It asks the browser nothing and only answers what the extension sends
//! by itself: the side panel's `chat` (a task for the app to run, in the
//! extension's own session), `models` (its provider and model menus), `key`
//! (an API key to save or delete), `status` (how its task goes) and `stop` (its
//! Stop), which the app answers (`idle_bridge_requests`),
//! and the Scan button's `save`, so a scan can be saved under debug/ without the
//! hand test. The extension leaves it out of its runs (background.js). A `chat`
//! is turned away while the side panel's own task holds the run lock
//! (`hold_run_lock`): one panel task at a time, on a lane of its own beside the
//! app's runs, their sub-agents and terminal runs, which hold none.

use std::collections::{HashMap, VecDeque};
use std::fs;
use std::fs::File;
use std::io;
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU16, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use pyo3::prelude::*;
use serde_json::{json, Value};
use tungstenite::handshake::server::{ErrorResponse, Request, Response};
use tungstenite::http::StatusCode;
use tungstenite::{accept_hdr, Message, WebSocket};

use crate::browser::connector::{SResult, ScanErr};
use crate::browser::stage_bridge;

/// How long a request waits for the extension to dial in (or back in: its worker
/// redials half a second after a close) before giving up.
const CONNECT_WAIT: Duration = Duration::from_secs(3);
/// Reads come back this often to look for Ctrl-C.
const READ_SLICE: Duration = Duration::from_millis(200);
/// Notices kept for the model, newest kept (browser.rs keeps the same number).
const NOTICE_CAP: usize = 8;
/// How long Chrome started again after it went away (`relaunch`) has to come up and
/// its extension to dial back in; a fresh launch dials in within 1 to 2 s.
const RELAUNCH_WAIT: Duration = Duration::from_secs(30);
/// How long a Chrome already running with WinGentBridge gets to dial a new run in
/// (`take_chrome`): its worker reads config.json again each time it dials, every
/// half second while nobody is on the line, so it is here in about a second.
const ATTACH_WAIT: Duration = Duration::from_secs(2);
/// How long the worker gets to wake after its 30 s chrome.alarms event (plus
/// Chrome start/dial latency) when the service worker was asleep: branding blocks
/// navigating to chrome-extension:// from the command line, so an alarm in the
/// extension is the reliable wake path (background.js).
const WAKE_WAIT: Duration = Duration::from_secs(35);

/// Chrome's own user data folder, where the person's Default profile lives: a launch
/// without --user-data-dir uses it. The person's Chrome is extension mode's browser.
pub fn default_user_data_dir() -> PathBuf {
    if cfg!(windows) {
        let local = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_default();
        return local.join("Google").join("Chrome").join("User Data");
    }
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_default();
    if cfg!(target_os = "macos") {
        home.join("Library/Application Support/Google/Chrome")
    } else {
        home.join(".config/google-chrome")
    }
}

/// Whether something listens on a bridge port: an agent still on the line.
fn port_live(port: u16) -> bool {
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(100)).is_ok()
}

/// config.json in the staged copy lists every agent on the line, `{"bridges": [{port,
/// token}, ...]}`, and the extension dials each (background.js). `edit` adds this
/// bridge's entry or takes it out. Several agents open at once in a parallel run, so the
/// file is rewritten under a lock file and swapped in whole; entries whose port no one
/// listens on any more (a process that ended without dropping its bridge) are dropped on
/// the way, `own` excepted.
fn config_write(staged: &Path, own: u16, edit: impl FnOnce(&mut Vec<Value>)) -> io::Result<()> {
    let lock = staged.join("config.lock");
    let mut tries = 0;
    loop {
        match fs::OpenOptions::new().write(true).create_new(true).open(&lock) {
            Ok(_) => break,
            Err(_) if tries < 200 => {
                tries += 1;
                std::thread::sleep(Duration::from_millis(10));
            }
            // Two seconds: a lock left by a process that died holding it.
            Err(_) => {
                let _ = fs::remove_file(&lock);
            }
        }
    }
    let path = staged.join("config.json");
    let mut entries: Vec<Value> = fs::read(&path)
        .ok()
        .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .map(|v| match v.get("bridges").and_then(Value::as_array) {
            Some(list) => list.clone(),
            None if v.get("port").is_some() => vec![v],
            None => Vec::new(),
        })
        .unwrap_or_default();
    entries.retain(|e| match e.get("port").and_then(Value::as_u64) {
        Some(p) if p == own as u64 => false, // this bridge's own entry: `edit` decides
        Some(p) => u16::try_from(p).is_ok_and(port_live),
        None => false,
    });
    edit(&mut entries);
    let tmp = staged.join("config.json.tmp");
    let written = fs::write(&tmp, json!({ "bridges": entries }).to_string()).and_then(|_| fs::rename(&tmp, &path));
    let _ = fs::remove_file(&lock);
    written
}

/// A bridge's entry in config.json: its port and token, and for the app's own line
/// (`idle_serve`) `"app": true`, which the extension sends the side panel's requests
/// to and leaves out of its runs (background.js).
fn config_entry(port: u16, token: &str, app: bool) -> Value {
    if app {
        json!({ "port": port, "token": token, "app": true })
    } else {
        json!({ "port": port, "token": token })
    }
}

/// 24 random bytes as hex: the per-launch token the extension must present.
pub fn token() -> io::Result<String> {
    use ring::rand::SecureRandom;
    let mut b = [0u8; 24];
    ring::rand::SystemRandom::new()
        .fill(&mut b)
        .map_err(|_| io::Error::other("no system randomness"))?;
    Ok(b.iter().map(|x| format!("{x:02x}")).collect())
}

/// Start Chrome with the staged extension: the two flags that load it
/// (--disable-extensions-except with the staged copy, and the feature that would block
/// that switch turned off), so it comes up with no prompt and no debugging port.
/// Chrome's own "'WinGent' started debugging this browser" bar shows while the agent
/// drives a tab, and its Cancel button takes the browser back from the agent
/// (tools.js). `user_data_dir` None is the person's own Chrome; `restore` brings back
/// the tabs of a Chrome just quit; `extra` adds switches (a test passes a debugging
/// port). The browser is the one the debugging-port mode drives (browser.rs
/// find_chrome: Chrome, else Chromium or Edge).
///
/// On macOS the browser is started through the system's own launcher (`open`), not
/// as a child of this process. macOS 27 keeps every other program out of the data
/// folders of the browsers Apple lists (Chrome, Edge, Brave, Firefox: its XProtect
/// app-protection rules), denying without a prompt, and a process started from here
/// counts as this program, whatever binary it runs: a Chrome spawned as a child was
/// refused its own profile folder (`Failed to create .../Google/Chrome/SingletonLock:
/// Operation not permitted`) and quit before the extension could dial, so every run
/// on the person's own Chrome failed on macOS 27 (measured). Launched by `open`,
/// Chrome is Chrome to macOS and opens its profile as always; it is also independent
/// of this process and its terminal, as the process group of its own gives it
/// elsewhere.
pub fn launch_chrome(
    staged: &Path,
    user_data_dir: Option<&Path>,
    restore: bool,
    extra: &[String],
) -> SResult<()> {
    let chrome = crate::browser::connector::find_extension_browser()?;
    let mut args: Vec<String> = Vec::new();
    if let Some(dir) = user_data_dir {
        fs::create_dir_all(dir)
            .map_err(|e| ScanErr::s(format!("could not create {}: {e}", dir.display())))?;
        args.push(format!("--user-data-dir={}", dir.display()));
        args.extend(["--no-first-run".to_string(), "--no-default-browser-check".to_string()]);
    }
    if restore {
        args.push("--restore-last-session".to_string());
    }
    args.push(format!("--disable-extensions-except={}", staged.display()));
    // Only the last --disable-features switch counts, so Windows keeps the rasterizer
    // the debugging-port mode asks for (browser.rs) in the same list.
    args.push(if cfg!(windows) {
        "--disable-features=SkiaGraphite,DisableDisableExtensionsExceptCommandLineSwitch".to_string()
    } else {
        "--disable-features=DisableDisableExtensionsExceptCommandLineSwitch".to_string()
    });
    args.extend(extra.iter().cloned());
    if cfg!(target_os = "macos") {
        if let Some(bundle) = app_bundle(&chrome) {
            // -n: a new instance even while another Chrome runs (on another profile;
            // take_chrome quits one on this profile first).
            let status = Command::new("/usr/bin/open")
                .arg("-n")
                .arg("-a")
                .arg(&bundle)
                .arg("--args")
                .args(&args)
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map_err(|e| ScanErr::s(format!("could not launch Chrome: {e}")))?;
            if !status.success() {
                return Err(ScanErr::s(format!(
                    "could not launch Chrome: open {} exited with {status}",
                    bundle.display()
                )));
            }
            return Ok(());
        }
    }
    let mut cmd = Command::new(chrome);
    cmd.args(&args).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    detach(&mut cmd);
    cmd.spawn().map_err(|e| ScanErr::s(format!("could not launch Chrome: {e}")))?;
    Ok(())
}

/// The .app bundle the browser binary `binary` lives in (its `Contents/MacOS/...`
/// executable), or None for a bare binary.
pub(crate) fn app_bundle(binary: &Path) -> Option<PathBuf> {
    binary
        .ancestors()
        .find(|p| p.extension().is_some_and(|e| e == "app"))
        .map(PathBuf::from)
}

/// The browser in a process group of its own: it is the person's browser and outlives
/// the run, whatever happens to this process or its terminal.
#[cfg(unix)]
fn detach(cmd: &mut Command) {
    use std::os::unix::process::CommandExt;
    cmd.process_group(0);
}

/// CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS.
#[cfg(windows)]
fn detach(cmd: &mut Command) {
    use std::os::windows::process::CommandExt;
    cmd.creation_flags(0x0000_0200 | 0x0000_0008);
}

/// Quit the Chrome running on `dir`, if any, and wait for it to be gone. Its
/// SingletonLock is a symlink to `host-pid` (on macOS 27 the person's own Chrome's
/// folder cannot be read from here, and the process list names the pid instead:
/// browser.rs chrome_main_pid_on), and SIGTERM is Chrome's graceful exit,
/// which saves the session; a Chrome left running would keep its old worker and take
/// a new launch over, flags ignored. The wait is on the process, not the symlink:
/// Chrome is gone 0.1 s after the signal and leaves the symlink behind (measured), and
/// a launch takes a stale lock over by itself. Says whether one was quit.
#[cfg(unix)]
pub fn quit_chrome_on(dir: &Path) -> bool {
    let pid = match fs::read_link(dir.join("SingletonLock")) {
        Ok(target) => target
            .to_string_lossy()
            .rsplit('-')
            .next()
            .and_then(|p| p.parse::<u32>().ok())
            // A lock a crashed Chrome left behind names a pid another program may
            // have by now: only a browser is quit.
            .filter(|&pid| crate::browser::connector::live_browser_pid(pid)),
        Err(e) if e.kind() == io::ErrorKind::NotFound => None,
        Err(_) => crate::browser::connector::chrome_main_pid_on(dir),
    };
    let Some(pid) = pid else { return false };
    let _ = Command::new("kill").arg(pid.to_string()).status();
    let dir = dir.to_path_buf();
    for _ in 0..80 {
        if !crate::browser::connector::profile_locked_by_live_chrome(&dir) {
            break;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    true
}

/// Windows: the Chrome on `dir` is found the way a second Chrome finds it, by its
/// Chrome_MessageWindow, which is named after the user data folder, and quit through
/// Chrome's own log-off path: WM_ENDSESSION on one of its browser windows saves every
/// window as the session and ends the process (chrome::SessionEnding), the function
/// SIGTERM runs on macOS and Linux, so like SIGTERM it asks no "Leave site?" question.
/// Measured on Chrome 154: gone in 0.2 s, exit type SessionEnded, both windows and
/// every tab back with --restore-last-session, where taskkill's WM_CLOSE left Chrome
/// running and restored nothing. Same escalation as utils/chrome_restore.py
/// `_close_gracefully`: a Chrome just started (for example relaunched by the restore
/// hook right after the last run) holds its profile lock before its message window
/// or browser window is ready, and can ignore WM_ENDSESSION while starting, so the
/// session-end request is retried for ~9 s, then taskkill /PID (graceful) and finally
/// taskkill /F /T (force) are tried. Says whether it is gone. One refusing every
/// step (running elevated) is left running, and `take_chrome` says so.
#[cfg(windows)]
pub fn quit_chrome_on(dir: &Path) -> bool {
    let dir = dir.to_path_buf();
    let unlocked = |d: &PathBuf| !crate::browser::connector::profile_locked_by_live_chrome(d);
    let wait_unlocked = |d: &PathBuf, seconds: f64| -> bool {
        let deadline = Instant::now() + Duration::from_secs_f64(seconds);
        loop {
            if unlocked(d) {
                return true;
            }
            if Instant::now() >= deadline {
                return unlocked(d);
            }
            std::thread::sleep(Duration::from_millis(200));
        }
    };
    let mut pid: Option<u32> = None;
    let deadline = Instant::now() + Duration::from_secs(9);
    while Instant::now() < deadline {
        if unlocked(&dir) {
            return true;
        }
        if pid.is_none() {
            pid = win::chrome_on(&dir);
        }
        if let Some(p) = pid {
            if win::end_session(p) && wait_unlocked(&dir, 2.0) {
                return true;
            }
        }
        std::thread::sleep(Duration::from_millis(300));
    }
    let Some(p) = pid.or_else(|| win::chrome_on(&dir)) else {
        return unlocked(&dir);
    };
    if unlocked(&dir) {
        return true;
    }
    println!("The Chrome on this profile did not close on session-end; closing it with taskkill.");
    // Fallback 1: graceful taskkill (WM_CLOSE to the process tree).
    let _ = Command::new("taskkill")
        .args(["/PID", &p.to_string()])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    if wait_unlocked(&dir, 3.0) {
        return true;
    }
    // Fallback 2: force close the tree so the next run is not blocked.
    let _ = Command::new("taskkill")
        .args(["/F", "/T", "/PID", &p.to_string()])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    wait_unlocked(&dir, 4.0)
}

#[cfg(windows)]
mod win {
    use std::ffi::c_void;
    use std::path::Path;

    type Hwnd = *mut c_void;
    const WM_ENDSESSION: u32 = 0x0016;
    const ENDSESSION_CLOSEAPP: isize = 0x1;

    #[link(name = "user32")]
    extern "system" {
        fn FindWindowExW(parent: Hwnd, after: Hwnd, class: *const u16, title: *const u16) -> Hwnd;
        fn GetWindowTextW(hwnd: Hwnd, text: *mut u16, len: i32) -> i32;
        fn GetWindowThreadProcessId(hwnd: Hwnd, pid: *mut u32) -> u32;
        fn PostMessageW(hwnd: Hwnd, msg: u32, wparam: usize, lparam: isize) -> i32;
    }

    fn same_dir(a: &str, b: &str) -> bool {
        let norm = |s: &str| s.replace('/', "\\").trim_end_matches('\\').to_lowercase();
        norm(a) == norm(b)
    }

    /// The pid of the Chrome holding `dir`: its ProcessSingleton window (message-only,
    /// class Chrome_MessageWindow) carries the user data folder as its title. Other
    /// Chromium apps (Edge, WebView2, CEF) have their own folders there.
    pub fn chrome_on(dir: &Path) -> Option<u32> {
        let want = std::path::absolute(dir).unwrap_or_else(|_| dir.to_path_buf());
        let want = want.to_string_lossy();
        let class: Vec<u16> = "Chrome_MessageWindow".encode_utf16().chain([0]).collect();
        let message_only = -3isize as Hwnd; // HWND_MESSAGE
        let mut hwnd: Hwnd = std::ptr::null_mut();
        loop {
            hwnd = unsafe { FindWindowExW(message_only, hwnd, class.as_ptr(), std::ptr::null()) };
            if hwnd.is_null() {
                return None;
            }
            let mut text = [0u16; 1024];
            let n = unsafe { GetWindowTextW(hwnd, text.as_mut_ptr(), text.len() as i32) };
            if same_dir(&String::from_utf16_lossy(&text[..n.max(0) as usize]), &want) {
                let mut pid = 0u32;
                unsafe { GetWindowThreadProcessId(hwnd, &mut pid) };
                return (pid != 0).then_some(pid);
            }
        }
    }

    /// WM_ENDSESSION to one browser window of `pid` (browser.rs windows_of: its
    /// frames, visible and owned by nothing). False when it has none, or Windows
    /// refused the message (a Chrome running elevated takes none from here).
    pub fn end_session(pid: u32) -> bool {
        match crate::browser::connector::win_tabs::windows_of(pid).first() {
            Some(&(hwnd, _)) => unsafe {
                PostMessageW(hwnd as Hwnd, WM_ENDSESSION, 1, ENDSESSION_CLOSEAPP) != 0
            },
            None => false,
        }
    }
}

/// Extension mode's bridge with the browser on the line, for the agent service: the
/// extension staged into its usual place (stage_bridge::default_dest), the server
/// open, and Chrome taken (`Bridge::take_chrome`).
pub fn open_on_chrome(src: &Path, user_data_dir: Option<PathBuf>, fallback_profile: Option<PathBuf>) -> SResult<Arc<Mutex<Bridge>>> {
    let dest = stage_bridge::default_dest();
    let mut bridge = Bridge::open(src, &dest)
        .map_err(|e| ScanErr::s(format!("could not open the bridge to WinGentBridge: {e}")))?;
    bridge.take_chrome(user_data_dir, fallback_profile)?;
    Ok(Arc::new(Mutex::new(bridge)))
}

/// The websocket handshake with the extension, or nothing: refused without this
/// launch's token in the path or from any origin but the extension's own, and a
/// plain TCP connection that is not a websocket is dropped the same way. `token`: all
/// the path's `token=` must say (the app's line adds `&line=app`, `try_accept`).
pub fn accept_extension(stream: TcpStream, token: &str, origin: &str) -> Option<WebSocket<TcpStream>> {
    stream.set_nonblocking(false).ok()?;
    stream.set_read_timeout(Some(Duration::from_secs(2))).ok()?;
    let path = format!("/bridge?token={token}");
    let guard = |req: &Request, resp: Response| -> Result<Response, ErrorResponse> {
        let ok = req.uri().path_and_query().is_some_and(|p| p.as_str() == path)
            && req.headers().get("origin").and_then(|v| v.to_str().ok()) == Some(origin);
        if ok {
            Ok(resp)
        } else {
            let mut refused = ErrorResponse::new(Some("forbidden".to_string()));
            *refused.status_mut() = StatusCode::FORBIDDEN;
            Err(refused)
        }
    };
    accept_hdr(stream, guard).ok()
}

/// How Chrome was put on the line, for `chrome_gone`/`relaunch`.
#[derive(Clone)]
enum Launch {
    /// Started by this bridge with the WinGentBridge extension switches on a
    /// profile folder (named profile or the dedicated WinGent profile).
    Switched { dir: Option<PathBuf>, restore: bool, extra: Vec<String> },
    /// The person's own Chrome, driven through a persistent WinGentBridge
    /// install; WinGent never quit or flagged it. If it goes away mid-run,
    /// `relaunch` uses the dedicated profile, never the person's Chrome.
    Attached,
}

pub struct Bridge {
    listener: TcpListener,
    port: u16,
    token: String,
    origin: String,
    staged: PathBuf,
    extension_id: String,
    conn: Option<WebSocket<TcpStream>>,
    next_id: u64,
    /// What the extension reported on its own, in the model's words.
    notices: VecDeque<String>,
    /// Popups (alerts, confirms, prompts) open right now, by tab id: what tools.js
    /// reported when one opened (`{type: "dialog", tabId, params}`, params null once
    /// it closed).
    /// The page is frozen until the model answers it (browser.rs `open_dialog`).
    dialogs: HashMap<i64, Value>,
    /// Tabs the extension closed and opened again because their page froze or crashed
    /// (tools.js toolsReopen): old tab id -> the tab that took its place.
    reopened: HashMap<i64, i64>,
    /// Requests the extension made (string ids) that nothing here answers, for
    /// whoever reads them: none today, the Scan button's `save` being answered
    /// in `stash`.
    inbox: VecDeque<Value>,
    /// The run lock (`hold_run_lock`), held for as long as this bridge lives and
    /// never read: the side panel's task's bridge has one (`PANEL_TASK`), every
    /// other run's and the app's line none.
    _run_lock: Option<File>,
    /// The app's own line (`idle_serve`): the one that takes the side panel's
    /// requests, for the app to answer.
    idle: bool,
    /// How Chrome was started from here (`launch_chrome`): its user data folder (None:
    /// the person's own), --restore-last-session, and the extra switches. What
    /// `relaunch` starts again when Chrome goes away mid-run; None when Chrome was not
    /// started from here.
    launched: Option<Launch>,
    /// Dedicated WinGent profile used when the person's Chrome cannot attach
    /// (WinGentBridge not installed, disabled, or blocked by Chrome policy).
    fallback_profile: Option<PathBuf>,
}

impl Drop for Bridge {
    /// Off the list the extension dials: this agent is gone.
    fn drop(&mut self) {
        let _ = config_write(&self.staged, self.port, |_| {});
    }
}

impl Bridge {
    /// Stage the extension from `src` into `dest`, open the server on a free port
    /// and write the extension's config.json. Chrome is not started here. In the
    /// side panel's task (`PANEL_TASK`) the run lock is held for as long as the
    /// bridge lives: the app's line takes no second panel task meanwhile.
    pub fn open(src: &Path, dest: &Path) -> io::Result<Bridge> {
        Self::open_with(src, dest, true)
    }

    /// `open`, holding the run lock or not: the app's line (`idle_serve`) holds none,
    /// and is listed as the app's (`config_entry`).
    fn open_with(src: &Path, dest: &Path, run: bool) -> io::Result<Bridge> {
        let _run_lock = if run && std::env::var_os(PANEL_TASK).is_some() { hold_run_lock() } else { None };
        let staged = stage_bridge::stage(src, dest)?;
        let extension_id = stage_bridge::extension_id(&staged);
        let listener = TcpListener::bind("127.0.0.1:0")?;
        listener.set_nonblocking(true)?;
        let port = listener.local_addr()?.port();
        let token = token()?;
        let entry = config_entry(port, &token, !run);
        config_write(&staged, port, |entries| entries.push(entry))?;
        if !run {
            IDLE_PORT.store(port, Ordering::Relaxed);
        }
        Ok(Bridge {
            listener,
            port,
            origin: format!("chrome-extension://{extension_id}"),
            token,
            staged,
            extension_id,
            conn: None,
            next_id: 0,
            notices: VecDeque::new(),
            dialogs: HashMap::new(),
            reopened: HashMap::new(),
            inbox: VecDeque::new(),
            _run_lock,
            idle: !run,
            launched: None,
            fallback_profile: None,
        })
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    pub fn token(&self) -> &str {
        &self.token
    }

    pub fn staged(&self) -> &Path {
        &self.staged
    }

    pub fn extension_id(&self) -> &str {
        &self.extension_id
    }

    /// Take a connection waiting on the listener, if there is one. A new worker
    /// (Chrome restarted the extension) replaces the connection held so far. All
    /// that wait are tried, oldest first: other bridges' port checks (config_write's
    /// port_live) wait there too, each refused at once. The app's line takes only a
    /// worker that dials it as the app's (`&line=app`, background.js dial): an older
    /// worker, in a Chrome open since before this line stayed on through runs, would
    /// count it as an agent and never let a run go.
    fn try_accept(&mut self) -> bool {
        let key = if self.idle { format!("{}&line=app", self.token) } else { self.token.clone() };
        while let Ok((stream, _)) = self.listener.accept() {
            if let Some(ws) = accept_extension(stream, &key, &self.origin) {
                self.conn = Some(ws);
                self.dialogs.clear();
                if self.idle {
                    if let Ok(mut slot) = IDLE_EXT_INFO.lock() {
                        *slot = None;
                    }
                    IDLE_EXT_CONNECTED.store(true, Ordering::Relaxed);
                }
                return true;
            }
        }
        false
    }

    /// Note how Chrome was started, for `relaunch`.
    pub fn note_launch(&mut self, user_data_dir: Option<PathBuf>, restore: bool, extra: Vec<String>) {
        self.launched = Some(Launch::Switched { dir: user_data_dir, restore, extra });
    }

    /// Chrome went away mid-run (crashed, killed or quit): it was started from here
    /// or attached to, the extension is not on the line, and no live Chrome holds its
    /// user data folder any more. A Chrome still up whose extension is only dialling
    /// back in is not gone.
    pub fn chrome_gone(&mut self) -> bool {
        let dir = match self.launched.as_ref() {
            Some(Launch::Switched { dir: Some(dir), .. }) => dir.clone(),
            Some(_) => default_user_data_dir(),
            None => return false,
        };
        if self.connected() {
            return false;
        }
        !crate::browser::connector::profile_locked_by_live_chrome(&dir)
    }

    /// Start Chrome again the way it was started, and wait for the extension to dial
    /// back in. False when Chrome was not started from here, or it never dialled in.
    /// An attached person's Chrome is never relaunched with extension switches: a
    /// mid-run loss falls back to the dedicated WinGent profile instead.
    pub fn relaunch(&mut self) -> SResult<bool> {
        let Some(launch) = self.launched.clone() else {
            return Ok(false);
        };
        self.conn = None;
        self.dialogs.clear();
        self.reopened.clear();
        match launch {
            Launch::Switched { dir, restore, extra } => {
                launch_chrome(&self.staged, dir.as_deref(), restore, &extra)?;
                self.wait_connected(RELAUNCH_WAIT)
            }
            Launch::Attached => {
                let Some(dir) = self.fallback_profile.clone() else {
                    return Ok(false);
                };
                launch_chrome(&self.staged, Some(&dir), true, &[])?;
                self.note_launch(Some(dir), true, Vec::new());
                self.wait_connected(RELAUNCH_WAIT)
            }
        }
    }

    /// Attach this bridge to the person's Chrome when possible (persistent
    /// WinGentBridge install; no extension switches, no quit/relaunch). When it
    /// cannot attach (not installed, disabled, blocked by policy), use the
    /// dedicated WinGent profile side by side with the person's Chrome.
    pub fn take_chrome(&mut self, user_data_dir: Option<PathBuf>, fallback_profile: Option<PathBuf>) -> SResult<()> {
        self.fallback_profile = fallback_profile.clone();
        if let Some(dir) = user_data_dir {
            return self.take_profile(dir);
        }
        // Only attach to the person's normal Chrome when it is ALREADY open with
        // WinGentBridge loaded. Never start, flag or quit their Chrome.
        let dir = default_user_data_dir();
        if crate::browser::connector::profile_locked_by_live_chrome(&dir) {
            if self.wait_connected(ATTACH_WAIT)? {
                self.launched = Some(Launch::Attached);
                return Ok(());
            }
            // The MV3 worker may be asleep: its chrome.alarms event wakes it within
            // 30 s and connect() then dials this bridge's new port.
            if self.wait_connected(WAKE_WAIT)? {
                self.launched = Some(Launch::Attached);
                return Ok(());
            }
            println!(
                "WinGentBridge did not attach to your Chrome (not installed, disabled, or blocked by policy); \
                 using WinGent's own browser profile for this run (your Chrome stays untouched)."
            );
        }
        let dir = fallback_profile.ok_or_else(|| {
            ScanErr::s("no dedicated WinGent browser profile is available for this run")
        })?;
        println!("Using WinGent's dedicated browser profile: {}", dir.display());
        self.take_profile(dir)
    }

    /// Named/dedicated profile folder: attach when a Chrome on it already has
    /// WinGentBridge, else restart that profile's Chrome with the extension flags.
    fn take_profile(&mut self, dir: PathBuf) -> SResult<()> {
        let mut quit = false;
        if crate::browser::connector::profile_locked_by_live_chrome(&dir) {
            if self.wait_connected(ATTACH_WAIT)? {
                self.note_launch(Some(dir), true, Vec::new());
                return Ok(());
            }
            if self.wait_connected(WAKE_WAIT)? {
                self.note_launch(Some(dir), true, Vec::new());
                return Ok(());
            }
            quit = quit_chrome_on(&dir);
            if !quit {
                return Err(ScanErr::s(format!(
                    "The browser on {} could not be quit from here: close it and start the run again",
                    dir.display()
                )));
            }
            println!("Closed WinGent's browser on its dedicated profile; it comes back with its tabs.");
        }
        launch_chrome(&self.staged, Some(&dir), quit, &[])?;
        self.note_launch(Some(dir), quit, Vec::new());
        if !self.wait_connected(RELAUNCH_WAIT)? {
            return Err(ScanErr::s(
                "WinGent's browser started, but the WinGent extension did not dial in \
                 (check that this browser still accepts the extension launch flags)",
            ));
        }
        Ok(())
    }

    /// Whether the extension is on the line (taking its connection if it is waiting).
    pub fn connected(&mut self) -> bool {
        if self.conn.is_none() {
            self.try_accept();
        }
        self.conn.is_some()
    }

    /// Wait up to `timeout` for the extension to dial in. Ctrl-C ends the wait.
    pub fn wait_connected(&mut self, timeout: Duration) -> SResult<bool> {
        let deadline = Instant::now() + timeout;
        loop {
            if self.connected() {
                return Ok(true);
            }
            if Instant::now() >= deadline {
                return Ok(false);
            }
            crate::browser::connector::check_py_signals()?;
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    /// Forget the connection; for the app's own line report it disconnected at once
    /// so Settings -> Browser cannot show a stale Connected after a close/read error.
    fn drop_conn(&mut self) {
        self.conn = None;
        if self.idle {
            IDLE_EXT_CONNECTED.store(false, Ordering::Relaxed);
            if let Ok(mut slot) = IDLE_EXT_INFO.lock() {
                *slot = None;
            }
        }
    }

    fn lost(&mut self, kind: &str) -> ScanErr {
        self.drop_conn();
        ScanErr::s(format!("{kind}: the connection to WinGentBridge was lost"))
    }

    /// One request, answered. The extension's own messages read on the way are kept
    /// (`stash`); a reply to a request given up on earlier is dropped.
    pub fn request(&mut self, mut payload: Value, timeout: Duration) -> SResult<Value> {
        let kind = payload
            .get("type")
            .and_then(Value::as_str)
            .unwrap_or("request")
            .to_string();
        if !self.wait_connected(CONNECT_WAIT)? {
            return Err(ScanErr::s(
                "WinGentBridge is not connected: Chrome is not running with the extension, \
                 or the extension has not dialled in yet",
            ));
        }
        self.next_id += 1;
        let id = self.next_id;
        payload["id"] = json!(id);
        let text = payload.to_string();
        {
            let ws = self.conn.as_mut().expect("connected above");
            ws.get_ref().set_read_timeout(Some(READ_SLICE)).ok();
            if ws.send(Message::Text(text)).is_err() {
                return Err(self.lost(&kind));
            }
        }
        let deadline = Instant::now() + timeout;
        loop {
            // Checked on every pass, not only when the line is quiet: a steady stream
            // of messages from the extension must not keep a request waiting past its
            // time, or deaf to Ctrl-C (Cdp::rpc does the same).
            crate::browser::connector::check_py_signals()?;
            if Instant::now() >= deadline {
                return Err(ScanErr::s(format!(
                    "{kind}: no answer from WinGentBridge in {}s",
                    timeout.as_secs_f64()
                )));
            }
            let text = match self.conn.as_mut().expect("connected above").read() {
                Ok(Message::Text(t)) => t,
                Ok(Message::Close(_)) => return Err(self.lost(&kind)),
                Ok(_) => continue,
                Err(tungstenite::Error::Io(e))
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut | io::ErrorKind::Interrupted
                    ) =>
                {
                    continue;
                }
                Err(_) => return Err(self.lost(&kind)),
            };
            let Ok(m) = serde_json::from_str::<Value>(&text) else { continue };
            if m.get("id").and_then(Value::as_u64) == Some(id) {
                if let Some(err) = m.get("error") {
                    return Err(ScanErr::s(
                        err.as_str().map(str::to_string).unwrap_or_else(|| err.to_string()),
                    ));
                }
                return Ok(m.get("result").cloned().unwrap_or(Value::Null));
            }
            self.stash(m);
        }
    }

    /// One request sent, its answer not waited for: `stash` drops the answer when a
    /// later read meets it (an answer has no `type`). Not connected: nothing sent,
    /// and no wait for the extension either.
    pub fn send(&mut self, mut payload: Value) -> SResult<()> {
        if !self.connected() {
            return Ok(());
        }
        self.next_id += 1;
        payload["id"] = json!(self.next_id);
        let kind = payload.get("type").and_then(Value::as_str).unwrap_or("request").to_string();
        let ws = self.conn.as_mut().expect("connected above");
        if ws.send(Message::Text(payload.to_string())).is_err() {
            return Err(self.lost(&kind));
        }
        Ok(())
    }

    /// Read what the extension sent on its own for up to `wait`, asking it nothing:
    /// notices and its own requests. Ctrl-C ends the read.
    pub fn poll(&mut self, wait: Duration) -> SResult<()> {
        self.poll_inner(wait, true)
    }

    /// `poll`, looking for Ctrl-C between reads or not: the app's line
    /// (`idle_serve`) runs on a thread of its own and must not touch Python.
    fn poll_inner(&mut self, wait: Duration, signals: bool) -> SResult<()> {
        if !self.connected() {
            return Ok(());
        }
        let deadline = Instant::now() + wait;
        let slice = wait.max(Duration::from_millis(1)).min(READ_SLICE);
        loop {
            let ws = self.conn.as_mut().expect("connected above");
            ws.get_ref().set_read_timeout(Some(slice)).ok();
            match ws.read() {
                Ok(Message::Text(t)) => {
                    if let Ok(m) = serde_json::from_str::<Value>(&t) {
                        self.stash(m);
                    }
                }
                Ok(Message::Close(_)) => {
                    self.drop_conn();
                    return Ok(());
                }
                Ok(_) => {}
                Err(tungstenite::Error::Io(e))
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut | io::ErrorKind::Interrupted
                    ) => {}
                Err(_) => {
                    self.drop_conn();
                    return Ok(());
                }
            }
            if signals {
                crate::browser::connector::check_py_signals()?;
            }
            if Instant::now() >= deadline {
                return Ok(());
            }
        }
    }

    /// A message that is not the answer being waited for: a notice is kept for the
    /// model, a request from the extension (string id) for the inbox, anything else
    /// (a keepalive, a late answer) is dropped.
    fn stash(&mut self, m: Value) {
        match m.get("type").and_then(Value::as_str) {
            Some("notice") => {
                if let Some(text) = m.get("text").and_then(Value::as_str) {
                    self.notice(text);
                }
            }
            Some("dialog") => {
                if let Some(tab) = m.get("tabId").and_then(Value::as_i64) {
                    match m.get("params") {
                        Some(p) if !p.is_null() => {
                            self.dialogs.insert(tab, p.clone());
                        }
                        _ => {
                            self.dialogs.remove(&tab);
                        }
                    }
                }
            }
            Some("reopened") => {
                let tab = |k: &str| m.get(k).and_then(Value::as_i64);
                if let (Some(from), Some(to)) = (tab("from"), tab("to")) {
                    self.reopened.insert(from, to);
                }
            }
            Some("keepalive") | None => {}
            Some("hello") if self.idle => {
                if let Ok(mut slot) = IDLE_EXT_INFO.lock() {
                    *slot = Some(m);
                }
            }
            // The side panel's Scan button (WinGentBridge/sidepanel.js): the extension's
            // own scan of a page, written under debug/iteration_N/ the way the hand test
            // writes it (bridge_test.rs save_next) and answered with where it went.
            // Whichever bridge it goes to does it: a run's, or the app's own.
            Some("save") if m.get("id").is_some_and(Value::is_string) => {
                let id = m["id"].clone();
                let outcome = crate::browser::bridge_test::save_next(&m)
                    .map(|(dir, n)| json!({ "dir": dir.display().to_string(), "iteration": n }));
                self.reply(&id, outcome);
            }
            // The side panel (WinGentBridge/sidepanel.js): `chat`, a task for the app
            // to run, `models`, its provider and model menus, `key`, an API key
            // for the app to save (Insert key) or delete (the bin), and `status` and
            // `stop`, its look at its task and its Stop. Only the app can answer
            // them, so only its line takes them (`idle_bridge_requests`); the
            // extension sends them to no other. A `chat` while the panel's own task
            // holds the run lock is turned away: one panel task at a time, on a lane
            // of its own beside the app's runs, which hold none. The rest go through
            // runs or no runs.
            Some("chat" | "models" | "key" | "status" | "stop") if m.get("id").is_some_and(Value::is_string) => {
                let chat = m.get("type").and_then(Value::as_str) == Some("chat");
                if self.idle && !(chat && run_on()) {
                    if let Ok(mut requests) = APP_REQUESTS.lock() {
                        requests.push_back(m);
                    }
                } else {
                    let id = m["id"].clone();
                    self.reply(&id, Err("a task is running now: try again when it ends".to_string()));
                }
            }
            Some(_) => {
                if m.get("id").is_some_and(Value::is_string) {
                    self.inbox.push_back(m);
                }
            }
        }
    }

    /// The popup open on that tab, if one is, reading first whatever the
    /// extension has already sent (without waiting for more).
    pub fn dialog(&mut self, tab: i64) -> Option<Value> {
        self.read_waiting();
        self.dialogs.get(&tab).cloned()
    }

    /// That tab's popup was answered (browser.rs answer_dialog).
    pub fn forget_dialog(&mut self, tab: i64) {
        self.dialogs.remove(&tab);
    }

    /// Which of `tabs` the extension closed and opened again because their page froze
    /// or crashed (tools.js toolsReopen), each with the tab now in its place (followed
    /// to the last, if that one was replaced too), reading first whatever the extension
    /// has already sent.
    pub fn reopened(&mut self, tabs: &[i64]) -> Vec<(i64, i64)> {
        self.read_waiting();
        if self.reopened.is_empty() {
            return Vec::new();
        }
        tabs.iter()
            .filter_map(|&tab| {
                let mut now = tab;
                for _ in 0..16 {
                    match self.reopened.get(&now) {
                        Some(next) => now = *next,
                        None => break,
                    }
                }
                (now != tab).then_some((tab, now))
            })
            .collect()
    }

    /// Read what is already on the wire, never waiting: a check between steps costs
    /// microseconds (Cdp::drain does the same for a debugging port).
    fn read_waiting(&mut self) {
        let Some(ws) = self.conn.as_mut() else { return };
        if ws.get_ref().set_nonblocking(true).is_err() {
            return;
        }
        let mut seen = Vec::new();
        let mut lost = false;
        loop {
            match ws.read() {
                Ok(Message::Text(t)) => {
                    if let Ok(m) = serde_json::from_str::<Value>(&t) {
                        seen.push(m);
                    }
                }
                Ok(Message::Close(_)) => {
                    lost = true;
                    break;
                }
                Ok(_) => {}
                Err(tungstenite::Error::Io(e)) if e.kind() == io::ErrorKind::WouldBlock => break,
                Err(_) => {
                    lost = true;
                    break;
                }
            }
        }
        if lost {
            self.drop_conn();
        } else if let Some(ws) = self.conn.as_mut() {
            ws.get_ref().set_nonblocking(false).ok();
        }
        for m in seen {
            self.stash(m);
        }
    }

    /// Queue something for the model, newest kept, never twice (browser.rs notice()).
    pub fn notice(&mut self, text: &str) {
        if self.notices.iter().any(|n| n == text) {
            return;
        }
        while self.notices.len() >= NOTICE_CAP {
            self.notices.pop_front();
        }
        self.notices.push_back(text.to_string());
    }

    pub fn take_notices(&mut self) -> Vec<String> {
        self.notices.drain(..).collect()
    }

    pub fn take_inbox(&mut self) -> Vec<Value> {
        self.inbox.drain(..).collect()
    }

    /// Back on config.json if it is not there: a new staged copy (stage_bridge::stage,
    /// the extension's files changed) starts with no config.json, and the app's line
    /// (`idle_serve`), on for the app's life, would be off the list for good. Not while
    /// the staged folder is gone: config_write would wait on it for good.
    fn list_again(&self) {
        if !self.staged.is_dir() {
            return;
        }
        let listed = fs::read(self.staged.join("config.json"))
            .ok()
            .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
            .and_then(|v| v.get("bridges").and_then(Value::as_array).cloned())
            .is_some_and(|list| list.iter().any(|e| e.get("port").and_then(Value::as_u64) == Some(self.port as u64)));
        if !listed {
            let entry = config_entry(self.port, &self.token, self.idle);
            let _ = config_write(&self.staged, self.port, |entries| entries.push(entry));
        }
    }

    /// Answer a request from the inbox. False when the extension is gone.
    pub fn reply(&mut self, id: &Value, outcome: Result<Value, String>) -> bool {
        let msg = match outcome {
            Ok(result) => json!({ "id": id, "result": result }),
            Err(error) => json!({ "id": id, "error": error }),
        };
        let sent = match self.conn.as_mut() {
            Some(ws) => ws.send(Message::Text(msg.to_string())).is_ok(),
            None => false,
        };
        if !sent {
            self.drop_conn();
        }
        sent
    }
}

// ---------------------------------------------------------------------------
// The run lock, and the app's own line.
// ---------------------------------------------------------------------------

/// Set in the environment of the side panel's task, which runs in a process of its
/// own (ui/service.py _ext_session_child): its bridge holds the run lock, the
/// panel's lane. No other run holds it, so a panel task starts beside any of them.
pub const PANEL_TASK: &str = "WINGENT_PANEL_TASK";

/// The file the side panel's task's bridge holds a shared lock on while it lives,
/// beside the staged copy (~/.WinGent/WinGentBridge.lock). How the app's line knows
/// that task is on (`run_on`), to take no second one meanwhile, from any process,
/// a crashed one included: the system drops its lock with it.
fn run_lock_file() -> io::Result<File> {
    let dest = stage_bridge::default_dest();
    let dir = dest.parent().map(Path::to_path_buf).unwrap_or_else(|| dest.clone());
    fs::create_dir_all(&dir)?;
    fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .open(dir.join("WinGentBridge.lock"))
}

/// Hold the run lock (the side panel's task's bridge), shared: Some for as long as
/// the file lives, None when it could not be taken (the app's line then cannot tell
/// it is on).
pub(crate) fn hold_run_lock() -> Option<File> {
    let file = run_lock_file().ok()?;
    for _ in 0..50 {
        match file.try_lock_shared() {
            Ok(()) => return Some(file),
            // The app's line's check (`run_on`) holds it exclusively for an instant.
            Err(std::fs::TryLockError::WouldBlock) => std::thread::sleep(Duration::from_millis(10)),
            Err(std::fs::TryLockError::Error(_)) => return None,
        }
    }
    None
}

/// Whether the side panel's task holds the lock: an exclusive try fails while any
/// shared hold lives. Also read by a run's scratchpad clean (main_driver
/// cleanup_scratchpad), which keeps that task's folder meanwhile.
pub(crate) fn run_on() -> bool {
    let Ok(file) = run_lock_file() else { return false };
    match file.try_lock() {
        Ok(()) => {
            let _ = file.unlock();
            false
        }
        Err(std::fs::TryLockError::WouldBlock) => true,
        Err(std::fs::TryLockError::Error(_)) => false,
    }
}

/// How often the app's line makes sure config.json still lists it (a new staged copy,
/// stage_bridge::stage, starts with none), and how long each of its reads waits.
const IDLE_CHECK: Duration = Duration::from_secs(2);
const IDLE_SLICE: Duration = Duration::from_millis(200);

/// The app's line's thread, with the flag that ends it (`idle_bridge_stop`).
static IDLE: Mutex<Option<(Arc<AtomicBool>, JoinHandle<()>)>> = Mutex::new(None);
/// Whether the extension is on the app's own line right now.
static IDLE_EXT_CONNECTED: AtomicBool = AtomicBool::new(false);
/// The app line's actual listening port (0 when no line is open).
static IDLE_PORT: AtomicU16 = AtomicU16::new(0);
/// The last hello sent by the connected extension on the app's line.
static IDLE_EXT_INFO: Mutex<Option<Value>> = Mutex::new(None);

/// Whether a browser with WinGentBridge is connected to the app's line.
#[pyfunction]
pub fn idle_bridge_connected() -> bool {
    IDLE_EXT_CONNECTED.load(Ordering::Relaxed)
}

/// Live details of the app's line: actual listening port and the hello the
/// connected extension sent (runtime id/version/user agent), never guesses.
#[pyfunction]
pub fn idle_bridge_info(py: Python<'_>) -> PyResult<Py<PyAny>> {
    let extension = IDLE_EXT_INFO.lock().ok().and_then(|slot| slot.clone());
    let info = json!({
        "connected": IDLE_EXT_CONNECTED.load(Ordering::Relaxed),
        "port": IDLE_PORT.load(Ordering::Relaxed),
        "extension": extension,
    });
    Ok(pythonize::pythonize(py, &info)?.unbind())
}

/// The side panel's requests the app's line took, for the app to answer
/// (`idle_bridge_requests`), and the app's answers (`idle_bridge_answer`),
/// which the app's line sends on its next pass.
static APP_REQUESTS: Mutex<VecDeque<Value>> = Mutex::new(VecDeque::new());
static APP_ANSWERS: Mutex<VecDeque<(Value, Result<Value, String>)>> = Mutex::new(VecDeque::new());

/// Send the app's answers to the side panel's requests on the app's line.
fn send_answers(b: &mut Bridge) {
    let answers: Vec<_> = APP_ANSWERS.lock().map(|mut q| q.drain(..).collect()).unwrap_or_default();
    for (id, outcome) in answers {
        b.reply(&id, outcome);
    }
}

/// Sleep `wait`, in slices, unless stopped.
fn nap(stop: &AtomicBool, wait: Duration) {
    let deadline = Instant::now() + wait;
    while !stop.load(Ordering::Relaxed) && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Who has the app's line (`take_app_line`).
enum AppLine {
    /// This process: the lock is held for as long as this lives (held, never read).
    Ours(#[allow(dead_code)] File),
    /// Another process.
    Other,
    /// No lock could be had at all (the folder cannot be written): the line opens
    /// as it did before there was one.
    NoLock,
}

/// Take the app's line, one process's at a time (~/.WinGent/WinGentBridge.app.lock):
/// the desktop app's or the AI Browser's (WinGent/ai_browser), which run apart. The
/// side panel talks to the first app's line open, and each process knows only its
/// own tasks, so two lines would answer one panel by turns.
fn take_app_line() -> AppLine {
    let dest = stage_bridge::default_dest();
    let dir = dest.parent().map(Path::to_path_buf).unwrap_or_else(|| dest.clone());
    let file = fs::create_dir_all(&dir).and_then(|_| {
        fs::OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(dir.join("WinGentBridge.app.lock"))
    });
    let Ok(file) = file else { return AppLine::NoLock };
    match file.try_lock() {
        Ok(()) => AppLine::Ours(file),
        Err(std::fs::TryLockError::WouldBlock) => AppLine::Other,
        Err(std::fs::TryLockError::Error(_)) => AppLine::NoLock,
    }
}

/// The app's own line to the extension, for as long as the app is open, runs or no
/// runs: a bridge that asks the browser nothing and answers what the extension sends
/// by itself (`stash`: the side panel's requests, its Scan button's save). Opened again
/// when it could not open, and listed again when config.json lost it. Opened only
/// once this process has the app's line (`take_app_line`): while another has it, this
/// one waits, and takes it over when that one closes. Never touches Python: the app
/// may be on its way out.
fn idle_serve(src: PathBuf, dest: PathBuf, stop: Arc<AtomicBool>) {
    IDLE_EXT_CONNECTED.store(false, Ordering::Relaxed);
    IDLE_PORT.store(0, Ordering::Relaxed);
    if let Ok(mut slot) = IDLE_EXT_INFO.lock() {
        *slot = None;
    }
    // Before the bridge, so it goes after it: the line is off config.json before
    // another process can take it.
    let mut owner: Option<AppLine> = None;
    let mut bridge: Option<Bridge> = None;
    let mut checked = Instant::now();
    let mut failed = false;
    let mut waited = false;
    while !stop.load(Ordering::Relaxed) {
        if owner.is_none() {
            match take_app_line() {
                AppLine::Other => {
                    if !waited {
                        println!(
                            "Another WinGent has the extension's chat line (the app or AI Browser): \
                             this one takes it when that one closes."
                        );
                        waited = true;
                    }
                    nap(&stop, Duration::from_secs(2));
                    continue;
                }
                line => owner = Some(line),
            }
        }
        let b = match bridge.as_mut() {
            Some(b) => b,
            None => match Bridge::open_with(&src, &dest, false) {
                Ok(b) => {
                    failed = false;
                    checked = Instant::now();
                    bridge.insert(b)
                }
                Err(e) => {
                    if !failed {
                        println!("The app's line to WinGentBridge could not open: {e}");
                        failed = true;
                    }
                    nap(&stop, Duration::from_secs(2));
                    continue;
                }
            },
        };
        if checked.elapsed() >= IDLE_CHECK {
            checked = Instant::now();
            b.list_again();
        }
        if b.connected() {
            let _ = b.poll_inner(IDLE_SLICE, false);
        } else {
            nap(&stop, IDLE_SLICE);
        }
        send_answers(b);
    }
    IDLE_EXT_CONNECTED.store(false, Ordering::Relaxed);
    IDLE_PORT.store(0, Ordering::Relaxed);
    if let Ok(mut slot) = IDLE_EXT_INFO.lock() {
        *slot = None;
    }
}

/// Keep the app's own line to the extension open (`idle_serve`), from the desktop
/// app's process (ui/service.py). A second call while one is on does nothing.
#[pyfunction]
#[pyo3(signature = (src=None))]
pub fn idle_bridge_start(py: Python<'_>, src: Option<String>) -> PyResult<()> {
    let src = match src {
        Some(s) => PathBuf::from(s),
        None => stage_bridge::default_src(py)?,
    };
    let dest = stage_bridge::default_dest();
    let mut slot = IDLE
        .lock()
        .map_err(|_| crate::browser::ScannerError::new_err("idle bridge state poisoned by an earlier panic"))?;
    if slot.is_some() {
        return Ok(());
    }
    let stop = Arc::new(AtomicBool::new(false));
    let flag = Arc::clone(&stop);
    let thread = std::thread::Builder::new()
        .name("WinGent idle bridge".into())
        .spawn(move || idle_serve(src, dest, flag))?;
    *slot = Some((stop, thread));
    Ok(())
}

/// End the app's line: its bridge is dropped (off config.json, its line closed)
/// and the thread joined. Nothing to do when none is on.
#[pyfunction]
pub fn idle_bridge_stop(py: Python<'_>) -> PyResult<()> {
    let taken = IDLE
        .lock()
        .map_err(|_| crate::browser::ScannerError::new_err("idle bridge state poisoned by an earlier panic"))?
        .take();
    if let Some((stop, thread)) = taken {
        stop.store(true, Ordering::Relaxed);
        py.detach(move || {
            let _ = thread.join();
        });
    }
    IDLE_EXT_CONNECTED.store(false, Ordering::Relaxed);
    IDLE_PORT.store(0, Ordering::Relaxed);
    if let Ok(mut slot) = IDLE_EXT_INFO.lock() {
        *slot = None;
    }
    Ok(())
}

/// The side panel's requests the app's line took since the last call, for the
/// app to answer (ui/service.py _serve_extension_chats): {"id", "type": "chat",
/// "text", "provider"?, "model"?, "speed"?, "session_id"?}, {"id", "type": "models"}, {"id", "type":
/// "key", "provider", "key", "delete"?}, and {"id", "type": "status" | "stop",
/// "session_id"?}. Empty when there are none.
#[pyfunction]
pub fn idle_bridge_requests(py: Python<'_>) -> PyResult<Py<PyAny>> {
    let requests: Vec<Value> = APP_REQUESTS.lock().map(|mut q| q.drain(..).collect()).unwrap_or_default();
    Ok(pythonize::pythonize(py, &requests)?.unbind())
}

/// The app's answer to a request (`id` as idle_bridge_requests gave it):
/// `result`, or `error` when it could not do it. The app's line sends it.
#[pyfunction]
#[pyo3(signature = (id, result=None, error=None))]
pub fn idle_bridge_answer(
    id: Bound<'_, PyAny>,
    result: Option<Bound<'_, PyAny>>,
    error: Option<String>,
) -> PyResult<()> {
    let id: Value = pythonize::depythonize(&id)?;
    let outcome = match error {
        Some(e) => Err(e),
        None => Ok(match result {
            Some(r) => pythonize::depythonize(&r)?,
            None => Value::Null,
        }),
    };
    if let Ok(mut answers) = APP_ANSWERS.lock() {
        answers.push_back((id, outcome));
    }
    Ok(())
}

fn lock(b: &Arc<Mutex<Bridge>>) -> SResult<std::sync::MutexGuard<'_, Bridge>> {
    b.lock()
        .map_err(|_| ScanErr::s("bridge state poisoned by an earlier panic"))
}

/// `agent_native.Bridge`: the server side of extension mode, for Python. Staging the
/// extension and opening the port happen on construction; `launch_chrome` starts a
/// Chrome that loads it; `wait_connected` waits for the extension to dial in;
/// `BrowserScanner.over_bridge(bridge)` then drives that Chrome through it.
#[pyclass(name = "Bridge")]
pub struct PyBridge {
    pub inner: Arc<Mutex<Bridge>>,
}

#[pymethods]
impl PyBridge {
    #[new]
    #[pyo3(signature = (dest=None, src=None))]
    fn new(py: Python<'_>, dest: Option<String>, src: Option<String>) -> PyResult<Self> {
        let src = match src {
            Some(s) => PathBuf::from(s),
            None => stage_bridge::default_src(py)?,
        };
        let dest = dest.map(PathBuf::from).unwrap_or_else(stage_bridge::default_dest);
        let bridge = Bridge::open(&src, &dest).map_err(|e| {
            crate::browser::ScannerError::new_err(format!("could not open the bridge to WinGentBridge: {e}"))
        })?;
        Ok(PyBridge { inner: Arc::new(Mutex::new(bridge)) })
    }

    #[getter]
    fn port(&self) -> PyResult<u16> {
        Ok(lock(&self.inner)?.port())
    }

    #[getter]
    fn token(&self) -> PyResult<String> {
        Ok(lock(&self.inner)?.token().to_string())
    }

    #[getter]
    fn staged(&self) -> PyResult<String> {
        Ok(lock(&self.inner)?.staged().display().to_string())
    }

    #[getter]
    fn extension_id(&self) -> PyResult<String> {
        Ok(lock(&self.inner)?.extension_id().to_string())
    }

    /// Start Chrome with the staged extension: on `profile` (a user data folder of its
    /// own) when given, else on the user's own profile. `chrome_args` adds switches.
    #[pyo3(signature = (profile=None, chrome_args=None, restore=false))]
    fn launch_chrome(
        &self,
        py: Python<'_>,
        profile: Option<String>,
        chrome_args: Option<Vec<String>>,
        restore: bool,
    ) -> PyResult<()> {
        let dir = profile.map(PathBuf::from);
        let extra = chrome_args.unwrap_or_default();
        // Kept so that a Chrome that goes away mid-run is started again the same way.
        let staged = {
            let mut b = lock(&self.inner)?;
            b.note_launch(dir.clone(), restore, extra.clone());
            b.staged().to_path_buf()
        };
        py.detach(|| launch_chrome(&staged, dir.as_deref(), restore, &extra))?;
        Ok(())
    }

    /// Extension mode's browser on the line (Bridge::take_chrome): the person's own
    /// Chrome, or the user data folder named.
    #[pyo3(signature = (profile=None))]
    fn take_chrome(&self, py: Python<'_>, profile: Option<String>) -> PyResult<()> {
        let inner = self.inner.clone();
        let dir = profile.map(PathBuf::from);
        // The dedicated WinGent profile is the fallback when the person's Chrome
        // cannot attach through a persistent WinGentBridge install.
        let fallback = if dir.is_none() {
            crate::browser::browser_profile_dir(py, Some("wingent-edge")).ok()
        } else {
            None
        };
        py.detach(move || lock(&inner)?.take_chrome(dir, fallback)).map_err(PyErr::from)
    }

    /// Whether the extension is on the line.
    fn connected(&self) -> PyResult<bool> {
        Ok(lock(&self.inner)?.connected())
    }

    /// Wait up to `timeout` seconds for the extension to dial in.
    #[pyo3(signature = (timeout=30.0))]
    fn wait_connected(&self, py: Python<'_>, timeout: f64) -> PyResult<bool> {
        let inner = self.inner.clone();
        py.detach(move || lock(&inner)?.wait_connected(Duration::from_secs_f64(timeout.max(0.0))))
            .map_err(PyErr::from)
    }

    /// One request to the extension by hand: `{"type": ..., ...}` in, its result out.
    #[pyo3(signature = (payload, timeout=10.0))]
    fn request<'py>(
        &self,
        py: Python<'py>,
        payload: Bound<'py, PyAny>,
        timeout: f64,
    ) -> PyResult<Bound<'py, PyAny>> {
        let value: Value = pythonize::depythonize(&payload)?;
        let inner = self.inner.clone();
        let result = py
            .detach(move || lock(&inner)?.request(value, Duration::from_secs_f64(timeout.max(0.001))))
            .map_err(PyErr::from)?;
        pythonize::pythonize(py, &result).map_err(Into::into)
    }

    /// What the extension reported on its own since the last call.
    fn notices(&self) -> PyResult<Vec<String>> {
        Ok(lock(&self.inner)?.take_notices())
    }
}
