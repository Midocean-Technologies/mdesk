//! macOS: IOKit idle time, CGWindowList/NSWorkspace for the active window, AppleScript for the
//! browser's active-tab domain, CoreGraphics for the screen-recording permission.

use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use super::{extract_domain, hash_machine_id, ActiveWindow, Permissions, Platform};

#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    fn CGPreflightScreenCaptureAccess() -> bool;
    fn CGRequestScreenCaptureAccess() -> bool;
}

#[link(name = "ApplicationServices", kind = "framework")]
extern "C" {
    fn AXIsProcessTrusted() -> bool;
}

/// Reuse a browser domain for the same window title for this long, so we don't run
/// `osascript` on every 5-second sample.
const DOMAIN_CACHE: Duration = Duration::from_secs(30);
const OSASCRIPT_TIMEOUT: Duration = Duration::from_secs(2);

/// (app, window title, when, domain) of the last browser lookup.
type DomainCache = Option<(String, String, Instant, Option<String>)>;

#[derive(Default)]
pub struct MacPlatform {
    domain_cache: Mutex<DomainCache>,
    asked_for_screen: Mutex<bool>,
}

impl Platform for MacPlatform {
    fn os_name(&self) -> &'static str {
        "macos"
    }

    fn os_version(&self) -> String {
        run("sw_vers", &["-productVersion"])
            .map(|v| format!("macOS {v}"))
            .unwrap_or_else(|| "macOS".into())
    }

    fn session_type(&self) -> String {
        "aqua".into()
    }

    fn hostname(&self) -> String {
        run("scutil", &["--get", "ComputerName"])
            .or_else(|| run("hostname", &[]))
            .unwrap_or_else(|| "Mac".into())
    }

    fn machine_id(&self) -> String {
        let raw = run("ioreg", &["-rd1", "-c", "IOPlatformExpertDevice"])
            .and_then(|out| {
                out.lines()
                    .find(|l| l.contains("IOPlatformUUID"))
                    .and_then(|l| l.split('"').nth(3).map(str::to_string))
            })
            .unwrap_or_else(|| self.hostname());
        hash_machine_id(&raw)
    }

    fn idle_seconds(&self) -> Option<u64> {
        user_idle::UserIdle::get_time().ok().map(|t| t.as_seconds())
    }

    fn active_window(&self) -> Option<ActiveWindow> {
        objc2::rc::autoreleasepool(|_| active_win_pos_rs::get_active_window().ok()).map(|w| {
            ActiveWindow {
                app: w.app_name,
                title: w.title,
            }
        })
    }

    fn browser_domain(&self, app: &str) -> Option<String> {
        let script = browser_url_script(app)?;
        // Cache by app + window title (the title changes with the tab).
        let title = self.active_window().map(|w| w.title).unwrap_or_default();
        if let Ok(cache) = self.domain_cache.lock() {
            if let Some((a, t, at, d)) = cache.as_ref() {
                if a == app && *t == title && at.elapsed() < DOMAIN_CACHE {
                    return d.clone();
                }
            }
        }
        let domain = run_with_timeout("osascript", &["-e", &script], OSASCRIPT_TIMEOUT)
            .and_then(|url| extract_domain(&url));
        if let Ok(mut cache) = self.domain_cache.lock() {
            *cache = Some((app.to_string(), title, Instant::now(), domain.clone()));
        }
        domain
    }

    fn permissions(&self) -> Permissions {
        unsafe {
            Permissions {
                screen_recording: CGPreflightScreenCaptureAccess(),
                accessibility: AXIsProcessTrusted(),
            }
        }
    }

    fn request_screen_recording(&self) {
        let mut asked = self
            .asked_for_screen
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        if !*asked {
            *asked = true;
            unsafe {
                CGRequestScreenCaptureAccess();
            }
        }
    }

    fn open_permission_settings(&self) {
        let _ = Command::new("open")
            .arg("x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture")
            .spawn();
    }
}

/// AppleScript that returns the active tab's URL, or `None` for unsupported browsers (Firefox has
/// no AppleScript URL access).
fn browser_url_script(app: &str) -> Option<String> {
    if app.is_empty() || app.contains('"') || app.contains('\\') {
        return None;
    }
    let a = app.to_ascii_lowercase();
    if a.starts_with("safari") {
        return Some(format!(
            "tell application \"{app}\" to get URL of front document"
        ));
    }
    let chromium = [
        "chrome", "edge", "brave", "arc", "vivaldi", "opera", "chromium",
    ];
    if chromium.iter().any(|b| a.contains(b)) {
        return Some(format!(
            "tell application \"{app}\" to get URL of active tab of front window"
        ));
    }
    None
}

fn run(cmd: &str, args: &[&str]) -> Option<String> {
    let out = Command::new(cmd)
        .args(args)
        .stderr(Stdio::null())
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let s = String::from_utf8_lossy(&out.stdout).trim().to_string();
    (!s.is_empty()).then_some(s)
}

/// Run a command and kill it if it doesn't finish in time (osascript blocks while macOS shows
/// its Automation permission prompt).
fn run_with_timeout(cmd: &str, args: &[&str], timeout: Duration) -> Option<String> {
    let mut child = Command::new(cmd)
        .args(args)
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let started = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                if !status.success() {
                    return None;
                }
                let mut out = String::new();
                use std::io::Read;
                child.stdout.take()?.read_to_string(&mut out).ok()?;
                let s = out.trim().to_string();
                return (!s.is_empty()).then_some(s);
            }
            Ok(None) if started.elapsed() < timeout => {
                std::thread::sleep(Duration::from_millis(50))
            }
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return None;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scripts_per_browser() {
        assert!(browser_url_script("Safari")
            .unwrap()
            .contains("front document"));
        assert!(browser_url_script("Google Chrome")
            .unwrap()
            .contains("active tab"));
        assert!(browser_url_script("Brave Browser")
            .unwrap()
            .contains("active tab"));
        assert!(browser_url_script("Firefox").is_none());
        assert!(browser_url_script("Code").is_none());
        assert!(browser_url_script("Evil\" to do shell script \"x").is_none());
    }

    #[test]
    fn facts_do_not_panic() {
        let p = MacPlatform::default();
        assert!(p.os_version().starts_with("macOS"));
        assert_eq!(p.machine_id().len(), 32);
        assert!(!p.hostname().is_empty());
        let _ = p.idle_seconds();
        let _ = p.permissions();
    }
}
