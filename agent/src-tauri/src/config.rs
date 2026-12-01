//! Enrolment details kept on disk: server URL, device id and device secret.
//!
//! Stored as `agent.json` in the app data directory, readable by the owner only (mode 0600 on
//! macOS/Linux). The secret never leaves this file except as an HMAC key.

use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

const FILE: &str = "agent.json";

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct AgentConfig {
    pub server_url: Option<String>,
    pub device: Option<String>,
    pub secret: Option<String>,
    pub employee: Option<String>,
    pub employee_name: Option<String>,
}

impl AgentConfig {
    pub fn path(dir: &Path) -> PathBuf {
        dir.join(FILE)
    }

    /// Missing or unreadable file → empty (not enrolled) config.
    pub fn load(dir: &Path) -> Self {
        fs::read(Self::path(dir))
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default()
    }

    /// Atomic write (temp file + rename) with owner-only permissions.
    pub fn save(&self, dir: &Path) -> io::Result<()> {
        fs::create_dir_all(dir)?;
        let tmp = dir.join(format!("{FILE}.tmp"));
        {
            let mut f = open_private(&tmp)?;
            f.write_all(&serde_json::to_vec_pretty(self).map_err(io::Error::other)?)?;
            f.sync_all()?;
        }
        fs::rename(&tmp, Self::path(dir))?;
        set_private(&Self::path(dir))
    }

    pub fn is_enrolled(&self) -> bool {
        self.server_url.is_some() && self.device.is_some() && self.secret.is_some()
    }
}

/// Normalise what the employee typed: trim, add https:// when no scheme, drop trailing slashes.
pub fn normalise_server_url(input: &str) -> Option<String> {
    let s = input.trim();
    let (scheme, rest) = if let Some(r) = s.strip_prefix("https://") {
        ("https://", r)
    } else if let Some(r) = s.strip_prefix("http://") {
        ("http://", r)
    } else {
        ("https://", s)
    };
    let rest = rest.trim_end_matches('/');
    if rest.is_empty() || rest.contains(char::is_whitespace) || rest.contains("://") {
        return None;
    }
    Some(format!("{scheme}{rest}"))
}

pub fn open_private(path: &Path) -> io::Result<fs::File> {
    let mut opts = fs::OpenOptions::new();
    opts.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    opts.open(path)
}

pub fn set_private(path: &Path) -> io::Result<()> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o600))?;
    }
    #[cfg(not(unix))]
    let _ = path;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trip_and_mode() {
        let dir = tempfile::tempdir().unwrap();
        assert!(!AgentConfig::load(dir.path()).is_enrolled());
        let cfg = AgentConfig {
            server_url: Some("http://x.localhost:8004".into()),
            device: Some("MDEV-00001".into()),
            secret: Some("s3cret".into()),
            employee: Some("HR-EMP-00001".into()),
            employee_name: Some("Asha".into()),
        };
        cfg.save(dir.path()).unwrap();
        assert_eq!(AgentConfig::load(dir.path()), cfg);
        assert!(cfg.is_enrolled());
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(AgentConfig::path(dir.path()))
                .unwrap()
                .permissions()
                .mode();
            assert_eq!(mode & 0o777, 0o600);
        }
    }

    #[test]
    fn server_urls() {
        assert_eq!(
            normalise_server_url(" acme.example.com/ "),
            Some("https://acme.example.com".into())
        );
        assert_eq!(
            normalise_server_url("http://mdesk-test.localhost:8004//"),
            Some("http://mdesk-test.localhost:8004".into())
        );
        assert_eq!(normalise_server_url(""), None);
        assert_eq!(normalise_server_url("https://"), None);
        assert_eq!(normalise_server_url("a b"), None);
    }
}
