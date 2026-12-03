//! Small pure helpers shared by the tray and the heartbeat loop (unit-tested).

use serde_json::Value;

/// Heartbeat interval while the device waits for approval (contract: every 10 s).
pub const PENDING_HEARTBEAT_SECS: u64 = 10;

/// Seconds until the next heartbeat. Until the server has said Approved or Blocked (right after
/// enrolment, or Pending Approval) the agent checks every 10 s so an approval shows up without
/// a restart; afterwards it follows `config.heartbeat_seconds`.
pub fn heartbeat_interval(device_status: Option<&str>, config_seconds: u64) -> u64 {
    match device_status {
        Some("Approved") | Some("Blocked") => config_seconds.clamp(5, 600),
        _ => PENDING_HEARTBEAT_SECS,
    }
}

/// Tray label for a break type from the server's `breaks` list, and whether it can start now.
///
/// * multi-use (`allow_multiple`): "Tea · 20 min left today"; off when no minutes are left;
/// * single breaks: "Lunch (45 min)"; off when `remaining_today` is 0.
pub fn break_label(b: &Value) -> (String, bool) {
    let name = b["break_type"].as_str().unwrap_or("Break");
    let remaining_today = b["remaining_today"].as_i64().unwrap_or(1);
    let multiple = b["allow_multiple"].as_bool().unwrap_or(false);
    let remaining_minutes = b["remaining_minutes"].as_i64();
    let max = b["max_minutes"].as_i64().unwrap_or(0);
    if multiple {
        let left = remaining_minutes.unwrap_or(max);
        let enabled = remaining_today > 0 && (left > 0 || max == 0);
        let label = if max == 0 {
            name.to_string()
        } else if left > 0 {
            format!("{name} · {left} min left today")
        } else {
            format!("{name} · no minutes left today")
        };
        (label, enabled)
    } else {
        let enabled = remaining_today > 0;
        let mut label = if max > 0 {
            format!("{name} ({max} min)")
        } else {
            name.to_string()
        };
        if !enabled {
            label.push_str(" · used today");
        }
        (label, enabled)
    }
}

/// Instance key for the single-instance lock. Normal runs use the app identifier; dev runs
/// with their own data folder (`MDESK_DATA_DIR`) get their own key, so tests can run next to an
/// installed agent.
pub fn instance_identifier(base: &str, dev_data_dir: Option<&str>) -> String {
    match dev_data_dir {
        Some(dir) if !dir.is_empty() => {
            use sha2::{Digest, Sha256};
            let h = hex::encode(&Sha256::digest(dir.as_bytes())[..4]);
            format!("{base}.dev{h}")
        }
        _ => base.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn heartbeat_every_10s_until_approved() {
        assert_eq!(heartbeat_interval(None, 60), 10);
        assert_eq!(heartbeat_interval(Some("Pending Approval"), 60), 10);
        assert_eq!(heartbeat_interval(Some("Approved"), 60), 60);
        assert_eq!(heartbeat_interval(Some("Approved"), 1), 5);
        assert_eq!(heartbeat_interval(Some("Blocked"), 900), 600);
    }

    #[test]
    fn multi_use_break_labels() {
        let tea = json!({"break_type": "Tea", "max_minutes": 30, "remaining_today": 1,
                         "allow_multiple": true, "remaining_minutes": 20});
        assert_eq!(break_label(&tea), ("Tea · 20 min left today".into(), true));
        let none = json!({"break_type": "Tea", "max_minutes": 30, "remaining_today": 0,
                          "allow_multiple": true, "remaining_minutes": 0});
        assert_eq!(
            break_label(&none),
            ("Tea · no minutes left today".into(), false)
        );
    }

    #[test]
    fn single_break_labels() {
        let lunch = json!({"break_type": "Lunch", "max_minutes": 45, "remaining_today": 1,
                           "allow_multiple": false, "remaining_minutes": 45});
        assert_eq!(break_label(&lunch), ("Lunch (45 min)".into(), true));
        let used = json!({"break_type": "Lunch", "max_minutes": 45, "remaining_today": 0});
        assert_eq!(
            break_label(&used),
            ("Lunch (45 min) · used today".into(), false)
        );
        // Old servers (no allow_multiple / remaining_minutes)
        let old = json!({"break_type": "Prayer", "max_minutes": 0});
        assert_eq!(break_label(&old), ("Prayer".into(), true));
    }

    #[test]
    fn instance_keys() {
        assert_eq!(
            instance_identifier("app.mdesk.agent", None),
            "app.mdesk.agent"
        );
        assert_eq!(
            instance_identifier("app.mdesk.agent", Some("")),
            "app.mdesk.agent"
        );
        let a = instance_identifier("app.mdesk.agent", Some("/tmp/a"));
        let b = instance_identifier("app.mdesk.agent", Some("/tmp/b"));
        assert!(a.starts_with("app.mdesk.agent.dev") && a.len() == "app.mdesk.agent.dev".len() + 8);
        assert_ne!(a, b);
        assert_eq!(a, instance_identifier("app.mdesk.agent", Some("/tmp/a")));
    }
}
