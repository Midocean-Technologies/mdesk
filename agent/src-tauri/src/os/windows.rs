//! Windows: best-effort implementation.
//!
//! Done: idle time (GetLastInputInfo via `user-idle`), active app + title (`active-win-pos-rs`),
//! machine facts. TODO: browser domain through UI Automation (address bar), Windows service +
//! watchdog (see docs/PLAN.md, P3). Screenshots need no permission on Windows.

use std::process::Command;

use super::{hash_machine_id, ActiveWindow, Permissions, Platform};

pub struct WindowsPlatform;

impl Platform for WindowsPlatform {
    fn os_name(&self) -> &'static str {
        "windows"
    }

    fn os_version(&self) -> String {
        Command::new("cmd")
            .args(["/C", "ver"])
            .output()
            .ok()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| "Windows".into())
    }

    fn session_type(&self) -> String {
        "windows".into()
    }

    fn hostname(&self) -> String {
        std::env::var("COMPUTERNAME").unwrap_or_else(|_| "Windows PC".into())
    }

    fn machine_id(&self) -> String {
        let raw = Command::new("reg")
            .args([
                "query",
                r"HKLM\SOFTWARE\Microsoft\Cryptography",
                "/v",
                "MachineGuid",
            ])
            .output()
            .ok()
            .and_then(|o| {
                String::from_utf8_lossy(&o.stdout)
                    .lines()
                    .find(|l| l.contains("MachineGuid"))
                    .and_then(|l| l.split_whitespace().last().map(str::to_string))
            })
            .unwrap_or_else(|| self.hostname());
        hash_machine_id(&raw)
    }

    fn idle_seconds(&self) -> Option<u64> {
        user_idle::UserIdle::get_time().ok().map(|t| t.as_seconds())
    }

    fn active_window(&self) -> Option<ActiveWindow> {
        active_win_pos_rs::get_active_window()
            .ok()
            .map(|w| ActiveWindow {
                app: w.app_name,
                title: w.title,
            })
    }

    fn browser_domain(&self, _app: &str) -> Option<String> {
        // TODO(P2): read the address bar through UI Automation.
        None
    }

    fn permissions(&self) -> Permissions {
        Permissions {
            screen_recording: true,
            accessibility: true,
        }
    }

    fn request_screen_recording(&self) {}

    fn open_permission_settings(&self) {}
}
