#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::OpenOptions;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

const API: &str = "http://127.0.0.1:18765";
const PORT: u16 = 18765;
const RELAY_PORT: u16 = 17890;
const CONTROLLER_PORT: u16 = 19090;
const CREATE_NO_WINDOW: u32 = 0x08000000;

/// 由本壳启动的后端进程；退出时用来等待 / 兜底强杀。
static BACKEND_CHILD: Mutex<Option<Child>> = Mutex::new(None);
/// 本壳是否启动过后端（区分“自启”与“启动时已存在”两条清理路径）。
static BACKEND_OWNED: AtomicBool = AtomicBool::new(false);
/// cleanup 幂等：ExitRequested 与 Exit 都会触发，只真正执行一次。
static CLEANUP_DONE: AtomicBool = AtomicBool::new(false);
static CLEANUP_LOCK: Mutex<()> = Mutex::new(());

fn log(s: &str) {
    let path = log_path();
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let line = format!("[{}] {}\n", now(), s);
    if let Ok(mut f) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
    {
        let _ = f.write_all(line.as_bytes());
        let _ = f.flush();
    }
}

fn now() -> String {
    // 不做本地时区换算，只用于事件相对顺序
    format!("{:?}", std::time::SystemTime::now())
}

fn log_path() -> PathBuf {
    project_root().join("logs").join("app.log")
}

fn main() {
    std::panic::set_hook(Box::new(|info| {
        log(&format!("PANIC: {}", info));
    }));
    log("=== app start ===");
    log(&format!("exe = {:?}", std::env::current_exe()));
    log(&format!("project root = {:?}", project_root()));

    let ready = ensure_backend(Duration::from_secs(15));
    log(&format!("backend ready = {}", ready));

    let app = tauri::Builder::default()
        .setup(|app| {
            // 直接用本地服务作为页面源：同源，避免 tauri:// 跨域与 CSP 折腾
            let win = tauri::WebviewWindowBuilder::new(
                app,
                "main",
                tauri::WebviewUrl::External(API.parse().expect("valid api url")),
            )
            .title("Sirocco · 主机加速器")
            .inner_size(1280.0, 820.0)
            .min_inner_size(1080.0, 700.0)
            .center()
            .build();
            match win {
                Ok(_) => log("window created"),
                Err(e) => log(&format!("window create failed: {:?}", e)),
            }
            Ok(())
        })
        .build(tauri::generate_context!());
    match app {
        Ok(app) => {
            log("running app loop");
            // 关最后一个窗口 -> 运行时会同步回调 RunEvent::ExitRequested（code=None），
            // 回调返回后才退出事件循环并触发 RunEvent::Exit。两处都调 cleanup，靠幂等兜底。
            // 不调用 api.prevent_exit()，不阻止退出；cleanup 阻塞主线程直到清理完成。
            app.run(|_app, event| match event {
                tauri::RunEvent::ExitRequested { .. } => cleanup("ExitRequested"),
                tauri::RunEvent::Exit => cleanup("Exit"),
                _ => {}
            });
            log("app loop exited");
        }
        Err(e) => {
            log(&format!("builder failed: {:?}", e));
            cleanup("builder-failed");
        }
    }
    // 最后一道保险：任何绕过 RunEvent 的返回路径也保证清理（幂等）。
    cleanup("main-end");
}

fn tcp_open(port: u16) -> bool {
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(250)).is_ok()
}

fn port_open() -> bool {
    tcp_open(PORT)
}

/// 手写最小 HTTP/1.1 POST（不引入 reqwest）。成功仅当状态行是 200，
/// 返回 "HTTP/1.1 200 OK {body}" 之类的短摘要；失败返回错误描述。
fn http_post(path: &str, body: &str, timeout: Duration) -> Result<String, String> {
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], PORT));
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_millis(500))
        .map_err(|e| format!("connect: {}", e))?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let req = format!(
        "POST {} HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        path,
        PORT,
        body.len(),
        body
    );
    stream
        .write_all(req.as_bytes())
        .map_err(|e| format!("write: {}", e))?;
    let _ = stream.flush();
    let mut buf: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 1024];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buf.extend_from_slice(&chunk[..n]);
                if buf.len() >= 16 * 1024 {
                    break;
                }
            }
            Err(e) => {
                // 读超时：已经收到响应就接受（服务器可能是先回包再慢慢关连接）
                if matches!(
                    e.kind(),
                    std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut
                ) {
                    break;
                }
                if buf.is_empty() {
                    return Err(format!("read: {}", e));
                }
                break;
            }
        }
    }
    if buf.is_empty() {
        return Err(format!("empty response within {:?}", timeout));
    }
    let text = String::from_utf8_lossy(&buf);
    let status_line = text.lines().next().unwrap_or("").trim().to_string();
    let body_part = text
        .split("\r\n\r\n")
        .nth(1)
        .unwrap_or("")
        .trim()
        .to_string();
    if status_line.contains(" 200") {
        Ok(format!("{} {}", status_line, body_part))
    } else {
        Err(format!("bad status: {}", status_line))
    }
}

/// 退出清理（幂等）：停组件 -> 停后端 -> 兜底 sirocco.py stop。
fn cleanup(reason: &str) {
    let _guard = CLEANUP_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    if CLEANUP_DONE.load(Ordering::SeqCst) {
        log(&format!("cleanup: skip (trigger={}, already done)", reason));
        return;
    }
    log(&format!("cleanup: start (trigger={})", reason));
    let root = project_root();

    // 1) 先礼貌请求后端：停 mihomo/relay/dhcp 并关闭 HTTP 服务后自行退出。
    let was_open = port_open();
    let mut shutdown_ok = false;
    if was_open {
        match http_post("/api/shutdown", "{}", Duration::from_millis(1500)) {
            Ok(resp) => {
                shutdown_ok = true;
                log(&format!("cleanup: POST /api/shutdown ok ({})", resp));
            }
            Err(e) => log(&format!("cleanup: POST /api/shutdown failed: {}", e)),
        }
    } else {
        log("cleanup: port 18765 not open at cleanup start (backend unreachable)");
    }

    let child = BACKEND_CHILD
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .take();
    let mut need_fallback = !shutdown_ok;

    if let Some(mut child) = child {
        let pid = child.id();
        log(&format!(
            "cleanup: backend child owned by shell, pid={}",
            pid
        ));
        // /api/shutdown 成功时最多等 6s；失败/不可达时只给 1s，然后走兜底强杀。
        let wait_budget = if shutdown_ok {
            Duration::from_secs(6)
        } else {
            Duration::from_secs(1)
        };
        let wait_start = Instant::now();
        let deadline = wait_start + wait_budget;
        let mut exited = false;
        loop {
            match child.try_wait() {
                Ok(Some(status)) => {
                    exited = true;
                    log(&format!(
                        "cleanup: backend child exited code={:?} after {}ms",
                        status.code(),
                        wait_start.elapsed().as_millis()
                    ));
                    break;
                }
                Ok(None) => {
                    if Instant::now() >= deadline {
                        break;
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
                Err(e) => {
                    log(&format!("cleanup: backend child try_wait error: {}", e));
                    break;
                }
            }
        }
        if !exited {
            log(&format!(
                "cleanup: backend child pid={} still alive after {}ms; trying POST /api/action stop",
                pid,
                wait_start.elapsed().as_millis()
            ));
            if port_open() {
                match http_post("/api/action", "{\"action\":\"stop\"}", Duration::from_millis(1500))
                {
                    Ok(resp) => log(&format!("cleanup: POST /api/action stop ok ({})", resp)),
                    Err(e) => log(&format!("cleanup: POST /api/action stop failed: {}", e)),
                }
            } else {
                log("cleanup: port 18765 not open, skip POST /api/action stop");
            }
            match child.kill() {
                Ok(()) => log(&format!("cleanup: backend child pid={} killed", pid)),
                Err(e) => log(&format!("cleanup: backend child kill failed: {}", e)),
            }
            match child.wait() {
                Ok(status) => log(&format!(
                    "cleanup: backend child reaped code={:?}",
                    status.code()
                )),
                Err(e) => log(&format!("cleanup: backend child wait failed: {}", e)),
            }
            need_fallback = true;
        }
    } else if BACKEND_OWNED.load(Ordering::SeqCst) {
        log("cleanup: backend was spawned by shell but no child handle (already consumed)");
        need_fallback = true;
    } else {
        log("cleanup: backend not owned by this shell (pre-existing); no child to wait/kill");
        if shutdown_ok {
            // 非自启：统一调 /api/shutdown 后不杀进程，只短暂确认端口关闭用于日志。
            let deadline = Instant::now() + Duration::from_secs(3);
            let mut closed = false;
            while Instant::now() < deadline {
                if !port_open() {
                    closed = true;
                    break;
                }
                std::thread::sleep(Duration::from_millis(100));
            }
            if closed {
                log("cleanup: pre-existing backend port 18765 closed");
            } else {
                log("cleanup: pre-existing backend port 18765 still open after 3s (will exit on its own)");
            }
        }
    }

    // 2) 兜底：/api/shutdown 失败、后端不可达、或自启 Child 最终被强杀时，
    //    用 CREATE_NO_WINDOW 跑 sirocco.py stop，确保 mihomo/relay/dhcp 不残留。
    if need_fallback {
        log("cleanup: fallback stop starting (sirocco.py stop)");
        let ok = run_fallback_stop(&root);
        log(&format!("cleanup: fallback stop finished ok={}", ok));
    } else {
        log("cleanup: fallback stop skipped (shutdown handled)");
    }

    log(&format!(
        "cleanup: final ports open 18765={} 17890={} 19090={}",
        tcp_open(PORT),
        tcp_open(RELAY_PORT),
        tcp_open(CONTROLLER_PORT)
    ));
    CLEANUP_DONE.store(true, Ordering::SeqCst);
    log("cleanup: done");
}

/// Python 解释器候选：优先用随包内置运行时（<root>/runtime/python），没有就回退 PATH。
/// 安装版 / 便携版自带运行时，用户机器不需要装 Python；源码开发机仍走系统 Python。
fn python_candidates(root: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    for name in ["pythonw.exe", "python.exe"] {
        let p = root.join("runtime").join("python").join(name);
        if p.exists() {
            out.push(p);
        }
    }
    for name in ["pythonw.exe", "python.exe"] {
        out.push(PathBuf::from(name));
    }
    out
}

/// 兜底执行 sirocco.py stop（无控制台窗口）；最多等 10s，超时则杀掉这个 stop 进程。
fn run_fallback_stop(root: &Path) -> bool {
    let script = root.join("sirocco.py");
    if !script.exists() {
        log(&format!(
            "cleanup: fallback stop skipped, sirocco.py not found at {:?}",
            script
        ));
        return false;
    }
    for exe in python_candidates(root) {
        let mut cmd = Command::new(&exe);
        cmd.arg(&script)
            .arg("stop")
            .current_dir(root)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        match cmd.spawn() {
            Ok(mut child) => {
                log(&format!(
                    "cleanup: fallback stop spawned {} pid={}",
                    exe.display(),
                    child.id()
                ));
                let start = Instant::now();
                let deadline = start + Duration::from_secs(10);
                loop {
                    match child.try_wait() {
                        Ok(Some(status)) => {
                            log(&format!(
                                "cleanup: fallback stop exited code={:?} after {}ms",
                                status.code(),
                                start.elapsed().as_millis()
                            ));
                            return status.success();
                        }
                        Ok(None) => {
                            if Instant::now() >= deadline {
                                log("cleanup: fallback stop timed out after 10s, killing");
                                let _ = child.kill();
                                let _ = child.wait();
                                return false;
                            }
                            std::thread::sleep(Duration::from_millis(100));
                        }
                        Err(e) => {
                            log(&format!("cleanup: fallback stop try_wait error: {}", e));
                            return false;
                        }
                    }
                }
            }
            Err(e) => log(&format!("cleanup: fallback stop spawn {} failed: {}", exe.display(), e)),
        }
    }
    false
}

fn ensure_backend(budget: Duration) -> bool {
    if port_open() {
        log("backend already running (pre-existing, not spawned by shell)");
        return true;
    }
    let root = project_root();
    let script = root.join("sirocco.py");
    if !script.exists() {
        log("sirocco.py not found next to exe");
    } else {
        for exe in python_candidates(&root) {
            let mut cmd = Command::new(&exe);
            cmd.arg(&script)
                .arg("serve")
                .arg("--port")
                .arg(PORT.to_string())
                .current_dir(&root)
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                cmd.creation_flags(CREATE_NO_WINDOW); // CREATE_NO_WINDOW
            }
            match cmd.spawn() {
                Ok(child) => {
                    let pid = child.id();
                    // 保存 Child 供退出清理时等待/兜底强杀；只启动一个后端
                    *BACKEND_CHILD.lock().unwrap_or_else(|e| e.into_inner()) = Some(child);
                    BACKEND_OWNED.store(true, Ordering::SeqCst);
                    log(&format!("spawned {} pid={}", exe.display(), pid));
                    break; // 一个就够，别把 python 也拉起来当第二个后端
                }
                Err(e) => log(&format!("spawn {} failed: {:?}", exe.display(), e)),
            }
        }
    }
    let deadline = Instant::now() + budget;
    while Instant::now() < deadline {
        if port_open() {
            log("backend came up");
            return true;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    log("backend never came up");
    false
}

fn project_root() -> PathBuf {
    let mut dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|p| p.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."));
    for _ in 0..8 {
        if dir.join("sirocco.py").exists() {
            return dir;
        }
        match dir.parent() {
            Some(p) => dir = p.to_path_buf(),
            None => break,
        }
    }
    PathBuf::from(".")
}
