/**
 * YT Info Module
 * Fetches YouTube video & channel details via YouTube Data API v3 (or public fallback)
 * and renders a rich metadata dashboard.
 */

import { App } from "../app.js?v=48";

const YT_HISTORY_KEY = "panda_studio_yt_history";

export const YtInfoModule = {
    id: "yt-info",
    name: "YT Info",
    icon: "📺",

    state: {
        hasApiKey: false,
        maskedKey: "",
        apiDrawerOpen: false,
        loading: false,
        result: null,
        selectedThumbKey: "maxres",
        showPlayer: false,
        showRawJson: false,
        history: []
    },

    init(container, app) {
        this.container = container;
        this.app = app;
        this.loadHistory();
        this.render();
        this.bindEvents();
        this.loadApiConfig();
    },

    loadHistory() {
        try {
            const raw = localStorage.getItem(YT_HISTORY_KEY);
            const parsed = raw ? JSON.parse(raw) : [];
            this.state.history = Array.isArray(parsed) ? parsed.slice(0, 8) : [];
        } catch {
            this.state.history = [];
        }
    },

    saveToHistory(video) {
        if (!video || !video.id) return;
        const entry = {
            id: video.id,
            title: video.title || video.id,
            url: video.watchUrl || `https://www.youtube.com/watch?v=${video.id}`
        };
        const next = [entry, ...this.state.history.filter(h => h.id !== entry.id)].slice(0, 8);
        this.state.history = next;
        localStorage.setItem(YT_HISTORY_KEY, JSON.stringify(next));
        this.renderHistoryBar();
    },

    async loadApiConfig() {
        try {
            const res = await fetch("/api/yt/config");
            const data = await res.json();
            if (data.success) {
                this.state.hasApiKey = !!data.hasApiKey;
                this.state.maskedKey = data.maskedKey || "";
                this.updateApiStatusUI();
            }
        } catch {
            // Non-fatal
        }
    },

    render() {
        this.container.innerHTML = `
            <div class="yt-scroll-shell">
                <div class="yt-container">
                    <div class="yt-header">
                        <div>
                            <h2><span>📺</span> YouTube Video Info</h2>
                            <p>Paste any YouTube video URL, Shorts link, or Video ID to inspect full video, channel, thumbnail, tags, and API statistics.</p>
                        </div>
                        <button type="button" class="yt-api-status-btn" id="ytApiToggleBtn" title="Configure YouTube Data API v3 Key">
                            <span class="yt-api-dot" id="ytApiDot"></span>
                            <span id="ytApiStatusLabel">Checking API key...</span>
                            <span style="opacity:0.65;">⚙️</span>
                        </button>
                    </div>

                    <div class="yt-search-card">
                        <div class="yt-url-row">
                            <div class="yt-url-input-wrap">
                                <span class="yt-url-icon">🔗</span>
                                <input type="text" id="ytUrlInput" class="yt-url-input" placeholder="https://www.youtube.com/watch?v=... or https://youtu.be/... or Video ID" autocomplete="off">
                            </div>
                            <button type="button" class="btn btn-primary" id="ytFetchBtn">🔍 Fetch Video Info</button>
                            <button type="button" class="btn btn-sm" id="ytPasteBtn" title="Paste URL from clipboard">📋 Paste</button>
                            <button type="button" class="btn btn-sm" id="ytClearBtn">Clear</button>
                        </div>

                        <div class="yt-api-drawer" id="ytApiDrawer" style="display:none;">
                            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
                                <strong style="font-size:12.5px; color:var(--text-primary);">🔑 YouTube Data API v3 Key</strong>
                                <a href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" target="_blank" rel="noopener noreferrer" style="font-size:12px; color:var(--primary);">Get free API key ↗</a>
                            </div>
                            <div class="yt-api-drawer-row">
                                <input type="password" id="ytApiKeyInput" class="form-input" style="flex:1; min-width:220px;" placeholder="Paste AIza... YouTube Data API v3 key">
                                <button type="button" class="btn btn-sm btn-primary" id="ytSaveApiKeyBtn">💾 Save Key</button>
                                <button type="button" class="btn btn-sm" id="ytRemoveApiKeyBtn">Remove Key</button>
                            </div>
                            <div class="form-hint" id="ytApiKeyHint">Saved locally in <code>config.json</code> on your machine. Without a key, public metadata fallback is used automatically.</div>
                        </div>

                        <div class="yt-history-row" id="ytHistoryRow" style="display:none;"></div>
                    </div>

                    <div id="ytResultArea">
                        <div class="yt-empty-state">
                            <div class="yt-empty-icon">🎬</div>
                            <h3>Ready to Inspect a YouTube Video</h3>
                            <p>Enter a YouTube link above and press <strong>Fetch Video Info</strong> (or hit <code>Enter</code>).</p>
                        </div>
                    </div>
                </div>
            </div>
        `;
        this.renderHistoryBar();
        this.updateApiStatusUI();
    },

    bindEvents() {
        const root = this.container;
        const urlInput = root.querySelector("#ytUrlInput");
        const fetchBtn = root.querySelector("#ytFetchBtn");
        const pasteBtn = root.querySelector("#ytPasteBtn");
        const clearBtn = root.querySelector("#ytClearBtn");
        const apiToggleBtn = root.querySelector("#ytApiToggleBtn");
        const saveKeyBtn = root.querySelector("#ytSaveApiKeyBtn");
        const removeKeyBtn = root.querySelector("#ytRemoveApiKeyBtn");

        fetchBtn.onclick = () => this.fetchVideoInfo();
        urlInput.addEventListener("keydown", e => {
            if (e.key === "Enter") {
                e.preventDefault();
                this.fetchVideoInfo();
            }
        });

        pasteBtn.onclick = async () => {
            try {
                const clip = await navigator.clipboard.readText();
                if (clip && clip.trim()) {
                    urlInput.value = clip.trim();
                    this.fetchVideoInfo();
                } else {
                    this.app.showToast("Clipboard is empty.", "info");
                }
            } catch {
                urlInput.focus();
                this.app.showToast("Paste into the URL box (clipboard permission unavailable).", "info");
            }
        };

        clearBtn.onclick = () => {
            urlInput.value = "";
            this.state.result = null;
            this.state.showPlayer = false;
            this.state.showRawJson = false;
            this.renderResultArea();
            urlInput.focus();
        };

        apiToggleBtn.onclick = () => {
            this.state.apiDrawerOpen = !this.state.apiDrawerOpen;
            const drawer = root.querySelector("#ytApiDrawer");
            if (drawer) drawer.style.display = this.state.apiDrawerOpen ? "flex" : "none";
        };

        saveKeyBtn.onclick = () => this.saveApiKey();
        removeKeyBtn.onclick = () => this.saveApiKey("");
    },

    updateApiStatusUI() {
        const dot = this.container?.querySelector("#ytApiDot");
        const label = this.container?.querySelector("#ytApiStatusLabel");
        const hint = this.container?.querySelector("#ytApiKeyHint");
        if (!dot || !label) return;

        if (this.state.hasApiKey) {
            dot.classList.add("connected");
            label.textContent = `YT API v3 Connected (${this.state.maskedKey})`;
            if (hint) hint.innerHTML = `Active key: <code>${this.escapeHtml(this.state.maskedKey)}</code> stored in <code>config.json</code>.`;
        } else {
            dot.classList.remove("connected");
            label.textContent = "Public Fallback (Add API Key)";
            if (hint) hint.innerHTML = `Saved locally in <code>config.json</code> on your machine. Without a key, public metadata fallback is used automatically.`;
        }
    },

    async saveApiKey(overrideKey) {
        const input = this.container.querySelector("#ytApiKeyInput");
        const apiKey = overrideKey !== undefined ? overrideKey : (input?.value || "").trim();

        try {
            const res = await fetch("/api/yt/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ apiKey })
            });
            const data = await res.json();
            if (!data.success) throw new Error(data.error || "Failed to save API key");

            this.state.hasApiKey = !!data.hasApiKey;
            this.state.maskedKey = data.maskedKey || "";
            if (input) input.value = "";
            this.updateApiStatusUI();
            this.app.showToast(apiKey ? "YouTube Data API v3 key saved!" : "YouTube API key removed.", "success");
            this.app.log(this.id, apiKey ? "Saved YouTube Data API v3 key" : "Removed YouTube Data API v3 key");
        } catch (err) {
            this.app.showToast(err.message, "error");
        }
    },

    renderHistoryBar() {
        const row = this.container?.querySelector("#ytHistoryRow");
        if (!row) return;
        if (!this.state.history.length) {
            row.style.display = "none";
            return;
        }
        row.style.display = "flex";
        row.innerHTML = `<span class="yt-history-label">Recent:</span>`;
        this.state.history.forEach(item => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "yt-history-chip";
            btn.title = item.title;
            btn.textContent = `▶ ${item.title}`;
            btn.onclick = () => {
                const input = this.container.querySelector("#ytUrlInput");
                if (input) input.value = item.url;
                this.fetchVideoInfo();
            };
            row.appendChild(btn);
        });
    },

    async fetchVideoInfo() {
        const urlInput = this.container.querySelector("#ytUrlInput");
        const fetchBtn = this.container.querySelector("#ytFetchBtn");
        const url = (urlInput?.value || "").trim();

        if (!url) {
            this.app.showToast("Please enter a YouTube video URL or ID.", "error");
            urlInput?.focus();
            return;
        }

        this.state.loading = true;
        this.state.showPlayer = false;
        this.state.showRawJson = false;
        if (fetchBtn) {
            fetchBtn.disabled = true;
            fetchBtn.textContent = "⏳ Fetching...";
        }

        const resultArea = this.container.querySelector("#ytResultArea");
        if (resultArea) {
            resultArea.innerHTML = `
                <div class="yt-empty-state">
                    <div class="yt-empty-icon">⏳</div>
                    <h3>Fetching Video Details...</h3>
                    <p>Querying YouTube metadata for <code>${this.escapeHtml(url)}</code></p>
                </div>
            `;
        }

        try {
            const res = await fetch("/api/yt/info", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ url })
            });
            const data = await res.json();
            if (!res.ok || !data.success) {
                throw new Error(data.error || `HTTP ${res.status}`);
            }

            this.state.result = data;
            const thumbs = data.video?.thumbnails || {};
            this.state.selectedThumbKey =
                thumbs.maxres ? "maxres" :
                thumbs.standard ? "standard" :
                thumbs.high ? "high" :
                thumbs.medium ? "medium" : "default";

            this.saveToHistory(data.video);
            this.renderResultArea();
            this.app.log(this.id, `Fetched YT info: ${data.video?.title || data.video?.id}`, {
                id: data.video?.id,
                source: data.source
            });
            this.app.showToast("Video details loaded!", "success");
        } catch (err) {
            if (resultArea) {
                resultArea.innerHTML = `
                    <div class="yt-empty-state" style="border-color:rgba(239,68,68,0.4);">
                        <div class="yt-empty-icon">⚠️</div>
                        <h3>Could Not Fetch Video Info</h3>
                        <p style="color:#ef4444; font-weight:600;">${this.escapeHtml(err.message)}</p>
                    </div>
                `;
            }
            this.app.showToast(err.message, "error");
            this.app.log(this.id, `YT Info error: ${err.message}`, { url });
        } finally {
            this.state.loading = false;
            if (fetchBtn) {
                fetchBtn.disabled = false;
                fetchBtn.textContent = "🔍 Fetch Video Info";
            }
        }
    },

    renderResultArea() {
        const resultArea = this.container?.querySelector("#ytResultArea");
        if (!resultArea) return;

        if (!this.state.result) {
            resultArea.innerHTML = `
                <div class="yt-empty-state">
                    <div class="yt-empty-icon">🎬</div>
                    <h3>Ready to Inspect a YouTube Video</h3>
                    <p>Enter a YouTube link above and press <strong>Fetch Video Info</strong> (or hit <code>Enter</code>).</p>
                </div>
            `;
            return;
        }

        const { video, channel, source, notice, comments = [], commentsDisabled = false, recentVideos = [], raw } = this.state.result;
        const thumbs = video.thumbnails || {};
        const thumbOrder = ["maxres", "standard", "high", "medium", "default"].filter(k => thumbs[k]?.url);
        const activeKey = thumbs[this.state.selectedThumbKey]?.url ? this.state.selectedThumbKey : (thumbOrder[0] || "high");
        const activeThumb = thumbs[activeKey] || { url: `https://i.ytimg.com/vi/${video.id}/hqdefault.jpg` };

        const tags = Array.isArray(video.tags) ? video.tags : [];
        const publishedDisplay = video.publishedAt ? this.formatDate(video.publishedAt) : "N/A";
        const publishedFull = video.publishedAt ? this.formatDateTime(video.publishedAt) : "N/A";
        const chInitial = (channel?.title || video.channelTitle || "Y").trim().charAt(0).toUpperCase();

        // Exact numeric metrics & engagement rates
        const viewsNum = Number(video.viewCount);
        const likesNum = Number(video.likeCount);
        const commentsNum = Number(video.commentCount);
        const likeRate = (!isNaN(viewsNum) && viewsNum > 0 && !isNaN(likesNum))
            ? `${((likesNum / viewsNum) * 100).toFixed(2)}%`
            : "—";
        const commentRate = (!isNaN(viewsNum) && viewsNum > 0 && !isNaN(commentsNum))
            ? `${((commentsNum / viewsNum) * 100).toFixed(3)}%`
            : "—";
        const viewsPerDay = (() => {
            if (isNaN(viewsNum) || !video.publishedAt) return "—";
            const days = Math.max(1, (Date.now() - new Date(video.publishedAt).getTime()) / 86400000);
            return this.formatFullNumber(Math.round(viewsNum / days));
        })();
        const topicNames = (video.topicCategories || [])
            .map(u => decodeURIComponent(String(u).split("/").pop() || "").replace(/_/g, " "))
            .filter(Boolean);
        const live = video.liveStreamingDetails || {};
        const hasLiveInfo = Boolean(live.actualStartTime || live.scheduledStartTime || live.concurrentViewers);

        resultArea.innerHTML = `
            ${notice ? `
                <div class="yt-notice-banner">
                    <span>⚡ ${this.escapeHtml(notice)}</span>
                    <button type="button" class="btn btn-sm" id="ytOpenKeyFromNoticeBtn">🔑 Add API Key</button>
                </div>
            ` : ""}

            <div class="yt-hero-card">
                <div class="yt-media-col">
                    <div class="yt-thumb-frame">
                        ${this.state.showPlayer
                            ? `<iframe src="${this.escapeHtml(video.embedUrl)}?autoplay=1" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe>`
                            : `<img id="ytActiveThumbImg" src="${this.escapeHtml(activeThumb.url)}" alt="Thumbnail">
                               ${video.durationFormatted ? `<span class="yt-duration-badge">${this.escapeHtml(video.durationFormatted)}</span>` : ""}`
                        }
                    </div>
                    <div class="yt-thumb-controls">
                        <div class="yt-res-pills">
                            ${thumbOrder.map(k => `
                                <button type="button" class="yt-res-pill ${k === activeKey ? "active" : ""}" data-thumb-key="${k}">
                                    ${k.toUpperCase()}${thumbs[k]?.width ? ` (${thumbs[k].width}×${thumbs[k].height})` : ""}
                                </button>
                            `).join("")}
                        </div>
                        <div style="display:flex; gap:6px; flex-wrap:wrap;">
                            <button type="button" class="btn btn-sm" id="ytTogglePlayerBtn">${this.state.showPlayer ? "🖼️ Thumbnail" : "▶ Play"}</button>
                            <button type="button" class="btn btn-sm" id="ytCopyThumbBtn">📋 Copy URL</button>
                            <a class="btn btn-sm" href="${this.escapeHtml(activeThumb.url)}" target="_blank" rel="noopener noreferrer">↗ Open</a>
                        </div>
                    </div>
                </div>

                <div class="yt-info-col">
                    <h3 class="yt-video-title">${this.escapeHtml(video.title || "Untitled Video")}</h3>

                    <div class="yt-channel-strip">
                        <div class="yt-channel-left">
                            ${channel?.thumbnail
                                ? `<img class="yt-channel-avatar" src="${this.escapeHtml(channel.thumbnail)}" alt="">`
                                : `<div class="yt-channel-avatar-fallback">${this.escapeHtml(chInitial)}</div>`
                            }
                            <div style="min-width:0;">
                                <a class="yt-channel-name" href="${this.escapeHtml(channel?.url || video.watchUrl)}" target="_blank" rel="noopener noreferrer">
                                    ${this.escapeHtml(channel?.title || video.channelTitle || "Unknown Channel")}
                                </a>
                                <div class="yt-channel-sub">
                                    ${channel?.customUrl ? `${this.escapeHtml(channel.customUrl)} • ` : ""}
                                    ${channel?.subscriberCount != null && !channel?.hiddenSubscriberCount
                                        ? `${this.formatFullNumber(channel.subscriberCount)} subscribers`
                                        : "YouTube Creator"}
                                    ${channel?.videoCount != null ? ` • ${this.formatFullNumber(channel.videoCount)} videos` : ""}
                                    ${channel?.country ? ` • ${this.escapeHtml(channel.country)}` : ""}
                                </div>
                            </div>
                        </div>
                        <a href="${this.escapeHtml(video.watchUrl)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-primary">▶ Watch on YouTube ↗</a>
                    </div>

                    <div class="yt-badges-row">
                        <span class="yt-badge primary">${source === "youtube_api_v3" ? "🔑 YouTube API v3" : "⚡ Public Metadata"}</span>
                        ${video.categoryName ? `<span class="yt-badge">📂 ${this.escapeHtml(video.categoryName)}</span>` : ""}
                        ${video.definition ? `<span class="yt-badge success">${this.escapeHtml(video.definition)}</span>` : ""}
                        ${video.caption ? `<span class="yt-badge">💬 CC Captions</span>` : ""}
                        ${video.licensedContent ? `<span class="yt-badge">🛡️ Licensed</span>` : ""}
                        ${video.privacyStatus ? `<span class="yt-badge">🔒 ${this.escapeHtml(video.privacyStatus)}</span>` : ""}
                        <span class="yt-badge" title="${this.escapeHtml(publishedFull)}">📅 ${this.escapeHtml(publishedDisplay)}</span>
                    </div>

                    <div class="yt-stats-grid">
                        <div class="yt-stat-box">
                            <span class="yt-stat-value">${this.formatFullNumber(video.viewCount)}</span>
                            <span class="yt-stat-label">👁️ Exact Views</span>
                        </div>
                        <div class="yt-stat-box">
                            <span class="yt-stat-value">${this.formatFullNumber(video.likeCount)}</span>
                            <span class="yt-stat-label">👍 Exact Likes</span>
                        </div>
                        <div class="yt-stat-box" title="Estimated via Return YouTube Dislike API (YouTube removed official dislike counts)">
                            <span class="yt-stat-value">${this.formatFullNumber(video.dislikeCount)}</span>
                            <span class="yt-stat-label">👎 Dislikes (RYD)</span>
                        </div>
                        <div class="yt-stat-box">
                            <span class="yt-stat-value">${this.formatFullNumber(video.commentCount)}</span>
                            <span class="yt-stat-label">💬 Exact Comments</span>
                        </div>
                        <div class="yt-stat-box" title="${video.durationSeconds || 0} seconds (${this.escapeHtml(video.durationIso || "")})">
                            <span class="yt-stat-value">${this.escapeHtml(video.durationFormatted || "0:00")}</span>
                            <span class="yt-stat-label">⏱️ Duration</span>
                        </div>
                    </div>

                    <div class="yt-insights-strip">
                        <span class="yt-insight-pill">📈 Like Rate: <strong>${likeRate}</strong></span>
                        <span class="yt-insight-pill">💭 Comment Rate: <strong>${commentRate}</strong></span>
                        <span class="yt-insight-pill">⚡ Avg Views/Day: <strong>${viewsPerDay}</strong></span>
                        ${video.rydRating != null ? `<span class="yt-insight-pill">⭐ Rating: <strong>${Number(video.rydRating).toFixed(2)} / 5</strong></span>` : ""}
                        ${channel?.viewCount != null ? `<span class="yt-insight-pill">🏛️ Channel Views: <strong>${this.formatFullNumber(channel.viewCount)}</strong></span>` : ""}
                    </div>
                </div>
            </div>

            <div class="yt-details-grid">
                <div class="yt-detail-card">
                    <div class="yt-card-header">
                        <h3><span>📝</span> Description</h3>
                        <button type="button" class="btn btn-sm" id="ytCopyDescBtn">📋 Copy Description</button>
                    </div>
                    <div class="yt-description-box">${this.linkifyText(video.description || "No description provided.")}</div>
                </div>

                <div style="display:flex; flex-direction:column; gap:20px;">
                    <div class="yt-detail-card">
                        <div class="yt-card-header">
                            <h3><span>🏷️</span> Tags (${tags.length})</h3>
                            ${tags.length ? `<button type="button" class="btn btn-sm" id="ytCopyTagsBtn">📋 Copy All Tags</button>` : ""}
                        </div>
                        ${tags.length
                            ? `<div class="yt-tags-wrap">${tags.map(t => `<span class="yt-tag-chip" data-tag="${this.escapeHtml(t)}" title="Click to copy tag"># ${this.escapeHtml(t)}</span>`).join("")}</div>`
                            : `<div style="font-size:13px; color:var(--text-muted);">No tags found on this video.</div>`
                        }
                    </div>

                    <div class="yt-detail-card">
                        <div class="yt-card-header">
                            <h3><span>🧬</span> Technical & API Metadata</h3>
                            <button type="button" class="btn btn-sm" id="ytCopyIdBtn">📋 Copy ID</button>
                        </div>
                        <div class="yt-meta-table">
                            <div class="yt-meta-row"><span class="yt-meta-key">Video ID</span><span class="yt-meta-val">${this.escapeHtml(video.id)}</span></div>
                            <div class="yt-meta-row"><span class="yt-meta-key">Channel ID</span><span class="yt-meta-val">${this.escapeHtml(video.channelId || "N/A")}</span></div>
                            <div class="yt-meta-row"><span class="yt-meta-key">Published (Local)</span><span class="yt-meta-val">${this.escapeHtml(publishedFull)}</span></div>
                            <div class="yt-meta-row"><span class="yt-meta-key">Category</span><span class="yt-meta-val">${this.escapeHtml(video.categoryName ? `${video.categoryName} (${video.categoryId || "-"})` : (video.categoryId || "N/A"))}</span></div>
                            <div class="yt-meta-row"><span class="yt-meta-key">Language / Audio</span><span class="yt-meta-val">${this.escapeHtml([video.defaultLanguage, video.defaultAudioLanguage].filter(Boolean).join(" / ") || "N/A")}</span></div>
                            <div class="yt-meta-row"><span class="yt-meta-key">Dimension / Projection</span><span class="yt-meta-val">${this.escapeHtml([video.dimension, video.projection].filter(Boolean).join(" • ") || "N/A")}</span></div>
                            <div class="yt-meta-row"><span class="yt-meta-key">Embeddable / Stats</span><span class="yt-meta-val">${video.embeddable === false ? "No" : "Yes"} • ${video.publicStatsViewable === false ? "Stats Hidden" : "Stats Public"}</span></div>
                            <div class="yt-meta-row"><span class="yt-meta-key">Audience / License</span><span class="yt-meta-val">${video.madeForKids ? "Made for Kids" : "Standard"} • ${this.escapeHtml(video.license || "youtube")}</span></div>
                            ${topicNames.length ? `<div class="yt-meta-row"><span class="yt-meta-key">Topics</span><span class="yt-meta-val" title="${this.escapeHtml(topicNames.join(", "))}">${this.escapeHtml(topicNames.join(", "))}</span></div>` : ""}
                            ${video.localizationLanguages?.length ? `<div class="yt-meta-row"><span class="yt-meta-key">Localizations (${video.localizationLanguages.length})</span><span class="yt-meta-val">${this.escapeHtml(video.localizationLanguages.join(", "))}</span></div>` : ""}
                            ${(video.recordingDate || video.recordingLocation) ? `<div class="yt-meta-row"><span class="yt-meta-key">Recording</span><span class="yt-meta-val">${this.escapeHtml([video.recordingLocation, video.recordingDate ? this.formatDate(video.recordingDate) : ""].filter(Boolean).join(" • "))}</span></div>` : ""}
                            ${hasLiveInfo ? `<div class="yt-meta-row"><span class="yt-meta-key">Live / Premiere</span><span class="yt-meta-val">${this.escapeHtml([live.actualStartTime ? `Started ${this.formatDateTime(live.actualStartTime)}` : (live.scheduledStartTime ? `Scheduled ${this.formatDateTime(live.scheduledStartTime)}` : ""), live.concurrentViewers ? `${this.formatFullNumber(live.concurrentViewers)} watching` : ""].filter(Boolean).join(" • "))}</span></div>` : ""}
                        </div>
                    </div>
                </div>
            </div>

            ${(comments.length || commentsDisabled) ? `
                <div class="yt-detail-card" style="margin-bottom:20px;">
                    <div class="yt-card-header">
                        <h3><span>💬</span> Top Comments (${comments.length})</h3>
                    </div>
                    ${commentsDisabled
                        ? `<div style="font-size:13px; color:var(--text-muted);">Comments are disabled for this video.</div>`
                        : `<div class="yt-comments-list">
                            ${comments.map(c => `
                                <div class="yt-comment-item">
                                    ${c.authorAvatar ? `<img class="yt-comment-avatar" src="${this.escapeHtml(c.authorAvatar)}" alt="">` : ""}
                                    <div class="yt-comment-body">
                                        <div class="yt-comment-head">
                                            <span class="yt-comment-author">${this.escapeHtml(c.author)}</span>
                                            <span class="yt-comment-meta">👍 ${this.formatFullNumber(c.likeCount)}${c.replyCount ? ` • 💬 ${this.formatFullNumber(c.replyCount)} replies` : ""} • ${c.publishedAt ? this.escapeHtml(this.formatDate(c.publishedAt)) : ""}</span>
                                        </div>
                                        <div class="yt-comment-text">${this.escapeHtml(c.text)}</div>
                                    </div>
                                </div>
                            `).join("")}
                        </div>`
                    }
                </div>
            ` : ""}

            ${recentVideos.length ? `
                <div class="yt-detail-card" style="margin-bottom:20px;">
                    <div class="yt-card-header">
                        <h3><span>🎞️</span> More from ${this.escapeHtml(channel?.title || video.channelTitle || "this Channel")}</h3>
                        <span style="font-size:12px; color:var(--text-muted);">Click any video to inspect</span>
                    </div>
                    <div class="yt-recent-grid">
                        ${recentVideos.map(rv => `
                            <button type="button" class="yt-recent-card" data-recent-url="${this.escapeHtml(rv.url)}" title="${this.escapeHtml(rv.title)}">
                                <img src="${this.escapeHtml(rv.thumbnail)}" alt="">
                                <div class="yt-recent-card-body">
                                    <div class="yt-recent-card-title">${this.escapeHtml(rv.title)}</div>
                                    <div class="yt-recent-card-date">${rv.publishedAt ? this.escapeHtml(this.formatDate(rv.publishedAt)) : ""}</div>
                                </div>
                            </button>
                        `).join("")}
                    </div>
                </div>
            ` : ""}

            <div class="yt-detail-card">
                <div class="yt-card-header">
                    <h3><span>{ }</span> Raw API Response</h3>
                    <div style="display:flex; gap:8px;">
                        <button type="button" class="btn btn-sm" id="ytCopyRawBtn">📋 Copy JSON</button>
                        <button type="button" class="btn btn-sm" id="ytToggleRawBtn">${this.state.showRawJson ? "▲ Hide JSON" : "▼ Show JSON"}</button>
                    </div>
                </div>
                ${this.state.showRawJson ? `<pre class="yt-raw-pre">${this.escapeHtml(JSON.stringify(raw || this.state.result, null, 2))}</pre>` : ""}
            </div>
        `;

        this.bindResultEvents(activeThumb.url, video, tags, raw);
    },

    bindResultEvents(activeThumbUrl, video, tags, raw) {
        const root = this.container;
        const noticeBtn = root.querySelector("#ytOpenKeyFromNoticeBtn");
        if (noticeBtn) {
            noticeBtn.onclick = () => {
                this.state.apiDrawerOpen = true;
                const drawer = root.querySelector("#ytApiDrawer");
                if (drawer) drawer.style.display = "flex";
                root.querySelector("#ytApiKeyInput")?.focus();
            };
        }

        root.querySelectorAll("[data-thumb-key]").forEach(btn => {
            btn.onclick = () => {
                this.state.selectedThumbKey = btn.dataset.thumbKey;
                this.state.showPlayer = false;
                this.renderResultArea();
            };
        });

        const togglePlayerBtn = root.querySelector("#ytTogglePlayerBtn");
        if (togglePlayerBtn) {
            togglePlayerBtn.onclick = () => {
                this.state.showPlayer = !this.state.showPlayer;
                this.renderResultArea();
            };
        }

        const copyText = async (text, label) => {
            try {
                await navigator.clipboard.writeText(text);
                this.app.showToast(`Copied ${label} to clipboard!`, "success");
            } catch {
                this.app.showToast(`Failed to copy ${label}.`, "error");
            }
        };

        const copyThumbBtn = root.querySelector("#ytCopyThumbBtn");
        if (copyThumbBtn) copyThumbBtn.onclick = () => copyText(activeThumbUrl, "thumbnail URL");

        const copyDescBtn = root.querySelector("#ytCopyDescBtn");
        if (copyDescBtn) copyDescBtn.onclick = () => copyText(video.description || "", "description");

        const copyTagsBtn = root.querySelector("#ytCopyTagsBtn");
        if (copyTagsBtn) copyTagsBtn.onclick = () => copyText(tags.join(", "), "all tags");

        const copyIdBtn = root.querySelector("#ytCopyIdBtn");
        if (copyIdBtn) copyIdBtn.onclick = () => copyText(video.id, "video ID");

        const copyRawBtn = root.querySelector("#ytCopyRawBtn");
        if (copyRawBtn) copyRawBtn.onclick = () => copyText(JSON.stringify(raw || this.state.result, null, 2), "raw JSON");

        const toggleRawBtn = root.querySelector("#ytToggleRawBtn");
        if (toggleRawBtn) {
            toggleRawBtn.onclick = () => {
                this.state.showRawJson = !this.state.showRawJson;
                this.renderResultArea();
            };
        }

        root.querySelectorAll(".yt-tag-chip").forEach(chip => {
            chip.onclick = () => copyText(chip.dataset.tag || "", `tag "${chip.dataset.tag}"`);
        });

        root.querySelectorAll("[data-recent-url]").forEach(card => {
            card.onclick = () => {
                const input = root.querySelector("#ytUrlInput");
                if (input) input.value = card.dataset.recentUrl || "";
                this.fetchVideoInfo();
            };
        });
    },

    formatFullNumber(val) {
        if (val === null || val === undefined || val === "") return "—";
        const num = Number(val);
        return isNaN(num) ? String(val) : num.toLocaleString();
    },

    formatDate(iso) {
        const d = new Date(iso);
        if (isNaN(d.getTime())) return iso;
        return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
    },

    formatDateTime(iso) {
        const d = new Date(iso);
        if (isNaN(d.getTime())) return iso;
        return d.toLocaleString(undefined, {
            year: "numeric",
            month: "short",
            day: "numeric",
            hour: "numeric",
            minute: "2-digit"
        });
    },

    linkifyText(text) {
        const escaped = this.escapeHtml(text);
        return escaped.replace(/(https?:\/\/[^\s<]+)/g, url =>
            `<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`
        );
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
