//! What the window, the tray and the dev script can ask the agent to do, plus the heartbeat loop.

use std::sync::{Arc, OnceLock};
use std::time::Duration;

use serde_json::{json, Value};

use crate::api::{ApiError, AGENT_VERSION};
use crate::config::{normalise_server_url, AgentConfig};
use crate::os::Permissions;
use crate::state::Shared;

pub const ATTENDANCE_METHODS: [&str; 4] = ["check_in", "start_break", "end_break", "check_out"];

fn not_enrolled() -> ApiError {
    ApiError::Business {
        code: "not_enrolled".into(),
        message: "This computer is not connected to mDesk yet.".into(),
    }
}

fn os_version(shared: &Shared) -> String {
    static V: OnceLock<String> = OnceLock::new();
    V.get_or_init(|| shared.platform.os_version()).clone()
}

/// Record a connection-level failure so the window can show it.
fn note_failure(shared: &Shared, e: &ApiError) {
    match e {
        ApiError::Business { .. } => {}
        ApiError::Auth { code, message } => {
            if code == "device_revoked" || code == "auth_failed" {
                shared.stop_tracking();
            }
            shared.set_connection_error(code.clone(), message.clone());
        }
        _ => shared.set_connection_error(e.code(), e.message()),
    }
    shared.changed();
}

pub async fn enroll(shared: &Arc<Shared>, url_input: &str, code: &str) -> Result<Value, ApiError> {
    let url = normalise_server_url(url_input).ok_or_else(|| ApiError::Business {
        code: "invalid_url".into(),
        message: "Enter your company's mDesk address, for example https://erp.example.com".into(),
    })?;
    let code = code.trim().to_uppercase();
    if code.is_empty() {
        return Err(ApiError::Business {
            code: "invalid_code".into(),
            message: "Enter the code shown on your mDesk page.".into(),
        });
    }
    let s = shared.clone();
    let (hostname, os_version, machine_id) = tokio::task::spawn_blocking(move || {
        (
            s.platform.hostname(),
            os_version(&s),
            s.platform.machine_id(),
        )
    })
    .await
    .map_err(|e| ApiError::Network(e.to_string()))?;
    let body = json!({
        "code": code,
        "hostname": hostname,
        "os": shared.platform.os_name(),
        "os_version": os_version,
        "machine_id": machine_id,
        "agent_version": AGENT_VERSION,
    });
    let reply = shared.anonymous_api(&url).call("enroll", &body).await?;
    let get = |k: &str| reply.get(k).and_then(Value::as_str).map(str::to_string);
    let (Some(device), Some(secret)) = (get("device"), get("secret")) else {
        return Err(ApiError::Http {
            status: 200,
            body: "enroll reply without device or secret".into(),
        });
    };
    let cfg = AgentConfig {
        server_url: Some(url),
        device: Some(device),
        secret: Some(secret),
        employee: get("employee"),
        employee_name: get("employee_name"),
    };
    shared
        .set_config(cfg)
        .map_err(|e| ApiError::Network(format!("could not save the enrolment: {e}")))?;
    // A new enrolment starts clean: nothing from a previous device's replies is kept.
    shared.reset_reply();
    shared.apply_reply(
        &json!({ "device_status": reply.get("device_status").cloned().unwrap_or(Value::Null) }),
    );
    shared.clear_notice();
    shared.wake_heartbeat.notify_one();
    shared.changed();
    Ok(reply)
}

pub async fn heartbeat(shared: &Arc<Shared>) -> Result<Value, ApiError> {
    let api = shared.api().ok_or_else(not_enrolled)?;
    let s = shared.clone();
    // capabilities() may talk to D-Bus (Linux), so this runs off the async runtime.
    let (caps, perms, idle, session_type, os_version) = tokio::task::spawn_blocking(move || {
        let caps = s.platform.capabilities();
        (
            caps,
            s.platform.permissions(),
            s.platform.idle_seconds(),
            s.platform.session_type(),
            os_version(&s),
        )
    })
    .await
    .map_err(|e| ApiError::Network(e.to_string()))?;
    shared.set_capabilities(caps, session_type.clone());
    let tracking = shared.track_config().track_now;
    let (app, title, domain) = if tracking {
        shared.current_window()
    } else {
        Default::default()
    };
    let (segs, shots) = shared.queue_counts();
    let body = json!({
        "agent_version": AGENT_VERSION,
        "os_version": os_version,
        "session_type": session_type,
        "permissions": perms,
        "capabilities": caps,
        "idle_seconds": idle,
        "current": {"app": app, "title": title, "domain": domain},
        "tracking": tracking,
        "queue": {"segments": segs, "screenshots": shots},
    });
    match api.call("heartbeat", &body).await {
        Ok(v) => {
            shared.apply_reply(&v);
            shared.changed();
            Ok(v)
        }
        Err(e) => {
            note_failure(shared, &e);
            Err(e)
        }
    }
}

/// The server no longer knows this computer (new enrolment code, device deleted or blocked):
/// forget the device and show the enrol screen again, keeping the server address. No restart.
pub fn reset_enrolment(shared: &Arc<Shared>) -> std::io::Result<()> {
    let old = shared.config();
    shared.set_config(AgentConfig {
        server_url: old.server_url,
        ..Default::default()
    })?;
    shared.reset_reply();
    shared.clear_notice();
    shared.changed();
    Ok(())
}

pub async fn accept_policy(shared: &Arc<Shared>) -> Result<Value, ApiError> {
    let api = shared.api().ok_or_else(not_enrolled)?;
    match api.call("accept_policy", &json!({})).await {
        Ok(v) => {
            if v.get("state").is_some() || v.get("policy").is_some() {
                shared.apply_reply(&v);
            }
            // Refresh everything (policy.accepted, buttons).
            let _ = heartbeat(shared).await;
            Ok(v)
        }
        Err(e) => {
            shared.set_notice("error", e.message());
            note_failure(shared, &e);
            Err(e)
        }
    }
}

/// `check_in`, `start_break`, `end_break`, `check_out`.
pub async fn attendance(
    shared: &Arc<Shared>,
    method: &str,
    break_type: Option<String>,
) -> Result<Value, ApiError> {
    if !ATTENDANCE_METHODS.contains(&method) {
        return Err(ApiError::Business {
            code: "unknown_action".into(),
            message: format!("Unknown action {method}"),
        });
    }
    let api = shared.api().ok_or_else(not_enrolled)?;
    let body = if method == "start_break" {
        json!({ "break_type": break_type })
    } else {
        json!({})
    };
    match api.call(method, &body).await {
        Ok(v) => {
            shared.apply_reply(&v);
            let text = v
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or("Done.")
                .to_string();
            shared.set_notice("info", text);
            shared.changed();
            // Tracking may just have stopped: let the sampler close its segment, then upload.
            let s = shared.clone();
            tokio::spawn(async move {
                let step = s.track_config().sample_step() + 1;
                tokio::time::sleep(Duration::from_secs(step)).await;
                s.wake_upload.notify_one();
            });
            Ok(v)
        }
        Err(e) => {
            shared.set_notice("error", e.message());
            note_failure(shared, &e);
            Err(e)
        }
    }
}

/// Best-effort event; failures are only logged.
pub async fn send_event(shared: &Arc<Shared>, kind: &str, details: Value) {
    let Some(api) = shared.api() else { return };
    if let Err(e) = api
        .call("event", &json!({ "type": kind, "details": details }))
        .await
    {
        eprintln!("[mdesk] event {kind} not sent: {}", e.code());
    }
}

/// Heartbeat every `config.heartbeat_seconds`, or right away when woken. Also reports start-up
/// and permission changes.
pub async fn heartbeat_loop(shared: Arc<Shared>) {
    let mut started_sent = false;
    let mut prev: Option<Permissions> = None;
    let mut last_status: Option<String> = None;
    loop {
        if shared.is_enrolled() {
            let perms = shared.platform.permissions();
            if !started_sent {
                send_event(
                    &shared,
                    "agent_started",
                    json!({"agent_version": AGENT_VERSION, "os": shared.platform.os_name(), "permissions": perms}),
                )
                .await;
                started_sent = true;
            }
            if let Some(p) = prev {
                // accessibility is informational only (contract 0.2): screen recording decides.
                if p.screen_recording != perms.screen_recording {
                    let kind = if perms.screen_recording {
                        "permission_restored"
                    } else {
                        "permission_missing"
                    };
                    send_event(&shared, kind, json!({"before": p, "now": perms})).await;
                }
            }
            prev = Some(perms);
            if let Err(e) = heartbeat(&shared).await {
                eprintln!("[mdesk] heartbeat failed: {} {}", e.code(), e.message());
            }
            let status = shared.device_status();
            if status != last_status {
                eprintln!(
                    "[mdesk] device status: {}",
                    status.as_deref().unwrap_or("unknown")
                );
                last_status = status;
            }
        } else {
            started_sent = false;
            last_status = None;
        }
        // Every 10 s until the server says Approved (or Blocked): approval needs no restart.
        let secs = crate::labels::heartbeat_interval(
            shared.device_status().as_deref(),
            shared.track_config().heartbeat_seconds,
        );
        tokio::select! {
            _ = tokio::time::sleep(Duration::from_secs(secs)) => {}
            _ = shared.wake_heartbeat.notified() => {}
        }
    }
}
