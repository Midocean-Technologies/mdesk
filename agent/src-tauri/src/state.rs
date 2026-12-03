//! State shared by the UI commands, the tray and the background loops.

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Mutex, RwLock};

use serde_json::{json, Value};
use tokio::sync::Notify;

use crate::api::{ApiClient, Clock, Credentials, AGENT_VERSION};
use crate::config::AgentConfig;
use crate::os::{ActiveWindow, Capabilities, Permissions, Platform};
use crate::tracker::{JsonlQueue, Segment, TrackConfig, MAX_QUEUED_SEGMENTS};

#[derive(Debug, Clone)]
pub struct Notice {
    pub kind: &'static str, // "info" | "error"
    pub text: String,
    pub at: f64,
}

type ChangeHook = Box<dyn Fn(Value) + Send + Sync>;

pub struct Shared {
    pub data_dir: PathBuf,
    pub platform: Box<dyn Platform>,
    pub clock: Clock,
    pub dev: bool,
    /// Dev only (`MDESK_NO_PROMPT=1`): never trigger OS permission prompts (automated runs).
    pub no_prompt: bool,
    /// Dev only (`MDESK_FAKE_SCREEN=1`): use a generated image instead of capturing the screen.
    pub fake_screen: bool,
    cfg: RwLock<AgentConfig>,
    reply: RwLock<Option<Value>>,
    track: RwLock<TrackConfig>,
    last_sync: RwLock<Option<f64>>,
    connection: RwLock<Option<(String, String)>>,
    notice: RwLock<Option<Notice>>,
    current: RwLock<(ActiveWindow, String, Option<u64>)>,
    capabilities: RwLock<Option<Capabilities>>,
    session_type: RwLock<String>,
    tracking: AtomicBool,
    segments: Mutex<JsonlQueue<Segment>>,
    active_samples: AtomicU64,
    total_samples: AtomicU64,
    pub wake_heartbeat: Notify,
    pub wake_upload: Notify,
    on_change: RwLock<Option<ChangeHook>>,
}

impl Shared {
    pub fn new(data_dir: PathBuf, platform: Box<dyn Platform>, dev: bool) -> Self {
        let cfg = AgentConfig::load(&data_dir);
        let segments = JsonlQueue::open(data_dir.join("segments.jsonl"), MAX_QUEUED_SEGMENTS);
        Self {
            data_dir,
            platform,
            clock: Clock::default(),
            dev,
            no_prompt: dev && std::env::var("MDESK_NO_PROMPT").as_deref() == Ok("1"),
            fake_screen: dev && std::env::var("MDESK_FAKE_SCREEN").as_deref() == Ok("1"),
            cfg: RwLock::new(cfg),
            reply: RwLock::new(None),
            track: RwLock::new(TrackConfig::default()),
            last_sync: RwLock::new(None),
            connection: RwLock::new(None),
            notice: RwLock::new(None),
            current: RwLock::new((ActiveWindow::default(), String::new(), None)),
            capabilities: RwLock::new(None),
            session_type: RwLock::new(String::new()),
            tracking: AtomicBool::new(false),
            segments: Mutex::new(segments),
            active_samples: AtomicU64::new(0),
            total_samples: AtomicU64::new(0),
            wake_heartbeat: Notify::new(),
            wake_upload: Notify::new(),
            on_change: RwLock::new(None),
        }
    }

    pub fn set_on_change(&self, hook: ChangeHook) {
        *self.on_change.write().unwrap() = Some(hook);
    }

    /// Tell the window and the tray that something changed.
    pub fn changed(&self) {
        let status = self.status_json();
        if let Some(hook) = self.on_change.read().unwrap().as_ref() {
            hook(status);
        }
    }

    // ----- enrolment ---------------------------------------------------------------------------

    pub fn config(&self) -> AgentConfig {
        self.cfg.read().unwrap().clone()
    }

    pub fn set_config(&self, cfg: AgentConfig) -> std::io::Result<()> {
        cfg.save(&self.data_dir)?;
        *self.cfg.write().unwrap() = cfg;
        Ok(())
    }

    pub fn is_enrolled(&self) -> bool {
        self.cfg.read().unwrap().is_enrolled()
    }

    pub fn api(&self) -> Option<ApiClient> {
        let c = self.cfg.read().unwrap();
        let (Some(url), Some(device), Some(secret)) = (&c.server_url, &c.device, &c.secret) else {
            return None;
        };
        Some(ApiClient::new(
            url,
            Some(Credentials {
                device: device.clone(),
                secret: secret.clone(),
            }),
            self.clock.clone(),
            self.platform.os_name(),
        ))
    }

    /// Unauthenticated client for `enroll`.
    pub fn anonymous_api(&self, url: &str) -> ApiClient {
        ApiClient::new(url, None, self.clock.clone(), self.platform.os_name())
    }

    // ----- server replies ----------------------------------------------------------------------

    /// Merge a heartbeat-shaped reply into the last known one and take its `config`.
    pub fn apply_reply(&self, v: &Value) {
        {
            let mut r = self.reply.write().unwrap();
            let mut merged = r.clone().unwrap_or_else(|| json!({}));
            if let (Some(m), Some(new)) = (merged.as_object_mut(), v.as_object()) {
                for (k, val) in new {
                    if k != "ok" {
                        m.insert(k.clone(), val.clone());
                    }
                }
            }
            *r = Some(merged);
        }
        let mut track = TrackConfig::from_value(self.reply_field("config").as_ref());
        if !self.device_approved() {
            track.track_now = false;
        }
        *self.track.write().unwrap() = track;
        *self.last_sync.write().unwrap() = Some(Clock::local_now());
        *self.connection.write().unwrap() = None;
    }

    /// Forget the last server reply (new enrolment): nothing from the old device may leak into
    /// the new one, e.g. a stale `config.track_now`.
    pub fn reset_reply(&self) {
        *self.reply.write().unwrap() = None;
        *self.track.write().unwrap() = TrackConfig::default();
        *self.connection.write().unwrap() = None;
    }

    pub fn device_status(&self) -> Option<String> {
        self.reply_field("device_status")
            .and_then(|v| v.as_str().map(str::to_string))
    }

    /// The server said this computer must enrol again (unknown device / secret removed /
    /// blocked).
    pub fn needs_reenrolment(&self) -> bool {
        matches!(
            self.connection
                .read()
                .unwrap()
                .as_ref()
                .map(|(c, _)| c.as_str()),
            Some("auth_failed") | Some("device_revoked")
        )
    }

    pub fn set_capabilities(&self, caps: Capabilities, session_type: String) {
        *self.capabilities.write().unwrap() = Some(caps);
        *self.session_type.write().unwrap() = session_type;
    }

    pub fn reply_field(&self, key: &str) -> Option<Value> {
        self.reply
            .read()
            .unwrap()
            .as_ref()
            .and_then(|r| r.get(key))
            .cloned()
    }

    pub fn device_approved(&self) -> bool {
        self.device_status().as_deref() == Some("Approved")
    }

    pub fn work_status(&self) -> String {
        self.reply_field("state")
            .and_then(|s| s.get("status").and_then(Value::as_str).map(str::to_string))
            .unwrap_or_else(|| "Not Checked In".into())
    }

    pub fn track_config(&self) -> TrackConfig {
        self.track.read().unwrap().clone()
    }

    /// Stop tracking until the server says otherwise (e.g. device revoked).
    pub fn stop_tracking(&self) {
        self.track.write().unwrap().track_now = false;
    }

    pub fn set_connection_error(&self, code: String, message: String) {
        *self.connection.write().unwrap() = Some((code, message));
    }

    pub fn set_notice(&self, kind: &'static str, text: impl Into<String>) {
        *self.notice.write().unwrap() = Some(Notice {
            kind,
            text: text.into(),
            at: Clock::local_now(),
        });
    }

    pub fn clear_notice(&self) {
        *self.notice.write().unwrap() = None;
    }

    // ----- tracking ----------------------------------------------------------------------------

    pub fn set_tracking(&self, on: bool) {
        self.tracking.store(on, Ordering::Relaxed);
    }

    pub fn set_current(&self, win: ActiveWindow, domain: &str, idle: Option<u64>) {
        *self.current.write().unwrap() = (win, domain.to_string(), idle);
    }

    /// (app, title, domain) of the latest sample.
    pub fn current_window(&self) -> (String, String, String) {
        let c = self.current.read().unwrap();
        (c.0.app.clone(), c.0.title.clone(), c.1.clone())
    }

    pub fn count_activity(&self, active: bool) {
        self.total_samples.fetch_add(1, Ordering::Relaxed);
        if active {
            self.active_samples.fetch_add(1, Ordering::Relaxed);
        }
    }

    /// Share of active samples since the previous screenshot (0–100), then reset.
    pub fn take_activity_pct(&self) -> u32 {
        let total = self.total_samples.swap(0, Ordering::Relaxed);
        let active = self.active_samples.swap(0, Ordering::Relaxed);
        (active * 100).checked_div(total).unwrap_or(0) as u32
    }

    pub fn queue_segment(&self, seg: Segment) {
        if let Err(e) = self.segments.lock().unwrap().push(seg) {
            eprintln!("[mdesk] segment not queued: {e}");
        }
    }

    pub fn segments_peek(&self, n: usize) -> Vec<Segment> {
        self.segments.lock().unwrap().peek(n)
    }

    pub fn segments_remove(&self, n: usize) {
        if let Err(e) = self.segments.lock().unwrap().remove_front(n) {
            eprintln!("[mdesk] segment queue not rewritten: {e}");
        }
    }

    pub fn queue_counts(&self) -> (usize, usize) {
        let segs = self.segments.lock().unwrap().len();
        let shots =
            crate::screenshots::count_pending(&crate::screenshots::shots_dir(&self.data_dir));
        (segs, shots)
    }

    // ----- UI ----------------------------------------------------------------------------------

    /// Everything the window needs to draw itself.
    pub fn status_json(&self) -> Value {
        let cfg = self.config();
        let (segs, shots) = self.queue_counts();
        let perms: Permissions = self.platform.permissions();
        let connection = self.connection.read().unwrap().clone();
        let notice = self.notice.read().unwrap().clone();
        json!({
            "enrolled": cfg.is_enrolled(),
            "server_url": cfg.server_url,
            "device": cfg.device,
            "employee_name": cfg.employee_name,
            "agent_version": AGENT_VERSION,
            "os": self.platform.os_name(),
            "session_type": self.session_type.read().unwrap().clone(),
            "capabilities": *self.capabilities.read().unwrap(),
            "needs_reenrolment": self.needs_reenrolment(),
            "reply": *self.reply.read().unwrap(),
            "server_offset": self.clock.offset(),
            "last_sync": *self.last_sync.read().unwrap(),
            "connection": connection.map(|(code, message)| json!({"code": code, "message": message})),
            "notice": notice.map(|n| json!({"kind": n.kind, "text": n.text, "at": n.at})),
            "permissions": perms,
            "tracking": self.tracking.load(Ordering::Relaxed),
            "queue": {"segments": segs, "screenshots": shots},
            "dev": self.dev,
        })
    }
}
