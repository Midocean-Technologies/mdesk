//! Signed client for the mDesk server (see docs/AGENT_API.md).
//!
//! * Every call is a JSON `POST` to `{server}/api/method/mdesk.api.agent.<method>`.
//! * Authenticated calls carry `X-MDesk-Device`, `X-MDesk-Timestamp` and
//!   `X-MDesk-Signature = hex(HMAC-SHA256(secret, "{ts}\n{method}\n{raw_body}"))`.
//! * The agent keeps `offset = server_time - local_time` and uses server-corrected time for the
//!   timestamp header and for every timestamp it sends.

use std::sync::atomic::{AtomicI64, Ordering};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use hmac::{Hmac, Mac};
use serde_json::Value;
use sha2::Sha256;

pub const AGENT_VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Debug, Clone, PartialEq)]
pub enum ApiError {
    /// Server not reachable (DNS, TLS, timeout…). Retry later.
    Network(String),
    /// Unexpected HTTP reply (404 for an unknown method, 5xx, non-JSON…).
    Http { status: u16, body: String },
    /// HTTP 401 from the server: `auth_failed`, `device_revoked`, `clock_skew`.
    Auth { code: String, message: String },
    /// `ok: false` with a business error code (`outside_network`, `break_limit`, …).
    Business { code: String, message: String },
}

impl ApiError {
    pub fn code(&self) -> String {
        match self {
            ApiError::Network(_) => "offline".into(),
            ApiError::Http { status, .. } => format!("http_{status}"),
            ApiError::Auth { code, .. } | ApiError::Business { code, .. } => code.clone(),
        }
    }

    /// Text that can be shown to the employee.
    pub fn message(&self) -> String {
        match self {
            ApiError::Network(_) => {
                "Can't reach the mDesk server. Check your internet connection.".into()
            }
            ApiError::Http { status, .. } if *status == 404 => {
                "The mDesk server doesn't answer this request. Check the server address.".into()
            }
            ApiError::Http { status, .. } => {
                format!("The mDesk server returned an error (HTTP {status}).")
            }
            ApiError::Auth { message, .. } | ApiError::Business { message, .. } => message.clone(),
        }
    }

    /// Worth retrying the same request later (queued uploads).
    pub fn is_retryable(&self) -> bool {
        match self {
            ApiError::Network(_) => true,
            ApiError::Http { status, .. } => *status >= 500 || *status == 429 || *status == 404,
            ApiError::Auth { code, .. } => code == "clock_skew",
            ApiError::Business { .. } => false,
        }
    }
}

/// Server-corrected clock shared by every part of the agent.
#[derive(Clone, Default)]
pub struct Clock {
    offset_ms: Arc<AtomicI64>,
}

impl Clock {
    pub fn local_now() -> f64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs_f64())
            .unwrap_or(0.0)
    }

    /// Seconds `server - local`.
    pub fn offset(&self) -> f64 {
        self.offset_ms.load(Ordering::Relaxed) as f64 / 1000.0
    }

    pub fn set_offset(&self, secs: f64) {
        self.offset_ms
            .store((secs * 1000.0).round() as i64, Ordering::Relaxed);
    }

    /// Server-corrected unix time.
    pub fn now(&self) -> f64 {
        Self::local_now() + self.offset()
    }

    pub fn now_secs(&self) -> i64 {
        self.now().floor() as i64
    }

    /// Record a reply's `server_time`; the server stamped it roughly half-way through the call.
    pub fn observe(&self, server_time: f64, sent_local: f64, recv_local: f64) {
        if server_time > 0.0 {
            self.set_offset(server_time - (sent_local + recv_local) / 2.0);
        }
    }
}

/// The exact bytes that are signed.
pub fn signing_string(ts: i64, method: &str, body: &[u8]) -> Vec<u8> {
    let mut s = format!("{ts}\n{method}\n").into_bytes();
    s.extend_from_slice(body);
    s
}

/// Lowercase hex HMAC-SHA256. The key is the secret string exactly as `enroll` returned it.
pub fn sign(secret: &str, ts: i64, method: &str, body: &[u8]) -> String {
    let mut mac =
        Hmac::<Sha256>::new_from_slice(secret.as_bytes()).expect("HMAC takes any key length");
    mac.update(&signing_string(ts, method, body));
    hex::encode(mac.finalize().into_bytes())
}

#[derive(Debug, Clone)]
pub struct Credentials {
    pub device: String,
    pub secret: String,
}

#[derive(Clone)]
pub struct ApiClient {
    http: reqwest::Client,
    base: String,
    creds: Option<Credentials>,
    clock: Clock,
}

impl ApiClient {
    pub fn new(base: &str, creds: Option<Credentials>, clock: Clock, os_name: &str) -> Self {
        let http = reqwest::Client::builder()
            .user_agent(format!("mDesk-Agent/{AGENT_VERSION} ({os_name})"))
            .connect_timeout(Duration::from_secs(10))
            .timeout(Duration::from_secs(30))
            .build()
            .expect("reqwest client");
        Self {
            http,
            base: base.trim_end_matches('/').to_string(),
            creds,
            clock,
        }
    }

    pub fn url(&self, method: &str) -> String {
        format!("{}/api/method/mdesk.api.agent.{method}", self.base)
    }

    /// Call a method. On `clock_skew` the offset is corrected from the reply and the call is
    /// retried once with a fresh signature.
    pub async fn call(&self, method: &str, body: &Value) -> Result<Value, ApiError> {
        let raw = serde_json::to_vec(body).map_err(|e| ApiError::Network(e.to_string()))?;
        match self.send(method, &raw).await {
            Err(ApiError::Auth { code, .. }) if code == "clock_skew" => {
                self.send(method, &raw).await
            }
            other => other,
        }
    }

    async fn send(&self, method: &str, raw: &[u8]) -> Result<Value, ApiError> {
        let mut req = self
            .http
            .post(self.url(method))
            .header(reqwest::header::CONTENT_TYPE, "application/json")
            .header(reqwest::header::ACCEPT, "application/json");
        if let Some(c) = &self.creds {
            let ts = self.clock.now_secs();
            req = req
                .header("X-MDesk-Device", &c.device)
                .header("X-MDesk-Timestamp", ts.to_string())
                .header("X-MDesk-Signature", sign(&c.secret, ts, method, raw));
        }
        let sent = Clock::local_now();
        let resp = req
            .body(raw.to_vec())
            .send()
            .await
            .map_err(|e| ApiError::Network(e.to_string()))?;
        let status = resp.status().as_u16();
        let text = resp
            .text()
            .await
            .map_err(|e| ApiError::Network(e.to_string()))?;
        let recv = Clock::local_now();
        let (server_time, result) = parse_reply(status, &text);
        if let Some(st) = server_time {
            self.clock.observe(st, sent, recv);
        }
        result
    }
}

/// Turn an HTTP reply into the contract's `message` payload or an [`ApiError`].
/// Also returns `server_time` when present (even on errors) so the clock can be corrected.
pub fn parse_reply(status: u16, text: &str) -> (Option<f64>, Result<Value, ApiError>) {
    let json: Option<Value> = serde_json::from_str(text).ok();
    let msg = json
        .as_ref()
        .and_then(|v| v.get("message"))
        .filter(|m| m.is_object())
        .cloned();
    let server_time = msg
        .as_ref()
        .and_then(|m| m.get("server_time"))
        .and_then(Value::as_f64);

    if let Some(m) = msg {
        if let Some(ok) = m.get("ok").and_then(Value::as_bool) {
            if ok && status < 400 {
                return (server_time, Ok(m));
            }
            let err = m.get("error").cloned().unwrap_or(Value::Null);
            let code = err
                .get("code")
                .and_then(Value::as_str)
                .unwrap_or("error")
                .to_string();
            let message = err
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or("The mDesk server refused the request.")
                .to_string();
            let e = if status == 401 || status == 403 {
                ApiError::Auth { code, message }
            } else {
                ApiError::Business { code, message }
            };
            return (server_time, Err(e));
        }
    }

    let e = if status == 401 || status == 403 {
        ApiError::Auth {
            code: "auth_failed".into(),
            message: "This computer is not recognised by the mDesk server.".into(),
        }
    } else {
        ApiError::Http {
            status,
            body: text.chars().take(300).collect(),
        }
    };
    (server_time, Err(e))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn signing_string_format() {
        let s = signing_string(1764570000, "heartbeat", br#"{"a":1}"#);
        assert_eq!(s, b"1764570000\nheartbeat\n{\"a\":1}".to_vec());
        assert_eq!(
            signing_string(5, "check_in", b""),
            b"5\ncheck_in\n".to_vec()
        );
    }

    #[test]
    fn hmac_known_vector() {
        assert_eq!(
            sign("s3cret", 1764570000, "heartbeat", br#"{"a":1}"#),
            REFERENCE_HMAC
        );
    }

    // python3 -c 'import hmac,hashlib;print(hmac.new(b"s3cret",b"1764570000\nheartbeat\n{\"a\":1}",hashlib.sha256).hexdigest())'
    const REFERENCE_HMAC: &str = "3bcc88e80b64930475f15ba046b7a7f58581431ae45f9f6aac3c1b3d38fafbd1";

    #[test]
    fn clock_offset() {
        let c = Clock::default();
        assert_eq!(c.offset(), 0.0);
        // server is 900 s ahead; the call took 0.2 s
        let sent = 1000.0;
        let recv = 1000.2;
        c.observe(1900.1, sent, recv);
        assert!((c.offset() - 900.0).abs() < 0.001);
        let local = Clock::local_now();
        assert!((c.now() - (local + 900.0)).abs() < 1.0);
        c.observe(0.0, sent, recv); // ignored
        assert!((c.offset() - 900.0).abs() < 0.001);
        c.set_offset(-30.5);
        assert!((c.offset() + 30.5).abs() < 0.001);
    }

    #[test]
    fn replies() {
        let ok =
            r#"{"message":{"ok":true,"server_time":1764570000.5,"state":{"status":"Working"}}}"#;
        let (st, r) = parse_reply(200, ok);
        assert_eq!(st, Some(1764570000.5));
        assert_eq!(r.unwrap()["state"]["status"], json!("Working"));

        let biz = r#"{"message":{"ok":false,"server_time":1.0,"error":{"code":"outside_network","message":"Not on office network"}}}"#;
        let (_, r) = parse_reply(200, biz);
        assert_eq!(
            r.unwrap_err(),
            ApiError::Business {
                code: "outside_network".into(),
                message: "Not on office network".into()
            }
        );

        let skew = r#"{"message":{"ok":false,"server_time":99.0,"error":{"code":"clock_skew","message":"Clock"}}}"#;
        let (st, r) = parse_reply(401, skew);
        assert_eq!(st, Some(99.0));
        assert_eq!(r.clone().unwrap_err().code(), "clock_skew");
        assert!(r.unwrap_err().is_retryable());

        let (_, r) = parse_reply(404, "<html>not found</html>");
        assert!(matches!(r.unwrap_err(), ApiError::Http { status: 404, .. }));

        let (_, r) = parse_reply(403, r#"{"exc_type":"PermissionError"}"#);
        assert_eq!(r.unwrap_err().code(), "auth_failed");
    }

    #[test]
    fn urls() {
        let c = ApiClient::new("http://x.localhost:8004/", None, Clock::default(), "macos");
        assert_eq!(
            c.url("heartbeat"),
            "http://x.localhost:8004/api/method/mdesk.api.agent.heartbeat"
        );
    }
}
