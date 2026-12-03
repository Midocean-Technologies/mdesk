//! Dev-only scripted run (debug build + `MDESK_DEV=1` + `MDESK_DEV_SCRIPT`), used for the
//! end-to-end test against `dev/mock_server.py`. It calls the same actions as the window.
//!
//! Steps are separated by `;`: `enroll <url> <code>`, `accept`, `heartbeat`, `check_in`,
//! `start_break <type>`, `end_break`, `check_out`, `wait <seconds>`, `flush`, `status`,
//! `breaks` (the tray's break labels), `exit`.

use std::sync::Arc;
use std::time::Duration;

use serde_json::Value;
use tauri::AppHandle;

use crate::actions;
use crate::api::ApiError;
use crate::state::Shared;

fn describe(v: &Value) -> String {
    format!(
        "status={} track_now={} message={}",
        v["state"]["status"],
        v["config"]["track_now"],
        v.get("message").unwrap_or(&Value::Null)
    )
}

fn err(e: ApiError) -> String {
    format!("{}: {}", e.code(), e.message())
}

pub fn spawn_script(app: AppHandle, shared: Arc<Shared>, script: String) {
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(Duration::from_millis(500)).await;
        for step in script.split(';').map(str::trim).filter(|s| !s.is_empty()) {
            let p: Vec<&str> = step.split_whitespace().collect();
            let arg = |i: usize| p.get(i).copied().unwrap_or("").to_string();
            let res: Result<String, String> = match p[0] {
                "enroll" => actions::enroll(&shared, &arg(1), &arg(2))
                    .await
                    .map(|v| {
                        format!(
                            "device={} device_status={}",
                            v["device"], v["device_status"]
                        )
                    })
                    .map_err(err),
                "accept" => actions::accept_policy(&shared)
                    .await
                    .map(|_| {
                        format!(
                            "policy accepted={}",
                            shared.status_json()["reply"]["policy"]["accepted"]
                        )
                    })
                    .map_err(err),
                "heartbeat" => actions::heartbeat(&shared)
                    .await
                    .map(|v| describe(&v))
                    .map_err(err),
                "check_in" | "end_break" | "check_out" => actions::attendance(&shared, p[0], None)
                    .await
                    .map(|v| describe(&v))
                    .map_err(err),
                "start_break" => actions::attendance(&shared, "start_break", Some(arg(1)))
                    .await
                    .map(|v| describe(&v))
                    .map_err(err),
                "wait" => {
                    let secs: u64 = arg(1).parse().unwrap_or(1);
                    tokio::time::sleep(Duration::from_secs(secs)).await;
                    Ok(format!("waited {secs}s"))
                }
                "flush" => {
                    let mut left = (0, 0);
                    for _ in 0..30 {
                        shared.wake_upload.notify_one();
                        tokio::time::sleep(Duration::from_secs(1)).await;
                        left = shared.queue_counts();
                        if left == (0, 0) {
                            break;
                        }
                    }
                    Ok(format!(
                        "queue after flush: segments={} screenshots={}",
                        left.0, left.1
                    ))
                }
                "breaks" => {
                    let labels: Vec<String> = shared
                        .reply_field("breaks")
                        .and_then(|b| b.as_array().cloned())
                        .unwrap_or_default()
                        .iter()
                        .map(|b| {
                            let (label, on) = crate::labels::break_label(b);
                            format!("{label}{}", if on { "" } else { " [off]" })
                        })
                        .collect();
                    Ok(labels.join(" | "))
                }
                "status" => {
                    let s = shared.status_json();
                    Ok(format!(
                        "device_status={} work={} tracking={} capabilities={} warnings={} permissions={} queue={} offset={:.1}s connection={}",
                        s["reply"]["device_status"],
                        s["reply"]["state"]["status"],
                        s["tracking"],
                        s["capabilities"],
                        s["reply"]["monitoring"]["warnings"],
                        s["permissions"],
                        s["queue"],
                        s["server_offset"],
                        s["connection"]
                    ))
                }
                "exit" => {
                    actions::send_event(
                        &shared,
                        "agent_stopping",
                        serde_json::json!({"reason": "dev script"}),
                    )
                    .await;
                    eprintln!("[dev-script] exit");
                    app.exit(0);
                    return;
                }
                other => Err(format!("unknown step {other}")),
            };
            // Never print the enrolment code.
            let shown = if p[0] == "enroll" {
                format!("enroll {} ****", arg(1))
            } else {
                step.to_string()
            };
            match res {
                Ok(s) => eprintln!("[dev-script] {shown} -> ok: {s}"),
                Err(e) => eprintln!("[dev-script] {shown} -> ERROR {e}"),
            }
        }
    });
}
