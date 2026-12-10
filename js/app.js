/**
 * Local Image & Text Studio - Core Application Kernel
 * Manages modular architecture, tool registration, tabs, notifications and modals.
 */

class AppKernel {
    constructor() {
        this.modules = new Map();
        this.activeModuleId = null;
        this._initialized = false;
    }

    /**
     * Register a new module in the application
     * @param {Object} moduleConfig
     * @param {string} moduleConfig.id Unique identifier (e.g. 'trimmer', 'library')
     * @param {string} moduleConfig.name Display name
     * @param {string} [moduleConfig.icon] Icon or emoji
     * @param {string} [moduleConfig.badge] Optional badge text
     * @param {Function} moduleConfig.init Called when module is mounted: init(containerElement, app)
     * @param {Function} [moduleConfig.destroy] Called when module is unmounted
     */
    registerModule(moduleConfig) {
        if (!moduleConfig || !moduleConfig.id) {
            console.error("Module registration failed: missing ID", moduleConfig);
            return;
        }

        if (this.modules.has(moduleConfig.id)) {
            console.warn(`Module '${moduleConfig.id}' is already registered. Overwriting.`);
        }

        this.modules.set(moduleConfig.id, {
            ...moduleConfig,
            initialized: false,
            container: null
        });

        // If app is already initialized, immediately render navigation and ensure active tab exists
        if (this._initialized) {
            this.renderNavigation();
            if (!this.activeModuleId) {
                const hash = window.location.hash.replace("#", "");
                const target = (hash && this.modules.has(hash)) ? hash : moduleConfig.id;
                this.switchModule(target);
            }
        }
    }

    async initApp() {
        if (this._initialized) return;  // Guard against double-call
        this._initialized = true;
        this.initTheme();
        this.initTimers();
        this.renderNavigation();
        this.setupGlobalEvents();
        this.checkServerStatus();
        this.log("app", "🐼 Panda Studio application started");

        // Check hash or default to first module
        const hash = window.location.hash.replace("#", "");
        if (hash && this.modules.has(hash)) {
            await this.switchModule(hash);
        } else if (this.modules.size > 0 && !this.activeModuleId) {
            const firstId = this.modules.keys().next().value;
            await this.switchModule(firstId);
        }

        this.hideBootLoader();
    }

    hideBootLoader() {
        const loader = document.getElementById("appBootLoader");
        if (!loader) return;
        loader.classList.add("is-hidden");
        setTimeout(() => loader.remove(), 350);
    }

    renderNavigation() {
        const navContainer = document.getElementById("moduleNav");
        if (!navContainer) return;

        navContainer.innerHTML = "";

        // Group 4th, 6th, and 7th menu options under a dedicated "Tools" dropdown
        const groupedIds = new Set(["grid-splitter", "srt", "yt-info"]);
        const groupedMods = [];
        let toolsInserted = false;

        const toolsWrap = document.createElement("div");
        toolsWrap.className = "nav-more-wrap";
        toolsWrap.id = "navToolsWrap";
        toolsWrap.innerHTML = `
            <button type="button" class="nav-tab nav-more-btn" id="navToolsBtn" title="Tools & Utilities">
                <span id="navToolsLabel">🧰 Tools ▾</span>
            </button>
            <div class="nav-more-menu" id="navToolsMenu"></div>
        `;

        this.modules.forEach(mod => {
            if (groupedIds.has(mod.id)) {
                groupedMods.push(mod);
                if (!toolsInserted) {
                    navContainer.appendChild(toolsWrap);
                    toolsInserted = true;
                }
                return;
            }

            const tabBtn = document.createElement("button");
            tabBtn.className = `nav-tab ${this.activeModuleId === mod.id ? "active" : ""}`;
            tabBtn.id = `tab-${mod.id}`;
            tabBtn.setAttribute("data-target", mod.id);

            const iconHtml = mod.icon ? `<span class="tab-icon">${mod.icon}</span>` : "";

            tabBtn.innerHTML = `${iconHtml}<span>${mod.name}</span>`;
            tabBtn.onclick = () => this.switchModule(mod.id);

            navContainer.appendChild(tabBtn);
        });

        const toolsBtn = toolsWrap.querySelector("#navToolsBtn");
        const toolsMenu = toolsWrap.querySelector("#navToolsMenu");
        groupedMods.forEach(mod => {
            const menuItem = document.createElement("button");
            menuItem.type = "button";
            menuItem.className = `nav-more-item ${this.activeModuleId === mod.id ? "active" : ""}`;
            menuItem.setAttribute("data-target", mod.id);
            menuItem.innerHTML = `${mod.icon ? `<span class="tab-icon">${mod.icon}</span>` : ""}<span>${mod.name}</span>`;
            menuItem.onclick = e => {
                e.stopPropagation();
                toolsMenu.classList.remove("open");
                this.switchModule(mod.id);
            };
            toolsMenu.appendChild(menuItem);
        });

        toolsBtn.onclick = e => {
            e.stopPropagation();
            document.getElementById("navMoreMenu")?.classList.remove("open");
            toolsMenu.classList.toggle("open");
        };

        // Create overflow "More ▾" wrapper inside navContainer
        const moreWrap = document.createElement("div");
        moreWrap.className = "nav-more-wrap";
        moreWrap.id = "navMoreWrap";
        moreWrap.style.display = "none";
        moreWrap.innerHTML = `
            <button type="button" class="nav-tab nav-more-btn" id="navMoreBtn" title="More tools">
                <span id="navMoreLabel">More ▾</span>
            </button>
            <div class="nav-more-menu" id="navMoreMenu"></div>
        `;
        navContainer.appendChild(moreWrap);

        const moreBtn = moreWrap.querySelector("#navMoreBtn");
        const moreMenu = moreWrap.querySelector("#navMoreMenu");
        moreBtn.onclick = e => {
            e.stopPropagation();
            toolsMenu.classList.remove("open");
            moreMenu.classList.toggle("open");
        };

        if (!this._navClickOutsideBound) {
            this._navClickOutsideBound = true;
            document.addEventListener("click", () => {
                document.getElementById("navMoreMenu")?.classList.remove("open");
                document.getElementById("navToolsMenu")?.classList.remove("open");
            });
            window.addEventListener("resize", () => this.layoutNavigation());
        }

        this.updateToolsDropdownUI();
        requestAnimationFrame(() => this.layoutNavigation());
    }

    updateToolsDropdownUI() {
        const toolsBtn = document.getElementById("navToolsBtn");
        const toolsLabel = document.getElementById("navToolsLabel");
        const toolsMenu = document.getElementById("navToolsMenu");
        if (!toolsBtn || !toolsLabel || !toolsMenu) return;

        let activeMod = null;
        toolsMenu.querySelectorAll(".nav-more-item").forEach(item => {
            const targetId = item.getAttribute("data-target");
            const isActive = targetId === this.activeModuleId;
            item.classList.toggle("active", isActive);
            if (isActive) activeMod = this.modules.get(targetId);
        });

        toolsBtn.classList.toggle("active", Boolean(activeMod));
        toolsLabel.textContent = activeMod
            ? `${activeMod.icon || ""} ${activeMod.name} ▾`
            : "🧰 Tools ▾";
    }

    layoutNavigation() {
        const header = document.querySelector(".app-header");
        const navContainer = document.getElementById("moduleNav");
        const moreWrap = document.getElementById("navMoreWrap");
        const moreMenu = document.getElementById("navMoreMenu");
        const moreLabel = document.getElementById("navMoreLabel");
        const moreBtn = document.getElementById("navMoreBtn");
        if (!header || !navContainer || !moreWrap || !moreMenu) return;

        const tabs = Array.from(navContainer.querySelectorAll(":scope > .nav-tab"));
        // Reset all tabs visible to measure natural widths
        tabs.forEach(t => { t.style.display = "inline-flex"; });
        moreWrap.style.display = "none";
        moreMenu.innerHTML = "";
        moreBtn.classList.remove("active");

        const headerLeft = header.querySelector(".header-left");
        const headerRight = header.querySelector(".header-right");
        const reserved = (headerLeft?.offsetWidth || 0) + (headerRight?.offsetWidth || 0) + 96;
        const availableWidth = Math.max(220, header.clientWidth - reserved);

        const moreReserve = 105;
        let used = 0;
        const overflowTabs = [];

        tabs.forEach((tab, idx) => {
            const w = tab.offsetWidth + 4;
            // Always keep at least 2 tabs visible if possible, move rest if overflowing
            if (idx >= 2 && used + w > availableWidth - moreReserve) {
                overflowTabs.push(tab);
            } else {
                used += w;
            }
        });

        // If nothing overflowed within full availableWidth, show all
        if (overflowTabs.length === 0) return;

        // Re-check if all tabs actually fit without the moreReserve
        const totalWidth = tabs.reduce((sum, t) => sum + t.offsetWidth + 4, 0);
        if (totalWidth <= availableWidth) return;

        let activeInOverflow = null;
        overflowTabs.forEach(tab => {
            tab.style.display = "none";
            const targetId = tab.getAttribute("data-target");
            const mod = this.modules.get(targetId);
            if (!mod) return;

            const menuItem = document.createElement("button");
            menuItem.type = "button";
            menuItem.className = `nav-more-item ${this.activeModuleId === mod.id ? "active" : ""}`;
            menuItem.innerHTML = `${mod.icon ? `<span class="tab-icon">${mod.icon}</span>` : ""}<span>${mod.name}</span>`;
            menuItem.onclick = e => {
                e.stopPropagation();
                moreMenu.classList.remove("open");
                this.switchModule(mod.id);
            };
            moreMenu.appendChild(menuItem);

            if (this.activeModuleId === mod.id) {
                activeInOverflow = mod;
            }
        });

        moreWrap.style.display = "inline-flex";
        if (activeInOverflow) {
            moreBtn.classList.add("active");
            moreLabel.textContent = `${activeInOverflow.icon || ""} ${activeInOverflow.name} ▾`;
        } else {
            moreLabel.textContent = `More (${overflowTabs.length}) ▾`;
        }
    }

    getTabInfo(moduleIdentifier) {
        const moduleEntries = Array.from(this.modules.entries());
        let tabIndex = -1;
        let tabId = "";
        let tabName = "";

        if (typeof moduleIdentifier === "number") {
            tabIndex = moduleIdentifier;
            if (moduleEntries[tabIndex - 1]) {
                tabId = moduleEntries[tabIndex - 1][0];
                tabName = moduleEntries[tabIndex - 1][1].name;
            }
        } else if (typeof moduleIdentifier === "string") {
            tabId = moduleIdentifier;
            const idx = moduleEntries.findIndex(([id]) => id === moduleIdentifier);
            tabIndex = idx >= 0 ? idx + 1 : "?";
            if (idx >= 0) {
                tabName = moduleEntries[idx][1].name;
            }
        }

        return { tabNo: tabIndex, tabId, tabName };
    }

    log(moduleIdentifier, action, details = null) {
        const { tabNo, tabId, tabName } = this.getTabInfo(moduleIdentifier);
        const time = new Date().toLocaleTimeString();
        const tabLabel = tabNo !== "?" ? `Tab ${tabNo}: ${tabId || moduleIdentifier}` : (tabId || moduleIdentifier);
        const prefix = `[${time}] [${tabLabel}]`;

        if (details !== null && details !== undefined) {
            console.log(`%c${prefix}%c ${action}`, "color: #2563eb; font-weight: bold;", "color: inherit;", details);
        } else {
            console.log(`%c${prefix}%c ${action}`, "color: #2563eb; font-weight: bold;", "color: inherit;");
        }

        const cleanMsg = String(action || "").replace(/\s+/g, " ").trim();
        this.updateStatusBar(tabName || tabLabel, cleanMsg, "info");

        // Persist action log to server in backups/logs/ folder
        try {
            fetch("/api/log", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    tab: tabLabel,
                    action: String(action),
                    details: details
                })
            }).then(res => {
                if (!res.ok) {
                    console.warn(`[AppKernel] /api/log returned status ${res.status}`);
                }
            }).catch(err => {
                // If offline or fetch failed, report in console
                console.debug("[AppKernel] Could not send log to server (server offline):", err?.message || err);
            });
        } catch (err) {
            console.debug("[AppKernel] Log dispatch error:", err);
        }
    }

    initTheme() {
        const savedTheme = localStorage.getItem("panda_studio_theme") || "light";
        this.setTheme(savedTheme, false);
    }

    setTheme(theme, logChange = true) {
        const activeTheme = theme === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", activeTheme);
        localStorage.setItem("panda_studio_theme", activeTheme);

        const lightBtn = document.getElementById("themeLightBtn");
        const darkBtn = document.getElementById("themeDarkBtn");
        const subLabel = document.getElementById("themeModeSub");

        if (lightBtn && darkBtn) {
            if (activeTheme === "dark") {
                darkBtn.classList.add("btn-primary");
                lightBtn.classList.remove("btn-primary");
                if (subLabel) subLabel.textContent = "Dark theme active";
            } else {
                lightBtn.classList.add("btn-primary");
                darkBtn.classList.remove("btn-primary");
                if (subLabel) subLabel.textContent = "Light theme active";
            }
        }

        if (logChange) {
            this.log("app", `Theme changed to ${activeTheme} mode`);
        }
    }

    setupModuleActionLogging(container, moduleId) {
        if (!container || container._hasActionLogging) return;
        container._hasActionLogging = true;

        // Automatically log clicks on interactive elements inside this tab
        container.addEventListener("click", event => {
            const btn = event.target.closest("button, .btn, [role='button'], a");
            if (btn) {
                const label = btn.innerText?.trim() || btn.title || btn.id || btn.className || "button";
                this.log(moduleId, `Action: Clicked "${label.slice(0, 40)}"`, {
                    id: btn.id || null,
                    class: btn.className || null
                });
                return;
            }

            const chk = event.target.closest("input[type='checkbox'], input[type='radio']");
            if (chk) {
                this.log(moduleId, `Action: Toggled ${chk.type} #${chk.id || chk.name || chk.className}`, {
                    checked: chk.checked,
                    value: chk.value
                });
                return;
            }
        }, true);

        // Automatically log change events (inputs, dropdowns, file pickers)
        container.addEventListener("change", event => {
            const target = event.target;
            if (target.type === "file") {
                const fileList = Array.from(target.files || []).map(f => f.name);
                this.log(moduleId, `Action: File(s) chosen in #${target.id || 'file-picker'} (${fileList.length} files)`, fileList);
            } else if (target.tagName === "SELECT") {
                const selectedText = target.options[target.selectedIndex]?.text || target.value;
                this.log(moduleId, `Action: Dropdown #${target.id || target.name} changed to "${selectedText}"`, { value: target.value });
            } else if (target.type !== "checkbox" && target.type !== "radio") {
                this.log(moduleId, `Action: Changed #${target.id || target.name}`, { value: target.value });
            }
        }, true);
    }

    async switchModule(targetId) {
        if (!this.modules.has(targetId)) return;
        if (this.activeModuleId === targetId && this.modules.get(targetId).initialized) return;

        const viewportParent = document.getElementById("viewportParent");
        if (!viewportParent) return;

        // Deactivate previous
        if (this.activeModuleId && this.modules.has(this.activeModuleId)) {
            const prev = this.modules.get(this.activeModuleId);
            if (prev.container) {
                prev.container.classList.remove("active");
            }
            if (typeof prev.onDeactivate === "function") {
                prev.onDeactivate();
            }
        }

        // Hide all viewports to prevent any overlap or stacking
        document.querySelectorAll(".module-viewport").forEach(vp => {
            vp.classList.remove("active");
        });

        // Activate new
        this.activeModuleId = targetId;
        window.location.hash = targetId;

        // Update nav tabs & Tools dropdown
        document.querySelectorAll(".nav-tab").forEach(tab => {
            tab.classList.toggle("active", tab.getAttribute("data-target") === targetId);
        });
        this.updateToolsDropdownUI();
        this.layoutNavigation();

        const activeMod = this.modules.get(targetId);

        // Create container if not exists
        if (!activeMod.container) {
            const container = document.createElement("div");
            container.id = `view-${targetId}`;
            container.className = "module-viewport";
            viewportParent.appendChild(container);
            activeMod.container = container;
            this.setupModuleActionLogging(container, targetId);
        }

        activeMod.container.classList.add("active");
        this.log(targetId, `Switched to tab "${activeMod.name}"`);

        // Initialize once
        if (!activeMod.initialized) {
            try {
                await activeMod.init(activeMod.container, this);
                activeMod.initialized = true;
            } catch (err) {
                console.error(`Error initializing module '${targetId}':`, err);
                this.showToast(`Failed to load ${activeMod.name}`, "error");
            }
        } else if (typeof activeMod.onActivate === "function") {
            activeMod.onActivate();
        }
    }

    setupGlobalEvents() {
        // Global Keyboard Handler
        document.addEventListener("keydown", event => {
            if (event.key === "Escape") {
                // If active module provides onEscape, let it handle Escape first (e.g. guard unsaved changes)
                if (this.activeModuleId && this.modules.has(this.activeModuleId)) {
                    const mod = this.modules.get(this.activeModuleId);
                    if (typeof mod.onEscape === "function") {
                        const handled = mod.onEscape(event);
                        if (handled) return;
                    }
                }

                // Global fallback for Settings modal
                const settingsModal = document.getElementById("appSettingsModal");
                if (settingsModal && settingsModal.classList.contains("show")) {
                    settingsModal.classList.remove("show");
                    this.log("app", "Action: Closed Settings & About modal via Escape");
                    return;
                }

                // Close any other open generic modals
                document.querySelectorAll(".modal-backdrop.show").forEach(modal => {
                    modal.classList.remove("show");
                });
            }

            // Forward to active module if it provides onKeyDown
            if (this.activeModuleId && this.modules.has(this.activeModuleId)) {
                const mod = this.modules.get(this.activeModuleId);
                if (typeof mod.onKeyDown === "function") {
                    mod.onKeyDown(event);
                }
            }
        });

        // Settings & About Modal Handlers
        const settingsBtn = document.getElementById("appSettingsBtn");
        const settingsModal = document.getElementById("appSettingsModal");
        const closeSettingsBtn = document.getElementById("closeSettingsModalBtn");
        const doneSettingsBtn = document.getElementById("doneSettingsModalBtn");
        const ytShortcutBtn = document.getElementById("settingsYtStudioBtn");

        if (settingsBtn && settingsModal) {
            settingsBtn.onclick = () => {
                settingsModal.classList.add("show");
                this.log("app", "Action: Opened Settings & About modal");
            };

            const closeSettings = () => {
                settingsModal.classList.remove("show");
                this.log("app", "Action: Closed Settings & About modal");
            };

            if (closeSettingsBtn) closeSettingsBtn.onclick = closeSettings;
            if (doneSettingsBtn) doneSettingsBtn.onclick = closeSettings;

            // Theme toggle buttons in Settings
            const lightBtn = document.getElementById("themeLightBtn");
            const darkBtn = document.getElementById("themeDarkBtn");
            if (lightBtn) lightBtn.onclick = () => this.setTheme("light");
            if (darkBtn) darkBtn.onclick = () => this.setTheme("dark");

            // Auto-mark done on copy toggle
            const autoDoneToggle = document.getElementById("autoMarkDoneOnCopyToggle");
            if (autoDoneToggle) {
                autoDoneToggle.checked = this.isAutoMarkDoneOnCopy();
                autoDoneToggle.onchange = () => {
                    localStorage.setItem("panda_studio_auto_done_on_copy", String(autoDoneToggle.checked));
                    this.log("app", `Auto-Mark Done on Copy ${autoDoneToggle.checked ? "enabled" : "disabled"}`);
                    this.showToast(
                        autoDoneToggle.checked
                            ? "Auto-Mark Done on Copy enabled"
                            : "Auto-Mark Done on Copy disabled",
                        "info"
                    );
                };
            }

            // Recurring Toolbar Timers
            const addTimerBtn = document.getElementById("addTimerBtn");
            if (addTimerBtn) {
                addTimerBtn.onclick = () => this.handleAddTimer();
            }

            settingsModal.addEventListener("click", e => {
                if (e.target === settingsModal) closeSettings();
            });

            if (ytShortcutBtn) {
                ytShortcutBtn.onclick = () => {
                    this.log("app", "Action: Clicked YouTube Studio shortcut link", { url: "https://studio.youtube.com/" });
                };
            }

            const openLogsBtn = document.getElementById("openLogsFolderBtn");
            if (openLogsBtn) {
                openLogsBtn.onclick = async () => {
                    try {
                        const res = await fetch("/api/open-folder", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ folder: "logs" })
                        });
                        const result = await res.json();
                        if (res.ok && result.success) {
                            this.showToast("Opened backups/logs/ in File Explorer", "success");
                            this.log("app", "Action: Opened logs folder in File Explorer", { path: result.path });
                        } else {
                            throw new Error(result.error || "Could not open folder");
                        }
                    } catch (err) {
                        this.showToast("Could not open folder directly. Check backups/logs/ manually.", "info");
                        this.log("app", "Action: Failed to open logs folder", { error: err.message });
                    }
                };
            }
        }
    }

    isAutoMarkDoneOnCopy() {
        return localStorage.getItem("panda_studio_auto_done_on_copy") === "true";
    }

    /* =========================================================
       Recurring Header Timers (Max 3)
       ========================================================= */

    getTimers() {
        try {
            const raw = localStorage.getItem("panda_studio_timers");
            const parsed = raw ? JSON.parse(raw) : [];
            return Array.isArray(parsed) ? parsed.slice(0, 3) : [];
        } catch {
            return [];
        }
    }

    computeAnchorTimestamp(startTimeStr, now = new Date()) {
        const parts = String(startTimeStr || "05:42").split(":");
        const hh = Math.min(23, Math.max(0, parseInt(parts[0], 10) || 0));
        const mm = Math.min(59, Math.max(0, parseInt(parts[1], 10) || 0));
        return new Date(now.getFullYear(), now.getMonth(), now.getDate(), hh, mm, 0, 0).getTime();
    }

    normalizeTimers(timers) {
        const now = new Date();
        let changed = false;
        const normalized = (Array.isArray(timers) ? timers : []).slice(0, 3).map(t => {
            if (!t || typeof t !== "object") return null;
            let anchorTs = Number(t.anchorTs);
            if (!Number.isFinite(anchorTs) || anchorTs <= 0) {
                anchorTs = this.computeAnchorTimestamp(t.startTime, now);
                changed = true;
            }
            return {
                id: String(t.id || crypto.randomUUID()),
                name: String(t.name || "").slice(0, 10),
                startTime: String(t.startTime || "05:42"),
                intervalHours: Math.max(0.5, Math.min(24, parseFloat(t.intervalHours) || 1)),
                anchorTs
            };
        }).filter(Boolean);
        return { normalized, changed };
    }

    async persistTimersToServer(timers) {
        try {
            await fetch("/api/timers", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ timers })
            });
        } catch {
            // Non-fatal if offline
        }
    }

    saveTimers(timers, syncServer = true) {
        const { normalized } = this.normalizeTimers(timers);
        localStorage.setItem("panda_studio_timers", JSON.stringify(normalized));
        if (syncServer) {
            this.persistTimersToServer(normalized);
        }
        this.renderHeaderTimers();
        this.renderSettingsTimers();
    }

    async initTimers() {
        this.renderHeaderTimers();
        this.renderSettingsTimers();

        // Load persisted timers from config.json on disk so schedule survives restarts across any browser
        try {
            const res = await fetch("/api/timers");
            if (res.ok) {
                const data = await res.json();
                const serverTimers = Array.isArray(data.timers) ? data.timers : [];
                if (serverTimers.length > 0) {
                    const { normalized, changed } = this.normalizeTimers(serverTimers);
                    localStorage.setItem("panda_studio_timers", JSON.stringify(normalized));
                    if (changed) {
                        this.persistTimersToServer(normalized);
                    }
                    this.renderHeaderTimers();
                    this.renderSettingsTimers();
                } else {
                    const localTimers = this.getTimers();
                    if (localTimers.length > 0) {
                        this.saveTimers(localTimers, true);
                    }
                }
            }
        } catch {
            // Fallback to localStorage if server is unavailable
        }

        if (!this._timerTickInterval) {
            this._timerTickInterval = setInterval(() => {
                this.renderHeaderTimers();
                this.renderSettingsTimers();
            }, 15000);
        }
    }

    computeNextTimerOccurrence(startTimeStr, intervalHours, now = new Date(), anchorTs = null) {
        const interval = Math.max(0.5, Math.min(24, parseFloat(intervalHours) || 1));
        const intervalMs = interval * 3600 * 1000;
        const baseMs = (Number.isFinite(Number(anchorTs)) && Number(anchorTs) > 0)
            ? Number(anchorTs)
            : this.computeAnchorTimestamp(startTimeStr, now);

        let nextDate;
        if (baseMs > now.getTime()) {
            nextDate = new Date(baseMs);
        } else {
            const steps = Math.floor((now.getTime() - baseMs) / intervalMs) + 1;
            nextDate = new Date(baseMs + steps * intervalMs);
        }

        const formatted = nextDate.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", hour12: true });
        const diffMins = Math.max(1, Math.round((nextDate.getTime() - now.getTime()) / 60000));
        const remH = Math.floor(diffMins / 60);
        const remM = diffMins % 60;
        const countdown = remH > 0 ? `${remH}h ${remM}m` : `${remM}m`;

        return { nextDate, formatted, countdown, interval, diffMins };
    }

    formatTime24To12(timeStr) {
        const [hRaw, mRaw] = String(timeStr || "00:00").split(":");
        const d = new Date();
        d.setHours(parseInt(hRaw, 10) || 0, parseInt(mRaw, 10) || 0, 0, 0);
        return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", hour12: true });
    }

    handleAddTimer() {
        const nameInput = document.getElementById("timerNameInput");
        const startInput = document.getElementById("timerStartInput");
        const intervalInput = document.getElementById("timerIntervalInput");
        if (!nameInput || !startInput || !intervalInput) return;

        const timers = this.getTimers();
        if (timers.length >= 3) {
            this.showToast("Maximum 3 timers allowed.", "info");
            return;
        }

        const name = nameInput.value.trim().slice(0, 10);
        if (!name) {
            this.showToast("Please enter a timer name (max 10 letters).", "error");
            nameInput.focus();
            return;
        }

        const startTime = startInput.value || "05:42";
        const intervalHours = parseFloat(intervalInput.value);
        if (isNaN(intervalHours) || intervalHours < 0.5 || intervalHours > 24) {
            this.showToast("Interval must be between 0.5 and 24 hours.", "error");
            intervalInput.focus();
            return;
        }

        const newTimer = {
            id: crypto.randomUUID(),
            name,
            startTime,
            intervalHours,
            anchorTs: this.computeAnchorTimestamp(startTime)
        };

        timers.push(newTimer);
        this.saveTimers(timers);
        nameInput.value = "";
        this.log("app", `Added toolbar timer "${name}"`, { startTime, intervalHours });
        this.showToast(`Timer "${name}" added`, "success");
    }

    removeTimer(id) {
        const timers = this.getTimers().filter(t => t.id !== id);
        this.saveTimers(timers);
        this.log("app", "Removed toolbar timer", { id });
    }

    renderHeaderTimers() {
        const bar = document.getElementById("headerTimersBar");
        if (!bar) return;

        const timers = this.getTimers();
        bar.innerHTML = "";
        if (timers.length === 0) {
            bar.style.display = "none";
            return;
        }

        bar.style.display = "flex";
        const now = new Date();
        timers.forEach((t, idx) => {
            const info = this.computeNextTimerOccurrence(t.startTime, t.intervalHours, now, t.anchorTs);
            const pill = document.createElement("div");
            const isUrgent = info.diffMins < 30;
            pill.className = `header-timer-pill neon-${idx % 3}${isUrgent ? " urgent-blink" : ""}`;
            pill.title = `${t.name} • Next: ${info.formatted} (in ${info.countdown}) • Base: ${this.formatTime24To12(t.startTime)}, every ${info.interval}h`;
            pill.innerHTML = `<span class="timer-pill-name">${this.escapeHtmlBasic(t.name)}</span><span class="timer-pill-time">${info.formatted}</span><span class="timer-pill-left">${info.countdown} left</span>`;
            bar.appendChild(pill);
        });
    }

    renderSettingsTimers() {
        const list = document.getElementById("settingsTimersList");
        const countEl = document.getElementById("settingsTimersCount");
        const addBtn = document.getElementById("addTimerBtn");
        if (!list) return;

        const timers = this.getTimers();
        if (countEl) countEl.textContent = `${timers.length} / 3`;
        if (addBtn) addBtn.disabled = timers.length >= 3;

        if (timers.length === 0) {
            list.innerHTML = `<div style="font-size:12px; color:var(--text-muted); text-align:center; padding:8px 0;">No timers configured yet.</div>`;
            return;
        }

        list.innerHTML = "";
        const now = new Date();
        timers.forEach(t => {
            const info = this.computeNextTimerOccurrence(t.startTime, t.intervalHours, now, t.anchorTs);
            const row = document.createElement("div");
            row.className = "settings-timer-row";
            row.innerHTML = `
                <div style="min-width:0;">
                    <div style="font-weight:700; font-size:13px; color:var(--text-primary);">${this.escapeHtmlBasic(t.name)}</div>
                    <div style="font-size:11.5px; color:var(--text-muted);">Base: ${this.formatTime24To12(t.startTime)} • Every ${info.interval}h • Next: <strong>${info.formatted}</strong> (${info.countdown})</div>
                </div>
                <button type="button" class="btn btn-sm btn-icon-only btn-danger" title="Remove timer">🗑️</button>
            `;
            row.querySelector("button").onclick = () => this.removeTimer(t.id);
            list.appendChild(row);
        });
    }

    escapeHtmlBasic(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    updateStatusBar(tabText, message, type = "info") {
        const dot = document.getElementById("statusBarDot");
        const tabEl = document.getElementById("statusBarTab");
        const msgEl = document.getElementById("statusBarMsg");
        const timeEl = document.getElementById("statusBarTime");
        if (!msgEl) return;

        if (dot) {
            dot.className = `status-bar-dot ${type}`;
        }
        if (tabEl && tabText) {
            tabEl.textContent = tabText;
        }
        msgEl.textContent = message;
        if (timeEl) {
            timeEl.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        }
    }

    showToast(message, type = "info", duration = 3000) {
        const activeMod = this.activeModuleId ? this.modules.get(this.activeModuleId) : null;
        this.updateStatusBar(activeMod ? activeMod.name : "App", message, type);
        let container = document.getElementById("toastContainer");
        if (!container) {
            container = document.createElement("div");
            container.id = "toastContainer";
            container.className = "toast-container";
            document.body.appendChild(container);
        }

        const toast = document.createElement("div");
        toast.className = `toast ${type}`;

        const iconMap = {
            success: "✓",
            error: "✕",
            info: "ℹ"
        };

        toast.innerHTML = `
            <span style="font-weight:bold; font-size:15px;">${iconMap[type] || "•"}</span>
            <div class="toast-message">${message}</div>
        `;

        container.appendChild(toast);

        setTimeout(() => {
            toast.style.opacity = "0";
            toast.style.transform = "translateY(10px) scale(0.95)";
            setTimeout(() => toast.remove(), 250);
        }, duration);
    }

    async checkServerStatus() {
        const dot = document.getElementById("serverStatusDot");
        const label = document.getElementById("serverStatusLabel");
        if (!dot || !label) return;

        try {
            const res = await fetch("/api/status", { method: "GET" });
            if (res.ok) {
                dot.classList.remove("offline");
                label.textContent = "Server Online";
            } else {
                throw new Error();
            }
        } catch {
            dot.classList.add("offline");
            label.textContent = "Offline Mode";
        }
    }
}

export const App = new AppKernel();
window.App = App;
