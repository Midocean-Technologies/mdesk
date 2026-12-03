//! Linux desktop services over the D-Bus session bus, used mainly on Wayland where X11 calls
//! don't work:
//!
//! * idle time: GNOME `org.gnome.Mutter.IdleMonitor`, else `org.freedesktop.ScreenSaver` (KDE);
//! * the window in front: the mDesk GNOME Shell extension (`packaging/linux/gnome-extension/`),
//!   which exports exactly one method returning the focused window's WM_CLASS, title and pid;
//! * lock state: `org.gnome.ScreenSaver` / `org.freedesktop.ScreenSaver` `GetActive`;
//! * screenshots: the xdg-desktop-portal Screenshot portal, non-interactive. The portal saves a
//!   PNG (GNOME: in ~/Pictures/Screenshots); we read it and delete it straight away.
//!
//! Every call is blocking (`pollster`); callers run off the UI thread.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU8, Ordering};
use std::sync::{mpsc, Mutex};
use std::time::{Duration, Instant, SystemTime};

use ashpd::desktop::screenshot::Screenshot;
use ashpd::desktop::ResponseError;
use ashpd::zbus::Connection;

use super::file_uri_to_path;

pub const EXTENSION_UUID: &str = "mdesk-helper@mdesk.app";
pub const HELPER_BUS: &str = "app.mdesk.Helper";
pub const HELPER_PATH: &str = "/app/mdesk/Helper";
pub const HELPER_IFACE: &str = "app.mdesk.Helper";
/// App id registered with the portal so the desktop can remember the screenshot permission.
pub const APP_ID: &str = "app.mdesk.agent";

const PORTAL_RECHECK: Duration = Duration::from_secs(60);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum PortalState {
    /// Not tried yet (or re-asked): assume it works.
    Unknown = 0,
    /// The last screenshot worked.
    Ready = 1,
    /// The employee (or the desktop's permission store) refused.
    Refused = 2,
    /// No screenshot portal on this desktop.
    Missing = 3,
}

impl PortalState {
    fn from_u8(v: u8) -> Self {
        match v {
            1 => Self::Ready,
            2 => Self::Refused,
            3 => Self::Missing,
            _ => Self::Unknown,
        }
    }

    /// What `permissions.screen_recording` reports.
    pub fn allows_screenshots(self) -> bool {
        matches!(self, Self::Unknown | Self::Ready)
    }
}

/// How a portal screenshot failed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CaptureError {
    Refused,
    NoPortal,
    Failed(String),
}

impl std::fmt::Display for CaptureError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            CaptureError::Refused => {
                f.write_str("the screenshot portal refused (permission not granted)")
            }
            CaptureError::NoPortal => f.write_str("no screenshot portal on this desktop"),
            CaptureError::Failed(e) => write!(f, "screenshot portal failed: {e}"),
        }
    }
}

#[derive(Default)]
pub struct DesktopBus {
    bus: Mutex<Option<Connection>>,
    portal: AtomicU8,
    portal_checked: Mutex<Option<Instant>>,
    enable_tried: AtomicBool,
    /// 0 unknown, 1 Mutter, 2 freedesktop ScreenSaver.
    idle_backend: AtomicU8,
}

fn block_on<F: std::future::Future>(f: F) -> F::Output {
    pollster::block_on(f)
}

pub fn is_gnome() -> bool {
    std::env::var("XDG_CURRENT_DESKTOP")
        .map(|v| v.split(':').any(|d| d.eq_ignore_ascii_case("GNOME")))
        .unwrap_or(false)
}

/// Where GNOME Shell looks for the extension (system-wide first, then the user's).
pub fn extension_dirs() -> Vec<PathBuf> {
    let mut dirs = vec![];
    let data =
        std::env::var("XDG_DATA_DIRS").unwrap_or_else(|_| "/usr/local/share:/usr/share".into());
    for d in data.split(':').filter(|d| !d.is_empty()) {
        dirs.push(
            Path::new(d)
                .join("gnome-shell/extensions")
                .join(EXTENSION_UUID),
        );
    }
    if let Some(home) = std::env::var_os("HOME") {
        dirs.push(
            Path::new(&home)
                .join(".local/share/gnome-shell/extensions")
                .join(EXTENSION_UUID),
        );
    }
    dirs
}

pub fn extension_installed() -> bool {
    extension_dirs()
        .iter()
        .any(|d| d.join("metadata.json").is_file())
}

/// The portal's file is only deleted when it really looks like the screenshot we just asked
/// for: a recent regular image file. Never delete anything else.
pub fn is_fresh_screenshot_file(path: &Path, now: SystemTime) -> bool {
    let ext_ok = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| matches!(e.to_ascii_lowercase().as_str(), "png" | "jpg" | "jpeg"))
        .unwrap_or(false);
    let Ok(meta) = std::fs::symlink_metadata(path) else {
        return false;
    };
    let recent = meta
        .modified()
        .ok()
        .and_then(|m| now.duration_since(m).ok().or(Some(Duration::ZERO)))
        .map(|age| age < Duration::from_secs(120))
        .unwrap_or(false);
    ext_ok && meta.file_type().is_file() && recent
}

/// Deletes the portal's screenshot file when dropped (also on decode errors).
struct DeleteOnDrop(PathBuf);

impl Drop for DeleteOnDrop {
    fn drop(&mut self) {
        if is_fresh_screenshot_file(&self.0, SystemTime::now()) {
            if let Err(e) = std::fs::remove_file(&self.0) {
                eprintln!("[mdesk] could not delete the portal screenshot file: {e}");
            }
        }
    }
}

impl DesktopBus {
    fn bus(&self) -> Option<Connection> {
        let mut guard = self.bus.lock().ok()?;
        if guard.is_none() {
            *guard = block_on(Connection::session()).ok();
        }
        guard.clone()
    }

    fn drop_bus(&self) {
        if let Ok(mut g) = self.bus.lock() {
            *g = None;
        }
    }

    /// Milliseconds since the last input: GNOME Mutter, else the freedesktop ScreenSaver
    /// (KDE answers in milliseconds). The backend that worked is tried first next time.
    pub fn idle_ms(&self) -> Option<u64> {
        let bus = self.bus()?;
        let mutter = || -> Option<u64> {
            let msg = block_on(bus.call_method(
                Some("org.gnome.Mutter.IdleMonitor"),
                "/org/gnome/Mutter/IdleMonitor/Core",
                Some("org.gnome.Mutter.IdleMonitor"),
                "GetIdletime",
                &(),
            ))
            .ok()?;
            msg.body().deserialize::<u64>().ok()
        };
        let freedesktop = || -> Option<u64> {
            for path in ["/org/freedesktop/ScreenSaver", "/ScreenSaver"] {
                let Ok(msg) = block_on(bus.call_method(
                    Some("org.freedesktop.ScreenSaver"),
                    path,
                    Some("org.freedesktop.ScreenSaver"),
                    "GetSessionIdleTime",
                    &(),
                )) else {
                    continue;
                };
                if let Ok(ms) = msg.body().deserialize::<u32>() {
                    return Some(u64::from(ms));
                }
            }
            None
        };
        let order: [u8; 2] = if self.idle_backend.load(Ordering::Relaxed) == 2 {
            [2, 1]
        } else {
            [1, 2]
        };
        for backend in order {
            let v = if backend == 1 {
                mutter()
            } else {
                freedesktop()
            };
            if v.is_some() {
                self.idle_backend.store(backend, Ordering::Relaxed);
                return v;
            }
        }
        None
    }

    /// (wm_class, title, pid) of the focused window from the mDesk GNOME Shell extension.
    /// `Err` when the extension doesn't answer (not installed, disabled, not GNOME).
    pub fn focused_window(&self) -> Result<Option<(String, String, u32)>, ()> {
        let bus = self.bus().ok_or(())?;
        match block_on(bus.call_method(
            Some(HELPER_BUS),
            HELPER_PATH,
            Some(HELPER_IFACE),
            "FocusedWindow",
            &(),
        )) {
            Ok(msg) => {
                let (class, title, pid): (String, String, u32) =
                    msg.body().deserialize().map_err(|_| ())?;
                Ok((!class.is_empty() || !title.is_empty()).then_some((class, title, pid)))
            }
            Err(e) => {
                if matches!(e, ashpd::zbus::Error::InputOutput(_)) {
                    self.drop_bus();
                }
                self.maybe_enable_extension();
                Err(())
            }
        }
    }

    /// Installed but not enabled (e.g. the package was installed while the user was logged in):
    /// enable it once for this user. GNOME on Wayland loads it at the next login.
    fn maybe_enable_extension(&self) {
        if self.enable_tried.swap(true, Ordering::SeqCst) || !is_gnome() || !extension_installed() {
            return;
        }
        let res = Command::new("gnome-extensions")
            .args(["enable", EXTENSION_UUID])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
        eprintln!("[mdesk] gnome-extensions enable {EXTENSION_UUID}: {res:?}");
    }

    /// Locked screen (GNOME shield / KDE locker).
    pub fn locked(&self) -> Option<bool> {
        let bus = self.bus()?;
        for (dest, path) in [
            ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver"),
            (
                "org.freedesktop.ScreenSaver",
                "/org/freedesktop/ScreenSaver",
            ),
        ] {
            let Ok(msg) = block_on(bus.call_method(Some(dest), path, Some(dest), "GetActive", &()))
            else {
                continue;
            };
            if let Ok(active) = msg.body().deserialize::<bool>() {
                return Some(active);
            }
        }
        None
    }

    pub fn portal_state(&self) -> PortalState {
        PortalState::from_u8(self.portal.load(Ordering::Relaxed))
    }

    fn set_portal(&self, s: PortalState) {
        self.portal.store(s as u8, Ordering::Relaxed);
    }

    /// Is there a screenshot portal we haven't been refused by? Checks for the portal at most
    /// once a minute (it may start after the agent at login).
    pub fn screenshots_possible(&self) -> bool {
        match self.portal_state() {
            PortalState::Ready => true,
            PortalState::Refused => false,
            PortalState::Unknown | PortalState::Missing => {
                let due = self
                    .portal_checked
                    .lock()
                    .map(|mut last| {
                        let due = last.is_none_or(|t| t.elapsed() >= PORTAL_RECHECK);
                        if due {
                            *last = Some(Instant::now());
                        }
                        due
                    })
                    .unwrap_or(true);
                if due {
                    let present = self
                        .bus()
                        .map(|b| {
                            block_on(b.call_method(
                                Some("org.freedesktop.portal.Desktop"),
                                "/org/freedesktop/portal/desktop",
                                Some("org.freedesktop.DBus.Properties"),
                                "Get",
                                &("org.freedesktop.portal.Screenshot", "version"),
                            ))
                            .is_ok()
                        })
                        .unwrap_or(false);
                    self.set_portal(if present {
                        PortalState::Unknown
                    } else {
                        PortalState::Missing
                    });
                }
                self.portal_state() == PortalState::Unknown
            }
        }
    }

    /// Ask again after a refusal (the employee clicked *Allow screenshots*).
    pub fn reset_refusal(&self) {
        if self.portal_state() == PortalState::Refused {
            self.set_portal(PortalState::Unknown);
        }
        if let Ok(mut last) = self.portal_checked.lock() {
            *last = None;
        }
    }

    /// One full-desktop screenshot through the portal, non-interactive. The request runs on its
    /// own thread: if the desktop's permission dialog stays open we give up after
    /// `PORTAL_TIMEOUT`, and that thread still reads and deletes the file if an answer comes
    /// later. Only one request is in flight at a time.
    pub fn capture(&self) -> Result<image::RgbaImage, CaptureError> {
        if PORTAL_IN_FLIGHT.swap(true, Ordering::SeqCst) {
            return Err(CaptureError::Failed(
                "a screenshot request is still waiting for an answer".into(),
            ));
        }
        let (tx, rx) = mpsc::channel();
        std::thread::spawn(move || {
            let r = portal_screenshot();
            PORTAL_IN_FLIGHT.store(false, Ordering::SeqCst);
            let _ = tx.send(r);
        });
        let outcome = rx.recv_timeout(PORTAL_TIMEOUT).map_err(|_| {
            CaptureError::Failed(
                "no answer from the screenshot portal (permission dialog still open?)".into(),
            )
        })?;
        match &outcome {
            Ok(_) => self.set_portal(PortalState::Ready),
            Err(CaptureError::Refused) => self.set_portal(PortalState::Refused),
            Err(CaptureError::NoPortal) => self.set_portal(PortalState::Missing),
            Err(CaptureError::Failed(_)) => {}
        }
        outcome
    }
}

/// Wait this long for the portal (it may be showing GNOME's permission dialog).
const PORTAL_TIMEOUT: Duration = Duration::from_secs(90);
/// ashpd shares one portal connection per process, so these are process-wide too.
static PORTAL_REGISTERED: AtomicBool = AtomicBool::new(false);
static PORTAL_IN_FLIGHT: AtomicBool = AtomicBool::new(false);

/// The portal round trip: register the host app id once, ask for a non-interactive screenshot,
/// then read the PNG the portal wrote and delete it (even when decoding fails).
fn portal_screenshot() -> Result<image::RgbaImage, CaptureError> {
    let result = block_on(async {
        if !PORTAL_REGISTERED.swap(true, Ordering::SeqCst) {
            // Must be the first portal call on ashpd's connection; needs
            // xdg-desktop-portal ≥ 1.19 (Ubuntu 24.04 has 1.18: then it just fails).
            if let Ok(id) = APP_ID.parse::<ashpd::AppID>() {
                if let Err(e) = ashpd::register_host_app(id).await {
                    eprintln!("[mdesk] portal host registration unavailable: {e}");
                }
            }
        }
        let request = Screenshot::request()
            .interactive(false)
            .modal(false)
            .send()
            .await?;
        request.response()
    });
    let shot = match result {
        Ok(s) => s,
        Err(ashpd::Error::Response(ResponseError::Cancelled | ResponseError::Other)) => {
            return Err(CaptureError::Refused)
        }
        Err(ashpd::Error::PortalNotFound(_)) => return Err(CaptureError::NoPortal),
        Err(e) => return Err(CaptureError::Failed(e.to_string())),
    };
    let path = file_uri_to_path(shot.uri().as_str())
        .ok_or_else(|| CaptureError::Failed(format!("unexpected uri {}", shot.uri())))?;
    let guard = DeleteOnDrop(path);
    let img = image::open(&guard.0)
        .map_err(|e| CaptureError::Failed(format!("decode: {e}")))?
        .to_rgba8();
    drop(guard);
    Ok(img)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn portal_states() {
        assert!(PortalState::Unknown.allows_screenshots());
        assert!(PortalState::Ready.allows_screenshots());
        assert!(!PortalState::Refused.allows_screenshots());
        assert!(!PortalState::Missing.allows_screenshots());
        for s in [
            PortalState::Unknown,
            PortalState::Ready,
            PortalState::Refused,
            PortalState::Missing,
        ] {
            assert_eq!(PortalState::from_u8(s as u8), s);
        }
    }

    #[test]
    fn only_fresh_images_are_deleted() {
        let dir = std::env::temp_dir().join(format!("mdesk-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let png = dir.join("Screenshot From now.png");
        std::fs::write(&png, b"x").unwrap();
        let txt = dir.join("notes.txt");
        std::fs::write(&txt, b"x").unwrap();
        let now = SystemTime::now();
        assert!(is_fresh_screenshot_file(&png, now));
        assert!(!is_fresh_screenshot_file(&txt, now));
        assert!(!is_fresh_screenshot_file(
            &png,
            now + Duration::from_secs(600)
        ));
        assert!(!is_fresh_screenshot_file(&dir, now));
        assert!(!is_fresh_screenshot_file(&dir.join("missing.png"), now));
        drop(DeleteOnDrop(png.clone()));
        assert!(!png.exists());
        drop(DeleteOnDrop(txt.clone()));
        assert!(txt.exists());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn extension_paths() {
        assert!(extension_dirs()
            .iter()
            .all(|d| d.ends_with(format!("gnome-shell/extensions/{EXTENSION_UUID}"))));
    }
}
