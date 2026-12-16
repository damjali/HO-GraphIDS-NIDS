"use client";

import { useEffect, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type {
  BenchConfig,
  BenchDataset,
  BenchStatus,
  BenchSummary,
  BenchmarkResponse,
  Comparison,
  MetricKey,
  Stat,
} from "@/lib/graphids/benchmark-types";

// Folder names the benchmark uses, shown to people under a friendlier name.
const DISPLAY_NAMES: Record<string, string> = {
  "FORTIGATE-INJECTED-v3": "fortigate_graphids.csv",
};
const displayName = (name: string) => DISPLAY_NAMES[name] ?? name;

// ---------- helpers ----------
export function configLabel(c: { numHops: number; hopMode: string }) {
  return c.numHops === 1 ? "1 hop (GraphIDS)" : `${c.numHops} hops, ${c.hopMode}`;
}
const shortLabel = (c: { numHops: number; hopMode: string }) =>
  c.numHops === 1 ? "1 hop" : `${c.numHops} hops · ${c.hopMode}`;

function num(v: number | null | undefined, d = 4) {
  return v === null || v === undefined || Number.isNaN(v) ? "-" : v.toFixed(d);
}
function pm(s: Stat | null, d = 4) {
  if (!s) return "-";
  return s.std === null ? s.mean.toFixed(d) : `${s.mean.toFixed(d)} ± ${s.std.toFixed(d)}`;
}
function duration(sec: number | null | undefined) {
  if (sec === null || sec === undefined) return "-";
  const s = Math.round(sec);
  if (s >= 3600) return `${Math.floor(s / 3600)}h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}m`;
  return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}
function mb(v: number | null | undefined) {
  return v === null || v === undefined ? "-" : v >= 1024 ? `${(v / 1024).toFixed(2)} GB` : `${Math.round(v)} MB`;
}

const VERDICT: Record<Comparison["verdict"], { text: string; cls: string }> = {
  better: { text: "Clearly better", cls: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" },
  worse: { text: "Clearly worse", cls: "bg-red-500/15 text-red-700 dark:text-red-300" },
  "within-noise": { text: "Within noise", cls: "bg-muted text-muted-foreground" },
  insufficient: { text: "Not enough seeds", cls: "bg-amber-500/15 text-amber-700 dark:text-amber-300" },
};
function VerdictBadge({ c }: { c: Comparison | null | undefined }) {
  if (!c) return <span className="text-muted-foreground">-</span>;
  const v = VERDICT[c.verdict];
  return (
    <Badge variant="outline" className={`border-transparent ${v.cls}`}>
      {v.text}
    </Badge>
  );
}
function delta(c: Comparison | null | undefined, d = 4) {
  return c ? `${c.delta >= 0 ? "+" : ""}${c.delta.toFixed(d)}` : "-";
}

// ---------- data hook ----------
export function useBenchmark() {
  const [data, setData] = useState<BenchmarkResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const running = data?.status?.alive === true;
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const r = await fetch("/api/benchmark");
        const body = (await r.json()) as BenchmarkResponse;
        if (cancelled) return;
        setData(body);
        setError(null);
        timer = setTimeout(tick, body.status?.alive ? 5000 : 30000);
      } catch (e) {
        if (cancelled) return;
        setError((e as Error).message);
        timer = setTimeout(tick, 10000);
      }
    };
    tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [running]);
  return { data, error };
}

// ---------- status ----------
export function StatusBanner({ status, summary, dir }: { status: BenchStatus | null; summary: BenchSummary | null; dir: string }) {
  if (!status && summary?.datasets.length) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Benchmark status unavailable</CardTitle>
          <CardDescription>
            The progress file is missing or damaged (for example after a crash or power cut). The{" "}
            {summary.counts.completed} finished runs below are intact. Run the benchmark command again to continue.
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }
  if (!status) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>No benchmark has been run yet</CardTitle>
          <CardDescription>
            Results appear here as soon as the script finishes its first run. Start it from the
            terminal (nothing is started by this page):
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <pre className="rounded-md bg-muted p-3 text-xs">{`backend\\graphids\\.venv\\Scripts\\python.exe backend\\benchmark\\run_benchmark.py --dry-run   # plan only
backend\\graphids\\.venv\\Scripts\\python.exe backend\\benchmark\\run_benchmark.py             # full run`}</pre>
          <p className="text-muted-foreground">
            Reading from <code>{dir}</code>. Details: <code>backend/benchmark/README.md</code>.
          </p>
        </CardContent>
      </Card>
    );
  }
  const total = status.plan?.total ?? summary?.counts.planned ?? 0;
  const finished = status.done + status.failed + status.skipped;
  const pct = total ? Math.min(100, (finished / total) * 100) : 0;
  const cur = status.current;
  const stateText = { running: "Running", finished: "Finished", stopped: "Stopped" }[status.state];
  const stateCls = {
    running: "bg-blue-500/15 text-blue-700 dark:text-blue-300",
    finished: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
    stopped: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  }[status.state];
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>Benchmark</CardTitle>
          <Badge variant="outline" className={`border-transparent ${stateCls}`}>
            {stateText}
          </Badge>
        </div>
        <CardDescription>
          {finished} of {total} runs accounted for ({status.done} completed, {status.failed} failed
          {status.skipped ? `, ${status.skipped} already done` : ""}).
          {status.state === "stopped" && " Run the same command again to continue; finished runs are kept."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div
          role="progressbar"
          aria-valuenow={Math.round(pct)}
          aria-valuemin={0}
          aria-valuemax={100}
          className="h-2 overflow-hidden rounded-full bg-muted"
        >
          <div className="h-full bg-[#257de0] dark:bg-[#338ced]" style={{ width: `${pct}%` }} />
        </div>
        {cur && (
          <p className="text-sm">
            Now: <strong>{cur.dataset}</strong>, {cur.config}, seed {cur.seed}{" "}
            <span className="text-muted-foreground">
              ({cur.phase === "preparing" ? "preparing data" : `epoch ${cur.epoch}${cur.maxEpochs ? `/${cur.maxEpochs}` : ""}`}
              {cur.valPrAuc != null ? `, validation PR-AUC ${cur.valPrAuc.toFixed(4)}` : ""})
            </span>
          </p>
        )}
        {status.startedAt && (
          <p className="text-xs text-muted-foreground">
            Started {new Date(status.startedAt).toLocaleString()}
            {status.updatedAt ? `, last update ${new Date(status.updatedAt).toLocaleTimeString()}` : ""}.
            Updates every few seconds while the script runs.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

// ---------- overview ----------
function bestConfig(ds: BenchDataset, key: "prAuc" | "f1") {
  return ds.configs.find((c) => c.id === ds.best[key]) ?? null;
}

export function Overview({ summary, onOpen }: { summary: BenchSummary; onOpen: (name: string) => void }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Best hop count per dataset</CardTitle>
        <CardDescription>
          Highest mean test PR-AUC over seeds. “Clearly better” means the best configuration’s seeds all beat
          every seed of 1 hop (ranges do not overlap).
        </CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Dataset</TableHead>
              <TableHead>Best by PR-AUC</TableHead>
              <TableHead className="text-right">PR-AUC (mean ± std)</TableHead>
              <TableHead className="text-right">vs 1 hop</TableHead>
              <TableHead>Verdict</TableHead>
              <TableHead>Best by macro F1</TableHead>
              <TableHead className="text-right">Runs</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {summary.datasets.map((ds) => {
              const b = bestConfig(ds, "prAuc");
              const f = bestConfig(ds, "f1");
              const done = ds.configs.reduce((a, c) => a + c.counts.completed, 0);
              const planned = ds.configs.reduce((a, c) => a + c.counts.planned, 0);
              const baseIsBest = b && b.id === ds.baseline;
              return (
                <TableRow key={ds.name} className="cursor-pointer" onClick={() => onOpen(ds.name)}>
                  <TableCell className="font-medium">{displayName(ds.name)}</TableCell>
                  <TableCell>{b ? configLabel(b) : "-"}</TableCell>
                  <TableCell className="text-right tabular-nums">{pm(b?.metrics.prAuc ?? null)}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {baseIsBest ? "baseline" : delta(ds.verdict.bestVsBaseline)}
                  </TableCell>
                  <TableCell>
                    {baseIsBest ? (
                      <span className="text-muted-foreground">1 hop is best</span>
                    ) : (
                      <VerdictBadge c={ds.verdict.bestVsBaseline} />
                    )}
                  </TableCell>
                  <TableCell>{f ? configLabel(f) : "-"}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {done}/{planned}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        <p className="mt-3 text-xs text-muted-foreground">Click a row to open that dataset.</p>
      </CardContent>
    </Card>
  );
}

// ---------- dot plot ----------
const METRICS: { key: MetricKey; label: string; fmt: (v: number) => string; zoom: boolean }[] = [
  { key: "prAuc", label: "PR-AUC (higher is better)", fmt: (v) => v.toFixed(4), zoom: true },
  { key: "f1", label: "Macro F1 (higher is better)", fmt: (v) => v.toFixed(4), zoom: true },
  { key: "trainSeconds", label: "Training time", fmt: duration, zoom: false },
  { key: "epochs", label: "Epochs", fmt: (v) => v.toFixed(0), zoom: false },
  { key: "peakGpuMb", label: "Peak GPU memory", fmt: mb, zoom: false },
  { key: "peakRamMb", label: "Peak RAM", fmt: mb, zoom: false },
];

function niceTicks(lo: number, hi: number, count = 5) {
  if (hi <= lo) return [lo];
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toFixed(12));
  return out;
}

const W = 720;
const ROW = 44;
const M = { l: 130, r: 24, t: 12, b: 34 };

function DotPlot({ ds, metric }: { ds: BenchDataset; metric: (typeof METRICS)[number] }) {
  const [hover, setHover] = useState<{ x: number; y: number; lines: string[] } | null>(null);
  const rows = ds.configs.filter((c) => c.metrics[metric.key]);
  const all = rows.flatMap((c) => c.metrics[metric.key]!.values);
  if (!rows.length) return <p className="text-sm text-muted-foreground">No completed runs yet.</p>;

  let lo = Math.min(...all);
  let hi = Math.max(...all);
  const pad = (hi - lo || Math.abs(hi) * 0.02 || 0.01) * 0.15;
  lo = metric.zoom ? lo - pad : Math.min(0, lo);
  hi = hi + pad;
  const ticks = niceTicks(lo, hi);
  const d0 = Math.min(lo, ticks[0]);
  const d1 = Math.max(hi, ticks[ticks.length - 1]);
  const H = M.t + rows.length * ROW + M.b;
  const x = (v: number) => M.l + ((v - d0) / (d1 - d0 || 1)) * (W - M.l - M.r);
  const best = ds.best[metric.key === "f1" ? "f1" : "prAuc"];

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${metric.label} per configuration, one dot per seed`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(t)} x2={x(t)} y1={M.t} y2={H - M.b} className="stroke-border" strokeWidth={1} />
            <text x={x(t)} y={H - M.b + 18} textAnchor="middle" className="fill-muted-foreground text-[11px]">
              {metric.fmt(t)}
            </text>
          </g>
        ))}
        {rows.map((c, i) => {
          const s = c.metrics[metric.key]!;
          const cy = M.t + i * ROW + ROW / 2;
          const isBest = c.id === best;
          return (
            <g key={c.id}>
              <text x={M.l - 10} y={cy + 4} textAnchor="end" className={`text-[12px] ${isBest ? "fill-foreground font-semibold" : "fill-muted-foreground"}`}>
                {shortLabel(c)}
              </text>
              {s.std !== null && (
                <g className="stroke-[#257de0] dark:stroke-[#338ced]" strokeWidth={2}>
                  <line x1={x(s.mean - s.std)} x2={x(s.mean + s.std)} y1={cy} y2={cy} />
                  <line x1={x(s.mean - s.std)} x2={x(s.mean - s.std)} y1={cy - 5} y2={cy + 5} />
                  <line x1={x(s.mean + s.std)} x2={x(s.mean + s.std)} y1={cy - 5} y2={cy + 5} />
                </g>
              )}
              {/* mean marker */}
              <line x1={x(s.mean)} x2={x(s.mean)} y1={cy - 13} y2={cy + 13} className="stroke-foreground" strokeWidth={2} />
              {s.values.map((v, k) => (
                <circle
                  key={k}
                  cx={x(v)}
                  cy={cy}
                  r={5}
                  strokeWidth={2}
                  className="cursor-default fill-[#257de0] stroke-card dark:fill-[#338ced]"
                  onMouseEnter={() =>
                    setHover({
                      x: (x(v) / W) * 100,
                      y: (cy / H) * 100,
                      lines: [configLabel(c), `Seed run ${k + 1} of ${s.n}: ${metric.fmt(v)}`, `Mean ${metric.fmt(s.mean)}`],
                    })
                  }
                  onMouseLeave={() => setHover(null)}
                />
              ))}
            </g>
          );
        })}
      </svg>
      {hover && (
        <div
          className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-[130%] rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow"
          style={{ left: `${hover.x}%`, top: `${hover.y}%` }}
        >
          {hover.lines.map((l, i) => (
            <div key={i} className={i === 0 ? "font-medium" : ""}>
              {l}
            </div>
          ))}
        </div>
      )}
      <p className="mt-1 text-xs text-muted-foreground">
        Dots: one per seed. Black bar: mean. Line: mean ± one standard deviation.
        {metric.zoom && " The axis does not start at zero, so differences look larger than they are; read the numbers."}
      </p>
    </div>
  );
}

// ---------- per dataset ----------
function ConfigTable({ ds }: { ds: BenchDataset }) {
  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Configuration</TableHead>
            <TableHead className="text-right">Runs</TableHead>
            <TableHead className="text-right">PR-AUC</TableHead>
            <TableHead className="text-right">Range</TableHead>
            <TableHead className="text-right">Δ vs 1 hop</TableHead>
            <TableHead>Verdict</TableHead>
            <TableHead className="text-right">Seeds won</TableHead>
            <TableHead className="text-right">p (hint)</TableHead>
            <TableHead className="text-right">Macro F1</TableHead>
            <TableHead className="text-right">Epochs</TableHead>
            <TableHead className="text-right">Train time</TableHead>
            <TableHead className="text-right">GPU</TableHead>
            <TableHead className="text-right">RAM</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {ds.configs.map((c) => {
            const m = c.metrics;
            const v = c.vsBaseline?.prAuc;
            return (
              <TableRow key={c.id} className={c.id === ds.best.prAuc ? "bg-muted/50" : ""}>
                <TableCell className="font-medium">
                  {configLabel(c)}
                  {c.id === ds.best.prAuc && <Badge className="ml-2" variant="secondary">best</Badge>}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {c.counts.completed}/{c.counts.planned}
                  {c.counts.failed > 0 && <span className="text-red-600 dark:text-red-400"> ({c.counts.failed} failed)</span>}
                </TableCell>
                <TableCell className="text-right tabular-nums">{pm(m.prAuc)}</TableCell>
                <TableCell className="text-right tabular-nums text-muted-foreground">
                  {m.prAuc ? `${m.prAuc.min.toFixed(4)} – ${m.prAuc.max.toFixed(4)}` : "-"}
                </TableCell>
                <TableCell className="text-right tabular-nums">{c.id === ds.baseline ? "baseline" : delta(v)}</TableCell>
                <TableCell>{c.id === ds.baseline ? <span className="text-muted-foreground">-</span> : <VerdictBadge c={v} />}</TableCell>
                <TableCell className="text-right tabular-nums">{v ? `${v.wins}/${v.pairs}` : "-"}</TableCell>
                <TableCell className="text-right tabular-nums">{v?.p != null ? v.p.toFixed(3) : "-"}</TableCell>
                <TableCell className="text-right tabular-nums">{pm(m.f1)}</TableCell>
                <TableCell className="text-right tabular-nums">{m.epochs ? m.epochs.mean.toFixed(0) : "-"}</TableCell>
                <TableCell className="text-right tabular-nums">{m.trainSeconds ? duration(m.trainSeconds.mean) : "-"}</TableCell>
                <TableCell className="text-right tabular-nums">{m.peakGpuMb ? mb(m.peakGpuMb.mean) : "-"}</TableCell>
                <TableCell className="text-right tabular-nums">{m.peakRamMb ? mb(m.peakRamMb.mean) : "-"}</TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

function AttackTable({ ds }: { ds: BenchDataset }) {
  const cfgs = ds.configs.filter((c) => Object.keys(c.attacks).length);
  if (!cfgs.length || !ds.attackOrder.length)
    return <p className="text-sm text-muted-foreground">No per-attack results (run without --no-attacks to get them).</p>;
  const benign = (c: BenchConfig) => Object.entries(c.attacks).find(([k]) => k.toLowerCase() === "benign")?.[1];
  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Attack type</TableHead>
            <TableHead className="text-right">Test flows</TableHead>
            {cfgs.map((c) => (
              <TableHead key={c.id} className="min-w-32">{shortLabel(c)}</TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {ds.attackOrder.map((a) => {
            const total = Math.max(...cfgs.map((c) => c.attacks[a]?.total ?? 0));
            return (
              <TableRow key={a}>
                <TableCell className="font-medium">{a}</TableCell>
                <TableCell className="text-right tabular-nums">{total.toLocaleString()}</TableCell>
                {cfgs.map((c) => {
                  const s = c.attacks[a];
                  return (
                    <TableCell key={c.id}>
                      {s ? (
                        <div className="flex items-center gap-2">
                          <div className="h-2 w-16 overflow-hidden rounded-full bg-muted">
                            <div className="h-full bg-[#257de0] dark:bg-[#338ced]" style={{ width: `${s.mean * 100}%` }} />
                          </div>
                          <span className="tabular-nums text-xs">{(s.mean * 100).toFixed(1)}%</span>
                        </div>
                      ) : (
                        "-"
                      )}
                    </TableCell>
                  );
                })}
              </TableRow>
            );
          })}
          <TableRow>
            <TableCell className="font-medium">Benign (false alarms, lower is better)</TableCell>
            <TableCell />
            {cfgs.map((c) => {
              const b = benign(c);
              return (
                <TableCell key={c.id} className="tabular-nums text-xs">
                  {b ? `${(b.mean * 100).toFixed(1)}%` : "-"}
                </TableCell>
              );
            })}
          </TableRow>
        </TableBody>
      </Table>
      <p className="mt-2 text-xs text-muted-foreground">
        Share of each attack type’s test flows that the model flagged, averaged over seeds. Labels are read only after scoring.
      </p>
    </div>
  );
}

function RunsTable({ ds }: { ds: BenchDataset }) {
  const cfg = useMemo(() => new Map(ds.configs.map((c) => [c.id, c])), [ds]);
  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Configuration</TableHead>
            <TableHead className="text-right">Seed</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">PR-AUC</TableHead>
            <TableHead className="text-right">Macro F1</TableHead>
            <TableHead className="text-right">Epochs (best)</TableHead>
            <TableHead className="text-right">Train time</TableHead>
            <TableHead className="text-right">GPU</TableHead>
            <TableHead className="text-right">RAM</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {ds.runs.map((r) => {
            const c = cfg.get(r.config);
            const failed = r.status === "failed";
            return (
              <TableRow key={`${r.config}-${r.seed}`}>
                <TableCell>{c ? configLabel(c) : r.config}</TableCell>
                <TableCell className="text-right tabular-nums">{r.seed}</TableCell>
                <TableCell>
                  {failed ? (
                    <span title={r.error ?? ""} className="text-red-600 dark:text-red-400">
                      Failed{r.failureKind ? `: ${r.failureKind === "gpu-oom" ? "GPU out of memory" : r.failureKind === "ram-oom" ? "RAM out of memory" : "error"}` : ""}
                    </span>
                  ) : (
                    r.status ?? "-"
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">{num(r.prAuc)}</TableCell>
                <TableCell className="text-right tabular-nums">{num(r.f1)}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {r.epochs ?? "-"}
                  {r.bestEpoch ? ` (${r.bestEpoch})` : ""}
                </TableCell>
                <TableCell className="text-right tabular-nums">{duration(r.trainSeconds)}</TableCell>
                <TableCell className="text-right tabular-nums">{mb(r.peakGpuMb)}</TableCell>
                <TableCell className="text-right tabular-nums">{mb(r.peakRamMb)}</TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

export function DatasetView({ ds }: { ds: BenchDataset }) {
  const [metricKey, setMetricKey] = useState<MetricKey>("prAuc");
  const [asTable, setAsTable] = useState(false);
  const metric = METRICS.find((m) => m.key === metricKey)!;
  const best = bestConfig(ds, "prAuc");
  const v = ds.verdict.bestVsBaseline;
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{displayName(ds.name)}</CardTitle>
          <CardDescription>
            {best
              ? best.id === ds.baseline
                ? "The single-hop model has the highest mean PR-AUC here."
                : `Best by mean PR-AUC: ${configLabel(best)}${v ? ` (${delta(v)} vs 1 hop, ${VERDICT[v.verdict].text.toLowerCase()})` : ""}.`
              : "No completed runs yet."}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            {METRICS.map((m) => (
              <button
                key={m.key}
                type="button"
                onClick={() => setMetricKey(m.key)}
                aria-pressed={m.key === metricKey}
                className={`rounded-md border px-2.5 py-1 text-xs ${m.key === metricKey ? "bg-primary text-primary-foreground" : "hover:bg-muted"}`}
              >
                {m.label.replace(" (higher is better)", "")}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setAsTable((t) => !t)}
              aria-pressed={asTable}
              className="ml-auto rounded-md border px-2.5 py-1 text-xs hover:bg-muted"
            >
              {asTable ? "Show chart" : "Show as table"}
            </button>
          </div>
          {asTable ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Configuration</TableHead>
                  <TableHead className="text-right">Mean ± std</TableHead>
                  <TableHead className="text-right">Per seed</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {ds.configs.map((c) => {
                  const s = c.metrics[metric.key];
                  return (
                    <TableRow key={c.id}>
                      <TableCell>{configLabel(c)}</TableCell>
                      <TableCell className="text-right tabular-nums">{s ? (s.std === null ? metric.fmt(s.mean) : `${metric.fmt(s.mean)} ± ${metric.fmt(s.std)}`) : "-"}</TableCell>
                      <TableCell className="text-right tabular-nums text-muted-foreground">{s ? s.values.map(metric.fmt).join(", ") : "-"}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          ) : (
            <DotPlot ds={ds} metric={metric} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>All configurations</CardTitle>
          <CardDescription>Mean ± sample standard deviation over seeds.</CardDescription>
        </CardHeader>
        <CardContent>
          <ConfigTable ds={ds} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Detection per attack type</CardTitle>
        </CardHeader>
        <CardContent>
          <AttackTable ds={ds} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Every run</CardTitle>
          <CardDescription>Failed runs are listed with the reason; they are not included in any mean.</CardDescription>
        </CardHeader>
        <CardContent>
          <RunsTable ds={ds} />
        </CardContent>
      </Card>
    </div>
  );
}

export function HowToRead() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>How to read this page</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm text-muted-foreground">
        <p>
          <strong className="text-foreground">1 hop</strong> is the original GraphIDS. <strong className="text-foreground">2 and 3 hops</strong>{" "}
          are HO-GraphIDS, which also looks at neighbours of neighbours; <em>edge</em> and <em>node</em> are the two ways of aggregating them.
        </p>
        <p>
          Each configuration is trained several times with different seeds (random starting points) on the same data split. The mean tells you the typical
          result; the spread tells you how much it moves by chance.
        </p>
        <p>
          <strong className="text-foreground">Clearly better</strong> is a strict test: every seed of the candidate beats every seed of 1 hop. “Within noise” means
          the difference is no larger than the run-to-run variation, so it should not be reported as an improvement. With only a few seeds this is
          a cautious guide, not proof. The p-value is a hint, not a verdict.
        </p>
        <p>
          PR-AUC is the main score (how well attacks are ranked above benign traffic). Per-attack detection and false alarms show where a model gains or loses.
        </p>
      </CardContent>
    </Card>
  );
}

export function ResultsTabs({ summary, tab, onTab }: { summary: BenchSummary; tab: string; onTab: (t: string) => void }) {
  return (
    <Tabs value={tab} onValueChange={(v) => onTab(String(v))}>
      <TabsList className="flex-wrap h-auto">
        <TabsTrigger value="overview">Overview</TabsTrigger>
        {summary.datasets.map((d) => (
          <TabsTrigger key={d.name} value={d.name}>
            {displayName(d.name)}
          </TabsTrigger>
        ))}
      </TabsList>
      <TabsContent value="overview" className="mt-4 space-y-4">
        <Overview summary={summary} onOpen={onTab} />
        <HowToRead />
      </TabsContent>
      {summary.datasets.map((d) => (
        <TabsContent key={d.name} value={d.name} className="mt-4">
          <DatasetView ds={d} />
        </TabsContent>
      ))}
    </Tabs>
  );
}
