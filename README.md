# kevin hop

Your own build. Plan-aware and honest about OpenCode limits: kevin hop detects
whether you are on Free or a paid OpenCode Go plan, reads official Go usage from
the usage API when available, reports limits instead of trying to bypass them,
and never rotates WARP, restarts OpenCode or compacts the chat automatically on a
limit. Manual "Get a new IP" hops and manual chat compression stay available.

Windows 10/11 uses an openhop-style WebView2 window (pywebview + pythonnet +
CoreCLR); Linux / fallback uses the Tk UI. Plain Python 3.9+ for the engine.

**Website:** https://kevindepro10-cool.github.io/kevinhop/  
**Source:** https://github.com/kevindepro10-cool/kevinhop  
**Download:** [GitHub Releases](https://github.com/kevindepro10-cool/kevinhop/releases/latest)

## Files

| file | job |
|---|---|
| `kevinhop/theme.py` | two-colour theme, 8 presets, hex derivation, `theme.json` |
| `kevinhop/themes.py` | kevin-hop theme system: 9 palettes (Liquid Glass default + 8 colour palettes), custom styles (registry, preview, glass/solid CSS derivation), CSS variables + bridge overrides, injected `<style id="kh-theme">` |
| `kevinhop/ui/kevin.css` | shell layout (sidebar + bento deck + narrow icon rail), glass theme picker button/popover, Styles tab, colour pad, style tiles (glass/solid aware) |
| `kevinhop/ui/kevin.js` | shell builder, theme picker + Styles tab/colour pad logic, live preview, `window.khThemes` / `window.khStyles`, view persistence, TurboFx recolour |
| `kevinhop/glass.py` | drawing kit for the fallback Tk UI |
| `kevinhop/tokens.py` | token accounting from the OpenCode log, context history |
| `kevinhop/warp.py` | `warp-cli` status, proxy mode, hop, egress read |
| `kevinhop/logwatch.py` | tails the newest `*.log`, signature match |
| `kevinhop/sender.py` | `SendInput` / `xdotool` / JSON hook |
| `kevinhop/doctor.py` | preflight checks and repair order |
| `kevinhop/plan.py` | plan detection (local `auth.json` key + official Go usage API, read-only, tokens never logged), quota cache/backoff, limit classification and limit state |
| `kevinhop/engine.py` | log watch, manual hop, manual compress, honest limit detection/status (no automatic limit chain) |
| `kevinhop/webui.py` | openhop-style WebView2 front end: API bridge over `window.pywebview` (styles API, settings, ranking, reports, VPN/endpoints, GitHub release updater), Win32 frame, hardened backend, state/token readers |
| `installer/installer.py` | kevin-hop-styled setup GUI + silent/update/uninstall CLI; installs to `%LOCALAPPDATA%\Programs\kevin-hop`, shortcuts, HKCU uninstall entry |
| `build_installer.ps1` | builds `dist\kevin-hop-setup-<version>.exe` (PyInstaller onefile, embeds `dist\kevin-hop.exe` as payload) |
| `release.ps1` | publishes a GitHub release with only the setup exe as asset |
| `kevinhop/ui/index.html` | openhop 4.1.0 UI base (MIT, (c) 2026 Avatar / ShadowySphinx), kept stock on disk; theme layer is injected server-side |
| `kevinhop/ui.py` | fallback Tk UI (Run + Design screens) |
| `docs/index.html` | self-contained project website (German/English, GitHub Pages source) |
| `LICENSE`, `THIRD-PARTY-NOTICES.md` | MIT license and openhop attribution |

The SIMPLE / ADVANCED / RANKING / STYLES views, icons, fonts and footer are
based on openhop 4.1.0 (`openhop.cfd`, original by Avatar / ShadowySphinX)), but
the window chrome is kevin hop's own **Orbit Deck** shell: a full-height frosted
sidebar (kevinhop brand, Workspace nav, Quick actions, Protection switch) next to
a slim drag strip with window controls, and a bento grid for the content. At
≤1080 px the sidebar collapses into an icon rail. The engine behind it is kevin
hop: live status, WARP egress, token usage, database counts, hops, blacklist and
TURBO counters come from this PC. Only the openhop.cfd online ranking stays
unavailable.

## Themes

Click the droplet button in the sidebar under Quick actions to pick one of
9 built-in themes:

| id | look |
|---|---|
| `liquid-glass` | **default** — Apple-style Liquid Glass: frosted blur panes, specular edges, drifting monochrome light, black/white/silver only |
| `amber` | openhop classic, amber accent (pixel-identical to openhop 4.1.0) |
| `midnight` | blue accent on deep navy |
| `ocean` | cyan/teal on dark sea |
| `emerald` | green on dark forest |
| `violet` | violet on dark plum |
| `rose` | pink on dark wine |
| `crimson` | red on dark charcoal |
| `graphite` | monochrome silver on graphite |

The choice is saved in `%APPDATA%\openhop\app_settings.json` (`"theme"`) and its
accent is mirrored to `theme.json`. The selected palette is injected before first
paint, updates live over the bridge (`get_theme` / `set_theme`), and the TURBO
canvas speed lines recolour with it. `window.khThemes` exposes `open`, `close`,
`set`, `current`, `list`, `openStyles`, `refresh` for scripting.

### Styles tab (colour pad)

The **Styles** tab in the sidebar (palette icon when the window is narrow) adds a
full style studio on top of the 9 presets:

- **Color pad** — switch between Accent, Highlight and Background slots, then
  pick colours on the saturation/brightness square (mouse drag or arrow keys),
  the hue slider, a hex field or the native colour picker. Quick palettes
  (Sunset, Lagoon, Forest, Candy, Ember, Mono) fill all three slots at once.
- **Surface** — *Frosted glass* keeps the Liquid Glass treatment (tinted blur,
  specular edges, ambient light) in your colours; *Solid* uses the flat classic
  card look.
- **Live preview** — every pad change is rendered across the whole app via
  `preview_style` without touching the saved theme; leaving the tab or applying
  a preset/tile reverts to the active style.
- **Save / Update** — custom styles are stored in
  `%APPDATA%\openhop\webui_state.json` (`"custom_themes"`, up to 24) and become
  the active theme immediately (`save_style` / `delete_style`). **Edit** loads a
  saved style back into the pad; **Delete** asks first and falls back to Liquid
  Glass if the deleted style was active.
- **Your styles / Presets** — the right column lists custom styles and the 9
  built-in looks as tiles; the top-bar picker also gains a *My styles* section
  and a *Styles & color pad* footer button.

The active tab is remembered in `webui_state.json["prefs"]["view"]` via
`set_view` (WebView2 blocks `localStorage` for the injected document). The
bridge API adds `get_styles`, `preview_style`, `save_style`, `delete_style`,
`set_view`; `window.khStyles` exposes `open`, `pad`, `setPad`, `save`, `edit`,
`remove`, `preview` for scripting.

### Push notifications

kevin hop sends real **Windows notifications on the desktop** (bottom-right of the
screen, near the tray) for problems, new IPs after a hop and update readiness —
each can be switched off in Settings (*Warn me about problems*, *Tell me when the
IP changes*, *Warn me about updates*):

- **Native screen notification** — a tray balloon toast titled *kevin hop*,
  spawned in the background via PowerShell/NotifyIcon so it never blocks the UI.
  Nothing is drawn inside the app window itself.
- **Triggers** — the backend watches real state transitions in `get_state()`
  (health turning bad, egress IP changing, a new plan limit appearing) and fires
  the notification once per transition. Limit alerts can be switched off with
  *Warn me about limits* (`notify_limits`, toggle in the Plan card).
- **Send test notification** — the Settings button cycles info/problem/hop
  samples and fires the native notification immediately.

## Run

```powershell
python run.py
python run.py --doctor
python run.py --fix
python run.py --hop
python run.py --headless
```

The window opens at 1164x641 client (same as the reference screenshot), no
frame; drag the top bar to move, edges to resize, double-click to maximize.

## Build the Windows exe

Requires Python 3.14 ARM64/x64, pywebview, pythonnet, clr_loader, PyInstaller and
the WebView2 runtime. `_rtcfg/pythonnet.runtimeconfig.json` (net9.0 CoreCLR) is
bundled automatically.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

Output: `dist\kevin-hop.exe`.

## Installer & updates

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build_installer.ps1
```

Builds `dist\kevin-hop-setup-<version>.exe` (embeds `dist\kevin-hop.exe` as
payload). The setup GUI uses the same Liquid Glass / Orbit Deck look as kevin
hop: sidebar with the K logo and step dots, install folder card, Desktop /
launch checkboxes, progress bar and white pill buttons. It installs to
`%LOCALAPPDATA%\Programs\kevin-hop`, creates Desktop and Start Menu shortcuts,
writes the `HKCU\...\Uninstall\kevin-hop` entry, copies itself as
`uninstall.exe` and can launch the app afterwards.

CLI modes (used by tests and by the updater):

```text
kevin-hop-setup-1.1.0.exe --silent [--dir <path>] [--no-shortcuts] [--no-registry] [--launch] [--result <json>]
kevin-hop-setup-1.1.0.exe --update --launch [--dir <path>]
kevin-hop-setup-1.1.0.exe --uninstall [--silent]
```

`--update` waits for a running `kevin-hop.exe` to release the file, replaces it
and relaunches the app; `--uninstall` removes shortcuts, the registry entry and
the installed files (and deletes itself from the install folder).

Publishing a release (only the setup exe is uploaded as asset):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\release.ps1 -SkipBuild
```

The repo `kevindepro10-cool/kevinhop` is public and contains the complete
source code, installer source, build scripts and website (`docs/index.html`) —
no local settings, logs, reports, credentials or other personal data. Release
assets contain only the setup exe.

## Website

The project site is a single self-contained file at `docs/index.html` (no
external fonts, scripts or trackers) and is published with GitHub Pages:

https://kevindepro10-cool.github.io/kevinhop/

It includes German/English copy, feature and theme overviews, the setup and
update flow, download/source links and privacy notes.

## Screens

**Simple view** — health card ("Everything is working" / Protected pill),
plan & quota card (plan badge, official Go usage bars, honest limit banner, plan
override select, Refresh button, "Automatic WARP hops on limits: off"),
token usage card, three actions (Launch OpenCode Desktop, Launch OpenCode CLI,
Get a new IP), TURBO card, protection status and footer; hidden sections sit in
the scrollable area below. **Advanced / Ranking** tabs use openhop's original
screens. **Styles** is kevin hop's own tab with the colour pad and preset tiles.

The three actions are wired to the real machine: the launch buttons resolve the
installed OpenCode Desktop / CLI executables, "Get a new IP" runs a real WARP hop
with a busy guard (no double hops), the settings toggles persist in
`webui_state.json["prefs"]` (auto-resume also writes `compress.auto_continue`),
and "Start with Windows" writes/removes the `kevin-hop` value in
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. Admin state comes from
`IsUserAnAdmin()`.

## Backend features (local, honest)

- **Ranking** — local board backed by the OpenCode SQLite usage history (read-only,
  cached 60 s): join/leave, pause, upload now, rename with 7-day wait, link code
  (6 digits, 120 s) and up to 5 devices, stats (streak, speed, peak hour, cache
  reuse, favourite model, best day). Nothing is uploaded to openhop.cfd.
- **Report a problem** — collects a redacted local diagnostic report, previews it,
  accepts up to 5 attachments (PNG/JPG/GIF/WebP, `.log`/`.txt`, max 7 MB total) and
  writes report + attachments to `%APPDATA%\openhop\reports\` as a local dry run
  (`dry_run: true`); no remote server is contacted.
- **VPN / WireGuard** — detects installed VPN apps and network adapters, manages
  `.conf` files in `%APPDATA%\openhop\kevinhop_wireguard\` (import, select,
  remove), adds manual VPN entries and can open the VPN app. Actual routing stays
  on Cloudflare WARP; custom-proxy/Tor/VPN routing and WARP TUN scope return a
  clear message instead of faking a switch.
- **Clean endpoints** — lists WARP edge endpoints, measures latency (TCP 443
  probe), lets you pick/reset one or auto-heal to the fastest; the chosen endpoint
  persists in `webui_state.json["prefs"]["clean_endpoint"]`.
- **Notices, update, voice, test notification** — notices/maintenance stay local;
  the updater checks the public GitHub repo `kevindepro10-cool/kevinhop`
  (`/releases/latest`) at startup and every 5 minutes. Only the installer exe is
  published as release asset; the source code is public in the same repo, but no
  settings, logs, reports or other personal data are included. A newer release fires a
  native Windows toast, shows the in-app update bar and, on the next startup,
  asks in a native dialog "Neues Update verfügbar! … Möchten Sie das Update jetzt
  installieren?"; Yes downloads the setup, starts it with `--update --launch` and
  restarts the app. The manual Check button in Settings runs the same check
  (`KEVIN_HOP_DISABLE_UPDATE=1` / `KEVIN_HOP_NO_UPDATE_PROMPT=1` / 
  `KEVIN_HOP_UPDATE_URL` are test overrides); voice typing is reported
  unavailable; notifications fire native Windows screen toasts
  (info/problem/hop/update) bottom-right of the desktop, driven by real health/IP
  transitions and the Settings test button. Deep reset clears only kevin hop's
  local ranking profile/counters, never WARP keys or openhop files.
- **Plan & quota handling** — `plan.py` reads the local OpenCode `auth.json` key
  in read-only mode (the key is never stored, logged or returned), probes the
  official `GET https://opencode.ai/inference/go/v1/usage` endpoint for Go
  usage windows (5-hour rolling, weekly, monthly with reset times), and falls
  back to `unknown` on missing/expired keys or network errors. A manual override
  (`auto`, `free`, `go`, `go_plus`, `go_teams`, `unlimited`) is available in the
  Plan card. Limit lines are classified (`free_limit`, `go_usage`, `rate_limit`,
  `quota`, `unknown`), debounced, shown honestly in the Plan card/health status
  and notified once. Automatic WARP hops, OpenCode restarts, banner removal and
  automatic new chats on limits are disabled; manual hops and compression remain.
- **Hardening & reliability** — links are validated (`open_link` https only,
  `open_external_url` http(s) only, no credentials/whitespace, max 2048 chars);
  endpoint probes run concurrently (max 8) and are cached 15 s, and
  `test_clean_endpoints` reports per-endpoint latency plus `best` / `selected`;
  proxy import validates the type and dedupes lines; manual VPN entries require
  a real `.exe`, dedupe by id and cap at 20; app settings validate keys/language
  and coerce booleans; edge override is checked against the pool and reroll
  persists the rotated pool; worker toggles are validated; non-WARP egress modes
  and global WARP scope are refused honestly; reports are written atomically,
  keep the 20 newest and are rate-limited; clipboard writes are Unicode-safe;
  `quit_app` saves settings/state first; token/DB caches key on file mtime (incl.
  `-wal`) so OpenCode writes refresh immediately. All state stays under
  `%APPDATA%\openhop\`; stock openhop files are never modified.

## Limit handling, in order

1. Tailer reads the newest OpenCode log and `plan.classify_limit_line()` decides
   whether a matched line is a real limit or a benign rate-limit header/log line.
2. Real limits are debounced per kind and recorded in `PlanManager` with an
   honest reset estimate (daily reset for Free, earliest limited usage window for
   Go, short wait for rate limits).
3. Engine status/health and the Plan card show the limit, its kind, reset time and
   what OpenCode offers instead (other options, free models, "Use balance").
4. A native Windows notification fires once per new limit event.
5. No WARP hop, OpenCode restart, banner removal or `/compact` is triggered by a
   limit. Manual "Get a new IP" and manual compression still work.

Config keys that matter:

| key | default | why |
|---|---|---|
| `plan.override` | `auto` | `auto` detects via auth key + usage API; manual override pins the plan |
| `plan.usage_url` | `""` | optional official usage URL override (default endpoint otherwise) |
| `plan.refresh_seconds` | `60` | usage polling interval (15–3600 s, clamped) |
| `compress.command` | `/compact` | the command typed for manual compression |
| `compress.continue_text` | `weiter` | what gets typed after manual compression |
| `compress.post_delay` | `6.0` | seconds between manual compress and continue |
| `compress.restart_desktop` | `false` | legacy banner-removal flag; automatic restart on limits is off |
| `tokens.context_limit` | `200000` | context window for the meter |
| `tokens.compact_at` | `170000` | marker and threshold |
| `warp.proxy_port` | `40000` | must match the port OpenCode is proxied through |

## Limits named

- **Plan detection:** official docs name OpenCode Go, Go Plus and Go Teams; there
  is no documented "Unlimited" plan, so `unlimited` is offered as a manual
  override for paid plans without Go quota polling. Auto-detection relies on a
  local OpenCode API key; expired/invalid keys, missing keys or network errors
  resolve to `unknown` or keep the last known paid state, never to a fake quota.
- **No limit bypass:** kevin hop does not rotate IPs, restart OpenCode, remove the
  limit card or open new chats automatically when a limit is reported. The
  legacy auto-rotate/new-chat/banner toggles are disabled in the UI and rejected
  by the backend.
- **Notifications:** limit notifications fire once per new limit event and can be
  disabled with the `notify_limits` app setting.
- **Tests:** `python -m unittest discover -s tests -v` covers plan detection
  (mocked usage API), limit classification/debounce/expiry, no automatic
  hop/restart/compaction, manual hop, UI health wording, notifications, plan
  settings and the untouched real `app_settings.json` check.
- The token counters come from the local OpenCode DB (`session_v2`), cached
  about a minute; the health "projects / chats" counts also come from that DB.
- "New IPs that worked" counts this app's hops and persists in
  `%APPDATA%\openhop\webui_state.json`. Each hop records the address that was
  just burned into the blacklist (as its `/64` prefix, deduplicated) and bumps the
  TURBO counters; the day counters reset at local midnight.
- TURBO stats (listed, skipped today/total, reported today/total, last sync) are
  read from that same persisted state — real local data, no network calls. The
  Ranking view works as a local board from this PC's OpenCode usage; the online
  openhop.cfd ranking service is not used.
- Which command compresses in your OpenCode build is a guess (`/compact`).
  Point `compress.command` at the right one; it is typed as text, same path as
  any other message.
- `SetForegroundWindow` can be refused when the caller is not foreground. The UI
  button path is fine; a service needs the window already focused.
- `mode proxy` is refused by some WARP builds; the app falls back to whole-PC
  routing and says so in the log.

## License

MIT — see [LICENSE](LICENSE). No affiliation with OpenCode or Cloudflare.
UI based on openhop 4.1.0 by Avatar (ShadowySphinX), MIT — see
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
