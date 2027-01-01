// The page: what index.html's <body> held until 2026-10-22, as React, drawn
// into #root at the bottom of this file. index.html keeps the stylesheet
// links and the classic scripts and runs the build of this file (index.js)
// first thing in <body>, synchronously, so those scripts find every id and
// class in place as before and keep driving them (they build the chat list,
// the tool chain and so on inside, and toggle classes here). Nothing here
// re-renders, so React leaves what they change alone.
//
// Left out on purpose: the two <template>s of the old CLI pills
// (#cliPillTemplate, #cliMinionPillTemplate). Only script.js's old CLI block
// cloned them, which cli_stage.js replaced, and it checks for them first.
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { IntroAnimation } from './intro_animation.tsx';
import { BigCenterContainer } from './container/big_center_container/big_center_container.tsx';
import { UserContainer } from './container/user/user.tsx';
import { AskContainer } from './container/ask/ask.tsx';
import { ScreenContainer, LiveButton } from './container/screen/screen.tsx';
import { AgentContainer } from './container/agent/agent.tsx';
import { ChatInput, PairWave } from './chat_input/chat_input.tsx';
import { LeftBar } from './left_bar/left_bar.tsx';

// The SVG filters the liquid-glass layers use (filter: url(#...), css/style.css).
function GlassFilters() {
    return (
        <>
            <svg style={{ display: 'none' }}>
                <filter id="glass-distortion" x="-50%" y="-50%" width="200%" height="200%" filterUnits="objectBoundingBox">
                    <feTurbulence type="fractalNoise" baseFrequency="0.015 0.015" numOctaves="2" seed="5" result="turbulence" />
                    <feComponentTransfer in="turbulence" result="mapped">
                        <feFuncR type="gamma" amplitude="1" exponent="8" offset="0.5" />
                        <feFuncG type="gamma" amplitude="0.5" exponent="1" offset="0" />
                        <feFuncB type="gamma" amplitude="0.5" exponent="1" offset="0.5" />
                    </feComponentTransfer>
                    <feGaussianBlur in="turbulence" stdDeviation="4" result="softMap" />
                    <feSpecularLighting in="softMap" surfaceScale="8" specularConstant="1.2" specularExponent="120" lightingColor="white" result="specLight">
                        <fePointLight x="-150" y="-150" z="400" />
                    </feSpecularLighting>
                    <feComposite in="specLight" operator="arithmetic" k1="0" k2="1" k3="1.2" k4="0" result="litImage" />
                    <feDisplacementMap in="SourceGraphic" in2="softMap" scale="200" xChannelSelector="R" yChannelSelector="G" />
                </filter>
            </svg>

            <svg style={{ display: 'none' }}>
                <filter id="liquid-glass-button" x="-50%" y="-50%" width="200%" height="200%" filterUnits="objectBoundingBox">
                    <feTurbulence type="fractalNoise" baseFrequency="0.03 0.05" numOctaves="4" seed="3" result="turbulence" />
                    <feComponentTransfer in="turbulence" result="mapped">
                        <feFuncR type="gamma" amplitude="1" exponent="4" offset="0.4" />
                        <feFuncG type="gamma" amplitude="1" exponent="4" offset="0.4" />
                    </feComponentTransfer>
                    <feGaussianBlur in="mapped" stdDeviation="2.5" result="softMap" />
                    <feDisplacementMap in="SourceGraphic" in2="softMap" scale="25" xChannelSelector="R" yChannelSelector="G" />
                </filter>
            </svg>
        </>
    );
}

function ChevronDown({ className }: { className: string }) {
    return (
        <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"></polyline></svg>
    );
}

function PencilIcon({ className }: { className: string }) {
    return (
        <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9"></path><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"></path></svg>
    );
}

function TrashIcon() {
    return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="3 6 5 6 21 6"></polyline>
            <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
        </svg>
    );
}

// The fixed LLM providers' API key rows (everything else goes through "Other API"):
// provider id, the page to get a key, its name, the input's hint.
const PROVIDERS: [string, string, string, string][] = [
    ['openai', 'https://platform.openai.com/api-keys', 'OpenAI', 'sk-...'],
    ['anthropic', 'https://console.anthropic.com/settings/keys', 'Anthropic', 'sk-ant-...'],
    ['google', 'https://aistudio.google.com/apikey', 'Gemini', 'AIza...'],
    ['groq', 'https://console.groq.com/keys', 'Groq', 'gsk_...'],
    ['nvidia', 'https://build.nvidia.com/', 'NVIDIA', 'nvapi-...'],
];

// One API key row. script.js saves, seals and deletes its key by data-provider.
function KeyRow({ id, url, name, hint }: { id: string; url: string; name: string; hint: string }) {
    return (
        <div className="settings-provider-row" data-provider={id}>
            <a className="settings-provider-name" href={url} target="_blank">{name}</a>
            <input type="password" className="settings-provider-input" placeholder={hint} autoComplete="off" />
            <span className="settings-model-pill" data-model-pill={id} style={{ display: 'none' }}></span>
            <button className="settings-fetch-models-btn" type="button" title="Fetch this API's models and tick the ones to use" style={{ display: 'none' }}>Models</button>
            <button className="settings-delete-btn" title="Remove API key" style={{ display: 'none' }}>
                <TrashIcon />
            </button>
        </div>
    );
}

// Custom ("Other API") provider form — the fields of the reference form, with
// NO Image input option: custom APIs are text-only. script.js opens, saves
// and deletes through /api/custom-providers.
function OtherApiForm() {
    return (
        <div className="custom-api-overlay" id="customApiOverlay">
            <div className="custom-api-panel" role="dialog" aria-modal="true" aria-label="Other API">
                <div className="custom-api-header">
                    <span className="custom-api-title" id="customApiFormTitle">Other API</span>
                    <button type="button" className="fetch-models-close" id="customApiCloseBtn" title="Close" aria-label="Close">✕</button>
                </div>
                <div className="custom-api-grid">
                    <div className="custom-api-field">
                        <label className="custom-api-label" htmlFor="customApiName">Name</label>
                        <input className="custom-api-input" id="customApiName" type="text" placeholder="My API" autoComplete="off" spellCheck={false} />
                    </div>
                    <div className="custom-api-field">
                        <label className="custom-api-label">Protocol</label>
                        <div className="model-dropdown custom-select" id="customProtocolDropdown">
                            <button className="model-dropdown-trigger" type="button">
                                <span className="model-dropdown-value">anthropic</span>
                                <svg className="model-dropdown-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="6 9 12 15 18 9"></polyline></svg>
                            </button>
                            <div className="model-dropdown-menu"></div>
                        </div>
                    </div>
                    <div className="custom-api-field">
                        <label className="custom-api-label" htmlFor="customApiBaseUrl">Base URL</label>
                        <input className="custom-api-input" id="customApiBaseUrl" type="text" placeholder="https://api.example.com" autoComplete="off" spellCheck={false} />
                    </div>
                    <div className="custom-api-field">
                        <label className="custom-api-label" htmlFor="customApiKey">API Key</label>
                        <input className="custom-api-input" id="customApiKey" type="password" placeholder="sk-..." autoComplete="off" />
                    </div>
                    <div className="custom-api-field">
                        <label className="custom-api-label" htmlFor="customApiContext">Context window (tokens)</label>
                        <input className="custom-api-input" id="customApiContext" type="number" min={1} placeholder="200000 (default)" />
                    </div>
                    <div className="custom-api-field">
                        <label className="custom-api-label" htmlFor="customApiMaxOutput">Max output (tokens)</label>
                        <input className="custom-api-input" id="customApiMaxOutput" type="number" min={1} placeholder="32768 (default)" />
                    </div>
                    <div className="custom-api-field">
                        <label className="custom-api-label">Thinking effort</label>
                        <div className="model-dropdown custom-select" id="customEffortDropdown">
                            <button className="model-dropdown-trigger" type="button">
                                <span className="model-dropdown-value">Default (low)</span>
                                <svg className="model-dropdown-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="6 9 12 15 18 9"></polyline></svg>
                            </button>
                            <div className="model-dropdown-menu"></div>
                        </div>
                    </div>
                </div>
                <div className="custom-api-models">
                    <div className="custom-api-models-head">
                        <span className="custom-api-label">Models<span className="fetch-models-provider" id="customApiModelsProviderName"></span></span>
                        <button type="button" className="settings-action-btn" id="customApiFetchModelsBtn">Fetch models</button>
                    </div>
                    <div className="model-pick-toolbar">
                        <button type="button" className="model-tick-all" id="customModelSelectAll" role="checkbox" aria-checked="true" title="Select all / unselect all">✓</button>
                        <span className="model-pick-status" id="customApiModelsNote">Fetch models from the API's /models list, then tick the ones to use.</span>
                    </div>
                    <div className="model-pick-list" id="customApiModelList"></div>
                </div>
                <div className="custom-api-note">If the API has no /models list, Name is used as the model id. Only ticked models show on the main page.</div>
                <div className="custom-api-error" id="customApiError"></div>
                <div className="custom-api-actions">
                    <button type="button" className="custom-api-cancel" id="customApiCancelBtn">Cancel</button>
                    <button type="button" className="custom-api-save" id="customApiSaveBtn">Save</button>
                </div>
            </div>
        </div>
    );
}

// Fetch models window: opened from an API-key row's "Fetch models" button (or
// after saving a new key). Lists the provider's live /models result, tick-all on
// top, Save selection, and a ✕ close button at the top-right corner (script.js).
function FetchModelsWindow() {
    return (
        <div className="custom-api-overlay fetch-models-overlay" id="fetchModelsOverlay">
            <div className="custom-api-panel fetch-models-panel" role="dialog" aria-modal="true" aria-label="Models for this provider">
                <div className="custom-api-header fetch-models-header">
                    <span className="custom-api-title">Models for<span className="fetch-models-provider" id="fetchModelsProviderName"></span></span>
                    <span className="model-scope-pill" id="fetchModelsScope"></span>
                    <button type="button" className="fetch-models-close" id="fetchModelsCloseBtn" title="Close" aria-label="Close">✕</button>
                </div>
                <div className="model-pick-toolbar">
                    <button type="button" className="model-tick-all" id="fetchModelsTickAll" role="checkbox" aria-checked="false" title="Select all / unselect all">✓</button>
                    <span className="model-pick-status" id="fetchModelsStatus">Fetching models…</span>
                </div>
                <div className="model-search-row">
                    <input className="model-search-input" id="fetchModelsSearch" type="text" placeholder="Search models by name…" autoComplete="off" spellCheck={false} aria-label="Search models" />
                    <button type="button" className="model-search-clear" id="fetchModelsSearchClear" title="Clear search" aria-label="Clear search" style={{ display: 'none' }}>✕</button>
                    <span className="model-search-count" id="fetchModelsSearchCount"></span>
                </div>
                <div className="model-pick-list fetch-models-list" id="fetchModelsList"></div>
                <div className="fetch-models-actions">
                    <button type="button" className="settings-action-btn primary" id="fetchModelsSaveBtn">Save selection</button>
                    <span className="model-pick-hint">Only ticked models show on the main page.</span>
                </div>
            </div>
        </div>
    );
}

// Settings Panel Overlay (script.js, device_connect.js and left_bar.js drive it).
function SettingsOverlay() {
    return (
        <div className="settings-overlay" id="settingsOverlay">
            <div className="settings-panel">
                <div className="settings-header">
                    <span className="settings-title">Settings</span>
                </div>

                <div className="settings-layout">
                    {/* New sectioned layout: one pane at a time (script.js switches them) */}
                    <nav className="settings-nav" aria-label="Settings sections">
                        <button type="button" className="settings-nav-item active" data-pane="ai-agents">AI Agents</button>
                        <button type="button" className="settings-nav-item" data-pane="browser">Browser</button>
                        <button type="button" className="settings-nav-item" data-pane="telegram">Telegram Connection</button>
                        <button type="button" className="settings-nav-item" data-pane="soul">Soul Management</button>
                        <button type="button" className="settings-nav-item" data-pane="skills">Skills Management</button>
                        <button type="button" className="settings-nav-item" data-pane="remote">Remote Control</button>
                        <button type="button" className="settings-nav-item" data-pane="mcp">MCP Server</button>
                        <button type="button" className="settings-nav-item" data-pane="rag">RAG Memory <span className="settings-nav-tag">Future</span></button>
                        <button type="button" className="settings-nav-item" data-pane="device">Connect Device</button>
                        <button type="button" className="settings-nav-item settings-nav-danger" data-pane="reset">Reset</button>
                    </nav>
                    <div className="settings-panel-content settings-panes">

                    {/* AI Agents: auto fallback, API keys, per-provider model selection */}
                    <div className="settings-pane active" data-pane="ai-agents" id="settingsModelView">
                        <div className="auto-fallback-row">
                            <span className="auto-fallback-label">Auto API fallback</span>
                            <button type="button" className="switch-toggle" id="autoFallbackToggle" role="switch" aria-checked="true" aria-label="Auto API fallback" title="If the selected API fails, try the next configured API automatically">
                                <span className="switch-knob"></span>
                            </button>
                            <span className="auto-fallback-hint">If the selected API fails, try another configured API automatically.</span>
                        </div>

                        <div className="settings-section-heading">API Keys</div>
                        <div className="settings-provider-list" id="settingsApiKeysList">
                            {PROVIDERS.map(([id, url, name, hint]) => <KeyRow key={id} id={id} url={url} name={name} hint={hint} />)}
                            {/* Custom ("Other API") providers saved from the form (script.js) */}
                            <div className="custom-provider-list" id="customProviderList"></div>
                            <button type="button" className="custom-api-add-btn" id="customApiAddBtn">+ Add Other API</button>
                        </div>
                        <button className="settings-save-btn" id="settingsSaveBtn">Save</button>
                        <p className="settings-pane-desc settings-models-hint">Model selection lives with each provider: add an API key, then click <b>Models</b> on that provider's row (or <b>Fetch models</b> inside Other API), tick the models to use, and press <b>Save selection</b>. The chat box's model picker then shows the saved models.</p>
                    </div>

                    {/* Browser: extension status, dedicated browser profile, connect steps */}
                    <div className="settings-pane" data-pane="browser" id="settingsBrowserView">
                        <div className="browser-settings">
                            <div className="browser-settings-title">Browser</div>
                            <div className="browser-settings-sub">Connect Chrome or Edge so the agent can drive web pages. WinGent attaches to your open browser through WinGentBridge without closing or restarting it; if it cannot attach, it falls back to Microsoft Edge on WinGent's own profile.</div>
                            <div className="browser-status-card">
                                <div className="browser-status-row">
                                    <span className="browser-status-dot" id="browserStatusDot" aria-hidden="true"></span>
                                    <span className="browser-status-text" id="browserExtStatus">Checking browser extension…</span>
                                    <button type="button" className="browser-pair-btn" id="browserPairBtn">Pair again</button>
                                </div>
                                <div className="browser-local" id="browserLocalAddress">Local address: —</div>
                                <div className="browser-meta-grid">
                                    <div className="browser-meta-row"><span className="browser-meta-label">Connected browser</span><span className="browser-meta-value" id="browserEngineValue">—</span></div>
                                    <div className="browser-meta-row"><span className="browser-meta-label">Extension folder</span><span className="browser-meta-value" id="browserExtensionPath">—</span></div>
                                    <div className="browser-meta-row"><span className="browser-meta-label">Extension ID</span><span className="browser-meta-value" id="browserExtensionId">—</span></div>
                                    <div className="browser-meta-row"><span className="browser-meta-label">Extension version</span><span className="browser-meta-value" id="browserExtensionVersion">—</span></div>
                                    <div className="browser-meta-row"><span className="browser-meta-label">Extension state</span><span className="browser-meta-value" id="browserExtensionState">—</span></div>
                                </div>
                            </div>
                            <div className="browser-steps-title">First time here? Connect your browser in 3 steps</div>
                            <p className="browser-steps-desc">WinGent attaches to a browser you opened yourself through WinGentBridge, and falls back to Edge on its own profile only if it cannot attach. Install WinGentBridge once in that browser:</p>
                            <ol className="browser-steps-list">
                                <li><b>Install the extension.</b> <button type="button" className="settings-action-btn mini" id="browserOpenFolderBtn">Open extension folder</button> Open <code>edge://extensions</code> in Edge (or <code>chrome://extensions</code> in Chrome), turn on Developer mode, click “Load unpacked” and pick the folder that just opened.</li>
                                <li><b>Connect to WinGent.</b> Keep WinGent open and make sure WinGentBridge is enabled in that browser. It reads the app's local address from <code>config.json</code> automatically. If the status above still says Waiting, click “Pair again”.</li>
                                <li><b>Grant access to a page.</b> Open the target page in that browser. When a browser task runs, WinGent attaches through WinGentBridge without closing or restarting your Chrome.</li>
                            </ol>
                            <p className="browser-steps-note">To stop, click “Take back” in the WinGent extension, or “Cancel” in the banner at the top of the browser window.</p>
                        </div>
                    </div>

                    {/* Telegram Connection */}
                    <div className="settings-pane" data-pane="telegram" id="settingsRemoteView">
                        <div className="settings-section-heading">Telegram Connection</div>
                        <p className="settings-pane-desc">Control WinGent from your Telegram chat. Connect the helper bot and send tasks from your phone.</p>

                        {/* Not connected state */}
                        <div className="remote-setup" id="remoteSetup">
                            <div className="remote-row">
                                <span className="remote-row-label remote-telegram-logo" aria-label="Telegram">
                                    <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor"><path d="M21.5 4.5L2.5 12l5.5 2 2 6 3-3.5 5.5 4 3-16zM10 14l8.5-7L11 14.5l-1 4.5L10 14z" /></svg>
                                </span>
                                <span className="remote-row-actions">
                                    <button className="remote-connect-btn" id="remoteToggleBtn" type="button">Connect</button>
                                </span>
                            </div>
                            <div className="remote-instruction" id="remoteInstructions" style={{ display: 'none' }}>Please follow the on-screen instructions in the helper banner (top-right of your screen).</div>
                            <div className="remote-status-card" id="remoteStatusCard">
                                <div className="browser-status-row">
                                    <span className="browser-status-dot" id="remoteStatusDot" aria-hidden="true"></span>
                                    <span className="browser-status-text" id="remoteStatusText">Not connected</span>
                                    <button className="settings-action-btn" id="remoteReconnectBtn" type="button" disabled>Reconnect</button>
                                </div>
                                <div className="browser-meta-grid">
                                    <div className="browser-meta-row"><span className="browser-meta-label">Bot</span><span className="browser-meta-value" id="remoteBotUsername">—</span></div>
                                    <div className="browser-meta-row"><span className="browser-meta-label">Connection</span><span className="browser-meta-value" id="remoteHealthState">—</span></div>
                                    <div className="browser-meta-row"><span className="browser-meta-label">Pairing</span><span className="browser-meta-value" id="remotePairedState">—</span></div>
                                    <div className="browser-meta-row"><span className="browser-meta-label">Last error</span><span className="browser-meta-value" id="remoteLastError">—</span></div>
                                </div>
                            </div>
                            <div className="remote-commands" id="remoteCommands">
                                <div className="remote-commands-title">Chat commands</div>
                                <div className="remote-commands-list">/help · /info · /models · /model · /provider · /status · /stop · /new · /reset · /video · /last · /remote</div>
                            </div>
                        </div>
                    </div>

                    {/* Soul Management: persona / system prompt CRUD (script.js) */}
                    <div className="settings-pane" data-pane="soul" id="settingsSoulView">
                        <div className="soul-card soul-card-soul">
                            <div className="soul-card-head">
                                <span className="soul-card-icon" aria-hidden="true">🧠</span>
                                <div className="soul-card-titles">
                                    <div className="soul-card-title">Soul Management</div>
                                    <div className="soul-card-sub">Who the agent is — persona, tone and full system prompt. One soul is active at a time.</div>
                                </div>
                            </div>
                            <p className="settings-pane-desc">A soul is the persona and instructions for the agent. The Default Soul is the shipped prompt: edit it, restore it, or add your own and pick which one stays active. Souls live in <code>WinGent_data/souls/</code>.</p>
                            <div className="soul-layout">
                                <div className="soul-list" id="soulList"></div>
                                <div className="soul-editor-box">
                                    <div className="soul-editor-head">
                                        <span className="soul-editor-title" id="soulEditorTitle">Edit soul</span>
                                        <button type="button" className="settings-action-btn" id="soulAddBtn">+ New Soul</button>
                                    </div>
                                    <input className="settings-text-input" id="soulName" type="text" placeholder="Soul name (e.g. Hinglish Tutor)" autoComplete="off" spellCheck={false} />
                                    <textarea className="settings-textarea" id="soulContent" placeholder="Write the soul / persona instructions…" spellCheck={false}></textarea>
                                    <div className="soul-editor-actions">
                                        <button type="button" className="settings-action-btn primary" id="soulSaveBtn">Save Soul</button>
                                        <button type="button" className="settings-action-btn" id="soulResetBtn">Cancel</button>
                                        <span className="settings-inline-status" id="soulStatus"></span>
                                    </div>
                                </div>
                            </div>
                        </div>
                    </div>

                    {/* Skills Management: app / site guide CRUD (script.js) */}
                    <div className="settings-pane" data-pane="skills" id="settingsSkillsView">
                        <div className="soul-card soul-card-skills">
                            <div className="soul-card-head">
                                <span className="soul-card-icon" aria-hidden="true">🧩</span>
                                <div className="soul-card-titles">
                                    <div className="soul-card-title">Skills Management</div>
                                    <div className="soul-card-sub">What the agent knows how to do — short how-to guides for apps and sites. Many skills can exist together.</div>
                                </div>
                            </div>
                            <p className="settings-pane-desc">Skills are app / site guides the agent loads when a task needs them. Add, edit or remove skills; shipped defaults can be edited or removed too and restored later. Skills live in <code>WinGent_data/skills/</code>.</p>
                            <div className="soul-layout">
                                <div className="soul-list" id="mgrSkillsList"></div>
                                <div className="soul-editor-box">
                                    <div className="soul-editor-head">
                                        <span className="soul-editor-title" id="skillEditorTitle">Add skill</span>
                                        <button type="button" className="settings-action-btn" id="skillAddBtn">+ New Skill</button>
                                    </div>
                                    <input className="settings-text-input" id="skillName" type="text" placeholder="Skill name (e.g. notepad.md)" autoComplete="off" spellCheck={false} />
                                    <input className="settings-text-input" id="skillTarget" type="text" placeholder="Link or application name (e.g. notepad or github.com) — for new skills" autoComplete="off" spellCheck={false} />
                                    <textarea className="settings-textarea" id="skillContent" placeholder="Skill instructions…" spellCheck={false}></textarea>
                                    <div className="soul-editor-actions">
                                        <button type="button" className="settings-action-btn primary" id="skillSaveBtn">Save Skill</button>
                                        <button type="button" className="settings-action-btn" id="skillResetBtn">Cancel</button>
                                        <span className="settings-inline-status" id="skillStatus"></span>
                                    </div>
                                </div>
                            </div>
                        </div>
                    </div>

                    {/* Remote Control: Tailscale + Direct LAN/HTTPS host, QR pairing, trusted devices, WebRTC viewer */}
                    <div className="settings-pane" data-pane="remote" id="settingsRemoteControlView">
                        <div className="settings-section-heading">Remote Control</div>
                        <p className="settings-pane-desc">Drive this Windows PC from a browser on your Tailnet or local network. Streaming uses WebRTC with input, clipboard, file transfer, audio and multi-display support.</p>

                        <div className="remote-inline-actions" style={{ marginBottom: '10px' }}>
                            <button type="button" className="settings-action-btn mini" id="remoteOpenViewerBtn">Open Remote Viewer</button>
                            <button type="button" className="settings-action-btn mini" id="remoteRefreshStatusBtn">Refresh</button>
                        </div>

                        <div className="remote-card">
                            <div className="remote-card-head">
                                <span className="remote-card-title">Tailscale</span>
                                <button type="button" className="switch-toggle" id="remoteTailscaleToggle" role="switch" aria-checked="false" aria-label="Tailscale serve"><span className="switch-knob"></span></button>
                            </div>
                            <div className="remote-status-line" id="remoteTailscaleStatus">Checking Tailscale…</div>
                            <div className="remote-status-line remote-muted" id="remoteTailscaleUrl"></div>
                            <div className="remote-peer-list" id="remotePeerList"></div>
                        </div>

                        <div className="remote-card">
                            <div className="remote-card-head">
                                <span className="remote-card-title">Direct Network (LAN / HTTPS)</span>
                                <button type="button" className="switch-toggle" id="remoteDirectToggle" role="switch" aria-checked="false" aria-label="Direct network listener"><span className="switch-knob"></span></button>
                            </div>
                            <div className="remote-status-line" id="remoteDirectStatus">Checking…</div>
                            <div className="remote-direct-grid">
                                <div className="custom-api-field">
                                    <label className="custom-api-label" htmlFor="remoteDirectPort">Port</label>
                                    <input className="custom-api-input" id="remoteDirectPort" type="number" min={1024} max={65535} defaultValue={7444} />
                                </div>
                                <div className="custom-api-field">
                                    <label className="custom-api-label" htmlFor="remotePasscode">Access code</label>
                                    <div className="remote-inline-actions">
                                        <input className="custom-api-input" id="remotePasscode" type="text" readOnly />
                                        <button type="button" className="settings-action-btn mini" id="remoteRotateCodeBtn">Rotate</button>
                                    </div>
                                </div>
                            </div>
                            <div className="remote-inline-actions">
                                <button type="button" className="settings-action-btn mini" id="remoteDirectSaveBtn">Save port</button>
                                <button type="button" className="settings-action-btn mini" id="remoteCopyUrlBtn">Copy share URL</button>
                                <button type="button" className="settings-action-btn mini" id="remoteFirewallBtn">Sync firewall</button>
                            </div>
                            <div className="remote-qr-wrap">
                                <img id="remoteQrImage" className="remote-qr-image" alt="Remote access QR code" />
                                <div className="remote-qr-info">
                                    <div className="remote-status-line" id="remoteShareUrl"></div>
                                    <div className="remote-status-line remote-muted" id="remoteMdnsStatus"></div>
                                    <div className="remote-status-line remote-muted" id="remoteHostKey"></div>
                                </div>
                            </div>
                            <div className="settings-section-heading">Trusted devices</div>
                            <div className="remote-trusted-list" id="remoteTrustedList"></div>
                        </div>

                        <div className="remote-card">
                            <div className="remote-card-head">
                                <span className="remote-card-title">System services</span>
                                <div className="remote-inline-actions">
                                    <button type="button" className="settings-action-btn mini" id="serviceTailscaleOnBtn">Turn Tailscale on</button>
                                    <button type="button" className="settings-action-btn mini" id="serviceRefreshBtn">Refresh</button>
                                </div>
                            </div>
                            <div className="remote-status-line" id="serviceStatusLine">Inspecting Windows services…</div>
                            <div className="remote-inline-actions">
                                <input className="custom-api-input" id="serviceSearchInput" type="text" placeholder="Search services (name or display name)…" />
                                <button type="button" className="settings-action-btn mini" id="serviceSearchBtn">Find</button>
                            </div>
                            <div className="remote-inline-actions">
                                <select className="custom-api-input" id="serviceSelect" aria-label="Windows service"></select>
                                <button type="button" className="settings-action-btn mini" id="serviceStartBtn">Start service</button>
                            </div>
                            <div className="remote-status-line remote-muted">Commands: <code>tailscale status</code> to inspect, <code>tailscale up</code> to turn Tailscale back on.</div>
                        </div>

                        <div className="remote-card">
                            <div className="remote-card-head"><span className="remote-card-title">Active sessions</span></div>
                            <div className="remote-session-list" id="remoteSessionList"></div>
                            <div className="settings-inline-status" id="remoteSettingsStatus"></div>
                        </div>
                    </div>

                    {/* MCP Server: toggle, HTTP port, Bearer token, safety switches, client JSON */}
                    <div className="settings-pane" data-pane="mcp" id="settingsMcpView">
                        <div className="settings-section-heading">MCP Server</div>
                        <p className="settings-pane-desc">Let any MCP client (Claude Desktop, Cursor, Antigravity, VS Code, scripts) control WinGent. Toggle it from the sidebar or here. The HTTP endpoint listens on loopback with a Bearer token; the stdio command runs <code>python wingent.py --mcp</code>.</p>
                        <div className="auto-fallback-row">
                            <span className="auto-fallback-label">Enable MCP Server</span>
                            <button type="button" className="switch-toggle" id="mcpEnabledToggle" role="switch" aria-checked="false" aria-label="Enable MCP Server"><span className="switch-knob"></span></button>
                            <span className="auto-fallback-hint" id="mcpRunStatus">Checking status…</span>
                        </div>
                        <div className="mcp-config-grid">
                            <div className="custom-api-field">
                                <label className="custom-api-label" htmlFor="mcpPortInput">HTTP port (127.0.0.1)</label>
                                <input className="custom-api-input" id="mcpPortInput" type="number" min={1024} max={65535} defaultValue={27322} />
                            </div>
                            <div className="custom-api-field">
                                <label className="custom-api-label" htmlFor="mcpTokenOutput">Bearer token</label>
                                <div className="mcp-token-row">
                                    <input className="custom-api-input" id="mcpTokenOutput" type="text" readOnly />
                                    <button type="button" className="settings-action-btn mini" id="mcpTokenRevealBtn">Reveal</button>
                                    <button type="button" className="settings-action-btn mini" id="mcpTokenCopyBtn">Copy</button>
                                    <button type="button" className="settings-action-btn mini" id="mcpTokenRotateBtn">Rotate</button>
                                </div>
                            </div>
                        </div>
                        <div className="auto-fallback-row">
                            <span className="auto-fallback-label">Allow full desktop control via MCP</span>
                            <button type="button" className="switch-toggle" id="mcpAllowFullToggle" role="switch" aria-checked="false" aria-label="Allow full desktop control via MCP"><span className="switch-knob"></span></button>
                            <span className="auto-fallback-hint">Off by default: MCP may act on the Agent screen only unless this is on.</span>
                        </div>
                        <div className="auto-fallback-row">
                            <span className="auto-fallback-label">Allow shell execution</span>
                            <button type="button" className="switch-toggle" id="mcpAllowShellToggle" role="switch" aria-checked="true" aria-label="Allow shell execution"><span className="switch-knob"></span></button>
                        </div>
                        <div className="mcp-actions-row">
                            <button type="button" className="settings-action-btn primary" id="mcpSaveConfigBtn">Save MCP settings</button>
                            <button type="button" className="settings-action-btn" id="mcpCopyClientJsonBtn">Copy client JSON</button>
                            <span className="settings-inline-status" id="mcpSettingsStatus"></span>
                        </div>
                        <div className="settings-section-heading">Client configuration</div>
                        <pre className="mcp-snippet" id="mcpClientSnippet"></pre>
                        <div className="settings-section-heading">Tools</div>
                        <div className="mcp-tools-list" id="mcpToolsList"></div>
                    </div>

                    {/* RAG Memory (future plan; settings only for now) */}
                    <div className="settings-pane" data-pane="rag" id="settingsRagView">
                        <div className="settings-section-heading">RAG Memory <span className="future-badge">Future plan</span></div>
                        <p className="settings-pane-desc">RAG keeps the agent's memory static: notes and documents are split into chunks and the matching chunks are added when needed. The pipeline comes later — these settings are saved now.</p>
                        <div className="auto-fallback-row">
                            <span className="auto-fallback-label">Enable RAG memory</span>
                            <button type="button" className="switch-toggle" id="ragEnabledToggle" role="switch" aria-checked="false" aria-label="Enable RAG memory"><span className="switch-knob"></span></button>
                        </div>
                        <div className="auto-fallback-row">
                            <span className="auto-fallback-label">Keep memory static (indexed chunks)</span>
                            <button type="button" className="switch-toggle" id="ragStaticToggle" role="switch" aria-checked="true" aria-label="Keep memory static"><span className="switch-knob"></span></button>
                        </div>
                        <div className="rag-fields">
                            <div className="custom-api-field">
                                <label className="custom-api-label" htmlFor="ragChunkSize">Chunk size (tokens)</label>
                                <input className="custom-api-input" id="ragChunkSize" type="number" min={100} max={8000} defaultValue={800} />
                            </div>
                            <div className="custom-api-field">
                                <label className="custom-api-label" htmlFor="ragChunkOverlap">Chunk overlap (tokens)</label>
                                <input className="custom-api-input" id="ragChunkOverlap" type="number" min={0} max={2000} defaultValue={100} />
                            </div>
                        </div>
                        <div className="model-pick-actions">
                            <button type="button" className="settings-action-btn primary" id="ragSaveBtn">Save RAG settings</button>
                            <span className="settings-inline-status" id="ragStatus"></span>
                        </div>
                    </div>

                    {/* Connect Device: phone automation, iPhone (iOS/WDA) and Android
                        (adb + the phone helper). Wired by device_connect.js. */}
                    <div className="settings-pane" data-pane="device" id="settingsDeviceView">
                        <div className="settings-section-heading">Connect Device</div>
                        <div className="device-list">

                            {/* iPhone */}
                            <div className="device-option" id="deviceOptioniOS" role="button" tabIndex={0} aria-expanded="false" aria-label="Connect iPhone">
                                <span className="device-name">iPhone</span>
                                <span className="device-chevron" aria-hidden="true">
                                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="9 6 15 12 9 18"></polyline></svg>
                                </span>
                            </div>

                            {/* iPhone expandable panel: a clean pairing flow in the app's own
                                theme. It drives setup.py's backend (sign / build / install /
                                trust / add-account) but shows only a simple status + one
                                action. Wired by device_connect.js. */}
                            <div className="device-panel" id="devicePaneliOS" hidden>
                                <div className="dc-flow">
                                    {/* Apple Account dropdown (auto-selected; always offers ＋ Add) */}
                                    <div className="dc-field">
                                        <label className="dc-label">Apple Account</label>
                                        <div className="dc-select" id="dcTeamSelect" role="button" tabIndex={0}>
                                            <span className="dc-select-value placeholder" id="dcTeamValue">Loading…</span>
                                            <ChevronDown className="dc-select-chevron" />
                                            <div className="dc-select-menu" id="dcTeamMenu"></div>
                                        </div>
                                    </div>
                                    {/* Device dropdown (auto-selected) */}
                                    <div className="dc-field">
                                        <label className="dc-label">Device</label>
                                        <div className="dc-select" id="dcDeviceSelect" role="button" tabIndex={0}>
                                            <span className="dc-select-value placeholder" id="dcDeviceValue">Looking…</span>
                                            <ChevronDown className="dc-select-chevron" />
                                            <div className="dc-select-menu" id="dcDeviceMenu"></div>
                                        </div>
                                    </div>
                                    {/* Bundle ID, optional: the prefix pairing signs the WinGent app
                                        with (<prefix>.WebDriverAgentRunner). Empty, pairing uses
                                        com.WinGent.<team ID>, the picked Apple team's own (shown as
                                        the placeholder); a prefix typed here is saved as
                                        IOS_BUNDLE_ID_PREFIX in the .env. Click to edit, Enter
                                        saves, Esc undoes. Wired by device_connect.js. */}
                                    <div className="dc-field">
                                        <label className="dc-label" htmlFor="dcBundleInput">Bundle ID · optional</label>
                                        <div className="dc-select dc-bundle" id="dcBundle">
                                            <input className="dc-bundle-input" id="dcBundleInput" type="text"
                                                spellCheck={false} autoComplete="off" autoCapitalize="off" />
                                            <PencilIcon className="dc-bundle-icon" />
                                        </div>
                                    </div>

                                    <div className="dc-status" id="dcStatus" data-state="loading">
                                        <span className="dc-spinner" id="dcSpinner"></span>
                                        <span className="dc-check" id="dcCheck" hidden></span>
                                        <span className="dc-status-text" id="dcStatusText">Looking for your iPhone…</span>
                                    </div>
                                    <div className="dc-steps" id="dcSteps" hidden></div>
                                    <button className="dc-action" id="dcAction" type="button" hidden></button>

                                    {/* Paired devices (paired_devices.json): a device in this list
                                        is paired: picking iOS in the chat box just activates it.
                                        × forgets the device. */}
                                    <div className="dc-paired" id="dcPaired" hidden>
                                        <div className="dc-label">Paired devices</div>
                                        <div className="dc-paired-list" id="dcPairedList"></div>
                                    </div>
                                </div>
                            </div>

                            {/* Android */}
                            <div className="device-option" id="deviceOptionAndroid" role="button" tabIndex={0} aria-expanded="false" aria-label="Connect Android phone">
                                <span className="device-name">Android</span>
                                <span className="device-chevron" aria-hidden="true">
                                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="9 6 15 12 9 18"></polyline></svg>
                                </span>
                            </div>

                            {/* Android expandable panel: the iPhone's flow for an Android
                                phone, with no account and nothing to install. Connect
                                reads the phone over USB, starts its helper and reads one
                                screen through it, then remembers it. Wired by
                                device_connect.js. */}
                            <div className="device-panel" id="devicePanelAndroid" hidden>
                                <div className="dc-flow">
                                    {/* Device dropdown (auto-selected) */}
                                    <div className="dc-field">
                                        <label className="dc-label">Device</label>
                                        <div className="dc-select" id="dcAndroidDeviceSelect" role="button" tabIndex={0}>
                                            <span className="dc-select-value placeholder" id="dcAndroidDeviceValue">Looking…</span>
                                            <ChevronDown className="dc-select-chevron" />
                                            <div className="dc-select-menu" id="dcAndroidDeviceMenu"></div>
                                        </div>
                                    </div>

                                    <div className="dc-status" id="dcAndroidStatus" data-state="loading">
                                        <span className="dc-spinner" id="dcAndroidSpinner"></span>
                                        <span className="dc-check" id="dcAndroidCheck" hidden></span>
                                        <span className="dc-status-text" id="dcAndroidStatusText">Looking for your Android phone…</span>
                                    </div>
                                    <div className="dc-steps" id="dcAndroidSteps" hidden></div>
                                    <button className="dc-action" id="dcAndroidAction" type="button" hidden></button>

                                    {/* Connected phones (android_paired/paired_devices.json): the
                                        Android pick in the chat box starts the newest one that is
                                        plugged in. × forgets the phone. */}
                                    <div className="dc-paired" id="dcAndroidPaired" hidden>
                                        <div className="dc-label">Connected devices</div>
                                        <div className="dc-paired-list" id="dcAndroidPairedList"></div>
                                    </div>
                                </div>
                            </div>

                        </div>
                    </div>

                    {/* Complete reset (destructive; asks to confirm) */}
                    <div className="settings-pane" data-pane="reset" id="settingsResetView">
                        <div className="settings-section-heading">Reset WinGent</div>
                        <p className="settings-pane-desc">This resets the complete software to its original state: all API keys are removed, all chats, custom APIs, selected models, RAG settings, soul edits and skills are deleted, and the default prompt is restored.</p>
                        <button type="button" className="reset-start-btn" id="resetStartBtn">Reset everything…</button>
                        <div className="reset-confirm" id="resetConfirmBox" hidden>
                            <p>Are you sure? This cannot be undone.</p>
                            <div className="reset-confirm-actions">
                                <button type="button" className="reset-confirm-btn" id="resetConfirmBtn">Yes, reset everything</button>
                                <button type="button" className="settings-action-btn" id="resetCancelBtn">Cancel</button>
                            </div>
                        </div>
                        <div className="settings-inline-status" id="resetStatus"></div>
                    </div>

                    </div>
                </div>
                <div className="settings-footer">
                    <button className="settings-cancel-btn" id="settingsCancelBtn" type="button">Cancel</button>
                    <button className="settings-savebar-btn" id="settingsSaveBarBtn" type="button">Save</button>
                </div>
            </div>
        </div>
    );
}

function App() {
    return (
        <>
            {/* Splash Screen Overlay */}
            <IntroAnimation />

            <GlassFilters />

            {/* Main content: the chat, inside big_center's frame. #chatScroll scrolls
                it like a chat (container/chat_scroll): the chat's earlier turns
                (#chatPast), then the live one (#liveTurn), each top to bottom: the
                user's message (right), the agent's questions if it asked any (the
                ask container), the screen (the run's video once it ends),
                then one container: tool-response chain (left half) | tracking
                progress (right half), swapped for the run's reply once it ends. The
                live turn's zones are injected by their components. */}
            {/* Transient top-center notification (driven by window.showToast) */}
            <div id="appToast" className="app-toast" role="status" aria-live="polite"></div>

            {/* Empty-state hero: centered "WinGent / Agent with million moves." over the
                main area. Shown on a fresh/new chat (default at launch + after New chat);
                hidden the moment a task is sent or a saved chat is reopened. Toggled via
                window.showWelcomeHero / window.hideWelcomeHero. */}
            <div className="welcome-hero" id="welcomeHero" aria-hidden="true">
                <div className="welcome-hero-title">Made to do...</div>
            </div>

            <div className="main-grid" id="mainGrid">
                <div className="chat-scroll" id="chatScroll">
                    <div className="chat-past" id="chatPast"></div>
                    {/* The live turn's zones, top to bottom. */}
                    <div className="chat-turn live" id="liveTurn">
                        <UserContainer />
                        <AskContainer />
                        <ScreenContainer />
                        <AgentContainer />
                        {/* Agent screen: LIVE, below the run's bot (live_view.js) */}
                        <LiveButton />
                    </div>
                </div>
                {/* Big center: the main container, the always-on frame around the zones */}
                <BigCenterContainer />
            </div>

            {/* Chat input (the bottom text box): chat_input.js wires it and fires
                'chatinput:ready' for the parts inside it. */}
            {/* Daisy chain paired: the wave's invisible layer, over the whole
                window: over the main container, under the chat box (chat_input.tsx). */}
            <PairWave />
            <div className="chat-container-wrapper" id="chatWrapper"><ChatInput /></div>

            <SettingsOverlay />
            <OtherApiForm />
            <FetchModelsWindow />

            {/* One-tap Remote pairing approval modal (polled while Remote Host is active) */}
            <div className="pairing-overlay" id="pairingApprovalOverlay" hidden>
                <div className="custom-api-panel pairing-panel" role="dialog" aria-modal="true" aria-label="Remote pairing request">
                    <div className="custom-api-header">
                        <span className="custom-api-title">Remote pairing request</span>
                    </div>
                    <div className="pairing-device" id="pairingDeviceInfo"></div>
                    <p className="settings-pane-desc">A device wants to control this PC. Allow it once, always trust it, or deny.</p>
                    <div className="custom-api-actions">
                        <button type="button" className="settings-action-btn" id="pairingDenyBtn">Deny</button>
                        <button type="button" className="settings-action-btn" id="pairingOnceBtn">Allow Once</button>
                        <button type="button" className="settings-action-btn primary" id="pairingTrustBtn">Always Trust</button>
                    </div>
                </div>
            </div>

            {/* Activity Logs panel (opened from the sidebar Logs button; wired by left_bar.js) */}
            <div className="logs-overlay" id="logsOverlay" hidden>
                <div className="logs-panel" role="dialog" aria-modal="true" aria-label="Activity Logs">
                    <div className="logs-header">
                        <span className="logs-title">Activity Logs</span>
                        <span className="logs-count" id="logsCount"></span>
                        <div className="logs-actions">
                            <button type="button" className="settings-action-btn mini" id="logsRefreshBtn">Refresh</button>
                            <button type="button" className="settings-action-btn mini" id="logsClearBtn">Clear</button>
                            <button type="button" className="settings-action-btn mini" id="logsCloseBtn" aria-label="Close logs">✕</button>
                        </div>
                    </div>
                    <div className="logs-sub">Every task, tool call and action with local time, in order.</div>
                    <div className="logs-list" id="logsList"><div className="logs-empty">No activity logged yet.</div></div>
                </div>
            </div>

            {/* WinGent helper info popup (shown when Telegram Connect is clicked) */}
            <div className="telegram-prompt-overlay" id="telegramPromptOverlay">
                <div className="telegram-prompt-popup">
                    <div className="liquidGlass-effect-btn"></div>
                    <div className="liquidGlass-tint-btn"></div>
                    <div className="liquidGlass-shine-btn"></div>
                    <div className="telegram-prompt-content">
                        <div className="telegram-prompt-title">WinGent helper</div>
                        <div className="telegram-prompt-countdown" id="telegramPromptCountdown">3</div>
                        <div className="telegram-prompt-caption">Starting your helper… it will appear in the <strong>top-right</strong> corner.</div>
                        <div className="telegram-prompt-message">The helper will walk you through Telegram setup. Please click <strong>Next</strong> on the banner in the <strong>top-right</strong> corner of your screen to continue.</div>
                        <button className="telegram-prompt-ok" id="telegramPromptOk" type="button">Got it</button>
                    </div>
                </div>
            </div>

            {/* GCP Vertex AI Popup */}
            <div className="vertex-overlay" id="vertexOverlay">
                <div className="vertex-popup">
                    <div className="liquidGlass-effect-btn"></div>
                    <div className="liquidGlass-tint-btn"></div>
                    <div className="liquidGlass-shine-btn"></div>
                    <div className="vertex-popup-content">
                        <span className="vertex-popup-title">GCP Vertex AI</span>
                        <div className="vertex-field">
                            <label className="vertex-label">Project ID</label>
                            <input type="text" className="vertex-input" id="vertexProjectId" placeholder="my-gcp-project" autoComplete="off" />
                        </div>
                        <div className="vertex-field">
                            <label className="vertex-label">Location</label>
                            <input type="text" className="vertex-input vertex-location-input" id="vertexLocation" defaultValue="global" autoComplete="off" />
                        </div>
                        <button className="vertex-done-btn" id="vertexDoneBtn">Done</button>
                    </div>
                </div>
            </div>

            {/* The left bar and its collapse toggle, last like the old loader appended them. */}
            <LeftBar />
        </>
    );
}

// Drawn right here, synchronously, so index.html's classic scripts below
// index.js find the page in place.
const host = document.getElementById('root');
if (host) {
    flushSync(() => {
        createRoot(host).render(<App />);
    });
}
