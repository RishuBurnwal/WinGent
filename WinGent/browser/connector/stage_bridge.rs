//! The one WinGentBridge extension folder (project-root `extension/` in a
//! checkout, `~/.WinGent/extension` when compiled).
//!
//! The source files live in that folder: manifest.template.json, background.js,
//! element.js, tools.js, sidepanel.*, the glow overlay (glow.js / glow.css.js)
//! and the cover page (agents.*, simulation_background.mp4). There is no second
//! copy under connector/.
//!
//! Chrome keeps its own copy of an extension's background code inside the
//! profile. For an extension loaded with --disable-extensions-except it never
//! reads the files again on a later launch: not when they change, and not when
//! only the manifest version changes. It installs new background code only when
//! the version AND the background file's name both change. So staging works in
//! place: the canonical background.js stays, a generated background.<hash>.js
//! copy is written beside it, manifest.json is generated from
//! manifest.template.json with a fresh UTC version and points at that copy, and
//! .fingerprint records the canonical source fingerprint. The generated files
//! are ignored by git. Rebuilt only when the source files change.
//!
//! Whoever launches Chrome writes config.json (port, token) into the extension
//! folder after staging (bridge.rs), so it never lands in the package.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

use chrono::{Datelike, Timelike, Utc};
use pyo3::prelude::*;
use ring::digest::{digest, Context, SHA256};

/// The extension folder Chrome loads unpacked.
pub fn default_dest() -> PathBuf {
    // Tests stage a copy of their own: every Chrome that loads the shared copy dials
    // every bridge listed in its config, the person's Chrome included.
    if let Some(dir) = std::env::var_os("WINGENT_BRIDGE_DEST") {
        let text = dir.to_string_lossy();
        if !text.trim().is_empty() {
            return PathBuf::from(text.trim());
        }
    }
    let home = match std::env::var_os("HOME").filter(|h| !h.is_empty()) {
        Some(h) => PathBuf::from(h),
        None => PathBuf::from(std::env::var_os("USERPROFILE").unwrap_or_default()),
    };
    home.join(".WinGent").join("extension")
}

/// The single extension source folder: `<repo>/extension` in a checkout,
/// beside the package (`WinGent/extension`) as a fallback for packaged builds.
pub fn default_src(py: Python<'_>) -> PyResult<PathBuf> {
    let connector = crate::browser::connector_dir(py)?;
    let repo = connector
        .parent()
        .and_then(|p| p.parent())
        .and_then(|p| p.parent())
        .ok_or_else(|| crate::browser::ScannerError::new_err("extension folder has no repo parent"))?;
    let root = repo.join("extension");
    if root.is_dir() {
        return Ok(root);
    }
    let package = connector.parent().and_then(|p| p.parent()).ok_or_else(|| {
        crate::browser::ScannerError::new_err("extension folder has no package parent")
    })?;
    Ok(package.join("extension"))
}

/// The extension's canonical source files as sorted relative paths with '/'
/// separators. Generated runtime files (config.json, manifest.json when a
/// manifest.template.json exists, hashed background.*.js, dotfiles) are skipped.
fn files(src: &Path) -> io::Result<Vec<String>> {
    fn walk(dir: &Path, prefix: &str, template: bool, out: &mut Vec<String>) -> io::Result<()> {
        for entry in fs::read_dir(dir)? {
            let entry = entry?;
            let name = entry.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') {
                continue;
            }
            let rel = format!("{prefix}{name}");
            if entry.file_type()?.is_dir() {
                walk(&entry.path(), &format!("{rel}/"), template, out)?;
                continue;
            }
            if matches!(rel.as_str(), "config.json" | "config.lock" | "config.json.tmp") {
                continue;
            }
            if template && rel == "manifest.json" {
                continue;
            }
            if rel != "background.js"
                && rel.starts_with("background.")
                && rel.ends_with(".js")
                && !rel.contains('/')
            {
                continue;
            }
            out.push(rel);
        }
        Ok(())
    }
    let mut out = Vec::new();
    walk(src, "", src.join("manifest.template.json").is_file(), &mut out)?;
    out.sort();
    Ok(out)
}

/// SHA-256 over every canonical file's relative path and bytes, as hex.
pub fn fingerprint(src: &Path) -> io::Result<String> {
    let mut ctx = Context::new(&SHA256);
    for rel in files(src)? {
        ctx.update(rel.as_bytes());
        ctx.update(b"\0");
        ctx.update(&fs::read(src.join(&rel))?);
        ctx.update(b"\0");
    }
    Ok(hex(ctx.finish().as_ref()))
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn write_manifest(dest: &Path, manifest: &mut serde_json::Value, fp: &str, stamped: &str) -> io::Result<()> {
    let now = Utc::now();
    manifest["version_name"] = manifest["version"].clone();
    manifest["version"] = format!(
        "{}.{}.{}.{}",
        now.year(),
        now.month() * 100 + now.day(),
        now.hour() * 100 + now.minute(),
        now.second() * 1000 + now.timestamp_subsec_millis()
    )
    .into();
    manifest["background"]["service_worker"] = stamped.into();
    let text = serde_json::to_string_pretty(&manifest).map_err(io::Error::other)?;
    fs::write(dest.join("manifest.json"), text + "\n")?;
    fs::write(dest.join(".fingerprint"), fp)?;
    Ok(())
}

fn stamped_worker(worker: &str, fp: &str) -> String {
    let stem = Path::new(worker).file_stem().unwrap_or_default().to_string_lossy().into_owned();
    match worker.rsplit_once('/') {
        Some((dir, _)) => format!("{dir}/{stem}.{}.js", &fp[..12]),
        None => format!("{stem}.{}.js", &fp[..12]),
    }
}

/// Make `dest` hold the current extension from `src` and return it. When
/// `src` and `dest` are the same folder (the checkout's single `extension/`),
/// only the generated files (manifest.json, hashed background, .fingerprint)
/// are rewritten in place. A separate destination is built aside and swapped.
pub fn stage(src: &Path, dest: &Path) -> io::Result<PathBuf> {
    let fp = fingerprint(src)?;
    let template_path = if src.join("manifest.template.json").is_file() {
        src.join("manifest.template.json")
    } else {
        src.join("manifest.json")
    };
    let mut manifest: serde_json::Value =
        serde_json::from_slice(&fs::read(&template_path)?).map_err(io::Error::other)?;
    let worker = manifest["background"]["service_worker"]
        .as_str()
        .ok_or_else(|| io::Error::other("manifest.json has no background.service_worker"))?
        .to_string();
    let stamped = stamped_worker(&worker, &fp);

    let same_folder = {
        let a = fs::canonicalize(src).unwrap_or_else(|_| src.to_path_buf());
        let b = fs::canonicalize(dest).unwrap_or_else(|_| dest.to_path_buf());
        a == b
    };
    if same_folder {
        if fs::read_to_string(dest.join(".fingerprint")).is_ok_and(|s| s == fp)
            && dest.join("manifest.json").is_file()
            && dest.join(&stamped).is_file()
        {
            return Ok(dest.to_path_buf());
        }
        if let Ok(entries) = fs::read_dir(dest) {
            for entry in entries.flatten() {
                let name = entry.file_name().to_string_lossy().into_owned();
                if name != "background.js" && name.starts_with("background.") && name.ends_with(".js") {
                    let _ = fs::remove_file(entry.path());
                }
            }
        }
        let src_worker = src.join(&worker);
        let dst_worker = dest.join(&stamped);
        if src_worker != dst_worker {
            if let Some(parent) = dst_worker.parent() {
                fs::create_dir_all(parent)?;
            }
            fs::copy(&src_worker, &dst_worker)?;
        }
        write_manifest(dest, &mut manifest, &fp, &stamped)?;
        return Ok(dest.to_path_buf());
    }

    if fs::read_to_string(dest.join(".fingerprint")).is_ok_and(|s| s == fp) {
        return Ok(dest.to_path_buf());
    }
    let parent = dest.parent().ok_or_else(|| io::Error::other("staging folder has no parent"))?;
    let name = dest.file_name().unwrap_or_default().to_string_lossy();
    fs::create_dir_all(parent)?;
    let pid = std::process::id();
    let tmp = parent.join(format!(".{name}.{pid}.tmp"));
    let _ = fs::remove_dir_all(&tmp);
    for rel in files(src)? {
        let to = tmp.join(&rel);
        fs::create_dir_all(to.parent().unwrap_or(&tmp))?;
        fs::copy(src.join(&rel), to)?;
    }
    let tmp_worker = tmp.join(&worker);
    let tmp_stamped = tmp.join(&stamped);
    if tmp_worker != tmp_stamped {
        if let Some(dir) = tmp_stamped.parent() {
            fs::create_dir_all(dir)?;
        }
        fs::rename(&tmp_worker, &tmp_stamped)?;
    }
    write_manifest(&tmp, &mut manifest, &fp, &stamped)?;

    let old = parent.join(format!(".{name}.{pid}.old"));
    if dest.exists() {
        fs::rename(dest, &old)?;
    }
    fs::rename(&tmp, dest)?;
    let _ = fs::remove_dir_all(&old);
    Ok(dest.to_path_buf())
}

/// Chrome's id for an unpacked extension: the first 32 hex digits of
/// sha256(absolute path), written with the letters a-p.
pub fn extension_id(path: &Path) -> String {
    let d = digest(&SHA256, &id_path_bytes(path));
    d.as_ref()[..16]
        .iter()
        .flat_map(|b| [b >> 4, b & 0x0f])
        .map(|n| (b'a' + n) as char)
        .collect()
}

/// The path bytes Chrome hashes for the id. macOS and Linux: the real path
/// (Chrome's MakeAbsoluteFilePath resolves links) as UTF-8.
#[cfg(not(windows))]
fn id_path_bytes(path: &Path) -> Vec<u8> {
    let abs = fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    abs.to_string_lossy().as_bytes().to_vec()
}

/// Windows: the path made absolute the way Chrome makes it (_wfullpath: no
/// link resolution and no \\?\ prefix, which fs::canonicalize would add), its
/// drive letter upper-cased, hashed as UTF-16LE (crx_file::id_util). Checked
/// on Chrome 154 against the id Chrome recorded for the staged copy.
#[cfg(windows)]
fn id_path_bytes(path: &Path) -> Vec<u8> {
    use std::os::windows::ffi::OsStrExt;
    let abs = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
    let mut wide: Vec<u16> = abs.as_os_str().encode_wide().collect();
    if let [drive, colon, ..] = wide.as_mut_slice() {
        if *colon == u16::from(b':') && (u16::from(b'a')..=u16::from(b'z')).contains(drive) {
            *drive -= 32;
        }
    }
    wide.iter().flat_map(|u| u.to_le_bytes()).collect()
}

/// Stage WinGentBridge into `dest` (default ~/.WinGent/extension) and return
/// (staged folder, extension id). `src` defaults to the package's single
/// `extension` folder; tests pass their own.
#[pyfunction]
#[pyo3(signature = (dest=None, src=None))]
pub fn stage_bridge(py: Python<'_>, dest: Option<String>, src: Option<String>) -> PyResult<(String, String)> {
    let src = match src {
        Some(s) => PathBuf::from(s),
        None => default_src(py)?,
    };
    let dest = dest.map(PathBuf::from).unwrap_or_else(default_dest);
    let staged = stage(&src, &dest).map_err(|e| {
        crate::browser::ScannerError::new_err(format!("could not stage WinGentBridge into {}: {e}", dest.display()))
    })?;
    Ok((staged.display().to_string(), extension_id(&staged)))
}
