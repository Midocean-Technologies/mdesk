//! Windows: Win32 for idle time, the foreground window and machine facts; UI Automation for the
//! browser's address bar (domain only); `xcap` takes the screenshots (no permission needed).
//!
//! Compile-checked from macOS (`x86_64-pc-windows-gnu`); run-tested only through CI so far.

use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};

use windows::core::{BSTR, PCWSTR, PWSTR};
use windows::Win32::Foundation::{CloseHandle, HWND};
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED,
};
use windows::Win32::System::Registry::{
    RegGetValueW, HKEY_LOCAL_MACHINE, RRF_RT_REG_SZ, RRF_SUBKEY_WOW6464KEY,
};
use windows::Win32::System::StationsAndDesktops::{
    CloseDesktop, GetUserObjectInformationW, OpenInputDesktop, DESKTOP_ACCESS_FLAGS,
    DESKTOP_CONTROL_FLAGS, DESKTOP_READOBJECTS, UOI_NAME,
};
use windows::Win32::System::SystemInformation::GetTickCount;
use windows::Win32::System::Threading::{
    OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows::Win32::System::Variant::VARIANT;
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationValuePattern, TreeScope_Descendants,
    UIA_ControlTypePropertyId, UIA_EditControlTypeId, UIA_ValuePatternId,
};
use windows::Win32::UI::Input::KeyboardAndMouse::{GetLastInputInfo, LASTINPUTINFO};
use windows::Win32::UI::WindowsAndMessaging::{
    GetForegroundWindow, GetWindowTextLengthW, GetWindowTextW, GetWindowThreadProcessId,
};

use super::{
    domain_from_address_bar, hash_machine_id, known_app_name, ActiveWindow, Permissions, Platform,
};

/// Reuse a browser domain for the same window + title for this long.
const DOMAIN_CACHE: Duration = Duration::from_secs(30);
/// UI Automation can hang on a busy browser: give up after this.
const UIA_TIMEOUT: Duration = Duration::from_millis(1500);

/// (hwnd, title, when, domain) of the last address-bar lookup.
type DomainCache = Option<(isize, String, Instant, Option<String>)>;

#[derive(Default)]
pub struct WindowsPlatform {
    domain_cache: Mutex<DomainCache>,
    /// A UI Automation lookup still running (possibly hung): don't start another.
    uia_busy: Arc<AtomicBool>,
}

/// The foreground window: handle, title and executable path.
struct Foreground {
    hwnd: isize,
    title: String,
    exe: Option<String>,
}

fn foreground() -> Option<Foreground> {
    unsafe {
        let hwnd = GetForegroundWindow();
        if hwnd.0.is_null() {
            return None;
        }
        let len = GetWindowTextLengthW(hwnd);
        let mut buf = vec![0u16; (len.max(0) as usize) + 1];
        let n = GetWindowTextW(hwnd, &mut buf);
        let title = String::from_utf16_lossy(&buf[..n.max(0) as usize]);

        let mut pid = 0u32;
        GetWindowThreadProcessId(hwnd, Some(&mut pid));
        let exe = if pid == 0 { None } else { process_image(pid) };
        Some(Foreground {
            hwnd: hwnd.0 as isize,
            title,
            exe,
        })
    }
}

/// Full path of a process's executable (works for most processes without admin rights).
fn process_image(pid: u32) -> Option<String> {
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid).ok()?;
        let mut buf = vec![0u16; 1024];
        let mut size = buf.len() as u32;
        let res = QueryFullProcessImageNameW(
            handle,
            PROCESS_NAME_WIN32,
            PWSTR(buf.as_mut_ptr()),
            &mut size,
        );
        let _ = CloseHandle(handle);
        res.ok()?;
        Some(String::from_utf16_lossy(&buf[..size as usize]))
    }
}

/// App name shown to managers: a friendly name for well-known programs, else the exe name.
/// UWP apps all run inside ApplicationFrameHost, so their window title is the better name.
fn app_name(exe: Option<&str>, title: &str) -> String {
    let Some(exe) = exe else {
        return String::new();
    };
    if let Some(name) = known_app_name(exe) {
        return name.to_string();
    }
    let file = exe.rsplit(['\\', '/']).next().unwrap_or(exe);
    let stem = file
        .strip_suffix(".exe")
        .or_else(|| file.strip_suffix(".EXE"))
        .unwrap_or(file);
    if stem.eq_ignore_ascii_case("ApplicationFrameHost") && !title.is_empty() {
        return title.to_string();
    }
    stem.to_string()
}

/// A REG_SZ value from HKLM (64-bit view).
fn reg_string(subkey: &str, value: &str) -> Option<String> {
    let sub: Vec<u16> = subkey.encode_utf16().chain(Some(0)).collect();
    let val: Vec<u16> = value.encode_utf16().chain(Some(0)).collect();
    let mut buf = vec![0u16; 512];
    let mut size = (buf.len() * 2) as u32;
    unsafe {
        let err = RegGetValueW(
            HKEY_LOCAL_MACHINE,
            PCWSTR(sub.as_ptr()),
            PCWSTR(val.as_ptr()),
            RRF_RT_REG_SZ | RRF_SUBKEY_WOW6464KEY,
            None,
            Some(buf.as_mut_ptr() as *mut c_void),
            Some(&mut size),
        );
        if err.is_err() {
            return None;
        }
    }
    let chars = (size as usize / 2).min(buf.len());
    let s = String::from_utf16_lossy(&buf[..chars]);
    let s = s.trim_end_matches('\0').trim().to_string();
    (!s.is_empty()).then_some(s)
}

/// Text of the first Edit control under the browser window (Chrome/Edge omnibox, Firefox URL bar).
fn address_bar_text(hwnd: isize) -> Option<String> {
    unsafe {
        let inited = CoInitializeEx(None, COINIT_MULTITHREADED).is_ok();
        let result = (|| -> windows::core::Result<String> {
            let uia: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)?;
            let root = uia.ElementFromHandle(HWND(hwnd as *mut c_void))?;
            let cond = uia.CreatePropertyCondition(
                UIA_ControlTypePropertyId,
                &VARIANT::from(UIA_EditControlTypeId.0),
            )?;
            let edit = root.FindFirst(TreeScope_Descendants, &cond)?;
            let pattern: IUIAutomationValuePattern =
                edit.GetCurrentPatternAs(UIA_ValuePatternId)?;
            let value: BSTR = pattern.CurrentValue()?;
            Ok(value.to_string())
        })();
        if inited {
            CoUninitialize();
        }
        result.ok()
    }
}

impl Platform for WindowsPlatform {
    fn os_name(&self) -> &'static str {
        "windows"
    }

    fn os_version(&self) -> String {
        let key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion";
        let mut product = reg_string(key, "ProductName").unwrap_or_else(|| "Windows".into());
        let build = reg_string(key, "CurrentBuildNumber").unwrap_or_default();
        // Windows 11 still reports "Windows 10" in ProductName; build 22000+ is Windows 11.
        if build.parse::<u32>().unwrap_or(0) >= 22000 {
            product = product.replace("Windows 10", "Windows 11");
        }
        let display = reg_string(key, "DisplayVersion").unwrap_or_default();
        let mut v = product;
        if !display.is_empty() {
            v.push(' ');
            v.push_str(&display);
        }
        if !build.is_empty() {
            v.push_str(&format!(" (build {build})"));
        }
        v
    }

    fn session_type(&self) -> String {
        "windows".into()
    }

    fn hostname(&self) -> String {
        std::env::var("COMPUTERNAME").unwrap_or_else(|_| "Windows PC".into())
    }

    fn machine_id(&self) -> String {
        let raw = reg_string(r"SOFTWARE\Microsoft\Cryptography", "MachineGuid")
            .unwrap_or_else(|| self.hostname());
        hash_machine_id(&raw)
    }

    fn idle_seconds(&self) -> Option<u64> {
        let mut info = LASTINPUTINFO {
            cbSize: std::mem::size_of::<LASTINPUTINFO>() as u32,
            dwTime: 0,
        };
        unsafe {
            if !GetLastInputInfo(&mut info).as_bool() {
                return None;
            }
            // Both are milliseconds since boot (32-bit, wrapping every ~49 days).
            Some(u64::from(GetTickCount().wrapping_sub(info.dwTime)) / 1000)
        }
    }

    fn active_window(&self) -> Option<ActiveWindow> {
        let fg = foreground()?;
        Some(ActiveWindow {
            app: app_name(fg.exe.as_deref(), &fg.title),
            title: fg.title,
        })
    }

    fn browser_domain(&self, app: &str) -> Option<String> {
        if app.eq_ignore_ascii_case("Safari") {
            return None;
        }
        let fg = foreground()?;
        if let Ok(cache) = self.domain_cache.lock() {
            if let Some((h, t, at, d)) = cache.as_ref() {
                if *h == fg.hwnd && *t == fg.title && at.elapsed() < DOMAIN_CACHE {
                    return d.clone();
                }
            }
        }
        if self.uia_busy.swap(true, Ordering::SeqCst) {
            return None; // a previous lookup is still stuck
        }
        let (tx, rx) = mpsc::channel();
        let busy = self.uia_busy.clone();
        let hwnd = fg.hwnd;
        std::thread::spawn(move || {
            let text = address_bar_text(hwnd);
            busy.store(false, Ordering::SeqCst);
            let _ = tx.send(text);
        });
        let domain = rx
            .recv_timeout(UIA_TIMEOUT)
            .ok()
            .flatten()
            .and_then(|t| domain_from_address_bar(&t));
        if let Ok(mut cache) = self.domain_cache.lock() {
            *cache = Some((fg.hwnd, fg.title, Instant::now(), domain.clone()));
        }
        domain
    }

    fn permissions(&self) -> Permissions {
        // Windows needs no user-granted permission for screenshots or window titles.
        Permissions {
            screen_recording: true,
            accessibility: true,
        }
    }

    fn request_screen_recording(&self) {}

    fn open_permission_settings(&self) {}

    /// Locked (or on the secure desktop) when the input desktop isn't "Default".
    fn session_locked(&self) -> Option<bool> {
        unsafe {
            let Ok(desk) = OpenInputDesktop(
                DESKTOP_CONTROL_FLAGS(0),
                false,
                DESKTOP_ACCESS_FLAGS(DESKTOP_READOBJECTS.0),
            ) else {
                // The Winlogon desktop can't be opened by a user process: locked.
                return Some(true);
            };
            let mut buf = [0u16; 64];
            let mut needed = 0u32;
            let ok = GetUserObjectInformationW(
                windows::Win32::Foundation::HANDLE(desk.0),
                UOI_NAME,
                Some(buf.as_mut_ptr() as *mut c_void),
                (buf.len() * 2) as u32,
                Some(&mut needed),
            )
            .is_ok();
            let _ = CloseDesktop(desk);
            if !ok {
                return None;
            }
            let end = buf.iter().position(|c| *c == 0).unwrap_or(buf.len());
            let name = String::from_utf16_lossy(&buf[..end]);
            Some(!name.eq_ignore_ascii_case("Default"))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names() {
        assert_eq!(
            app_name(
                Some(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                "x"
            ),
            "Google Chrome"
        );
        assert_eq!(app_name(Some(r"C:\Tools\SomeTool.exe"), "x"), "SomeTool");
        assert_eq!(
            app_name(
                Some(r"C:\Windows\System32\ApplicationFrameHost.exe"),
                "Calculator"
            ),
            "Calculator"
        );
        assert_eq!(app_name(None, "x"), "");
    }

    #[test]
    fn facts_do_not_panic() {
        let p = WindowsPlatform::default();
        assert!(p.os_version().starts_with("Windows"));
        assert_eq!(p.machine_id().len(), 32);
        let _ = p.idle_seconds();
        let _ = p.active_window();
        let _ = p.session_locked();
    }
}
