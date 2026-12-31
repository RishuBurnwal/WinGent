# TailRemote Complete Codebase Audit & Architecture Reference

Source audited: `temp/tailremote` (`https://github.com/lewisorton/tailremote`, shallow clone).
Purpose: Complete technical inventory of **what every module uses and how it works** so WinGent implements every pure codebase feature cleanly under WinGent branding & architecture.

---

## 1. High-Level Architecture (5 Subsystems)
1. **Tailnet Control Plane & Reverse-Proxy Auth** (`windows/host/Tailnet.{h,cpp}`, `HostAuth.cpp`, `Peer.cpp`, `WakeOnLAN.cpp`, `linux/src/host/tr_host_http.c`, `macos/Sources/TailRemote/Server.swift`):
   - Discovers `tailscale` CLI (`%ProgramFiles%\Tailscale\tailscale.exe` or SCM `Tailscale` service `tailscaled.exe` -> `tailscale.exe`).
   - Polls `tailscale status --json` (8s timeout, handles `Running`, `Starting`, `NeedsLogin`, `NoState`, `Stopped`; parses `Self.DNSName`, `Self.TailscaleIPs`, `CertDomains[]`, `Peer{}`).
   - Configures `tailscale serve --bg --https=7443 http://127.0.0.1:<port>` after `evaluateServeConfig` checks `tailscale serve status --json` (rejects `AllowFunnel[":7443"]`, detects stale hostnames & port conflicts, requires `CertDomains`).
   - Enforces Tailnet security on HTTP requests: rejects `Tailscale-Funnel-Request` (403); distinguishes local management requests (`Host: 127.0.0.1:<port>` + constant-time local secret header) from `tailscaled` loopback proxy (`GetExtendedTcpTable` checks TCP peer PID belongs to `Tailscale` service / `tailscaled.exe`, checks `Host == authority`, checks last IP in `X-Forwarded-For` is `Self` or `Peer` Tailnet IP `100.64.0.0/10` / `fd7a:115c:a1e0::/48`, validates `Origin` on mutating requests).
   - Peer discovery (`PeerCache` 5s TTL + single-flight background refresh + `?refresh=1`) probes peers via `GET https://<dns>:7443/api/device`, tracks `networkPath` (`direct` | `peer-relay` | `relay:<pop>`), and checks `GET/POST /api/control-state` for reverse-control arbitration.
   - Wake-on-LAN (`POST /api/wake`): sends 102-byte UDP port 9 magic packets (`6xFF + 16xMAC`) locally or relayed via online Tailnet peer when off-LAN; caches peer NICs in `wolPeers`.

2. **Direct LAN / Direct HTTPS Mode** (`windows/host/TailHTTP.*`, `DirectNetwork.*`, `direct/DirectTls.*`, `direct/DirectAuth.*`, `direct/PairTray.*`, `mdns/DirectMdns.*`, `shared/MiniQr.{h,c}`):
   - Single-port dual HTTP + TLS 1.2 listener on `0.0.0.0:<port>` (default `7444`, valid `1024..65535` excl `7443` and panel port): peeks first byte (`MSG_PEEK` `0x16` = TLS ClientHello -> TLS handshake, else plain HTTP on same port).
   - ECDSA P-256 self-signed X.509 cert persisted in `direct.key`; computes 43-char URL-safe unpadded Base64 SHA-256 SPKI `hostKey` (`k`).
   - Auth methods:
     - 6-char Crockford Base32 access code (`0123456789ABCDEFGHJKMNPQRSTVWXYZ`, normalizes `O->0`, `I/L->1`): `GET /T/:code` or `/t/:code` -> sets `HttpOnly; SameSite=Strict[; Secure]` session cookie + `302 -> /`; `POST /api/auth` (`method: "code"` or `"credential"`).
     - One-tap host approval (`POST /api/pair-request` -> `202` handle, host modal `Allow Once` / `Always Trust` / `Deny`, `POST /api/pair-result` scheme-bound check `isTls == pair.tls`, persistent trusted device records in `trusted.json`, revocation via `GET/DELETE /api/direct/credentials`). Per-IP brute-force rate limit & deny block.
   - QR code via C11 `shared/MiniQr.c` (Versions 1-10, auto ECC `H/Q/M/L`, alphanumeric uppercase `/T/<CODE>` optimization).
   - mDNS (`dnsapi.dll` `DnsServiceRegister`): advertises `_<app>._tcp.local` with `name, os, k, id, url, host, port, scheme` TXT records (never token).

3. **Real-Time WebRTC Media & Control Stack** (`web/*`, `shared/wire_frames.h`, `shared/input_state.h`, `shared/capture_fit.h`, `shared/video_budget.h`, `tailvision/`, `tailrtc/`, `windows/host/media/*`, `windows/host/rtc/*`):
   - **Signaling endpoints**: `GET /api/status`, `POST /api/offer` -> `{sessionID, sdp}`, `POST /api/sessions/:id/audio`, `POST /api/sessions/:id/stream`, `POST /api/sessions/:id/display`, `GET /api/sessions/:id/stats`, `DELETE /api/sessions/:id`, `GET/POST /api/control-state`.
   - **Two WebRTC DataChannels**: reliable ordered `input` + unordered zero-retransmit `mouse`.
   - **Binary wire protocol (little-endian, normalized u16 `0..65535`)**:
     - Client->Host: `0x01` MouseMove (10B w/ wraparound u32 seq), `0x02` MouseDown (11B), `0x03` MouseUp (11B), `0x04` Wheel (15B pixel/line + f32 dx/dy), `0x05` KeyDown (`4+N`), `0x06` KeyUp (`4+N`), `0x07` Text (`3+N` UTF-8), `0x08` Magnify (11B synthetic Ctrl+Wheel zoom), `0x09` Pen/Stylus (20B).
     - Host->Client: `0x10` CursorEmbedded (2B), `0x11` CursorShape (`2+N` CSS cursor string), `0x12` ClipboardText (`6+N` or FETCH flag `0x01`), `0x13` ClipboardFile (`3+items` w/ download token), `0x14` SasResult (2B), `0x15` ClipboardRich (2B), `0x16` HostUpdate (`9+...`), `0x17` TextFocus (soft keyboard trigger).
     - Text control frames: Client->Host `video-ready`, `request-keyframe`, `sas`; Host->Client `display-configuration-changed`, `session-locked`, `direction-switched`, `session-replaced`.
   - **TailVision (`tailvision/src/*.c`)**: pure C11 analyzer + pacing/quality controller (`tailvision_analyze`, `tailvision_decide`, `tailvision_submit`, `tailvision_complete`, `tailvision_next_refresh`, `tailvision_bitrate_limit`) preventing bitrate overshoot while refining static desktop frames.

4. **Embedded Web Viewer (`temp/tailremote/web/*` — 28 files)**:
   - Multi-monitor switcher pills (`display-switcher.js`) & display popover (`panels.js`), `Fit` vs `1:1` view (`zoom.js`), resolution match & restore (`display-mode.js`), virtual display create/remove (`/api/displays*`).
   - `Maxxing` (60/90/120 Hz matched to browser & monitor) vs `Data Saver` (30 fps + downscale/bitrate cap) + weak-network detector (`loss >= 5%` or `RTT >= 220ms` or `framesDropped >= 5` -> toast suggestion).
   - Codec negotiation (`codec.js`: H.265 Main/Main10 HDR + auto-fallback to H.264 on zero decoded frames), adaptive jitter buffer, `requestVideoFrameCallback` presentation watchdog (`presentation-watchdog.js`), mute/autoplay resume & late audio renegotiation.
   - Touch trackpad + direct touch gestures + floating mouse dock (`input-touch.js`, `mobile-ui.js`), hidden IME/grapheme soft keyboard + special keybar (`input-soft-keyboard.js`).
   - Diagnostics HUD + Advanced panel (`panel-stream.js`, `rtc-stats.js`) + `Copy for AI` / relay troubleshoot prompt (`overlay.js`).
   - Bidirectional clipboard sync (`transfer-clipboard.js`, `clipboard-data.js`) + recursive drag-and-drop file transfer queue + cursor drop-target probe (`/api/drop-target`, `transfer.js`, `transfer-queue.js`).
   - Multi-tab same-display session claim via `BroadcastChannel`.

5. **Windows Host Capabilities (`DisplayModes`, `VirtualDisplay`, `Transfer`, `DropTargetProbe`, `Firewall`, `Service/SendSAS`, `Input`, `Loopback`)**:
   - Display mode enumeration/apply (`EnumDisplaySettingsW` / `ChangeDisplaySettingsExW`) + crash-safe original-mode persistence in Registry + 3s restore timer on disconnect.
   - Virtual Display management & safe MttVDD hookup (`C:\VirtualDisplayDriver\vdd_settings.xml`, `pnputil` / `MTTVirtualDisplayPipe`, graceful status/error when unprivileged or driver missing).
   - Path-traversal-safe upload/download (`/api/files/upload`, `/api/files/download`) & clipboard image/HTML/HDROP sync (`/api/clipboard`), Explorer/window drop target probing (`/api/drop-target`).
   - Windows Firewall sync (`INetFwPolicy2` / `netsh`), `Ctrl+Alt+Del` SAS generation (`sas` -> `SendSAS`), session lock detection, desktop input injection (`SendInput` scancodes, Unicode text, fractional wheel accumulator, held-state cleanup on disconnect).
