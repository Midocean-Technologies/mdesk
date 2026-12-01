//! Ubuntu / Linux: best-effort implementation.
//!
//! Done: session type from XDG_SESSION_TYPE, idle time on X11 (`user-idle`, XScreenSaver),
//! active app + title on X11 (`active-win-pos-rs`), machine facts.
//! On Wayland silent screenshots and active-window detection are not possible, so the agent
//! reports `screen_recording = false` and the server shows the `wayland_session` issue.
//! TODO: browser domain (no portable API), systemd unit + watchdog (docs/PLAN.md, P3).

use std::process::Command;

use super::{hash_machine_id, ActiveWindow, Permissions, Platform};

pub struct LinuxPlatform;

fn is_wayland() -> bool {
    std::env::var("XDG_SESSION_TYPE")
        .map(|v| v.eq_ignore_ascii_case("wayland"))
        .unwrap_or(false)
        || std::env::var("WAYLAND_DISPLAY").is_ok()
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
            .or_else(|| {
                Command::new("hostname")
                    .output()
                    .ok()
                    .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            })
            .unwrap_or_else(|| "linux".into())
    }

    fn machine_id(&self) -> String {
        let raw = std::fs::read_to_string("/etc/machine-id").unwrap_or_else(|_| self.hostname());
        hash_machine_id(&raw)
    }

    fn idle_seconds(&self) -> Option<u64> {
        if is_wayland() {
            return None;
        }
        user_idle::UserIdle::get_time().ok().map(|t| t.as_seconds())
    }

    fn active_window(&self) -> Option<ActiveWindow> {
        if is_wayland() {
            return None;
        }
        active_win_pos_rs::get_active_window()
            .ok()
            .map(|w| ActiveWindow {
                app: w.app_name,
                title: w.title,
            })
    }

    fn browser_domain(&self, _app: &str) -> Option<String> {
        None
    }

    fn permissions(&self) -> Permissions {
        Permissions {
            screen_recording: !is_wayland(),
            accessibility: !is_wayland(),
        }
    }

    fn request_screen_recording(&self) {}

    fn open_permission_settings(&self) {}
}
