//! Operating-system layer: idle time, active window, browser domain, permissions and machine facts.
//!
//! Each OS has its own file behind `cfg`. Everything above this module talks to the
//! [`Platform`] trait only.

#[cfg(target_os = "linux")]
mod desktop_bus;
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

/// Permissions the agent needs from the OS. `accessibility` is informational only.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
pub struct Permissions {
    pub screen_recording: bool,
    pub accessibility: bool,
}

/// What the agent can actually do on this computer (heartbeat `capabilities`, contract 0.2).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct Capabilities {
    pub screenshots: bool,
    pub active_window: bool,
    pub idle: bool,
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
    /// Ask the OS for screenshot permission (macOS prompt once per launch; Wayland: one
    /// screenshot through the portal, discarded, so the desktop asks the employee).
    fn request_screen_recording(&self);
    /// Open the OS settings page where the employee can grant permissions.
    fn open_permission_settings(&self);
    /// `true` when screenshots can be taken without an interactive prompt.
    fn can_capture_screen(&self) -> bool {
        self.permissions().screen_recording
    }
    /// `Some(true)` while the session is locked; `None` when the OS can't tell us.
    fn session_locked(&self) -> Option<bool> {
        None
    }
    /// What works right now. May talk to the OS (D-Bus on Linux): call it off the UI thread.
    fn capabilities(&self) -> Capabilities {
        Capabilities {
            screenshots: self.can_capture_screen(),
            active_window: true,
            idle: true,
        }
    }
    /// Take the screenshots this OS's own way (Wayland portal). `None` = use `xcap`.
    fn capture_screens(&self) -> Option<Result<Vec<image::RgbaImage>, String>> {
        None
    }
}

pub fn platform() -> Box<dyn Platform> {
    #[cfg(target_os = "macos")]
    {
        Box::new(macos::MacPlatform::default())
    }
    #[cfg(target_os = "windows")]
    {
        Box::new(windows::WindowsPlatform::default())
    }
    #[cfg(target_os = "linux")]
    {
        Box::new(linux::LinuxPlatform::default())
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

/// Domain from a browser's address bar text. Chromium shows `github.com/frappe` without the
/// scheme when the bar isn't focused; Firefox shows the full URL. Search text, internal pages
/// (`chrome://`, `about:`) and files give `None`.
pub fn domain_from_address_bar(text: &str) -> Option<String> {
    let t = text.trim();
    if t.is_empty() || t.contains(char::is_whitespace) {
        return None;
    }
    let lower = t.to_ascii_lowercase();
    if lower.starts_with("http://") || lower.starts_with("https://") {
        return extract_domain(t);
    }
    if lower.contains("://") || lower.starts_with("about:") || lower.starts_with("data:") {
        return None;
    }
    let host = lower.split(['/', '?', '#']).next().unwrap_or("");
    let bare = host
        .rsplit('@')
        .next()
        .unwrap_or("")
        .split(':')
        .next()
        .unwrap_or("");
    let looks_like_host = bare.contains('.')
        && !bare.starts_with('.')
        && bare
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-');
    if looks_like_host || bare == "localhost" {
        extract_domain(&format!("https://{host}"))
    } else {
        None
    }
}

/// Friendly name for a process / executable / WM_CLASS (`chrome.exe`, `msedge`, `firefox-bin`,
/// `Code.exe`). `None` when we don't know the program; callers then keep their own name.
pub fn known_app_name(raw: &str) -> Option<&'static str> {
    let base = raw.trim().rsplit(['/', '\\']).next().unwrap_or("");
    let lower = base.to_ascii_lowercase();
    let stem = lower.strip_suffix(".exe").unwrap_or(&lower);
    Some(match stem {
        "chrome" | "google-chrome" | "google-chrome-stable" => "Google Chrome",
        "chromium" | "chromium-browser" => "Chromium",
        "msedge" | "microsoft-edge" | "microsoft-edge-stable" => "Microsoft Edge",
        "firefox" | "firefox-bin" | "firefox-esr" | "firefox-developer-edition" => "Firefox",
        "brave" | "brave-browser" => "Brave Browser",
        "opera" => "Opera",
        "vivaldi" | "vivaldi-bin" => "Vivaldi",
        "code" | "code-oss" => "Code",
        "code - insiders" | "code-insiders" => "Code - Insiders",
        "cursor" => "Cursor",
        "devenv" => "Visual Studio",
        "idea64" | "idea" => "IntelliJ IDEA",
        "pycharm64" | "pycharm" => "PyCharm",
        "winword" => "Microsoft Word",
        "excel" => "Microsoft Excel",
        "powerpnt" => "Microsoft PowerPoint",
        "outlook" | "olk" => "Microsoft Outlook",
        "onenote" => "Microsoft OneNote",
        "teams" | "ms-teams" | "msteams" => "Microsoft Teams",
        "slack" => "Slack",
        "zoom" | "zoom.us" => "Zoom",
        "skype" => "Skype",
        "whatsapp" | "whatsapp.root" => "WhatsApp",
        "telegram" | "telegram-desktop" => "Telegram",
        "thunderbird" => "Thunderbird",
        "explorer" => "File Explorer",
        "nautilus" | "org.gnome.nautilus" => "Files",
        "org.gnome.terminal" | "org.gnome.ptyxis" | "ptyxis" | "org.gnome.console" | "kgx" => {
            "Terminal"
        }
        "gnome-text-editor" | "org.gnome.texteditor" | "gedit" | "org.gnome.gedit" => "Text Editor",
        "org.kde.dolphin" | "dolphin" => "Dolphin",
        "org.kde.konsole" => "Konsole",
        "notepad" => "Notepad",
        "notepad++" => "Notepad++",
        "cmd" => "Command Prompt",
        "powershell" | "pwsh" => "PowerShell",
        "windowsterminal" => "Windows Terminal",
        "gnome-terminal-server" | "gnome-terminal" => "Terminal",
        "xterm" => "XTerm",
        "konsole" => "Konsole",
        "soffice.bin" | "soffice" | "libreoffice" => "LibreOffice",
        "acrord32" | "acrobat" => "Adobe Acrobat",
        "figma" | "figma_agent" => "Figma",
        "postman" => "Postman",
        "spotify" => "Spotify",
        "mstsc" => "Remote Desktop",
        "anydesk" => "AnyDesk",
        "teamviewer" => "TeamViewer",
        "gimp" | "gimp-2.10" => "GIMP",
        _ => return None,
    })
}

/// Local path of a `file://` URI (as the screenshot portal returns), percent-decoded.
pub fn file_uri_to_path(uri: &str) -> Option<std::path::PathBuf> {
    let rest = uri.strip_prefix("file://")?;
    // Optional host part: file://localhost/home/… or file:///home/…
    let path = if rest.starts_with('/') {
        rest
    } else {
        let slash = rest.find('/')?;
        let host = &rest[..slash];
        if !host.eq_ignore_ascii_case("localhost") {
            return None;
        }
        &rest[slash..]
    };
    let path = path.split(['?', '#']).next().unwrap_or(path);
    let bytes = path.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hex = std::str::from_utf8(&bytes[i + 1..i + 3])
                .ok()
                .and_then(|h| u8::from_str_radix(h, 16).ok());
            if let Some(b) = hex {
                out.push(b);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStringExt;
        Some(std::path::PathBuf::from(std::ffi::OsString::from_vec(out)))
    }
    #[cfg(not(unix))]
    {
        Some(std::path::PathBuf::from(
            String::from_utf8_lossy(&out).into_owned(),
        ))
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
    fn address_bar_domains() {
        assert_eq!(
            domain_from_address_bar("github.com/frappe/frappe"),
            Some("github.com".into())
        );
        assert_eq!(
            domain_from_address_bar("https://www.youtube.com/watch?v=1"),
            Some("youtube.com".into())
        );
        assert_eq!(
            domain_from_address_bar("mail.google.com"),
            Some("mail.google.com".into())
        );
        assert_eq!(
            domain_from_address_bar("localhost:8004/app"),
            Some("localhost".into())
        );
        assert_eq!(
            domain_from_address_bar("erp.example.com:8443/desk"),
            Some("erp.example.com".into())
        );
        assert_eq!(domain_from_address_bar("how to use frappe"), None);
        assert_eq!(domain_from_address_bar("chrome://settings"), None);
        assert_eq!(domain_from_address_bar("edge://newtab"), None);
        assert_eq!(domain_from_address_bar("about:blank"), None);
        assert_eq!(domain_from_address_bar("file:///C:/x.pdf"), None);
        assert_eq!(domain_from_address_bar("frappe"), None);
        assert_eq!(domain_from_address_bar(""), None);
    }

    #[test]
    fn app_names() {
        assert_eq!(known_app_name("chrome.exe"), Some("Google Chrome"));
        assert_eq!(
            known_app_name(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Some("Microsoft Edge")
        );
        assert_eq!(known_app_name("Code.exe"), Some("Code"));
        assert_eq!(known_app_name("firefox-bin"), Some("Firefox"));
        assert_eq!(known_app_name("/usr/bin/xterm"), Some("XTerm"));
        assert_eq!(known_app_name("gnome-terminal-server"), Some("Terminal"));
        assert_eq!(known_app_name("SomeTool.exe"), None);
        assert!(is_browser(known_app_name("msedge.exe").unwrap()));
        assert!(is_browser(known_app_name("firefox").unwrap()));
    }

    #[test]
    fn file_uris() {
        use std::path::PathBuf;
        assert_eq!(
            file_uri_to_path(
                "file:///home/asha/Pictures/Screenshots/Screenshot%20From%202026-12-03.png"
            ),
            Some(PathBuf::from(
                "/home/asha/Pictures/Screenshots/Screenshot From 2026-12-03.png"
            ))
        );
        assert_eq!(
            file_uri_to_path("file://localhost/tmp/a.png"),
            Some(PathBuf::from("/tmp/a.png"))
        );
        assert_eq!(
            file_uri_to_path("file:///tmp/%E0%A4%85.png"),
            Some(PathBuf::from("/tmp/अ.png"))
        );
        assert_eq!(file_uri_to_path("file://otherhost/tmp/a.png"), None);
        assert_eq!(file_uri_to_path("https://example.com/a.png"), None);
        assert_eq!(
            file_uri_to_path("file:///tmp/100%.png"),
            Some(PathBuf::from("/tmp/100%.png"))
        );
    }

    #[test]
    fn machine_id_is_hashed() {
        let h = hash_machine_id("ABCD-1234");
        assert_eq!(h.len(), 32);
        assert_ne!(h, "ABCD-1234");
        assert_eq!(h, hash_machine_id(" ABCD-1234\n"));
    }
}
