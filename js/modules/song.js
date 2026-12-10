/**
 * Offline Song Generator Module
 * Reuses local ComfyUI ACE-Step 1.5 models to generate full songs from lyrics + style tags.
 */

import { App } from "../app.js?v=48";

const STYLE_PRESETS = [
    { label: "Pop", tags: "upbeat pop, catchy synth, crisp drums, melodic vocals" },
    { label: "Hindi Bollywood", tags: "bollywood romantic, acoustic guitar, bansuri flute, warm vocals, tabla" },
    { label: "Punjabi Beat", tags: "punjabi pop, dhol beat, energetic bass, male vocals" },
    { label: "Lo-Fi Chill", tags: "lofi chillhop, mellow electric piano, soft vinyl crackle, dreamy vocals" },
    { label: "Rock", tags: "energetic pop rock, electric guitar, driving drums, powerful vocals" },
    { label: "Acoustic", tags: "acoustic folk, fingerpicked guitar, warm intimate vocals" }
];

export const SongModule = {
    id: "song",
    name: "Song Generator",
    icon: "🎵",

    state: {
        engineAvailable: false,
        engineDetail: "Checking ComfyUI ACE-Step 1.5...",
        isGenerating: false,
        history: [],
        activeFilename: null,
        currentSong: null,
        selectedFilenames: new Set(),
        pollTimer: null
    },

    async init(container, app) {
        this.container = container;
        this.app = app;
        this.render();
        this.bindEvents();
        await Promise.all([this.checkConfig(), this.loadHistory()]);
    },

    async onActivate() {
        await this.loadHistory();
    },

    render() {
        this.container.innerHTML = `
            <div class="song-scroll-shell">
                <div class="song-container">
                    <div class="song-header">
                        <div>
                            <h2><span>🎵</span> Offline Song Generator</h2>
                            <p>Generate full songs with vocals & music completely offline from lyrics using your local <code>ACE-Step 1.5</code> models.</p>
                        </div>
                        <div class="song-engine-pill" id="songEnginePill">
                            <span class="song-engine-dot" id="songEngineDot"></span>
                            <span id="songEngineLabel">Checking local models...</span>
                        </div>
                    </div>

                    <div class="song-grid">
                        <!-- LEFT: Lyrics & Song Parameters -->
                        <div class="song-card">
                            <div class="song-card-title">
                                <h3><span>✍️</span> Lyrics & Style</h3>
                                <button type="button" class="btn btn-sm" id="songSampleBtn">📋 Sample Lyrics</button>
                            </div>

                            <div class="form-group">
                                <label class="form-label" for="songTitleInput">Song Title / Filename (Optional)</label>
                                <input type="text" id="songTitleInput" class="form-input" placeholder="e.g. midnight_rain">
                            </div>

                            <div class="form-group">
                                <label class="form-label" for="songTagsInput">Style / Genre Tags</label>
                                <input type="text" id="songTagsInput" class="form-input" value="upbeat pop, catchy synth, crisp drums, melodic vocals" placeholder="e.g. upbeat pop, female vocals, piano, 120 bpm">
                                <div class="song-presets-row" style="margin-top:6px;">
                                    ${STYLE_PRESETS.map(p => `<button type="button" class="song-chip-btn" data-style-tags="${this.escapeHtml(p.tags)}">${this.escapeHtml(p.label)}</button>`).join("")}
                                </div>
                            </div>

                            <div class="form-group">
                                <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:6px;">
                                    <label class="form-label" for="songLyricsInput" style="margin:0;">Lyrics</label>
                                    <div class="song-presets-row">
                                        ${["[Verse]", "[Chorus]", "[Bridge]", "[Outro]", "[Instrumental]"].map(tag => `<button type="button" class="song-chip-btn" data-insert-tag="${tag}">${tag}</button>`).join("")}
                                    </div>
                                </div>
                                <textarea id="songLyricsInput" class="song-lyrics-textarea" placeholder="[Verse]&#10;Walking under neon lights tonight&#10;Everything is feeling right...&#10;&#10;[Chorus]&#10;We are shining like the stars above..."></textarea>
                            </div>

                            <div class="song-options-grid">
                                <div class="form-group">
                                    <label class="form-label" for="songModelSelect">Model</label>
                                    <select id="songModelSelect" class="form-select">
                                        <option value="turbo" selected>ACE-Step 1.5 Turbo (Fast • 8 steps)</option>
                                        <option value="sft">ACE-Step 1.5 SFT (Quality • 28 steps)</option>
                                    </select>
                                </div>
                                <div class="form-group">
                                    <label class="form-label" for="songLangSelect">Language</label>
                                    <select id="songLangSelect" class="form-select">
                                        <option value="en" selected>English (en)</option>
                                        <option value="hi">Hindi (hi)</option>
                                        <option value="pa">Punjabi (pa)</option>
                                        <option value="es">Spanish (es)</option>
                                        <option value="fr">French (fr)</option>
                                        <option value="ja">Japanese (ja)</option>
                                        <option value="ko">Korean (ko)</option>
                                        <option value="zh">Chinese (zh)</option>
                                        <option value="unknown">Auto / Instrumental</option>
                                    </select>
                                </div>
                                <div class="form-group">
                                    <label class="form-label" for="songDurationInput">Duration (sec)</label>
                                    <input type="number" id="songDurationInput" class="form-input" value="30" min="10" max="240" step="5">
                                </div>
                                <div class="form-group">
                                    <label class="form-label" for="songBpmInput">BPM</label>
                                    <input type="number" id="songBpmInput" class="form-input" value="120" min="40" max="240">
                                </div>
                                <div class="form-group">
                                    <label class="form-label" for="songKeySelect">Key / Scale</label>
                                    <select id="songKeySelect" class="form-select">
                                        <option value="C major" selected>C major</option>
                                        <option value="C minor">C minor</option>
                                        <option value="D major">D major</option>
                                        <option value="D minor">D minor</option>
                                        <option value="E minor">E minor</option>
                                        <option value="F major">F major</option>
                                        <option value="G major">G major</option>
                                        <option value="A minor">A minor</option>
                                        <option value="A major">A major</option>
                                    </select>
                                </div>
                                <div class="form-group">
                                    <label class="form-label" for="songSeedInput">Seed (0 = Random)</label>
                                    <input type="number" id="songSeedInput" class="form-input" value="0" min="0">
                                </div>
                            </div>

                            <div id="songMissingBanner" style="display:none; background:rgba(245,158,11,0.1); border:1px solid rgba(245,158,11,0.35); border-radius:var(--radius-md); padding:10px 12px; font-size:12.5px; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap;">
                                <span id="songMissingText">Some ACE-Step 1.5 model files are missing.</span>
                                <button type="button" class="btn btn-sm btn-primary" id="songDownloadModelsBtn">⬇️ Download Missing Models</button>
                            </div>

                            <label style="display:flex; align-items:center; gap:8px; font-size:12.5px; font-weight:600; color:var(--text-primary); cursor:pointer;">
                                <input type="checkbox" id="songAutoDownloadChk">
                                <span>⬇️ Auto-download missing AI models from HuggingFace if not present on system</span>
                            </label>

                            <div id="songProgressBox" class="song-progress-box" style="display:none;">
                                <div class="song-progress-head">
                                    <span id="songProgressStage">Starting...</span>
                                    <span id="songProgressPct">0%</span>
                                </div>
                                <div class="song-progress-track">
                                    <div class="song-progress-fill" id="songProgressFill"></div>
                                </div>
                                <div id="songProgressDetail" style="font-size:11.5px; color:var(--text-muted);"></div>
                            </div>

                            <div style="display:flex; justify-content:space-between; align-items:center; gap:10px;">
                                <button type="button" class="btn btn-primary" id="songGenerateBtn">🎵 Generate Song</button>
                                <button type="button" class="btn btn-sm" id="songOpenFolderBtn">📁 Open songs/ Folder</button>
                            </div>
                        </div>

                        <!-- RIGHT: Player & Saved Songs History -->
                        <div class="song-card">
                            <div class="song-card-title">
                                <h3><span>🎧</span> Player & Saved Songs</h3>
                            </div>

                            <div class="song-player-box">
                                <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                                    <div style="min-width:0;">
                                        <div id="songActiveTitle" style="font-weight:700; font-size:13.5px; color:var(--text-primary); white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">No song selected</div>
                                        <div id="songActiveMeta" style="font-size:11.5px; color:var(--text-muted);">Generate a song or pick one below</div>
                                    </div>
                                </div>
                                <audio id="songAudioPlayer" controls></audio>
                                <div id="songPlayerActions" style="display:none; gap:8px; flex-wrap:wrap;">
                                    <a class="btn btn-sm btn-primary" id="songDownloadActiveBtn" download>⬇️ Download</a>
                                </div>
                            </div>

                            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
                                <span style="font-size:12.5px; font-weight:700; color:var(--text-secondary);">Saved Songs (<code>songs/</code>)</span>
                                <div style="display:flex; align-items:center; gap:8px;">
                                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:11.5px; font-weight:600; color:var(--text-secondary); cursor:pointer;">
                                        <input type="checkbox" id="songSelectAllChk">
                                        <span>Select All</span>
                                    </label>
                                    <button type="button" class="btn btn-sm btn-danger" id="songDeleteSelectedBtn" style="display:none; padding:2px 8px; font-size:11.5px;">🗑️ Delete Selected (0)</button>
                                    <button type="button" class="btn btn-sm" id="songRefreshHistoryBtn" style="padding:2px 8px; font-size:11.5px;">🔄 Refresh</button>
                                </div>
                            </div>

                            <div class="song-history-list" id="songHistoryList">
                                <div style="text-align:center; padding:20px; font-size:12.5px; color:var(--text-muted);">No songs generated yet.</div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        `;
    },

    bindEvents() {
        const root = this.container;
        root.querySelectorAll("[data-style-tags]").forEach(btn => {
            btn.onclick = () => {
                root.querySelector("#songTagsInput").value = btn.dataset.styleTags || "";
            };
        });

        root.querySelectorAll("[data-insert-tag]").forEach(btn => {
            btn.onclick = () => {
                const ta = root.querySelector("#songLyricsInput");
                const tag = btn.dataset.insertTag;
                const prefix = ta.value && !ta.value.endsWith("\n") ? "\n\n" : "";
                ta.value += `${prefix}${tag}\n`;
                ta.focus();
            };
        });

        root.querySelector("#songSampleBtn").onclick = () => {
            root.querySelector("#songTitleInput").value = "neon_sky";
            root.querySelector("#songTagsInput").value = "upbeat synthpop, female vocals, bright drums, warm bass";
            root.querySelector("#songLyricsInput").value =
                "[Verse]\nCity lights are glowing in the rain\nEvery heartbeat calling out your name\n\n[Chorus]\nDancing underneath the neon sky\nTonight we're never gonna say goodbye";
        };

        root.querySelector("#songGenerateBtn").onclick = () => this.generateSong();
        root.querySelector("#songDownloadModelsBtn").onclick = () => this.downloadMissingModels();
        root.querySelector("#songAutoDownloadChk").onchange = e => {
            localStorage.setItem("panda_studio_song_auto_download", e.target.checked ? "1" : "0");
        };
        root.querySelector("#songOpenFolderBtn").onclick = () => this.openSongsFolder();
        root.querySelector("#songRefreshHistoryBtn").onclick = () => this.loadHistory(true);
        root.querySelector("#songSelectAllChk").onchange = e => this.toggleSelectAll(e.target.checked);
        root.querySelector("#songDeleteSelectedBtn").onclick = () => this.deleteSelected();

        root.querySelector("#songAudioPlayer").addEventListener("ended", () => {
            this.state.activeFilename = null;
            this.renderHistory(this.state.history);
        });
    },

    async checkConfig() {
        try {
            const res = await fetch("/api/song/config");
            const data = await res.json();
            const dot = this.container.querySelector("#songEngineDot");
            const label = this.container.querySelector("#songEngineLabel");
            const autoChk = this.container.querySelector("#songAutoDownloadChk");
            const missingBanner = this.container.querySelector("#songMissingBanner");
            const missingText = this.container.querySelector("#songMissingText");

            const savedPref = localStorage.getItem("panda_studio_song_auto_download");
            if (autoChk) {
                autoChk.checked = savedPref !== null ? savedPref === "1" : !!data.autoDownloadDefault;
            }

            this.state.engineAvailable = !!data.available;
            if (dot) dot.classList.toggle("ready", !!data.available);
            if (label) {
                label.textContent = data.available
                    ? "ACE-Step 1.5 Ready (Local GPU)"
                    : (data.error || "ComfyUI ACE-Step 1.5 not configured");
            }
            if (missingBanner && missingText) {
                const missing = Array.isArray(data.missingModels) ? data.missingModels : [];
                if (missing.length > 0 && data.envAvailable) {
                    missingBanner.style.display = "flex";
                    missingText.textContent = `Missing ${missing.length} model(s): ${missing.map(m => `${m.filename} (${m.sizeLabel})`).join(", ")}`;
                } else {
                    missingBanner.style.display = "none";
                }
            }
        } catch {
            const label = this.container?.querySelector("#songEngineLabel");
            if (label) label.textContent = "Server offline";
        }
    },

    async downloadMissingModels() {
        const root = this.container;
        const dlBtn = root.querySelector("#songDownloadModelsBtn");
        const progBox = root.querySelector("#songProgressBox");
        const model = root.querySelector("#songModelSelect")?.value || "turbo";
        if (dlBtn) dlBtn.disabled = true;
        if (progBox) progBox.style.display = "flex";
        this.updateProgressUI(1, "Starting HuggingFace model download...", "");

        try {
            const res = await fetch("/api/song/download-models", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ model })
            });
            const data = await res.json();
            if (!res.ok || !data.success) throw new Error(data.error || "Download failed");
            if (data.alreadyPresent) {
                this.app.showToast("All required models are already present!", "success");
                if (dlBtn) dlBtn.disabled = false;
                await this.checkConfig();
                return;
            }
            this.pollDownloadProgress(data.jobId);
        } catch (err) {
            if (dlBtn) dlBtn.disabled = false;
            this.app.showToast(err.message, "error");
        }
    },

    pollDownloadProgress(jobId) {
        if (this.state.pollTimer) clearInterval(this.state.pollTimer);
        this.state.pollTimer = setInterval(async () => {
            try {
                const res = await fetch(`/api/song/progress?jobId=${encodeURIComponent(jobId)}`);
                const prog = await res.json();
                this.updateProgressUI(prog.percent || 0, prog.stage || "Downloading...", prog.detail || "");
                if (prog.status === "done" || prog.status === "error") {
                    clearInterval(this.state.pollTimer);
                    this.state.pollTimer = null;
                    const dlBtn = this.container?.querySelector("#songDownloadModelsBtn");
                    if (dlBtn) dlBtn.disabled = false;
                    if (prog.status === "done") {
                        this.app.showToast("All required AI models downloaded!", "success");
                        await this.checkConfig();
                    } else {
                        this.app.showToast(`Model download failed: ${prog.detail}`, "error");
                    }
                }
            } catch {
                // Transient poll failure
            }
        }, 1000);
    },

    async generateSong() {
        if (this.state.isGenerating) return;
        const root = this.container;
        const lyrics = root.querySelector("#songLyricsInput").value.trim();
        const tags = root.querySelector("#songTagsInput").value.trim();
        if (!lyrics && !tags) {
            this.app.showToast("Please enter lyrics or style tags.", "error");
            return;
        }

        const payload = {
            title: root.querySelector("#songTitleInput").value.trim(),
            tags: tags || "pop, melodic",
            lyrics: lyrics || "[Instrumental]",
            model: root.querySelector("#songModelSelect").value,
            language: root.querySelector("#songLangSelect").value,
            duration: Number(root.querySelector("#songDurationInput").value) || 30,
            bpm: Number(root.querySelector("#songBpmInput").value) || 120,
            keyscale: root.querySelector("#songKeySelect").value,
            seed: Number(root.querySelector("#songSeedInput").value) || 0,
            autoDownload: Boolean(root.querySelector("#songAutoDownloadChk")?.checked)
        };

        this.state.isGenerating = true;
        const genBtn = root.querySelector("#songGenerateBtn");
        const progBox = root.querySelector("#songProgressBox");
        genBtn.disabled = true;
        genBtn.textContent = "⏳ Generating Song...";
        progBox.style.display = "flex";
        this.updateProgressUI(2, "Starting ACE-Step 1.5 worker...", "");

        try {
            const res = await fetch("/api/song/generate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            const data = await res.json();
            if (!res.ok || !data.success) {
                throw new Error(data.error || "Failed to start song generation");
            }

            this.app.log(this.id, "Started offline song generation", { jobId: data.jobId, model: payload.model, duration: payload.duration });
            this.pollProgress(data.jobId);
        } catch (err) {
            this.state.isGenerating = false;
            genBtn.disabled = false;
            genBtn.textContent = "🎵 Generate Song";
            this.app.showToast(err.message, "error");
        }
    },

    pollProgress(jobId) {
        if (this.state.pollTimer) clearInterval(this.state.pollTimer);
        this.state.pollTimer = setInterval(async () => {
            try {
                const res = await fetch(`/api/song/progress?jobId=${encodeURIComponent(jobId)}`);
                const prog = await res.json();
                this.updateProgressUI(prog.percent || 0, prog.stage || "Working...", prog.detail || "");

                if (prog.status === "done") {
                    clearInterval(this.state.pollTimer);
                    this.state.pollTimer = null;
                    this.finishGeneration(true, prog);
                } else if (prog.status === "error") {
                    clearInterval(this.state.pollTimer);
                    this.state.pollTimer = null;
                    this.finishGeneration(false, prog);
                }
            } catch {
                // Transient poll failure
            }
        }, 1200);
    },

    async finishGeneration(ok, prog) {
        this.state.isGenerating = false;
        const genBtn = this.container?.querySelector("#songGenerateBtn");
        if (genBtn) {
            genBtn.disabled = false;
            genBtn.textContent = "🎵 Generate Song";
        }

        if (ok) {
            this.app.showToast(`Song ready: ${prog.filename}`, "success");
            this.app.log(this.id, `Generated song: ${prog.filename}`);
            await this.loadHistory();
            const item = (this.state.history || []).find(f => f.filename === prog.filename);
            if (item) this.playSong(item);
        } else {
            this.app.showToast(`Song failed: ${prog.detail || prog.stage}`, "error");
            this.app.log(this.id, `Song generation failed: ${prog.detail || prog.stage}`);
        }
    },

    updateProgressUI(percent, stage, detail) {
        const root = this.container;
        if (!root) return;
        const stageEl = root.querySelector("#songProgressStage");
        const pctEl = root.querySelector("#songProgressPct");
        const fillEl = root.querySelector("#songProgressFill");
        const detailEl = root.querySelector("#songProgressDetail");
        if (stageEl) stageEl.textContent = stage;
        if (pctEl) pctEl.textContent = `${Math.min(100, Math.max(0, Math.round(percent)))}%`;
        if (fillEl) fillEl.style.width = `${Math.min(100, Math.max(0, percent))}%`;
        if (detailEl) detailEl.textContent = detail;
    },

    async loadHistory(notify = false) {
        try {
            const res = await fetch("/api/song/history");
            const data = await res.json();
            if (data.success && Array.isArray(data.files)) {
                this.state.history = data.files;
                this.renderHistory(data.files);
                if (notify) this.app.showToast(`Loaded ${data.files.length} saved song(s)`, "info");
            }
        } catch {
            // Non-fatal
        }
    },

    renderHistory(files) {
        const list = this.container?.querySelector("#songHistoryList");
        if (!list) return;

        const validSet = new Set((files || []).map(f => f.filename));
        for (const name of [...this.state.selectedFilenames]) {
            if (!validSet.has(name)) this.state.selectedFilenames.delete(name);
        }
        this.updateBulkDeleteUI(files);

        if (!files || files.length === 0) {
            list.innerHTML = `<div style="text-align:center; padding:20px; font-size:12.5px; color:var(--text-muted);">No songs generated yet.</div>`;
            return;
        }

        list.innerHTML = "";
        files.forEach(item => {
            const isSelected = this.state.selectedFilenames.has(item.filename);
            const isPlaying = this.state.activeFilename === item.filename;
            const el = document.createElement("div");
            el.className = `song-history-item ${isPlaying ? "playing" : ""} ${isSelected ? "is-selected" : ""}`;
            const sizeMb = item.size ? (item.size / (1024 * 1024)).toFixed(2) + " MB" : "";
            const metaLine = [
                item.duration ? `${item.duration}s` : "",
                item.bpm ? `${item.bpm} BPM` : "",
                item.model ? item.model.toUpperCase() : "",
                sizeMb
            ].filter(Boolean).join(" • ");

            el.innerHTML = `
                <input type="checkbox" class="song-select-chk" ${isSelected ? "checked" : ""} title="Select for bulk delete">
                <button type="button" class="song-history-play-btn ${isPlaying ? "is-active" : ""}" title="Play / Pause">${isPlaying ? "⏸" : "▶"}</button>
                <div class="song-history-info">
                    <div class="song-history-title" title="${this.escapeHtml(item.filename)}">${this.escapeHtml(item.filename)}</div>
                    <div class="song-history-meta" title="${this.escapeHtml(item.tags || "")}">${this.escapeHtml(metaLine)}</div>
                </div>
                <div style="display:flex; gap:4px; flex-shrink:0;">
                    <a class="btn btn-sm btn-icon-only" href="${this.escapeHtml(item.url)}?download=1" download="${this.escapeHtml(item.filename)}" title="Download">⬇️</a>
                    <button type="button" class="btn btn-sm btn-icon-only btn-danger song-del-btn" title="Delete">🗑️</button>
                </div>
            `;

            el.querySelector(".song-select-chk").onchange = e => {
                e.stopPropagation();
                if (e.target.checked) this.state.selectedFilenames.add(item.filename);
                else this.state.selectedFilenames.delete(item.filename);
                el.classList.toggle("is-selected", e.target.checked);
                this.updateBulkDeleteUI(files);
            };
            el.querySelector(".song-history-play-btn").onclick = () => this.togglePlay(item);
            el.querySelector(".song-del-btn").onclick = () => this.deleteSong(item.filename);
            list.appendChild(el);
        });
    },

    togglePlay(item) {
        const player = this.container.querySelector("#songAudioPlayer");
        if (this.state.activeFilename === item.filename && !player.paused) {
            player.pause();
            this.state.activeFilename = null;
            this.renderHistory(this.state.history);
        } else {
            this.playSong(item);
        }
    },

    playSong(item) {
        const player = this.container.querySelector("#songAudioPlayer");
        this.state.currentSong = item;
        this.state.activeFilename = item.filename;
        this.container.querySelector("#songActiveTitle").textContent = item.filename;
        this.container.querySelector("#songActiveMeta").textContent = item.tags || "Generated offline with ACE-Step 1.5";
        const dl = this.container.querySelector("#songDownloadActiveBtn");
        dl.href = `${item.url}?download=1`;
        dl.download = item.filename;
        this.container.querySelector("#songPlayerActions").style.display = "flex";
        player.src = item.url;
        player.play().catch(() => {});
        this.renderHistory(this.state.history);
    },

    toggleSelectAll(checked) {
        const files = this.state.history || [];
        if (checked) files.forEach(f => this.state.selectedFilenames.add(f.filename));
        else this.state.selectedFilenames.clear();
        this.renderHistory(files);
    },

    updateBulkDeleteUI(files = this.state.history || []) {
        const root = this.container;
        if (!root) return;
        const count = this.state.selectedFilenames.size;
        const delBtn = root.querySelector("#songDeleteSelectedBtn");
        const selAll = root.querySelector("#songSelectAllChk");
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

    async deleteSong(filename) {
        if (!confirm(`Delete "${filename}" from disk?`)) return;
        await this.performDelete([filename]);
    },

    async deleteSelected() {
        const filenames = [...this.state.selectedFilenames];
        if (!filenames.length) return;
        if (!confirm(`Delete ${filenames.length} selected song(s) from disk?`)) return;
        await this.performDelete(filenames);
    },

    async performDelete(filenames) {
        try {
            const res = await fetch("/api/song/delete", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ filenames })
            });
            const data = await res.json();
            if (!res.ok || !data.success) throw new Error(data.error || "Delete failed");

            if (this.state.currentSong && filenames.includes(this.state.currentSong.filename)) {
                const player = this.container.querySelector("#songAudioPlayer");
                player.pause();
                player.src = "";
                this.state.currentSong = null;
                this.state.activeFilename = null;
                this.container.querySelector("#songActiveTitle").textContent = "No song selected";
                this.container.querySelector("#songActiveMeta").textContent = "Generate a song or pick one below";
                this.container.querySelector("#songPlayerActions").style.display = "none";
            }

            this.state.selectedFilenames.clear();
            this.app.showToast(`Deleted ${data.deletedCount ?? filenames.length} song(s)`, "success");
            await this.loadHistory();
        } catch (err) {
            this.app.showToast(`Delete failed: ${err.message}`, "error");
        }
    },

    async openSongsFolder() {
        try {
            await fetch("/api/open-folder", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ folder: "songs" })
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
