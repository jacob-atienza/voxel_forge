export interface PublicConfig {
  env: "development" | "testing" | "production";
  expose_internals: boolean;
  diagnostic_endpoints: boolean;
  auth_required: boolean;
  billing_enabled: boolean;
  max_upload_bytes: number;
  allow_provider_selection: boolean;
}

export interface DoctorStatus {
  python: string;
  blender_ready: boolean;
  blender: string;
  codex_ready: boolean;
  codex: {
    ready: boolean;
    model?: string;
    models?: string[];
    error?: string;
  };
  antigravity_ready?: boolean;
  antigravity?: {
    ready: boolean;
    model?: string;
    models?: string[];
    error?: string;
  };
}

export interface UsageBreakdown {
  credits_consumed?: number;
  calls?: number;
  model_turns?: number;
  tool_calls?: number;
  tokens?: number;
  reserved_tokens?: number;
  input_tokens?: number;
  cached_input_tokens?: number;
  uncached_input_tokens?: number;
  output_tokens?: number;
  reasoning_tokens?: number;
  total_tokens?: number;
  token_source?: "none" | "provider" | "estimated" | "mixed";
  dollars?: number;
  active_seconds?: number;
  render_seconds?: number;
  export_seconds?: number;
  total_elapsed_seconds?: number;
}

export type GenerationMode = "voxel" | "low_poly";

export interface SessionSummary {
  id: string;
  kind: "session" | "model";
  generation_mode?: GenerationMode;
  updated_at: number;
  thumbnail: string | null;
  has_final: boolean;
  has_model: boolean;
  prompt: string;
  phase: string;
  stage_label?: string;
  status?: string;
  review_status?: string;
  termination_reason?: string;
  preset?: string;
  iteration?: number;
  first_pass_score?: number | null;
  current_score?: number | null;
  best_score?: number;
  best_iteration?: number;
  backend?: string;
  provider_model?: string | null;
  shape?: number[];
  artistic_resolution?: number[];
  profile_name?: string;
  usage?: UsageBreakdown;
  limits?: {
    iterations?: number;
    calls?: number;
    tokens?: number;
    dollars?: number;
    seconds?: number;
    quality_threshold?: number;
  };
}

export interface CriterionScores {
  voxel_style_adherence: number;
  silhouette_and_proportions: number;
  artistic_craftsmanship: number;
  concept_fidelity: number;
  palette_and_materials: number;
  multi_angle_completeness: number;
}

export interface DeficiencyItem {
  component: string;
  view_angle: string;
  problem: string;
  severity: "critical" | "major" | "minor" | "cosmetic";
  suggested_correction: string;
  expected_benefit: string;
}

export interface EvaluationItem {
  iteration: number;
  score: number;
  weighted_score?: number;
  criteria_scores?: CriterionScores | null;
  deficiencies?: DeficiencyItem[];
  refinement_objective?: string;
  accepted?: boolean;
  acceptance_gaps?: string[];
  engineering_validation?: {
    passed: boolean;
    occupied_voxels: number;
    triangles: number;
    mesh_objects: number;
    errors: string[];
  };
  stop_refining?: boolean;
  prefer_current?: boolean | null;
  comparison_reason?: string;
  silhouette?: string;
  proportions?: string;
  component_completeness?: string;
  materials_and_color?: string;
  craftsmanship?: string;
  spatial_coherence?: string;
  gameplay_readability?: string;
  multiple_angles?: string;
  animation_readiness?: string;
  criticisms?: string[];
  corrections?: string[];
}

export interface IterationInfo {
  iteration: number;
  name: string;
  images: Record<string, string>;
  has_model: boolean;
  report: Record<string, unknown> | null;
}

export interface ExportFile {
  name: string;
  bytes: number;
  url: string;
}

export interface ReferenceStatus {
  mode: string;
  verified: boolean;
  image_count: number;
  files: { path: string; exists: boolean; sha256?: string | null }[];
}

export interface SessionDetail {
  id: string;
  kind: "session" | "model";
  session: {
    generation_mode?: GenerationMode;
    prompt: string;
    phase: string;
    stage_label?: string;
    status?: string;
    review_status?: string;
    termination_reason?: string;
    last_error?: string;
    preset?: string;
    iteration: number;
    first_pass_score?: number | null;
    current_score?: number | null;
    best_score: number;
    best_iteration: number;
    score_history?: {
      iteration: number;
      score: number;
      best_score: number;
      accepted: boolean;
    }[];
    active_refinement_objective?: string;
    reference_mode?: string;
    reference_status?: ReferenceStatus;
    backend?: string;
    provider_model?: string;
    shape?: number[];
    profile?: {
      name: string;
      style: string;
      voxel_style?: string;
      technical_resolution?: number;
      artistic_resolution?: number;
      palette: string[];
      materials?: string;
    };
    evaluations?: EvaluationItem[];
    usage?: UsageBreakdown;
    limits?: {
      iterations?: number;
      calls?: number;
      tokens?: number;
      dollars?: number;
      seconds?: number;
      quality_threshold?: number;
    };
    context_audit?: {
      stage: string;
      schema_bytes: number;
      instructions_bytes: number;
      context_bytes: number;
      image_count: number;
      image_bytes: number;
    }[];
  } | null;
  plan: Record<string, unknown> | null;
  model: {
    mode?: GenerationMode;
    name: string;
    shape: number[];
    voxel_scale: number;
    voxel_count: number;
    part_count?: number;
    estimated_triangles?: number;
    triangle_budget?: number;
    state_hash?: string;
    palette: string[];
    materials: Record<
      string,
      {
        opacity?: number;
        roughness?: number;
        metallic?: number;
        emissive?: number;
      }
    >;
    components: Record<
      string,
      {
        voxel_count: number;
        pivot: number[];
        animated?: boolean;
        visible?: boolean;
        bounds?: { minimum: number[]; maximum: number[] };
      }
    >;
  } | null;
  iterations: IterationInfo[];
  final: {
    images: Record<string, string>;
    exports: ExportFile[];
  } | null;
  references: { name: string; url: string }[];
  concept_meta?: Record<string, unknown> | null;
  reference_status?: ReferenceStatus | null;
}

export interface JobSummary {
  id: string;
  kind: string;
  status: "running" | "completed" | "failed";
  returncode: number | null;
  session: string | null;
  created_at: number;
  event_count: number;
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data?.error || `Request failed (${res.status})`);
  }
  return data as T;
}

export const api = {
  config: () => fetchJson<PublicConfig>("/api/config"),
  doctor: () => fetchJson<DoctorStatus>("/api/doctor"),
  listJobs: () => fetchJson<{ jobs: JobSummary[] }>("/api/jobs"),
  listSessions: () => fetchJson<{ sessions: SessionSummary[] }>("/api/sessions"),
  getSession: (id: string) => fetchJson<SessionDetail>(`/api/sessions/${encodeURIComponent(id)}`),
  getPreviewGlbUrl: (id: string, iteration?: number, version?: string | number) => {
    const params = new URLSearchParams();
    if (iteration) params.set("iteration", String(iteration));
    if (version !== undefined) params.set("v", String(version));
    const qs = params.toString();
    return `/api/sessions/${encodeURIComponent(id)}/preview.glb${qs ? `?${qs}` : ""}`;
  },
  uploadReference: (filename: string, dataBase64: string) =>
    fetchJson<{ upload_ref: string; filename: string }>("/api/uploads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename, data_base64: dataBase64 }),
    }),
  generate: (payload: {
    prompt: string;
    generation_mode?: GenerationMode;
    export_profile?: string;
    preset?: "draft" | "standard" | "production";
    profile: string;
    model_key?: string;
    provider?: string;
    resolution?: number;
    iterations?: number;
    max_calls?: number;
    session_seconds?: number;
    concept_mode?: "auto" | "generate" | "none" | "reference";
    category?: string;
    upload_refs?: string[];
  }) =>
    fetchJson<JobSummary>("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  resume: (
    id: string,
    payload?: {
      iterations?: number;
      max_calls?: number;
      session_seconds?: number;
      preset?: "draft" | "standard" | "production";
    }
  ) =>
    fetchJson<JobSummary>(`/api/sessions/${encodeURIComponent(id)}/resume`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload ?? {}),
    }),
  refineSession: (id: string) =>
    fetchJson<JobSummary>(`/api/sessions/${encodeURIComponent(id)}/refine`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    }),
  cancelSession: (id: string) =>
    fetchJson<{ ok: boolean; status: string }>(
      `/api/sessions/${encodeURIComponent(id)}/cancel`,
      { method: "POST" }
    ),
  duplicateSession: (id: string) =>
    fetchJson<{ id: string; duplicated_from: string }>(
      `/api/sessions/${encodeURIComponent(id)}/duplicate`,
      { method: "POST" }
    ),
  exportModel: (id: string, profile: string, formats: string) =>
    fetchJson<{ ok: boolean; manifest: Record<string, unknown> }>(
      `/api/sessions/${encodeURIComponent(id)}/export`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile, formats }),
      }
    ),
  renderModel: (id: string) =>
    fetchJson<{ ok: boolean; report: Record<string, unknown> }>(
      `/api/sessions/${encodeURIComponent(id)}/render`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ resolution: 640, samples: 32 }),
      }
    ),
};
