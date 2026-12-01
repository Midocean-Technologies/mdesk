//! Operating-system layer: idle time, active window, browser domain, permissions and machine facts.
//!
//! Each OS has its own file behind `cfg`. Everything above this module talks to the
//! [`Platform`] trait only.

#[cfg(target_os = "linux")]
mod linux;
#[cfg(target_os = "macos")]
mod macos;
#[cfg(target_os = "windows")]
mod windows;

use serde::Serialize;

/// The foreground window at the moment of a sample.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct ActiveWindow {
    pub app: String,
    pub title: String,
}

/// Permissions the agent needs from the OS. `None` means "not applicable on this OS".
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
pub struct Permissions {
    pub screen_recording: bool,
    pub accessibility: bool,
}

pub trait Platform: Send + Sync {
    /// `macos`, `windows` or `linux` (as the server expects in `enroll`).
    fn os_name(&self) -> &'static str;
    fn os_version(&self) -> String;
    /// `aqua`, `windows`, `x11` or `wayland`.
    fn session_type(&self) -> String;
    fn hostname(&self) -> String;
    /// A stable, hashed machine identifier (never the raw hardware id).
    fn machine_id(&self) -> String;
    /// Seconds since the last keyboard or mouse input.
    fn idle_seconds(&self) -> Option<u64>;
    fn active_window(&self) -> Option<ActiveWindow>;
    /// Domain of the active tab when `app` is a supported browser. Never the full URL.
    fn browser_domain(&self, app: &str) -> Option<String>;
    fn permissions(&self) -> Permissions;
    /// Ask the OS to show its screen-recording prompt (once per launch at most).
    fn request_screen_recording(&self);
    /// Open the OS settings page where the employee can grant permissions.
    fn open_permission_settings(&self);
    /// `true` when screenshots can be taken without an interactive prompt.
    fn can_capture_screen(&self) -> bool {
        self.permissions().screen_recording
    }
}

pub fn platform() -> Box<dyn Platform> {
    #[cfg(target_os = "macos")]
    {
        Box::new(macos::MacPlatform::default())
    }
    #[cfg(target_os = "windows")]
    {
        Box::new(windows::WindowsPlatform)
    }
    #[cfg(target_os = "linux")]
    {
        Box::new(linux::LinuxPlatform)
    }
}

/// Browsers whose active-tab domain we try to read, matched on the app name.
pub fn is_browser(app: &str) -> bool {
    let a = app.to_ascii_lowercase();
    [
        "chrome", "safari", "edge", "brave", "arc", "firefox", "opera", "vivaldi", "chromium",
    ]
    .iter()
    .any(|b| a.contains(b))
}

/// Host part of an http(s) URL, lower-cased, without `www.`, userinfo or port.
/// Anything that is not http(s) (chrome://, file://, about:blank, …) gives `None`.
pub fn extract_domain(url: &str) -> Option<String> {
    let url = url.trim();
    let lower = url.to_ascii_lowercase();
    let rest = lower
        .strip_prefix("https://")
        .or_else(|| lower.strip_prefix("http://"))?;
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let host_port = authority.rsplit('@').next().unwrap_or("");
    let host = if host_port.starts_with('[') {
        // IPv6 literal: keep the brackets' content.
        host_port
            .split(']')
            .next()
            .map(|h| h.trim_start_matches('['))?
    } else {
        host_port.split(':').next().unwrap_or("")
    };
    let host = host
        .strip_prefix("www.")
        .unwrap_or(host)
        .trim_end_matches('.');
    if host.is_empty() {
        None
    } else {
        Some(host.to_string())
    }
}

/// SHA-256 of a raw machine identifier, shortened. The server only needs a stable value.
pub fn hash_machine_id(raw: &str) -> String {
    use sha2::{Digest, Sha256};
    let digest = Sha256::digest(raw.trim().as_bytes());
    hex::encode(&digest[..16])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn domain_from_urls() {
        assert_eq!(
            extract_domain("https://github.com/frappe/frappe/pull/1"),
            Some("github.com".into())
        );
        assert_eq!(
            extract_domain("http://www.Example.com:8080/x?y=1"),
            Some("example.com".into())
        );
        assert_eq!(
            extract_domain("https://user:pw@mail.google.com/#inbox"),
            Some("mail.google.com".into())
        );
        assert_eq!(extract_domain("https://[::1]:8000/app"), Some("::1".into()));
        assert_eq!(extract_domain("chrome://settings"), None);
        assert_eq!(extract_domain("about:blank"), None);
        assert_eq!(extract_domain("file:///Users/x/a.pdf"), None);
        assert_eq!(extract_domain("https://"), None);
    }

    #[test]
    fn browsers() {
        assert!(is_browser("Google Chrome"));
        assert!(is_browser("Safari"));
        assert!(is_browser("Microsoft Edge"));
        assert!(!is_browser("Code"));
        assert!(!is_browser("Slack"));
    }

    #[test]
    fn machine_id_is_hashed() {
        let h = hash_machine_id("ABCD-1234");
        assert_eq!(h.len(), 32);
        assert_ne!(h, "ABCD-1234");
        assert_eq!(h, hash_machine_id(" ABCD-1234\n"));
    }
}
