document.addEventListener('DOMContentLoaded', () => {
    // Splash screen: the intro (intro_animation.tsx, drawn in #splashOverlay
    // by the React page, index.tsx) posts 'splashDone' to this window when
    // finished.
    let pendingToast = null;   // a toast asked for under the splash (showToast)
    const splash = document.getElementById('splashOverlay');
    if (splash) {
        window.addEventListener('message', (e) => {
            if (e.data === 'splashDone') {
                splash.style.pointerEvents = 'none';
                splash.classList.add('fade-out');
                splash.addEventListener('transitionend', () => {
                    splash.remove();
                    if (pendingToast) {
                        const [message, ms] = pendingToast;
                        pendingToast = null;
                        window.showToast(message, ms);
                    }
                });
            }
        });
    }

    // Provider/model selection moved out of the floating button into
    // Settings → Model Selection (two dropdowns). See the selection logic below.

    // API Key Management - existence flags only (true/null), never actual keys
    const apiKeys = {
        openai: null,
        anthropic: null,
        google: null,
        groq: null,
        nvidia: null
    };


    // ============================================
    // PROVIDER / MODEL SELECTION (Settings → Model Selection)
    // Two dropdowns: pick a provider, then a model. The chosen pair is stored
    // in selectedProvider/selectedModel and drives /api/start-agent.
    // ============================================
    let selectedProvider = null;
    let selectedModel = null;
    let providersData = [];   // [{ id, name, models: [{ id, display_name }] }]

    // Query the chat input on demand (it's declared later in this closure).
    const getChatInput = () => document.querySelector('.chat-input');

    // The chat-box drop-up (model picker) — wired on 'chatinput:ready' below.
    let chatDropdown = null;

    // Expose the live (provider, model) selection so the chat-input wiring
    // (chat_input/chat_input.js) can read it. setProvider/setModel are the writers.
    window.getModelSelection = () => ({ provider: selectedProvider, model: selectedModel });

    // Small transient top-center notification (e.g. "Please set the provider in Settings").
    // Under the splash it would expire unseen, so the latest one waits until
    // the splash is gone (see the splash code at the top).
    let _toastTimer = null;
    window.showToast = (message, ms = 4000) => {
        const el = document.getElementById('appToast');
        if (!el || !message) return;
        if (document.getElementById('splashOverlay')) {
            pendingToast = [message, ms];
            return;
        }
        el.textContent = message;
        el.classList.add('active');
        clearTimeout(_toastTimer);
        _toastTimer = setTimeout(() => el.classList.remove('active'), ms);
    };

    // Persist the choice so it auto-loads next launch (selection only — keys stay
    // server-side). Partial: send just {provider}, just {model}, or both.
    const persistSelection = (updates) => {
        fetch('/api/last-selection', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(updates)
        }).catch(() => { /* non-fatal */ });
    };

    // Enable/disable the chat textarea (queried lazily — chat_input.js injects it).
    const gateInput = (enabled, placeholder) => {
        const ci = getChatInput();
        if (!ci) return;
        ci.disabled = !enabled;
        if (placeholder) ci.placeholder = placeholder;
    };

    // Models of the active provider (drives the chat drop-up menu).
    const activeProviderModels = () => {
        const p = providersData.find(x => x.id === selectedProvider);
        return (p && p.models) || [];
    };

    // THINKING, the drop-up right after the model picker: the picked model's
    // levels from llm_provider/thinking.json, lowest first (providersData's
    // models carry them). It starts on the lowest level that thinks and goes back
    // there when the model changes; chat_input.js sends it with the task
    // (window.getThinkingPick). Hidden for a model with no levels.
    const THINKING_LABELS = { off: 'Off', on: 'On', minimal: 'Minimal', low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra high', max: 'Max' };
    let thinkingDropdown = null;
    let thinkingLevel = null;
    const modelLevels = () => {
        const m = activeProviderModels().find(x => x.id === selectedModel);
        return (m && Array.isArray(m.thinking)) ? m.thinking : [];
    };
    // fresh: a model was just picked, so it starts on its lowest again.
    const refreshThinking = (fresh) => {
        if (!thinkingDropdown) return;
        const levels = modelLevels();
        const root = document.getElementById('chatThinkingDropdown');
        if (root) root.hidden = !levels.length;
        thinkingDropdown.setItems(levels.map(l => ({ value: l, label: THINKING_LABELS[l] || l })));
        if (fresh || !levels.includes(thinkingLevel)) thinkingLevel = levels.find(l => l !== 'off') || levels[0] || null;
        if (thinkingLevel) thinkingDropdown.select(thinkingLevel);
    };
    window.getThinkingPick = () => (modelLevels().includes(thinkingLevel) ? thinkingLevel : null);

    // Value stored in the chat model option: "provider|model".
    const chatModelValue = (pid, mid) => pid + '|' + mid;

    // Sync the home model drop-up: every provider with live models is one
    // category (header = provider name), all of its models listed under it.
    // Label = chosen model's name, else the provider name, else "select model".
    const refreshChatDropdown = () => {
        if (!chatDropdown) return;
        const items = [];
        providersData.forEach(p => {
            const list = p.models || [];
            if (!list.length) return;
            items.push({ header: true, label: p.name + (p.custom ? ' (Other API)' : '') });
            list.forEach(m => items.push({ value: chatModelValue(p.id, m.id), label: m.display_name }));
        });
        chatDropdown.setItems(items);
        chatDropdown.setDisabled(false);   // any listed model can be picked directly
        const active = providersData.find(x => x.id === selectedProvider);
        const activeModels = (active && active.models) || [];
        if (selectedModel && activeModels.some(m => m.id === selectedModel)) {
            chatDropdown.select(chatModelValue(selectedProvider, selectedModel));   // label = model name
        } else if (selectedProvider) {
            chatDropdown.setPlaceholder(active ? active.name : selectedProvider);   // label = provider name
        } else {
            chatDropdown.setPlaceholder('select model');
        }
        refreshThinking(false);
    };

    // Gate the chat input on whether the provider's key (or Vertex config, for
    // vertex models) is present; toast + reveal key rows if missing.
    const gateOnConfig = (providerId, modelId) => {
        if (!providerId || !modelId) { gateInput(false, 'Select a model…'); return; }
        if (modelId.includes('vertex')) {
            fetch('/api/vertex/status').then(r => r.json()).then(data => {
                if (data.project_id) { gateInput(true, 'Type your task...'); }
                else { gateInput(false, 'Configure GCP Vertex in Settings first...'); loadKeyStatus(); if (window.showToast) window.showToast('Configure GCP Vertex in Settings'); }
            }).catch(() => {});
            return;
        }
        fetch('/api/keys/status').then(r => r.json()).then(status => {
            if (status[providerId]) { gateInput(true, 'Type your task...'); }
            else { gateInput(false, 'Add the API key in Settings first...'); loadKeyStatus(); if (window.showToast) window.showToast('Add the ' + providerId + ' API key in Settings'); }
        }).catch(() => {});
    };

    // Provider chosen in Settings: clear the model, persist, refresh the drop-up,
    // and keep the input disabled until a model is picked.
    const setProvider = (providerId) => {
        selectedProvider = providerId || null;
        selectedModel = null;
        persistSelection({ provider: selectedProvider, model: null });
        refreshChatDropdown();
        gateInput(false, providerId ? 'Select a model…' : 'Select a model in Settings to start...');
        if (providerId) {
            fetch('/api/keys/status').then(r => r.json()).then(s => {
                if (!s[providerId]) { loadKeyStatus(); if (window.showToast) window.showToast('Add the ' + providerId + ' API key in Settings'); }
            }).catch(() => {});
        }
    };

    // Model chosen in the home drop-up ("provider|model"): store provider +
    // model together, relabel the drop-up, gate the input on that provider's key.
    const pickChatModel = (combined) => {
        const value = String(combined || '');
        const idx = value.indexOf('|');
        if (idx <= 0) return;
        const pid = value.slice(0, idx);
        const mid = value.slice(idx + 1);
        selectedProvider = pid;
        selectedModel = mid || null;
        persistSelection({ provider: selectedProvider, model: selectedModel });
        if (providerDropdown) providerDropdown.select(pid);
        refreshChatDropdown();
        refreshThinking(true);
        gateOnConfig(selectedProvider, selectedModel);
    };

    // On launch: load the saved provider/model and apply it, or prompt if unusable.
    // The prompt shows only on the first (launch) restore, not when the list is
    // refreshed after saving a custom provider.
    let launchRestoreDone = false;
    const restoreSelection = () => {
        fetch('/api/last-selection').then(r => r.json()).then(sel => {
            sel = sel || {};
            const known = providersData.find(p => p.id === sel.provider);
            if (!sel.provider || !known) {                 // nothing usable saved
                refreshChatDropdown();                     // "select model"
                if (!launchRestoreDone && window.showToast) window.showToast('Please set the provider in Settings');
                launchRestoreDone = true;
                return;
            }
            launchRestoreDone = true;
            fetch('/api/keys/status').then(r => r.json()).then(status => {
                // Apply the saved selection ONLY if the provider still has a key (or, for
                // google, Vertex is configured). A keyless provider can't be selected, so a
                // saved-but-now-keyless one reverts to "select model" + a disabled input.
                const finalize = (available) => {
                    if (!available) {
                        selectedProvider = null;
                        selectedModel = null;
                        if (providerDropdown) providerDropdown.setPlaceholder('Select a provider…');
                        refreshChatDropdown();
                        gateInput(false, 'Add the API key in Settings first...');
                        if (window.showToast) window.showToast('Add the ' + (known.name || sel.provider) + ' API key in Settings');
                        return;
                    }
                    selectedProvider = sel.provider;
                    if (providerDropdown) providerDropdown.select(sel.provider);
                    const models = known.models || [];
                    if (sel.model && models.some(m => m.id === sel.model)) selectedModel = sel.model;
                    refreshChatDropdown();
                    if (selectedModel) gateOnConfig(sel.provider, selectedModel);
                    else gateInput(false, 'Select a model…');
                };

                if (status[sel.provider]) {
                    finalize(true);
                } else if (sel.provider === 'google') {
                    // Google can also be enabled via Vertex (no direct API key).
                    fetch('/api/vertex/status').then(r => r.json())
                        .then(d => finalize(!!d.project_id)).catch(() => finalize(false));
                } else {
                    finalize(false);
                }
            }).catch(() => { refreshChatDropdown(); });
        }).catch(() => { refreshChatDropdown(); });
    };

    // Lightweight custom dropdown — NOT a native <select>, which can't give us the
    // glass menu, the per-option "why it's unavailable" hint, or a disabled option
    // that toasts instead of selecting. items: [{ value, label, disabled, hint, disabledMsg }].
    const makeDropdown = (rootId, onChange) => {
        const root = document.getElementById(rootId);
        if (!root) return null;
        const trigger = root.querySelector('.model-dropdown-trigger');
        const valueEl = root.querySelector('.model-dropdown-value');
        const menu = root.querySelector('.model-dropdown-menu');
        let value = '';

        // Clicks inside the menu (its padding, the scrollbar) must NOT bubble to the
        // document close-handler — only choosing an option closes the dropdown. Without
        // this, interacting with the scrollbar collapses the list.
        if (menu) menu.addEventListener('click', (e) => e.stopPropagation());

        // Wheel/trackpad scrolling: WebKit (the WKWebView host) refuses to natively
        // async-scroll this overflow menu because it sits inside a position:fixed +
        // transform + backdrop-filter subtree, so long lists (e.g. OpenRouter's ~17
        // models) looked frozen and the top items were unreachable. Programmatic
        // scrollTop DOES work there, so drive it ourselves from the wheel event (which
        // real trackpad/wheel input fires regardless). No-op when nothing overflows, so
        // the short settings provider list is unaffected.
        if (menu) menu.addEventListener('wheel', (e) => {
            if (menu.scrollHeight <= menu.clientHeight) return;
            const step = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
            menu.scrollTop += step;
            e.preventDefault();
        }, { passive: false });

        trigger.addEventListener('click', (e) => {
            e.stopPropagation();
            if (root.classList.contains('disabled')) return;
            const willOpen = !root.classList.contains('open');
            document.querySelectorAll('.model-dropdown.open').forEach(d => d.classList.remove('open'));
            if (willOpen) root.classList.add('open');
        });

        const api = {
            get value() { return value; },
            setDisabled(d) { root.classList.toggle('disabled', !!d); },
            setPlaceholder(text) {
                value = '';
                valueEl.innerHTML = '';
                valueEl.textContent = text;
                valueEl.classList.add('placeholder');
            },
            setItems(items) {
                menu.innerHTML = '';
                if (!items.length) {
                    const empty = document.createElement('div');
                    empty.className = 'model-dropdown-empty';
                    empty.textContent = 'None';
                    menu.appendChild(empty);
                    return;
                }
                items.forEach(it => {
                    if (it.header) {
                        // Category heading (e.g. a provider name) inside the menu.
                        const head = document.createElement('div');
                        head.className = 'model-dropdown-header';
                        head.textContent = it.label;
                        menu.appendChild(head);
                        return;
                    }
                    const opt = document.createElement('div');
                    opt.className = 'model-dropdown-option' + (it.disabled ? ' model-dropdown-option--disabled' : '');
                    opt.dataset.value = it.value;
                    const label = document.createElement('span');
                    label.className = 'model-dropdown-option-label';
                    label.textContent = it.label;
                    opt.appendChild(label);
                    if (it.disabled) {
                        // Show why it can't be picked (e.g. no API key).
                        const hint = document.createElement('span');
                        hint.className = 'model-dropdown-option-hint';
                        hint.textContent = it.hint || 'unavailable';
                        opt.appendChild(hint);
                    }
                    opt.addEventListener('click', (e) => {
                        e.stopPropagation();
                        // A disabled option (no key) can't be selected — toast the disclaimer
                        // and keep the menu open so the rest stay visible.
                        if (it.disabled) {
                            if (window.showToast && it.disabledMsg) window.showToast(it.disabledMsg);
                            return;
                        }
                        api.select(it.value);
                        root.classList.remove('open');
                        if (onChange) onChange(it.value);
                    });
                    menu.appendChild(opt);
                });
            },
            select(v) {
                value = v || '';
                let chosen = null;
                menu.querySelectorAll('.model-dropdown-option').forEach(o => {
                    const match = o.dataset.value === String(v);
                    o.classList.toggle('selected', match);
                    if (match) chosen = o;
                });
                if (chosen) {
                    valueEl.innerHTML = '';
                    const label = document.createElement('span');
                    label.textContent = chosen.querySelector('.model-dropdown-option-label').textContent;
                    valueEl.appendChild(label);
                    valueEl.classList.remove('placeholder');
                }
            },
        };
        return api;
    };

    const providerDropdown = makeDropdown('providerDropdown', (providerId) => {
        if (providerId) setProvider(providerId);   // model is now chosen in the chat drop-up
    });

    // Other API form's dropdowns: Protocol and Thinking effort.
    const protocolDropdown = makeDropdown('customProtocolDropdown', () => {});
    const effortDropdown = makeDropdown('customEffortDropdown', () => {});
    if (protocolDropdown) {
        protocolDropdown.setItems([
            { value: 'anthropic', label: 'anthropic' },
            { value: 'openai', label: 'openai (Chat Completions)' },
            { value: 'openai_responses', label: 'openai_responses (Responses)' },
        ]);
        protocolDropdown.select('anthropic');
    }
    if (effortDropdown) {
        effortDropdown.setItems([
            { value: 'low', label: 'Default (low)' },
            { value: 'off', label: 'Off' },
            { value: 'medium', label: 'Medium' },
            { value: 'high', label: 'High' },
            { value: 'max', label: 'Max' },
        ]);
        effortDropdown.select('low');
    }

    // Close any open dropdown when clicking elsewhere.
    document.addEventListener('click', () => {
        document.querySelectorAll('.model-dropdown.open').forEach(d => d.classList.remove('open'));
    });

    // Populate the Provider dropdown from providersData, restoring any current
    // selection so reopening Settings shows the active choice. Providers with NO API
    // key are shown greyed + non-selectable (clicking one toasts a disclaimer) so the
    // user can't pick a model — and thus can't start the agent — without a key. Kept in
    // sync with apiKeys, which loadKeyStatus / save / delete refresh.
    const populateProviderSelect = () => {
        if (!providerDropdown) return;
        providerDropdown.setItems(providersData.map(p => ({
            value: p.id,
            label: p.name,
            disabled: !apiKeys[p.id],
            hint: 'API key needed',
            disabledMsg: 'Add the ' + p.name + ' API key in Settings first',
        })));
        if (selectedProvider) providerDropdown.select(selectedProvider);
        else providerDropdown.setPlaceholder(providersData.length ? 'Select a provider…' : 'No providers found');
    };

    // Fetch providers and populate the dropdowns.
    const loadData = () => {
        return fetch('/api/providers')
            .then(response => response.json())
            .then(providers => {
                providersData = Array.isArray(providers) ? providers : [];
                populateProviderSelect();
                refreshChatDropdown();
                restoreSelection();   // auto-load the last provider/model on launch
            })
            .catch(err => {
                console.error('Failed to load providers:', err);
                providersData = [];
                populateProviderSelect();
                refreshChatDropdown();
                restoreSelection();
            });
    };

    // The settings button now lives in the left bar footer (settings/ component),
    // so it no longer needs JS positioning next to the LLM button.

    // Load immediately
    loadData();

    // Load API key status on startup
    fetch('/api/keys/status')
        .then(res => res.json())
        .then(status => {
            Object.keys(status).forEach(provider => {
                apiKeys[provider] = status[provider] ? true : null;
            });
            populateProviderSelect();   // re-gate the provider dropdown now keys are known
        })
        .catch(err => console.error('Failed to load key status:', err));

    // Google Chrome is never downloaded (utils/chrome.py): while it is not
    // installed, a small popup says so once the intro is over (/api/chrome).
    const showChromePopup = (message) => {
        if (document.getElementById('chromePopup')) return;
        const overlay = document.createElement('div');
        overlay.id = 'chromePopup';
        overlay.className = 'chrome-popup-overlay';
        overlay.innerHTML = '<div class="chrome-popup" role="alertdialog" aria-modal="true">'
            + '<p class="chrome-popup-text"></p>'
            + '<button type="button" class="chrome-popup-ok">OK</button></div>';
        overlay.querySelector('.chrome-popup-text').textContent = message;
        overlay.querySelector('.chrome-popup-ok').addEventListener('click', () => overlay.remove());
        document.body.appendChild(overlay);
    };
    fetch('/api/chrome')
        .then(res => res.json())
        .then(d => {
            if (d.installed !== false) return;
            const message = d.message || 'Chrome is not installed on this system. Please install it.';
            // After the intro: the splash is removed once it has faded out
            const whenSplashGone = () => {
                if (document.getElementById('splashOverlay')) return setTimeout(whenSplashGone, 300);
                showChromePopup(message);
            };
            whenSplashGone();
        })
        .catch(err => console.error('Failed to check for Chrome:', err));

    // Wire the chat-box drop-up (model picker) once chat_input.js injects it. It
    // reuses makeDropdown; picking a model calls setModel. Clicking it with no
    // provider set nudges the user to Settings.
    const wireChatDropdown = () => {
        if (chatDropdown) return;
        chatDropdown = makeDropdown('chatModelDropdown', (value) => { if (value) pickChatModel(value); });
        if (!chatDropdown) return;
        thinkingDropdown = makeDropdown('chatThinkingDropdown', (level) => { if (level) thinkingLevel = level; });
        const trig = document.querySelector('#chatModelDropdown .model-dropdown-trigger');
        if (trig) trig.addEventListener('click', () => {
            const anyModels = providersData.some(p => (p.models || []).length);
            if (!anyModels && window.showToast) window.showToast('Add an API key in Settings to fetch models');
        });
        refreshChatDropdown();   // sync label/menu from any already-restored selection
    };
    if (document.querySelector('#chatModelDropdown')) wireChatDropdown();
    else document.addEventListener('chatinput:ready', wireChatDropdown);

    // ============================================
    // SETTINGS PANEL - Open / Close
    // ============================================
    const settingsOverlay = document.getElementById('settingsOverlay');
    const settingsSaveBtn = document.getElementById('settingsSaveBtn');
    const settingsMenuView = document.getElementById('settingsMenuView');
    const settingsModelView = document.getElementById('settingsModelView');
    const settingsApikeysView = document.getElementById('settingsApikeysView');
    const settingsRemoteView = document.getElementById('settingsRemoteView');

    // Helper: seal a provider row (key exists)
    const sealProviderRow = (row) => {
        const input = row.querySelector('.settings-provider-input');
        const deleteBtn = row.querySelector('.settings-delete-btn');
        const fetchBtn = row.querySelector('.settings-fetch-models-btn');
        if (!input) return;
        input.value = '';
        input.placeholder = 'API Key already exists';
        input.disabled = true;
        if (deleteBtn) deleteBtn.style.display = 'flex';
        if (fetchBtn) fetchBtn.style.display = 'inline-flex';
        const pill = row.querySelector('.settings-model-pill');
        if (pill && !row.classList.contains('custom-provider-row')) {
            pill.style.display = 'inline-flex';
            if (typeof refreshProviderModelPills === 'function') refreshProviderModelPills();
        }
    };

    // Helper: unseal a provider row (no key)
    const unsealProviderRow = (row) => {
        const input = row.querySelector('.settings-provider-input');
        const deleteBtn = row.querySelector('.settings-delete-btn');
        const fetchBtn = row.querySelector('.settings-fetch-models-btn');
        const provider = row.dataset.provider;
        const placeholders = { openai: 'sk-...', anthropic: 'sk-ant-...', google: 'AIza...', groq: 'gsk_...', nvidia: 'nvapi-...' };
        if (!input) return;
        input.value = '';
        input.placeholder = placeholders[provider] || 'Enter API key...';
        input.disabled = false;
        if (deleteBtn) deleteBtn.style.display = 'none';
        // Search-service rows (searchapi/sofya/specstream) are not LLM providers: no model fetch there.
        if (fetchBtn) fetchBtn.style.display = ['openai', 'anthropic', 'google', 'groq', 'nvidia'].includes(provider) ? 'inline-flex' : 'none';
        const pill = row.querySelector('.settings-model-pill');
        if (pill) pill.style.display = 'none';
    };

    // Load key status from backend
    const loadKeyStatus = () => {
        fetch('/api/keys/status')
            .then(res => res.json())
            .then(status => {
                document.querySelectorAll('.settings-provider-row').forEach(row => {
                    if (row.classList.contains('custom-provider-row') || !row.querySelector('.settings-provider-input')) return;
                    const provider = row.dataset.provider;
                    if (status[provider]) {
                        sealProviderRow(row);
                    } else {
                        unsealProviderRow(row);
                    }
                });
                // Mirror into apiKeys so the provider dropdown gates correctly, then re-gate.
                document.querySelectorAll('.settings-provider-row').forEach(row => {
                    const provider = row.dataset.provider;
                    apiKeys[provider] = status[provider] ? true : null;
                });
                // Custom ("Other API") providers are not built-in rows: mirror them too.
                Object.keys(status || {}).forEach(provider => {
                    apiKeys[provider] = status[provider] ? true : null;
                });
                populateProviderSelect();
                if (typeof refreshProviderModelPills === 'function') refreshProviderModelPills();
                // If Google has no API key, check if Vertex is configured instead
                if (!status['google']) {
                    fetch('/api/vertex/status')
                        .then(res => res.json())
                        .then(data => {
                            if (data.project_id) {
                                const googleRow = document.querySelector('.settings-provider-row[data-provider="google"]');
                                if (googleRow) {
                                    sealProviderRow(googleRow);
                                    const input = googleRow.querySelector('.settings-provider-input');
                                    if (input) input.placeholder = 'Vertex AI configured';
                                }
                                // Vertex counts as "google available" for provider gating.
                                apiKeys['google'] = true;
                                populateProviderSelect();
                            }
                        })
                        .catch(() => {});
                }
            })
            .catch(err => console.error('Failed to load key status:', err));
    };

    // ============================================
    // OTHER API (custom providers) + AUTO API FALLBACK
    // ============================================
    const customApiOverlay = document.getElementById('customApiOverlay');
    const customApiAddBtn = document.getElementById('customApiAddBtn');
    const customProviderList = document.getElementById('customProviderList');
    const customApiName = document.getElementById('customApiName');
    const customApiBaseUrl = document.getElementById('customApiBaseUrl');
    const customApiKey = document.getElementById('customApiKey');
    const customApiContext = document.getElementById('customApiContext');
    const customApiMaxOutput = document.getElementById('customApiMaxOutput');
    const customApiError = document.getElementById('customApiError');
    const customApiFormTitle = document.getElementById('customApiFormTitle');
    const autoFallbackToggle = document.getElementById('autoFallbackToggle');
    let customProvidersData = [];
    let editingCustomId = null;

    const TRASH_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>';

    function inlineRenameCustomProvider(p, nameEl, metaEl, row) {
        if (row.querySelector('.custom-rename-box')) return;
        const box = document.createElement('span');
        box.className = 'custom-rename-box';
        const input = document.createElement('input');
        input.type = 'text';
        input.className = 'custom-rename-input';
        input.value = p.name || '';
        input.placeholder = 'Provider name';
        input.setAttribute('aria-label', 'Rename Other API');
        const save = document.createElement('button');
        save.type = 'button'; save.className = 'settings-action-btn mini'; save.textContent = 'Save';
        const cancel = document.createElement('button');
        cancel.type = 'button'; cancel.className = 'settings-action-btn mini'; cancel.textContent = 'Cancel';
        const close = () => {
            box.remove();
            nameEl.style.display = '';
            metaEl.style.display = '';
        };
        save.addEventListener('click', async () => {
            const newName = input.value.trim();
            if (!newName) { if (window.showToast) window.showToast('Name is required'); return; }
            try {
                const res = await fetch('/api/custom-providers/rename', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ id: p.id, name: newName }),
                });
                const d = await res.json();
                if (!res.ok || d.error) { if (window.showToast) window.showToast(d.error || 'Rename failed'); return; }
                afterCustomProviderChange();
                if (window.showToast) window.showToast('Renamed to ' + newName);
            } catch (e) { if (window.showToast) window.showToast('Rename failed'); }
        });
        cancel.addEventListener('click', close);
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') save.click();
            if (e.key === 'Escape') cancel.click();
        });
        box.append(input, save, cancel);
        nameEl.style.display = 'none';
        metaEl.style.display = 'none';
        row.insertBefore(box, nameEl.nextSibling);
        input.focus();
        input.select();
    }

    function renderCustomProviders() {
        if (!customProviderList) return;
        customProviderList.innerHTML = '';
        customProvidersData.forEach(p => {
            const row = document.createElement('div');
            row.className = 'settings-provider-row custom-provider-row';
            row.dataset.provider = p.id;
            const name = document.createElement('span');
            name.className = 'settings-provider-name custom-provider-name';
            name.textContent = p.name;
            name.title = p.base_url;
            const meta = document.createElement('span');
            meta.className = 'custom-provider-meta';
            meta.textContent = (p.protocol_label || p.protocol) + ' · ' + p.base_url + ' · ' + (p.has_key ? 'Key saved' : 'No API key');
            const models = document.createElement('button');
            models.type = 'button';
            models.className = 'custom-provider-edit custom-provider-models';
            models.textContent = 'Models';
            models.title = 'Pick or manage models for ' + p.name;
            models.addEventListener('click', () => openFetchModelsWindow(p.id, p.name));
            const edit = document.createElement('button');
            edit.type = 'button';
            edit.className = 'custom-provider-edit';
            edit.textContent = 'Edit';
            edit.addEventListener('click', () => openCustomApiForm(p));
            const rename = document.createElement('button');
            rename.type = 'button';
            rename.className = 'custom-provider-edit custom-provider-rename';
            rename.textContent = 'Rename';
            rename.title = 'Rename this Other API provider';
            rename.addEventListener('click', () => inlineRenameCustomProvider(p, name, meta, row));
            const del = document.createElement('button');
            del.type = 'button';
            del.className = 'settings-delete-btn custom-provider-delete';
            del.title = 'Remove Other API';
            del.style.display = 'flex';
            del.innerHTML = TRASH_SVG;
            del.addEventListener('click', () => deleteCustomProvider(p));
            row.append(name, meta, models, edit, rename, del);
            customProviderList.appendChild(row);
        });
    }

    function loadCustomProviders() {
        fetch('/api/custom-providers')
            .then(r => r.json())
            .then(data => {
                customProvidersData = Array.isArray(data.providers) ? data.providers : [];
                renderCustomProviders();
                if (autoFallbackToggle) {
                    autoFallbackToggle.setAttribute('aria-checked', data.auto_fallback === false ? 'false' : 'true');
                }
            })
            .catch(err => console.error('Failed to load custom providers:', err));
    }

    function openCustomApiForm(existing) {
        if (!customApiOverlay) return;
        editingCustomId = existing ? existing.id : null;
        if (customApiFormTitle) customApiFormTitle.textContent = existing ? ('Edit Other API — ' + (existing.name || '')) : 'Other API';
        customApiName.value = existing ? (existing.name || '') : '';
        updateCustomModelsProviderName();
        customApiBaseUrl.value = existing ? (existing.base_url || '') : '';
        customApiKey.value = '';
        customApiKey.placeholder = existing && existing.has_key ? 'API key already exists' : 'sk-...';
        customApiContext.value = existing ? (existing.context_window || '') : '';
        customApiMaxOutput.value = existing ? (existing.max_output || '') : '';
        if (protocolDropdown) protocolDropdown.select(existing ? existing.protocol : 'anthropic');
        if (effortDropdown) effortDropdown.select(existing ? (existing.thinking_effort || 'low') : 'low');
        if (customApiError) customApiError.textContent = '';
        customFormModels = [];
        customFormSelected = null;
        renderCustomFormModels();
        updateCustomModelsNote(existing ? 'Click Fetch models to load or refresh the model list'
            : "Click Fetch models to load the API's /models list");
        if (existing) {
            fetch('/api/models?provider=' + encodeURIComponent(existing.id))
                .then(r => r.json())
                .then(d => {
                    if (editingCustomId !== existing.id) return;
                    customFormModels = Array.isArray(d.models) ? d.models : [];
                    customFormSelected = Array.isArray(d.selected) ? d.selected : null;
                    renderCustomFormModels();
                    updateCustomModelsNote(customFormModels.length + ' model(s) loaded — tick the ones to use');
                })
                .catch(() => {});
        }
        customApiOverlay.classList.add('active');
    }

    function closeCustomApiForm() {
        if (customApiOverlay) customApiOverlay.classList.remove('active');
        editingCustomId = null;
    }

    function afterCustomProviderChange() {
        loadCustomProviders();
        loadKeyStatus();
        loadData();
        if (typeof refreshProviderModelPills === 'function') refreshProviderModelPills();
    }

    function saveCustomApiForm() {
        if (!customApiOverlay) return;
        const name = customApiName.value.trim();
        const baseUrl = customApiBaseUrl.value.trim();
        if (!name) { customApiError.textContent = 'Name is required'; return; }
        if (!/^https?:\/\//i.test(baseUrl)) { customApiError.textContent = 'Base URL must start with http:// or https://'; return; }
        const body = {
            id: editingCustomId || undefined,
            name: name,
            protocol: (protocolDropdown && protocolDropdown.value) || 'anthropic',
            base_url: baseUrl,
            api_key: customApiKey.value.trim(),
            context_window: customApiContext.value.trim(),
            max_output: customApiMaxOutput.value.trim(),
            thinking_effort: (effortDropdown && effortDropdown.value) || 'low',
        };
        customApiError.textContent = '';
        if (customFormModels.length && !checkedValues(document.getElementById('customApiModelList')).length) {
            customApiError.textContent = 'Tick at least one model to use (or fetch the models again).';
            return;
        }
        fetch('/api/custom-providers/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        })
            .then(r => r.json().then(d => ({ ok: r.ok, d })))
            .then(({ ok, d }) => {
                if (!ok || d.error) {
                    customApiError.textContent = d.error || 'Failed to save Other API';
                    return;
                }
                const savedId = d.provider && d.provider.id;
                let savedSel = Promise.resolve();
                if (savedId && customFormModels.length) {
                    const ticked = checkedValues(document.getElementById('customApiModelList'));
                    savedSel = fetch('/api/models/selection', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ provider: savedId, models: ticked }),
                    }).catch(() => {});
                }
                savedSel.then(() => {
                    closeCustomApiForm();
                    afterCustomProviderChange();
                    if (window.showToast) window.showToast('Other API saved: ' + name);
                });
            })
            .catch(() => { customApiError.textContent = 'Failed to save Other API'; });
    }

    function deleteCustomProvider(p) {
        fetch('/api/custom-providers/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: p.id }),
        })
            .then(r => r.json())
            .then(() => {
                if (fetchPopupProvider === p.id) closeFetchModelsWindow();
                if (p.id === selectedProvider) {
                    selectedProvider = null;
                    selectedModel = null;
                    persistSelection({ provider: null, model: null });
                    gateInput(false, 'Select a model in Settings to start...');
                    const ci = getChatInput(); if (ci) ci.value = '';
                    refreshChatDropdown();
                }
                afterCustomProviderChange();
                if (window.showToast) window.showToast('Removed ' + p.name);
            })
            .catch(err => console.error('Failed to delete custom provider:', err));
    }

    if (customApiAddBtn) customApiAddBtn.addEventListener('click', () => openCustomApiForm(null));
    const customApiCancelBtn = document.getElementById('customApiCancelBtn');
    const customApiSaveBtn = document.getElementById('customApiSaveBtn');
    const customApiCloseBtn = document.getElementById('customApiCloseBtn');
    if (customApiCloseBtn) customApiCloseBtn.addEventListener('click', closeCustomApiForm);
    if (customApiCancelBtn) customApiCancelBtn.addEventListener('click', closeCustomApiForm);
    if (customApiSaveBtn) customApiSaveBtn.addEventListener('click', saveCustomApiForm);
    if (customApiOverlay) {
        customApiOverlay.addEventListener('click', (e) => { if (e.target === customApiOverlay) closeCustomApiForm(); });
    }
    if (autoFallbackToggle) {
        autoFallbackToggle.addEventListener('click', () => {
            const next = autoFallbackToggle.getAttribute('aria-checked') !== 'true';
            autoFallbackToggle.setAttribute('aria-checked', next ? 'true' : 'false');
            fetch('/api/fallback', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ auto_fallback: next }),
            })
                .then(r => r.json())
                .then(d => {
                    if (window.showToast) window.showToast(d.auto_fallback ? 'Auto API fallback on' : 'Auto API fallback off');
                })
                .catch(() => { autoFallbackToggle.setAttribute('aria-checked', next ? 'false' : 'true'); });
        });
    }

    // Delete button handlers: one on the list, as the search services' rows
    // come after this runs (index.tsx SearchServiceRows)
    const providerList = document.querySelector('.settings-provider-list');
    if (providerList) {
        providerList.addEventListener('click', async (e) => {
            // "Fetch models" button on each fixed-provider row: saves the typed key (if any)
            // and opens the Fetch models window with the live /models list.
            if (e.target.closest('.settings-fetch-models-btn')) {
                const fetchRow = e.target.closest('.settings-provider-row');
                if (!fetchRow || fetchRow.classList.contains('custom-provider-row')) return;
                const pid = fetchRow.dataset.provider;
                const keyInput = fetchRow.querySelector('.settings-provider-input');
                const typedKey = keyInput && !keyInput.disabled ? keyInput.value.trim() : '';
                if (typedKey) {
                    try {
                        const res = await fetch('/api/keys/save', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ provider: pid, key: typedKey }),
                        });
                        if (res.ok) {
                            sealProviderRow(fetchRow);
                            apiKeys[pid] = true;
                            populateProviderSelect();
                        }
                    } catch (err) { console.error('Failed to save key:', err); }
                }
                const nameEl = fetchRow.querySelector('.settings-provider-name');
                openFetchModelsWindow(pid, nameEl ? nameEl.textContent.trim() : pid);
                return;
            }
            if (!e.target.closest('.settings-delete-btn')) return;
            const row = e.target.closest('.settings-provider-row');
            if (row.classList.contains('custom-provider-row')) return;  // custom rows have their own delete handler
            const provider = row.dataset.provider;

            fetch('/api/keys/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ provider })
            })
            .then(res => res.json())
            .then(() => {
                unsealProviderRow(row);
                if (fetchPopupProvider === provider) closeFetchModelsWindow();
                // Clear in-memory flag
                apiKeys[provider] = null;
                // Lock input and reset if deleted key belongs to the active provider —
                // the chat box reverts to "select model" and the agent can't start.
                if (provider === selectedProvider) {
                    selectedProvider = null;
                    selectedModel = null;
                    persistSelection({ provider: null, model: null });
                    gateInput(false, 'Select a model in Settings to start...');
                    const ci = getChatInput(); if (ci) ci.value = '';
                    refreshChatDropdown();      // chat drop-up back to "select model"
                }
                // Always re-gate the provider dropdown so the now-keyless provider greys out.
                populateProviderSelect();
            })
            .catch(err => console.error('Failed to delete key:', err));
        });
    }

    // ============================================
    // GCP VERTEX AI POPUP
    // ============================================
    const gcpVertexBtn = document.getElementById('gcpVertexBtn');
    const vertexOverlay = document.getElementById('vertexOverlay');
    const vertexDoneBtn = document.getElementById('vertexDoneBtn');
    const vertexProjectId = document.getElementById('vertexProjectId');
    const vertexLocation = document.getElementById('vertexLocation');

    // Location field — muted by default, vivid on edit
    if (vertexLocation) {
        vertexLocation.addEventListener('focus', () => {
            if (vertexLocation.value === 'global') {
                vertexLocation.select();
            }
            vertexLocation.classList.add('edited');
        });
        vertexLocation.addEventListener('blur', () => {
            if (!vertexLocation.value.trim()) {
                vertexLocation.value = 'global';
            }
            if (vertexLocation.value === 'global') {
                vertexLocation.classList.remove('edited');
            }
        });
    }

    // Open vertex popup
    if (gcpVertexBtn && vertexOverlay) {
        gcpVertexBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            // Load existing vertex config
            fetch('/api/vertex/status')
                .then(res => res.json())
                .then(data => {
                    if (data.project_id) vertexProjectId.value = data.project_id;
                    const loc = data.location || 'global';
                    vertexLocation.value = loc;
                    if (loc !== 'global') vertexLocation.classList.add('edited');
                    else vertexLocation.classList.remove('edited');
                })
                .catch(() => {});
            vertexOverlay.classList.add('active');
        });

        // Close on overlay click
        vertexOverlay.addEventListener('click', (e) => {
            if (e.target === vertexOverlay) {
                vertexOverlay.classList.remove('active');
            }
        });
    }

    // Save vertex config
    if (vertexDoneBtn) {
        vertexDoneBtn.addEventListener('click', () => {
            const projectId = vertexProjectId.value.trim();
            if (!projectId) {
                vertexProjectId.style.animation = 'shake 0.4s ease';
                setTimeout(() => vertexProjectId.style.animation = '', 400);
                return;
            }
            const location = vertexLocation.value.trim() || 'global';
            fetch('/api/vertex/save', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ project_id: projectId, location: location })
            })
            .then(res => res.json())
            .then(() => {
                gcpVertexBtn.classList.add('configured');
                vertexOverlay.classList.remove('active');
                // Unlock chat input if a Vertex model is currently selected
                if (selectedModel && selectedModel.includes('vertex')) {
                    gateInput(true, 'Type your task...');
                }
            })
            .catch(err => console.error('Failed to save vertex config:', err));
        });
    }

    // Load vertex status on startup to tint button
    fetch('/api/vertex/status')
        .then(res => res.json())
        .then(data => {
            if (data.project_id) {
                if (gcpVertexBtn) gcpVertexBtn.classList.add('configured');
                // Vertex configured counts as "google available" for provider gating.
                apiKeys['google'] = true;
                populateProviderSelect();
            }
        })
        .catch(() => {});

    // Helper: switch settings view
    // Flat layout: all sections are always visible, so view-switching is a no-op.
    // (Kept as a function so existing callers don't need changing.)
    const showSettingsView = () => {};

    // Helper: reset to menu view when closing
    const resetSettingsToMenu = () => {
        stopTelegramStatusPolling();
        settingsOverlay.classList.remove('active');
        document.body.classList.remove('settings-open');  // restores the chat text box
        // Reset to menu after transition completes
        setTimeout(() => showSettingsView('menu'), 300);
    };

    // Ollama's row in API Keys (index.tsx #ollamaStatus): it runs the model on
    // this machine and needs no key, so the row says whether the Ollama app
    // answers and how many models it offers; hovering lists them.
    const loadOllamaStatus = () => {
        const box = document.getElementById('ollamaStatus');
        if (!box) return;
        const text = box.querySelector('.settings-local-text');
        fetch('/api/ollama/status')
            .then(res => res.json())
            .then(s => {
                const models = s.models || [];
                box.classList.toggle('running', !!s.running);
                text.textContent = s.running
                    ? 'Running · ' + models.length + (models.length === 1 ? ' model' : ' models') + ' · no API key needed'
                    : 'Not running · open the Ollama app · no API key needed';
                box.title = s.running ? models.join('\n') : 'Ollama does not answer at ' + (s.host || 'this computer');
            })
            .catch(() => {
                box.classList.remove('running');
                text.textContent = 'On this computer · no API key needed';
                box.title = '';
            });
    };

    if (settingsOverlay) {
        // The settings button now lives in the left bar (settings/ component);
        // it emits 'open-settings'. The overlay + its data loaders stay here.
        document.addEventListener('open-settings', () => {
            // Flat layout: populate every section up front (no menu/nesting).
            loadKeyStatus();
            loadOllamaStatus();
            loadCustomProviders();
            populateProviderSelect();
            loadRemoteStatus();
            loadMcpStatus();
            loadRemoteControlStatus();
            loadSettingsExtras();
            settingsOverlay.classList.add('active');
            document.body.classList.add('settings-open');  // hides the chat text box
            if (telegramPaneIsActive()) startTelegramStatusPolling(); else stopTelegramStatusPolling();
        });

        // (No ✕ close button — the footer Cancel closes the panel.)

        // Menu item navigation
        document.querySelectorAll('.settings-menu-item').forEach(item => {
            item.addEventListener('click', () => {
                const view = item.dataset.view;
                if (view === 'modelselect') {
                    showSettingsView('modelselect');
                    populateProviderSelect();
                } else if (view === 'apikeys') {
                    loadKeyStatus();
                    showSettingsView('apikeys');
                } else if (view === 'remote') {
                    showSettingsView('remote');
                    loadRemoteStatus();
                }
            });
        });

        // Back buttons
        document.querySelectorAll('.settings-back-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                showSettingsView('menu');
            });
        });

        // Save button (API Keys)
        settingsSaveBtn.addEventListener('click', () => {
            const savePromises = [];
            const savedProviders = [];   // providers whose key was just added (for auto-select)
            document.querySelectorAll('.settings-provider-row').forEach(row => {
                const input = row.querySelector('.settings-provider-input');
                if (!input) return;   // custom (Other API) rows have their own save flow
                const provider = row.dataset.provider;
                const value = input.value.trim();

                if (!input.disabled && value) {
                    savePromises.push(
                        fetch('/api/keys/save', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ provider, key: value })
                        })
                        .then(res => res.json())
                        .then(() => {
                            sealProviderRow(row);
                            apiKeys[provider] = true;
                            savedProviders.push(provider);
                        })
                    );
                }
            });

            Promise.all(savePromises)
                .then(() => {
                    // Newly-keyed providers are now selectable — re-gate the dropdown.
                    populateProviderSelect();
                    // Key exists => model selection should now be possible. If the user
                    // hadn't picked a provider yet, auto-select the one they just keyed so
                    // the chat model drop-up unlocks immediately (no separate provider step).
                    const firstLlm = savedProviders.find(id => providersData.some(p => p.id === id));
                    if (!selectedProvider && firstLlm) {
                        setProvider(firstLlm);
                    }
                    // Key just added: open the Fetch models window right away so the
                    // user can tick the live models that show on the main page.
                    if (firstLlm) {
                        const knownP = providersData.find(p => p.id === firstLlm);
                        openFetchModelsWindow(firstLlm, knownP ? knownP.name : firstLlm);
                        if (window.showToast) window.showToast('API key saved — tick the models to show on the main page');
                        return;
                    }
                    resetSettingsToMenu();
                    if (selectedProvider && selectedModel) {
                        const isVertex = selectedModel.includes('vertex');
                        if (isVertex) {
                            fetch('/api/vertex/status')
                                .then(res => res.json())
                                .then(data => {
                                    gateInput(!!data.project_id, data.project_id ? 'Type your task...' : 'Configure GCP Vertex in Settings first...');
                                })
                                .catch(() => {});
                        } else if (apiKeys[selectedProvider]) {
                            gateInput(true, 'Type your task...');
                        }
                    }
                })
                .catch(err => {
                    console.error('Failed to save keys:', err);
                    resetSettingsToMenu();
                });
        });

        // Right-side panel footer: Cancel closes; Save commits the current view
        // (saves API keys when on that view) then closes.
        const settingsCancelBtn = document.getElementById('settingsCancelBtn');
        const settingsSaveBarBtn = document.getElementById('settingsSaveBarBtn');
        if (settingsCancelBtn) {
            settingsCancelBtn.addEventListener('click', () => resetSettingsToMenu());
        }
        if (settingsSaveBarBtn) {
            settingsSaveBarBtn.addEventListener('click', () => {
                // Flat layout: API-key inputs are always present, so just commit
                // any entered keys; the save handler closes via resetSettingsToMenu.
                settingsSaveBtn.click();
            });
        }

        // Remote Connection — guided Telegram pairing + truthful health
        const remoteSetup = document.getElementById('remoteSetup');
        const remoteToggleBtn = document.getElementById('remoteToggleBtn');
        const remoteInstructions = document.getElementById('remoteInstructions');
        const telegramPromptOverlay = document.getElementById('telegramPromptOverlay');
        const telegramPromptOk = document.getElementById('telegramPromptOk');
        const remoteStatusDot = document.getElementById('remoteStatusDot');
        const remoteStatusText = document.getElementById('remoteStatusText');
        const remoteBotUsername = document.getElementById('remoteBotUsername');
        const remoteHealthState = document.getElementById('remoteHealthState');
        const remotePairedState = document.getElementById('remotePairedState');
        const remoteLastError = document.getElementById('remoteLastError');
        const remoteReconnectBtn = document.getElementById('remoteReconnectBtn');
        let telegramConnected = false;       // token configured (compat 'connected')
        let telegramHasToken = false;
        let telegramState = 'stopped';
        let telegramReconnectPending = false;
        let telegramStatusTimer = null;
        let telegramStatusInFlight = false;

        // One button that transforms: "Connect" when not paired, "Disconnect"
        // (red) when paired/configured.
        function updateRemoteToggle() {
            if (!remoteToggleBtn) return;
            remoteToggleBtn.disabled = false;
            remoteToggleBtn.textContent = telegramConnected ? 'Disconnect' : 'Connect';
            remoteToggleBtn.classList.toggle('disconnect', telegramConnected);
        }

        function updateRemoteHealth(data) {
            const connected = !!(data && data.connected);
            const token = !!(data && (data.configured !== undefined ? data.configured : data.connected));
            const state = (data && data.state) ? String(data.state) : (connected ? 'stopped' : 'stopped');
            const paired = !!(data && data.paired);
            const healthy = !!(data && data.healthy);
            const username = data && data.bot_username ? String(data.bot_username) : '';
            const lastError = data && data.last_error ? String(data.last_error) : '';
            if (remoteStatusDot) {
                remoteStatusDot.classList.toggle('connected', healthy);
                remoteStatusDot.classList.toggle('waiting', connected && !healthy && state !== 'stopped' && state !== 'error');
            }
            if (remoteStatusText) {
                if (!connected) remoteStatusText.textContent = 'Not connected';
                else if (healthy) remoteStatusText.textContent = 'Connected — polling';
                else if (state === 'starting') remoteStatusText.textContent = 'Starting…';
                else if (state === 'stopping') remoteStatusText.textContent = 'Stopping…';
                else if (state === 'error') remoteStatusText.textContent = 'Connection error';
                else remoteStatusText.textContent = 'Configured — not polling';
            }
            if (remoteBotUsername) remoteBotUsername.textContent = username ? ('@' + username) : '—';
            if (remoteHealthState) remoteHealthState.textContent = state + (healthy ? ' (healthy)' : '');
            if (remotePairedState) remotePairedState.textContent = connected ? (paired ? 'Paired' : 'Not paired — send the code') : '—';
            if (remoteLastError) remoteLastError.textContent = lastError || '—';
            if (remoteReconnectBtn) {
                const busyState = state === 'starting' || state === 'stopping';
                remoteReconnectBtn.disabled = !token || telegramReconnectPending || busyState;
                remoteReconnectBtn.textContent = telegramReconnectPending ? 'Reconnecting…' : 'Reconnect';
            }
        }

        // Connected but not paired yet: the code to send the bot (the Connect
        // banner shows it too). The bot obeys only the chat that sends it.
        const remotePair = document.createElement('div');
        remotePair.className = 'remote-instruction';
        remotePair.style.display = 'none';
        if (remoteSetup) remoteSetup.appendChild(remotePair);
        let pairCheckTimer = null;

        function showPairCode(data) {
            clearTimeout(pairCheckTimer);
            remotePair.textContent = '';
            remotePair.style.display = 'none';
            if (!data || !data.connected || !data.pair_code) return;
            const bot = data.bot_username ? '@' + data.bot_username : 'your bot';
            const code = document.createElement('strong');
            code.textContent = data.pair_code;
            code.style.whiteSpace = 'nowrap';
            code.style.webkitUserSelect = 'all';   // one click selects the whole code
            code.style.userSelect = 'all';
            remotePair.append(`Not paired yet. Send this code to ${bot} in Telegram: `, code);
            remotePair.style.display = 'block';
            // Check again while Settings is open, so the line goes away once
            // the code is sent and the bot is paired.
            pairCheckTimer = setTimeout(() => {
                if (settingsOverlay && settingsOverlay.classList.contains('active')) loadRemoteStatus();
            }, 3000);
        }

        function telegramPaneIsActive() {
            if (!settingsOverlay || !settingsOverlay.classList.contains('active')) return false;
            const pane = document.querySelector('.settings-pane[data-pane="telegram"]');
            return !!(pane && pane.classList.contains('active'));
        }

        function applyRemoteStatus(data) {
            telegramConnected = !!(data && data.connected);
            telegramHasToken = !!(data && (data.configured !== undefined ? data.configured : data.connected));
            telegramState = (data && data.state) ? String(data.state) : 'stopped';
            updateRemoteToggle();
            updateRemoteHealth(data);
            showPairCode(data);
        }

        function applyRemoteStatusError() {
            telegramConnected = false;
            telegramHasToken = false;
            telegramState = 'stopped';
            updateRemoteToggle();
            updateRemoteHealth({ connected: false, state: 'stopped', paired: false, healthy: false });
            showPairCode(null);
        }

        function loadRemoteStatus() {
            if (remoteSetup) remoteSetup.style.display = 'flex';
            if (remoteInstructions) remoteInstructions.style.display = 'none';
            if (telegramStatusInFlight) return;
            telegramStatusInFlight = true;
            fetch('/api/telegram/status')
                .then(res => res.json())
                .then(data => applyRemoteStatus(data))
                .catch(() => applyRemoteStatusError())
                .finally(() => { telegramStatusInFlight = false; });
        }

        function stopTelegramStatusPolling() {
            if (telegramStatusTimer) {
                clearTimeout(telegramStatusTimer);
                telegramStatusTimer = null;
            }
        }

        function startTelegramStatusPolling() {
            stopTelegramStatusPolling();
            const tick = () => {
                telegramStatusTimer = null;
                if (!telegramPaneIsActive()) return;
                loadRemoteStatus();
                if (telegramPaneIsActive()) {
                    telegramStatusTimer = setTimeout(tick, 3000);
                }
            };
            if (telegramPaneIsActive()) {
                loadRemoteStatus();
                telegramStatusTimer = setTimeout(tick, 3000);
            }
        }

        if (remoteReconnectBtn) {
            remoteReconnectBtn.addEventListener('click', () => {
                if (!telegramHasToken || telegramReconnectPending) return;
                telegramReconnectPending = true;
                updateRemoteHealth({ connected: telegramConnected, configured: telegramHasToken, state: 'starting', paired: false, healthy: false });
                if (remoteStatusText) remoteStatusText.textContent = 'Reconnecting…';
                fetch('/api/telegram/reconnect', { method: 'POST' })
                    .then(res => res.json().catch(() => ({})))
                    .then(data => {
                        if (data && data.status === 'error' && remoteStatusText) {
                            remoteStatusText.textContent = data.error || 'Reconnect failed';
                        }
                    })
                    .catch(() => {})
                    .finally(() => {
                        telegramReconnectPending = false;
                        loadRemoteStatus();
                    });
            });
        }

        // 3-2-1 countdown shown in the "WinGent helper" popup while the helper
        // banner cold-starts (~3s). Pure UI feedback — the banner is spawned by
        // the /api/telegram/connect POST below and appears ~when the count ends.
        const telegramPromptPopup = telegramPromptOverlay
            ? telegramPromptOverlay.querySelector('.telegram-prompt-popup')
            : null;
        const telegramPromptCountdown = document.getElementById('telegramPromptCountdown');
        let telegramCountdownTimer = null;

        function startTelegramCountdown() {
            if (!telegramPromptPopup || !telegramPromptCountdown) return;
            if (telegramCountdownTimer) {
                clearInterval(telegramCountdownTimer);
                telegramCountdownTimer = null;
            }
            let n = 3;
            const render = () => {
                telegramPromptCountdown.textContent = n;
                telegramPromptCountdown.classList.remove('tick');
                void telegramPromptCountdown.offsetWidth; // reflow to restart the pop animation
                telegramPromptCountdown.classList.add('tick');
            };
            telegramPromptPopup.classList.add('counting');
            render();
            telegramCountdownTimer = setInterval(() => {
                n -= 1;
                if (n >= 1) {
                    render();
                } else {
                    clearInterval(telegramCountdownTimer);
                    telegramCountdownTimer = null;
                    // Reveal the static instructions + Got it button.
                    telegramPromptPopup.classList.remove('counting');
                }
            }, 1000);
        }

        function stopTelegramCountdown() {
            if (telegramCountdownTimer) {
                clearInterval(telegramCountdownTimer);
                telegramCountdownTimer = null;
            }
            if (telegramPromptPopup) telegramPromptPopup.classList.remove('counting');
        }

        if (remoteToggleBtn) {
            let remoteToggleBusy = false;
            remoteToggleBtn.addEventListener('click', () => {
                if (remoteToggleBusy) return;
                remoteToggleBusy = true;
                if (telegramConnected) {
                    // Acts as Disconnect — remove the token and stop the bot.
                    remoteToggleBtn.disabled = true;
                    fetch('/api/telegram/disconnect', { method: 'POST' })
                        .then(() => loadRemoteStatus())
                        .catch(() => {})
                        .finally(() => { remoteToggleBusy = false; remoteToggleBtn.disabled = false; });
                } else {
                    // Acts as Connect — start the pairing flow.
                    remoteToggleBtn.disabled = true;
                    if (telegramPromptOverlay) telegramPromptOverlay.classList.add('active');
                    startTelegramCountdown();
                    fetch('/api/telegram/connect', { method: 'POST' })
                        .catch(() => {})
                        .finally(() => {
                            remoteToggleBusy = false;
                            remoteToggleBtn.disabled = false;
                            if (remoteInstructions) remoteInstructions.style.display = 'block';
                            loadRemoteStatus();
                        });
                }
            });
        }

        if (telegramPromptOk && telegramPromptOverlay) {
            telegramPromptOk.addEventListener('click', () => {
                telegramPromptOverlay.classList.remove('active');
                stopTelegramCountdown();
            });
            telegramPromptOverlay.addEventListener('click', (e) => {
                if (e.target === telegramPromptOverlay) {
                    telegramPromptOverlay.classList.remove('active');
                    stopTelegramCountdown();
                }
            });
        }

        settingsOverlay.addEventListener('click', (e) => {
            if (e.target === settingsOverlay) {
                resetSettingsToMenu();
            }
        });

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && customApiOverlay && customApiOverlay.classList.contains('active')) {
                closeCustomApiForm();
                return;
            }
            if (e.key === 'Escape' && settingsOverlay.classList.contains('active')) {
                resetSettingsToMenu();
            }
        });
    }

    // Function to update the image stream (called from Python)
    window.updateAgentImage = (base64Image) => {
        // The live turn's screen: the chat's earlier turns have one too.
        const imgElement = document.querySelector('#screenContainer .stream-image');
        if (imgElement && base64Image) {
            // A Browser or iOS turn has no screen once its run is over (it is not
            // recorded, run_reply.js): a late frame does not bring it back, also
            // one that lands after Stop showed the reply but before the stop
            // request has answered.
            const live = document.getElementById('liveTurn');
            const input = document.querySelector('.chat-input');
            const reply = document.querySelector('#agentContainer.show-reply');
            if (live && (live.dataset.bot === 'browser' || live.dataset.bot === 'mobile')
                    && (reply || (input && !input.classList.contains('agent-active')))) return;
            // ...and its box, if a reopened turn had hidden it (chat_scroll.js).
            if (window.chatScroll) window.chatScroll.setLiveScreen(true);
            // The screen box is only as wide as the frame: its width follows
            // the frame's aspect ratio (--screen-ar on its turn, so the tool
            // box it sits in makes room for it: chat_scroll.css, screen.css).
            // Not a Browser or iOS run's: its box keeps the shape it opened in
            // (chat_input.js), the wide browser window or the phone fits inside
            // it on the stage, centred (run_bot.css), so it never resizes
            // (owner, 2026-10-18).
            imgElement.onload = () => {
                const zone = document.getElementById('screenContainer');
                if (zone && imgElement.naturalHeight) {
                    const turn = zone.closest('.chat-turn') || zone;
                    if (turn.dataset.bot === 'browser' || turn.dataset.bot === 'mobile') return;
                    const ar = imgElement.naturalWidth / imgElement.naturalHeight;
                    turn.style.setProperty('--screen-ar', String(ar));
                    // A Computer use run's screen: the next one's box opens in its shape (chat_input.js)
                    if (turn.dataset.bot === 'computer') window.deskScreenAr = ar;
                }
            };
            // This element receives two different formats: the plain preview is
            // JPEG, but in DEBUG mode it gets the annotated PNG instead. Sniff the
            // base64 magic prefix rather than hardcoding either one.
            const mime = base64Image.startsWith('iVBORw0KGgo') ? 'image/png' : 'image/jpeg';
            imgElement.src = `data:${mime};base64,${base64Image}`;
            imgElement.style.display = 'block'; // Show image when data arrives
        }
    };

    // Clear the streamed screenshot — symmetric with updateAgentImage. Used when
    // resetting the main view between chats/runs so a new chat never shows the
    // previous run's screen.
    window.clearAgentImage = () => {
        const imgElement = document.querySelector('#screenContainer .stream-image');
        if (imgElement) {
            imgElement.removeAttribute('src');
            imgElement.style.display = 'none';
        }
    };
    
    // Scratchpad/milestone streaming — the backend calls this once per entry
    // (~every 1s). It feeds the LIVE "tracking progress" stream in the bottom
    // container's right half (container/agent/tracking_progress.js), which
    // types each entry on a circle-bullet line and fades away when the run ends.
    // (The old #milestoneStream node was orphaned/hidden; this is the visible
    // home now.)
    window.streamMilestone = (text) => {
        if (window.trackingProgress) window.trackingProgress.push(text);
    };

    // The agent's live text in the strip above the chat box: it comes up
    // whole, and when longer than the strip a line at a time, each next line
    // coming up in the last one's place (window.toolWords, the tool line's
    // words: container/tool_line/tool_line.js), every move at the strip's
    // speed (chat_input.css .agent-text). It is the strip's only: the tool
    // line under the screen shows the steps and tools, not this message.
    //
    // Its fields ("- <emoji> Thinking: ...", format_response in each agent's
    // view.rs) run from their label to the next one. A field with nothing in
    // it, or only "skipped" (a step that did not think), is left out, and
    // with none left the strip stays empty (owner, 2026-12-20).
    const LIVE_FIELD = /^- \S+ (?:Thinking|Next Goal|Memory|Action):/;
    const liveFields = (text) => {
        const fields = [];
        String(text == null ? '' : text).split('\n').forEach((line) => {
            if (LIVE_FIELD.test(line) || !fields.length) fields.push([line]);
            else fields[fields.length - 1].push(line);
        });
        return fields.map((f) => f.join('\n')).filter((f) => {
            const label = f.match(LIVE_FIELD);
            const value = (label ? f.slice(label[0].length) : f).trim();
            return value !== '' && !/^skip(ped)?\.?$/i.test(value);
        }).join('\n');
    };
    // Lets the chat-input stop handler (chat_input/chat_input.js) hold the
    // live text where it is: no more lines come up.
    window.stopStreaming = () => {
        if (window.toolWords) window.toolWords.hold(document.getElementById('agentText'));
    };
    window.streamAgentText = (text) => {
        const shown = liveFields(text);
        const agentText = document.getElementById('agentText');
        const agentStrip = document.getElementById('agentResponseStrip');
        if (!agentText || !agentStrip) return;
        agentStrip.classList.add('active');
        if (window.toolWords) window.toolWords.say(agentText, shown);
        else agentText.textContent = shown;
    };

    // Agent completion handler (called from Python when agent finishes naturally)
    // Active chat session id (null => brand-new chat). Owned here so chat_input.js
    // and chat.js can read/adopt it; the durable memory lives in the backend
    // (WinGent/agent_conversation). A continued chat carries its id; a new chat
    // adopts the id the backend mints on the first send.
    if (typeof window.currentSessionId === 'undefined') window.currentSessionId = null;

    // Empty-state hero ("WinGent / Agent with million moves."): visible on a
    // fresh/new chat (default at launch), hidden the moment a task is sent or a
    // saved chat is reopened.
    window.showWelcomeHero = () => {
        const el = document.getElementById('welcomeHero');
        if (el) el.classList.remove('hidden');
    };
    window.hideWelcomeHero = () => {
        const el = document.getElementById('welcomeHero');
        if (el) el.classList.add('hidden');
    };

    window.agentComplete = () => {
        const stopBtnFrame = document.getElementById('stopBtnFrame');
        const agentStrip = document.getElementById('agentResponseStrip');
        const chatInput = document.querySelector('.chat-input');
        
        // The live text holds where it is
        if (window.stopStreaming) window.stopStreaming();
        
        // Hide Stop Button: let the embedded orb play its pop-vanish, then drop pointer-events.
        if (stopBtnFrame) {
            stopBtnFrame.contentWindow.postMessage('pcbtn:vanish', '*');
            stopBtnFrame.classList.remove('active');
        }
        
        // Force-close any active tool animations immediately
        if (window.webSearchEnd) window.webSearchEnd();
        if (window.shellEnd) window.shellEnd();
        if (window.trackingProgress) window.trackingProgress.end();   // fade the tracking-progress stream out

        // Agent finished. If it called `done` but left a task still spinning (it
        // never marked it complete), freeze the list and ✕ those tasks so the
        // spinner doesn't rotate forever. Delayed briefly so the run's FINAL todo
        // update (an all-done state pushed right as it ends) can land first — if
        // every task ends up done, markTodoInterrupted no-ops.
        setTimeout(function () {
            if (window.markTodoInterrupted) window.markTodoInterrupted();
        }, 500);

        // Hide Strip
        if (agentStrip) agentStrip.classList.remove('active');

        // Enable Input
        if (chatInput) {
            chatInput.disabled = false;
            chatInput.classList.remove('agent-active');
            chatInput.focus();
        }

        // Morph the composer back to idle: re-show the grey send orb and re-expand the
        // box to its ~2-line height. Owned by chat_input.js (single, idempotent teardown
        // shared with the manual-stop path); guarded in case it injects after this fires.
        if (window.chatInputRestoreIdle) window.chatInputRestoreIdle();

        // The run just ended (success / error / stop all route through here) — the
        // backend has saved this session, so refresh the sidebar history list to
        // pick up the new title / last-done message (and surface a brand-new chat).
        document.dispatchEvent(new CustomEvent('chats:refresh'));
    };

    // Agent failure handler (called from Python when the run ends in error or
    // stops without completing). Surfaces the reason in the persistent
    // milestone stream — which is only cleared on the NEXT run — so the user
    // sees WHY it ended instead of a silent return to idle, then performs the
    // same teardown as agentComplete.
    window.agentError = (msg) => {
        const milestoneStream = document.getElementById('milestoneStream');
        if (milestoneStream && msg) {
            const line = document.createElement('div');
            line.className = 'milestone-line milestone-line--error';
            line.textContent = msg;
            milestoneStream.appendChild(line);
            if (milestoneStream.parentElement) {
                milestoneStream.parentElement.scrollTop = milestoneStream.parentElement.scrollHeight;
            }
        }
        window.agentComplete();
    };

    // Web globe + shell terminal now live in container/screen/globe_shell.js —
    // they swap in over the screenshot while their tool runs. The backend hooks
    // window.webSearchStart/End and window.shellStart/Result/End are defined there.

    // (shell terminal moved to container/screen/globe_shell.js — swaps over the screenshot)

    // =====================================================================
    // CLI streaming UI — pills for parallel CLI subprocesses during cli_await.
    // Emitted by app.py:send_cli_event_to_frontend (macOS only for now).
    // =====================================================================

    // ---------- Particle engine (loader / globe / tick) ----------
    // Adapted from all_cli_animation.html. 800 particles morph between three
    // shapes via a 1.5s pinch+swirl ease. State-driven (not on a timeline)
    // so pill events (web start, web end, complete) trigger transitions.
    const PARTICLE_COLOR         = '#9ca3af';
    const P_OUTER_SPOKES         = 12;
    const P_INNER_SPOKES         = 8;
    const P_PER_SPOKE            = 40;
    const P_TOTAL                = (P_OUTER_SPOKES + P_INNER_SPOKES) * P_PER_SPOKE;
    const P_GLOBE_R              = 36;
    const P_TICK_R               = 36;
    const P_TRANSITION_MS        = 1500;
    const P_CANVAS_CSS           = 20;
    const P_LOCAL_SCALE          = (P_CANVAS_CSS / 2) / 42;

    function _easeInOutCubic(x) {
        return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
    }
    function _distToSegment(p, v, w) {
        const l2 = (w.x - v.x) * (w.x - v.x) + (w.y - v.y) * (w.y - v.y);
        if (l2 === 0) return Math.hypot(p.x - v.x, p.y - v.y);
        let t = ((p.x - v.x) * (w.x - v.x) + (p.y - v.y) * (w.y - v.y)) / l2;
        t = Math.max(0, Math.min(1, t));
        return Math.hypot(p.x - (v.x + t * (w.x - v.x)), p.y - (v.y + t * (w.y - v.y)));
    }
    function _generateTickData(targetCount) {
        let bestData = [];
        let minDiff = Infinity;
        const p1 = { x: -14, y: 2 }, p2 = { x: -4, y: 12 }, p3 = { x: 16, y: -8 };
        const CUTOUT_THICKNESS = 6.5;
        for (let density = 0.8; density < 3.0; density += 0.01) {
            const temp = [];
            const rings = Math.floor(P_TICK_R * density);
            for (let i = 0; i <= rings; i++) {
                const r = (i / rings) * P_TICK_R;
                const pts = i === 0 ? 1 : Math.floor(2 * Math.PI * r * density);
                for (let j = 0; j < pts; j++) {
                    const theta = (j / pts) * Math.PI * 2;
                    const px = r * Math.cos(theta);
                    const py = r * Math.sin(theta);
                    const d1 = _distToSegment({ x: px, y: py }, p1, p2);
                    const d2 = _distToSegment({ x: px, y: py }, p2, p3);
                    if (d1 > CUTOUT_THICKNESS && d2 > CUTOUT_THICKNESS) {
                        temp.push({ x: px, y: py });
                    }
                }
            }
            if (Math.abs(temp.length - targetCount) < minDiff) {
                minDiff = Math.abs(temp.length - targetCount);
                bestData = temp;
                if (minDiff === 0) break;
            }
        }
        while (bestData.length > targetCount) bestData.splice(Math.floor(Math.random() * bestData.length), 1);
        while (bestData.length < targetCount) bestData.push({ x: bestData[0].x, y: bestData[0].y });
        return bestData;
    }
    let _cachedTickData = null;
    function _getTickDataCached() {
        if (!_cachedTickData) _cachedTickData = _generateTickData(P_TOTAL);
        return _cachedTickData;
    }
    function _initParticleSet() {
        const loaderData = [];
        const globeData = [];
        for (let i = 0; i < P_OUTER_SPOKES; i++) {
            const angle = (i / P_OUTER_SPOKES) * Math.PI * 2;
            for (let j = 0; j < P_PER_SPOKE; j++) {
                const t = j / (P_PER_SPOKE - 1);
                loaderData.push({ type: 'outer', angle, r: 32 + t * 10, pRadius: 2.5 });
            }
        }
        for (let i = 0; i < P_INNER_SPOKES; i++) {
            const angle = (i / P_INNER_SPOKES) * Math.PI * 2;
            for (let j = 0; j < P_PER_SPOKE; j++) {
                const t = j / (P_PER_SPOKE - 1);
                loaderData.push({ type: 'inner', angle, r: 16 + t * 6, pRadius: 1.8 });
            }
        }
        for (let i = 0; i < 12; i++) {
            const theta = (i / 12) * Math.PI * 2;
            for (let j = 0; j < 40; j++) {
                const phi = (j / 39) * Math.PI;
                globeData.push({ theta, phi });
            }
        }
        for (let i = 0; i < 8; i++) {
            const phi = ((i + 1) / 9) * Math.PI;
            for (let j = 0; j < 40; j++) {
                const theta = (j / 40) * Math.PI * 2;
                globeData.push({ theta, phi });
            }
        }
        const tickData = _getTickDataCached().slice();
        // Per-engine destination shuffle so swarm scatters differently each spawn.
        for (let i = globeData.length - 1; i > 0; i--) {
            const j = Math.floor(Math.random() * (i + 1));
            [globeData[i], globeData[j]] = [globeData[j], globeData[i]];
            const k = Math.floor(Math.random() * (i + 1));
            [tickData[i], tickData[k]] = [tickData[k], tickData[i]];
        }
        const out = new Array(P_TOTAL);
        for (let i = 0; i < P_TOTAL; i++) {
            out[i] = { l: loaderData[i], g: globeData[i], t: tickData[i] };
        }
        return out;
    }
    function _getShapePos(shape, p, time) {
        if (shape === 'l') {
            const outerA = time * 0.0015;
            const innerA = -time * 0.0025;
            const a = p.l.angle + (p.l.type === 'outer' ? outerA : innerA);
            return { x: Math.cos(a) * p.l.r, y: Math.sin(a) * p.l.r, z: 0, pRadius: p.l.pRadius };
        }
        if (shape === 'g') {
            const spin = time * 0.001;
            const theta = p.g.theta + spin;
            return {
                x: Math.sin(p.g.phi) * Math.cos(theta) * P_GLOBE_R,
                y: Math.cos(p.g.phi) * P_GLOBE_R,
                z: Math.sin(p.g.phi) * Math.sin(theta) * P_GLOBE_R,
                pRadius: 1.2,
            };
        }
        return { x: p.t.x, y: p.t.y, z: 0, pRadius: 2.4 };
    }

    // Single shared rAF — every active engine renders in lockstep.
    const _engineManager = { engines: new Set(), rafId: null };
    function _engineFrame(time) {
        _engineManager.rafId = null;
        for (const eng of _engineManager.engines) {
            try { eng.render(time); } catch (e) { console.warn('[particle] render', e); }
        }
        if (_engineManager.engines.size > 0) {
            _engineManager.rafId = requestAnimationFrame(_engineFrame);
        }
    }
    function _registerEngine(eng) {
        _engineManager.engines.add(eng);
        if (!_engineManager.rafId) {
            _engineManager.rafId = requestAnimationFrame(_engineFrame);
        }
    }
    function _unregisterEngine(eng) {
        _engineManager.engines.delete(eng);
    }

    function createParticleEngine(canvas) {
        if (!canvas) return null;
        const ctx = canvas.getContext('2d');
        const dpr = window.devicePixelRatio || 1;
        canvas.width = P_CANVAS_CSS * dpr;
        canvas.height = P_CANVAS_CSS * dpr;
        canvas.style.width = P_CANVAS_CSS + 'px';
        canvas.style.height = P_CANVAS_CSS + 'px';
        ctx.scale(dpr, dpr);

        const cx = P_CANVAS_CSS / 2;
        const cy = P_CANVAS_CSS / 2;
        const particles = _initParticleSet();

        let originShape = 'l';
        let currentShape = 'l';
        let targetShape = 'l';
        let transitionStart = 0;
        let isTransitioning = false;
        let isStatic = false;        // true once tick has fully settled
        let destroyed = false;

        const engine = {
            canvas,
            get shape() { return currentShape; },
            setShape(name) {
                if (destroyed) return;
                const code = name === 'globe' ? 'g' : name === 'tick' ? 't' : 'l';
                if (code === targetShape && !isTransitioning) return;
                originShape = currentShape;
                targetShape = code;
                isTransitioning = true;
                transitionStart = performance.now();
                isStatic = false;
                _registerEngine(engine);
            },
            render(time) {
                if (destroyed || isStatic) return;
                let ePhase = 0;
                if (isTransitioning) {
                    const elapsed = time - transitionStart;
                    if (elapsed >= P_TRANSITION_MS) {
                        currentShape = targetShape;
                        isTransitioning = false;
                        ePhase = 0;
                    } else {
                        ePhase = _easeInOutCubic(elapsed / P_TRANSITION_MS);
                    }
                }
                const shape1 = isTransitioning ? originShape : currentShape;
                const shape2 = isTransitioning ? targetShape : currentShape;
                const pinchFactor = 1.0 - Math.sin(ePhase * Math.PI) * 0.9;
                const swirlFactor = Math.sin(ePhase * Math.PI) * Math.PI * 1.5;

                let vOpacity = 0.0;
                let pTargetAlpha = 1.0;
                if (shape1 === 't' && shape2 === 't') {
                    vOpacity = 1.0; pTargetAlpha = 0.0;
                } else if (shape2 === 't') {
                    vOpacity = Math.pow(ePhase, 4);
                    pTargetAlpha = 1.0 - Math.pow(ePhase, 4);
                } else if (shape1 === 't') {
                    vOpacity = Math.pow(1 - ePhase, 4);
                    pTargetAlpha = 1.0 - Math.pow(1 - ePhase, 4);
                }

                ctx.clearRect(0, 0, P_CANVAS_CSS, P_CANVAS_CSS);
                ctx.fillStyle = PARTICLE_COLOR;
                const perspective = 300;

                for (let i = 0; i < particles.length; i++) {
                    const p = particles[i];
                    const pos1 = _getShapePos(shape1, p, time);
                    const pos2 = _getShapePos(shape2, p, time);
                    let mX = (pos1.x + (pos2.x - pos1.x) * ePhase) * pinchFactor;
                    let mY = (pos1.y + (pos2.y - pos1.y) * ePhase) * pinchFactor;
                    let mZ = (pos1.z + (pos2.z - pos1.z) * ePhase) * pinchFactor;
                    const sN = Math.sin(swirlFactor);
                    const cN = Math.cos(swirlFactor);
                    const rx = mX * cN - mY * sN;
                    const ry = mX * sN + mY * cN;
                    mX = rx; mY = ry;
                    const projScale = perspective / (perspective + mZ);
                    const pX = cx + mX * P_LOCAL_SCALE * projScale;
                    const pY = cy + mY * P_LOCAL_SCALE * projScale;
                    let opacity = 1.0;
                    const is3DMix = (shape1 === 'g' ? 1 - ePhase : 0) + (shape2 === 'g' ? ePhase : 0);
                    if (is3DMix > 0) {
                        const depthOpacity = 0.3 + 0.7 * (1 - (mZ + P_GLOBE_R) / (2 * P_GLOBE_R));
                        opacity = 1.0 - is3DMix * (1.0 - depthOpacity);
                    }
                    const finalOpacity = opacity * pTargetAlpha;
                    if (finalOpacity > 0.01) {
                        ctx.globalAlpha = Math.max(0.01, finalOpacity);
                        const pR = pos1.pRadius + (pos2.pRadius - pos1.pRadius) * ePhase;
                        const size = pR * P_LOCAL_SCALE * projScale;
                        ctx.beginPath();
                        ctx.arc(pX, pY, Math.max(0.4, size), 0, Math.PI * 2);
                        ctx.fill();
                    }
                }

                if (vOpacity > 0.01) {
                    ctx.save();
                    ctx.translate(cx, cy);
                    ctx.scale(pinchFactor * P_LOCAL_SCALE, pinchFactor * P_LOCAL_SCALE);
                    ctx.rotate(swirlFactor);
                    ctx.globalAlpha = vOpacity;
                    ctx.fillStyle = PARTICLE_COLOR;
                    ctx.beginPath();
                    ctx.arc(0, 0, P_TICK_R, 0, Math.PI * 2);
                    ctx.fill();
                    ctx.globalCompositeOperation = 'destination-out';
                    ctx.lineWidth = 13;
                    ctx.lineCap = 'round';
                    ctx.lineJoin = 'round';
                    ctx.beginPath();
                    ctx.moveTo(-14, 2);
                    ctx.lineTo(-4, 12);
                    ctx.lineTo(16, -8);
                    ctx.stroke();
                    ctx.restore();
                }
                ctx.globalAlpha = 1.0;

                // Tick steady-state: final frame is drawn — stop animating. The
                // canvas keeps the last buffer, so the solid tick stays visible.
                if (!isTransitioning && currentShape === 't') {
                    isStatic = true;
                    _unregisterEngine(engine);
                }
            },
            destroy() {
                destroyed = true;
                isStatic = true;
                _unregisterEngine(engine);
            },
        };
        _registerEngine(engine);
        return engine;
    }

    // Pill ↔ engine attachment so we can find an engine by pill or by taskId.
    const _pillEngines = new WeakMap();  // pill element -> engine
    function _attachEngine(pill) {
        if (!pill || _pillEngines.has(pill)) return null;
        const canvas = pill.querySelector('.cli-pill-canvas');
        if (!canvas) return null;
        const eng = createParticleEngine(canvas);
        if (eng) _pillEngines.set(pill, eng);
        return eng;
    }
    function _detachEngine(pill) {
        if (!pill) return;
        const eng = _pillEngines.get(pill);
        if (eng) {
            eng.destroy();
            _pillEngines.delete(pill);
        }
    }
    function _engineForPill(pill) {
        return pill ? _pillEngines.get(pill) : null;
    }

    const cliStreamList = document.getElementById('cliStreamList');
    const cliPillTemplate = document.getElementById('cliPillTemplate');

    function findCliPill(taskId) {
        if (!cliStreamList) return null;
        return cliStreamList.querySelector(
            `.cli-pill[data-task-id="${CSS.escape(String(taskId))}"]`
        );
    }

    window.cliTaskStart = (taskId, description) => {
        console.log('[cli] task_start', taskId, description);
        if (!cliStreamList || !cliPillTemplate) {
            console.warn('[cli] missing cliStreamList or cliPillTemplate');
            return;
        }
        if (findCliPill(taskId)) return;  // dedupe if event arrives twice
        const pill = cliPillTemplate.content.firstElementChild.cloneNode(true);
        pill.dataset.taskId = String(taskId);
        const cmdEl = pill.querySelector('.cli-pill-cmd');
        if (cmdEl) cmdEl.textContent = description || '';
        cliStreamList.appendChild(pill);
        _attachEngine(pill);
        // A new running CLI pill means "all siblings complete" is no longer
        // true — cancel any in-flight tick-fade timer. It'll re-arm when this
        // new pill eventually completes.
        if (_tickFadeTimer) { clearTimeout(_tickFadeTimer); _tickFadeTimer = null; }
    };

    // Per-character cadence — matches the Telegram banner's 8 ms feel.
    const CLI_CHAR_STAGGER_MS  = 8;
    // Per-character fade-in duration (opacity 0→1).
    const CLI_CHAR_FADE_MS     = 60;
    // Hold a finished page (full pill width filled) before clearing for the next page.
    const CLI_PAGE_HOLD_MS     = 550;
    // Hold between distinct lines (after the final page of a line completes).
    const CLI_LINE_HOLD_MS     = 260;

    // Per-pill line queue + runner. Incoming task_line events get queued and
    // played back one at a time so the user always sees each line stream
    // smoothly, even when the agent dumps 10 lines of raw response in one
    // millisecond. We're explicitly OK with the UI lagging behind real time —
    // smoothness matters more than catching up.
    //
    // Each line is "paginated": characters stream left-to-right letter by
    // letter; when the next char would overflow the pill width, the current
    // page holds, the output clears, and that char starts the next page
    // from the left.
    const _cliPillRunners = new WeakMap();

    function _getRunner(pill) {
        let runner = _cliPillRunners.get(pill);
        if (!runner) {
            runner = { queue: [], running: false };
            _cliPillRunners.set(pill, runner);
        }
        return runner;
    }

    function _pumpCliRunner(pill, runner) {
        if (runner.running) return;
        if (runner.queue.length === 0) return;
        runner.running = true;
        const { text, stream } = runner.queue.shift();

        const out = pill.querySelector('.cli-output');
        if (!out) {
            runner.running = false;
            _pumpCliRunner(pill, runner);
            return;
        }

        // Array.from splits by code point so emoji stay intact (text.split('')
        // would split them into surrogate halves).
        const chars = Array.from(String(text));
        const lineClass = stream === 'err' ? 'cli-line cli-line-err' : 'cli-line cli-line-out';

        if (chars.length === 0) {
            runner.running = false;
            _pumpCliRunner(pill, runner);
            return;
        }

        let pageDiv = null;
        const startNewPage = () => {
            pageDiv = document.createElement('div');
            pageDiv.className = lineClass;
            out.replaceChildren(pageDiv);
        };
        startNewPage();

        let i = 0;
        const tick = () => {
            if (i >= chars.length) {
                // Final page rendered — hold, then drop the run flag so the
                // next queued line gets pulled.
                setTimeout(() => {
                    runner.running = false;
                    _pumpCliRunner(pill, runner);
                }, CLI_LINE_HOLD_MS);
                return;
            }

            const isFirstOnPage = pageDiv.childElementCount === 0;
            const span = document.createElement('span');
            span.className = 'cli-char';
            span.textContent = chars[i];
            span.style.opacity = '0';
            span.style.transition = 'opacity ' + CLI_CHAR_FADE_MS + 'ms ease-out';
            pageDiv.appendChild(span);

            // Did this char push past the pill's right edge? Measure on the
            // page div itself — `.cli-line` has overflow:hidden so the
            // overflow doesn't propagate up to `.cli-output`. If the char
            // doesn't fit (and it isn't the only char on this page), retract
            // it, hold the current page, then start fresh with this char at
            // the left edge of a new page.
            const overflowed = pageDiv.scrollWidth > pageDiv.clientWidth + 1;
            if (overflowed && !isFirstOnPage) {
                pageDiv.removeChild(span);
                setTimeout(() => {
                    startNewPage();
                    // Skip leading whitespace so the new page doesn't open
                    // with a hanging space.
                    while (i < chars.length && /\s/.test(chars[i])) i++;
                    tick();  // retry placing this char as the start of the new page
                }, CLI_PAGE_HOLD_MS);
                return;
            }

            // Char fits (or it's a lone oversized char we accept as-is). Kick
            // off the opacity fade on the next frame.
            requestAnimationFrame(() => { span.style.opacity = '1'; });
            i++;
            setTimeout(tick, CLI_CHAR_STAGGER_MS);
        };

        tick();
    }

    window.cliTaskLine = (taskId, line, stream) => {
        console.log('[cli] task_line', taskId, stream, line);
        const pill = findCliPill(taskId);
        if (!pill) {
            console.warn('[cli] no pill found for', taskId);
            return;
        }
        const text = line == null ? '' : String(line);
        if (text.trim() === '') return;  // skip blanks so the pill never flashes empty
        // Real line wins over filler. Stop the filler loop; if this pill still
        // has running minions, the next idle window will re-arm filler.
        const fs = _fillerState.get(taskId);
        if (fs) {
            _stopFiller(taskId);
            if (fs.hasMinion) _scheduleFillerStart(taskId);
        }
        const runner = _getRunner(pill);
        runner.queue.push({ text, stream });
        _pumpCliRunner(pill, runner);
    };

    window.cliTaskEnd = (taskId, status, summary) => {
        const pill = findCliPill(taskId);
        if (!pill) return;
        const finalStatus = status || 'complete';
        pill.dataset.status = finalStatus;
        pill.classList.add('complete');
        // Parent's done — stop any in-flight filler chatter (minion or web).
        _stopFiller(taskId);
        _fillerState.delete(taskId);
        _stopWebFiller(taskId);
        // Trigger the canvas tick on success; on error/stopped the canvas
        // hides via CSS and the legacy ✕ glyph paints over.
        const eng = _engineForPill(pill);
        if (eng && finalStatus === 'complete') {
            eng.setShape('tick');
            _registerPendingTickFade(pill);
        }
        if (summary) {
            // Route the summary through the same paginated queue as regular
            // lines so it streams in with the same calm pacing.
            const runner = _getRunner(pill);
            runner.queue.push({ text: summary, stream: 'summary' });
            _pumpCliRunner(pill, runner);
        }
    };

    const chatWrapper = document.getElementById('chatWrapper');

    // Whether split-layout was on the chat wrapper when cli-await began,
    // so cliAwaitEnd can restore them to that state cleanly.
    let _cliPrevSplit = false;

    window.cliAwaitStart = (reason) => {
        console.log('[cli] await_start', reason);
        // Drop split-layout so the chat box snaps back to its initial big
        // centered state (the base .chat-container-wrapper rule wins). This
        // is what the user wants: full-width chat box during cli_await.
        if (chatWrapper) {
            _cliPrevSplit = chatWrapper.classList.contains('split-layout');
            chatWrapper.classList.remove('split-layout');
            chatWrapper.classList.add('cli-mode');
        }
        document.body.classList.add('cli-mode');  // hides settings cog
    };

    window.cliAwaitEnd = () => {
        console.log('[cli] await_end');
        if (chatWrapper) {
            chatWrapper.classList.remove('cli-mode');
            if (_cliPrevSplit) chatWrapper.classList.add('split-layout');
        }
        document.body.classList.remove('cli-mode');
        // Clear pills after the fade-out finishes (matches the 0.4s transition).
        setTimeout(() => {
            if (!cliStreamList) return;
            // Free every engine first so the shared rAF loop drains.
            for (const pill of cliStreamList.querySelectorAll('.cli-pill')) {
                _detachEngine(pill);
            }
            _pendingTickFadeReset();
            cliStreamList.innerHTML = '';
        }, 450);
    };

    // =====================================================================
    // Minion pill choreography (narrower, darker children of CLI pills).
    // Birth: drop top-to-bottom, one at a time (~120ms apart).
    // Death: when ALL minion siblings of the same parent are complete,
    //        collapse bottom-to-top (last absorbed first), each absorb
    //        staggered ~150ms apart, fading into the parent's bottom edge.
    // =====================================================================

    const cliMinionPillTemplate = document.getElementById('cliMinionPillTemplate');

    const MINION_DROP_STAGGER_MS    = 120;
    // Wait long enough for the last-completing minion's loader→tick morph
    // (1500 ms) to fully form before the absorb cascade starts swallowing
    // pills upward. Without this you'd see the tick begin morphing in then
    // get yanked away mid-frame.
    const MINION_ABSORB_DELAY_MS    = 1700;
    const MINION_ABSORB_STAGGER_MS  = 150;

    // Per-parent drop queue so events arriving in a burst still cascade visually.
    const _minionDropQueue = new Map();  // parentTaskId -> { queue: [...], running: bool }

    // ---------- Filler phrase loop ----------
    // While a parent CLI pill has running minions but is itself silent (no new
    // lines streaming), the pill goes blank and looks frozen. Push playful
    // status phrases into the parent's runner so the user knows it's alive and
    // waiting on its minions. Stops the moment a real line comes in or the
    // minion batch finishes.
    const FILLER_PHRASES = [
        'summoned minions…',
        'digging through the codebase…',
        "don't bother me, i'm busy still",
        'reticulating splines…',
        'consulting the rubber duck…',
        'untangling spaghetti…',
        'watching minions go brrr…',
        'this is fine, everything is fine…',
        'spinning up neurons…',
        'arguing with the linter…',
        'minions are reading… patience, human',
        'pondering the orb…',
        'grepping the unknown…',
        'feeding the hamsters…',
        'still thinking, hold tight…',
        'writing tiny love letters to stdout…',
        'asking stack overflow nicely…',
        'looking for the missing semicolon…',
        'blaming the intern…',
        'performing arcane git rituals…',
        'have you tried turning it off and on…',
        'just one more refactor, i promise…',
        'regex go brrr…',
        'negotiating with the type checker…',
        "Schrödinger's bug: works on my machine…",
        'pretending to understand recursion…',
        'this codebase has feelings too…',
        'arguing with prettier…',
        'i swear i tested this earlier…',
        "checking if it's a feature, not a bug…",
        'the code works, nobody knows why…',
        'reading documentation as last resort…',
        'blaming the cache…',
        'praying to the build gods…',
        'git blame says it was past me…',
        'compiling existential dread…',
        'tabs vs spaces war ongoing…',
        'training a goldfish to write tests…',
        'minions arguing over indentation…',
        'still cheaper than a senior dev…',
        'pushing to prod on a friday…',
        'one does not simply async in python…',
        '404: motivation not found…',
        'rewriting it in rust… mentally…',
        "petting the dog, brb…",
        'yelling politely at the json…',
        "checking if it's plugged in…",
        'the cake is a bug…',
        'explaining mondays to the AI…',
        'deploying vibes…',
        'this stack trace feels personal…',
        'i was promised flying cars, got jira…',
        'writing tests… eventually…',
        'minions on coffee break…',
        "this wasn't in the spec…",
        'ctrl-z is my therapist…',
        'running from technical debt…',
        'console.log debugger gang…',
        'the docs lied to us…',
        'trying to remember what i was doing…',
        'rebooting reality…',
        "yes, that's a feature now…",
        'speedrun: any% blame git…',
        'thinking too hard, please wait…',
        'yet another deeply nested if…',
        'promise resolved with disappointment…',
        'hot reload, cold coffee…',
        'aligning ducks in rows…',
        'one liner that took two hours…',
        'naming things, the hardest problem…',
        'off-by-one somewhere, definitely…',
        'loading more excuses…',
        'the bug is in another castle…',
        'your code is fine, the universe is broken…',
        'the linter has strong opinions…',
        'minion overheard saying lgtm…',
        'convincing the tests to pass…',
        'renaming the variable to fix it…',
        'drowning in callback hell…',
        '73 unread warnings, vibes only…',
        "yes it works, no i don't know why…",
        'minions found 47 todos, ignored all…',
        'scrolling error logs like reels…',
        'two minions, one task…',
        'sacrificing a keyboard to the demo gods…',
        'undoing the undo…',
        'reading the error message, finally…',
        'minions whispering to each other…',
        'the algorithm has thoughts…',
        'trying not to break prod…',
        'minion union meeting in progress…',
        'shaking the magic 8-ball…',
        'asking the cat for code review…',
        'running tests with fingers crossed…',
        'exorcising the legacy code…',
        'i promise this is the last bug…',
        'binary search through 200 tabs…',
        'feature creep is a feature now…',
        'minions found a TODO from 2014…',
        'deprecated, but still working…',
        'putting console.logs in production…',
        'redefining what "done" means…',
    ];
    const FILLER_IDLE_MS     = 1800;  // silence before filler kicks in
    const FILLER_INTERVAL_MS = 3500;  // gap between filler phrases

    const _fillerState = new Map();  // parentTaskId -> { active, hasMinion, bag, lastIdx, idleTimer, tickTimer }

    function _ensureFiller(parentTaskId) {
        let s = _fillerState.get(parentTaskId);
        if (!s) {
            s = {
                active: false,
                hasMinion: false,
                bag: [],         // shuffle-bag: indices yet to show this cycle
                lastIdx: -1,     // last shown index (used to dedupe across reshuffles)
                idleTimer: null,
                tickTimer: null,
            };
            _fillerState.set(parentTaskId, s);
        }
        return s;
    }

    // Shuffle-bag picker: pop a random unseen phrase. When the bag empties
    // (full pool consumed), reshuffle the whole pool — so we get the entire
    // 100 covered before any repeats, then 100 again, etc. Tiny dedupe step
    // ensures we never get the same phrase back-to-back across a reshuffle.
    function _nextFillerPhrase(s) {
        if (!s.bag || s.bag.length === 0) {
            const bag = FILLER_PHRASES.map((_, i) => i);
            for (let i = bag.length - 1; i > 0; i--) {
                const j = Math.floor(Math.random() * (i + 1));
                [bag[i], bag[j]] = [bag[j], bag[i]];
            }
            // Avoid repeating the most recent phrase as the first of the new
            // cycle. If the top of the bag (next to pop) matches lastIdx,
            // swap it with the bottom.
            if (s.lastIdx >= 0 && bag.length > 1 && bag[bag.length - 1] === s.lastIdx) {
                [bag[bag.length - 1], bag[0]] = [bag[0], bag[bag.length - 1]];
            }
            s.bag = bag;
        }
        const idx = s.bag.pop();
        s.lastIdx = idx;
        return FILLER_PHRASES[idx];
    }

    function _stopFiller(parentTaskId) {
        const s = _fillerState.get(parentTaskId);
        if (!s) return;
        s.active = false;
        if (s.idleTimer) { clearTimeout(s.idleTimer); s.idleTimer = null; }
        if (s.tickTimer) { clearTimeout(s.tickTimer); s.tickTimer = null; }
    }

    function _scheduleFillerStart(parentTaskId) {
        const s = _ensureFiller(parentTaskId);
        if (!s.hasMinion) return;
        if (s.idleTimer) clearTimeout(s.idleTimer);
        s.idleTimer = setTimeout(() => {
            s.idleTimer = null;
            if (!s.hasMinion) return;
            s.active = true;
            const tickFiller = () => {
                if (!s.active) return;
                const pill = findCliPill(parentTaskId);
                if (!pill) { s.active = false; return; }
                const phrase = _nextFillerPhrase(s);
                const runner = _getRunner(pill);
                runner.queue.push({ text: phrase, stream: 'stdout' });
                _pumpCliRunner(pill, runner);
                s.tickTimer = setTimeout(tickFiller, FILLER_INTERVAL_MS);
            };
            tickFiller();
        }, FILLER_IDLE_MS);
    }

    // ---------- Web-loading filler (per-pill, looped while web tool active) ----------
    const WEB_FILLER_PHRASES = [
        'scraping the interwebs…',
        'intent searching…',
        'asking the search gods nicely…',
        'crawling the web like a polite spider…',
        'opening 1000 tabs in spirit…',
        'fetching truth from the void…',
        'interrogating wikipedia…',
        'reading 47 stack overflow answers…',
        'ranking results by vibes…',
        'cleaning the data with bare hands…',
    ];
    const WEB_FILLER_INTERVAL_MS = 3500;
    const _webFillerState = new Map();  // taskId -> { bag, lastIdx, tickTimer, active }

    function _nextWebFillerPhrase(s) {
        if (!s.bag || s.bag.length === 0) {
            const bag = WEB_FILLER_PHRASES.map((_, i) => i);
            for (let i = bag.length - 1; i > 0; i--) {
                const j = Math.floor(Math.random() * (i + 1));
                [bag[i], bag[j]] = [bag[j], bag[i]];
            }
            if (s.lastIdx >= 0 && bag.length > 1 && bag[bag.length - 1] === s.lastIdx) {
                [bag[bag.length - 1], bag[0]] = [bag[0], bag[bag.length - 1]];
            }
            s.bag = bag;
        }
        const idx = s.bag.pop();
        s.lastIdx = idx;
        return WEB_FILLER_PHRASES[idx];
    }

    function _startWebFiller(taskId) {
        if (_webFillerState.has(taskId) && _webFillerState.get(taskId).active) return;
        const s = { bag: [], lastIdx: -1, tickTimer: null, active: true };
        _webFillerState.set(taskId, s);
        const tick = () => {
            if (!s.active) return;
            const pill = findCliPill(taskId);
            if (!pill) { s.active = false; return; }
            const phrase = _nextWebFillerPhrase(s);
            const runner = _getRunner(pill);
            runner.queue.push({ text: phrase, stream: 'stdout' });
            _pumpCliRunner(pill, runner);
            s.tickTimer = setTimeout(tick, WEB_FILLER_INTERVAL_MS);
        };
        tick();
    }

    function _stopWebFiller(taskId) {
        const s = _webFillerState.get(taskId);
        if (!s) return;
        s.active = false;
        if (s.tickTimer) { clearTimeout(s.tickTimer); s.tickTimer = null; }
        _webFillerState.delete(taskId);
    }

    // ---------- Tick-fade timing (CLI parent pills only) ----------
    // Each CLI parent pill that completes successfully shows its canvas tick.
    // Tick stays visible while *any* sibling CLI pill is still running. Once
    // every CLI pill in the stream is .complete, we hold for 1s and fade
    // every pending pill's canvas together.
    const TICK_FADE_HOLD_MS = 1000;
    const _pendingTickFade = new Set();  // pill elements
    let _tickFadeTimer = null;

    function _allCliPillsComplete() {
        if (!cliStreamList) return false;
        const all = cliStreamList.querySelectorAll('.cli-pill:not(.minion)');
        if (all.length === 0) return false;
        for (const p of all) if (!p.classList.contains('complete')) return false;
        return true;
    }
    function _registerPendingTickFade(pill) {
        _pendingTickFade.add(pill);
        _maybeStartTickFadeTimer();
    }
    function _maybeStartTickFadeTimer() {
        if (_tickFadeTimer) { clearTimeout(_tickFadeTimer); _tickFadeTimer = null; }
        if (!_allCliPillsComplete()) return;
        _tickFadeTimer = setTimeout(() => {
            _tickFadeTimer = null;
            for (const pill of _pendingTickFade) {
                if (!pill.isConnected) continue;
                const canvas = pill.querySelector('.cli-pill-canvas');
                if (canvas) canvas.classList.add('canvas-faded');
                pill.classList.add('show-status-glyph');
            }
            _pendingTickFade.clear();
        }, TICK_FADE_HOLD_MS);
    }
    function _pendingTickFadeReset() {
        if (_tickFadeTimer) { clearTimeout(_tickFadeTimer); _tickFadeTimer = null; }
        _pendingTickFade.clear();
    }

    function _findMinionPill(taskId) {
        if (!cliStreamList) return null;
        return cliStreamList.querySelector(
            `.cli-pill.minion[data-task-id="${CSS.escape(String(taskId))}"]`
        );
    }

    function _findLastMinionForParent(parentTaskId) {
        if (!cliStreamList) return null;
        // Look up wrappers (which carry the layout slot in flex flow) so insertion
        // appends below the previous wrapper, not inside it.
        const all = cliStreamList.querySelectorAll(
            `.cli-minion-wrap[data-parent-task-id="${CSS.escape(String(parentTaskId))}"]`
        );
        return all.length > 0 ? all[all.length - 1] : null;
    }

    function _siblingMinions(parentTaskId) {
        if (!cliStreamList) return [];
        return Array.from(cliStreamList.querySelectorAll(
            `.cli-pill.minion[data-parent-task-id="${CSS.escape(String(parentTaskId))}"]`
        ));
    }

    function _spawnMinionPill(parentTaskId, taskId, query) {
        if (!cliStreamList || !cliMinionPillTemplate) return;
        if (_findMinionPill(taskId)) return;  // dedupe
        const parentPill = findCliPill(parentTaskId);
        if (!parentPill) {
            console.warn('[minion] no parent pill found for', parentTaskId);
            return;
        }
        const pill = cliMinionPillTemplate.content.firstElementChild.cloneNode(true);
        pill.dataset.taskId = String(taskId);
        pill.dataset.parentTaskId = String(parentTaskId);
        const cmdEl = pill.querySelector('.cli-pill-cmd');
        if (cmdEl) cmdEl.textContent = query || '';

        // Wrap in a clip container. The wrapper owns the layout slot (height
        // animates 0 → --minion-h) while the inner pill translates -100% → 0.
        // Together they produce a real geometric "slide out from behind the
        // pill above" — the wrapper's overflow:hidden clips against its top
        // edge, which sits right under the predecessor's bottom edge.
        const wrap = document.createElement('div');
        wrap.className = 'cli-minion-wrap';
        wrap.dataset.parentTaskId = String(parentTaskId);
        wrap.dataset.taskId = String(taskId);
        wrap.appendChild(pill);

        // Insert below the last existing minion wrapper of this parent (so the
        // stack grows downward in dispatch order); otherwise right after the
        // parent pill.
        const insertAfter = _findLastMinionForParent(parentTaskId) || parentPill;
        insertAfter.insertAdjacentElement('afterend', wrap);
        _attachEngine(pill);

        // Measure the inner pill's natural rendered height and lock the wrapper
        // to that exact value via --minion-h. Without this, the wrapper used a
        // hardcoded fallback that overshot the pill's actual height, leaving
        // empty space inside the wrapper that bloated the gap to the next
        // sibling. We measure on rAF so the browser has computed layout once.
        requestAnimationFrame(() => {
            const h = pill.offsetHeight;
            if (h > 0) wrap.style.setProperty('--minion-h', h + 'px');
        });
    }

    function _runMinionDropQueue(parentTaskId) {
        const state = _minionDropQueue.get(parentTaskId);
        if (!state || state.running) return;
        if (state.queue.length === 0) return;
        state.running = true;
        const dropOne = () => {
            const next = state.queue.shift();
            if (!next) {
                state.running = false;
                return;
            }
            _spawnMinionPill(parentTaskId, next.taskId, next.query);
            setTimeout(dropOne, MINION_DROP_STAGGER_MS);
        };
        dropOne();
    }

    window.cliSubagentStart = (parentTaskId, taskId, query) => {
        console.log('[minion] start', parentTaskId, taskId, query);
        if (!parentTaskId || !taskId) return;
        if (!_minionDropQueue.has(parentTaskId)) {
            _minionDropQueue.set(parentTaskId, { queue: [], running: false });
        }
        _minionDropQueue.get(parentTaskId).queue.push({ taskId, query });
        _runMinionDropQueue(parentTaskId);
        // Mark parent as having minions and arm the idle filler watcher. If the
        // parent goes silent for FILLER_IDLE_MS, filler phrases start streaming.
        const fs = _ensureFiller(parentTaskId);
        fs.hasMinion = true;
        _scheduleFillerStart(parentTaskId);
    };

    // Stream a line from a running minion's stdout/stderr into its pill body.
    // Reuses the parent-pill word-pagination runner so minion output looks identical
    // to CLI agent output — same word-by-word fade, same per-page hold.
    window.cliSubagentLine = (taskId, line, stream) => {
        const pill = _findMinionPill(taskId);
        if (!pill) return;
        const text = line == null ? '' : String(line);
        if (text.trim() === '') return;  // skip blanks so pill body never flashes empty
        const runner = _getRunner(pill);
        runner.queue.push({ text, stream });
        _pumpCliRunner(pill, runner);
    };

    // Web-loading visual on a pill: when the parent CLI agent (or any pill that owns
    // the web tool) starts a web search, flip the pill into web-loading mode. CSS
    // hides the streamed output and shows a clean "web" + 3 pulsing dots indicator.
    // Triggered from the marker bridge so it works for piped CLI subprocesses
    // (which can't fire web_callback directly to the frontend).
    window.cliPillWebLoadingStart = (taskId) => {
        const pill = findCliPill(taskId);
        if (!pill) return;
        pill.classList.add('web-loading');
        const eng = _engineForPill(pill);
        if (eng) eng.setShape('globe');
        _startWebFiller(taskId);
    };
    window.cliPillWebLoadingEnd = (taskId) => {
        const pill = findCliPill(taskId);
        if (!pill) return;
        pill.classList.remove('web-loading');
        const eng = _engineForPill(pill);
        if (eng) eng.setShape('loader');
        _stopWebFiller(taskId);
    };

    window.cliSubagentEnd = (taskId, status, summary) => {
        console.log('[minion] end', taskId, status, summary);
        const pill = _findMinionPill(taskId);
        if (!pill) return;
        const finalStatus = status || 'complete';
        pill.dataset.status = finalStatus;
        pill.classList.add('complete');
        // Minion tick stays until absorb cascade removes the wrapper — no
        // sibling-wait + 1s fade like CLI parent pills get.
        const eng = _engineForPill(pill);
        if (eng && finalStatus === 'complete') eng.setShape('tick');

        // Wait for ALL siblings (same parent) to complete, then cascade absorb
        // bottom-to-top. We re-check on each end event — last one tips the cascade.
        const parentId = pill.dataset.parentTaskId;
        const siblings = _siblingMinions(parentId);
        const allComplete = siblings.length > 0
            && siblings.every(s => s.classList.contains('complete'));
        if (!allComplete) return;

        const reversed = siblings.slice().reverse();  // bottom-most absorbed first
        setTimeout(() => {
            reversed.forEach((s, i) => {
                setTimeout(() => {
                    if (!s.isConnected) return;
                    // Drive the absorb on the wrapper so its height collapses in
                    // sync with the inner pill's translateY → -100%. Removing the
                    // wrapper takes the pill with it.
                    const wrap = s.parentElement && s.parentElement.classList.contains('cli-minion-wrap')
                        ? s.parentElement
                        : s;
                    wrap.classList.add('absorbing');
                    wrap.addEventListener('animationend', (ev) => {
                        // Both wrapper and inner pill fire animationend; only act
                        // on the wrapper's own height animation so we don't remove
                        // mid-flight from the inner pill's transform animation.
                        if (ev.target !== wrap) return;
                        // Free the engine before the DOM goes — drops it from the
                        // shared rAF loop and lets the canvas GC.
                        const innerPill = wrap.querySelector('.cli-pill.minion');
                        _detachEngine(innerPill);
                        if (wrap.isConnected) wrap.remove();
                    });
                }, i * MINION_ABSORB_STAGGER_MS);
            });
            // Drop the per-parent drop queue state — the next batch (if any)
            // starts fresh.
            _minionDropQueue.delete(parentId);
            // Batch is done — minions have all completed and are absorbing.
            // Kill any active/pending filler so the parent pill doesn't keep
            // muttering jokes after its children are gone.
            _stopFiller(parentId);
            _fillerState.delete(parentId);
        }, MINION_ABSORB_DELAY_MS);
    };

    // =====================================================================
    // SETTINGS 2.0 — sectioned layout helpers: model fetch/selection,
    // soul & skills management, RAG setting, full reset, Other API models.
    // =====================================================================
    const getEl = (id) => document.getElementById(id);
    const setStatus = (el, text, isError) => {
        if (!el) return;
        el.textContent = text || '';
        el.classList.toggle('is-error', !!isError);
    };
    // Raw API errors are long JSON; keep the status line readable.
    const shortErr = (t) => String(t || '').replace(/\s+/g, ' ').trim().slice(0, 90);

    // Each keyed provider row shows how many models are selected (or "All models").
    async function refreshProviderModelPills() {
        let selected = {};
        try {
            const res = await fetch('/api/models/selected');
            const data = await res.json();
            selected = (data && data.selected) || {};
        } catch (e) { selected = {}; }
        document.querySelectorAll('.settings-model-pill').forEach(pill => {
            const row = pill.closest('.settings-provider-row');
            const pid = pill.dataset.modelPill || (row && row.dataset.provider);
            if (!pid || !row || row.classList.contains('custom-provider-row')) { pill.style.display = 'none'; return; }
            const input = row.querySelector('.settings-provider-input');
            if (!input || !input.disabled) { pill.style.display = 'none'; return; }
            const sel = Array.isArray(selected[pid]) ? selected[pid] : null;
            pill.textContent = sel ? (sel.length + (sel.length === 1 ? ' model' : ' models')) : 'All models';
            pill.title = sel ? 'Ticked models shown on the main page' : 'All live models are shown on the main page';
            pill.style.display = 'inline-flex';
        });
    }

    // ---- section nav ----
    function activateSettingsPane(pane) {
        const nav = document.querySelectorAll('.settings-nav-item');
        const panes = document.querySelectorAll('.settings-pane');
        let found = false;
        panes.forEach(p => { if (p.dataset.pane === pane) found = true; });
        if (!found) pane = 'ai-agents';
        nav.forEach(b => b.classList.toggle('active', b.dataset.pane === pane));
        panes.forEach(p => p.classList.toggle('active', p.dataset.pane === pane));
        if (pane === 'soul') { loadSouls(); loadSkillsMgr(); }
        if (pane === 'rag') loadRagSettings();
        if (pane === 'mcp') loadMcpStatus();
        if (pane === 'remote') loadRemoteControlStatus();
        if (pane === 'browser') loadBrowserStatus();
        if (pane === 'telegram') startTelegramStatusPolling(); else stopTelegramStatusPolling();
        if (pane === 'ai-agents') refreshProviderModelPills();
    }
    document.querySelectorAll('.settings-nav-item').forEach(btn => {
        btn.addEventListener('click', () => activateSettingsPane(btn.dataset.pane));
    });

    // ---- model pick list helpers (AI Agents + Other API form) ----
    function updateTickAll(tickBtn, listEl) {
        if (!tickBtn || !listEl) return;
        const boxes = Array.from(listEl.querySelectorAll('input[type="checkbox"]')).filter(b => {
            const row = b.closest('.model-pick-row');
            return !(row && row.hidden);
        });
        const checked = boxes.filter(b => b.checked).length;
        tickBtn.setAttribute('aria-checked', boxes.length > 0 && checked === boxes.length ? 'true' : 'false');
        tickBtn.classList.toggle('indeterminate', checked > 0 && checked < boxes.length);
    }
    function renderPickList(listEl, models, selectedIds, emptyText) {
        if (!listEl) return;
        listEl.innerHTML = '';
        if (!models || !models.length) {
            const empty = document.createElement('div');
            empty.className = 'model-pick-empty';
            empty.textContent = emptyText || 'No models yet';
            listEl.appendChild(empty);
            return;
        }
        const selSet = selectedIds ? new Set(selectedIds) : null;
        models.forEach(m => {
            const id = typeof m === 'string' ? m : m.id;
            const row = document.createElement('div');
            row.className = 'model-pick-row';
            row.dataset.modelId = id;
            const label = document.createElement('label');
            label.className = 'model-pick-label';
            const box = document.createElement('input');
            box.type = 'checkbox';
            box.value = id;
            box.checked = selSet ? selSet.has(id) : true;
            const textEl = document.createElement('span');
            textEl.className = 'model-pick-name';
            textEl.textContent = id;
            textEl.title = id;
            label.append(box, textEl);
            row.appendChild(label);
            listEl.appendChild(row);
        });
    }
    function checkedValues(listEl) {
        return Array.from(listEl ? listEl.querySelectorAll('input[type="checkbox"]:checked') : []).map(b => b.value);
    }

    // ---- Fetch models window: opened from an API-key row's button or after saving a key ----
    let fetchPopupProvider = null;
    let fetchPopupModels = [];
    let fetchPopupSelected = null;
    let fetchPopupQuery = '';

    // Hide model rows that do not match the search text. Rows stay in the DOM so
    // ticked boxes (also of hidden rows) are kept when the selection is saved.
    function applyFetchPopupSearch() {
        const list = getEl('fetchModelsList');
        const tick = getEl('fetchModelsTickAll');
        if (!list) return;
        const q = fetchPopupQuery.trim().toLowerCase();
        const rows = Array.from(list.querySelectorAll('.model-pick-row'));
        let shown = 0;
        rows.forEach(r => {
            const match = !q || (r.dataset.modelId || '').toLowerCase().includes(q);
            r.hidden = !match;
            if (match) shown++;
        });
        const oldEmpty = list.querySelector('.model-search-empty');
        if (oldEmpty) oldEmpty.remove();
        if (rows.length && q && !shown) {
            const none = document.createElement('div');
            none.className = 'model-search-empty';
            none.textContent = 'No model matches “' + fetchPopupQuery.trim() + '”';
            list.appendChild(none);
        }
        const count = getEl('fetchModelsSearchCount');
        if (count) count.textContent = rows.length ? (shown + ' of ' + rows.length + ' shown') : '';
        const clearBtn = getEl('fetchModelsSearchClear');
        if (clearBtn) clearBtn.style.display = fetchPopupQuery ? '' : 'none';
        updateTickAll(tick, list);
    }
    function resetFetchPopupSearch() {
        fetchPopupQuery = '';
        const input = getEl('fetchModelsSearch');
        if (input) input.value = '';
        const count = getEl('fetchModelsSearchCount');
        if (count) count.textContent = '';
        const clearBtn = getEl('fetchModelsSearchClear');
        if (clearBtn) clearBtn.style.display = 'none';
    }

    function updateFetchPopupStatus(text, isError) {
        const status = getEl('fetchModelsStatus');
        if (!status) return;
        status.textContent = text || '';
        status.classList.toggle('is-error', !!isError);
    }

    function renderFetchPopup() {
        const list = getEl('fetchModelsList');
        renderPickList(list, fetchPopupModels, fetchPopupSelected, 'No models found');
        applyFetchPopupSearch();
    }

    function closeFetchModelsWindow() {
        const ov = getEl('fetchModelsOverlay');
        if (ov) ov.classList.remove('active');
        fetchPopupProvider = null;
        resetFetchPopupSearch();
    }

    async function openFetchModelsWindow(provider, name) {
        const ov = getEl('fetchModelsOverlay');
        if (!ov) return;
        fetchPopupProvider = provider;
        fetchPopupModels = [];
        fetchPopupSelected = null;
        const nameEl = getEl('fetchModelsProviderName');
        if (nameEl) nameEl.textContent = ' ' + (name || provider);
        const scopeEl = getEl('fetchModelsScope');
        if (scopeEl) scopeEl.textContent =
            (customProvidersData.some(p => p.id === provider) ? 'Other API' : 'API Key') +
            ' · provider: ' + provider;
        resetFetchPopupSearch();
        renderFetchPopup();
        updateFetchPopupStatus('Fetching live models from the API…');
        ov.classList.add('active');
        try {
            const res = await fetch('/api/models?provider=' + encodeURIComponent(provider) + '&refresh=1');
            const data = await res.json();
            if (fetchPopupProvider !== provider) return;
            fetchPopupModels = Array.isArray(data.models) ? data.models : [];
            fetchPopupSelected = Array.isArray(data.selected) ? data.selected : null;
            renderFetchPopup();
            if (data.source === 'api') updateFetchPopupStatus(fetchPopupModels.length + ' model(s) fetched live from the API — tick the ones to use');
            else updateFetchPopupStatus('No models fetched — ' + shortErr(data.error || 'the API did not answer'), true);
        } catch (e) {
            if (fetchPopupProvider === provider) {
                renderFetchPopup();
                updateFetchPopupStatus('Failed to fetch models — check the network and try again', true);
            }
        }
    }

    const fetchModelsOverlay = getEl('fetchModelsOverlay');
    if (fetchModelsOverlay) {
        fetchModelsOverlay.addEventListener('click', (e) => { if (e.target === fetchModelsOverlay) closeFetchModelsWindow(); });
    }
    const fetchModelsCloseBtn = getEl('fetchModelsCloseBtn');
    if (fetchModelsCloseBtn) fetchModelsCloseBtn.addEventListener('click', closeFetchModelsWindow);
    const fetchModelsList = getEl('fetchModelsList');
    if (fetchModelsList) fetchModelsList.addEventListener('change', () => updateTickAll(getEl('fetchModelsTickAll'), fetchModelsList));
    const fetchModelsTickAll = getEl('fetchModelsTickAll');
    if (fetchModelsTickAll) fetchModelsTickAll.addEventListener('click', () => {
        const boxes = Array.from(fetchModelsList ? fetchModelsList.querySelectorAll('.model-pick-row:not([hidden]) input[type="checkbox"]') : []);
        if (!boxes.length) return;
        const allChecked = boxes.every(b => b.checked);
        boxes.forEach(b => { b.checked = !allChecked; });
        updateTickAll(fetchModelsTickAll, fetchModelsList);
    });
    const fetchModelsSearch = getEl('fetchModelsSearch');
    if (fetchModelsSearch) {
        fetchModelsSearch.addEventListener('input', () => {
            fetchPopupQuery = fetchModelsSearch.value || '';
            applyFetchPopupSearch();
        });
    }
    const fetchModelsSearchClear = getEl('fetchModelsSearchClear');
    if (fetchModelsSearchClear) fetchModelsSearchClear.addEventListener('click', () => {
        resetFetchPopupSearch();
        applyFetchPopupSearch();
        if (fetchModelsSearch) fetchModelsSearch.focus();
    });
    const fetchModelsSaveBtn = getEl('fetchModelsSaveBtn');
    if (fetchModelsSaveBtn) fetchModelsSaveBtn.addEventListener('click', async () => {
        if (!fetchPopupProvider) return;
        const pid = fetchPopupProvider;
        const ids = checkedValues(fetchModelsList);
        try {
            const res = await fetch('/api/models/selection', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ provider: pid, models: ids }),
            });
            const data = await res.json();
            if (!res.ok || data.error) { updateFetchPopupStatus(data.error || 'Failed to save selection', true); return; }
            fetchPopupSelected = Array.isArray(data.selected) ? data.selected : null;
            updateFetchPopupStatus(ids.length
                ? (ids.length + ' model(s) saved — only these show on the main page')
                : 'Selection cleared — all models show on the main page');
            if (window.showToast) window.showToast(ids.length ? (ids.length + ' model(s) saved') : 'Selection cleared');
            await loadData();
            await refreshProviderModelPills();
            renderFetchPopup();
        } catch (e) { updateFetchPopupStatus('Failed to save selection', true); }
    });
    // ---- Other API form: fetch + tick models ----
    let customFormModels = [];
    let customFormSelected = null;
    function updateCustomModelsProviderName() {
        const nameEl = getEl('customApiModelsProviderName');
        if (!nameEl) return;
        const typed = (customApiName && customApiName.value || '').trim();
        const existing = editingCustomId ? customProvidersData.find(p => p.id === editingCustomId) : null;
        const name = typed || (existing && existing.name) || '';
        nameEl.textContent = name ? ' for ' + name : '';
    }
    function renderCustomFormModels() {
        const listEl = getEl('customApiModelList');
        const tick = getEl('customModelSelectAll');
        renderPickList(listEl, customFormModels, customFormSelected, 'No models loaded yet — click Fetch models');
        updateTickAll(tick, listEl);
    }
    if (customApiName) customApiName.addEventListener('input', updateCustomModelsProviderName);
    function updateCustomModelsNote(text, isError) {
        const note = getEl('customApiModelsNote');
        if (!note) return;
        note.textContent = text || '';
        note.classList.toggle('is-error', !!isError);
    }
    const customApiFetchModelsBtn = getEl('customApiFetchModelsBtn');
    if (customApiFetchModelsBtn) customApiFetchModelsBtn.addEventListener('click', async () => {
        const baseUrl = (customApiBaseUrl && customApiBaseUrl.value || '').trim();
        const key = (customApiKey && customApiKey.value || '').trim();
        const hasSavedKey = editingCustomId && customApiKey && customApiKey.placeholder === 'API key already exists';
        if (!/^https?:\/\//i.test(baseUrl)) { updateCustomModelsNote('Enter a valid Base URL first', true); return; }
        if (!key && !hasSavedKey) { updateCustomModelsNote('Enter the API key first', true); return; }
        updateCustomModelsNote('Fetching models…');
        try {
            let prevSelected = null;
            if (editingCustomId) {
                try {
                    const s = await (await fetch('/api/models?provider=' + encodeURIComponent(editingCustomId))).json();
                    prevSelected = Array.isArray(s.selected) ? s.selected : null;
                } catch (e) { /* ignore */ }
            }
            const res = await fetch('/api/models/fetch', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    id: editingCustomId || undefined,
                    name: (customApiName && customApiName.value || '').trim(),
                    protocol: (protocolDropdown && protocolDropdown.value) || 'anthropic',
                    base_url: baseUrl, api_key: key,
                }),
            });
            const data = await res.json();
            if (!res.ok || data.error) {
                customFormModels = []; customFormSelected = null; renderCustomFormModels();
                updateCustomModelsNote(data.error || 'Failed to fetch models', true);
                return;
            }
            customFormModels = Array.isArray(data.models) ? data.models : [];
            customFormSelected = prevSelected;
            renderCustomFormModels();
            updateCustomModelsNote(customFormModels.length + ' model(s) fetched — tick the ones to use');
        } catch (e) { updateCustomModelsNote('Failed to fetch models', true); }
    });
    const customApiModelList = getEl('customApiModelList');
    if (customApiModelList) customApiModelList.addEventListener('change', () => updateTickAll(getEl('customModelSelectAll'), customApiModelList));
    const customModelSelectAll = getEl('customModelSelectAll');
    if (customModelSelectAll) customModelSelectAll.addEventListener('click', () => {
        const boxes = Array.from(customApiModelList ? customApiModelList.querySelectorAll('input[type="checkbox"]') : []);
        if (!boxes.length) return;
        const allChecked = boxes.every(b => b.checked);
        boxes.forEach(b => { b.checked = !allChecked; });
        updateTickAll(customModelSelectAll, customApiModelList);
    });

    // ---- Soul & Skills management ----
    let soulsData = [];
    let editingSoulId = null;
    function openSoulInEditor(soul) {
        editingSoulId = soul ? soul.id : '';
        const title = getEl('soulEditorTitle');
        if (title) title.textContent = soul ? ('Edit soul — ' + soul.name) : 'New soul';
        const name = getEl('soulName');
        const content = getEl('soulContent');
        if (name) { name.value = soul ? soul.name : ''; name.disabled = !!(soul && soul.builtin); }
        if (content) content.value = soul ? soul.content : '';
        setStatus(getEl('soulStatus'), '');
    }
    function renderSouls(selectId) {
        const listEl = getEl('soulList');
        if (!listEl) return;
        listEl.innerHTML = '';
        soulsData.forEach(s => {
            const row = document.createElement('div');
            row.className = 'soul-row' + (s.active ? ' active' : '');
            const info = document.createElement('div');
            info.className = 'soul-row-info';
            const nm = document.createElement('span');
            nm.className = 'soul-row-name';
            nm.textContent = s.name;
            const badges = document.createElement('span');
            badges.className = 'soul-row-badges';
            if (s.active) badges.innerHTML += '<span class="soul-badge active">Active</span>';
            if (s.builtin) badges.innerHTML += '<span class="soul-badge">Default</span>';
            if (s.overridden) badges.innerHTML += '<span class="soul-badge edited">Edited</span>';
            info.append(nm, badges);
            const actions = document.createElement('div');
            actions.className = 'soul-row-actions';
            if (!s.active) {
                const use = document.createElement('button');
                use.type = 'button'; use.className = 'settings-action-btn mini'; use.textContent = 'Use';
                use.addEventListener('click', () => setActiveSoul(s.id));
                actions.appendChild(use);
            }
            const edit = document.createElement('button');
            edit.type = 'button'; edit.className = 'settings-action-btn mini'; edit.textContent = 'Edit';
            edit.addEventListener('click', () => openSoulInEditor(s));
            actions.appendChild(edit);
            const delLabel = s.builtin ? (s.overridden ? 'Restore' : '') : 'Delete';
            if (delLabel) {
                const del = document.createElement('button');
                del.type = 'button'; del.className = 'settings-action-btn mini danger'; del.textContent = delLabel;
                del.title = s.builtin ? 'Remove the edit and restore the default prompt' : 'Delete this soul';
                del.addEventListener('click', () => deleteSoul(s, del));
                actions.appendChild(del);
            }
            row.append(info, actions);
            listEl.appendChild(row);
        });
        if (selectId) {
            const s = soulsData.find(x => x.id === selectId);
            if (s) openSoulInEditor(s);
        }
    }
    async function loadSouls(selectId) {
        const listEl = getEl('soulList');
        if (!listEl) return;
        try {
            const data = await (await fetch('/api/souls')).json();
            soulsData = Array.isArray(data.souls) ? data.souls : [];
            if (!editingSoulId) { const d = soulsData.find(x => x.id === 'default'); if (d) openSoulInEditor(d); }
            renderSouls(selectId || editingSoulId);
        } catch (e) { listEl.innerHTML = '<div class="model-pick-empty">Failed to load souls</div>'; }
    }
    async function setActiveSoul(id) {
        try {
            const res = await fetch('/api/souls/active', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }),
            });
            const data = await res.json();
            if (!res.ok || data.error) { if (window.showToast) window.showToast(data.error || 'Failed to set active soul'); return; }
            if (window.showToast) window.showToast('Active soul changed');
            loadSouls();
        } catch (e) { /* ignore */ }
    }
    function deleteSoul(s, btn) {
        if (s.builtin) {
            fetch('/api/souls/delete', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: s.id }),
            }).then(r => r.json()).then(() => {
                if (window.showToast) window.showToast('Default Soul restored');
                editingSoulId = null; loadSouls('default');
            }).catch(() => {});
            return;
        }
        if (btn && btn.dataset.confirm !== '1') {
            btn.dataset.confirm = '1'; btn.textContent = 'Confirm?';
            setTimeout(() => { if (btn.isConnected) { btn.dataset.confirm = ''; btn.textContent = 'Delete'; } }, 3000);
            return;
        }
        fetch('/api/souls/delete', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: s.id }),
        }).then(r => r.json()).then(d => {
            if (d.error) { if (window.showToast) window.showToast(d.error); return; }
            if (editingSoulId === s.id) editingSoulId = null;
            if (window.showToast) window.showToast('Soul deleted');
            loadSouls();
        }).catch(() => {});
    }
    const soulAddBtn = getEl('soulAddBtn');
    if (soulAddBtn) soulAddBtn.addEventListener('click', () => openSoulInEditor(null));
    const soulSaveBtn = getEl('soulSaveBtn');
    if (soulSaveBtn) soulSaveBtn.addEventListener('click', async () => {
        const name = (getEl('soulName') && getEl('soulName').value || '').trim();
        const content = getEl('soulContent') && getEl('soulContent').value || '';
        if (!content.trim()) { setStatus(getEl('soulStatus'), 'Write the soul text first', true); return; }
        setStatus(getEl('soulStatus'), 'Saving…');
        try {
            const res = await fetch('/api/souls/save', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ id: editingSoulId || undefined, name, content }),
            });
            const data = await res.json();
            if (!res.ok || data.error) { setStatus(getEl('soulStatus'), data.error || 'Failed to save', true); return; }
            setStatus(getEl('soulStatus'), 'Saved');
            editingSoulId = data.soul && data.soul.id;
            if (window.showToast) window.showToast('Soul saved: ' + (data.soul && data.soul.name));
            loadSouls(editingSoulId);
        } catch (e) { setStatus(getEl('soulStatus'), 'Failed to save', true); }
    });
    const soulResetBtn = getEl('soulResetBtn');
    if (soulResetBtn) soulResetBtn.addEventListener('click', () => {
        const s = soulsData.find(x => x.id === (editingSoulId || 'default')) || soulsData.find(x => x.id === 'default');
        openSoulInEditor(s || null);
    });

    // ---- Skills management ----
    let skillsMgrData = { skills: [], defaults: [], removed: [] };
    let editingSkillName = null;
    function openSkillInEditor(name, content, isNew) {
        editingSkillName = isNew ? null : name;
        const title = getEl('skillEditorTitle');
        if (title) title.textContent = isNew ? 'Add skill' : ('Edit skill — ' + name);
        const nameEl = getEl('skillName');
        const targetEl = getEl('skillTarget');
        const contentEl = getEl('skillContent');
        if (nameEl) { nameEl.value = isNew ? '' : name; nameEl.disabled = !isNew; }
        if (targetEl) { targetEl.value = ''; targetEl.disabled = !isNew; }
        if (contentEl) contentEl.value = isNew ? '' : (content || '');
        setStatus(getEl('skillStatus'), '');
    }
    async function loadSkillsMgr() {
        const listEl = getEl('mgrSkillsList');
        if (!listEl) return;
        try {
            const data = await (await fetch('/api/skills')).json();
            skillsMgrData = {
                skills: Array.isArray(data.skills) ? data.skills : [],
                defaults: Array.isArray(data.defaults) ? data.defaults : [],
                removed: Array.isArray(data.removed) ? data.removed : [],
            };
            renderSkillsMgr();
        } catch (e) { listEl.innerHTML = '<div class="model-pick-empty">Failed to load skills</div>'; }
    }
    function skillRow(name, badges, actions) {
        const row = document.createElement('div');
        row.className = 'soul-row';
        const info = document.createElement('div');
        info.className = 'soul-row-info';
        const nm = document.createElement('span'); nm.className = 'soul-row-name'; nm.textContent = name;
        const bs = document.createElement('span'); bs.className = 'soul-row-badges';
        badges.forEach(b => { bs.innerHTML += '<span class="soul-badge ' + (b.cls || '') + '">' + b.text + '</span>'; });
        info.append(nm, bs);
        const act = document.createElement('div'); act.className = 'soul-row-actions';
        actions.forEach(a => act.appendChild(a));
        row.append(info, act);
        return row;
    }
    function renderSkillsMgr() {
        const listEl = getEl('mgrSkillsList');
        if (!listEl) return;
        listEl.innerHTML = '';
        const seen = new Set();
        const addEditDelete = (name, kind) => {
            const edit = document.createElement('button');
            edit.type = 'button'; edit.className = 'settings-action-btn mini'; edit.textContent = 'Edit';
            edit.addEventListener('click', async () => {
                try {
                    const res = await fetch('/api/skills/' + encodeURIComponent(name));
                    const d = await res.json();
                    if (!res.ok || d.error) { setStatus(getEl('skillStatus'), d.error || 'Failed to load skill', true); return; }
                    openSkillInEditor(name, d.content, false);
                    setStatus(getEl('skillStatus'), d.default ? 'Default skill — saving stores your edited copy' : '');
                } catch (e) { setStatus(getEl('skillStatus'), 'Failed to load skill', true); }
            });
            const del = document.createElement('button');
            del.type = 'button'; del.className = 'settings-action-btn mini danger';
            del.textContent = kind === 'default' ? 'Remove' : 'Delete';
            del.title = kind === 'default' ? 'Hide this default skill (restore it any time)' : 'Delete this skill';
            del.addEventListener('click', () => {
                if (del.dataset.confirm !== '1') {
                    del.dataset.confirm = '1'; del.textContent = 'Confirm?';
                    setTimeout(() => { if (del.isConnected) { del.dataset.confirm = ''; del.textContent = kind === 'default' ? 'Remove' : 'Delete'; } }, 3000);
                    return;
                }
                fetch('/api/skills/' + encodeURIComponent(name), { method: 'DELETE' })
                    .then(r => r.json())
                    .then(() => { if (editingSkillName === name) { editingSkillName = null; openSkillInEditor(null, '', true); }
                        if (window.showToast) window.showToast(kind === 'default' ? 'Default skill removed' : 'Skill deleted'); loadSkillsMgr(); })
                    .catch(() => {});
            });
            return [edit, del];
        };
        // user files first (override / custom), then untouched defaults
        skillsMgrData.skills.forEach(name => {
            if (seen.has(name)) return; seen.add(name);
            const isOverride = skillsMgrData.defaults.includes(name);
            listEl.appendChild(skillRow(name,
                [{ text: isOverride ? 'Override' : 'Custom', cls: isOverride ? 'edited' : 'active' }],
                addEditDelete(name, isOverride ? 'override' : 'custom')));
        });
        skillsMgrData.defaults.forEach(name => {
            if (seen.has(name)) return; seen.add(name);
            listEl.appendChild(skillRow(name, [{ text: 'Default' }], addEditDelete(name, 'default')));
        });
        skillsMgrData.removed.forEach(name => {
            if (seen.has(name)) return; seen.add(name);
            const restore = document.createElement('button');
            restore.type = 'button'; restore.className = 'settings-action-btn mini'; restore.textContent = 'Restore';
            restore.addEventListener('click', () => {
                fetch('/api/skills/' + encodeURIComponent(name) + '/restore', { method: 'POST' })
                    .then(r => r.json())
                    .then(() => { if (window.showToast) window.showToast('Default skill restored'); loadSkillsMgr(); })
                    .catch(() => {});
            });
            listEl.appendChild(skillRow(name, [{ text: 'Removed', cls: 'danger' }], [restore]));
        });
        if (!listEl.children.length) {
            listEl.innerHTML = '<div class="model-pick-empty">No skills found</div>';
        }
    }
    const skillAddBtn = getEl('skillAddBtn');
    if (skillAddBtn) skillAddBtn.addEventListener('click', () => openSkillInEditor(null, '', true));
    const skillResetBtn = getEl('skillResetBtn');
    if (skillResetBtn) skillResetBtn.addEventListener('click', () => openSkillInEditor(null, '', true));
    const skillSaveBtn = getEl('skillSaveBtn');
    if (skillSaveBtn) skillSaveBtn.addEventListener('click', async () => {
        const content = getEl('skillContent') && getEl('skillContent').value || '';
        const status = getEl('skillStatus');
        if (!content.trim()) { setStatus(status, 'Write the skill text first', true); return; }
        const url = editingSkillName ? ('/api/skills/' + encodeURIComponent(editingSkillName)) : '/api/skills';
        const payload = editingSkillName
            ? { content }
            : {
                name: (getEl('skillName') && getEl('skillName').value || '').trim(),
                target: (getEl('skillTarget') && getEl('skillTarget').value || '').trim(),
                content,
            };
        setStatus(status, 'Saving…');
        try {
            const res = await fetch(url, {
                method: editingSkillName ? 'PUT' : 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (!res.ok || data.error) { setStatus(status, data.error || 'Failed to save', true); return; }
            setStatus(status, 'Saved');
            const savedName = data.name || editingSkillName;
            editingSkillName = savedName || null;
            if (window.showToast) window.showToast('Skill saved' + (savedName ? ': ' + savedName : ''));
            loadSkillsMgr();
            if (savedName) openSkillInEditor(savedName, content, false);
        } catch (e) { setStatus(status, 'Failed to save', true); }
    });

    // ---- RAG settings (future plan: saved now) ----
    async function loadRagSettings() {
        try {
            const data = await (await fetch('/api/rag')).json();
            const en = getEl('ragEnabledToggle'); if (en) en.setAttribute('aria-checked', data.enabled ? 'true' : 'false');
            const st = getEl('ragStaticToggle'); if (st) st.setAttribute('aria-checked', data.static_memory === false ? 'false' : 'true');
            const cs = getEl('ragChunkSize'); if (cs) cs.value = data.chunk_size;
            const co = getEl('ragChunkOverlap'); if (co) co.value = data.chunk_overlap;
        } catch (e) { /* ignore */ }
    }
    ['ragEnabledToggle', 'ragStaticToggle'].forEach(id => {
        const el = getEl(id);
        if (el) el.addEventListener('click', () => {
            el.setAttribute('aria-checked', el.getAttribute('aria-checked') !== 'true' ? 'true' : 'false');
        });
    });
    const ragSaveBtn = getEl('ragSaveBtn');
    if (ragSaveBtn) ragSaveBtn.addEventListener('click', async () => {
        const status = getEl('ragStatus');
        setStatus(status, 'Saving…');
        try {
            const res = await fetch('/api/rag', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    enabled: getEl('ragEnabledToggle') && getEl('ragEnabledToggle').getAttribute('aria-checked') === 'true',
                    static_memory: getEl('ragStaticToggle') && getEl('ragStaticToggle').getAttribute('aria-checked') === 'true',
                    chunk_size: getEl('ragChunkSize') && getEl('ragChunkSize').value,
                    chunk_overlap: getEl('ragChunkOverlap') && getEl('ragChunkOverlap').value,
                }),
            });
            const data = await res.json();
            if (!res.ok || data.error) { setStatus(status, data.error || 'Failed to save', true); return; }
            setStatus(status, 'Saved' + (data.enabled ? ' — RAG pipeline is a future plan, setting is stored' : ''));
            if (window.showToast) window.showToast('RAG settings saved');
        } catch (e) { setStatus(status, 'Failed to save', true); }
    });

    // ---- Full reset ----
    const resetStartBtn = getEl('resetStartBtn');
    const resetConfirmBox = getEl('resetConfirmBox');
    if (resetStartBtn) resetStartBtn.addEventListener('click', () => { if (resetConfirmBox) resetConfirmBox.hidden = false; });
    const resetCancelBtn = getEl('resetCancelBtn');
    if (resetCancelBtn) resetCancelBtn.addEventListener('click', () => { if (resetConfirmBox) resetConfirmBox.hidden = true; });
    const resetConfirmBtn = getEl('resetConfirmBtn');
    if (resetConfirmBtn) resetConfirmBtn.addEventListener('click', async () => {
        const status = getEl('resetStatus');
        setStatus(status, 'Resetting…');
        resetConfirmBtn.disabled = true;
        try {
            const res = await fetch('/api/reset', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }),
            });
            const data = await res.json();
            if (!res.ok || data.error) { setStatus(status, data.error || 'Reset failed', true); resetConfirmBtn.disabled = false; return; }
            setStatus(status, 'Reset complete. Reloading…');
            if (window.showToast) window.showToast('WinGent reset complete');
            setTimeout(() => window.location.reload(), 1200);
        } catch (e) { setStatus(status, 'Reset failed', true); resetConfirmBtn.disabled = false; }
    });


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
    // ---- Settings -> Browser: extension status + connect steps ----
    function setBrowserText(id, text) { const el = getEl(id); if (el) el.textContent = text || '—'; }
    function renderBrowserStatus(s) {
        s = s || {};
        const connected = !!s.extension_connected;
        const staged = !!s.extension_staged;
        const dot = getEl('browserStatusDot');
        if (dot) { dot.classList.toggle('connected', connected); dot.classList.toggle('waiting', !connected); }
        let msg;
        if (s.ok === false && s.error) msg = s.error;
        else if (connected) msg = 'Connected — the extension is talking to WinGent.';
        else if (staged) msg = 'Extension files ready — waiting for the extension to connect.';
        else msg = 'Extension files not staged yet — click “Pair again”.';
        setBrowserText('browserExtStatus', msg);
        setBrowserText('browserLocalAddress', connected && s.local_address ? 'Local address: ' + s.local_address : 'Local address: — (not connected)');
        setBrowserText('browserEngineValue', connected && s.engine ? (s.engine + (s.engine_path ? ' · ' + s.engine_path : '')) : 'Not connected');
        setBrowserText('browserExtensionPath', s.extension_path || '—');
        setBrowserText('browserExtensionId', s.extension_id_verified ? s.extension_id + ' (verified)' : '— (not verified)');
        setBrowserText('browserExtensionVersion', connected && s.extension_version ? s.extension_version : '—');
        setBrowserText('browserExtensionState', connected ? (s.extension_id_verified ? 'Connected and verified' : 'Connected (details not reported)') : staged ? 'Files staged — browser not connected' : 'Not staged yet');
    }
    async function loadBrowserStatus() {
        try {
            const res = await fetch('/api/browser/status');
            renderBrowserStatus(await res.json());
        } catch (e) { setBrowserText('browserExtStatus', 'Could not read browser status.'); }
    }
    const browserPairBtn = getEl('browserPairBtn');
    if (browserPairBtn) browserPairBtn.addEventListener('click', async () => {
        if (window.showToast) window.showToast('Re-pairing browser extension…');
        try {
            const res = await fetch('/api/browser/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
            const data = await res.json();
            renderBrowserStatus(data);
            if (window.showToast) window.showToast(data.ok === false ? (data.error || 'Pair failed') : 'Extension line refreshed');
            setTimeout(loadBrowserStatus, 1200);
        } catch (e) { if (window.showToast) window.showToast('Could not pair again'); }
    });
    const browserOpenFolderBtn = getEl('browserOpenFolderBtn');
    if (browserOpenFolderBtn) browserOpenFolderBtn.addEventListener('click', async () => {
        try {
            const res = await fetch('/api/browser/open-folder', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
            const data = await res.json();
            if (data.ok === false && window.showToast) window.showToast(data.error || 'Could not open the extension folder');
        } catch (e) { if (window.showToast) window.showToast('Could not open the extension folder'); }
    });
    loadBrowserStatus();
    setInterval(() => {
        const pane = getEl('settingsBrowserView');
        if (pane && pane.classList.contains('active')) loadBrowserStatus();
    }, 2000);
    startRemotePairingPoll();
    loadRemoteControlStatus();
    loadMcpStatus();

    function loadSettingsExtras() {
        refreshProviderModelPills();
        const navActive = document.querySelector('.settings-nav-item.active');
        activateSettingsPane(navActive ? navActive.dataset.pane : 'ai-agents');
    }
});
