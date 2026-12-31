# Patch WinGent/ui/script.js with Step 4 (MCP settings) and Step 5 (Remote Control settings + pairing modal) wiring.
from pathlib import Path

p = Path('WinGent/ui/script.js')
s = p.read_text(encoding='utf-8')

# 1) open-settings: load MCP + remote control status too
old = "            loadRemoteStatus();\n            loadSettingsExtras();"
new = "            loadRemoteStatus();\n            loadMcpStatus();\n            loadRemoteControlStatus();\n            loadSettingsExtras();"
assert s.count(old) == 1
s = s.replace(old, new)

# 2) activateSettingsPane hooks
old = "        if (pane === 'rag') loadRagSettings();\n        if (pane === 'ai-agents') refreshProviderModelPills();"
new = ("        if (pane === 'rag') loadRagSettings();\n"
       "        if (pane === 'mcp') loadMcpStatus();\n"
       "        if (pane === 'remote') loadRemoteControlStatus();\n"
       "        if (pane === 'ai-agents') refreshProviderModelPills();")
assert s.count(old) == 1
s = s.replace(old, new)

block = r'''
    // ---- MCP Server settings pane (Step 4) ----
    let mcpStatus = null;
    let mcpTokenVisible = false;
    function renderMcpStatus(s, emit) {
        mcpStatus = s || {};
        const on = !!mcpStatus.enabled;
        const toggle = getEl('mcpEnabledToggle');
        if (toggle) toggle.setAttribute('aria-checked', on ? 'true' : 'false');
        const run = getEl('mcpRunStatus');
        if (run) {
            if (mcpStatus.error) { run.textContent = mcpStatus.error; run.classList.add('is-error'); }
            else if (mcpStatus.running) { run.textContent = 'Running on ' + mcpStatus.url; run.classList.remove('is-error'); }
            else { run.textContent = on ? 'Enabled (not running)' : 'Disabled'; run.classList.remove('is-error'); }
        }
        const navTag = getEl('mcpNavLive'); if (navTag) navTag.hidden = !(mcpStatus.running || on);
        const port = getEl('mcpPortInput');
        if (port && document.activeElement !== port) port.value = (mcpStatus.config && mcpStatus.config.port) || mcpStatus.port || 27322;
        const full = getEl('mcpAllowFullToggle');
        if (full) full.setAttribute('aria-checked', mcpStatus.config && mcpStatus.config.allow_full_control ? 'true' : 'false');
        const sh = getEl('mcpAllowShellToggle');
        if (sh) sh.setAttribute('aria-checked', !(mcpStatus.config && mcpStatus.config.allow_shell === false) ? 'true' : 'false');
        const tok = getEl('mcpTokenOutput');
        if (tok) tok.value = mcpTokenVisible ? (mcpStatus.token || '') : (mcpStatus.token_masked || '');
        const snippet = getEl('mcpClientSnippet');
        if (snippet) {
            const cs = mcpStatus.client_snippet || {};
            const stdio = { mcpServers: { wingent: { command: (cs.stdio && cs.stdio.command) || 'python', args: (cs.stdio && cs.stdio.args) || ['wingent.py', '--mcp'] } } };
            const http = { mcpServers: { wingent: { url: mcpStatus.url || 'http://127.0.0.1:27322/mcp', headers: { Authorization: 'Bearer <token>' } } } };
            snippet.textContent = 'HTTP (Streamable HTTP):\n' + JSON.stringify(http, null, 2) + '\n\nStdio (local process):\n' + JSON.stringify(stdio, null, 2);
        }
        const tools = getEl('mcpToolsList');
        if (tools) tools.textContent = (mcpStatus.tools || []).join(' · ');
        if (emit !== false) document.dispatchEvent(new CustomEvent('mcp:status-changed', { detail: mcpStatus }));
    }
    async function loadMcpStatus() {
        try {
            const res = await fetch('/api/mcp/status');
            renderMcpStatus(await res.json());
        } catch (e) { setStatus(getEl('mcpSettingsStatus'), 'Failed to load MCP status', true); }
    }
    document.addEventListener('mcp:status-changed', (event) => {
        if (event && event.detail && typeof event.detail === 'object') renderMcpStatus(event.detail, false);
    });
    const mcpEnabledToggle = getEl('mcpEnabledToggle');
    if (mcpEnabledToggle) mcpEnabledToggle.addEventListener('click', async () => {
        const next = !(mcpStatus && mcpStatus.enabled);
        setStatus(getEl('mcpSettingsStatus'), next ? 'Activating MCP…' : 'Disabling MCP…');
        try {
            const res = await fetch('/api/mcp/toggle', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: next }) });
            const data = await res.json();
            renderMcpStatus(data);
            setStatus(getEl('mcpSettingsStatus'), (!res.ok || data.error) ? (data.error || 'MCP toggle failed') : (data.running ? 'MCP activated on ' + data.url : 'MCP disabled'), !res.ok || !!data.error);
            if (window.showToast && res.ok && !data.error) window.showToast(data.running ? 'MCP activated on ' + data.url : 'MCP disabled');
        } catch (e) { setStatus(getEl('mcpSettingsStatus'), 'MCP toggle failed', true); }
    });
    const mcpAllowFullToggle = getEl('mcpAllowFullToggle');
    if (mcpAllowFullToggle) mcpAllowFullToggle.addEventListener('click', () => {
        const on = mcpAllowFullToggle.getAttribute('aria-checked') !== 'true';
        mcpAllowFullToggle.setAttribute('aria-checked', on ? 'true' : 'false');
    });
    const mcpAllowShellToggle = getEl('mcpAllowShellToggle');
    if (mcpAllowShellToggle) mcpAllowShellToggle.addEventListener('click', () => {
        const on = mcpAllowShellToggle.getAttribute('aria-checked') !== 'true';
        mcpAllowShellToggle.setAttribute('aria-checked', on ? 'true' : 'false');
    });
    async function saveMcpConfig(extra, okMsg) {
        const body = Object.assign({
            port: parseInt((getEl('mcpPortInput') || {}).value, 10) || 27322,
            allow_full_control: (getEl('mcpAllowFullToggle') || {}).getAttribute && getEl('mcpAllowFullToggle').getAttribute('aria-checked') === 'true',
            allow_shell: (getEl('mcpAllowShellToggle') || {}).getAttribute && getEl('mcpAllowShellToggle').getAttribute('aria-checked') === 'true',
        }, extra || {});
        setStatus(getEl('mcpSettingsStatus'), 'Saving MCP settings…');
        try {
            const res = await fetch('/api/mcp/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
            const data = await res.json();
            renderMcpStatus(data);
            setStatus(getEl('mcpSettingsStatus'), (!res.ok || data.error) ? (data.error || 'Save failed') : (okMsg || 'MCP settings saved'), !res.ok || !!data.error);
        } catch (e) { setStatus(getEl('mcpSettingsStatus'), 'Save failed', true); }
    }
    const mcpSaveConfigBtn = getEl('mcpSaveConfigBtn');
    if (mcpSaveConfigBtn) mcpSaveConfigBtn.addEventListener('click', () => saveMcpConfig({}));
    const mcpTokenRevealBtn = getEl('mcpTokenRevealBtn');
    if (mcpTokenRevealBtn) mcpTokenRevealBtn.addEventListener('click', () => {
        mcpTokenVisible = !mcpTokenVisible;
        mcpTokenRevealBtn.textContent = mcpTokenVisible ? 'Hide' : 'Reveal';
        const tok = getEl('mcpTokenOutput');
        if (tok && mcpStatus) tok.value = mcpTokenVisible ? (mcpStatus.token || '') : (mcpStatus.token_masked || '');
    });
    const mcpTokenCopyBtn = getEl('mcpTokenCopyBtn');
    if (mcpTokenCopyBtn) mcpTokenCopyBtn.addEventListener('click', async () => {
        if (!mcpStatus || !mcpStatus.token) return;
        try { await navigator.clipboard.writeText(mcpStatus.token); if (window.showToast) window.showToast('MCP token copied'); } catch (e) { if (window.showToast) window.showToast('Copy failed'); }
    });
    const mcpTokenRotateBtn = getEl('mcpTokenRotateBtn');
    if (mcpTokenRotateBtn) mcpTokenRotateBtn.addEventListener('click', () => saveMcpConfig({ rotate_token: true }, 'New MCP token generated'));
    const mcpCopyClientJsonBtn = getEl('mcpCopyClientJsonBtn');
    if (mcpCopyClientJsonBtn) mcpCopyClientJsonBtn.addEventListener('click', async () => {
        const snippet = getEl('mcpClientSnippet');
        if (!snippet) return;
        try { await navigator.clipboard.writeText(snippet.textContent || ''); if (window.showToast) window.showToast('Client JSON copied'); } catch (e) { if (window.showToast) window.showToast('Copy failed'); }
    });

    // ---- Remote Control settings pane + pairing approval modal (Step 5) ----
    let remoteStatusData = null;
    let remoteCurrentPairing = null;
    let remotePairingPollTimer = null;
    function remoteListRow(text, meta, buttons) {
        const row = document.createElement('div');
        row.className = 'remote-list-row';
        const left = document.createElement('span');
        left.textContent = text;
        const right = document.createElement('span');
        right.className = 'remote-row-meta';
        if (meta) right.textContent = meta;
        row.appendChild(left);
        (buttons || []).forEach(b => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'settings-action-btn mini';
            btn.textContent = b.label;
            btn.addEventListener('click', b.onClick);
            right.appendChild(document.createTextNode(' '));
            right.appendChild(btn);
        });
        row.appendChild(right);
        return row;
    }
    function fillRemoteList(id, rows, emptyText) {
        const box = getEl(id);
        if (!box) return;
        box.innerHTML = '';
        if (!rows.length) {
            const empty = document.createElement('div');
            empty.className = 'remote-list-empty';
            empty.textContent = emptyText;
            box.appendChild(empty);
            return;
        }
        rows.forEach(r => box.appendChild(r));
    }
    function renderRemoteStatus(s) {
        remoteStatusData = s || {};
        const d = remoteStatusData.direct || {};
        const t = remoteStatusData.tailscale || {};
        const hostOn = !!remoteStatusData.enabled;
        const hostToggle = getEl('remoteHostToggle');
        if (hostToggle) hostToggle.setAttribute('aria-checked', hostOn ? 'true' : 'false');
        const hostStatus = getEl('remoteHostStatus');
        if (hostStatus) hostStatus.textContent = hostOn
            ? (remoteStatusData.running
                ? 'Remote Host is running · Direct: ' + (d.running ? 'active on :' + d.port : 'off') + ' · Tailscale: ' + (t.serve_enabled ? 'active' : 'off')
                : 'Enabled — starting listeners…')
            : 'Off — turn on to let remote browsers connect.';
        const navLive = getEl('remoteNavLive'); if (navLive) navLive.hidden = !hostOn;

        const directToggle = getEl('remoteDirectToggle');
        if (directToggle) directToggle.setAttribute('aria-checked', d.enabled ? 'true' : 'false');
        const directStatus = getEl('remoteDirectStatus');
        if (directStatus) directStatus.textContent = d.error
            ? ('Error: ' + d.error)
            : (d.enabled ? (d.running ? ('Listening on port ' + d.port + ' (HTTPS + HTTP on one port)') : 'Enabled (not running)') : 'Off');
        const portInput = getEl('remoteDirectPort');
        if (portInput && document.activeElement !== portInput && d.port) portInput.value = d.port;
        const passInput = getEl('remotePasscode');
        if (passInput) passInput.value = d.passcode || '';
        const shareEl = getEl('remoteShareUrl');
        if (shareEl) shareEl.textContent = d.share_url ? ('Share URL: ' + d.share_url) : '';
        const qr = getEl('remoteQrImage');
        if (qr) { if (d.qr_png_data_url) qr.src = d.qr_png_data_url; else qr.removeAttribute('src'); }
        const mdns = getEl('remoteMdnsStatus'); if (mdns) mdns.textContent = d.mdns || '';
        const hk = getEl('remoteHostKey'); if (hk) hk.textContent = d.host_key ? ('Host key: ' + d.host_key) : '';

        const tsToggle = getEl('remoteTailscaleToggle');
        if (tsToggle) tsToggle.setAttribute('aria-checked', t.serve_enabled ? 'true' : 'false');
        const tsStatus = getEl('remoteTailscaleStatus');
        if (tsStatus) tsStatus.textContent = !t.installed
            ? 'Tailscale CLI not found — install Tailscale to enable Tailnet access.'
            : (!t.logged_in
                ? ('Tailscale installed but not logged in (' + (t.backend_state || 'unknown') + ') — run "tailscale up" on this PC.')
                : ('Connected · ' + (t.version || 'tailscale') + ' · ' + (t.dns_name || (t.self_ips && t.self_ips[0]) || 'this device') + (t.error ? ' — ' + t.error : '')));
        const tsUrl = getEl('remoteTailscaleUrl');
        if (tsUrl) tsUrl.textContent = t.serve_url ? ('Serve URL: ' + t.serve_url) : '';

        const peers = Array.isArray(remoteStatusData.peers) ? remoteStatusData.peers : [];
        fillRemoteList('remotePeerList', peers.map(p => remoteListRow(
            (p.name || p.dns_name || p.ip || 'Peer') + (p.online ? '' : ' (offline)'),
            (p.ip || '') + (p.os ? ' · ' + p.os : ''),
            p.wake_mac ? [{ label: 'Wake', onClick: () => remoteAction('/api/remote/wake', { mac: p.wake_mac, peer: p.dns_name || p.name }, 'Magic packet sent') }] : []
        )), 'No Tailscale peers found.');

        const trusted = Array.isArray(remoteStatusData.trusted) ? remoteStatusData.trusted : [];
        fillRemoteList('remoteTrustedList', trusted.map(x => remoteListRow(
            x.name || x.id, (x.ip || '') + (x.added ? ' · ' + x.added : ''),
            [{ label: 'Revoke', onClick: () => remoteAction('/api/remote/trusted/revoke', { id: x.id }, 'Device revoked') }]
        )), 'No trusted devices yet. Approving a pairing request with "Always Trust" adds one here.');

        const sessions = Array.isArray(remoteStatusData.sessions) ? remoteStatusData.sessions : [];
        fillRemoteList('remoteSessionList', sessions.map(x => remoteListRow(
            'Session ' + x.id + (x.peer ? ' · ' + x.peer : ''), (x.connected ? 'connected' : 'connecting') + ' · display ' + (x.display != null ? x.display : '?'),
            [{ label: 'Disconnect', onClick: () => remoteAction('/api/remote/session/disconnect', { id: x.id }, 'Session disconnected') }]
        )), 'No active remote sessions.');

        if (remoteStatusData.firewall && remoteStatusData.firewall.note) {
            setStatus(getEl('remoteSettingsStatus'), remoteStatusData.firewall.note);
        }
    }
    async function loadRemoteControlStatus() {
        try {
            const res = await fetch('/api/remote/status');
            renderRemoteStatus(await res.json());
        } catch (e) { setStatus(getEl('remoteSettingsStatus'), 'Failed to load Remote Control status', true); }
    }
    async function remoteAction(url, body, okMsg) {
        try {
            const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
            const data = await res.json();
            if (data && data.ok === false && data.error) setStatus(getEl('remoteSettingsStatus'), data.error, true);
            else if (okMsg && window.showToast) window.showToast(okMsg);
            if (data && data.status) renderRemoteStatus(data.status);
            else loadRemoteControlStatus();
        } catch (e) { setStatus(getEl('remoteSettingsStatus'), 'Remote action failed', true); }
    }
    async function pollRemotePairing() {
        const overlay = getEl('pairingApprovalOverlay');
        if (!overlay) return;
        if (!remoteStatusData || !remoteStatusData.enabled) { overlay.hidden = true; remoteCurrentPairing = null; return; }
        try {
            const res = await fetch('/api/remote/pairing/pending');
            if (!res.ok) return;
            const data = await res.json();
            const reqs = Array.isArray(data.requests) ? data.requests : [];
            if (!reqs.length) { overlay.hidden = true; remoteCurrentPairing = null; return; }
            const req = reqs[0];
            remoteCurrentPairing = req;
            const info = getEl('pairingDeviceInfo');
            if (info) info.textContent = 'Device: ' + (req.name || 'Unknown device') + '\nIP: ' + (req.ip || '?') + '\nConnection: ' + (req.scheme || (req.tls ? 'HTTPS' : 'HTTP')) + '\nRequested: ' + new Date((req.created || (Date.now() / 1000)) * 1000).toLocaleTimeString();
            overlay.hidden = false;
        } catch (e) {}
    }
    function startRemotePairingPoll() {
        if (remotePairingPollTimer) return;
        remotePairingPollTimer = setInterval(pollRemotePairing, 2000);
    }
    async function decideRemotePairing(decision) {
        if (!remoteCurrentPairing) return;
        const id = remoteCurrentPairing.id;
        const overlay = getEl('pairingApprovalOverlay');
        if (overlay) overlay.hidden = true;
        try {
            const res = await fetch('/api/remote/pairing/decision', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, decision }) });
            const data = await res.json();
            if (window.showToast) window.showToast(data.ok ? ({ once: 'Device allowed once', trust: 'Device trusted', deny: 'Pairing denied' }[decision] || 'Updated') : (data.error || 'Pairing decision failed'));
            remoteCurrentPairing = null;
            loadRemoteControlStatus();
        } catch (e) {}
    }
    const pairingDenyBtn = getEl('pairingDenyBtn'); if (pairingDenyBtn) pairingDenyBtn.addEventListener('click', () => decideRemotePairing('deny'));
    const pairingOnceBtn = getEl('pairingOnceBtn'); if (pairingOnceBtn) pairingOnceBtn.addEventListener('click', () => decideRemotePairing('once'));
    const pairingTrustBtn = getEl('pairingTrustBtn'); if (pairingTrustBtn) pairingTrustBtn.addEventListener('click', () => decideRemotePairing('trust'));
    const remoteHostToggle = getEl('remoteHostToggle');
    if (remoteHostToggle) remoteHostToggle.addEventListener('click', () => remoteAction('/api/remote/host', { enabled: !(remoteStatusData && remoteStatusData.enabled) }, null));
    const remoteTailscaleToggle = getEl('remoteTailscaleToggle');
    if (remoteTailscaleToggle) remoteTailscaleToggle.addEventListener('click', () => remoteAction('/api/remote/tailscale', { enabled: !(remoteStatusData && remoteStatusData.tailscale && remoteStatusData.tailscale.serve_enabled) }, null));
    const remoteDirectToggle = getEl('remoteDirectToggle');
    if (remoteDirectToggle) remoteDirectToggle.addEventListener('click', () => remoteAction('/api/remote/direct', { enabled: !(remoteStatusData && remoteStatusData.direct && remoteStatusData.direct.enabled) }, null));
    const remoteDirectSaveBtn = getEl('remoteDirectSaveBtn');
    if (remoteDirectSaveBtn) remoteDirectSaveBtn.addEventListener('click', () => {
        const port = parseInt((getEl('remoteDirectPort') || {}).value, 10);
        remoteAction('/api/remote/direct', { port }, 'Remote port saved');
    });
    const remoteRotateCodeBtn = getEl('remoteRotateCodeBtn');
    if (remoteRotateCodeBtn) remoteRotateCodeBtn.addEventListener('click', () => remoteAction('/api/remote/direct', { rotate_code: true }, 'Access code rotated'));
    const remoteCopyUrlBtn = getEl('remoteCopyUrlBtn');
    if (remoteCopyUrlBtn) remoteCopyUrlBtn.addEventListener('click', async () => {
        const url = remoteStatusData && remoteStatusData.direct && remoteStatusData.direct.share_url;
        if (!url) { if (window.showToast) window.showToast('No share URL yet — enable Direct Network first'); return; }
        try { await navigator.clipboard.writeText(url); if (window.showToast) window.showToast('Share URL copied'); } catch (e) { if (window.showToast) window.showToast('Copy failed'); }
    });
    const remoteFirewallBtn = getEl('remoteFirewallBtn');
    if (remoteFirewallBtn) remoteFirewallBtn.addEventListener('click', () => remoteAction('/api/remote/firewall/sync', {}, null));
    const remoteRefreshStatusBtn = getEl('remoteRefreshStatusBtn');
    if (remoteRefreshStatusBtn) remoteRefreshStatusBtn.addEventListener('click', () => loadRemoteControlStatus());
    const remoteOpenViewerBtn = getEl('remoteOpenViewerBtn');
    if (remoteOpenViewerBtn) remoteOpenViewerBtn.addEventListener('click', () => remoteAction('/api/remote/open-viewer', {}, 'Opening remote viewer'));
    startRemotePairingPoll();
    loadRemoteControlStatus();
    loadMcpStatus();

'''

anchor = "    function loadSettingsExtras() {"
assert s.count(anchor) == 1
s = s.replace(anchor, block + anchor)
p.write_text(s, encoding='utf-8')
print('PATCHED script.js len', len(s))
