//! vault-watcher: watch an Obsidian vault on the host and ask the MCP server to re-index.
//!
//! Why this runs on the host and not in Docker: on Windows, file-change events do not
//! cross the bind mount into a Linux container, so a watcher inside the container never
//! hears about edits. The server still reads the files through the mount; this tool only
//! supplies the "something changed" signal.

use std::env;
use std::io::{BufRead, BufReader, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::Path;
use std::process;
use std::sync::mpsc::{channel, RecvTimeoutError};
use std::thread::sleep;
use std::time::{Duration, Instant};

use notify::{Event, EventKind, RecommendedWatcher, RecursiveMode, Watcher};

const DEFAULT_URL: &str = "http://localhost:8000/reindex";
const DEFAULT_DEBOUNCE_MS: u64 = 2000;
const POST_ATTEMPTS: u32 = 3;

struct Config {
    vault: String,
    url: String,
    token: Option<String>,
    debounce: Duration,
}

fn usage() -> ! {
    eprintln!(
        "Usage: vault-watcher --vault <path> [--url <reindex url>] [--token <token>] [--debounce-ms <ms>]\n\
         \n\
         Environment fallbacks: VAULT_DIR, REINDEX_URL, REINDEX_TOKEN\n\
         Defaults: url={DEFAULT_URL}, debounce={DEFAULT_DEBOUNCE_MS}ms"
    );
    process::exit(2);
}

fn parse_args(args: &[String], env_get: impl Fn(&str) -> Option<String>) -> Result<Config, String> {
    let mut vault = env_get("VAULT_DIR");
    let mut url = env_get("REINDEX_URL");
    let mut token = env_get("REINDEX_TOKEN");
    let mut debounce_ms = DEFAULT_DEBOUNCE_MS;

    let mut i = 0;
    while i < args.len() {
        let flag = args[i].as_str();
        let value = |i: usize| args.get(i + 1).cloned().ok_or_else(|| format!("{flag} needs a value"));
        match flag {
            "--vault" => vault = Some(value(i)?),
            "--url" => url = Some(value(i)?),
            "--token" => token = Some(value(i)?),
            "--debounce-ms" => {
                debounce_ms = value(i)?
                    .parse()
                    .map_err(|_| "--debounce-ms must be a whole number".to_string())?
            }
            "-h" | "--help" => return Err(String::new()),
            other => return Err(format!("unknown argument: {other}")),
        }
        i += 2;
    }

    let vault = vault.ok_or("no vault given: pass --vault or set VAULT_DIR")?;
    Ok(Config {
        vault,
        url: url.unwrap_or_else(|| DEFAULT_URL.to_string()),
        token: token.filter(|t| !t.is_empty()),
        debounce: Duration::from_millis(debounce_ms),
    })
}

/// True if this event could change what is indexed: a Markdown file, or a folder
/// that was removed or renamed (which may have held notes). Hidden folders such as
/// `.obsidian` and `.git` are ignored.
fn is_relevant(vault: &Path, path: &Path, kind: &EventKind) -> bool {
    if matches!(kind, EventKind::Access(_)) {
        return false;
    }
    let skip = vault.components().count();
    let inside_hidden = path
        .components()
        .skip(skip)
        .any(|c| c.as_os_str().to_string_lossy().starts_with('.'));
    if inside_hidden {
        return false;
    }
    match path.extension() {
        Some(ext) => ext.eq_ignore_ascii_case("md"),
        None => matches!(kind, EventKind::Remove(_) | EventKind::Modify(notify::event::ModifyKind::Name(_))),
    }
}

/// Split "http://host:port/path" into ("host:port", "/path"). Only plain http is supported,
/// which is all a server on localhost needs.
fn split_url(url: &str) -> Result<(String, String), String> {
    let rest = url
        .strip_prefix("http://")
        .ok_or("only http:// URLs are supported")?;
    let (host, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, "/"),
    };
    if host.is_empty() {
        return Err("URL has no host".to_string());
    }
    let host = if host.contains(':') { host.to_string() } else { format!("{host}:80") };
    Ok((host, path.to_string()))
}

/// Send an empty POST and return the HTTP status code.
fn post(url: &str, token: Option<&str>) -> Result<u16, String> {
    let (host, path) = split_url(url)?;
    let addrs = host.to_socket_addrs().map_err(|e| format!("cannot resolve {host}: {e}"))?;

    // "localhost" can resolve to both ::1 and 127.0.0.1; use whichever accepts the connection.
    let mut stream = None;
    let mut last_err = String::from("no addresses found");
    for addr in addrs {
        match TcpStream::connect_timeout(&addr, Duration::from_secs(5)) {
            Ok(s) => {
                stream = Some(s);
                break;
            }
            Err(e) => last_err = format!("{addr}: {e}"),
        }
    }
    let mut stream = stream.ok_or(last_err)?;
    let timeout = Some(Duration::from_secs(10));
    stream.set_read_timeout(timeout).map_err(|e| e.to_string())?;
    stream.set_write_timeout(timeout).map_err(|e| e.to_string())?;

    let host_header = host.trim_end_matches(":80");
    let auth = token.map(|t| format!("Authorization: Bearer {t}\r\n")).unwrap_or_default();
    let request = format!(
        "POST {path} HTTP/1.1\r\nHost: {host_header}\r\n{auth}Content-Length: 0\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(request.as_bytes()).map_err(|e| e.to_string())?;

    let mut status_line = String::new();
    BufReader::new(stream)
        .read_line(&mut status_line)
        .map_err(|e| e.to_string())?;
    status_line
        .split_whitespace()
        .nth(1)
        .and_then(|code| code.parse().ok())
        .ok_or_else(|| format!("unexpected response: {}", status_line.trim()))
}

fn request_reindex(cfg: &Config) {
    for attempt in 1..=POST_ATTEMPTS {
        match post(&cfg.url, cfg.token.as_deref()) {
            Ok(code) if (200..300).contains(&code) => {
                println!("re-index requested (HTTP {code})");
                return;
            }
            Ok(code) => {
                eprintln!("server rejected the request (HTTP {code}); check REINDEX_TOKEN and the URL");
                return;
            }
            Err(err) => {
                eprintln!("could not reach {} (attempt {attempt}/{POST_ATTEMPTS}): {err}", cfg.url);
                if attempt < POST_ATTEMPTS {
                    sleep(Duration::from_secs(2 * attempt as u64));
                }
            }
        }
    }
    eprintln!("giving up for this batch; the next change will trigger another attempt");
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let cfg = match parse_args(&args, |k| env::var(k).ok()) {
        Ok(cfg) => cfg,
        Err(msg) => {
            if !msg.is_empty() {
                eprintln!("error: {msg}\n");
            }
            usage();
        }
    };

    let vault_path = Path::new(&cfg.vault);
    if !vault_path.is_dir() {
        eprintln!("error: vault folder not found: {}", cfg.vault);
        process::exit(1);
    }

    let (tx, rx) = channel::<notify::Result<Event>>();
    let mut watcher: RecommendedWatcher = match notify::recommended_watcher(tx) {
        Ok(w) => w,
        Err(err) => {
            eprintln!("error: could not start the file watcher: {err}");
            process::exit(1);
        }
    };
    if let Err(err) = watcher.watch(vault_path, RecursiveMode::Recursive) {
        eprintln!("error: could not watch {}: {err}", cfg.vault);
        process::exit(1);
    }

    println!("watching {} -> {}", cfg.vault, cfg.url);

    // Wait until the vault has been quiet for `debounce`, then ask for one re-index.
    // Editors often write several times per save, so this keeps it to one request.
    let mut last_change: Option<Instant> = None;
    let mut changes = 0usize;
    loop {
        let wait = match last_change {
            Some(t) => cfg.debounce.saturating_sub(t.elapsed()),
            None => Duration::from_secs(3600),
        };
        match rx.recv_timeout(wait) {
            Ok(Ok(event)) => {
                if event.paths.iter().any(|p| is_relevant(vault_path, p, &event.kind)) {
                    last_change = Some(Instant::now());
                    changes += 1;
                }
            }
            Ok(Err(err)) => eprintln!("watch error: {err}"),
            Err(RecvTimeoutError::Timeout) => {
                if last_change.take().is_some() {
                    println!("{changes} change event(s) settled");
                    changes = 0;
                    request_reindex(&cfg);
                }
            }
            Err(RecvTimeoutError::Disconnected) => break,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use notify::event::{AccessKind, CreateKind, ModifyKind, RemoveKind, RenameMode};
    use std::io::Read;
    use std::net::TcpListener;
    use std::path::PathBuf;
    use std::thread;

    fn vault() -> PathBuf {
        PathBuf::from("/vault")
    }

    #[test]
    fn markdown_changes_are_relevant() {
        let kind = EventKind::Modify(ModifyKind::Any);
        assert!(is_relevant(&vault(), Path::new("/vault/Note.md"), &kind));
        assert!(is_relevant(&vault(), Path::new("/vault/sub/Note.MD"), &EventKind::Create(CreateKind::File)));
    }

    #[test]
    fn other_files_and_access_are_ignored() {
        let kind = EventKind::Modify(ModifyKind::Any);
        assert!(!is_relevant(&vault(), Path::new("/vault/image.png"), &kind));
        assert!(!is_relevant(&vault(), Path::new("/vault/Note.md"), &EventKind::Access(AccessKind::Any)));
    }

    #[test]
    fn hidden_folders_are_ignored() {
        let kind = EventKind::Modify(ModifyKind::Any);
        assert!(!is_relevant(&vault(), Path::new("/vault/.obsidian/workspace.md"), &kind));
        assert!(!is_relevant(&vault(), Path::new("/vault/.git/x.md"), &kind));
    }

    #[test]
    fn removed_or_renamed_folders_are_relevant() {
        assert!(is_relevant(&vault(), Path::new("/vault/Projects"), &EventKind::Remove(RemoveKind::Folder)));
        assert!(is_relevant(
            &vault(),
            Path::new("/vault/Projects"),
            &EventKind::Modify(ModifyKind::Name(RenameMode::Any))
        ));
        assert!(!is_relevant(&vault(), Path::new("/vault/Projects"), &EventKind::Create(CreateKind::Folder)));
    }

    #[test]
    fn args_and_env_fallbacks() {
        let env = |k: &str| match k {
            "VAULT_DIR" => Some("/from/env".to_string()),
            _ => None,
        };
        let cfg = parse_args(&[], env).unwrap();
        assert_eq!(cfg.vault, "/from/env");
        assert_eq!(cfg.url, DEFAULT_URL);
        assert_eq!(cfg.debounce, Duration::from_millis(DEFAULT_DEBOUNCE_MS));

        let args: Vec<String> = ["--vault", "/x", "--debounce-ms", "500", "--token", "t"].iter().map(|s| s.to_string()).collect();
        let cfg = parse_args(&args, |_| None).unwrap();
        assert_eq!(cfg.vault, "/x");
        assert_eq!(cfg.debounce, Duration::from_millis(500));
        assert_eq!(cfg.token.as_deref(), Some("t"));

        assert!(parse_args(&[], |_| None).is_err());
        assert!(parse_args(&["--nope".to_string()], |_| None).is_err());
    }

    #[test]
    fn url_splitting() {
        assert_eq!(split_url("http://localhost:8000/reindex").unwrap(), ("localhost:8000".to_string(), "/reindex".to_string()));
        assert_eq!(split_url("http://example.com").unwrap(), ("example.com:80".to_string(), "/".to_string()));
        assert!(split_url("https://localhost/reindex").is_err());
        assert!(split_url("http:///x").is_err());
    }

    #[test]
    fn post_round_trip_with_token() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            let mut buf = [0u8; 1024];
            let n = conn.read(&mut buf).unwrap();
            conn.write_all(b"HTTP/1.1 202 Accepted\r\nContent-Length: 0\r\n\r\n").unwrap();
            String::from_utf8_lossy(&buf[..n]).to_string()
        });
        let code = post(&format!("http://127.0.0.1:{port}/reindex"), Some("secret")).unwrap();
        let request = server.join().unwrap();
        assert_eq!(code, 202);
        assert!(request.starts_with("POST /reindex HTTP/1.1"));
        assert!(request.contains("Authorization: Bearer secret"));
    }
}
