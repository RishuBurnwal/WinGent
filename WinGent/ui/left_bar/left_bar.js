// Left Bar — wires the panel (left_bar.tsx, in the page from the start) once
// and reveals it; the splash overlay covers it until splashDone. Kept out of
// the monolithic script.js so the component stays self-contained in its own
// folder.
(function () {
    'use strict';

    function reveal(bar) {
        // rAF so the initial hidden state is committed before the transition.
        requestAnimationFrame(function () {
            bar.classList.add('revealed');
            var toggle = document.getElementById('leftBarToggle');
            if (toggle) toggle.classList.add('revealed');
        });
    }

    // Collapse toggle on the bar's edge: body.left-bar-collapsed shrinks the
    // bar to an icon rail (left_bar.css) and, through --left-bar-w
    // (css/style.css), moves what the bar places. The new places are laid
    // out once, at the click; then each part slides there from where it was
    // with translate alone, which the GPU does with no work for the page
    // frame by frame (owner, 2026-12-13: next to no cost). The bar keeps its
    // open width meanwhile (left-bar-animating): its edge slides while its
    // content slides back the other way, so the logo, the rail and the cog
    // stay put. Only the chat's frame (#mainGrid) changes its own width, its
    // text wrapping as it goes, so when something shows in it, it alone moves
    // its left edge frame by frame. A window resize still snaps.
    var SLIDE = { duration: 450, easing: 'cubic-bezier(0.25, 0.8, 0.25, 1)' };
    var HOLD = { duration: SLIDE.duration, easing: SLIDE.easing, fill: 'forwards' };
    // Placed by --left-bar-w by the left edge (the toggle, the mode's bot) or
    // centred right of the bar (the welcome words, the chat box, the toast):
    // either way each one's middle moves as far as it has to.
    var MOVERS = ['leftBarToggle', 'modeBot', 'welcomeHero', 'chatWrapper', 'appToast'];
    function middle(el) {
        var r = el.getBoundingClientRect();
        return r.left + r.width / 2;
    }
    function wireToggle(toggle) {
        var bar = document.getElementById('leftBar');
        var content = bar.querySelector('.left-bar-content');
        var grid = document.getElementById('mainGrid');
        var running = [];
        var current = null;
        toggle.addEventListener('click', function () {
            var body = document.body;
            // Where everything is now (mid-slide too); what is not shown stays out.
            var movers = MOVERS.map(function (id) { return document.getElementById(id); })
                .filter(function (el) {
                    return el && el.getClientRects().length && getComputedStyle(el).opacity !== '0';
                });
            var from = movers.map(middle);
            var edgeFrom = bar.getBoundingClientRect().right;
            var gridFrom = grid ? grid.getBoundingClientRect().left : 0;
            running.forEach(function (a) { a.cancel(); });
            running = [];

            body.classList.add('left-bar-animating');
            var collapsed = body.classList.toggle('left-bar-collapsed');
            var label = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
            toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
            toggle.setAttribute('aria-label', label);
            toggle.title = label;

            // Where everything goes: laid out once, here.
            var edge = parseFloat(getComputedStyle(body).getPropertyValue('--left-bar-w'));
            var open = bar.getBoundingClientRect().width;
            var to = movers.map(middle);
            var gridTo = grid ? grid.getBoundingClientRect().left : 0;

            function go(el, keyframes, timing) {
                var a = el.animate(keyframes, timing);
                running.push(a);
                return a;
            }
            var slide = go(bar, [{ translate: (edgeFrom - open) + 'px 0px' },
                                 { translate: (edge - open) + 'px 0px' }], HOLD);
            go(content, [{ translate: (open - edgeFrom) + 'px 0px' },
                         { translate: (open - edge) + 'px 0px' }], HOLD);
            movers.forEach(function (el, i) {
                var dx = from[i] - to[i];
                if (Math.abs(dx) >= 0.5) go(el, [{ translate: dx + 'px 0px' }, { translate: '0px 0px' }], SLIDE);
            });
            // In a new chat the frame is empty (the welcome words stand in its
            // place, unless Skills covers them): it just takes its new place.
            var hero = document.getElementById('welcomeHero');
            var empty = hero && !hero.classList.contains('hidden') && !body.classList.contains('skills-open');
            if (grid && !empty && Math.abs(gridFrom - gridTo) >= 0.5) {
                go(grid, [{ left: gridFrom + 'px' }, { left: gridTo + 'px' }], SLIDE);
            }
            // At the end the bar takes its own width at its place, in the same
            // frame as its slide goes.
            current = slide;
            slide.onfinish = function () {
                if (current !== slide) return;
                running.forEach(function (a) { a.cancel(); });
                running = [];
                body.classList.remove('left-bar-animating');
            };
        });
    }

    function revealWhenReady(bar) {
        // Reveal as soon as the bar is wired — the splash overlay still covers
        // it until splashDone, so there is no extra fade lag after the animation.
        reveal(bar);
    }

    // GitHub button: opens the repo. The click POSTs /api/open-github rather
    // than using a plain <a href>, because a link would navigate the pywebview
    // window itself instead of opening the system browser; the URL is fixed
    // server-side (service.py open_github). Every copy is wired: the footer's
    // and its copy in the Settings cover (cornerCopy).
    // MCP Server quick toggle (expanded sidebar button + collapsed rail pill).
    // Toggles the managed MCP HTTP server live through /api/mcp/toggle and
    // keeps the Settings -> MCP Server pane in sync via 'mcp:status-changed'.
    function applyMcpStatus(status) {
        var on = !!(status && (status.running || status.enabled));
        document.querySelectorAll('#mcpSidebarToggle, #mcpRailToggle').forEach(function (btn) {
            btn.classList.toggle('mcp-on', on);
            btn.setAttribute('aria-pressed', on ? 'true' : 'false');
            btn.title = on
                ? ('MCP active' + (status && status.url ? ' — ' + status.url : '') + ' (click to disable)')
                : 'MCP disabled — click to activate';
        });
        var state = document.getElementById('mcpSidebarState');
        if (state) state.textContent = on ? 'Active' : 'Off';
    }
    async function refreshMcpStatus() {
        try {
            var res = await fetch('/api/mcp/status');
            if (!res.ok) return;
            var data = await res.json();
            applyMcpStatus(data);
        } catch (e) { /* non-fatal */ }
    }
    async function toggleMcp() {
        var buttons = Array.from(document.querySelectorAll('#mcpSidebarToggle, #mcpRailToggle'));
        buttons.forEach(function (b) { b.disabled = true; });
        try {
            var res = await fetch('/api/mcp/toggle', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
            });
            var data = await res.json();
            applyMcpStatus(data);
            document.dispatchEvent(new CustomEvent('mcp:status-changed', { detail: data }));
            if (window.showToast) {
                if (!res.ok || data.error) window.showToast(data.error || 'MCP toggle failed');
                else window.showToast(data.running ? ('MCP activated — ' + data.url) : 'MCP disabled');
            }
        } catch (e) {
            if (window.showToast) window.showToast('MCP toggle failed');
        } finally {
            buttons.forEach(function (b) { b.disabled = false; });
        }
    }
    function wireMcpToggle() {
        var sidebarBtn = document.getElementById('mcpSidebarToggle');
        var railBtn = document.getElementById('mcpRailToggle');
        if (sidebarBtn) sidebarBtn.addEventListener('click', toggleMcp);
        if (railBtn) railBtn.addEventListener('click', toggleMcp);
        var gear = document.getElementById('mcpSidebarSettings');
        if (gear) gear.addEventListener('click', function () {
            document.dispatchEvent(new Event('open-settings'));
            setTimeout(function () {
                var nav = document.querySelector('.settings-nav-item[data-pane="mcp"]');
                if (nav) nav.click();
            }, 120);
        });
        document.addEventListener('mcp:status-changed', function (event) {
            if (event && event.detail) applyMcpStatus(event.detail);
        });
        document.addEventListener('open-settings', refreshMcpStatus);
        refreshMcpStatus();
    }

    function wireGithubLink() {
        document.querySelectorAll('.gh-link').forEach(function (link) {
            link.addEventListener('click', function () {
                fetch('/api/open-github', { method: 'POST' })
                    .catch(function () { /* non-fatal: the browser just doesn't open */ });
            });
        });
    }

    // Settings covers the whole window and hides the bar under it
    // (left_bar.css), so the bar's header stands in the cover's top corners: a
    // copy without the ids, laid out at the same spot, logo left, plus a copy
    // of the footer's GitHub button on the right.
    function cornerCopy(bar) {
        var cover = document.getElementById('settingsOverlay');
        var header = bar.querySelector('#leftBarHeader');
        if (!cover || !header || cover.querySelector('.settings-corners')) return;
        var copy = header.cloneNode(true);
        copy.removeAttribute('id');
        copy.className = 'settings-corners';
        var gh = bar.querySelector('#ghLink');
        if (gh) copy.appendChild(gh.cloneNode(true));
        copy.querySelectorAll('[id]').forEach(function (el) { el.removeAttribute('id'); });
        cover.insertBefore(copy, cover.firstChild);
    }

    // Activity Logs panel: opened from the sidebar Logs button or the collapsed rail.
    var logsTimer = null;
    function escHtml(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }
    function fmtLogTime(ev) {
        try { return new Date((ev.ts || 0) * 1000).toLocaleTimeString(); }
        catch (e) { return ev.iso || ''; }
    }
    function logMeta(ev) {
        var bits = [];
        if (ev.status) bits.push('status: ' + ev.status);
        if (ev.provider || ev.model) bits.push([ev.provider, ev.model].filter(Boolean).join(' / '));
        if (ev.mode) bits.push('mode: ' + ev.mode);
        if (ev.action_data) bits.push(JSON.stringify(ev.action_data));
        else if (ev.result && Object.keys(ev.result).length) bits.push(JSON.stringify(ev.result));
        else if (ev.payload) bits.push(JSON.stringify(ev.payload));
        else if (ev.actions) bits.push('actions: ' + ev.actions.map(function (a) { return a && a.type; }).join(', '));
        else if (ev.tasks) bits.push(JSON.stringify(ev.tasks));
        else if (ev.options && ev.options.length) bits.push('options: ' + ev.options.join(' | '));
        var text = bits.join(' · ');
        return text.length > 500 ? text.slice(0, 500) + '…' : text;
    }
    function renderLogs(events) {
        var list = document.getElementById('logsList');
        if (!list) return;
        var count = document.getElementById('logsCount');
        if (count) count.textContent = events.length + ' event' + (events.length === 1 ? '' : 's');
        if (!events.length) {
            list.innerHTML = '<div class="logs-empty">No activity logged yet.</div>';
            return;
        }
        list.innerHTML = events.slice().reverse().map(function (ev) {
            var meta = logMeta(ev);
            return '<div class="logs-row">' +
                '<div class="logs-row-head"><span>' + escHtml(fmtLogTime(ev)) + '</span>' +
                '<span class="logs-badge">' + escHtml(ev.kind || 'event') + '</span>' +
                (ev.action ? '<span class="logs-action">' + escHtml(ev.action) + '</span>' : '') +
                '</div>' +
                '<div class="logs-msg">' + escHtml(ev.message || '') + '</div>' +
                (meta ? '<div class="logs-meta">' + escHtml(meta) + '</div>' : '') +
                '</div>';
        }).join('');
    }
    function loadLogs() {
        return fetch('/api/logs?limit=300')
            .then(function (r) { return r.json(); })
            .then(function (data) { renderLogs((data && data.events) || []); })
            .catch(function () { /* non-fatal */ });
    }
    function openLogsPanel() {
        var overlay = document.getElementById('logsOverlay');
        if (!overlay) return;
        overlay.hidden = false;
        loadLogs();
        if (!logsTimer) logsTimer = setInterval(loadLogs, 2000);
    }
    function closeLogsPanel() {
        var overlay = document.getElementById('logsOverlay');
        if (overlay) overlay.hidden = true;
        if (logsTimer) { clearInterval(logsTimer); logsTimer = null; }
    }
    function wireLogsPanel() {
        var openBtn = document.getElementById('sidebarLogsBtn');
        if (openBtn) openBtn.addEventListener('click', openLogsPanel);
        var closeBtn = document.getElementById('logsCloseBtn');
        if (closeBtn) closeBtn.addEventListener('click', closeLogsPanel);
        var refreshBtn = document.getElementById('logsRefreshBtn');
        if (refreshBtn) refreshBtn.addEventListener('click', loadLogs);
        var clearBtn = document.getElementById('logsClearBtn');
        if (clearBtn) clearBtn.addEventListener('click', function () {
            fetch('/api/logs/clear', { method: 'POST' }).then(loadLogs).catch(function () {});
        });
        var overlay = document.getElementById('logsOverlay');
        if (overlay) overlay.addEventListener('click', function (event) {
            if (event.target === overlay) closeLogsPanel();
        });
        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') closeLogsPanel();
        });
        var rail = document.getElementById('leftBarRail');
        if (rail && !rail.querySelector('.logs-rail-btn')) {
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'rail-btn logs-rail-btn';
            btn.title = 'Activity Logs';
            btn.setAttribute('aria-label', 'Activity Logs');
            btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h10" /></svg>';
            btn.addEventListener('click', openLogsPanel);
            rail.appendChild(btn);
        }
    }

    // System services card in Settings -> Remote Control.
    function loadServices() {
        var statusEl = document.getElementById('serviceStatusLine');
        var select = document.getElementById('serviceSelect');
        var input = document.getElementById('serviceSearchInput');
        if (!select) return;
        var q = input ? input.value.trim() : '';
        if (statusEl) statusEl.textContent = 'Inspecting Windows services…';
        fetch('/api/system/services?limit=100&q=' + encodeURIComponent(q))
            .then(function (r) { return r.json(); })
            .then(function (data) {
                var rows = (data && data.services) || [];
                select.innerHTML = rows.map(function (s) {
                    return '<option value="' + escHtml(s.name) + '">' + escHtml(s.name) + ' — ' + escHtml(s.display_name || '') + ' (' + escHtml(s.status || '') + ')</option>';
                }).join('');
                var running = rows.filter(function (s) { return s.running; }).length;
                if (statusEl) {
                    statusEl.textContent = data && data.ok
                        ? rows.length + ' service(s) found · ' + running + ' running' + (data.admin ? '' : ' · run as administrator to start protected services')
                        : ((data && data.error) || 'Could not inspect services');
                }
            })
            .catch(function () { if (statusEl) statusEl.textContent = 'Could not inspect services'; });
    }
    function startService(name) {
        var statusEl = document.getElementById('serviceStatusLine');
        name = (name || '').trim();
        if (!name) { if (statusEl) statusEl.textContent = 'Pick a service first.'; return; }
        if (statusEl) statusEl.textContent = 'Starting ' + name + '…';
        fetch('/api/system/services/start', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name })
        }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
            .then(function (res) {
                var d = res.data || {};
                if (statusEl) statusEl.textContent = d.ok ? ('Started ' + name + (d.service && d.service.status ? ' (' + d.service.status + ')' : '') + '.') : ('Could not start ' + name + ': ' + (d.error || 'unknown error'));
                if (window.showToast) window.showToast(d.ok ? ('Service started: ' + name) : (d.error || ('Could not start ' + name)));
                loadServices();
            })
            .catch(function () { if (statusEl) statusEl.textContent = 'Could not start ' + name; });
    }
    function wireServiceControls() {
        var refresh = document.getElementById('serviceRefreshBtn');
        if (refresh) refresh.addEventListener('click', loadServices);
        var find = document.getElementById('serviceSearchBtn');
        if (find) find.addEventListener('click', loadServices);
        var input = document.getElementById('serviceSearchInput');
        if (input) input.addEventListener('keydown', function (event) { if (event.key === 'Enter') { event.preventDefault(); loadServices(); } });
        var start = document.getElementById('serviceStartBtn');
        if (start) start.addEventListener('click', function () {
            var select = document.getElementById('serviceSelect');
            startService(select ? select.value : '');
        });
        var ts = document.getElementById('serviceTailscaleOnBtn');
        if (ts) ts.addEventListener('click', function () { startService('Tailscale'); });
        loadServices();
    }

    // Once, a moment after DOMContentLoaded: when the bar's fetched markup
    // used to arrive, so everything keeps its order.
    var wired = false;
    function inject() {
        var bar = document.getElementById('leftBar');
        if (!bar || wired) return;
        wired = true;
        var toggle = document.getElementById('leftBarToggle');
        if (toggle) wireToggle(toggle);
        // Let dependent components (the settings button, New chat) wire up
        // their parts of the bar.
        document.dispatchEvent(new CustomEvent('leftbar:ready', { detail: { bar: bar } }));
        cornerCopy(bar);
        wireGithubLink();
        wireMcpToggle();
        wireLogsPanel();
        wireServiceControls();
        revealWhenReady(bar);
    }

    function schedule() { setTimeout(inject, 0); }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', schedule);
    } else {
        schedule();
    }
})();
