"use client";

import * as React from "react";
import {
  QuartzAlert,
  QuartzBadge,
  QuartzButton,
  QuartzCard,
  QuartzDialog,
  QuartzDrawer,
  QuartzField,
  QuartzInput,
  QuartzSelect,
  QuartzSwitch,
  QuartzTabs,
} from "@/styles/quartz";
import {
  api,
  type AssetKind,
  type AssetStatus,
  type CatalogStats,
  type OgaAsset,
  type PackAssetsResponse,
  type PackSummary,
  type ProjectAssetItem,
  type ProjectContext,
  type ProjectSummary,
  type PromptPackResponse,
  type SearchResponse,
} from "@/lib/api";

const ALL_VALUE = "__all__";

function statusTone(status: AssetStatus) {
  if (status === "final") return "success" as const;
  if (status === "draft") return "warning" as const;
  return "danger" as const;
}

function kindToDefaultOgaArtType(kind: AssetKind): string {
  if (kind === "sfx") return "Sound Effect";
  if (kind === "music") return "Music";
  if (kind === "image") return "2D Art";
  return "";
}

function firstAudioUrl(asset: OgaAsset): string | null {
  for (const f of asset.files || []) {
    const url = typeof f === "string" ? f : f?.url;
    if (url && /\.(mp3|wav|ogg)(\?|$)/i.test(url)) {
      return url;
    }
  }
  return null;
}

export default function GameFoundryPage() {
  const [darkMode, setDarkMode] = React.useState(true);
  const [activeTab, setActiveTab] = React.useState("assets");

  // Projects & packs
  const [projectsDir, setProjectsDir] = React.useState("");
  const [projects, setProjects] = React.useState<ProjectSummary[]>([]);
  const [selectedProject, setSelectedProject] = React.useState<string>("");
  const [packs, setPacks] = React.useState<PackSummary[]>([]);
  const [selectedPack, setSelectedPack] = React.useState<string>("default");
  const [packAssets, setPackAssets] = React.useState<PackAssetsResponse | null>(null);
  const [projectContext, setProjectContext] = React.useState<ProjectContext | null>(null);
  const [styleDrawerOpen, setStyleDrawerOpen] = React.useState(false);
  const [styleSaveMsg, setStyleSaveMsg] = React.useState("");

  // Asset list filters & add dialog state
  const [assetQuery, setAssetQuery] = React.useState("");
  const [assetKindFilter, setAssetKindFilter] = React.useState<string>(ALL_VALUE);
  const [missingOnly, setMissingOnly] = React.useState(false);
  const [focusedAsset, setFocusedAsset] = React.useState<ProjectAssetItem | null>(null);

  const [newAssetId, setNewAssetId] = React.useState("");
  const [newAssetTitle, setNewAssetTitle] = React.useState("");
  const [newAssetKind, setNewAssetKind] = React.useState<AssetKind>("sfx");
  const [newAssetPath, setNewAssetPath] = React.useState("");
  const [newAssetNotes, setNewAssetNotes] = React.useState("");

  // OGA catalog & search
  const [stats, setStats] = React.useState<CatalogStats | null>(null);
  const [syncMessage, setSyncMessage] = React.useState<string>("");
  const [syncRunning, setSyncRunning] = React.useState(false);
  const [ogaQuery, setOgaQuery] = React.useState("");
  const [ogaArtType, setOgaArtType] = React.useState(ALL_VALUE);
  const [ogaLicense, setOgaLicense] = React.useState(ALL_VALUE);
  const [ogaPage, setOgaPage] = React.useState(1);
  const [ogaResults, setOgaResults] = React.useState<SearchResponse | null>(null);

  // Prompt pack workbench
  const [pinnedRefs, setPinnedRefs] = React.useState<OgaAsset[]>([]);
  const [packKind, setPackKind] = React.useState<AssetKind>("image");
  const [packIdea, setPackIdea] = React.useState("");
  const [promptPack, setPromptPack] = React.useState<PromptPackResponse | null>(null);
  const [copyFeedback, setCopyFeedback] = React.useState("");
  const [errorBanner, setErrorBanner] = React.useState("");

  const loadStats = React.useCallback(async () => {
    const s = await api.getStats();
    setStats(s);
    if (s.index_status?.running) {
      setSyncRunning(true);
      setSyncMessage(s.index_status.message);
    }
  }, []);

  const loadProjects = React.useCallback(async () => {
    const res = await api.listProjects();
    setProjectsDir(res.projects_dir);
    setProjects(res.projects);
    if (res.projects.length > 0) {
      setSelectedProject((prev) => prev || res.projects[0].name);
    }
  }, []);

  React.useEffect(() => {
    Promise.all([loadStats(), loadProjects()]).catch((e: Error) =>
      setErrorBanner(e.message),
    );
  }, [loadStats, loadProjects]);

  // Load packs + style bible when project changes
  React.useEffect(() => {
    if (!selectedProject) {
      setPacks([]);
      setPackAssets(null);
      setProjectContext(null);
      return;
    }
    setFocusedAsset(null);
    Promise.all([
      api.listPacks(selectedProject),
      api.getProjectContext(selectedProject),
    ])
      .then(([packRes, ctx]) => {
        setPacks(packRes.packs);
        setProjectContext(ctx);
        const firstPack = packRes.packs[0]?.id || "default";
        setSelectedPack(firstPack);
      })
      .catch((e: Error) => setErrorBanner(e.message));
  }, [selectedProject]);

  // Load assets when project + pack changes
  const refreshPackAssets = React.useCallback(async () => {
    if (!selectedProject || !selectedPack) return;
    const data = await api.listPackAssets(selectedProject, selectedPack);
    setPackAssets(data);
  }, [selectedProject, selectedPack]);

  React.useEffect(() => {
    refreshPackAssets().catch((e: Error) => setErrorBanner(e.message));
  }, [refreshPackAssets]);

  // Search OGA
  const runOgaSearch = React.useCallback(async () => {
    const res = await api.searchOga({
      q: ogaQuery,
      art_type: ogaArtType === ALL_VALUE ? "" : ogaArtType,
      license: ogaLicense === ALL_VALUE ? "" : ogaLicense,
      page: ogaPage,
      limit: 18,
    });
    setOgaResults(res);
  }, [ogaQuery, ogaArtType, ogaLicense, ogaPage]);

  React.useEffect(() => {
    const t = setTimeout(() => {
      runOgaSearch().catch((e: Error) => setErrorBanner(e.message));
    }, 180);
    return () => clearTimeout(t);
  }, [runOgaSearch]);

  // Poll indexing status when running
  React.useEffect(() => {
    if (!syncRunning) return;
    const id = setInterval(async () => {
      try {
        const st = await api.getIndexStatus();
        setSyncMessage(st.error ? `Error: ${st.error}` : st.message);
        if (!st.running) {
          setSyncRunning(false);
          await loadStats();
          await runOgaSearch();
        }
      } catch (e) {
        setSyncRunning(false);
        setErrorBanner(e instanceof Error ? e.message : String(e));
      }
    }, 1500);
    return () => clearInterval(id);
  }, [syncRunning, loadStats, runOgaSearch]);

  const handleTriggerSync = async () => {
    try {
      const res = await api.triggerIndex();
      setSyncRunning(true);
      setSyncMessage(res.status.message || "Syncing OpenGameArt metadata...");
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : String(e));
    }
  };

  const handleFocusAsset = (asset: ProjectAssetItem, targetTab: "oga" | "pack") => {
    setFocusedAsset(asset);
    setPackKind(asset.kind);
    setPackIdea(asset.notes ? `${asset.title} — ${asset.notes}` : asset.title);
    const defaultType = kindToDefaultOgaArtType(asset.kind);
    setOgaArtType(defaultType || ALL_VALUE);
    setOgaQuery(asset.title.replace(/[_.-]+/g, " "));
    setOgaPage(1);
    setActiveTab(targetTab);
  };

  const handleStatusChange = async (asset: ProjectAssetItem, status: AssetStatus) => {
    if (!selectedProject || !selectedPack) return;
    try {
      const updated = await api.patchPackAsset(selectedProject, selectedPack, asset.id, {
        status,
      });
      setPackAssets(updated);
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : String(e));
    }
  };

  const handleAddAsset = async () => {
    if (!selectedProject || !selectedPack || !newAssetTitle.trim()) return;
    try {
      const updated = await api.upsertPackAsset(selectedProject, selectedPack, {
        id: newAssetId.trim(),
        title: newAssetTitle.trim(),
        kind: newAssetKind,
        path: newAssetPath.trim(),
        status: "missing",
        notes: newAssetNotes.trim(),
      });
      setPackAssets(updated);
      setNewAssetId("");
      setNewAssetTitle("");
      setNewAssetPath("");
      setNewAssetNotes("");
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : String(e));
    }
  };

  const handleDeleteAsset = async (assetId: string) => {
    if (!selectedProject || !selectedPack) return;
    try {
      const updated = await api.deletePackAsset(selectedProject, selectedPack, assetId);
      setPackAssets(updated);
      if (focusedAsset?.id === assetId) setFocusedAsset(null);
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : String(e));
    }
  };

  const handleSaveStyleBible = async () => {
    if (!selectedProject || !projectContext) return;
    try {
      const saved = await api.saveProjectContext(selectedProject, projectContext);
      setProjectContext(saved);
      setStyleSaveMsg("Saved to .gamefoundry/project.yaml");
      await loadProjects();
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : String(e));
    }
  };

  const togglePin = (asset: OgaAsset) => {
    setPinnedRefs((prev) =>
      prev.some((x) => x.id === asset.id)
        ? prev.filter((x) => x.id !== asset.id)
        : [...prev, asset],
    );
  };

  const handleBuildPack = async () => {
    if (!packIdea.trim()) return;
    try {
      const res = await api.buildPromptPack({
        project: selectedProject || null,
        asset_id: focusedAsset?.id || null,
        asset_kind: packKind,
        idea: packIdea.trim(),
        reference_ids: pinnedRefs.map((r) => r.id),
      });
      setPromptPack(res);
    } catch (e) {
      setErrorBanner(e instanceof Error ? e.message : String(e));
    }
  };

  const copyText = async (label: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopyFeedback(`Copied ${label}`);
    setTimeout(() => setCopyFeedback(""), 1600);
  };

  const filteredProjectAssets = React.useMemo(() => {
    const items = packAssets?.items ?? [];
    const q = assetQuery.trim().toLowerCase();
    return items.filter((item) => {
      if (missingOnly && item.status !== "missing" && item.file_exists) return false;
      if (assetKindFilter !== ALL_VALUE && item.kind !== assetKindFilter) return false;
      if (!q) return true;
      return (
        item.id.toLowerCase().includes(q) ||
        item.title.toLowerCase().includes(q) ||
        item.path.toLowerCase().includes(q) ||
        item.notes.toLowerCase().includes(q)
      );
    });
  }, [packAssets, assetQuery, assetKindFilter, missingOnly]);

  const activePackMeta = packs.find((p) => p.id === selectedPack);

  return (
    <div data-style="quartz" data-mode={darkMode ? "dark" : "light"} className="gf-shell">
      {/* Top Focus Header */}
      <header className="sticky top-0 z-20 border-b border-[var(--qz-border)] bg-[var(--qz-surface)] px-5 py-3">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-base font-semibold tracking-tight">gamefoundry</span>
            <QuartzBadge tone="info" dot={false}>
              {(stats?.total_assets ?? 0).toLocaleString()} OGA assets
            </QuartzBadge>

            {projects.length > 0 ? (
              <div className="flex flex-wrap items-center gap-2">
                <div className="w-48">
                  <QuartzSelect
                    placeholder="Select project"
                    value={selectedProject}
                    onValueChange={(v) => setSelectedProject(v)}
                    options={projects.map((p) => ({
                      value: p.name,
                      label: p.has_packs ? `${p.name} (${p.pack_count} packs)` : p.name,
                    }))}
                  />
                </div>

                {packs.length > 1 ? (
                  <div className="w-52">
                    <QuartzSelect
                      placeholder="Select pack"
                      value={selectedPack}
                      onValueChange={(v) => setSelectedPack(v)}
                      accent
                      options={packs.map((p) => ({
                        value: p.id,
                        label: p.title !== p.id ? `${p.id} — ${p.title}` : p.id,
                      }))}
                    />
                  </div>
                ) : selectedProject ? (
                  <QuartzBadge tone="neutral" outline dot={false}>
                    Single asset set
                  </QuartzBadge>
                ) : null}
              </div>
            ) : (
              <QuartzBadge tone="warning">No projects mounted in {projectsDir || "/projects"}</QuartzBadge>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {selectedProject ? (
              <QuartzButton
                variant="default"
                size="sm"
                onClick={() => {
                  setStyleSaveMsg("");
                  setStyleDrawerOpen(true);
                }}
              >
                Style Bible
              </QuartzButton>
            ) : null}
            <QuartzButton
              variant="primary"
              size="sm"
              disabled={syncRunning}
              onClick={handleTriggerSync}
            >
              {syncRunning ? "Syncing OGA..." : "Sync OGA Index"}
            </QuartzButton>
            <QuartzSwitch
              checked={darkMode}
              onCheckedChange={(checked) => setDarkMode(Boolean(checked))}
              label={darkMode ? "Dark" : "Light"}
            />
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-4 px-5 py-5">
        {errorBanner ? (
          <QuartzAlert
            tone="danger"
            title="Error"
            action={
              <QuartzButton variant="ghost" size="sm" onClick={() => setErrorBanner("")}>
                Dismiss
              </QuartzButton>
            }
          >
            {errorBanner}
          </QuartzAlert>
        ) : null}

        {syncMessage ? (
          <QuartzAlert tone={syncRunning ? "info" : "success"} title="OpenGameArt Index">
            {syncMessage}
          </QuartzAlert>
        ) : null}

        {/* Project & Pack Progress Bar */}
        {selectedProject && packAssets ? (
          <QuartzCard variant="raised">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="text-lg font-semibold">
                    {selectedProject}
                    {activePackMeta && !activePackMeta.is_single_pack
                      ? ` / ${activePackMeta.id}`
                      : ""}
                  </h1>
                  {activePackMeta?.title && !activePackMeta.is_single_pack ? (
                    <span className="text-sm opacity-75">— {activePackMeta.title}</span>
                  ) : null}
                </div>
                <p className="mt-0.5 text-xs opacity-70">
                  Root: <code>{packAssets.relative_root}</code>
                  {activePackMeta?.tagline ? ` • ${activePackMeta.tagline}` : ""}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <QuartzBadge tone="danger">{packAssets.summary.missing} Missing</QuartzBadge>
                <QuartzBadge tone="warning">{packAssets.summary.draft} Draft</QuartzBadge>
                <QuartzBadge tone="success">{packAssets.summary.final} Final</QuartzBadge>
                <QuartzBadge tone="info" outline>
                  {packAssets.summary.exists_on_disk}/{packAssets.summary.total} On Disk
                </QuartzBadge>
                <QuartzButton variant="ghost" size="sm" onClick={refreshPackAssets}>
                  Recheck Files
                </QuartzButton>
              </div>
            </div>
          </QuartzCard>
        ) : null}

        {/* Focused Asset Banner */}
        {focusedAsset ? (
          <QuartzAlert
            tone="info"
            title={`Focused Asset: ${focusedAsset.id} (${focusedAsset.kind.toUpperCase()})`}
            action={
              <div className="flex items-center gap-2">
                <QuartzButton
                  variant="primary"
                  size="sm"
                  onClick={() => setActiveTab("pack")}
                >
                  Open Prompt Pack
                </QuartzButton>
                <QuartzButton
                  variant="ghost"
                  size="sm"
                  onClick={() => setFocusedAsset(null)}
                >
                  Clear Focus
                </QuartzButton>
              </div>
            }
          >
            {focusedAsset.title}
            {focusedAsset.path ? ` • Expected path: ${focusedAsset.path}` : ""}
            {pinnedRefs.length > 0 ? ` • ${pinnedRefs.length} OGA ref(s) pinned` : ""}
          </QuartzAlert>
        ) : null}

        {/* Main Workspace Tabs */}
        <QuartzTabs
          value={activeTab}
          onValueChange={(v) => setActiveTab(String(v))}
          ariaLabel="gamefoundry workspace"
          items={[
            {
              value: "assets",
              label: "Project Assets",
              count: packAssets?.summary.total ?? 0,
              content: (
                <div className="space-y-4 pt-2">
                  {!selectedProject ? (
                    <QuartzAlert tone="warning" title="No game project selected">
                      Mount your game repositories folder via <code>PROJECTS_DIR</code> in{" "}
                      <code>.env</code> (for example, pointing to DarkTower or Gilt-Frame&apos;s
                      parent folder) and restart Docker to track project assets here.
                    </QuartzAlert>
                  ) : (
                    <>
                      <div className="flex flex-wrap items-end justify-between gap-3">
                        <div className="flex flex-wrap items-center gap-3">
                          <div className="w-64">
                            <QuartzInput
                              clearable
                              placeholder="Filter project assets..."
                              value={assetQuery}
                              onChange={(e) => setAssetQuery(e.target.value)}
                            />
                          </div>
                          <div className="w-40">
                            <QuartzSelect
                              value={assetKindFilter}
                              onValueChange={setAssetKindFilter}
                              options={[
                                { value: ALL_VALUE, label: "All Kinds" },
                                { value: "image", label: "Images" },
                                { value: "sfx", label: "SFX" },
                                { value: "voice", label: "Voice" },
                                { value: "music", label: "Music" },
                              ]}
                            />
                          </div>
                          <QuartzSwitch
                            checked={missingOnly}
                            onCheckedChange={(c) => setMissingOnly(Boolean(c))}
                            label="Needs creation only"
                          />
                        </div>

                        <QuartzDialog
                          trigger="+ Add Needed Asset"
                          title={`Add Asset to ${selectedProject} (${selectedPack})`}
                          description="Saved to .gamefoundry/assets/ inside your project repo."
                          actions={
                            <QuartzButton variant="primary" onClick={handleAddAsset}>
                              Save Asset
                            </QuartzButton>
                          }
                        >
                          <div className="space-y-3 py-2">
                            <QuartzField label="Title / Description">
                              <QuartzInput
                                placeholder="e.g., Heavy iron dungeon door creak"
                                value={newAssetTitle}
                                onChange={(e) => setNewAssetTitle(e.target.value)}
                              />
                            </QuartzField>
                            <div className="grid grid-cols-2 gap-3">
                              <QuartzField label="Asset ID (optional)">
                                <QuartzInput
                                  placeholder="e.g., snd.door-creak"
                                  value={newAssetId}
                                  onChange={(e) => setNewAssetId(e.target.value)}
                                />
                              </QuartzField>
                              <QuartzField label="Kind">
                                <QuartzSelect
                                  value={newAssetKind}
                                  onValueChange={(v) => setNewAssetKind(v as AssetKind)}
                                  options={[
                                    { value: "image", label: "Image" },
                                    { value: "sfx", label: "SFX" },
                                    { value: "voice", label: "Voice" },
                                    { value: "music", label: "Music" },
                                  ]}
                                />
                              </QuartzField>
                            </div>
                            <QuartzField
                              label="Expected Relative Path"
                              hint="Used to automatically detect when the file exists on disk."
                            >
                              <QuartzInput
                                placeholder="e.g., assets/snd.door-creak.m4a"
                                value={newAssetPath}
                                onChange={(e) => setNewAssetPath(e.target.value)}
                              />
                            </QuartzField>
                            <QuartzField label="Notes">
                              <textarea
                                className="gf-textarea"
                                rows={2}
                                placeholder="Layering notes, art direction, or voice cues..."
                                value={newAssetNotes}
                                onChange={(e) => setNewAssetNotes(e.target.value)}
                              />
                            </QuartzField>
                          </div>
                        </QuartzDialog>
                      </div>

                      {filteredProjectAssets.length === 0 ? (
                        <QuartzCard variant="dashed">
                          <p className="text-sm opacity-75">
                            No assets match this filter yet. Click{" "}
                            <strong>+ Add Needed Asset</strong> to start tracking what this pack
                            needs.
                          </p>
                        </QuartzCard>
                      ) : (
                        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                          {filteredProjectAssets.map((item) => (
                            <QuartzCard
                              key={item.id}
                              interactive
                              selected={focusedAsset?.id === item.id}
                            >
                              <div className="flex flex-col gap-2.5">
                                <div className="flex items-start justify-between gap-2">
                                  <div>
                                    <div className="text-sm font-semibold">{item.title}</div>
                                    <div className="font-mono text-xs opacity-65">{item.id}</div>
                                  </div>
                                  <QuartzBadge tone={statusTone(item.status)}>
                                    {item.status}
                                  </QuartzBadge>
                                </div>

                                <div className="flex flex-wrap items-center gap-1.5">
                                  <QuartzBadge tone="info" dot={false}>
                                    {item.kind}
                                  </QuartzBadge>
                                  <QuartzBadge
                                    tone={item.file_exists ? "success" : "neutral"}
                                    outline
                                  >
                                    {item.file_exists ? "Exists on disk" : "Not on disk"}
                                  </QuartzBadge>
                                  <QuartzBadge tone="neutral" outline dot={false}>
                                    {item.source}
                                  </QuartzBadge>
                                </div>

                                {item.path ? (
                                  <div className="truncate font-mono text-xs opacity-70">
                                    {item.path}
                                  </div>
                                ) : null}
                                {item.notes ? (
                                  <p className="line-clamp-2 text-xs opacity-75">{item.notes}</p>
                                ) : null}

                                <div className="mt-1 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--qz-border)] pt-2">
                                  <div className="flex flex-wrap items-center gap-1">
                                    <QuartzButton
                                      variant="primary"
                                      size="sm"
                                      onClick={() => handleFocusAsset(item, "oga")}
                                    >
                                      Find OGA Refs
                                    </QuartzButton>
                                    <QuartzButton
                                      variant="default"
                                      size="sm"
                                      onClick={() => handleFocusAsset(item, "pack")}
                                    >
                                      Prompt Pack
                                    </QuartzButton>
                                  </div>

                                  <div className="flex items-center gap-1">
                                    {item.status !== "final" ? (
                                      <QuartzButton
                                        variant="ghost"
                                        size="sm"
                                        onClick={() => handleStatusChange(item, "final")}
                                      >
                                        ✓ Final
                                      </QuartzButton>
                                    ) : (
                                      <QuartzButton
                                        variant="ghost"
                                        size="sm"
                                        onClick={() => handleStatusChange(item, "missing")}
                                      >
                                        Reopen
                                      </QuartzButton>
                                    )}
                                    {item.source === "gamefoundry" ? (
                                      <QuartzButton
                                        variant="destructive"
                                        size="sm"
                                        onClick={() => handleDeleteAsset(item.id)}
                                      >
                                        ×
                                      </QuartzButton>
                                    ) : null}
                                  </div>
                                </div>
                              </div>
                            </QuartzCard>
                          ))}
                        </div>
                      )}
                    </>
                  )}
                </div>
              ),
            },
            {
              value: "oga",
              label: "OpenGameArt Explorer",
              count: ogaResults?.total ?? stats?.total_assets ?? 0,
              content: (
                <div className="space-y-4 pt-2">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
                    <div className="md:col-span-2">
                      <QuartzInput
                        clearable
                        placeholder="Search OpenGameArt (door creak, dungeon tileset, footsteps)..."
                        value={ogaQuery}
                        onChange={(e) => {
                          setOgaQuery(e.target.value);
                          setOgaPage(1);
                        }}
                      />
                    </div>
                    <QuartzSelect
                      value={ogaArtType}
                      onValueChange={(v) => {
                        setOgaArtType(v);
                        setOgaPage(1);
                      }}
                      options={[
                        { value: ALL_VALUE, label: "All Art Types" },
                        ...(stats?.art_types ?? []).map((a) => ({
                          value: a.name,
                          label: `${a.name} (${a.count.toLocaleString()})`,
                        })),
                      ]}
                    />
                    <QuartzSelect
                      value={ogaLicense}
                      onValueChange={(v) => {
                        setOgaLicense(v);
                        setOgaPage(1);
                      }}
                      options={[
                        { value: ALL_VALUE, label: "All Licenses" },
                        ...(stats?.licenses ?? []).map((l) => ({
                          value: l.name,
                          label: `${l.name} (${l.count.toLocaleString()})`,
                        })),
                      ]}
                    />
                  </div>

                  {ogaResults && ogaResults.items.length === 0 ? (
                    <QuartzCard variant="dashed">
                      <p className="text-sm opacity-75">
                        No matching OpenGameArt assets found. Try broadening your query or click{" "}
                        <strong>Sync OGA Index</strong> if the catalog is empty.
                      </p>
                    </QuartzCard>
                  ) : (
                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                      {(ogaResults?.items ?? []).map((item) => {
                        const isPinned = pinnedRefs.some((p) => p.id === item.id);
                        const audioUrl = firstAudioUrl(item);
                        return (
                          <QuartzCard key={item.id} selected={isPinned}>
                            <div className="flex flex-col gap-2">
                              <div className="flex items-start justify-between gap-2">
                                <h3 className="text-sm font-semibold leading-snug">{item.title}</h3>
                                <QuartzBadge tone="info" dot={false}>
                                  {item.art_type}
                                </QuartzBadge>
                              </div>
                              <div className="text-xs opacity-65">
                                by {item.author || "Unknown"} • {item.files?.length ?? 0} file(s)
                              </div>
                              <p className="line-clamp-3 text-xs opacity-80">
                                {item.description || "No description provided."}
                              </p>
                              <div className="flex flex-wrap gap-1">
                                {(item.licenses ?? []).slice(0, 3).map((lic) => (
                                  <QuartzBadge
                                    key={lic}
                                    tone={lic === "CC0" ? "success" : "neutral"}
                                    dot={false}
                                  >
                                    {lic}
                                  </QuartzBadge>
                                ))}
                              </div>
                              {audioUrl ? (
                                <audio
                                  controls
                                  preload="none"
                                  src={audioUrl}
                                  className="mt-1 h-8 w-full"
                                />
                              ) : null}
                              <div className="mt-1 flex items-center justify-between border-t border-[var(--qz-border)] pt-2">
                                <a
                                  href={item.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="text-xs underline opacity-85 hover:opacity-100"
                                >
                                  Open on OGA ↗
                                </a>
                                <QuartzButton
                                  variant={isPinned ? "primary" : "default"}
                                  size="sm"
                                  onClick={() => togglePin(item)}
                                >
                                  {isPinned ? "✓ Pinned" : "+ Pin Ref"}
                                </QuartzButton>
                              </div>
                            </div>
                          </QuartzCard>
                        );
                      })}
                    </div>
                  )}

                  {ogaResults && ogaResults.pages > 1 ? (
                    <div className="flex items-center justify-center gap-3 pt-2">
                      <QuartzButton
                        variant="default"
                        size="sm"
                        disabled={ogaPage <= 1}
                        onClick={() => setOgaPage((p) => Math.max(1, p - 1))}
                      >
                        Previous
                      </QuartzButton>
                      <span className="text-xs opacity-75">
                        Page {ogaResults.page} of {ogaResults.pages} (
                        {ogaResults.total.toLocaleString()} results)
                      </span>
                      <QuartzButton
                        variant="default"
                        size="sm"
                        disabled={ogaPage >= ogaResults.pages}
                        onClick={() => setOgaPage((p) => p + 1)}
                      >
                        Next
                      </QuartzButton>
                    </div>
                  ) : null}
                </div>
              ),
            },
            {
              value: "pack",
              label: "Prompt + Reference Pack",
              count: pinnedRefs.length,
              content: (
                <div className="grid grid-cols-1 gap-4 pt-2 lg:grid-cols-2">
                  <QuartzCard title="Build Zero-Cost Prompt Pack">
                    <div className="space-y-3">
                      <QuartzField label="Asset Kind">
                        <QuartzSelect
                          value={packKind}
                          onValueChange={(v) => setPackKind(v as AssetKind)}
                          options={[
                            { value: "image", label: "Image (Gemini Pro / Nano Banana)" },
                            { value: "sfx", label: "Sound Effect (SFX)" },
                            { value: "voice", label: "Voice / Character Lines" },
                            { value: "music", label: "Music" },
                          ]}
                        />
                      </QuartzField>

                      <QuartzField
                        label="Asset Idea / Brief"
                        hint="Automatically inherits your selected project's Style Bible."
                      >
                        <textarea
                          className="gf-textarea"
                          rows={4}
                          placeholder="e.g., Heavy iron dungeon door creaking open, or candlelit alchemist workbench..."
                          value={packIdea}
                          onChange={(e) => setPackIdea(e.target.value)}
                        />
                      </QuartzField>

                      <div className="space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-medium opacity-75">
                            Pinned OGA References ({pinnedRefs.length})
                          </span>
                          {pinnedRefs.length > 0 ? (
                            <QuartzButton
                              variant="ghost"
                              size="sm"
                              onClick={() => setPinnedRefs([])}
                            >
                              Clear
                            </QuartzButton>
                          ) : null}
                        </div>
                        {pinnedRefs.length === 0 ? (
                          <p className="text-xs opacity-65">
                            Pin 1–2 OpenGameArt assets from the Explorer tab to include them as
                            style/audio references.
                          </p>
                        ) : (
                          <div className="space-y-1.5">
                            {pinnedRefs.map((ref) => (
                              <div
                                key={ref.id}
                                className="flex items-center justify-between rounded border border-[var(--qz-border)] px-2.5 py-1.5 text-xs"
                              >
                                <span>
                                  {ref.title}{" "}
                                  <span className="opacity-60">({ref.art_type})</span>
                                </span>
                                <QuartzButton
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => togglePin(ref)}
                                >
                                  Remove
                                </QuartzButton>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <QuartzButton variant="primary" onClick={handleBuildPack}>
                        Build Prompt + Reference Pack
                      </QuartzButton>
                    </div>
                  </QuartzCard>

                  <QuartzCard title="Output (Copy to Gemini Pro / asset-studio)">
                    {!promptPack ? (
                      <p className="text-sm opacity-70">
                        Select an asset or enter an idea on the left and click{" "}
                        <strong>Build Prompt + Reference Pack</strong>.
                      </p>
                    ) : (
                      <div className="space-y-3">
                        <QuartzAlert tone="info" title="Next step">
                          {promptPack.instructions}
                        </QuartzAlert>
                        <div className="flex flex-wrap items-center gap-2">
                          <QuartzButton
                            variant="primary"
                            size="sm"
                            onClick={() => copyText("Prompt", promptPack.prompt)}
                          >
                            Copy Prompt
                          </QuartzButton>
                          <QuartzButton
                            variant="default"
                            size="sm"
                            onClick={() => copyText("Markdown", promptPack.markdown)}
                          >
                            Copy Full Markdown
                          </QuartzButton>
                          <QuartzButton
                            variant="default"
                            size="sm"
                            onClick={() =>
                              copyText(
                                "asset-job.json",
                                JSON.stringify(promptPack.asset_job_snippet, null, 2),
                              )
                            }
                          >
                            Copy asset-job.json
                          </QuartzButton>
                          {copyFeedback ? (
                            <QuartzBadge tone="success" dot={false}>
                              {copyFeedback}
                            </QuartzBadge>
                          ) : null}
                        </div>
                        <pre className="gf-code">{promptPack.markdown}</pre>
                      </div>
                    )}
                  </QuartzCard>
                </div>
              ),
            },
          ]}
        />
      </main>

      {/* Style Bible Drawer */}
      <QuartzDrawer
        open={styleDrawerOpen}
        onOpenChange={setStyleDrawerOpen}
        title={`Style Bible — ${selectedProject}`}
        description="Stored in .gamefoundry/project.yaml inside this game repo."
      >
        {projectContext ? (
          <div className="space-y-3">
            <QuartzField label="Genre / World">
              <QuartzInput
                value={projectContext.genre}
                onChange={(e) =>
                  setProjectContext({ ...projectContext, genre: e.target.value })
                }
                placeholder="e.g., Dark fantasy gothic RPG"
              />
            </QuartzField>
            <QuartzField label="Art Style">
              <QuartzInput
                value={projectContext.art_style}
                onChange={(e) =>
                  setProjectContext({ ...projectContext, art_style: e.target.value })
                }
                placeholder="e.g., oil painting, candlelit, muted palette"
              />
            </QuartzField>
            <QuartzField label="Color Palette">
              <QuartzInput
                value={projectContext.color_palette}
                onChange={(e) =>
                  setProjectContext({ ...projectContext, color_palette: e.target.value })
                }
                placeholder="e.g., deep charcoal, warm amber, oxidized bronze"
              />
            </QuartzField>
            <QuartzField label="Audio / SFX Vibe">
              <QuartzInput
                value={projectContext.audio_vibe}
                onChange={(e) =>
                  setProjectContext({ ...projectContext, audio_vibe: e.target.value })
                }
                placeholder="e.g., gritty realistic Foley, damp stone reverb"
              />
            </QuartzField>
            <QuartzField label="Voice Direction">
              <QuartzInput
                value={projectContext.voice_direction}
                onChange={(e) =>
                  setProjectContext({ ...projectContext, voice_direction: e.target.value })
                }
                placeholder="e.g., grounded theatrical delivery, weathered voices"
              />
            </QuartzField>
            <QuartzField label="Negative Constraints (Avoid)">
              <QuartzInput
                value={projectContext.negative_constraints}
                onChange={(e) =>
                  setProjectContext({
                    ...projectContext,
                    negative_constraints: e.target.value,
                  })
                }
                placeholder="e.g., no neon, no cartoon outlines"
              />
            </QuartzField>

            {styleSaveMsg ? (
              <QuartzAlert tone="success" title="Saved">
                {styleSaveMsg}
              </QuartzAlert>
            ) : null}

            <div className="pt-2">
              <QuartzButton variant="primary" onClick={handleSaveStyleBible}>
                Save Style Bible to Repo
              </QuartzButton>
            </div>
          </div>
        ) : null}
      </QuartzDrawer>
    </div>
  );
}
