# vault-watcher

Watches your Obsidian vault and tells the MCP server to re-index when notes change.

Runs on the host, not in Docker: on Windows, file-change events do not cross a Docker bind mount.

## Build

Install Rust from https://rustup.rs, then:

```powershell
cd watcher
cargo build --release
```

The binary is `target\release\vault-watcher.exe`.

## Run

```powershell
.\target\release\vault-watcher.exe --vault "C:/path/to/vault"
```

| Option | Env var | Default |
|---|---|---|
| `--vault` | `VAULT_DIR` | required |
| `--url` | `REINDEX_URL` | `http://localhost:8000/reindex` |
| `--token` | `REINDEX_TOKEN` | none |
| `--debounce-ms` | | `2000` |

Behaviour:

- Reacts to `.md` files being created, changed, renamed or removed, and to folders being removed or renamed.
- Ignores hidden folders (`.obsidian`, `.git`) and every non-Markdown file.
- Waits until the vault has been quiet for the debounce time, then sends one request, so a burst of saves causes one re-index.
- Retries a failed request up to 3 times, then waits for the next change.
- Only `http://` URLs are supported (no TLS), which is enough for a server on localhost.

## Test

```powershell
cargo test
```

## How it works

`notify` delivers file events on a channel. The main loop keeps the time of the last relevant event and uses `recv_timeout` to detect quiet. The request is a plain `POST` over `std::net::TcpStream` with no HTTP library, so the program has a single dependency.
