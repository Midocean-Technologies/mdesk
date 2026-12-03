//! Activity tracking: sample the OS every few seconds while the server says `track_now`, merge
//! samples into segments (one app/title/domain, at most 60 s), keep them in an offline queue on
//! disk and upload them in batches.

use std::collections::VecDeque;
use std::fs;
use std::io::{self, BufRead, Write};
use std::marker::PhantomData;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::api::{ApiError, Clock};
use crate::state::Shared;

/// Longest segment the server accepts.
pub const MAX_SEGMENT_SECS: i64 = 60;
/// Max segments per `activity` call.
pub const UPLOAD_BATCH: usize = 500;
/// Oldest segments are dropped beyond this many (about a week offline at 5 s samples).
pub const MAX_QUEUED_SEGMENTS: usize = 50_000;

/// The `config` block of the server's replies.
#[derive(Debug, Clone, PartialEq, Deserialize, Serialize)]
#[serde(default)]
pub struct TrackConfig {
    pub track_now: bool,
    pub tracking_mode: String,
    pub idle_threshold_seconds: u64,
    pub sample_seconds: u64,
    pub screenshot_interval_seconds: u64,
    pub heartbeat_seconds: u64,
    pub upload_seconds: u64,
    pub capture_titles: bool,
    pub capture_domains: bool,
    /// Longest side of an uploaded screenshot (server setting *Screenshot quality*).
    pub screenshot_max_side: u32,
    /// JPEG quality of an uploaded screenshot (server setting *Screenshot quality*).
    pub screenshot_quality: u8,
}

impl Default for TrackConfig {
    fn default() -> Self {
        Self {
            track_now: false,
            tracking_mode: "Check-in to Check-out".into(),
            idle_threshold_seconds: 300,
            sample_seconds: 5,
            screenshot_interval_seconds: 0,
            heartbeat_seconds: 60,
            upload_seconds: 60,
            capture_titles: true,
            capture_domains: true,
            screenshot_max_side: crate::screenshots::MAX_SIDE,
            screenshot_quality: crate::screenshots::JPEG_QUALITY,
        }
    }
}

impl TrackConfig {
    pub fn from_value(v: Option<&Value>) -> Self {
        v.and_then(|c| serde_json::from_value(c.clone()).ok())
            .unwrap_or_default()
    }

    pub fn sample_step(&self) -> u64 {
        self.sample_seconds.clamp(1, 60)
    }

    /// (longest side, JPEG quality) for screenshots, kept within safe bounds.
    pub fn shot_encoding(&self) -> (u32, u8) {
        (
            self.screenshot_max_side.clamp(640, 2560),
            self.screenshot_quality.clamp(30, 90),
        )
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Segment {
    pub id: String,
    pub start: i64,
    pub end: i64,
    pub app: String,
    pub title: String,
    pub domain: String,
    pub active_seconds: u64,
    pub idle_seconds: u64,
}

impl Segment {
    fn same_key(&self, app: &str, title: &str, domain: &str) -> bool {
        self.app == app && self.title == title && self.domain == domain
    }
}

/// Builds segments from samples. A sample at time `t` covers `[t - step, t]`.
pub struct SegmentBuilder {
    current: Option<Segment>,
    max_len: i64,
}

impl Default for SegmentBuilder {
    fn default() -> Self {
        Self::new(MAX_SEGMENT_SECS)
    }
}

impl SegmentBuilder {
    pub fn new(max_len: i64) -> Self {
        Self {
            current: None,
            max_len,
        }
    }

    /// Add one sample; returns a segment when one is complete (key changed, a gap, or 60 s).
    pub fn add_sample(
        &mut self,
        t: i64,
        step: u64,
        app: &str,
        title: &str,
        domain: &str,
        active: bool,
    ) -> Option<Segment> {
        let start = t - step as i64;
        let mut closed = None;
        let extend = match &self.current {
            Some(cur) => {
                cur.same_key(app, title, domain)
                    && (start - cur.end).abs() <= 1
                    && t - cur.start <= self.max_len
            }
            None => false,
        };
        if extend {
            let cur = self.current.as_mut().expect("checked above");
            cur.end = cur.end.max(t);
            add_time(cur, step, active);
        } else {
            closed = self.current.take();
            let mut seg = Segment {
                id: uuid::Uuid::new_v4().to_string(),
                start,
                end: t,
                app: app.to_string(),
                title: title.to_string(),
                domain: domain.to_string(),
                active_seconds: 0,
                idle_seconds: 0,
            };
            add_time(&mut seg, step, active);
            self.current = Some(seg);
        }
        if closed.is_none() {
            if let Some(cur) = &self.current {
                if cur.end - cur.start >= self.max_len {
                    closed = self.current.take();
                }
            }
        }
        closed
    }

    /// Close the open segment (tracking stopped, machine slept, …).
    pub fn flush(&mut self) -> Option<Segment> {
        self.current.take()
    }

    pub fn open_segment(&self) -> Option<&Segment> {
        self.current.as_ref()
    }
}

fn add_time(seg: &mut Segment, step: u64, active: bool) {
    if active {
        seg.active_seconds += step;
    } else {
        seg.idle_seconds += step;
    }
}

/// An append-only JSON-lines queue on disk (owner-only file), loaded into memory at start-up.
pub struct JsonlQueue<T> {
    path: PathBuf,
    items: VecDeque<T>,
    cap: usize,
    _t: PhantomData<T>,
}

impl<T: Serialize + DeserializeOwned + Clone> JsonlQueue<T> {
    pub fn open(path: PathBuf, cap: usize) -> Self {
        let mut items = VecDeque::new();
        if let Ok(f) = fs::File::open(&path) {
            for line in io::BufReader::new(f).lines().map_while(Result::ok) {
                if let Ok(item) = serde_json::from_str::<T>(&line) {
                    items.push_back(item);
                }
            }
        }
        let mut q = Self {
            path,
            items,
            cap,
            _t: PhantomData,
        };
        if q.items.len() > q.cap {
            while q.items.len() > q.cap {
                q.items.pop_front();
            }
            let _ = q.rewrite();
        }
        q
    }

    pub fn len(&self) -> usize {
        self.items.len()
    }

    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }

    pub fn push(&mut self, item: T) -> io::Result<()> {
        self.items.push_back(item.clone());
        if self.items.len() > self.cap {
            self.items.pop_front();
            return self.rewrite();
        }
        let mut f = open_append(&self.path)?;
        writeln!(
            f,
            "{}",
            serde_json::to_string(&item).map_err(io::Error::other)?
        )
    }

    pub fn peek(&self, n: usize) -> Vec<T> {
        self.items.iter().take(n).cloned().collect()
    }

    pub fn remove_front(&mut self, n: usize) -> io::Result<()> {
        for _ in 0..n.min(self.items.len()) {
            self.items.pop_front();
        }
        self.rewrite()
    }

    fn rewrite(&self) -> io::Result<()> {
        if let Some(dir) = self.path.parent() {
            fs::create_dir_all(dir)?;
        }
        let tmp = self.path.with_extension("tmp");
        {
            let mut f = crate::config::open_private(&tmp)?;
            for item in &self.items {
                writeln!(
                    f,
                    "{}",
                    serde_json::to_string(item).map_err(io::Error::other)?
                )?;
            }
        }
        fs::rename(tmp, &self.path)
    }
}

fn open_append(path: &Path) -> io::Result<fs::File> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    let mut opts = fs::OpenOptions::new();
    opts.append(true).create(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    opts.open(path)
}

/// Sample loop. Runs for the life of the app; does nothing unless enrolled and `track_now`.
pub async fn sampler_loop(shared: Arc<Shared>) {
    let mut builder = SegmentBuilder::default();
    let mut last_tick: Option<(Instant, f64)> = None;
    let mut last_locked: Option<bool> = None;
    loop {
        let step = shared.track_config().sample_step();
        tokio::time::sleep(Duration::from_secs(step)).await;
        let cfg = shared.track_config();

        // Detect sleep (gap) and the wall clock being set backwards.
        let now_inst = Instant::now();
        let wall = Clock::local_now();
        let mut gap = false;
        if let Some((pi, pw)) = last_tick {
            let mono = now_inst.duration_since(pi).as_secs_f64();
            let wall_d = wall - pw;
            gap = wall_d > step as f64 * 2.5 || mono > step as f64 * 2.5;
            if wall_d < mono - 60.0 {
                let s = shared.clone();
                let jump = (wall_d - mono).round();
                tokio::spawn(async move {
                    crate::actions::send_event(&s, "clock_changed", json!({"jump_seconds": jump}))
                        .await;
                });
            }
        }
        last_tick = Some((now_inst, wall));

        if !cfg.track_now || !shared.is_enrolled() {
            if let Some(seg) = builder.flush() {
                shared.queue_segment(seg);
            }
            shared.set_tracking(false);
            continue;
        }
        if gap {
            if let Some(seg) = builder.flush() {
                shared.queue_segment(seg);
            }
        }
        shared.set_tracking(true);

        let s = shared.clone();
        let capture_domains = cfg.capture_domains;
        let sample = tokio::task::spawn_blocking(move || {
            let idle = s.platform.idle_seconds();
            let win = s.platform.active_window().unwrap_or_default();
            let domain = if capture_domains && crate::os::is_browser(&win.app) {
                s.platform.browser_domain(&win.app)
            } else {
                None
            };
            (idle, win, domain, s.platform.session_locked())
        })
        .await;
        let Ok((idle, win, domain, locked)) = sample else {
            continue;
        };
        // Lock / unlock while tracking (only where the OS tells us: Windows today).
        if let Some(now_locked) = locked {
            if last_locked.is_some_and(|was| was != now_locked) {
                let s = shared.clone();
                let kind = if now_locked {
                    "session_locked"
                } else {
                    "session_unlocked"
                };
                tokio::spawn(async move {
                    crate::actions::send_event(&s, kind, json!({})).await;
                });
            }
            last_locked = Some(now_locked);
        }

        let active = idle.map(|i| i < cfg.idle_threshold_seconds).unwrap_or(true);
        let app = if win.app.is_empty() {
            "(unknown)".to_string()
        } else {
            win.app.clone()
        };
        let title = if cfg.capture_titles {
            win.title.clone()
        } else {
            String::new()
        };
        let domain = domain.unwrap_or_default();
        let t = shared.clock.now_secs();
        if let Some(seg) = builder.add_sample(t, step, &app, &title, &domain, active) {
            shared.queue_segment(seg);
        }
        shared.count_activity(active);
        shared.set_current(win, &domain, idle);
    }
}

/// Upload loop for segments and screenshots, with exponential back-off while offline.
pub async fn uploader_loop(shared: Arc<Shared>) {
    let mut backoff: u64 = 0;
    loop {
        let wait = if backoff > 0 {
            backoff
        } else {
            shared.track_config().upload_seconds.clamp(5, 600)
        };
        tokio::select! {
            _ = tokio::time::sleep(Duration::from_secs(wait)) => {}
            _ = shared.wake_upload.notified() => {}
        }
        if !shared.is_enrolled() || !shared.device_approved() {
            continue;
        }
        let Some(api) = shared.api() else { continue };

        let mut failed = false;
        loop {
            let batch = shared.segments_peek(UPLOAD_BATCH);
            if batch.is_empty() {
                break;
            }
            match api.call("activity", &json!({ "segments": batch })).await {
                Ok(_) => {
                    shared.segments_remove(batch.len());
                }
                Err(e) if e.is_retryable() || matches!(e, ApiError::Auth { .. }) => {
                    eprintln!("[mdesk] activity upload postponed: {}", e.code());
                    failed = true;
                    break;
                }
                Err(e) => {
                    // The server refused this data for good (e.g. bad payload): drop it.
                    eprintln!(
                        "[mdesk] activity batch dropped: {} {}",
                        e.code(),
                        e.message()
                    );
                    shared.segments_remove(batch.len());
                }
            }
        }
        if !failed {
            failed = !crate::screenshots::upload_pending(&shared, &api).await;
        }
        backoff = if failed {
            (backoff * 2).clamp(30, 300)
        } else {
            0
        };
        shared.changed();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn merges_same_window() {
        let mut b = SegmentBuilder::default();
        assert!(b.add_sample(1005, 5, "Code", "a.rs", "", true).is_none());
        assert!(b.add_sample(1010, 5, "Code", "a.rs", "", true).is_none());
        assert!(b.add_sample(1015, 5, "Code", "a.rs", "", false).is_none());
        let s = b.open_segment().unwrap();
        assert_eq!((s.start, s.end), (1000, 1015));
        assert_eq!((s.active_seconds, s.idle_seconds), (10, 5));
    }

    #[test]
    fn closes_on_change() {
        let mut b = SegmentBuilder::default();
        b.add_sample(1005, 5, "Code", "a.rs", "", true);
        b.add_sample(1010, 5, "Code", "a.rs", "", true);
        let closed = b
            .add_sample(1015, 5, "Google Chrome", "GitHub", "github.com", true)
            .unwrap();
        assert_eq!(
            (closed.start, closed.end, closed.active_seconds),
            (1000, 1010, 10)
        );
        let open = b.open_segment().unwrap();
        assert_eq!(
            (open.start, open.end, open.domain.as_str()),
            (1010, 1015, "github.com")
        );
        // a different title is a different segment too
        assert!(b
            .add_sample(1020, 5, "Google Chrome", "Docs", "github.com", true)
            .is_some());
    }

    #[test]
    fn caps_at_sixty_seconds() {
        let mut b = SegmentBuilder::default();
        let mut closed = vec![];
        for i in 1..=25 {
            if let Some(s) = b.add_sample(1000 + i * 5, 5, "Code", "x", "", true) {
                closed.push(s);
            }
        }
        // 25 samples x 5 s = 125 s → two full 60 s segments + one open 5 s segment
        assert_eq!(closed.len(), 2);
        for s in &closed {
            assert_eq!(s.end - s.start, 60);
            assert_eq!(s.active_seconds + s.idle_seconds, 60);
        }
        assert_eq!(closed[0].end, closed[1].start);
        assert_eq!(
            b.open_segment().unwrap().end - b.open_segment().unwrap().start,
            5
        );
        assert_ne!(closed[0].id, closed[1].id);
    }

    #[test]
    fn gap_starts_new_segment() {
        let mut b = SegmentBuilder::default();
        b.add_sample(1005, 5, "Code", "x", "", true);
        let closed = b.add_sample(1100, 5, "Code", "x", "", true).unwrap();
        assert_eq!(closed.end, 1005);
        assert_eq!(b.open_segment().unwrap().start, 1095);
        assert!(b.flush().is_some());
        assert!(b.flush().is_none());
    }

    #[test]
    fn queue_persists() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("segments.jsonl");
        let seg = |i: i64| Segment {
            id: format!("id-{i}"),
            start: i,
            end: i + 5,
            app: "Code".into(),
            title: String::new(),
            domain: String::new(),
            active_seconds: 5,
            idle_seconds: 0,
        };
        {
            let mut q = JsonlQueue::<Segment>::open(path.clone(), 3);
            for i in 0..5 {
                q.push(seg(i)).unwrap();
            }
            assert_eq!(q.len(), 3);
            assert_eq!(q.peek(1)[0].id, "id-2");
        }
        let mut q = JsonlQueue::<Segment>::open(path.clone(), 3);
        assert_eq!(
            q.peek(10).iter().map(|s| s.id.clone()).collect::<Vec<_>>(),
            ["id-2", "id-3", "id-4"]
        );
        q.remove_front(2).unwrap();
        let q = JsonlQueue::<Segment>::open(path, 3);
        assert_eq!(q.len(), 1);
        assert_eq!(q.peek(1)[0].id, "id-4");
    }

    #[test]
    fn config_defaults() {
        let c = TrackConfig::from_value(Some(&json!({"track_now": true, "sample_seconds": 0})));
        assert!(c.track_now);
        assert_eq!(c.sample_step(), 1);
        assert_eq!(c.idle_threshold_seconds, 300);
        assert!(!TrackConfig::from_value(None).track_now);
        // Screenshot encoding: server values, clamped; older servers send none.
        assert_eq!(TrackConfig::from_value(None).shot_encoding(), (1920, 60));
        let c = TrackConfig::from_value(Some(
            &json!({"screenshot_max_side": 1600, "screenshot_quality": 55}),
        ));
        assert_eq!(c.shot_encoding(), (1600, 55));
        let c = TrackConfig::from_value(Some(
            &json!({"screenshot_max_side": 100, "screenshot_quality": 5}),
        ));
        assert_eq!(c.shot_encoding(), (640, 30));
    }
}
