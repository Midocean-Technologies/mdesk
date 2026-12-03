//! Ubuntu / Linux.
//!
//! * **X11**: `x11rb` (pure Rust, no Xlib) for the active window (EWMH) and the
//!   MIT-SCREEN-SAVER idle counter; `xcap` takes the screenshots.
//! * **Wayland** (agent 0.2): D-Bus instead (see `desktop_bus.rs`) — Mutter / freedesktop idle
//!   time, the mDesk GNOME Shell extension for the window in front, and the xdg-desktop-portal
//!   for screenshots. What doesn't work is reported in `capabilities`; the server turns it into
//!   warnings (`active_window_unavailable`, `idle_unavailable`) or the blocking
//!   `screen_recording_missing` issue.
//!
//! Browser domains: TODO (no portable API; AT-SPI would be the route).

use std::process::Command;
use std::sync::Mutex;

use x11rb::connection::Connection;
use x11rb::errors::ReplyError;
use x11rb::protocol::screensaver::ConnectionExt as _;
use x11rb::protocol::xproto::{Atom, AtomEnum, ConnectionExt as _, Window};
use x11rb::rust_connection::RustConnection;

use super::desktop_bus::DesktopBus;
use super::{hash_machine_id, known_app_name, ActiveWindow, Capabilities, Permissions, Platform};

fn is_wayland() -> bool {
    std::env::var("XDG_SESSION_TYPE")
        .map(|v| v.eq_ignore_ascii_case("wayland"))
        .unwrap_or(false)
        || std::env::var_os("WAYLAND_DISPLAY").is_some()
}

struct X11 {
    conn: RustConnection,
    root: Window,
    net_active_window: Atom,
    net_wm_name: Atom,
    net_wm_pid: Atom,
    utf8_string: Atom,
}

/// What we read from the active window.
struct WindowInfo {
    title: String,
    class: Option<String>,
    pid: Option<u32>,
}

impl X11 {
    fn connect() -> Result<Self, Box<dyn std::error::Error>> {
        let (conn, screen) = x11rb::connect(None)?;
        let root = conn.setup().roots[screen].root;
        let atom = |name: &[u8]| -> Result<Atom, ReplyError> {
            Ok(conn.intern_atom(false, name)?.reply()?.atom)
        };
        let net_active_window = atom(b"_NET_ACTIVE_WINDOW")?;
        let net_wm_name = atom(b"_NET_WM_NAME")?;
        let net_wm_pid = atom(b"_NET_WM_PID")?;
        let utf8_string = atom(b"UTF8_STRING")?;
        Ok(Self {
            conn,
            root,
            net_active_window,
            net_wm_name,
            net_wm_pid,
            utf8_string,
        })
    }

    fn idle_ms(&self) -> Result<u32, ReplyError> {
        Ok(self
            .conn
            .screensaver_query_info(self.root)?
            .reply()?
            .ms_since_user_input)
    }

    fn prop_bytes(&self, win: Window, prop: Atom, ty: Atom) -> Result<Vec<u8>, ReplyError> {
        Ok(self
            .conn
            .get_property(false, win, prop, ty, 0, 2048)?
            .reply()?
            .value)
    }

    fn prop_u32(&self, win: Window, prop: Atom, ty: Atom) -> Result<Option<u32>, ReplyError> {
        let reply = self
            .conn
            .get_property(false, win, prop, ty, 0, 1)?
            .reply()?;
        Ok(reply.value32().and_then(|mut v| v.next()))
    }

    fn active(&self) -> Result<Option<WindowInfo>, ReplyError> {
        let win = self
            .prop_u32(self.root, self.net_active_window, AtomEnum::WINDOW.into())?
            .unwrap_or(0);
        if win == 0 {
            return Ok(None);
        }
        let mut title = text(&self.prop_bytes(win, self.net_wm_name, self.utf8_string)?);
        if title.is_empty() {
            title = text(&self.prop_bytes(win, AtomEnum::WM_NAME.into(), AtomEnum::ANY.into())?);
        }
        let class = parse_wm_class(&self.prop_bytes(
            win,
            AtomEnum::WM_CLASS.into(),
            AtomEnum::STRING.into(),
        )?)
        .1;
        let pid = self.prop_u32(win, self.net_wm_pid, AtomEnum::CARDINAL.into())?;
        Ok(Some(WindowInfo { title, class, pid }))
    }
}

fn text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes)
        .trim_end_matches('\0')
        .trim()
        .to_string()
}

/// `WM_CLASS` is "instance\0Class\0".
pub fn parse_wm_class(bytes: &[u8]) -> (Option<String>, Option<String>) {
    let mut parts = bytes
        .split(|b| *b == 0)
        .map(|p| String::from_utf8_lossy(p).trim().to_string())
        .filter(|p| !p.is_empty());
    (parts.next(), parts.next())
}

fn proc_comm(pid: u32) -> Option<String> {
    std::fs::read_to_string(format!("/proc/{pid}/comm"))
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
}

/// Friendly name from the process name or WM_CLASS; else the WM_CLASS class (nicer casing).
fn app_name(comm: Option<&str>, class: Option<&str>) -> String {
    for raw in [comm, class].into_iter().flatten() {
        if let Some(name) = known_app_name(raw) {
            return name.to_string();
        }
    }
    class
        .filter(|c| !c.is_empty())
        .or(comm)
        .unwrap_or_default()
        .to_string()
}

/// The window reported by the GNOME Shell extension (Wayland). `class` is the app id there.
fn helper_window(class: &str, title: &str, pid: u32) -> ActiveWindow {
    let comm = (pid > 0).then(|| proc_comm(pid)).flatten();
    let class = (!class.is_empty()).then_some(class);
    ActiveWindow {
        app: app_name(comm.as_deref(), class),
        title: title.to_string(),
    }
}

#[derive(Default)]
pub struct LinuxPlatform {
    /// Lazily opened X connection; dropped and reopened if the server goes away.
    x: Mutex<Option<X11>>,
    /// Session-bus services (Wayland, and the lock state on both).
    bus: DesktopBus,
}

impl LinuxPlatform {
    fn with_x<T>(&self, f: impl FnOnce(&X11) -> Result<T, ReplyError>) -> Option<T> {
        if is_wayland() {
            return None;
        }
        let mut guard = self.x.lock().ok()?;
        if guard.is_none() {
            *guard = X11::connect().ok();
        }
        let x = guard.as_ref()?;
        match f(x) {
            Ok(v) => Some(v),
            Err(ReplyError::ConnectionError(_)) => {
                *guard = None;
                None
            }
            // An X protocol error (e.g. the window closed between calls): try again next sample.
            Err(_) => None,
        }
    }
}

impl Platform for LinuxPlatform {
    fn os_name(&self) -> &'static str {
        "linux"
    }

    fn os_version(&self) -> String {
        std::fs::read_to_string("/etc/os-release")
            .ok()
            .and_then(|s| {
                s.lines().find(|l| l.starts_with("PRETTY_NAME=")).map(|l| {
                    l.trim_start_matches("PRETTY_NAME=")
                        .trim_matches('"')
                        .to_string()
                })
            })
            .unwrap_or_else(|| "Linux".into())
    }

    fn session_type(&self) -> String {
        if is_wayland() { "wayland" } else { "x11" }.into()
    }

    fn hostname(&self) -> String {
        std::fs::read_to_string("/etc/hostname")
            .map(|s| s.trim().to_string())
            .ok()
            .filter(|s| !s.is_empty())
            .or_else(|| std::env::var("HOSTNAME").ok().filter(|s| !s.is_empty()))
            .or_else(|| {
                Command::new("hostname")
                    .output()
                    .ok()
                    .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
                    .filter(|s| !s.is_empty())
            })
            .unwrap_or_else(|| "linux".into())
    }

    fn machine_id(&self) -> String {
        let raw = ["/etc/machine-id", "/var/lib/dbus/machine-id"]
            .iter()
            .find_map(|p| {
                std::fs::read_to_string(p)
                    .ok()
                    .filter(|s| !s.trim().is_empty())
            })
            .unwrap_or_else(|| self.hostname());
        hash_machine_id(&raw)
    }

    fn idle_seconds(&self) -> Option<u64> {
        if is_wayland() {
            return self.bus.idle_ms().map(|ms| ms / 1000);
        }
        self.with_x(|x| x.idle_ms()).map(|ms| u64::from(ms) / 1000)
    }

    fn active_window(&self) -> Option<ActiveWindow> {
        if is_wayland() {
            let (class, title, pid) = self.bus.focused_window().ok().flatten()?;
            return Some(helper_window(&class, &title, pid));
        }
        let info = self.with_x(|x| x.active()).flatten()?;
        let comm = info.pid.and_then(proc_comm);
        Some(ActiveWindow {
            app: app_name(comm.as_deref(), info.class.as_deref()),
            title: info.title,
        })
    }

    fn browser_domain(&self, _app: &str) -> Option<String> {
        None // TODO: AT-SPI address bar (Chrome/Firefox expose it when accessibility is on).
    }

    /// Cheap (no I/O): what the last checks found.
    fn permissions(&self) -> Permissions {
        Permissions {
            screen_recording: !is_wayland() || self.bus.portal_state().allows_screenshots(),
            accessibility: true,
        }
    }

    fn can_capture_screen(&self) -> bool {
        !is_wayland() || self.bus.screenshots_possible()
    }

    /// Wayland: take one screenshot through the portal and throw it away, so the desktop asks
    /// the employee now (only when they click *Allow screenshots*).
    fn request_screen_recording(&self) {
        if is_wayland() {
            self.bus.reset_refusal();
            match self.bus.capture() {
                Ok(_) => eprintln!("[mdesk] screenshot portal: allowed"),
                Err(e) => eprintln!("[mdesk] screenshot portal: {e}"),
            }
        }
    }

    fn session_locked(&self) -> Option<bool> {
        self.bus.locked()
    }

    fn capabilities(&self) -> Capabilities {
        if is_wayland() {
            return Capabilities {
                screenshots: self.bus.screenshots_possible(),
                active_window: self.bus.focused_window().is_ok(),
                idle: self.bus.idle_ms().is_some(),
            };
        }
        Capabilities {
            screenshots: self.with_x(|_| Ok(())).is_some(),
            active_window: self.with_x(|x| x.active()).is_some(),
            idle: self.with_x(|x| x.idle_ms()).is_some(),
        }
    }

    /// Wayland: one portal screenshot of the whole desktop (all monitors in one image).
    fn capture_screens(&self) -> Option<Result<Vec<image::RgbaImage>, String>> {
        if !is_wayland() {
            return None; // xcap over X11
        }
        Some(
            self.bus
                .capture()
                .map(|img| vec![img])
                .map_err(|e| e.to_string()),
        )
    }

    fn open_permission_settings(&self) {}
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wm_class() {
        assert_eq!(
            parse_wm_class(b"xterm\0XTerm\0"),
            (Some("xterm".into()), Some("XTerm".into()))
        );
        assert_eq!(
            parse_wm_class(b"google-chrome\0Google-chrome\0"),
            (Some("google-chrome".into()), Some("Google-chrome".into()))
        );
        assert_eq!(parse_wm_class(b""), (None, None));
    }

    #[test]
    fn names() {
        assert_eq!(
            app_name(Some("chrome"), Some("Google-chrome")),
            "Google Chrome"
        );
        assert_eq!(app_name(Some("xterm"), Some("XTerm")), "XTerm");
        assert_eq!(app_name(Some("xclock"), Some("XClock")), "XClock");
        assert_eq!(app_name(Some("mytool"), None), "mytool");
        assert_eq!(app_name(None, None), "");
    }

    #[test]
    fn helper_windows() {
        let w = helper_window("org.gnome.Nautilus", "Downloads", 0);
        assert_eq!((w.app.as_str(), w.title.as_str()), ("Files", "Downloads"));
        assert_eq!(
            helper_window("google-chrome", "GitHub", 0).app,
            "Google Chrome"
        );
        assert_eq!(
            helper_window("com.example.Tool", "x", 0).app,
            "com.example.Tool"
        );
        assert_eq!(helper_window("", "x", 0).app, "");
    }

    #[test]
    fn facts_do_not_panic() {
        // Works with or without an X display (CI has none).
        let p = LinuxPlatform::default();
        assert!(!p.os_version().is_empty());
        assert_eq!(p.machine_id().len(), 32);
        assert!(!p.hostname().is_empty());
        let _ = p.idle_seconds();
        let _ = p.active_window();
        let _ = p.capabilities();
        let _ = p.session_locked();
        assert!(p.permissions().accessibility);
        assert!(matches!(p.session_type().as_str(), "x11" | "wayland"));
    }
}
