export type AssetKind = "image" | "sfx" | "voice" | "music";
export type AssetStatus = "missing" | "draft" | "final";

export interface FacetCount {
  name: string;
  count: number;
}

export interface IndexStatus {
  running: boolean;
  message: string;
  error: string | null;
}

export interface CatalogStats {
  total_assets: number;
  last_indexed_at: string | null;
  repos: string[];
  art_types: FacetCount[];
  licenses: FacetCount[];
  source_repos: FacetCount[];
  projects_dir: string;
  index_status: IndexStatus;
}

export interface OgaFile {
  url?: string;
  name?: string;
  size?: string;
}

export interface OgaAsset {
  id: number;
  url: string;
  title: string;
  art_type: string;
  author: string;
  description: string;
  tags: string[];
  licenses: string[];
  files: (OgaFile | string)[];
  preview_images: string[];
  source_repo: string;
}

export interface SearchResponse {
  total: number;
  page: number;
  limit: number;
  pages: number;
  items: OgaAsset[];
}

export interface ProjectSummary {
  name: string;
  has_context: boolean;
  is_git_repo: boolean;
  has_packs: boolean;
  pack_count: number;
}

export interface PackSummary {
  id: string;
  title: string;
  tagline: string;
  is_single_pack: boolean;
  has_pack_yaml: boolean;
  has_cast_yaml: boolean;
  relative_root: string;
}

export interface ProjectAssetItem {
  id: string;
  title: string;
  kind: AssetKind;
  raw_type: string;
  target: string;
  path: string;
  status: AssetStatus;
  file_exists: boolean;
  source: string;
  notes: string;
}

export interface PackAssetsResponse {
  project: string;
  pack_id: string;
  relative_root: string;
  summary: {
    total: number;
    missing: number;
    draft: number;
    final: number;
    exists_on_disk: number;
  };
  items: ProjectAssetItem[];
}

export interface ProjectContext {
  name: string;
  genre: string;
  art_style: string;
  color_palette: string;
  audio_vibe: string;
  voice_direction: string;
  allowed_licenses: string[];
  negative_constraints: string;
  pinned_assets: Record<string, unknown>[];
}

export interface PromptPackResponse {
  asset_kind: AssetKind;
  instructions: string;
  prompt: string;
  references: OgaAsset[];
  asset_job_snippet: Record<string, unknown>;
  markdown: string;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(body.detail || res.statusText);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getStats: () => request<CatalogStats>("/api/stats"),
  getIndexStatus: () => request<IndexStatus>("/api/index/status"),
  triggerIndex: () =>
    request<{ started: boolean; status: IndexStatus }>("/api/index", {
      method: "POST",
      body: JSON.stringify({ discover: true }),
    }),
  searchOga: (params: {
    q?: string;
    art_type?: string;
    license?: string;
    source_repo?: string;
    page?: number;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.art_type) qs.set("art_type", params.art_type);
    if (params.license) qs.set("license", params.license);
    if (params.source_repo) qs.set("source_repo", params.source_repo);
    qs.set("page", String(params.page ?? 1));
    qs.set("limit", String(params.limit ?? 18));
    return request<SearchResponse>(`/api/search?${qs.toString()}`);
  },
  listProjects: () =>
    request<{ projects_dir: string; projects: ProjectSummary[] }>("/api/projects"),
  listPacks: (project: string) =>
    request<{ project: string; packs: PackSummary[] }>(
      `/api/projects/${encodeURIComponent(project)}/packs`,
    ),
  listPackAssets: (project: string, packId: string) =>
    request<PackAssetsResponse>(
      `/api/projects/${encodeURIComponent(project)}/packs/${encodeURIComponent(packId)}/assets`,
    ),
  upsertPackAsset: (
    project: string,
    packId: string,
    payload: {
      id?: string;
      title: string;
      kind: AssetKind;
      path?: string;
      status?: AssetStatus;
      notes?: string;
    },
  ) =>
    request<PackAssetsResponse>(
      `/api/projects/${encodeURIComponent(project)}/packs/${encodeURIComponent(packId)}/assets`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  patchPackAsset: (
    project: string,
    packId: string,
    assetId: string,
    payload: Partial<{
      title: string;
      kind: AssetKind;
      path: string;
      status: AssetStatus;
      notes: string;
    }>,
  ) =>
    request<PackAssetsResponse>(
      `/api/projects/${encodeURIComponent(project)}/packs/${encodeURIComponent(packId)}/assets/${encodeURIComponent(assetId)}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),
  deletePackAsset: (project: string, packId: string, assetId: string) =>
    request<PackAssetsResponse>(
      `/api/projects/${encodeURIComponent(project)}/packs/${encodeURIComponent(packId)}/assets/${encodeURIComponent(assetId)}`,
      { method: "DELETE" },
    ),
  getProjectContext: (project: string) =>
    request<ProjectContext>(`/api/projects/${encodeURIComponent(project)}/context`),
  saveProjectContext: (project: string, ctx: ProjectContext) =>
    request<ProjectContext>(`/api/projects/${encodeURIComponent(project)}/context`, {
      method: "PUT",
      body: JSON.stringify(ctx),
    }),
  buildPromptPack: (payload: {
    project?: string | null;
    asset_id?: string | null;
    asset_kind: AssetKind;
    idea: string;
    reference_ids: number[];
  }) =>
    request<PromptPackResponse>("/api/prompt-pack", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
