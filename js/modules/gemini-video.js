/**
 * Gemini Video Studio Module
 * Gemini-like UI inside Panda Studio that pulls Tab 1 group items (or custom image + prompt)
 * and automates https://gemini.google.com/app via Playwright Chrome to save .mp4 videos locally.
 */

import { App } from "../app.js?v=36";
import { openDatabase, dbGetAll, dbPut } from "../utils/db.js?v=28";

export const GeminiVideoModule = {
    id: "gemini-video",
    name: "Gemini Video",
    icon: "✨",

    state: {
        mode: "group", // "group" | "custom"
        profiles: [],
        selectedProfileId: localStorage.getItem("panda_studio_gv_profile") || "default",
        groups: [],
        items: [],
        selectedGroupId: "",
        includeDone: false,
        selectedItemIds: new Set(),
        customImageDataUrl: null,
        customImageName: "",
        history: [],
        selectedVideoFilenames: new Set(),
        activeVideo: null,
        isGenerating: false,
        pollTimer: null
    },

    async init(container, app) {
        this.container = container;
        this.app = app;
        this.render();
        this.bindEvents();
        await Promise.all([this.checkConfig(), this.loadLibraryItems(), this.loadHistory()]);
    },

    async onActivate() {
        await Promise.all([this.loadLibraryItems(), this.loadHistory()]);
    },

    render() {
        this.container.innerHTML = `
            <div class="gv-scroll-shell">
                <div class="gv-container">
                    <div class="gv-header">
                        <div style="min-width:0; flex:1;">
                            <h2><span>✨</span> Gemini Video Studio</h2>
                            <p>Send Tab 1 group items (image + prompt) or custom prompts to Gemini Chrome and save <code>.mp4</code> locally.</p>
                        </div>
                        <div class="gv-header-actions">
                            <div class="gv-status-pill">
                                <span class="gv-status-dot" id="gvStatusDot"></span>
                                <span id="gvStatusLabel">Checking Playwright...</span>
                            </div>
                            <div style="display:inline-flex; align-items:center; gap:6px; flex-wrap:wrap;">
                                <select id="gvProfileSelect" class="form-select" style="width:auto; min-width:165px; padding:5px 10px; font-size:12px;" title="Select Google Chrome profile"></select>
                                <button type="button" class="btn btn-sm" id="gvAddProfileBtn" title="Add another Google profile">➕ Add Profile</button>
                                <button type="button" class="btn btn-sm btn-danger" id="gvDeleteProfileBtn" style="display:none;" title="Delete selected profile">🗑️</button>
                                <button type="button" class="btn btn-sm" id="gvLoginBtn" title="Open Chrome to sign in to gemini.google.com/app for the selected profile">🔑 Login Profile</button>
                            </div>
                        </div>
                    </div>

                    <div class="gv-grid">
                        <!-- COLUMN 1: Source Queue (Tab 1 Group or Custom Prompt) -->
                        <div class="gv-card">
                            <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">
                                <div class="gv-mode-tabs">
                                    <button type="button" class="gv-mode-btn active" data-gv-mode="group">📋 From Tab 1 Group</button>
                                    <button type="button" class="gv-mode-btn" data-gv-mode="custom">✍️ Custom Prompt</button>
                                </div>
                                <button type="button" class="btn btn-sm" id="gvRefreshGroupsBtn">🔄 Sync Tab 1</button>
                            </div>

                            <!-- GROUP MODE -->
                            <div id="gvGroupSection" style="display:flex; flex-direction:column; gap:10px;">
                                <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                                    <select id="gvGroupSelect" class="form-select" style="flex:1; min-width:170px;">
                                        <option value="">-- Select Group from Tab 1 --</option>
                                    </select>
                                    <label style="display:inline-flex; align-items:center; gap:5px; font-size:12px; font-weight:600; cursor:pointer; white-space:nowrap;">
                                        <input type="checkbox" id="gvIncludeDoneChk">
                                        <span>Include Done</span>
                                    </label>
                                    <label style="display:inline-flex; align-items:center; gap:5px; font-size:12px; font-weight:600; cursor:pointer; white-space:nowrap;">
                                        <input type="checkbox" id="gvSelectAllItemsChk">
                                        <span>Select All</span>
                                    </label>
                                    <button type="button" class="btn btn-sm btn-success" id="gvMarkSelectedDoneBtn" style="display:none; padding:2px 8px; font-size:11.5px;">✓ Mark Selected Done</button>
                                </div>
                                <div class="gv-items-list" id="gvGroupItemsList">
                                    <div style="text-align:center; padding:18px; font-size:12.5px; color:var(--text-muted);">Select a group to load its items.</div>
                                </div>
                            </div>

                            <!-- CUSTOM MODE -->
                            <div id="gvCustomSection" style="display:none; flex-direction:column; gap:10px;">
                                <div class="gv-composer-box">
                                    <textarea id="gvCustomPromptInput" class="gv-composer-textarea" placeholder="Describe the video you want Gemini to generate..."></textarea>
                                    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
                                        <div style="display:flex; align-items:center; gap:8px;">
                                            <input type="file" id="gvCustomImageInput" accept="image/*" style="display:none;">
                                            <button type="button" class="btn btn-sm" id="gvPickImageBtn">🖼️ Attach Image</button>
                                            <span id="gvCustomImageBadge" style="font-size:12px; color:var(--text-muted);">No image attached</span>
                                            <button type="button" class="btn btn-sm btn-subtle" id="gvClearImageBtn" style="display:none;">✕</button>
                                        </div>
                                    </div>
                                </div>
                            </div>
                        </div>

                        <!-- COLUMN 2: Prompt Controls, Multi-line Animation Style & Run -->
                        <div class="gv-card">
                            <h3 style="margin:0; font-size:15px;">⚙️ Prompt Format & Run</h3>

                            <div class="form-group">
                                <label class="form-label" for="gvPrefixInput">Video Instruction Prefix (Optional)</label>
                                <input type="text" id="gvPrefixInput" class="form-input" value="Generate a video from this image:" placeholder="e.g. Generate a video from this image:">
                            </div>

                            <div class="form-group">
                                <label class="form-label" for="gvAnimationStyleInput">🎬 Animation Style (Static / Kept across runs)</label>
                                <textarea id="gvAnimationStyleInput" class="gv-anim-textarea" rows="5" placeholder="e.g. Smooth 2D Pixar-inspired animation,&#10;cinematic lighting, soft camera pan,&#10;fluid character motion, 24fps, high detail."></textarea>
                                <div class="form-hint">Sent as: <code>&lt;prefix&gt; &lt;scene desc + image&gt; &lt;animation style&gt;</code></div>
                            </div>

                            <div class="gv-options-row">
                                <label style="display:inline-flex; align-items:center; gap:5px; font-weight:600; cursor:pointer;">
                                    <input type="checkbox" id="gvAutoMarkDoneChk" checked>
                                    <span>✅ Auto-mark Done in Tab 1</span>
                                </label>
                                <label style="display:inline-flex; align-items:center; gap:5px; font-weight:600; cursor:pointer;">
                                    <input type="checkbox" id="gvVisibleChromeChk" checked>
                                    <span>🪟 Show Chrome window</span>
                                </label>
                                <label style="display:inline-flex; align-items:center; gap:5px; font-weight:600; cursor:pointer;" title="Cycle across all signed-in Google profiles when generating multiple videos">
                                    <input type="checkbox" id="gvRotateProfilesChk">
                                    <span>🔄 Rotate across signed-in profiles</span>
                                </label>
                            </div>

                            <div id="gvProgressBox" class="song-progress-box" style="display:none;">
                                <div class="song-progress-head">
                                    <span id="gvProgressStage">Starting...</span>
                                    <span id="gvProgressPct">0%</span>
                                </div>
                                <div class="song-progress-track">
                                    <div class="song-progress-fill" id="gvProgressFill"></div>
                                </div>
                                <div id="gvProgressDetail" style="font-size:11.5px; color:var(--text-muted);"></div>
                            </div>

                            <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">
                                <button type="button" class="btn btn-primary" id="gvGenerateBtn">✨ Generate Video(s)</button>
                                <button type="button" class="btn btn-sm" id="gvOpenVideosBtn">📁 Open videos/ Folder</button>
                            </div>
                        </div>

                        <!-- COLUMN 3: Video Preview & Local MP4 History -->
                        <div class="gv-card">
                            <div style="display:flex; justify-content:space-between; align-items:center;">
                                <h3 style="margin:0; font-size:15.5px;">🎬 Generated Video Preview</h3>
                                <a class="btn btn-sm btn-primary" id="gvDownloadActiveBtn" style="display:none;" download>⬇️ Download .mp4</a>
                            </div>

                            <div class="gv-video-stage" id="gvVideoStage">
                                <span>Generated .mp4 videos will play here</span>
                            </div>

                            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
                                <span style="font-size:12.5px; font-weight:700; color:var(--text-secondary);">Saved Videos (<code>videos/</code>)</span>
                                <div style="display:flex; align-items:center; gap:8px;">
                                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:11.5px; font-weight:600; color:var(--text-secondary); cursor:pointer;">
                                        <input type="checkbox" id="gvSelectAllVideosChk">
                                        <span>Select All</span>
                                    </label>
                                    <button type="button" class="btn btn-sm btn-danger" id="gvDeleteSelectedBtn" style="display:none; padding:2px 8px; font-size:11.5px;">🗑️ Delete Selected (0)</button>
                                    <button type="button" class="btn btn-sm" id="gvRefreshHistoryBtn" style="padding:2px 8px; font-size:11.5px;">🔄 Refresh</button>
                                </div>
                            </div>

                            <div class="gv-history-list" id="gvHistoryList">
                                <div style="text-align:center; padding:18px; font-size:12.5px; color:var(--text-muted);">No videos saved yet.</div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        `;
    },

    bindEvents() {
        const root = this.container;
        root.querySelectorAll("[data-gv-mode]").forEach(btn => {
            btn.onclick = () => {
                this.state.mode = btn.dataset.gvMode;
                root.querySelectorAll("[data-gv-mode]").forEach(b => b.classList.toggle("active", b === btn));
                root.querySelector("#gvGroupSection").style.display = this.state.mode === "group" ? "flex" : "none";
                root.querySelector("#gvCustomSection").style.display = this.state.mode === "custom" ? "flex" : "none";
            };
        });

        root.querySelector("#gvProfileSelect").onchange = e => {
            this.state.selectedProfileId = e.target.value || "default";
            localStorage.setItem("panda_studio_gv_profile", this.state.selectedProfileId);
            this.renderProfilesUI();
        };
        root.querySelector("#gvAddProfileBtn").onclick = () => this.addProfile();
        root.querySelector("#gvDeleteProfileBtn").onclick = () => this.deleteSelectedProfile();
        root.querySelector("#gvLoginBtn").onclick = () => this.openGeminiLogin();
        root.querySelector("#gvRefreshGroupsBtn").onclick = () => this.loadLibraryItems(true);
        root.querySelector("#gvGroupSelect").onchange = e => {
            this.state.selectedGroupId = e.target.value;
            this.state.selectedItemIds.clear();
            this.renderGroupItems();
        };
        root.querySelector("#gvIncludeDoneChk").onchange = e => {
            this.state.includeDone = e.target.checked;
            this.renderGroupItems();
        };
        root.querySelector("#gvSelectAllItemsChk").onchange = e => this.toggleSelectAllGroupItems(e.target.checked);
        root.querySelector("#gvMarkSelectedDoneBtn").onclick = () => this.markSelectedItemsDone();

        root.querySelector("#gvPickImageBtn").onclick = () => root.querySelector("#gvCustomImageInput").click();
        root.querySelector("#gvCustomImageInput").onchange = e => {
            const file = e.target.files?.[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = () => {
                this.state.customImageDataUrl = reader.result;
                this.state.customImageName = file.name;
                root.querySelector("#gvCustomImageBadge").textContent = file.name;
                root.querySelector("#gvClearImageBtn").style.display = "inline-flex";
            };
            reader.readAsDataURL(file);
        };
        root.querySelector("#gvClearImageBtn").onclick = () => {
            this.state.customImageDataUrl = null;
            this.state.customImageName = "";
            root.querySelector("#gvCustomImageInput").value = "";
            root.querySelector("#gvCustomImageBadge").textContent = "No image attached";
            root.querySelector("#gvClearImageBtn").style.display = "none";
        };

        const animInput = root.querySelector("#gvAnimationStyleInput");
        if (animInput) {
            animInput.value = localStorage.getItem("panda_studio_gv_animation_style") || "";
            animInput.addEventListener("input", () => {
                localStorage.setItem("panda_studio_gv_animation_style", animInput.value);
            });
        }

        root.querySelector("#gvGenerateBtn").onclick = () => this.generateVideos();
        root.querySelector("#gvOpenVideosBtn").onclick = () => this.openVideosFolder();
        root.querySelector("#gvRefreshHistoryBtn").onclick = () => this.loadHistory(true);
        root.querySelector("#gvSelectAllVideosChk").onchange = e => this.toggleSelectAllVideos(e.target.checked);
        root.querySelector("#gvDeleteSelectedBtn").onclick = () => this.deleteSelectedVideos();
    },

    async checkConfig() {
        try {
            const res = await fetch("/api/gemini/config");
            const data = await res.json();
            const dot = this.container.querySelector("#gvStatusDot");
            const label = this.container.querySelector("#gvStatusLabel");
            this.state.profiles = Array.isArray(data.profiles) ? data.profiles : [];
            this.renderProfilesUI();

            if (dot) dot.classList.toggle("ready", Boolean(data.playwrightAvailable && data.profileInitialized));
            if (label) {
                const signedCount = this.state.profiles.filter(p => p.initialized).length;
                if (!data.playwrightAvailable) {
                    label.textContent = "Playwright missing";
                } else if (signedCount === 0) {
                    label.textContent = "Playwright Ready (Sign in via Login btn)";
                } else {
                    label.textContent = `${signedCount} Profile(s) Ready`;
                }
            }
        } catch {
            const label = this.container?.querySelector("#gvStatusLabel");
            if (label) label.textContent = "Server offline";
        }
    },

    renderProfilesUI() {
        const sel = this.container?.querySelector("#gvProfileSelect");
        const delBtn = this.container?.querySelector("#gvDeleteProfileBtn");
        if (!sel) return;
        const profiles = this.state.profiles || [];
        sel.innerHTML = "";
        profiles.forEach(p => {
            const opt = document.createElement("option");
            opt.value = p.id;
            opt.textContent = `${p.name} (${p.initialized ? "✓ Ready" : "Login needed"})`;
            sel.appendChild(opt);
        });
        if (profiles.some(p => p.id === this.state.selectedProfileId)) {
            sel.value = this.state.selectedProfileId;
        } else if (profiles.length > 0) {
            this.state.selectedProfileId = profiles[0].id;
            sel.value = profiles[0].id;
        }
        const cur = profiles.find(p => p.id === this.state.selectedProfileId);
        if (delBtn) {
            delBtn.style.display = (cur && !cur.isDefault) ? "inline-flex" : "none";
        }
    },

    async addProfile() {
        const name = prompt("Enter a name for the new Google profile (e.g. Account 2, Work):");
        if (!name || !name.trim()) return;
        try {
            const res = await fetch("/api/gemini/profiles", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ action: "add", name: name.trim() })
            });
            const data = await res.json();
            if (!res.ok || !data.success) throw new Error(data.error || "Could not create profile");
            this.state.selectedProfileId = data.createdId || "default";
            localStorage.setItem("panda_studio_gv_profile", this.state.selectedProfileId);
            await this.checkConfig();
            this.app.showToast(`Profile "${name.trim()}" created! Click "🔑 Login Profile" to sign in.`, "success");
            this.app.log(this.id, `Added Gemini profile "${name.trim()}"`);
        } catch (err) {
            this.app.showToast(err.message, "error");
        }
    },

    async deleteSelectedProfile() {
        const cur = (this.state.profiles || []).find(p => p.id === this.state.selectedProfileId);
        if (!cur || cur.isDefault) return;
        if (!confirm(`Delete profile "${cur.name}" and its Chrome session?`)) return;
        try {
            const res = await fetch("/api/gemini/profiles", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ action: "delete", id: cur.id })
            });
            const data = await res.json();
            if (!res.ok || !data.success) throw new Error(data.error || "Could not delete profile");
            this.state.selectedProfileId = "default";
            localStorage.setItem("panda_studio_gv_profile", "default");
            await this.checkConfig();
            this.app.showToast(`Deleted profile "${cur.name}"`, "info");
        } catch (err) {
            this.app.showToast(err.message, "error");
        }
    },

    async openGeminiLogin() {
        try {
            const res = await fetch("/api/gemini/login", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ profileId: this.state.selectedProfileId })
            });
            const data = await res.json();
            if (!res.ok || !data.success) throw new Error(data.error || "Could not launch login browser");
            this.app.showToast(`Chrome opened for "${data.profileName || "Profile"}" — sign in & close Chrome when done.`, "info");
            this.app.log(this.id, `Opened Gemini Chrome login window for profile "${data.profileName || this.state.selectedProfileId}"`);
        } catch (err) {
            this.app.showToast(err.message, "error");
        }
    },

    async loadLibraryItems(notify = false) {
        try {
            await openDatabase();
            const [groups, items] = await Promise.all([dbGetAll("groups"), dbGetAll("items")]);
            groups.sort((a, b) => (a.order ?? 9999) - (b.order ?? 9999));
            this.state.groups = groups;
            this.state.items = items;

            const sel = this.container?.querySelector("#gvGroupSelect");
            if (sel) {
                const prev = this.state.selectedGroupId;
                sel.innerHTML = `<option value="">-- Select Group from Tab 1 --</option>`;
                groups.forEach(g => {
                    const opt = document.createElement("option");
                    opt.value = g.id;
                    opt.textContent = g.name;
                    sel.appendChild(opt);
                });
                if (prev && groups.some(g => g.id === prev)) {
                    sel.value = prev;
                } else if (groups.length > 0 && !this.state.selectedGroupId) {
                    this.state.selectedGroupId = groups[0].id;
                    sel.value = groups[0].id;
                }
            }
            this.renderGroupItems();
            if (notify) this.app.showToast(`Synced ${groups.length} group(s) from Tab 1`, "info");
        } catch (err) {
            console.warn("[GeminiVideo] Could not load Tab 1 items:", err);
        }
    },

    getFilteredGroupItems() {
        const gid = this.state.selectedGroupId;
        if (!gid) return [];
        const grp = this.state.groups.find(g => g.id === gid);
        return this.state.items.filter(item => {
            const inGroup = item.group === gid || (grp?.name && String(item.group).toLowerCase() === grp.name.toLowerCase());
            if (!inGroup) return false;
            if (!this.state.includeDone && item.done) return false;
            return true;
        });
    },

    renderGroupItems() {
        const list = this.container?.querySelector("#gvGroupItemsList");
        if (!list) return;
        const items = this.getFilteredGroupItems();
        if (!this.state.selectedGroupId) {
            list.innerHTML = `<div style="text-align:center; padding:18px; font-size:12.5px; color:var(--text-muted);">Select a group to load its items.</div>`;
            return;
        }
        if (items.length === 0) {
            list.innerHTML = `<div style="text-align:center; padding:18px; font-size:12.5px; color:var(--text-muted);">No matching items in this group.</div>`;
            return;
        }

        list.innerHTML = "";
        items.forEach(item => {
            const checked = this.state.selectedItemIds.has(item.id);
            const row = document.createElement("div");
            row.className = `gv-item-row ${item.done ? "is-done" : ""}`;
            const thumbUrl = item.image instanceof Blob ? URL.createObjectURL(item.image) : (typeof item.image === "string" ? item.image : "");
            row.innerHTML = `
                <input type="checkbox" class="song-select-chk gv-item-chk" ${checked ? "checked" : ""}>
                ${thumbUrl ? `<img class="gv-item-thumb" src="${thumbUrl}" alt="">` : `<div class="gv-item-thumb" style="display:flex;align-items:center;justify-content:center;">🖼️</div>`}
                <div class="gv-item-info">
                    <div class="gv-item-title">${this.escapeHtml(item.title || "Untitled")} ${item.done ? "✓" : ""}</div>
                    <div class="gv-item-prompt" title="${this.escapeHtml(item.text || "")}">${this.escapeHtml(item.text || "(No prompt text)")}</div>
                </div>
                <button type="button" class="btn btn-sm ${item.done ? "" : "btn-success"} gv-item-done-btn" style="padding:3px 8px; font-size:11.5px; flex-shrink:0;" title="${item.done ? "Mark as Incomplete in Tab 1" : "Mark as Done in Tab 1"}">${item.done ? "↩ Undo" : "✓ Done"}</button>
            `;
            row.querySelector(".gv-item-chk").onchange = e => {
                if (e.target.checked) this.state.selectedItemIds.add(item.id);
                else this.state.selectedItemIds.delete(item.id);
                this.updateSelectAllItemsChk(items);
            };
            row.querySelector(".gv-item-done-btn").onclick = e => {
                e.stopPropagation();
                this.toggleItemDone(item.id);
            };
            list.appendChild(row);
        });
        this.updateSelectAllItemsChk(items);
    },

    toggleSelectAllGroupItems(checked) {
        const items = this.getFilteredGroupItems();
        if (checked) items.forEach(i => this.state.selectedItemIds.add(i.id));
        else items.forEach(i => this.state.selectedItemIds.delete(i.id));
        this.renderGroupItems();
    },

    updateSelectAllItemsChk(items) {
        const chk = this.container?.querySelector("#gvSelectAllItemsChk");
        const markBtn = this.container?.querySelector("#gvMarkSelectedDoneBtn");
        const selCount = items.filter(i => this.state.selectedItemIds.has(i.id)).length;
        if (chk) {
            chk.disabled = items.length === 0;
            chk.checked = items.length > 0 && selCount === items.length;
            chk.indeterminate = selCount > 0 && selCount < items.length;
        }
        if (markBtn) {
            markBtn.style.display = selCount > 0 ? "inline-flex" : "none";
            markBtn.textContent = `✓ Mark Done (${selCount})`;
        }
    },

    async toggleItemDone(itemId) {
        const item = this.state.items.find(i => i.id === itemId);
        if (!item) return;
        item.done = !item.done;
        item.updatedAt = Date.now();
        await dbPut("items", item);
        if (item.done) this.state.selectedItemIds.delete(item.id);
        await this.syncTab1AfterDoneChange();
        this.renderGroupItems();
        this.app.showToast(`Marked "${item.title || "Item"}" as ${item.done ? "Done" : "Pending"}`, "success");
        this.app.log(this.id, `Marked "${item.title || item.id}" as ${item.done ? "Done" : "Pending"}`);
    },

    async markSelectedItemsDone() {
        const ids = [...this.state.selectedItemIds];
        if (ids.length === 0) return;
        let updated = 0;
        for (const id of ids) {
            const item = this.state.items.find(i => i.id === id);
            if (item && !item.done) {
                item.done = true;
                item.updatedAt = Date.now();
                await dbPut("items", item);
                updated++;
            }
            this.state.selectedItemIds.delete(id);
        }
        await this.syncTab1AfterDoneChange();
        this.renderGroupItems();
        this.app.showToast(`Marked ${updated} item(s) as Done`, "success");
        this.app.log(this.id, `Marked ${updated} selected item(s) as Done`);
    },

    async syncTab1AfterDoneChange() {
        const libMod = App.modules.get("library");
        if (libMod && libMod.initialized) {
            await libMod.loadData();
            libMod.scheduleAutoBackup();
        }
    },

    blobToDataUrl(blob) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onloadend = () => resolve(reader.result);
            reader.onerror = reject;
            reader.readAsDataURL(blob);
        });
    },

    async generateVideos() {
        if (this.state.isGenerating) return;
        const root = this.container;
        const itemsToSend = [];

        if (this.state.mode === "group") {
            const chosen = this.getFilteredGroupItems().filter(i => this.state.selectedItemIds.has(i.id));
            if (chosen.length === 0) {
                this.app.showToast("Select at least one item from the group.", "error");
                return;
            }
            for (const item of chosen) {
                let imgData = null;
                if (item.image instanceof Blob) imgData = await this.blobToDataUrl(item.image);
                else if (typeof item.image === "string" && item.image.startsWith("data:")) imgData = item.image;
                itemsToSend.push({ id: item.id, title: item.title || "Untitled", text: item.text || "", imageBase64: imgData });
            }
        } else {
            const prompt = root.querySelector("#gvCustomPromptInput").value.trim();
            if (!prompt && !this.state.customImageDataUrl) {
                this.app.showToast("Enter a prompt or attach an image.", "error");
                return;
            }
            itemsToSend.push({
                id: "",
                title: "custom_gemini_video",
                text: prompt,
                imageBase64: this.state.customImageDataUrl
            });
        }

        this.state.isGenerating = true;
        const genBtn = root.querySelector("#gvGenerateBtn");
        const progBox = root.querySelector("#gvProgressBox");
        genBtn.disabled = true;
        genBtn.textContent = "⏳ Automating Gemini...";
        progBox.style.display = "flex";
        this.updateProgressUI(2, "Starting Gemini Video worker...", `${itemsToSend.length} item(s) queued`);

        try {
            const res = await fetch("/api/gemini/generate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    items: itemsToSend,
                    profileId: this.state.selectedProfileId,
                    rotateProfiles: Boolean(root.querySelector("#gvRotateProfilesChk")?.checked),
                    promptPrefix: root.querySelector("#gvPrefixInput").value.trim(),
                    animationStyle: root.querySelector("#gvAnimationStyleInput").value.trim(),
                    headless: !root.querySelector("#gvVisibleChromeChk").checked
                })
            });
            const data = await res.json();
            if (!res.ok || !data.success) throw new Error(data.error || "Failed to start Gemini automation");
            this.app.log(this.id, `Started Gemini Video job (${itemsToSend.length} item(s))`, { jobId: data.jobId });
            this.pollProgress(data.jobId);
        } catch (err) {
            this.state.isGenerating = false;
            genBtn.disabled = false;
            genBtn.textContent = "✨ Generate Video(s)";
            this.app.log(this.id, `Gemini Video error: ${err.message}`);
            this.app.showToast(err.message, "error");
        }
    },

    pollProgress(jobId) {
        if (this.state.pollTimer) clearInterval(this.state.pollTimer);
        this.state.pollTimer = setInterval(async () => {
            try {
                const res = await fetch(`/api/gemini/progress?jobId=${encodeURIComponent(jobId)}`);
                const prog = await res.json();
                this.updateProgressUI(prog.percent || 0, prog.stage || "Working...", prog.detail || "");

                if (prog.status === "done" || prog.status === "error") {
                    clearInterval(this.state.pollTimer);
                    this.state.pollTimer = null;
                    await this.finishGeneration(prog.status === "done", prog);
                }
            } catch {
                // Transient poll failure
            }
        }, 1500);
    },

    async finishGeneration(ok, prog) {
        this.state.isGenerating = false;
        const genBtn = this.container?.querySelector("#gvGenerateBtn");
        if (genBtn) {
            genBtn.disabled = false;
            genBtn.textContent = "✨ Generate Video(s)";
        }

        if (ok) {
            const autoMark = this.container?.querySelector("#gvAutoMarkDoneChk")?.checked;
            const completedIds = Array.isArray(prog.completedItemIds) ? prog.completedItemIds : [];
            if (autoMark && completedIds.length > 0) {
                for (const id of completedIds) {
                    const item = this.state.items.find(i => i.id === id);
                    if (item && !item.done) {
                        item.done = true;
                        item.updatedAt = Date.now();
                        await dbPut("items", item);
                    }
                }
                const libMod = App.modules.get("library");
                if (libMod && libMod.initialized) {
                    await libMod.loadData();
                    libMod.scheduleAutoBackup();
                }
                this.renderGroupItems();
            }

            this.app.log(this.id, prog.stage || "Video generation complete!", { videos: prog.videos?.length || 0 });
            this.app.showToast(prog.stage || "Video generation complete!", "success");
            await this.loadHistory();
            if (Array.isArray(prog.videos) && prog.videos.length > 0) {
                this.playVideo(prog.videos[prog.videos.length - 1]);
            }
        } else {
            const errMsg = prog.detail || prog.stage || "Gemini automation failed";
            this.app.log(this.id, `Gemini Video failed: ${errMsg}`);
            this.app.showToast(errMsg, "error");
        }
    },

    updateProgressUI(percent, stage, detail) {
        const root = this.container;
        if (!root) return;
        root.querySelector("#gvProgressStage").textContent = stage;
        root.querySelector("#gvProgressPct").textContent = `${Math.min(100, Math.max(0, Math.round(percent)))}%`;
        root.querySelector("#gvProgressFill").style.width = `${Math.min(100, Math.max(0, percent))}%`;
        root.querySelector("#gvProgressDetail").textContent = detail;
    },

    async loadHistory(notify = false) {
        try {
            const res = await fetch("/api/gemini/history");
            const data = await res.json();
            if (data.success && Array.isArray(data.files)) {
                this.state.history = data.files;
                this.renderHistory(data.files);
                if (notify) this.app.showToast(`Loaded ${data.files.length} saved video(s)`, "info");
            }
        } catch {
            // Non-fatal
        }
    },

    renderHistory(files) {
        const list = this.container?.querySelector("#gvHistoryList");
        if (!list) return;

        const valid = new Set((files || []).map(f => f.filename));
        for (const n of [...this.state.selectedVideoFilenames]) {
            if (!valid.has(n)) this.state.selectedVideoFilenames.delete(n);
        }
        this.updateBulkDeleteUI(files);

        if (!files || files.length === 0) {
            list.innerHTML = `<div style="text-align:center; padding:18px; font-size:12.5px; color:var(--text-muted);">No videos saved yet.</div>`;
            return;
        }

        list.innerHTML = "";
        files.forEach(item => {
            const isSel = this.state.selectedVideoFilenames.has(item.filename);
            const isActive = this.state.activeVideo?.filename === item.filename;
            const row = document.createElement("div");
            row.className = `gv-history-item ${isActive ? "active" : ""} ${isSel ? "is-selected" : ""}`;
            const sizeMb = item.size ? `${(item.size / (1024 * 1024)).toFixed(2)} MB` : "";
            row.innerHTML = `
                <input type="checkbox" class="song-select-chk gv-vid-chk" ${isSel ? "checked" : ""}>
                <button type="button" class="song-history-play-btn ${isActive ? "is-active" : ""}" title="Play Video">▶</button>
                <div class="gv-item-info">
                    <div class="gv-item-title" title="${this.escapeHtml(item.filename)}">${this.escapeHtml(item.filename)}</div>
                    <div class="gv-item-prompt">${this.escapeHtml(sizeMb)} ${item.prompt ? `• ${this.escapeHtml(item.prompt)}` : ""}</div>
                </div>
                <div style="display:flex; gap:4px; flex-shrink:0;">
                    <a class="btn btn-sm btn-icon-only" href="${this.escapeHtml(item.url)}?download=1" download="${this.escapeHtml(item.filename)}" title="Download">⬇️</a>
                    <button type="button" class="btn btn-sm btn-icon-only btn-danger gv-vid-del" title="Delete">🗑️</button>
                </div>
            `;
            row.querySelector(".gv-vid-chk").onchange = e => {
                if (e.target.checked) this.state.selectedVideoFilenames.add(item.filename);
                else this.state.selectedVideoFilenames.delete(item.filename);
                row.classList.toggle("is-selected", e.target.checked);
                this.updateBulkDeleteUI(files);
            };
            row.querySelector(".song-history-play-btn").onclick = () => this.playVideo(item);
            row.querySelector(".gv-vid-del").onclick = () => this.deleteVideos([item.filename]);
            list.appendChild(row);
        });
    },

    playVideo(item) {
        this.state.activeVideo = item;
        const stage = this.container?.querySelector("#gvVideoStage");
        const dlBtn = this.container?.querySelector("#gvDownloadActiveBtn");
        if (stage) {
            stage.innerHTML = `<video controls autoplay src="${this.escapeHtml(item.url)}"></video>`;
        }
        if (dlBtn) {
            dlBtn.href = `${item.url}?download=1`;
            dlBtn.download = item.filename;
            dlBtn.style.display = "inline-flex";
        }
        this.renderHistory(this.state.history);
    },

    toggleSelectAllVideos(checked) {
        const files = this.state.history || [];
        if (checked) files.forEach(f => this.state.selectedVideoFilenames.add(f.filename));
        else this.state.selectedVideoFilenames.clear();
        this.renderHistory(files);
    },

    updateBulkDeleteUI(files = this.state.history || []) {
        const root = this.container;
        if (!root) return;
        const count = this.state.selectedVideoFilenames.size;
        const delBtn = root.querySelector("#gvDeleteSelectedBtn");
        const selAll = root.querySelector("#gvSelectAllVideosChk");
        if (delBtn) {
            delBtn.style.display = count > 0 ? "inline-flex" : "none";
            delBtn.textContent = `🗑️ Delete Selected (${count})`;
        }
        if (selAll) {
            selAll.disabled = files.length === 0;
            selAll.checked = files.length > 0 && count === files.length;
            selAll.indeterminate = count > 0 && count < files.length;
        }
    },

    async deleteSelectedVideos() {
        const filenames = [...this.state.selectedVideoFilenames];
        if (!filenames.length) return;
        if (!confirm(`Delete ${filenames.length} selected video(s) from disk?`)) return;
        await this.deleteVideos(filenames);
    },

    async deleteVideos(filenames) {
        try {
            const res = await fetch("/api/gemini/delete", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ filenames })
            });
            const data = await res.json();
            if (!res.ok || !data.success) throw new Error(data.error || "Delete failed");
            if (this.state.activeVideo && filenames.includes(this.state.activeVideo.filename)) {
                this.state.activeVideo = null;
                this.container.querySelector("#gvVideoStage").innerHTML = `<span>Generated .mp4 videos will play here</span>`;
                this.container.querySelector("#gvDownloadActiveBtn").style.display = "none";
            }
            this.state.selectedVideoFilenames.clear();
            this.app.showToast(`Deleted ${data.deletedCount ?? filenames.length} video(s)`, "success");
            await this.loadHistory();
        } catch (err) {
            this.app.showToast(`Delete failed: ${err.message}`, "error");
        }
    },

    async openVideosFolder() {
        try {
            await fetch("/api/open-folder", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ folder: "videos" })
            });
        } catch {
            // Non-fatal
        }
    },

    escapeHtml(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }
};
