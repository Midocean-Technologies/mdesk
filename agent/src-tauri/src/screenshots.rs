//! Screenshots: one capture at a random moment inside each interval while tracking, all
//! monitors, resized to at most 1920 px and JPEG-encoded. Files wait in `shots/` until uploaded.

use std::fs;
use std::io::Cursor;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use base64::Engine;
use image::codecs::jpeg::JpegEncoder;
use image::{imageops, DynamicImage, RgbaImage};
use rand::{Rng, SeedableRng};
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::api::{ApiClient, ApiError};
use crate::state::Shared;

pub const MAX_SIDE: u32 = 1920;
pub const JPEG_QUALITY: u8 = 60;
pub const MAX_QUEUED: usize = 200;
const PER_ROUND: usize = 10;
const MAX_UPLOAD_BYTES: usize = 4 * 1024 * 1024;

/// Picks one random moment inside each `interval`-long window (aligned to the clock).
#[derive(Debug, Default)]
pub struct ShotScheduler {
    interval: u64,
    window_start: i64,
    target: i64,
    taken: bool,
}

impl ShotScheduler {
    pub fn reset(&mut self) {
        *self = Self::default();
    }

    /// `true` once per window when `now` reaches the window's random moment. When tracking starts
    /// part-way through a window, the moment is drawn from what is left of it.
    pub fn due<R: Rng>(&mut self, now: i64, interval: u64, rng: &mut R) -> bool {
        if interval == 0 {
            self.reset();
            return false;
        }
        let iv = interval as i64;
        let ws = now - now.rem_euclid(iv);
        if interval != self.interval || ws != self.window_start {
            self.interval = interval;
            self.window_start = ws;
            self.taken = false;
            let from = now.max(ws);
            let left = (ws + iv - from).max(1);
            self.target = from + rng.gen_range(0..left);
        }
        if !self.taken && now >= self.target {
            self.taken = true;
            return true;
        }
        false
    }

    pub fn target(&self) -> i64 {
        self.target
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ShotMeta {
    pub id: String,
    pub taken_at: i64,
    pub monitor: u32,
    pub app: String,
    pub title: String,
    pub domain: String,
    pub activity_pct: u32,
}

/// Resize so the longest side is at most `max_side`, drop alpha, encode JPEG.
pub fn encode_jpeg(img: &RgbaImage, max_side: u32, quality: u8) -> Vec<u8> {
    let (w, h) = img.dimensions();
    let longest = w.max(h).max(1);
    let rgba = if longest > max_side {
        let scale = max_side as f64 / longest as f64;
        let nw = ((w as f64 * scale).round() as u32).max(1);
        let nh = ((h as f64 * scale).round() as u32).max(1);
        imageops::resize(img, nw, nh, imageops::FilterType::Triangle)
    } else {
        img.clone()
    };
    let rgb = DynamicImage::ImageRgba8(rgba).to_rgb8();
    let mut out = Cursor::new(Vec::new());
    JpegEncoder::new_with_quality(&mut out, quality)
        .encode_image(&rgb)
        .expect("JPEG encoding of an in-memory RGB image");
    out.into_inner()
}

pub fn shots_dir(data_dir: &Path) -> PathBuf {
    data_dir.join("shots")
}

/// Pending screenshots, oldest first.
pub fn pending(dir: &Path) -> Vec<ShotMeta> {
    let mut metas: Vec<ShotMeta> = fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|e| e.path().extension().is_some_and(|x| x == "json"))
        .filter_map(|e| fs::read(e.path()).ok())
        .filter_map(|b| serde_json::from_slice(&b).ok())
        .collect();
    metas.sort_by_key(|m| (m.taken_at, m.monitor));
    metas
}

pub fn count_pending(dir: &Path) -> usize {
    fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|e| e.path().extension().is_some_and(|x| x == "json"))
        .count()
}

fn remove(dir: &Path, id: &str) {
    let _ = fs::remove_file(dir.join(format!("{id}.jpg")));
    let _ = fs::remove_file(dir.join(format!("{id}.json")));
}

fn save(dir: &Path, meta: &ShotMeta, jpeg: &[u8]) -> std::io::Result<()> {
    fs::create_dir_all(dir)?;
    let mut f = crate::config::open_private(&dir.join(format!("{}.jpg", meta.id)))?;
    std::io::Write::write_all(&mut f, jpeg)?;
    let mut m = crate::config::open_private(&dir.join(format!("{}.json", meta.id)))?;
    std::io::Write::write_all(&mut m, &serde_json::to_vec(meta)?)?;
    // Keep the queue bounded: drop the oldest.
    let all = pending(dir);
    if all.len() > MAX_QUEUED {
        for old in &all[..all.len() - MAX_QUEUED] {
            remove(dir, &old.id);
        }
    }
    Ok(())
}

/// Capture every monitor (blocking; call from `spawn_blocking`).
fn capture_all(max_side: u32, quality: u8) -> Result<Vec<(u32, Vec<u8>)>, String> {
    let monitors = xcap::Monitor::all().map_err(|e| e.to_string())?;
    let mut out = vec![];
    for (i, m) in monitors.iter().enumerate() {
        match m.capture_image() {
            Ok(img) => out.push((i as u32, encode_jpeg(&img, max_side, quality))),
            Err(e) => eprintln!("[mdesk] monitor {i} capture failed: {e}"),
        }
    }
    if out.is_empty() {
        Err("no monitor could be captured".into())
    } else {
        Ok(out)
    }
}

/// Dev only: a generated 2560×1440 image standing in for monitor 0.
fn fake_capture(max_side: u32, quality: u8) -> Result<Vec<(u32, Vec<u8>)>, String> {
    let img = RgbaImage::from_fn(2560, 1440, |x, y| {
        image::Rgba([(x % 256) as u8, (y % 256) as u8, 160, 255])
    });
    Ok(vec![(0, encode_jpeg(&img, max_side, quality))])
}

enum Shot {
    NoPermission,
    Locked,
    Taken(Result<Vec<(u32, Vec<u8>)>, String>),
}

pub async fn screenshot_loop(shared: Arc<Shared>) {
    let mut sched = ShotScheduler::default();
    let mut rng = rand::rngs::StdRng::from_entropy();
    loop {
        tokio::time::sleep(Duration::from_secs(2)).await;
        let cfg = shared.track_config();
        if !cfg.track_now || cfg.screenshot_interval_seconds == 0 || !shared.is_enrolled() {
            sched.reset();
            continue;
        }
        let now = shared.clock.now_secs();
        if !sched.due(now, cfg.screenshot_interval_seconds, &mut rng) {
            continue;
        }
        // Permission, lock state and the capture itself may block (D-Bus / portal on Linux).
        let (max_side, quality) = cfg.shot_encoding();
        let fake = shared.fake_screen;
        let s = shared.clone();
        let outcome = tokio::task::spawn_blocking(move || {
            if fake {
                return Shot::Taken(fake_capture(max_side, quality));
            }
            if !s.platform.can_capture_screen() {
                return Shot::NoPermission;
            }
            if s.platform.session_locked() == Some(true) {
                return Shot::Locked; // only the lock screen would be captured
            }
            Shot::Taken(match s.platform.capture_screens() {
                // Wayland portal: one image of the whole desktop.
                Some(Ok(images)) => Ok(images
                    .iter()
                    .enumerate()
                    .map(|(i, img)| (i as u32, encode_jpeg(img, max_side, quality)))
                    .collect()),
                Some(Err(e)) => Err(e),
                None => objc_pool(move || capture_all(max_side, quality)),
            })
        })
        .await;
        let shots = match outcome {
            Ok(Shot::NoPermission) => {
                // macOS: ask once per launch. Wayland: the employee re-asks from the window
                // (Allow screenshots), never automatically. The server shows the missing
                // permission either way.
                if !shared.no_prompt && shared.platform.os_name() == "macos" {
                    shared.platform.request_screen_recording();
                }
                eprintln!("[mdesk] screenshot skipped: screen recording permission missing");
                continue;
            }
            Ok(Shot::Locked) => continue,
            Ok(Shot::Taken(r)) => Ok(r),
            Err(e) => Err(e),
        };
        let activity_pct = shared.take_activity_pct();
        let (app, title, domain) = shared.current_window();
        let title = if cfg.capture_titles {
            title
        } else {
            String::new()
        };
        let dir = shots_dir(&shared.data_dir);
        match shots {
            Ok(Ok(list)) => {
                for (monitor, jpeg) in list {
                    let meta = ShotMeta {
                        id: uuid::Uuid::new_v4().to_string(),
                        taken_at: now,
                        monitor,
                        app: app.clone(),
                        title: title.clone(),
                        domain: domain.clone(),
                        activity_pct,
                    };
                    if let Err(e) = save(&dir, &meta, &jpeg) {
                        eprintln!("[mdesk] screenshot not saved: {e}");
                    }
                }
                shared.wake_upload.notify_one();
                shared.changed();
            }
            Ok(Err(e)) => eprintln!("[mdesk] screenshot failed: {e}"),
            Err(e) => eprintln!("[mdesk] screenshot task failed: {e}"),
        }
    }
}

#[cfg(target_os = "macos")]
fn objc_pool<T>(f: impl FnOnce() -> T) -> T {
    objc2::rc::autoreleasepool(|_| f())
}

#[cfg(not(target_os = "macos"))]
fn objc_pool<T>(f: impl FnOnce() -> T) -> T {
    f()
}

/// Upload queued screenshots (a few per round). Returns `false` when the server was unreachable.
pub async fn upload_pending(shared: &Shared, api: &ApiClient) -> bool {
    let dir = shots_dir(&shared.data_dir);
    for meta in pending(&dir).into_iter().take(PER_ROUND) {
        let Ok(jpeg) = fs::read(dir.join(format!("{}.jpg", meta.id))) else {
            remove(&dir, &meta.id);
            continue;
        };
        let image = base64::engine::general_purpose::STANDARD.encode(&jpeg);
        if image.len() > MAX_UPLOAD_BYTES {
            eprintln!("[mdesk] screenshot {} too large, dropped", meta.id);
            remove(&dir, &meta.id);
            continue;
        }
        let body = json!({
            "id": meta.id, "taken_at": meta.taken_at, "monitor": meta.monitor,
            "app": meta.app, "title": meta.title, "domain": meta.domain,
            "activity_pct": meta.activity_pct, "image": image,
        });
        match api.call("screenshot", &body).await {
            Ok(_) => remove(&dir, &meta.id),
            Err(e) if e.is_retryable() || matches!(e, ApiError::Auth { .. }) => {
                eprintln!("[mdesk] screenshot upload postponed: {}", e.code());
                return false;
            }
            Err(e) => {
                // screenshots_disabled, not_tracking, too_large: the server won't take it.
                eprintln!("[mdesk] screenshot {} refused: {}", meta.id, e.code());
                remove(&dir, &meta.id);
            }
        }
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_shot_per_window_at_random_moment() {
        let mut rng = rand::rngs::StdRng::seed_from_u64(7);
        let mut s = ShotScheduler::default();
        let mut taken = vec![];
        for now in 6000..9000 {
            if s.due(now, 600, &mut rng) {
                taken.push(now);
            }
        }
        // windows [6000,6600) [6600,7200) … [8400,9000) → 5 shots, one per window
        assert_eq!(taken.len(), 5);
        for (i, t) in taken.iter().enumerate() {
            let ws = 6000 + i as i64 * 600;
            assert!(*t >= ws && *t < ws + 600, "{t} not in window {ws}");
        }
        // not all at the same offset
        let offsets: Vec<i64> = taken.iter().map(|t| t % 600).collect();
        assert!(offsets.windows(2).any(|w| w[0] != w[1]));
    }

    #[test]
    fn late_start_uses_rest_of_window() {
        let mut rng = rand::rngs::StdRng::seed_from_u64(1);
        let mut s = ShotScheduler::default();
        assert!(!s.due(6590, 600, &mut rng) || s.target() >= 6590);
        assert!(s.target() >= 6590 && s.target() < 6600);
        assert!(!ShotScheduler::default().due(100, 0, &mut rng));
    }

    #[test]
    fn jpeg_is_resized() {
        let img = RgbaImage::from_pixel(3840, 2160, image::Rgba([10, 120, 200, 255]));
        let jpeg = encode_jpeg(&img, MAX_SIDE, JPEG_QUALITY);
        assert_eq!(&jpeg[..2], &[0xFF, 0xD8]);
        let back = image::load_from_memory(&jpeg).unwrap();
        assert_eq!((back.width(), back.height()), (1920, 1080));

        let small = RgbaImage::from_pixel(800, 600, image::Rgba([0, 0, 0, 255]));
        let back = image::load_from_memory(&encode_jpeg(&small, MAX_SIDE, JPEG_QUALITY)).unwrap();
        assert_eq!((back.width(), back.height()), (800, 600));
    }

    #[test]
    fn queue_on_disk() {
        let dir = tempfile::tempdir().unwrap();
        for i in 0..3 {
            let meta = ShotMeta {
                id: format!("s{i}"),
                taken_at: 100 - i,
                monitor: 0,
                app: "Code".into(),
                title: String::new(),
                domain: String::new(),
                activity_pct: 50,
            };
            save(dir.path(), &meta, b"\xFF\xD8jpeg").unwrap();
        }
        let p = pending(dir.path());
        assert_eq!(
            p.iter().map(|m| m.id.as_str()).collect::<Vec<_>>(),
            ["s2", "s1", "s0"]
        );
        remove(dir.path(), "s1");
        assert_eq!(count_pending(dir.path()), 2);
    }
}
