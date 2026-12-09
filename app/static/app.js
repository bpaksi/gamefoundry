const state = {
  page: 1,
  limit: 24,
  artType: "",
  license: "",
  sourceRepo: "",
  query: "",
  assetKind: "image",
  selectedProject: "",
  pinned: new Map(), // id -> asset
  lastPack: null,
  pollTimer: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res.json();
}

async function loadStats() {
  const stats = await apiJson("/api/stats");
  $("catalog-badge").textContent = `${stats.total_assets.toLocaleString()} assets`;

  populateSelect("filter-art-type", "All Art Types", stats.art_types, state.artType);
  populateSelect("filter-license", "All Licenses", stats.licenses, state.license);
  populateSelect("filter-repo", "All Repos", stats.source_repos, state.sourceRepo);

  const strip = $("stats-strip");
  strip.innerHTML = "";
  for (const item of stats.art_types.slice(0, 10)) {
    const btn = document.createElement("button");
    btn.className = `stat-chip${state.artType === item.name ? " active" : ""}`;
    btn.textContent = `${item.name} (${item.count.toLocaleString()})`;
    btn.onclick = () => {
      state.artType = state.artType === item.name ? "" : item.name;
      $("filter-art-type").value = state.artType;
      state.page = 1;
      loadStats();
      loadSearch();
    };
    strip.appendChild(btn);
  }

  if (stats.index_status?.running) {
    showSyncBanner(stats.index_status.message);
    startIndexPolling();
  }
}

function populateSelect(elId, defaultLabel, items, currentValue) {
  const sel = $(elId);
  sel.innerHTML = `<option value="">${defaultLabel}</option>`;
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = item.name;
    opt.textContent = `${item.name} (${item.count.toLocaleString()})`;
    if (item.name === currentValue) opt.selected = true;
    sel.appendChild(opt);
  }
}

async function loadProjects() {
  const data = await apiJson("/api/projects");
  const sel = $("project-select");
  sel.innerHTML = `<option value="">No project selected</option>`;
  for (const p of data.projects) {
    const opt = document.createElement("option");
    opt.value = p.name;
    opt.textContent = p.has_context ? `${p.name} (Style Bible)` : p.name;
    sel.appendChild(opt);
  }
}

async function loadSearch() {
  const params = new URLSearchParams({
    q: state.query,
    art_type: state.artType,
    license: state.license,
    source_repo: state.sourceRepo,
    page: String(state.page),
    limit: String(state.limit),
  });

  const data = await apiJson(`/api/search?${params}`);
  const grid = $("results-grid");
  grid.innerHTML = "";

  const isEmptyCatalog = data.total === 0 && !state.query && !state.artType && !state.license && !state.sourceRepo;
  $("empty-state").classList.toggle("hidden", !isEmptyCatalog);
  $("results-meta").textContent = isEmptyCatalog
    ? ""
    : `Showing ${data.items.length} of ${data.total.toLocaleString()} matching assets`;

  for (const item of data.items) {
    const isPinned = state.pinned.has(item.id);
    const card = document.createElement("article");
    card.className = "card";

    const licensePills = (item.licenses || [])
      .slice(0, 3)
      .map((l) => `<span class="pill license">${escapeHtml(l)}</span>`)
      .join("");

    const tagPills = (item.tags || [])
      .slice(0, 5)
      .map((t) => `<span class="pill">${escapeHtml(t)}</span>`)
      .join("");

    const fileCount = Array.isArray(item.files) ? item.files.length : 0;

    card.innerHTML = `
      <div class="card-top">
        <h3>${escapeHtml(item.title)}</h3>
        <span class="pill type">${escapeHtml(item.art_type)}</span>
      </div>
      <div class="card-author">by ${escapeHtml(item.author || "Unknown")}${fileCount ? ` • ${fileCount} file(s)` : ""}</div>
      <p class="card-desc">${escapeHtml(item.description || "No description provided.")}</p>
      <div class="pills">${licensePills}${tagPills}</div>
      <div class="card-actions">
        <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">Open on OGA ↗</a>
        <button class="btn secondary small pin-btn">${isPinned ? "✓ Pinned" : "+ Pin Ref"}</button>
      </div>
    `;

    card.querySelector(".pin-btn").onclick = () => togglePin(item);
    grid.appendChild(card);
  }

  const pag = $("pagination");
  pag.classList.toggle("hidden", data.pages <= 1);
  $("page-info").textContent = `Page ${data.page} of ${data.pages}`;
  $("btn-prev").disabled = data.page <= 1;
  $("btn-next").disabled = data.page >= data.pages;
}

function togglePin(asset) {
  if (state.pinned.has(asset.id)) {
    state.pinned.delete(asset.id);
  } else {
    state.pinned.set(asset.id, asset);
  }
  renderPinned();
  loadSearch();
}

function renderPinned() {
  const list = $("pinned-list");
  $("pin-count").textContent = String(state.pinned.size);
  list.innerHTML = "";

  if (state.pinned.size === 0) {
    list.innerHTML = `<li class="muted">Click "+ Pin Ref" on any OGA asset to attach it as a reference.</li>`;
    return;
  }

  for (const asset of state.pinned.values()) {
    const li = document.createElement("li");
    li.className = "pinned-item";
    li.innerHTML = `
      <span>${escapeHtml(asset.title)} <span class="muted">(${escapeHtml(asset.art_type)})</span></span>
      <button class="link-btn">Remove</button>
    `;
    li.querySelector("button").onclick = () => togglePin(asset);
    list.appendChild(li);
  }
}

function showSyncBanner(msg) {
  $("sync-message").textContent = msg;
  $("sync-banner").classList.remove("hidden");
}

function startIndexPolling() {
  if (state.pollTimer) return;
  $("btn-sync").disabled = true;
  state.pollTimer = setInterval(async () => {
    try {
      const status = await apiJson("/api/index/status");
      showSyncBanner(status.error ? `Error: ${status.error}` : status.message);
      if (!status.running) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        $("btn-sync").disabled = false;
        await loadStats();
        await loadSearch();
      }
    } catch (err) {
      showSyncBanner(`Status check failed: ${err.message}`);
    }
  }, 1500);
}

async function triggerSync() {
  const res = await apiJson("/api/index", { method: "POST", body: JSON.stringify({ discover: true }) });
  showSyncBanner(res.status.message || "Starting OpenGameArt sync...");
  startIndexPolling();
}

async function openStyleModal() {
  if (!state.selectedProject) return;
  const ctx = await apiJson(`/api/projects/${encodeURIComponent(state.selectedProject)}/context`);
  $("modal-project-name").textContent = state.selectedProject;
  $("ctx-genre").value = ctx.genre || "";
  $("ctx-art-style").value = ctx.art_style || "";
  $("ctx-palette").value = ctx.color_palette || "";
  $("ctx-audio").value = ctx.audio_vibe || "";
  $("ctx-voice").value = ctx.voice_direction || "";
  $("ctx-negative").value = ctx.negative_constraints || "";
  $("ctx-status").textContent = "";
  $("style-modal").classList.remove("hidden");
}

async function saveStyleModal() {
  if (!state.selectedProject) return;
  const payload = {
    name: state.selectedProject,
    genre: $("ctx-genre").value.trim(),
    art_style: $("ctx-art-style").value.trim(),
    color_palette: $("ctx-palette").value.trim(),
    audio_vibe: $("ctx-audio").value.trim(),
    voice_direction: $("ctx-voice").value.trim(),
    negative_constraints: $("ctx-negative").value.trim(),
    allowed_licenses: ["CC0", "CC-BY 3.0", "CC-BY 4.0", "OGA-BY 3.0", "OGA-BY 4.0"],
    pinned_assets: Array.from(state.pinned.values()).map((a) => ({
      id: a.id,
      title: a.title,
      url: a.url,
      art_type: a.art_type,
      licenses: a.licenses,
    })),
  };
  await apiJson(`/api/projects/${encodeURIComponent(state.selectedProject)}/context`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
  $("ctx-status").textContent = "Saved to .gamefoundry/project.yaml";
  await loadProjects();
  $("project-select").value = state.selectedProject;
}

async function buildPack() {
  const idea = $("idea-input").value.trim();
  if (!idea) {
    $("idea-input").focus();
    return;
  }
  const pack = await apiJson("/api/prompt-pack", {
    method: "POST",
    body: JSON.stringify({
      project: state.selectedProject || null,
      asset_kind: state.assetKind,
      idea,
      reference_ids: Array.from(state.pinned.keys()),
    }),
  });
  state.lastPack = pack;
  $("pack-instructions").textContent = pack.instructions;
  $("pack-markdown").textContent = pack.markdown;
  $("pack-output").classList.remove("hidden");
}

async function copyText(text, btn) {
  await navigator.clipboard.writeText(text);
  const orig = btn.textContent;
  btn.textContent = "Copied!";
  setTimeout(() => (btn.textContent = orig), 1200);
}

// Event bindings
let searchTimer = null;
$("search-input").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.query = e.target.value;
    state.page = 1;
    loadSearch();
  }, 220);
});

$("filter-art-type").addEventListener("change", (e) => {
  state.artType = e.target.value;
  state.page = 1;
  loadStats();
  loadSearch();
});

$("filter-license").addEventListener("change", (e) => {
  state.license = e.target.value;
  state.page = 1;
  loadSearch();
});

$("filter-repo").addEventListener("change", (e) => {
  state.sourceRepo = e.target.value;
  state.page = 1;
  loadSearch();
});

$("project-select").addEventListener("change", (e) => {
  state.selectedProject = e.target.value;
  $("btn-style-bible").disabled = !state.selectedProject;
});

$("btn-style-bible").addEventListener("click", openStyleModal);
$("btn-close-modal").addEventListener("click", () => $("style-modal").classList.add("hidden"));
$("btn-save-ctx").addEventListener("click", saveStyleModal);
$("btn-sync").addEventListener("click", triggerSync);
$("btn-prev").addEventListener("click", () => { state.page--; loadSearch(); });
$("btn-next").addEventListener("click", () => { state.page++; loadSearch(); });

$("kind-group").addEventListener("click", (e) => {
  const btn = e.target.closest(".seg");
  if (!btn) return;
  document.querySelectorAll(".seg").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  state.assetKind = btn.dataset.kind;
});

$("btn-clear-pins").addEventListener("click", () => {
  state.pinned.clear();
  renderPinned();
  loadSearch();
});

$("btn-build-pack").addEventListener("click", buildPack);
$("btn-copy-prompt").addEventListener("click", (e) => state.lastPack && copyText(state.lastPack.prompt, e.target));
$("btn-copy-md").addEventListener("click", (e) => state.lastPack && copyText(state.lastPack.markdown, e.target));
$("btn-copy-job").addEventListener("click", (e) =>
  state.lastPack && copyText(JSON.stringify(state.lastPack.asset_job_snippet, null, 2), e.target)
);

// Boot
Promise.all([loadStats(), loadProjects(), loadSearch()]).catch((err) => {
  showSyncBanner(`Failed to initialize UI: ${err.message}`);
});
