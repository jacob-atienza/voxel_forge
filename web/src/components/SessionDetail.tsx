import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Box,
  CheckCircle2,
  Copy,
  Download,
  Eye,
  EyeOff,
  Layers,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Sparkles,
  Square,
} from "lucide-react";
import { api, type JobSummary, type PublicConfig, type SessionDetail } from "@/lib/api";
import { GenerationAnalytics } from "@/components/GenerationAnalytics";
import { VoxelViewport } from "@/components/VoxelViewport";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Separator } from "@/components/ui/separator";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

interface SessionDetailProps {
  config: PublicConfig | null;
  sessionId: string;
  refreshKey?: number;
  onJobStarted: (job: JobSummary) => void;
  onSelectSession: (id: string) => void;
  onRefreshList: () => void;
}

const CRITERION_LABELS: Record<string, string> = {
  voxel_style_adherence: "Style (25%)",
  silhouette_and_proportions: "Silhouette (20%)",
  artistic_craftsmanship: "Craft (20%)",
  concept_fidelity: "Fidelity (15%)",
  palette_and_materials: "Palette (10%)",
  multi_angle_completeness: "Angles (10%)",
};

export function SessionDetailView({
  config,
  sessionId,
  refreshKey = 0,
  onJobStarted,
  onSelectSession,
  onRefreshList,
}: SessionDetailProps) {
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [selectedIter, setSelectedIter] = useState<string>("current");
  const [hiddenComponents, setHiddenComponents] = useState<Set<string>>(new Set());
  const [selectedComponent, setSelectedComponent] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [exportProfile, setExportProfile] = useState("roblox");
  const [exportFormats, setExportFormats] = useState("fbx,obj,glb");
  const [exportOpen, setExportOpen] = useState(false);
  const [lightboxImg, setLightboxImg] = useState<string | null>(null);

  const exposeInternals = config?.expose_internals ?? true;

  const loadDetail = async () => {
    setLoading(true);
    try {
      const data = await api.getSession(sessionId);
      setDetail(data);
      const isLowPoly =
        data.session?.generation_mode === "low_poly" || data.model?.mode === "low_poly";
      setExportProfile(isLowPoly ? "unity" : "roblox");
      setSelectedIter("current");
      setHiddenComponents(new Set());
      setSelectedComponent(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDetail();
  }, [sessionId, refreshKey]);

  const handleResume = async (extendBudget = false) => {
    setActionBusy("resume");
    setActionMsg(null);
    try {
      const job = extendBudget
        ? await api.refineSession(sessionId)
        : await api.resume(sessionId);
      onJobStarted(job);
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Resume failed");
    } finally {
      setActionBusy(null);
    }
  };

  const handleCancel = async () => {
    setActionBusy("cancel");
    setActionMsg(null);
    try {
      await api.cancelSession(sessionId);
      setActionMsg("Generation canceled; best available snapshot preserved.");
      await loadDetail();
      onRefreshList();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Cancel failed");
    } finally {
      setActionBusy(null);
    }
  };

  const handleDuplicate = async () => {
    setActionBusy("duplicate");
    setActionMsg(null);
    try {
      const dup = await api.duplicateSession(sessionId);
      onSelectSession(dup.id);
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Duplicate failed");
    } finally {
      setActionBusy(null);
    }
  };

  const handleExport = async () => {
    setActionBusy("export");
    setActionMsg(null);
    try {
      await api.exportModel(sessionId, exportProfile, exportFormats);
      setExportOpen(false);
      setActionMsg("Export completed.");
      await loadDetail();
      onRefreshList();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Export failed");
    } finally {
      setActionBusy(null);
    }
  };

  const handleRender = async () => {
    setActionBusy("render");
    setActionMsg(null);
    try {
      await api.renderModel(sessionId);
      setActionMsg("Render completed.");
      await loadDetail();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Render failed");
    } finally {
      setActionBusy(null);
    }
  };

  const toggleComponent = (name: string) => {
    setHiddenComponents((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin mr-2" />
        Loading asset...
      </div>
    );
  }

  if (!detail) {
    return <div className="text-sm text-muted-foreground">Asset not found.</div>;
  }

  const sess = detail.session;
  const phase = sess?.phase ?? "local";
  const isRunning = sess?.status === "running";
  const isResumable = detail.kind === "session" && phase !== "done" && !isRunning;
  const canRefine = detail.kind === "session" && phase === "done" && detail.model !== null;
  const evals = sess?.evaluations ?? [];
  const firstPassScore =
    sess?.first_pass_score ??
    (evals.length > 0 ? (evals[0].weighted_score ?? evals[0].score) : null);
  const currentScore =
    sess?.current_score ??
    (evals.length > 0
      ? (evals[evals.length - 1].weighted_score ?? evals[evals.length - 1].score)
      : null);
  const activeObjective =
    sess?.active_refinement_objective ||
    evals[evals.length - 1]?.refinement_objective ||
    evals[evals.length - 1]?.corrections?.[0] ||
    "";
  const refStatus = detail.reference_status ?? sess?.reference_status;
  const artisticRes = sess?.profile?.artistic_resolution ?? 32;
  const techRes = sess?.shape?.[0] ?? sess?.profile?.technical_resolution ?? 64;
  const usage = sess?.usage;
  const cachePct =
    usage?.input_tokens && usage.input_tokens > 0
      ? Math.round(((usage.cached_input_tokens ?? 0) / usage.input_tokens) * 100)
      : null;

  const statusText =
    sess?.status === "canceled"
      ? "Canceled"
      : sess?.status === "interrupted"
        ? "Failed / Interrupted"
        : sess?.review_status === "needs-review"
          ? "Needs Review"
          : phase === "done" || phase === "local"
            ? "Complete"
            : (sess?.stage_label ?? phase);

  const statusVariant =
    sess?.status === "canceled"
      ? "secondary"
      : sess?.status === "interrupted"
        ? "destructive"
        : sess?.review_status === "needs-review"
          ? "warning"
          : phase === "done"
            ? "success"
            : phase === "local"
              ? "secondary"
              : "warning";

  const activeIterationObj =
    selectedIter === "current"
      ? detail.iterations[detail.iterations.length - 1]
      : detail.iterations.find((it) => String(it.iteration) === selectedIter);
  const galleryImages =
    selectedIter === "current" && detail.final?.images && Object.keys(detail.final.images).length > 0
      ? detail.final.images
      : activeIterationObj?.images ?? {};
  const iterNum = selectedIter === "current" ? undefined : Number(selectedIter);
  const glbUrl = detail.model
    ? api.getPreviewGlbUrl(
        sessionId,
        iterNum,
        `${detail.model.state_hash ?? ""}-${refreshKey}`
      )
    : null;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-col gap-4 rounded-xl border bg-card p-5 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={statusVariant}>{statusText}</Badge>
            {exposeInternals && sess?.termination_reason && (
              <Badge variant="outline" className="font-mono text-[11px]">
                {sess.termination_reason}
              </Badge>
            )}
            {exposeInternals && sess && (
              <>
                <Badge variant="outline" className="font-mono">
                  pass {sess.iteration} (max {sess.limits?.iterations ?? "?"})
                </Badge>
                {firstPassScore !== null && (
                  <Badge variant="outline" className="font-mono">
                    first {firstPassScore.toFixed(1)}
                  </Badge>
                )}
                {currentScore !== null && (
                  <Badge variant="outline" className="font-mono">
                    current {currentScore.toFixed(1)}
                  </Badge>
                )}
                {typeof sess.best_score === "number" && sess.best_score >= 0 && (
                  <Badge variant="outline" className="font-mono text-emerald-400 border-emerald-500/30">
                    best {sess.best_score.toFixed(1)}/10 (pass {sess.best_iteration})
                  </Badge>
                )}
                {sess.generation_mode === "low_poly" || detail.model?.mode === "low_poly" ? (
                  <Badge variant="secondary" className="font-mono">
                    Low-Poly · Unity
                    {typeof detail.model?.part_count === "number"
                      ? ` · ${detail.model.part_count} parts`
                      : ""}
                  </Badge>
                ) : (
                  <Badge variant="secondary" className="font-mono">
                    art {artisticRes}³ / grid {techRes}³
                  </Badge>
                )}
                {sess.backend && (
                  <Badge variant="secondary" className="font-mono">
                    {sess.backend}
                    {sess.provider_model ? ` · ${sess.provider_model}` : ""}
                  </Badge>
                )}
              </>
            )}
          </div>
          <h1 className="text-lg font-semibold leading-snug">
            {sess?.prompt || detail.model?.name || detail.id}
          </h1>
          {sess?.last_error && sess.status === "interrupted" && (
            <div className="flex items-center gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-red-300">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{sess.last_error}</span>
            </div>
          )}
          {exposeInternals && (
            <div className="flex flex-wrap items-center gap-3 font-mono text-xs text-muted-foreground">
              <span>{detail.id}</span>
              {sess?.score_history && sess.score_history.length > 0 && (
                <span>
                  scores: {sess.score_history.map((s) => `${s.iteration}:${s.score.toFixed(1)}`).join(" → ")}
                </span>
              )}
            </div>
          )}
          {exposeInternals && activeObjective && (
            <div className="text-xs text-muted-foreground">
              <span className="font-medium text-foreground">Active objective: </span>
              {activeObjective}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {isRunning && (
            <Button variant="destructive" onClick={() => void handleCancel()} disabled={actionBusy !== null}>
              <Square className="h-3.5 w-3.5" />
              Cancel
            </Button>
          )}
          {isResumable && (
            <Button onClick={() => void handleResume(false)} disabled={actionBusy !== null}>
              {actionBusy === "resume" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4" />
              )}
              Resume
            </Button>
          )}
          {canRefine && (
            <Button
              variant="outline"
              onClick={() => void handleResume(true)}
              disabled={actionBusy !== null}
            >
              {actionBusy === "resume" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Plus className="h-4 w-4" />
              )}
              Refine Model
            </Button>
          )}
          {detail.kind === "session" && (
            <Button
              variant="outline"
              onClick={() => void handleDuplicate()}
              disabled={actionBusy !== null}
              title="Duplicate this asset into a new session"
            >
              <Copy className="h-4 w-4" />
              Duplicate
            </Button>
          )}
          {exposeInternals && (
            <Button variant="outline" onClick={handleRender} disabled={actionBusy !== null || !detail.model}>
              {actionBusy === "render" ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="h-4 w-4" />
              )}
              Render
            </Button>
          )}

          <Dialog open={exportOpen} onOpenChange={setExportOpen}>
            <DialogTrigger asChild>
              <Button variant="secondary" disabled={!detail.model}>
                <Download className="h-4 w-4" />
                Export
              </Button>
            </DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Export 3D Asset</DialogTitle>
                <DialogDescription>
                  Download game-ready 3D meshes with verified geometry and materials.
                </DialogDescription>
              </DialogHeader>
              <div className="space-y-4 py-2">
                <div className="space-y-1.5">
                  <label className="text-xs font-medium text-muted-foreground">Target Platform</label>
                  <Select value={exportProfile} onValueChange={setExportProfile}>
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="unity">Unity (FBX / GLB)</SelectItem>
                      <SelectItem value="roblox">Roblox Studio</SelectItem>
                      <SelectItem value="generic">Generic 3D</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <label className="text-xs font-medium text-muted-foreground">Formats</label>
                  <Select value={exportFormats} onValueChange={setExportFormats}>
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="fbx,obj,glb">FBX, OBJ, GLB</SelectItem>
                      <SelectItem value="glb">GLB only</SelectItem>
                      <SelectItem value="fbx">FBX only</SelectItem>
                      <SelectItem value="obj">OBJ only</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <Button className="w-full" onClick={handleExport} disabled={actionBusy === "export"}>
                  {actionBusy === "export" ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Exporting...
                    </>
                  ) : (
                    "Run Export"
                  )}
                </Button>
              </div>
            </DialogContent>
          </Dialog>
        </div>
      </div>

      {actionMsg && (
        <div className="flex items-center gap-2 rounded-lg border bg-card px-4 py-2.5 text-xs">
          <CheckCircle2 className="h-4 w-4 text-primary shrink-0" />
          <span>{actionMsg}</span>
        </div>
      )}

      {/* Main Tabs */}
      <Tabs defaultValue="viewport">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <TabsList>
            <TabsTrigger value="viewport">3D Viewport & Renders</TabsTrigger>
            {exposeInternals && (
              <TabsTrigger value="evaluations">
                Evaluations ({evals.length})
              </TabsTrigger>
            )}
            <TabsTrigger value="components">
              Components ({Object.keys(detail.model?.components ?? {}).length})
            </TabsTrigger>
            {exposeInternals && <TabsTrigger value="plan">Plan & Usage</TabsTrigger>}
            <TabsTrigger value="exports">
              Exports ({detail.final?.exports?.length ?? 0})
            </TabsTrigger>
          </TabsList>

          {exposeInternals && detail.iterations.length > 0 && (
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted-foreground">Snapshot:</span>
              <Select value={selectedIter} onValueChange={setSelectedIter}>
                <SelectTrigger className="h-8 w-48 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="current">
                    Best / Current Model {sess?.best_iteration ? `(iter ${sess.best_iteration})` : ""}
                  </SelectItem>
                  {detail.iterations.map((it) => (
                    <SelectItem key={it.iteration} value={String(it.iteration)}>
                      Iteration {it.iteration}
                      {sess?.best_iteration === it.iteration ? " (Best)" : ""}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
        </div>

        {/* Viewport & Renders Tab */}
        <TabsContent value="viewport" className="space-y-5">
          <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <VoxelViewport
                glbUrl={glbUrl}
                hiddenComponents={hiddenComponents}
                selectedComponent={selectedComponent}
                onSelectComponent={setSelectedComponent}
              />
            </div>

            <Card className="flex flex-col">
              <CardHeader className="pb-3">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-primary" />
                    Concept & Parts
                  </CardTitle>
                  {exposeInternals && refStatus && (
                    <Badge
                      variant={
                        refStatus.mode === "text-only"
                          ? "secondary"
                          : refStatus.verified
                            ? "success"
                            : "warning"
                      }
                      className="text-[10px]"
                    >
                      {refStatus.mode}
                    </Badge>
                  )}
                </div>
              </CardHeader>
              <CardContent className="space-y-4 flex-1">
                {detail.references.length > 0 ? (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
                      <span>Reference Concept</span>
                    </div>
                    <img
                      src={detail.references[0].url}
                      alt="Concept"
                      onClick={() => setLightboxImg(detail.references[0].url)}
                      className="w-full h-44 object-contain rounded-lg border bg-zinc-950 cursor-pointer hover:opacity-90 transition"
                    />
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed px-3 py-4 text-center text-xs text-muted-foreground">
                    No concept image attached.
                  </div>
                )}

                <Separator />

                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
                    <span>Parts Visibility</span>
                    {exposeInternals && (
                      <span>{detail.model?.voxel_count.toLocaleString() ?? 0} voxels</span>
                    )}
                  </div>
                  <ScrollArea className="h-48 pr-2">
                    <div className="space-y-1">
                      {Object.entries(detail.model?.components ?? {}).map(([name, info]) => {
                        const hidden = hiddenComponents.has(name);
                        const isSelected = selectedComponent === name;
                        return (
                          <div
                            key={name}
                            className={`flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-xs transition ${
                              isSelected
                                ? "bg-primary/15 text-foreground ring-1 ring-primary/40"
                                : "hover:bg-accent"
                            }`}
                          >
                            <button
                              type="button"
                              onClick={() => setSelectedComponent(isSelected ? null : name)}
                              className={`flex-1 text-left truncate ${
                                hidden ? "line-through text-muted-foreground" : ""
                              }`}
                            >
                              {name}
                            </button>
                            <button
                              type="button"
                              onClick={() => toggleComponent(name)}
                              className="flex items-center gap-2 text-muted-foreground font-mono pl-2 hover:text-foreground"
                              title={hidden ? "Show part" : "Hide part"}
                            >
                              {exposeInternals && info.voxel_count}
                              {hidden ? (
                                <EyeOff className="h-3.5 w-3.5" />
                              ) : (
                                <Eye className="h-3.5 w-3.5 text-primary" />
                              )}
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  </ScrollArea>
                </div>
              </CardContent>
            </Card>
          </div>

          {Object.keys(galleryImages).length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm">Multi-Angle Renders</CardTitle>
                <CardDescription>Click any view to inspect full resolution</CardDescription>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {Object.entries(galleryImages).map(([angle, url]) => (
                    <button
                      key={angle}
                      type="button"
                      onClick={() => setLightboxImg(url)}
                      className="group overflow-hidden rounded-lg border bg-zinc-950 text-left transition hover:border-primary/60"
                    >
                      <img
                        src={url}
                        alt={angle}
                        className="aspect-square w-full object-cover group-hover:scale-[1.02] transition"
                      />
                      <div className="px-2.5 py-1.5 text-[11px] font-mono text-muted-foreground border-t">
                        {angle}
                      </div>
                    </button>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* Evaluations Tab (Developer Mode only) */}
        {exposeInternals && (
          <TabsContent value="evaluations" className="space-y-4">
            {!evals.length ? (
              <Card>
                <CardContent className="py-10 text-center text-sm text-muted-foreground">
                  No multimodal evaluations recorded yet.
                </CardContent>
              </Card>
            ) : (
              evals.map((ev) => (
                <Card key={ev.iteration}>
                  <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <CardTitle className="text-base flex items-center gap-2">
                        Pass {ev.iteration}
                        {sess?.best_iteration === ev.iteration && (
                          <Badge variant="success">Best Snapshot</Badge>
                        )}
                        {ev.engineering_validation && (
                          <Badge
                            variant={ev.engineering_validation.passed ? "outline" : "destructive"}
                            className="font-mono text-[10px]"
                          >
                            Engineering: {ev.engineering_validation.passed ? "PASS" : "FAIL"}
                          </Badge>
                        )}
                      </CardTitle>
                      <Badge variant="outline" className="font-mono text-sm">
                        {(ev.weighted_score ?? ev.score).toFixed(1)} / 10
                      </Badge>
                    </div>
                    {ev.refinement_objective && (
                      <div className="text-xs text-primary pt-1">
                        Objective: {ev.refinement_objective}
                      </div>
                    )}
                    {ev.comparison_reason && (
                      <CardDescription className="pt-1">{ev.comparison_reason}</CardDescription>
                    )}
                  </CardHeader>
                  <CardContent className="space-y-4">
                    {ev.criteria_scores && (
                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                        {Object.entries(ev.criteria_scores).map(([k, val]) => (
                          <div key={k} className="rounded-md border px-2.5 py-1.5 text-xs">
                            <div className="text-[10px] text-muted-foreground">
                              {CRITERION_LABELS[k] ?? k}
                            </div>
                            <div className="font-mono font-semibold">{Number(val).toFixed(1)}</div>
                          </div>
                        ))}
                      </div>
                    )}

                    {ev.deficiencies && ev.deficiencies.length > 0 && (
                      <div className="space-y-1.5">
                        <div className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                          Targeted Deficiencies
                        </div>
                        <div className="divide-y rounded-md border text-xs">
                          {ev.deficiencies.map((d, idx) => (
                            <div key={idx} className="p-2.5 space-y-1">
                              <div className="flex items-center gap-2">
                                <Badge
                                  variant={
                                    d.severity === "critical" || d.severity === "major"
                                      ? "warning"
                                      : "secondary"
                                  }
                                  className="text-[10px]"
                                >
                                  {d.severity}
                                </Badge>
                                <span className="font-mono font-medium">{d.component}</span>
                                <span className="text-muted-foreground">({d.view_angle})</span>
                              </div>
                              <div className="text-foreground">{d.problem}</div>
                              <div className="text-muted-foreground">
                                Fix: {d.suggested_correction}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                      <div className="space-y-2">
                        <div className="text-xs font-semibold uppercase tracking-wider text-amber-400 flex items-center gap-1.5">
                          <AlertTriangle className="h-3.5 w-3.5" />
                          Criticisms
                        </div>
                        <ul className="space-y-1.5 text-xs text-muted-foreground list-disc pl-4">
                          {(ev.criticisms ?? []).map((c, idx) => (
                            <li key={idx}>{c}</li>
                          ))}
                        </ul>
                      </div>
                      <div className="space-y-2">
                        <div className="text-xs font-semibold uppercase tracking-wider text-emerald-400 flex items-center gap-1.5">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Targeted Corrections
                        </div>
                        <ul className="space-y-1.5 text-xs text-muted-foreground list-disc pl-4">
                          {(ev.corrections ?? []).map((c, idx) => (
                            <li key={idx}>{c}</li>
                          ))}
                        </ul>
                      </div>
                    </div>
                  </CardContent>
                </Card>
              ))
            )}
          </TabsContent>
        )}

        {/* Components & Palette Tab */}
        <TabsContent value="components" className="space-y-4">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader className="pb-3">
                <CardTitle className="text-sm flex items-center gap-2">
                  <Layers className="h-4 w-4 text-primary" />
                  Named Components
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="divide-y rounded-md border">
                  {Object.entries(detail.model?.components ?? {}).map(([name, info]) => (
                    <div
                      key={name}
                      className="flex items-center justify-between px-3 py-2 text-xs"
                    >
                      <div>
                        <div className="font-medium flex items-center gap-2">
                          {name}
                          {info.animated && (
                            <Badge variant="outline" className="text-[10px]">
                              animated
                            </Badge>
                          )}
                        </div>
                        {exposeInternals && (
                          <div className="font-mono text-[11px] text-muted-foreground">
                            pivot [{info.pivot.join(", ")}]
                          </div>
                        )}
                      </div>
                      {exposeInternals && (
                        <Badge variant="secondary" className="font-mono">
                          {info.voxel_count} voxels
                        </Badge>
                      )}
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm">Palette & Materials</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-2 gap-2">
                  {(detail.model?.palette ?? []).map((hex, i) => (
                    <div
                      key={`${hex}-${i}`}
                      className="flex items-center gap-2 rounded-md border p-1.5 text-xs font-mono"
                    >
                      <span
                        className="h-5 w-5 rounded border shrink-0"
                        style={{ backgroundColor: hex }}
                      />
                      <span className="truncate">{hex}</span>
                    </div>
                  ))}
                </div>
                <Separator />
                <div className="space-y-1.5">
                  {Object.entries(detail.model?.materials ?? {}).map(([name, spec]) => (
                    <div
                      key={name}
                      className="flex items-center justify-between text-xs text-muted-foreground"
                    >
                      <span className="font-medium text-foreground">{name}</span>
                      <span className="font-mono">
                        op:{spec.opacity ?? 1} r:{spec.roughness ?? 0.8}
                      </span>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        {usage && <p className="text-sm text-muted-foreground">Credits consumed: {usage.credits_consumed ?? 0} (preview accounting; payments disabled)</p>}
        {/* Plan & Usage Tab (Developer Mode only) */}
        {exposeInternals && (
          <TabsContent value="plan" className="space-y-4">
            <GenerationAnalytics sessionId={detail.id} />
            {usage && (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <Card>
                  <CardHeader className="p-4">
                    <CardDescription>Provider Calls</CardDescription>
                    <CardTitle className="text-lg font-mono">
                      {usage.calls ?? 0} / {sess?.limits?.calls ?? "-"}
                    </CardTitle>
                    <div className="text-[11px] text-muted-foreground font-mono">
                      turns: {usage.model_turns ?? "-"} · tools: {usage.tool_calls ?? "-"}
                    </div>
                  </CardHeader>
                </Card>
                <Card>
                  <CardHeader className="p-4">
                    <CardDescription>
                      Actual Total Tokens ({usage.token_source ?? "estimated"})
                    </CardDescription>
                    <CardTitle className="text-lg font-mono">
                      {(usage.total_tokens ?? usage.tokens ?? 0).toLocaleString()}
                    </CardTitle>
                    {typeof usage.reserved_tokens === "number" && usage.reserved_tokens > 0 && (
                      <div className="text-[11px] text-muted-foreground font-mono">
                        reserved: {usage.reserved_tokens.toLocaleString()}
                      </div>
                    )}
                  </CardHeader>
                </Card>
                <Card>
                  <CardHeader className="p-4">
                    <CardDescription>Input / Cached</CardDescription>
                    <CardTitle className="text-lg font-mono">
                      {(usage.input_tokens ?? 0).toLocaleString()}
                    </CardTitle>
                    <div className="text-[11px] text-muted-foreground font-mono">
                      cached: {(usage.cached_input_tokens ?? 0).toLocaleString()}
                      {cachePct !== null ? ` (${cachePct}%)` : ""}
                    </div>
                  </CardHeader>
                </Card>
                <Card>
                  <CardHeader className="p-4">
                    <CardDescription>Output / Reasoning</CardDescription>
                    <CardTitle className="text-lg font-mono">
                      {(usage.output_tokens ?? 0).toLocaleString()}
                    </CardTitle>
                    <div className="text-[11px] text-muted-foreground font-mono">
                      reasoning: {(usage.reasoning_tokens ?? 0).toLocaleString()}
                    </div>
                  </CardHeader>
                </Card>
                <Card>
                  <CardHeader className="p-4">
                    <CardDescription>Duration Breakdown</CardDescription>
                    <CardTitle className="text-lg font-mono">
                      {Math.round(usage.active_seconds ?? 0)}s active
                    </CardTitle>
                    <div className="text-[11px] text-muted-foreground font-mono">
                      render {Math.round(usage.render_seconds ?? 0)}s · export{" "}
                      {Math.round(usage.export_seconds ?? 0)}s
                    </div>
                  </CardHeader>
                </Card>
                <Card>
                  <CardHeader className="p-4">
                    <CardDescription>Resolution</CardDescription>
                    <CardTitle className="text-lg font-mono">
                      {artisticRes}³ / {techRes}³
                    </CardTitle>
                    <div className="text-[11px] text-muted-foreground font-mono">
                      {sess?.preset ?? "standard"} · {sess?.profile?.voxel_style ?? "chunky-voxel"}
                    </div>
                  </CardHeader>
                </Card>
              </div>
            )}
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm">Architecture Plan JSON</CardTitle>
              </CardHeader>
              <CardContent>
                <ScrollArea className="h-80 rounded-md border bg-zinc-950 p-3">
                  <pre className="font-mono text-xs text-zinc-300 whitespace-pre-wrap">
                    {detail.plan ? JSON.stringify(detail.plan, null, 2) : "No plan.json saved."}
                  </pre>
                </ScrollArea>
              </CardContent>
            </Card>
          </TabsContent>
        )}

        {/* Exports Tab */}
        <TabsContent value="exports">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm flex items-center gap-2">
                <Box className="h-4 w-4 text-primary" />
                Deliverable Files
              </CardTitle>
              <CardDescription>
                Download exported 3D asset files
              </CardDescription>
            </CardHeader>
            <CardContent>
              {!detail.final?.exports?.length ? (
                <div className="py-8 text-center text-sm text-muted-foreground">
                  No final exports yet. Click <strong>Export</strong> above to generate FBX, OBJ,
                  and GLB assets.
                </div>
              ) : (
                <div className="divide-y rounded-md border">
                  {detail.final.exports.map((file) => (
                    <div
                      key={file.name}
                      className="flex items-center justify-between px-3 py-2.5 text-xs"
                    >
                      <div className="flex items-center gap-3">
                        <span className="font-mono font-medium">{file.name}</span>
                        <span className="text-muted-foreground">
                          {(file.bytes / 1024).toFixed(1)} KB
                        </span>
                      </div>
                      <Button variant="ghost" size="sm" asChild>
                        <a href={file.url} download={file.name}>
                          <Download className="h-3.5 w-3.5 mr-1.5" />
                          Download
                        </a>
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* Lightbox Dialog */}
      <Dialog open={lightboxImg !== null} onOpenChange={() => setLightboxImg(null)}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>Render Preview</DialogTitle>
          </DialogHeader>
          {lightboxImg && (
            <img
              src={lightboxImg}
              alt="Full render"
              className="w-full max-h-[75vh] object-contain rounded-lg bg-zinc-950"
            />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
