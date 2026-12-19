import { useEffect, useRef, useState } from "react";
import {
  Sparkles,
  Play,
  AlertCircle,
  CheckCircle2,
  Loader2,
  Upload,
  X,
} from "lucide-react";
import {
  api,
  type DoctorStatus,
  type GenerationMode,
  type JobSummary,
  type PublicConfig,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ScrollArea } from "@/components/ui/scroll-area";

interface GeneratePanelProps {
  config: PublicConfig | null;
  doctor: DoctorStatus | null;
  draftPrompt: string;
  onDraftPromptChange: (value: string) => void;
  onJobCreated: (job: JobSummary) => void;
  activeJob: JobSummary | null;
  jobEvents: Record<string, unknown>[];
  onSelectSession: (id: string) => void;
}

const PRESET_DEFAULTS: Record<
  "draft" | "standard" | "production",
  { iterations: string; label: string; note: string }
> = {
  draft: {
    iterations: "1",
    label: "Fast Draft",
    note: "Fast 1-pass exploration (max 1 pass, 3 calls, 5 min).",
  },
  standard: {
    iterations: "3",
    label: "Balanced",
    note: "Balanced adaptive quality (max 3 passes, 7 calls, 10 min).",
  },
  production: {
    iterations: "5",
    label: "High Craft",
    note: "Thorough craftsmanship (max 5 passes, 13 calls, 20 min).",
  },
};

const PROGRESS_STAGES = [
  "Designing",
  "Building model",
  "Evaluating",
  "Refining",
  "Preparing exports",
  "Complete",
];

function resolveActiveStage(events: Record<string, unknown>[], jobStatus?: string): string {
  if (jobStatus === "completed") return "Complete";
  for (let i = events.length - 1; i >= 0; i--) {
    const ev = events[i];
    if (typeof ev.stage === "string") return ev.stage;
    if (ev.event === "session_phase" && typeof ev.phase === "string") {
      const map: Record<string, string> = {
        concept: "Designing",
        plan: "Designing",
        build: "Building model",
        render: "Evaluating",
        evaluate: "Evaluating",
        refine: "Refining",
        apply: "Refining",
        export: "Preparing exports",
        done: "Complete",
      };
      return map[ev.phase] ?? "Designing";
    }
  }
  return "Designing";
}

export function GeneratePanel({
  config,
  doctor,
  draftPrompt,
  onDraftPromptChange,
  onJobCreated,
  activeJob,
  jobEvents,
  onSelectSession,
}: GeneratePanelProps) {
  const [generationMode, setGenerationMode] = useState<GenerationMode>("voxel");
  const [preset, setPreset] = useState<"draft" | "standard" | "production">("standard");
  const [profile, setProfile] = useState("mutate-a-lab");
  const [models, setModels] = useState<{key: string; display_name: string; available: boolean; status?: string; provider?: string; estimated_credits?: Record<string, number>; service_status?: string}[]>([]);
  const [modelKey, setModelKey] = useState("");
  useEffect(() => { fetch("/api/models").then(r => r.json()).then(data => { const choices = data.models ?? []; setModels(choices); setModelKey(choices.find((model: {available: boolean}) => model.available)?.key ?? ""); }).catch(() => setModels([])); }, []);
  const [provider, setProvider] = useState("auto");
  const [conceptMode, setConceptMode] = useState<"auto" | "generate" | "none" | "reference">("none");
  const [resolution, setResolution] = useState("64");
  const [iterations, setIterations] = useState("3");
  const [category, setCategory] = useState("general");
  const [uploads, setUploads] = useState<{ upload_ref: string; filename: string }[]>([]);
  const [uploading, setUploading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const exposeInternals = config?.expose_internals ?? true;
  const allowProviderSelection = config?.allow_provider_selection ?? true;

  const handleGenerationModeChange = (mode: GenerationMode) => {
    setGenerationMode(mode);
    if (mode === "low_poly") {
      setProfile("unity-hard-surface");
    } else if (profile === "unity-hard-surface") {
      setProfile("mutate-a-lab");
    }
  };

  const handlePresetChange = (value: "draft" | "standard" | "production") => {
    setPreset(value);
    setIterations(PRESET_DEFAULTS[value].iterations);
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const reader = new FileReader();
      const b64: string = await new Promise((resolve, reject) => {
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("Failed to read file"));
        reader.readAsDataURL(file);
      });
      const res = await api.uploadReference(file.name, b64);
      setUploads((prev) => [...prev, res]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draftPrompt.trim()) return;
    if (conceptMode === "reference" && uploads.length === 0) { setError("Attach a reference image before generating."); return; }
    setSubmitting(true);
    setError(null);
    try {
      const job = await api.generate({
        prompt: draftPrompt.trim(),
        generation_mode: generationMode,
        export_profile: generationMode === "low_poly" ? "unity" : undefined,
        preset,
        profile,
        provider: allowProviderSelection && !modelKey ? provider : undefined,
        model_key: modelKey || undefined,
        concept_mode: uploads.length ? "auto" : conceptMode,
        resolution:
          exposeInternals && generationMode === "voxel" ? Number(resolution) || 64 : undefined,
        iterations: exposeInternals
          ? Number(iterations) || Number(PRESET_DEFAULTS[preset].iterations)
          : undefined,
        category: exposeInternals ? category.trim() || "general" : undefined,
        upload_refs: uploads.map((u) => u.upload_ref),
      });
      onJobCreated(job);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start generation");
    } finally {
      setSubmitting(false);
    }
  };

  const estimatedCredits = models.find(model => model.key === modelKey)?.estimated_credits?.[preset];
  const serviceStatus = models.find(model => model.key === modelKey)?.service_status;
  const providerProgress = [...jobEvents].reverse().find(event => event.event === "provider_progress");
  const currentStage = activeJob ? resolveActiveStage(jobEvents, activeJob.status) : null;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-4">
            <div>
              <CardTitle className="flex items-center gap-2 text-lg">
                <Sparkles className="h-5 w-5 text-primary" />
                {generationMode === "low_poly"
                  ? exposeInternals
                    ? "New Low-Poly Hard-Surface Generation (Unity)"
                    : "Create a Low-Poly 3D Asset"
                  : exposeInternals
                    ? "New Voxel Generation"
                    : "Create a 3D Voxel Asset"}
              </CardTitle>
              <CardDescription className="mt-1">
                {generationMode === "low_poly"
                  ? "Compose beveled hard-surface primitives, boolean cutouts, and PBR materials in meter scale for Unity."
                  : exposeInternals
                    ? "Design a 3D specification, build chunky editable voxels, render via Blender, and adaptively refine."
                    : "Describe the asset you want to build, optionally attach a reference image, and choose a quality tier."}
              </CardDescription>
            </div>
            {exposeInternals && doctor && (
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={doctor.codex_ready ? "success" : "warning"}>
                  Codex: {doctor.codex_ready ? doctor.codex.model || "Ready" : "Unavailable"}
                </Badge>
                <Badge variant={doctor.antigravity_ready ? "success" : "warning"}>
                  Antigravity:{" "}
                  {doctor.antigravity_ready ? doctor.antigravity?.model || "Ready" : "Unavailable"}
                </Badge>
                <Badge variant={doctor.blender_ready ? "success" : "destructive"}>
                  Blender: {doctor.blender_ready ? "Ready" : "Missing"}
                </Badge>
              </div>
            )}
          </div>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="space-y-1">
                <label className="text-xs font-medium text-muted-foreground">Generation Mode</label>
                <div className="inline-flex rounded-lg border bg-muted/40 p-0.5">
                  <button
                    type="button"
                    onClick={() => handleGenerationModeChange("voxel")}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                      generationMode === "voxel"
                        ? "bg-primary text-primary-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    Voxel
                  </button>
                  <button
                    type="button"
                    onClick={() => handleGenerationModeChange("low_poly")}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                      generationMode === "low_poly"
                        ? "bg-primary text-primary-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    Low-Poly Hard Surface (Unity)
                  </button>
                </div>
              </div>
              {generationMode === "low_poly" && (
                <Badge variant="secondary" className="font-mono text-[11px]">
                  Unity FBX/GLB · 1m scale · Beveled CSG
                </Badge>
              )}
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Prompt</label>
              <Textarea
                value={draftPrompt}
                onChange={(e) => onDraftPromptChange(e.target.value)}
                rows={3}
                placeholder={
                  generationMode === "low_poly"
                    ? "Describe the Unity low-poly hard-surface 3D asset (e.g., A sci-fi industrial battery generator with beveled steel casing, recessed vents, twin energy cells, and side handles)..."
                    : "Describe the 3D voxel asset you want to generate (e.g., A charming mint-green bubbling slime vat with a control console)..."
                }
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="hidden"
                onChange={handleFileUpload}
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={uploading || uploads.length >= 4}
                onClick={() => fileInputRef.current?.click()}
              >
                {uploading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />
                ) : (
                  <Upload className="h-3.5 w-3.5 mr-1.5" />
                )}
                Attach Reference Image
              </Button>
              {uploads.map((u) => (
                <Badge key={u.upload_ref} variant="secondary" className="gap-1.5 py-1">
                  <span>{u.filename}</span>
                  <button
                    type="button"
                    onClick={() =>
                      setUploads((prev) => prev.filter((item) => item.upload_ref !== u.upload_ref))
                    }
                    className="hover:text-foreground"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </Badge>
              ))}
            </div>

            <p className="text-sm text-muted-foreground">
              Estimated credits: {estimatedCredits ?? "Select a model"}. Preview credits only; payments are disabled.
              {serviceStatus === "overloaded" || serviceStatus === "timeout" ? " This model recently had a service interruption. You may retry or select another model." : ""}
            </p>
            <div
              className={
                exposeInternals
                  ? "grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-6"
                  : "grid grid-cols-1 gap-4 sm:grid-cols-2"
              }
            >
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">Quality</label>
                <Select
                  value={preset}
                  onValueChange={(v) => handlePresetChange(v as "draft" | "standard" | "production")}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="draft">Fast Draft</SelectItem>
                    <SelectItem value="standard">Balanced</SelectItem>
                    <SelectItem value="production">High Craft</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">Asset Style</label>
                <Select value={profile} onValueChange={setProfile}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {generationMode === "low_poly" ? (
                      <SelectItem value="unity-hard-surface">
                        {exposeInternals ? "unity-hard-surface (Unity)" : "Low-Poly Hard Surface"}
                      </SelectItem>
                    ) : (
                      <>
                        <SelectItem value="mutate-a-lab">
                          {exposeInternals ? "mutate-a-lab (32³ on 64³)" : "Collectible Toy Voxel"}
                        </SelectItem>
                        <SelectItem value="generic">
                          {exposeInternals ? "generic" : "General Voxel"}
                        </SelectItem>
                      </>
                    )}
                  </SelectContent>
                </Select>
              </div>

                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-muted-foreground">Model</label>
                    <Select value={modelKey} onValueChange={setModelKey}>
                      <SelectTrigger><SelectValue placeholder={models.some(model => model.available) ? "Select a model" : "No models available"} /></SelectTrigger>
                      <SelectContent>{models.map(model => <SelectItem key={model.key} value={model.key} disabled={!model.available}>{model.display_name}{model.status && !model.available ? ` — ${model.status}` : ""}</SelectItem>)}</SelectContent>
                    </Select>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-muted-foreground">
                      Design input
                    </label>
                    <Select
                      value={conceptMode}
                      onValueChange={(v) => setConceptMode(v as "auto" | "generate" | "none" | "reference")}
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {exposeInternals && <SelectItem value="auto">Auto Concept</SelectItem>}
                        {exposeInternals && <SelectItem value="generate">Generate Board</SelectItem>}
                        <SelectItem value="none">Model from prompt</SelectItem>
                        <SelectItem value="reference">Use uploaded reference</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

              {exposeInternals && (
                <>
                  {allowProviderSelection && (
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-muted-foreground">Provider</label>
                      <Select value={provider} onValueChange={(value) => { setProvider(value); const choice = models.find(model => model.available && (value === "auto" || model.provider === value)); setModelKey(choice?.key ?? ""); }}>
                        <SelectTrigger>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="auto">auto</SelectItem>
                          {Array.from(
                            new Set(
                              models
                                .map((model) => model.provider)
                                .filter((value): value is string => !!value)
                            )
                          ).map((value) => (
                            <SelectItem key={value} value={value}>
                              {value === "codex"
                                ? "Local Codex"
                                : value === "antigravity"
                                  ? "Local Antigravity"
                                  : value}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  )}

                  {generationMode === "voxel" && (
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-muted-foreground">
                        Technical Grid
                      </label>
                      <Input
                        type="number"
                        min={16}
                        max={128}
                        value={resolution}
                        onChange={(e) => setResolution(e.target.value)}
                      />
                    </div>
                  )}

                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-muted-foreground">
                      Max Pass Ceiling
                    </label>
                    <Input
                      type="number"
                      min={1}
                      max={10}
                      value={iterations}
                      onChange={(e) => setIterations(e.target.value)}
                    />
                  </div>
                </>
              )}
            </div>

            {exposeInternals && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
                <span>{PRESET_DEFAULTS[preset].note}</span>
                <span className="font-mono">
                  Category:{" "}
                  <input
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    className="w-24 bg-transparent border-b border-border text-foreground focus:outline-none"
                    aria-label="Category"
                  />
                </span>
              </div>
            )}

            {error && (
              <div className="flex items-center gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-red-300">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <div className="flex items-center justify-end gap-3 pt-1">
              <Button
                type="submit"
                disabled={!modelKey || !draftPrompt.trim() || submitting || activeJob?.status === "running"}
              >
                {submitting || activeJob?.status === "running" ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Generating...
                  </>
                ) : (
                  <>
                    <Play className="h-4 w-4" />
                    Generate 3D Asset
                  </>
                )}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {activeJob && (
        <Card>
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CardTitle className="text-base">
                  {exposeInternals ? (
                    <>
                      Live Job{" "}
                      <span className="font-mono text-xs text-muted-foreground">#{activeJob.id}</span>
                    </>
                  ) : (
                    "Generation Progress"
                  )}
                </CardTitle>
                <Badge
                  variant={
                    activeJob.status === "completed"
                      ? "success"
                      : activeJob.status === "failed"
                        ? "destructive"
                        : "warning"
                  }
                >
                  {activeJob.status === "running" ? (currentStage ?? "Running") : activeJob.status}
                </Badge>
              </div>
              {activeJob.session && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => onSelectSession(activeJob.session!)}
                >
                  <CheckCircle2 className="h-3.5 w-3.5 mr-1.5" />
                  Open Asset
                </Button>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {activeJob.status === "running" && providerProgress && (
              <p className="text-sm text-muted-foreground" role="status">
                {providerProgress.status === "receiving" ? "Receiving model response…" : providerProgress.status === "overloaded" ? "Model service is busy. Please try again later." : providerProgress.status === "timeout" ? "Model response timed out. Your session is saved." : "Waiting for model response…"}
              </p>
            )}
            {/* Meaningful Stage Stepper (shown in both dev and production) */}
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-6">
              {PROGRESS_STAGES.map((stage, idx) => {
                const currentIdx = currentStage ? PROGRESS_STAGES.indexOf(currentStage) : 0;
                const done = activeJob.status === "completed" || idx < currentIdx;
                const active = activeJob.status === "running" && idx === currentIdx;
                return (
                  <div
                    key={stage}
                    className={`rounded-lg border px-3 py-2 text-xs font-medium flex items-center gap-2 ${
                      active
                        ? "border-primary bg-primary/10 text-foreground"
                        : done
                          ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                          : "text-muted-foreground"
                    }`}
                  >
                    {active ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-primary shrink-0" />
                    ) : done ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                    ) : (
                      <span className="h-2 w-2 rounded-full bg-zinc-600 shrink-0" />
                    )}
                    <span className="truncate">{stage}</span>
                  </div>
                );
              })}
            </div>

            {exposeInternals && (
              <ScrollArea className="h-64 rounded-md border bg-zinc-950 p-3 font-mono text-xs">
                {jobEvents.length === 0 ? (
                  <div className="text-muted-foreground">Waiting for events...</div>
                ) : (
                  <div className="space-y-1.5">
                    {jobEvents.map((ev, i) => (
                      <div key={i} className="flex items-start gap-2 leading-relaxed">
                        <span className="text-zinc-500 select-none">[{i + 1}]</span>
                        <span className={ev.error ? "text-red-400" : "text-zinc-200"}>
                          {JSON.stringify(ev)}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </ScrollArea>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
