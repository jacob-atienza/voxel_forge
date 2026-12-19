import { useEffect, useMemo, useState } from "react";
import { Boxes, Plus, RefreshCw, Search, Sparkles } from "lucide-react";
import {
  api,
  type DoctorStatus,
  type JobSummary,
  type PublicConfig,
  type SessionSummary,
} from "@/lib/api";
import { GeneratePanel } from "@/components/GeneratePanel";
import { SessionDetailView } from "@/components/SessionDetail";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";

export function App() {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [doctor, setDoctor] = useState<DoctorStatus | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [view, setView] = useState<"generate" | "session">("session");
  const [search, setSearch] = useState("");
  const [draftPrompt, setDraftPrompt] = useState("");
  const [activeJob, setActiveJob] = useState<JobSummary | null>(null);
  const [jobEvents, setJobEvents] = useState<Record<string, unknown>[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);

  const loadSessions = async () => {
    try {
      const { sessions: list } = await api.listSessions();
      setSessions(list);
      if (!selectedId && list.length > 0 && !activeJob) {
        setSelectedId(list[0].id);
        setView("session");
      } else if (list.length === 0) {
        setView("generate");
      }
    } catch {
      // ignore initial poll errors
    }
  };

  useEffect(() => {
    api
      .config()
      .then((cfg) => {
        setConfig(cfg);
        if (cfg.diagnostic_endpoints) {
          api.doctor().then(setDoctor).catch(() => {});
        }
      })
      .catch(() => {});

    api
      .listJobs()
      .then(({ jobs }) => {
        const running = jobs.find((j) => j.status === "running");
        if (running) {
          setActiveJob(running);
        }
      })
      .catch(() => {});

    void loadSessions();
  }, []);

  useEffect(() => {
    if (!activeJob) return;
    setJobEvents([]);
    const es = new EventSource(`/api/jobs/${activeJob.id}/events`);
    es.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(msg.data) as Record<string, unknown>;
        setJobEvents((prev) => [...prev, parsed]);
        if (typeof parsed.session === "string") {
          const slug = parsed.session.split(/[\\/]/).pop() || parsed.session;
          setActiveJob((prev) => (prev ? { ...prev, session: slug } : prev));
        }
        if (parsed.event === "geometry_processed") {
          setRefreshKey((k) => k + 1);
        }
        if (parsed.event === "job_finished") {
          const status = parsed.status === "completed" ? "completed" : "failed";
          setActiveJob((prev) => (prev ? { ...prev, status } : prev));
          setRefreshKey((k) => k + 1);
          void loadSessions();
          es.close();
        }
      } catch {
        // ignore parse errors
      }
    };
    es.onerror = () => {
      es.close();
    };
    return () => es.close();
  }, [activeJob?.id]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter(
      (s) => s.prompt.toLowerCase().includes(q) || s.id.toLowerCase().includes(q)
    );
  }, [sessions, search]);

  const handleJobCreated = (job: JobSummary) => {
    setActiveJob(job);
    setView("generate");
  };

  const exposeInternals = config?.expose_internals ?? true;

  return (
    <div className="flex h-screen w-full overflow-hidden bg-background text-foreground">
      {/* Sidebar */}
      <aside className="flex w-80 shrink-0 flex-col border-r bg-card/50">
        <div className="flex items-center justify-between px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/15 text-primary">
              <Boxes className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5 text-sm font-semibold tracking-tight">
                Voxel Forge
                {config && config.env !== "production" && (
                  <Badge variant="outline" className="px-1 py-0 text-[9px] font-mono">
                    {config.env}
                  </Badge>
                )}
              </div>
              <div className="text-[11px] text-muted-foreground">Asset Studio</div>
            </div>
          </div>
          <Button
            variant="ghost"
            size="icon"
            className="h-8 w-8"
            onClick={() => void loadSessions()}
            title="Refresh sessions"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </Button>
        </div>

        <div className="px-3 pb-3 space-y-2.5">
          <Button
            className="w-full justify-start"
            onClick={() => setView("generate")}
            variant={view === "generate" ? "default" : "secondary"}
          >
            <Plus className="h-4 w-4" />
            New Generation
          </Button>
          <div className="relative">
            <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter assets..."
              className="pl-8 h-8 text-xs"
            />
          </div>
        </div>

        <Separator />

        <ScrollArea className="flex-1 px-2 py-2">
          <div className="space-y-1">
            {filtered.map((item) => {
              const active = view === "session" && selectedId === item.id;
              const badgeLabel =
                item.status === "canceled"
                  ? "Canceled"
                  : item.status === "interrupted"
                    ? "Paused"
                    : item.review_status === "needs-review"
                      ? "Needs Review"
                      : exposeInternals
                        ? item.phase
                        : (item.stage_label ?? item.phase);
              const badgeVariant =
                item.status === "canceled"
                  ? "secondary"
                  : item.review_status === "needs-review"
                    ? "warning"
                    : item.phase === "done"
                      ? "success"
                      : item.phase === "local"
                        ? "secondary"
                        : "warning";

              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setSelectedId(item.id);
                    setView("session");
                  }}
                  className={cn(
                    "flex w-full items-start gap-2.5 rounded-lg p-2 text-left transition",
                    active
                      ? "bg-accent text-accent-foreground"
                      : "hover:bg-accent/50 text-muted-foreground hover:text-foreground"
                  )}
                >
                  <div className="h-11 w-11 shrink-0 overflow-hidden rounded-md border bg-zinc-950 flex items-center justify-center">
                    {item.thumbnail ? (
                      <img
                        src={item.thumbnail}
                        alt=""
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <Sparkles className="h-4 w-4 text-zinc-600" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="truncate text-xs font-medium text-foreground">
                      {item.prompt}
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Badge variant={badgeVariant} className="px-1.5 py-0 text-[10px]">
                        {badgeLabel}
                      </Badge>
                      {exposeInternals && item.generation_mode === "low_poly" && (
                        <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">
                          Low-Poly
                        </Badge>
                      )}
                      {exposeInternals &&
                        typeof item.best_score === "number" &&
                        item.best_score > 0 && (
                          <span className="font-mono text-[10px] text-muted-foreground">
                            {item.best_score.toFixed(1)}/10
                          </span>
                        )}
                    </div>
                  </div>
                </button>
              );
            })}
            {filtered.length === 0 && (
              <div className="px-3 py-8 text-center text-xs text-muted-foreground">
                No generated assets yet.
              </div>
            )}
          </div>
        </ScrollArea>

        {config?.diagnostic_endpoints && (
          <>
            <Separator />
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-[11px] text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <span
                  className={cn(
                    "h-2 w-2 rounded-full",
                    doctor?.blender_ready ? "bg-emerald-400" : "bg-amber-400"
                  )}
                />
                Blender {doctor?.blender_ready ? "OK" : "Missing"}
              </span>
              <span className="flex items-center gap-1.5">
                <span
                  className={cn(
                    "h-2 w-2 rounded-full",
                    doctor?.codex_ready ? "bg-emerald-400" : "bg-zinc-500"
                  )}
                />
                Codex {doctor?.codex_ready ? "OK" : "Off"}
              </span>
              <span className="flex items-center gap-1.5">
                <span
                  className={cn(
                    "h-2 w-2 rounded-full",
                    doctor?.antigravity_ready ? "bg-emerald-400" : "bg-zinc-500"
                  )}
                />
                Antigravity {doctor?.antigravity_ready ? "OK" : "Off"}
              </span>
            </div>
          </>
        )}
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-6xl p-6">
          {view === "generate" || !selectedId ? (
            <GeneratePanel
              config={config}
              doctor={doctor}
              draftPrompt={draftPrompt}
              onDraftPromptChange={setDraftPrompt}
              onJobCreated={handleJobCreated}
              activeJob={activeJob}
              jobEvents={jobEvents}
              onSelectSession={(id) => {
                setSelectedId(id);
                setView("session");
                void loadSessions();
              }}
            />
          ) : (
            <SessionDetailView
              config={config}
              sessionId={selectedId}
              refreshKey={refreshKey}
              onJobStarted={handleJobCreated}
              onSelectSession={(id) => {
                setSelectedId(id);
                setView("session");
                void loadSessions();
              }}
              onRefreshList={() => void loadSessions()}
            />
          )}
        </div>
      </main>
    </div>
  );
}

export default App;
