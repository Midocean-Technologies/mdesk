//! mDesk desktop agent: tray + small window for check-in / breaks / check-out, activity tracking
//! and screenshots while the server says so. See docs/AGENT_API.md for the server contract.

pub mod actions;
pub mod api;
pub mod config;
mod dev;
pub mod labels;
pub mod os;
pub mod screenshots;
pub mod state;
pub mod tracker;

use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use serde_json::Value;
use tauri::image::Image;
use tauri::menu::{IsMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, Wry};

use crate::state::Shared;

const TRAY_ID: &str = "mdesk";

/// Debug build started with `MDESK_DEV=1`: allows Quit, a custom data dir and the dev script.
pub fn dev_mode() -> bool {
    cfg!(debug_assertions) && std::env::var("MDESK_DEV").as_deref() == Ok("1")
}

type Shr<'a> = State<'a, Arc<Shared>>;

#[tauri::command]
fn get_status(shared: Shr<'_>) -> Value {
    shared.status_json()
}

#[tauri::command]
async fn enroll(shared: Shr<'_>, server_url: String, code: String) -> Result<Value, String> {
    let s = shared.inner().clone();
    actions::enroll(&s, &server_url, &code)
        .await
        .map(|_| s.status_json())
        .map_err(|e| e.message())
}

#[tauri::command]
async fn accept_policy(shared: Shr<'_>) -> Result<Value, String> {
    let s = shared.inner().clone();
    actions::accept_policy(&s)
        .await
        .map(|_| s.status_json())
        .map_err(|e| e.message())
}

#[tauri::command]
async fn attendance(
    shared: Shr<'_>,
    action: String,
    break_type: Option<String>,
) -> Result<Value, String> {
    let s = shared.inner().clone();
    actions::attendance(&s, &action, break_type)
        .await
        .map(|_| s.status_json())
        .map_err(|e| e.message())
}

#[tauri::command]
async fn refresh(shared: Shr<'_>) -> Result<Value, String> {
    let s = shared.inner().clone();
    actions::heartbeat(&s)
        .await
        .map(|_| s.status_json())
        .map_err(|e| e.message())
}

/// *Open Settings* / *Allow screenshots*: on Linux (Wayland) this takes one screenshot through
/// the portal so the desktop asks now, which can wait on the employee: run it off the UI thread.
#[tauri::command]
async fn open_permission_settings(shared: Shr<'_>) -> Result<Value, String> {
    let s = shared.inner().clone();
    let p = s.clone();
    tokio::task::spawn_blocking(move || {
        p.platform.request_screen_recording();
        p.platform.open_permission_settings();
    })
    .await
    .map_err(|e| e.to_string())?;
    s.wake_heartbeat.notify_one();
    Ok(s.status_json())
}

#[tauri::command]
fn reset_enrolment(shared: Shr<'_>) -> Result<Value, String> {
    let s = shared.inner().clone();
    actions::reset_enrolment(&s)
        .map(|_| s.status_json())
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn hide_window(app: AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.hide();
    }
}

fn show_window(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

fn str_at<'a>(v: &'a Value, path: &[&str]) -> Option<&'a str> {
    let mut cur = v;
    for p in path {
        cur = cur.get(*p)?;
    }
    cur.as_str()
}

/// One-line status for the tray.
fn tray_status_line(status: &Value) -> String {
    if !status["enrolled"].as_bool().unwrap_or(false) {
        return "mDesk · not set up".into();
    }
    let reply = &status["reply"];
    if str_at(reply, &["device_status"]).is_some_and(|s| s != "Approved") {
        return "Waiting for admin approval".into();
    }
    match str_at(reply, &["state", "status"]).unwrap_or("Not Checked In") {
        "Working" => "Working".into(),
        "On Break" => format!(
            "On break · {}",
            str_at(reply, &["state", "current_break", "break_type"]).unwrap_or("Break")
        ),
        "Checked Out" => "Checked out".into(),
        _ => "Not checked in".into(),
    }
}

fn build_tray_menu(app: &AppHandle, status: &Value, dev: bool) -> tauri::Result<Menu<Wry>> {
    let reply = &status["reply"];
    let enrolled = status["enrolled"].as_bool().unwrap_or(false);
    let approved = str_at(reply, &["device_status"]) == Some("Approved");
    let policy_ok = reply["policy"]["accepted"].as_bool().unwrap_or(true);
    let can_act = enrolled && approved && policy_ok;
    let work = str_at(reply, &["state", "status"]).unwrap_or("Not Checked In");

    let mut items: Vec<Box<dyn IsMenuItem<Wry>>> = vec![
        Box::new(MenuItem::with_id(
            app,
            "status",
            tray_status_line(status),
            false,
            None::<&str>,
        )?),
        Box::new(PredefinedMenuItem::separator(app)?),
        Box::new(MenuItem::with_id(
            app,
            "open",
            "Open mDesk",
            true,
            None::<&str>,
        )?),
    ];
    if can_act {
        match work {
            "Not Checked In" => {
                items.push(Box::new(MenuItem::with_id(
                    app,
                    "check_in",
                    "Check In",
                    true,
                    None::<&str>,
                )?));
            }
            "Working" => {
                let mut breaks: Vec<MenuItem<Wry>> = vec![];
                for b in reply["breaks"].as_array().cloned().unwrap_or_default() {
                    let Some(name) = b["break_type"].as_str() else {
                        continue;
                    };
                    let (label, enabled) = labels::break_label(&b);
                    breaks.push(MenuItem::with_id(
                        app,
                        format!("break:{name}"),
                        label,
                        enabled,
                        None::<&str>,
                    )?);
                }
                if !breaks.is_empty() {
                    let refs: Vec<&dyn IsMenuItem<Wry>> =
                        breaks.iter().map(|m| m as &dyn IsMenuItem<Wry>).collect();
                    items.push(Box::new(Submenu::with_id_and_items(
                        app,
                        "breaks",
                        "Start Break",
                        true,
                        &refs,
                    )?));
                }
                items.push(Box::new(MenuItem::with_id(
                    app,
                    "check_out",
                    "Check Out",
                    true,
                    None::<&str>,
                )?));
            }
            "On Break" => {
                items.push(Box::new(MenuItem::with_id(
                    app,
                    "end_break",
                    "End Break",
                    true,
                    None::<&str>,
                )?));
            }
            _ => {}
        }
    }
    if dev {
        items.push(Box::new(PredefinedMenuItem::separator(app)?));
        items.push(Box::new(MenuItem::with_id(
            app,
            "quit",
            "Quit (dev only)",
            true,
            None::<&str>,
        )?));
    }
    let refs: Vec<&dyn IsMenuItem<Wry>> = items.iter().map(|b| b.as_ref()).collect();
    Menu::with_items(app, &refs)
}

/// Signature of everything the tray menu depends on, to avoid rebuilding it for nothing.
fn tray_signature(status: &Value) -> String {
    let r = &status["reply"];
    format!(
        "{}|{}|{}|{}|{}|{}",
        status["enrolled"],
        r["device_status"],
        r["policy"]["accepted"],
        r["state"]["status"],
        r["state"]["current_break"]["break_type"],
        r["breaks"]
    )
}

fn on_tray_menu(app: &AppHandle, id: &str) {
    let shared = app.state::<Arc<Shared>>().inner().clone();
    let run = |method: &'static str, break_type: Option<String>| {
        let s = shared.clone();
        tauri::async_runtime::spawn(async move {
            let _ = actions::attendance(&s, method, break_type).await;
        });
    };
    match id {
        "open" => show_window(app),
        "check_in" => run("check_in", None),
        "check_out" => run("check_out", None),
        "end_break" => run("end_break", None),
        "quit" if dev_mode() => {
            let s = shared.clone();
            let handle = app.clone();
            tauri::async_runtime::spawn(async move {
                actions::send_event(
                    &s,
                    "agent_stopping",
                    serde_json::json!({"reason": "dev quit"}),
                )
                .await;
                handle.exit(0);
            });
        }
        other => {
            if let Some(name) = other.strip_prefix("break:") {
                run("start_break", Some(name.to_string()));
            }
        }
    }
}

fn data_dir(app: &AppHandle) -> PathBuf {
    if dev_mode() {
        if let Ok(d) = std::env::var("MDESK_DATA_DIR") {
            return PathBuf::from(d);
        }
    }
    app.path()
        .app_data_dir()
        .unwrap_or_else(|_| PathBuf::from(".mdesk"))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let mut context = tauri::generate_context!();
    // Dev runs with their own data folder also get their own single-instance key.
    let dev_dir = if dev_mode() {
        std::env::var("MDESK_DATA_DIR").ok()
    } else {
        None
    };
    let key = labels::instance_identifier(&context.config().identifier, dev_dir.as_deref());
    context.config_mut().identifier = key;

    let app = tauri::Builder::default()
        // Must be the first plugin: a second launch hands over to the running agent and exits.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            eprintln!("[mdesk] another launch: showing the running agent instead");
            show_window(app);
        }))
        .invoke_handler(tauri::generate_handler![
            get_status,
            enroll,
            accept_policy,
            attendance,
            refresh,
            open_permission_settings,
            reset_enrolment,
            hide_window
        ])
        .setup(|app| {
            #[cfg(target_os = "macos")]
            app.set_activation_policy(tauri::ActivationPolicy::Accessory);

            let handle = app.handle().clone();
            let dev = dev_mode();
            let dir = data_dir(&handle);
            std::fs::create_dir_all(&dir)?;
            let shared = Arc::new(Shared::new(dir, os::platform(), dev));
            app.manage(shared.clone());

            let status = shared.status_json();
            let menu = build_tray_menu(&handle, &status, dev)?;
            TrayIconBuilder::with_id(TRAY_ID)
                .icon_templated(Image::from_bytes(include_bytes!("../icons/tray.png"))?)
                .tooltip("mDesk")
                .menu(&menu)
                .show_menu_on_left_click(true)
                .on_menu_event(|app, event| on_tray_menu(app, event.id().as_ref()))
                .build(app)?;

            // Window + tray follow every state change.
            let scripted = dev && std::env::var("MDESK_DEV_SCRIPT").is_ok();
            let last_sig = Mutex::new(tray_signature(&status));
            let policy_shown = Mutex::new(false);
            let h = handle.clone();
            shared.set_on_change(Box::new(move |status: Value| {
                let _ = h.emit("status", status.clone());
                let sig = tray_signature(&status);
                let mut last = last_sig.lock().unwrap();
                if *last != sig {
                    *last = sig;
                    if let Some(tray) = h.tray_by_id(TRAY_ID) {
                        if let Ok(menu) = build_tray_menu(&h, &status, dev) {
                            let _ = tray.set_menu(Some(menu));
                        }
                        let _ = tray
                            .set_tooltip(Some(format!("mDesk · {}", tray_status_line(&status))));
                    }
                }
                // First time the policy needs accepting, bring the window up.
                if !scripted && status["reply"]["policy"]["accepted"].as_bool() == Some(false) {
                    let mut shown = policy_shown.lock().unwrap();
                    if !*shown {
                        *shown = true;
                        show_window(&h);
                    }
                }
            }));

            if !shared.is_enrolled() && !scripted {
                show_window(&handle);
            }

            tauri::async_runtime::spawn(actions::heartbeat_loop(shared.clone()));
            tauri::async_runtime::spawn(tracker::sampler_loop(shared.clone()));
            tauri::async_runtime::spawn(tracker::uploader_loop(shared.clone()));
            tauri::async_runtime::spawn(screenshots::screenshot_loop(shared.clone()));
            if scripted {
                dev::spawn_script(
                    handle.clone(),
                    shared.clone(),
                    std::env::var("MDESK_DEV_SCRIPT").unwrap_or_default(),
                );
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the window only hides it; the agent keeps running in the tray.
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(context)
        .expect("error while building the mDesk agent");

    app.run(|_app, event| match event {
        // Only an explicit exit (dev Quit, code Some) may stop the agent.
        RunEvent::ExitRequested {
            api, code: None, ..
        } => api.prevent_exit(),
        // macOS: clicking the app in Finder / Launchpad / the Dock while it runs.
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { .. } => show_window(_app),
        _ => {}
    });
}
