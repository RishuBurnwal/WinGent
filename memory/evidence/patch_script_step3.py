import io, sys

PATH = "WinGent/ui/script.js"
text = io.open(PATH, "r", encoding="utf-8", newline=None).read()
orig = text

def rep(old, new, count=1):
    global text
    if old not in text:
        print("MISS:", old[:80].replace("\n", "\\n"))
        sys.exit(1)
    text = text.replace(old, new, count)

# 1) seal/unseal show/hide model pill
rep("""        if (deleteBtn) deleteBtn.style.display = 'flex';
        if (fetchBtn) fetchBtn.style.display = 'inline-flex';
    };""",
"""        if (deleteBtn) deleteBtn.style.display = 'flex';
        if (fetchBtn) fetchBtn.style.display = 'inline-flex';
        const pill = row.querySelector('.settings-model-pill');
        if (pill && !row.classList.contains('custom-provider-row')) {
            pill.style.display = 'inline-flex';
            if (typeof refreshProviderModelPills === 'function') refreshProviderModelPills();
        }
    };""")

rep("""        if (deleteBtn) deleteBtn.style.display = 'none';
        // Search-service rows (searchapi/sofya/specstream) are not LLM providers: no model fetch there.
        if (fetchBtn) fetchBtn.style.display = ['openai', 'anthropic', 'google', 'groq', 'nvidia'].includes(provider) ? 'inline-flex' : 'none';
    };""",
"""        if (deleteBtn) deleteBtn.style.display = 'none';
        // Search-service rows (searchapi/sofya/specstream) are not LLM providers: no model fetch there.
        if (fetchBtn) fetchBtn.style.display = ['openai', 'anthropic', 'google', 'groq', 'nvidia'].includes(provider) ? 'inline-flex' : 'none';
        const pill = row.querySelector('.settings-model-pill');
        if (pill) pill.style.display = 'none';
    };""")

# 2) after loadKeyStatus gates, refresh pills
rep("""                populateProviderSelect();
                // If Google has no API key, check if Vertex is configured instead""",
"""                populateProviderSelect();
                if (typeof refreshProviderModelPills === 'function') refreshProviderModelPills();
                // If Google has no API key, check if Vertex is configured instead""")

# 3) custom provider rows: Models / Edit / Rename / Delete
rep("""    function renderCustomProviders() {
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
            const edit = document.createElement('button');
            edit.type = 'button';
            edit.className = 'custom-provider-edit';
            edit.textContent = 'Edit';
            edit.addEventListener('click', () => openCustomApiForm(p));
            const del = document.createElement('button');
            del.type = 'button';
            del.className = 'settings-delete-btn custom-provider-delete';
            del.title = 'Remove Other API';
            del.style.display = 'flex';
            del.innerHTML = TRASH_SVG;
            del.addEventListener('click', () => deleteCustomProvider(p));
            row.append(name, meta, edit, del);
            customProviderList.appendChild(row);
        });
    }""",
"""    function inlineRenameCustomProvider(p, nameEl, metaEl, row) {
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
            models.addEventListener('click', () => openFetchModelsWindow(p.id, p.name, true));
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
    }""")

# 4) openCustomApiForm header + models provider name
rep("""        editingCustomId = existing ? existing.id : null;
        if (customApiFormTitle) customApiFormTitle.textContent = existing ? 'Edit Other API' : 'Other API';
        customApiName.value = existing ? (existing.name || '') : '';""",
"""        editingCustomId = existing ? existing.id : null;
        if (customApiFormTitle) customApiFormTitle.textContent = existing ? ('Edit Other API — ' + (existing.name || '')) : 'Other API';
        customApiName.value = existing ? (existing.name || '') : '';
        updateCustomModelsProviderName();""")

# 5) afterCustomProviderChange + save handler overview removal
rep("""    function afterCustomProviderChange() {
        loadCustomProviders();
        loadKeyStatus();
        loadData();
        loadModelsOverview(false);
    }""",
"""    function afterCustomProviderChange() {
        loadCustomProviders();
        loadKeyStatus();
        loadData();
        if (typeof refreshProviderModelPills === 'function') refreshProviderModelPills();
    }""")

# 6) activateSettingsPane
rep("""        if (pane === 'soul') { loadSouls(); loadSkillsMgr(); }
        if (pane === 'rag') loadRagSettings();
        if (pane === 'ai-agents') loadModelsOverview(false);
    }""",
"""        if (pane === 'soul') { loadSouls(); loadSkillsMgr(); }
        if (pane === 'rag') loadRagSettings();
        if (pane === 'ai-agents') refreshProviderModelPills();
    }""")

# 7) renderPickList + custom CRUD controls
rep("""    function renderPickList(listEl, models, selectedIds, emptyText) {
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
            const label = document.createElement('label');
            label.className = 'model-pick-row';
            const box = document.createElement('input');
            box.type = 'checkbox';
            box.value = id;
            box.checked = selSet ? selSet.has(id) : true;
            const text = document.createElement('span');
            text.className = 'model-pick-name';
            text.textContent = (typeof m === 'object' && m.display_name && m.display_name !== id)
                ? (m.display_name + ' (' + id + ')') : id;
            label.append(box, text);
            listEl.appendChild(label);
        });
    }""",
"""    function inlineModelEditor(row, provider, id, display, refresh, isEdit) {
        if (!provider || row.querySelector('.model-inline-editor')) return;
        const editor = document.createElement('span');
        editor.className = 'model-inline-editor';
        let idInput = null;
        if (isEdit) {
            idInput = document.createElement('input');
            idInput.type = 'text';
            idInput.className = 'model-inline-input';
            idInput.value = id;
            idInput.placeholder = 'Model ID';
            idInput.setAttribute('aria-label', 'Model ID');
        }
        const nameInput = document.createElement('input');
        nameInput.type = 'text';
        nameInput.className = 'model-inline-input';
        nameInput.value = display && display !== id ? display : id;
        nameInput.placeholder = 'Display name';
        nameInput.setAttribute('aria-label', 'Model display name');
        const save = document.createElement('button');
        save.type = 'button'; save.className = 'settings-action-btn mini'; save.textContent = 'Save';
        const cancel = document.createElement('button');
        cancel.type = 'button'; cancel.className = 'settings-action-btn mini'; cancel.textContent = 'Cancel';
        const nameEl = row.querySelector('.model-pick-name');
        const actions = row.querySelector('.model-row-actions');
        const close = () => {
            editor.remove();
            if (nameEl) nameEl.style.display = '';
            if (actions) actions.style.display = '';
        };
        save.addEventListener('click', async () => {
            const newId = idInput ? idInput.value.trim() : id;
            const newName = nameInput.value.trim() || newId;
            if (!newId) { if (window.showToast) window.showToast('Model ID is required'); return; }
            if (/\\s/.test(newId)) { if (window.showToast) window.showToast('Model ID cannot contain spaces'); return; }
            try {
                const url = isEdit ? '/api/models/custom/save' : '/api/models/custom/rename';
                const body = isEdit
                    ? { provider: provider, old_id: id, id: newId, display_name: newName }
                    : { provider: provider, id: id, display_name: newName };
                const res = await fetch(url, {
                    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
                });
                const d = await res.json();
                if (!res.ok || d.error) { if (window.showToast) window.showToast(d.error || 'Save failed'); return; }
                if (window.showToast) window.showToast((isEdit ? 'Model updated: ' : 'Model renamed: ') + newId);
                if (typeof refresh === 'function') await refresh();
            } catch (e) { if (window.showToast) window.showToast('Save failed'); }
        });
        cancel.addEventListener('click', close);
        if (isEdit) editor.appendChild(idInput);
        editor.append(nameInput, save, cancel);
        if (nameEl) nameEl.style.display = 'none';
        if (actions) actions.style.display = 'none';
        row.insertBefore(editor, actions || null);
        (isEdit ? idInput : nameInput).focus();
    }

    function renderPickList(listEl, models, selectedIds, emptyText, opts) {
        if (!listEl) return;
        opts = opts || {};
        listEl.innerHTML = '';
        if (!models || !models.length) {
            const empty = document.createElement('div');
            empty.className = 'model-pick-empty';
            empty.textContent = emptyText || 'No models yet';
            listEl.appendChild(empty);
            return;
        }
        const selSet = selectedIds ? new Set(selectedIds) : null;
        const provider = opts.provider || null;
        const refresh = async () => { if (typeof opts.onChange === 'function') await opts.onChange(); };
        models.forEach(m => {
            const id = typeof m === 'string' ? m : m.id;
            const display = (typeof m === 'object' && m.display_name) ? m.display_name : id;
            const isCustom = typeof m === 'object' && !!m.custom;
            const row = document.createElement('div');
            row.className = 'model-pick-row' + (isCustom ? ' model-pick-custom' : '');
            row.dataset.modelId = id;
            const label = document.createElement('label');
            label.className = 'model-pick-label';
            const box = document.createElement('input');
            box.type = 'checkbox';
            box.value = id;
            box.checked = selSet ? selSet.has(id) : true;
            const textEl = document.createElement('span');
            textEl.className = 'model-pick-name';
            textEl.textContent = (display !== id) ? (display + ' (' + id + ')') : id;
            textEl.title = id;
            label.append(box, textEl);
            row.appendChild(label);
            if (isCustom) {
                const badge = document.createElement('span');
                badge.className = 'model-custom-badge';
                badge.textContent = 'Custom';
                const actions = document.createElement('span');
                actions.className = 'model-row-actions';
                const edit = document.createElement('button');
                edit.type = 'button'; edit.className = 'model-row-btn'; edit.textContent = 'Edit';
                edit.title = 'Edit this custom model ID and name';
                edit.addEventListener('click', () => inlineModelEditor(row, provider, id, display, refresh, true));
                const rename = document.createElement('button');
                rename.type = 'button'; rename.className = 'model-row-btn'; rename.textContent = 'Rename';
                rename.title = 'Rename this custom model display name';
                rename.addEventListener('click', () => inlineModelEditor(row, provider, id, display, refresh, false));
                const del = document.createElement('button');
                del.type = 'button'; del.className = 'model-row-btn danger'; del.textContent = 'Delete';
                del.title = 'Delete this custom model';
                del.addEventListener('click', async () => {
                    if (!provider) return;
                    try {
                        const res = await fetch('/api/models/custom/delete', {
                            method: 'POST', headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ provider: provider, id: id }),
                        });
                        const d = await res.json();
                        if (!res.ok || d.error) { if (window.showToast) window.showToast(d.error || 'Delete failed'); return; }
                        if (window.showToast) window.showToast('Model removed: ' + id);
                        await refresh();
                    } catch (e) { if (window.showToast) window.showToast('Delete failed'); }
                });
                actions.append(edit, rename, del);
                row.append(badge, actions);
            }
            listEl.appendChild(row);
        });
    }""")

# 8) remove the whole AI Agents Model Selection overview block
start = text.index("    // ---- AI Agents → Model Selection (all providers, grouped by provider) ----")
end_marker = "    // ---- Fetch models window: opened from an API-key row's button or after saving a key ----"
end = text.index(end_marker)
text = text[:start] + text[end:]

# 9) fetch popup rendering supporting custom models + reload
rep("""    function renderFetchPopup() {
        const list = getEl('fetchModelsList');
        renderPickList(list, fetchPopupModels, fetchPopupSelected, 'No models found');
        updateTickAll(getEl('fetchModelsTickAll'), list);
    }""",
"""    function renderFetchPopup() {
        const list = getEl('fetchModelsList');
        renderPickList(list, fetchPopupModels, fetchPopupSelected, 'No models found', {
            provider: fetchPopupProvider,
            onChange: () => reloadFetchPopupModels(),
        });
        updateTickAll(getEl('fetchModelsTickAll'), list);
    }

    async function reloadFetchPopupModels() {
        const pid = fetchPopupProvider;
        if (!pid) return;
        try {
            const res = await fetch('/api/models?provider=' + encodeURIComponent(pid));
            const data = await res.json();
            if (fetchPopupProvider !== pid) return;
            fetchPopupModels = Array.isArray(data.models) ? data.models : [];
            fetchPopupSelected = Array.isArray(data.selected) ? data.selected : fetchPopupSelected;
            renderFetchPopup();
            if (data.source === 'api') updateFetchPopupStatus(fetchPopupModels.length + ' model(s) from the API — tick the ones to use');
            else if (data.source === 'custom') updateFetchPopupStatus(fetchPopupModels.length + ' custom model(s) — live API list unavailable');
            else updateFetchPopupStatus('No models fetched — ' + shortErr(data.error || 'the API did not answer'), true);
        } catch (e) { updateFetchPopupStatus('Failed to fetch models', true); }
    }""")

# 10) openFetchModelsWindow signature/header
rep("""    async function openFetchModelsWindow(provider, name) {
        const ov = getEl('fetchModelsOverlay');
        if (!ov) return;
        fetchPopupProvider = provider;
        fetchPopupModels = [];
        fetchPopupSelected = null;
        const nameEl = getEl('fetchModelsProviderName');
        if (nameEl) nameEl.textContent = name ? ' — ' + name : '';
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
    }""",
"""    async function openFetchModelsWindow(provider, name, isCustom) {
        const ov = getEl('fetchModelsOverlay');
        if (!ov) return;
        fetchPopupProvider = provider;
        fetchPopupIsCustom = !!isCustom;
        fetchPopupModels = [];
        fetchPopupSelected = null;
        const nameEl = getEl('fetchModelsProviderName');
        if (nameEl) nameEl.textContent = ' ' + (name || provider);
        const scopeEl = getEl('fetchModelsScope');
        if (scopeEl) scopeEl.textContent = isCustom
            ? ('Other API · provider: ' + provider)
            : ('API Key · provider: ' + provider);
        const idInput = getEl('fetchCustomModelId');
        const nameInput = getEl('fetchCustomModelName');
        if (idInput) idInput.value = '';
        if (nameInput) nameInput.value = '';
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
            else if (data.source === 'custom') updateFetchPopupStatus(fetchPopupModels.length + ' custom model(s) — live API list unavailable');
            else updateFetchPopupStatus('No models fetched — ' + shortErr(data.error || 'the API did not answer'), true);
        } catch (e) {
            if (fetchPopupProvider === provider) {
                renderFetchPopup();
                updateFetchPopupStatus('Failed to fetch models — check the network and try again', true);
            }
        }
    }""")

rep("""    let fetchPopupProvider = null;
    let fetchPopupModels = [];
    let fetchPopupSelected = null;""",
"""    let fetchPopupProvider = null;
    let fetchPopupModels = [];
    let fetchPopupSelected = null;
    let fetchPopupIsCustom = false;""")

# 11) fetch save + custom add model button + refresh pills
rep("""            loadData();
            loadModelsOverview(false);
        } catch (e) { updateFetchPopupStatus('Failed to save selection', true); }
    });""",
"""            loadData();
            refreshProviderModelPills();
        } catch (e) { updateFetchPopupStatus('Failed to save selection', true); }
    });
    const fetchCustomModelAddBtn = getEl('fetchCustomModelAddBtn');
    if (fetchCustomModelAddBtn) fetchCustomModelAddBtn.addEventListener('click', async () => {
        if (!fetchPopupProvider) return;
        const idInput = getEl('fetchCustomModelId');
        const nameInput = getEl('fetchCustomModelName');
        const mid = (idInput && idInput.value || '').trim();
        const nm = (nameInput && nameInput.value || '').trim();
        if (!mid) { updateFetchPopupStatus('Enter a model ID to add', true); return; }
        try {
            const res = await fetch('/api/models/custom/save', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ provider: fetchPopupProvider, id: mid, display_name: nm || mid }),
            });
            const d = await res.json();
            if (!res.ok || d.error) { updateFetchPopupStatus(d.error || 'Failed to add model', true); return; }
            if (idInput) idInput.value = '';
            if (nameInput) nameInput.value = '';
            await reloadFetchPopupModels();
            updateFetchPopupStatus('Custom model added: ' + mid);
        } catch (e) { updateFetchPopupStatus('Failed to add model', true); }
    });""")

# 12) custom form models: provider name + opts + reload + add custom model
rep("""    function renderCustomFormModels() {
        const listEl = getEl('customApiModelList');
        const tick = getEl('customModelSelectAll');
        renderPickList(listEl, customFormModels, customFormSelected, 'No models loaded yet — click Fetch models');
        updateTickAll(tick, listEl);
    }""",
"""    function updateCustomModelsProviderName() {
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
        renderPickList(listEl, customFormModels, customFormSelected, 'No models loaded yet — click Fetch models', {
            provider: editingCustomId,
            onChange: () => reloadCustomFormModels(),
        });
        updateTickAll(tick, listEl);
    }
    async function reloadCustomFormModels() {
        if (!editingCustomId) return;
        try {
            const d = await (await fetch('/api/models?provider=' + encodeURIComponent(editingCustomId))).json();
            customFormModels = Array.isArray(d.models) ? d.models : [];
            customFormSelected = Array.isArray(d.selected) ? d.selected : customFormSelected;
            renderCustomFormModels();
        } catch (e) { /* ignore */ }
    }
    const customCustomModelAddBtn = getEl('customCustomModelAddBtn');
    if (customCustomModelAddBtn) customCustomModelAddBtn.addEventListener('click', async () => {
        if (!editingCustomId) {
            updateCustomModelsNote('Save this Other API first, then add custom models to it', true);
            return;
        }
        const idInput = getEl('customCustomModelId');
        const nameInput = getEl('customCustomModelName');
        const mid = (idInput && idInput.value || '').trim();
        const nm = (nameInput && nameInput.value || '').trim();
        if (!mid) { updateCustomModelsNote('Enter a model ID to add', true); return; }
        try {
            const res = await fetch('/api/models/custom/save', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ provider: editingCustomId, id: mid, display_name: nm || mid }),
            });
            const d = await res.json();
            if (!res.ok || d.error) { updateCustomModelsNote(d.error || 'Failed to add model', true); return; }
            if (idInput) idInput.value = '';
            if (nameInput) nameInput.value = '';
            await reloadCustomFormModels();
            updateCustomModelsNote('Custom model added: ' + mid);
        } catch (e) { updateCustomModelsNote('Failed to add model', true); }
    });
    if (customApiName) customApiName.addEventListener('input', updateCustomModelsProviderName);""")

# 13) footer save FetchModelsWindow call keeps false + loadModelsOverview removal
rep("openFetchModelsWindow(firstLlm, knownP ? knownP.name : firstLlm);",
    "openFetchModelsWindow(firstLlm, knownP ? knownP.name : firstLlm, false);")

# 14) loadSettingsExtras remove overview
rep("""    function loadSettingsExtras() {
        loadModelsOverview(false);
        const navActive = document.querySelector('.settings-nav-item.active');
        activateSettingsPane(navActive ? navActive.dataset.pane : 'ai-agents');
    }""",
"""    function loadSettingsExtras() {
        refreshProviderModelPills();
        const navActive = document.querySelector('.settings-nav-item.active');
        activateSettingsPane(navActive ? navActive.dataset.pane : 'ai-agents');
    }""")

# 15) add refreshProviderModelPills near settings helpers (after shortErr definition)
rep("""    // Raw API errors are long JSON; keep the status line readable.
    const shortErr = (t) => String(t || '').replace(/\\s+/g, ' ').trim().slice(0, 90);""",
"""    // Raw API errors are long JSON; keep the status line readable.
    const shortErr = (t) => String(t || '').replace(/\\s+/g, ' ').trim().slice(0, 90);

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
    }""")

# 16) custom form save handler after success keeps pills refreshed via afterCustomProviderChange; fine
# 17) remove remaining loadModelsOverview references (if any)
remaining = text.count("loadModelsOverview")
if remaining:
    print("WARN remaining loadModelsOverview:", remaining)
    text = text.replace("        loadModelsOverview(false);\n", "")
    text = text.replace("            loadModelsOverview(false);\n", "")
    text = text.replace("        loadModelsOverview(false);\n", "")

io.open(PATH, "w", encoding="utf-8", newline="\n").write(text)
print("script.js patched, remaining loadModelsOverview:", text.count("loadModelsOverview"), "renderModelOverview:", text.count("renderModelOverview"))
