"use client";

import { useEffect, useState } from "react";

import { ConnectionGraph } from "@/components/graphids/connection-graph";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { Analytics, Flow, HostSummary, Ranked } from "@/lib/graphids/types";

const PROTOCOLS: Record<number, string> = {
  1: "ICMP",
  2: "IGMP",
  6: "TCP",
  17: "UDP",
  47: "GRE",
  50: "ESP",
  89: "OSPF",
  132: "SCTP",
};
const SERVICES: Record<number, string> = {
  21: "FTP",
  22: "SSH",
  23: "Telnet",
  25: "SMTP",
  53: "DNS",
  80: "HTTP",
  110: "POP3",
  123: "NTP",
  143: "IMAP",
  161: "SNMP",
  443: "HTTPS",
  445: "SMB",
  3306: "MySQL",
  3389: "RDP",
};
const TCP_FLAGS = ["FIN", "SYN", "RST", "PSH", "ACK", "URG", "ECE", "CWR"];

const int = (v: unknown) => (v == null ? "–" : Number(v).toLocaleString("en-US"));
const proto = (v: unknown) => PROTOCOLS[Number(v)] ?? `proto ${v}`;
const service = (v: unknown) => SERVICES[Number(v)];
const flags = (v: unknown) =>
  TCP_FLAGS.filter((_, i) => Number(v) & (1 << i)).join(" ") || "none";

function bytes(v: unknown) {
  let n = Number(v ?? 0);
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return `${i ? n.toFixed(1) : n} ${units[i]}`;
}

function Verdict({ flow }: { flow: Flow }) {
  if (!flow.flagged) return <Badge variant="secondary">Benign</Badge>;
  return <Badge variant="destructive">Intrusion</Badge>;
}

type Filters = {
  verdict: string;
  ip: string;
  port: string;
  protocol: string;
  sort: string;
};
const NO_FILTERS: Filters = {
  verdict: "all",
  ip: "",
  port: "",
  protocol: "",
  sort: "original",
};
// Intrusions are triaged by score; anything wider reads in the data's own order.
const sortFor = (verdict: string) => (verdict === "flagged" ? "score" : "original");

const selectClass =
  "h-8 rounded-lg border border-input bg-background px-2 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50";

/** Overview for triage plus every scored session of one test run. */
export function SessionExplorer({
  runId,
  analytics,
  threshold,
}: {
  runId: string;
  analytics: Analytics;
  threshold: number;
}) {
  const [filters, setFilters] = useState<Filters>({
    ...NO_FILTERS,
    verdict: "flagged",
    sort: sortFor("flagged"),
  });
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number | null>(null);

  // Any filter change goes back to the first page.
  const update = (patch: Partial<Filters>) => {
    setFilters((f) => ({ ...f, ...patch }));
    setPage(1);
  };
  const drill = (patch: Partial<Filters>) => {
    const verdict = patch.verdict ?? "flagged";
    update({ ...NO_FILTERS, ...patch, verdict, sort: sortFor(verdict) });
    document.getElementById("sessions")?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <div className="flex flex-col gap-4">
      <Overview a={analytics} onDrill={drill} />
      <Sessions
        runId={runId}
        threshold={threshold}
        filters={filters}
        update={update}
        page={page}
        setPage={setPage}
        onSelect={setSelected}
      />
      <Detail
        runId={runId}
        threshold={threshold}
        flowId={selected}
        onClose={() => setSelected(null)}
        onSelect={setSelected}
        onDrill={(patch) => {
          setSelected(null);
          drill(patch);
        }}
      />
    </div>
  );
}

// ---------- overview ----------
function Bar({ part, whole }: { part: number; whole: number }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
      <div
        className="h-full bg-destructive"
        style={{ width: `${whole ? (part / whole) * 100 : 0}%` }}
      />
    </div>
  );
}

function Leaderboard({
  title,
  rows,
  label,
  onPick,
}: {
  title: string;
  rows: Ranked[];
  label?: (name: string) => string;
  onPick: (name: string) => void;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>Flagged / all sessions. Click to filter.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {rows.length === 0 && <p className="text-sm text-muted-foreground">Nothing flagged.</p>}
        {rows.slice(0, 8).map((r) => (
          <button
            key={r.name}
            type="button"
            onClick={() => onPick(r.name)}
            className="rounded-md px-1 py-0.5 text-left hover:bg-muted"
          >
            <div className="flex justify-between gap-2 text-xs">
              <span className="font-mono">{label ? label(r.name) : r.name}</span>
              <span className="text-muted-foreground tabular-nums">
                {int(r.flagged)} / {int(r.total)} · {bytes(r.bytes)}
              </span>
            </div>
            <Bar part={r.flagged} whole={r.total} />
          </button>
        ))}
      </CardContent>
    </Card>
  );
}

function Overview({ a, onDrill }: { a: Analytics; onDrill: (p: Partial<Filters>) => void }) {
  const peak = Math.max(1, ...a.timeline.map((t) => t.total));
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-3">
        {[
          { label: "Hosts sending flagged sessions", value: int(a.sourceHosts) },
          { label: "Hosts targeted", value: int(a.destinationHosts) },
          {
            label: "Traffic in flagged sessions",
            value: bytes(a.flaggedBytes),
            note: `of ${bytes(a.totalBytes)} total`,
          },
        ].map((t) => (
          <Card key={t.label}>
            <CardHeader>
              <CardDescription>{t.label}</CardDescription>
              <CardTitle className="text-2xl tabular-nums">{t.value}</CardTitle>
              {t.note && <CardDescription>{t.note}</CardDescription>}
            </CardHeader>
          </Card>
        ))}
      </div>

      {a.timeline.length > 1 && (
        <Card>
          <CardHeader>
            <CardTitle>Sessions over time</CardTitle>
            <CardDescription>Red is the flagged share of each time slice.</CardDescription>
          </CardHeader>
          <CardContent className="flex h-32 items-end gap-px">
            {a.timeline.map((t) => (
              <div
                key={t.start}
                title={`${new Date(t.start).toLocaleString()}: ${int(t.flagged)} flagged of ${int(t.total)}`}
                className="flex flex-1 flex-col justify-end bg-muted"
                style={{ height: `${(t.total / peak) * 100}%` }}
              >
                <div className="bg-destructive" style={{ height: `${(t.flagged / t.total) * 100}%` }} />
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Leaderboard title="Top source hosts" rows={a.sources} onPick={(ip) => onDrill({ ip })} />
        <Leaderboard
          title="Top targeted hosts"
          rows={a.destinations}
          onPick={(ip) => onDrill({ ip })}
        />
        <Leaderboard
          title="Top destination ports"
          rows={a.ports}
          label={(p) => (service(p) ? `${p} (${service(p)})` : p)}
          onPick={(port) => onDrill({ port })}
        />
        <Leaderboard
          title="Protocols"
          rows={a.protocols}
          label={proto}
          onPick={(protocol) => onDrill({ protocol })}
        />
      </div>

    </>
  );
}

// ---------- session table ----------
type Page = { total: number; page: number; pageSize: number; flows: Flow[] };

function Sessions({
  runId,
  threshold,
  filters,
  update,
  page,
  setPage,
  onSelect,
}: {
  runId: string;
  threshold: number;
  filters: Filters;
  update: (p: Partial<Filters>) => void;
  page: number;
  setPage: (p: number) => void;
  onSelect: (id: number) => void;
}) {
  const [data, setData] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const query = new URLSearchParams(filters).toString();

  useEffect(() => {
    const ctl = new AbortController();
    // Short delay so typing an IP does not query on every key.
    const timer = setTimeout(async () => {
      try {
        const r = await fetch(`/api/runs/${runId}/flows?${query}&page=${page}`, {
          signal: ctl.signal,
        });
        const body = await r.json();
        if (!r.ok) throw new Error(body.error ?? "Could not load sessions");
        setData(body);
        setError(null);
      } catch (e) {
        if (!ctl.signal.aborted) setError((e as Error).message);
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [runId, query, page]);

  const pages = data ? Math.max(1, Math.ceil(data.total / data.pageSize)) : 1;

  return (
    <Card id="sessions">
      <CardHeader>
        <CardTitle>Sessions</CardTitle>
        <CardDescription>
          One row per NetFlow record. Click a row for the full session.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Verdict"
            className={selectClass}
            value={filters.verdict}
            onChange={(e) => update({ verdict: e.target.value, sort: sortFor(e.target.value) })}
          >
            <option value="all">All sessions</option>
            <option value="flagged">Intrusions only</option>
            <option value="benign">Benign only</option>
          </select>
          <Input
            aria-label="IP address"
            placeholder="IP or prefix"
            className="w-40"
            value={filters.ip}
            onChange={(e) => update({ ip: e.target.value })}
          />
          <Input
            aria-label="Port"
            placeholder="Port"
            inputMode="numeric"
            className="w-24"
            value={filters.port}
            onChange={(e) => update({ port: e.target.value.replace(/\D/g, "") })}
          />
          <select
            aria-label="Protocol"
            className={selectClass}
            value={filters.protocol}
            onChange={(e) => update({ protocol: e.target.value })}
          >
            <option value="">Any protocol</option>
            {Object.entries(PROTOCOLS).map(([n, name]) => (
              <option key={n} value={n}>
                {name}
              </option>
            ))}
          </select>
          <select
            aria-label="Sort by"
            className={selectClass}
            value={filters.sort}
            onChange={(e) => update({ sort: e.target.value })}
          >
            <option value="original">Original order</option>
            <option value="score">Highest score first</option>
            <option value="bytes">Most bytes first</option>
            <option value="duration">Longest first</option>
          </select>
          <Button size="sm" variant="ghost" onClick={() => update(NO_FILTERS)}>
            Clear
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="ml-auto"
            nativeButton={false}
            render={<a href={`/api/runs/${runId}/flows?${query}&format=csv`} download />}
          >
            Export CSV
          </Button>
        </div>

        {error && <p className="text-sm text-destructive">{error}</p>}

        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>CSV row</TableHead>
                <TableHead>Verdict</TableHead>
                <TableHead>Source</TableHead>
                <TableHead>Destination</TableHead>
                <TableHead>Protocol</TableHead>
                <TableHead className="text-right">Bytes in / out</TableHead>
                <TableHead className="text-right">Packets in / out</TableHead>
                <TableHead className="text-right">Duration</TableHead>
                <TableHead className="text-right">Score (× threshold)</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data?.flows.map((f) => (
                <TableRow
                  key={f.id}
                  tabIndex={0}
                  className="cursor-pointer"
                  onClick={() => onSelect(f.id)}
                  onKeyDown={(e) => e.key === "Enter" && onSelect(f.id)}
                >
                  <TableCell className="text-muted-foreground tabular-nums">{f.csv_row}</TableCell>
                  <TableCell>
                    <Verdict flow={f} />
                  </TableCell>
                  <TableCell className="font-mono text-xs">
                    {f.IPV4_SRC_ADDR}:{f.L4_SRC_PORT}
                  </TableCell>
                  <TableCell className="font-mono text-xs">
                    {f.IPV4_DST_ADDR}:{f.L4_DST_PORT}
                  </TableCell>
                  <TableCell>
                    {proto(f.PROTOCOL)}
                    {service(f.L4_DST_PORT) && (
                      <span className="text-muted-foreground"> · {service(f.L4_DST_PORT)}</span>
                    )}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {bytes(f.IN_BYTES)} / {bytes(f.OUT_BYTES)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {int(f.IN_PKTS)} / {int(f.OUT_PKTS)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {int(f.FLOW_DURATION_MILLISECONDS)} ms
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {(f.score / threshold).toFixed(2)}×
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>

        <div className="flex items-center justify-between gap-2 text-sm">
          <span className="text-muted-foreground">
            {data ? `${int(data.total)} sessions · page ${int(data.page)} of ${int(pages)}` : "Loading…"}
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={page >= pages}
              onClick={() => setPage(page + 1)}
            >
              Next
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

// ---------- one session ----------
type FlowDetail = { flow: Flow; source: HostSummary; destination: HostSummary };

const SHOWN_ABOVE = new Set(["id", "score", "flagged"]);

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b py-1">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right font-mono text-xs break-all">{value}</span>
    </div>
  );
}

function Detail({
  runId,
  threshold,
  flowId,
  onClose,
  onSelect,
  onDrill,
}: {
  runId: string;
  threshold: number;
  flowId: number | null;
  onClose: () => void;
  onSelect: (id: number) => void;
  onDrill: (p: Partial<Filters>) => void;
}) {
  const [loaded, setLoaded] = useState<FlowDetail | null>(null);
  // Which host's connection graph is open, if any.
  const [graphIp, setGraphIp] = useState<string | null>(null);

  useEffect(() => {
    if (flowId === null) return;
    const ctl = new AbortController();
    fetch(`/api/runs/${runId}/flows?flow=${flowId}`, { signal: ctl.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then(setLoaded)
      .catch(() => {});
    return () => ctl.abort();
  }, [runId, flowId]);

  // Never show the previous session while the next one loads.
  const d = loaded && loaded.flow.id === flowId ? loaded : null;
  const f = d?.flow;

  return (
    <Sheet
      open={flowId !== null}
      onOpenChange={(open) => {
        if (open) return;
        setGraphIp(null);
        onClose();
      }}
    >
      <SheetContent className="overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle>Session details</SheetTitle>
          <SheetDescription>{f ? `CSV row ${f.csv_row}` : "Loading…"}</SheetDescription>
        </SheetHeader>
        {d && f && (
          <div className="flex flex-col gap-5 px-4 pb-6">
            <div>
              <Verdict flow={f} />
              <Field label="Anomaly score" value={f.score.toFixed(6)} />
              <Field label="Threshold" value={threshold.toFixed(6)} />
              <Field label="Score ÷ threshold" value={`${(f.score / threshold).toFixed(2)}×`} />
            </div>
            <div>
              <h3 className="mb-1 font-medium">Connection</h3>
              {[
                { label: "Source", ip: String(f.IPV4_SRC_ADDR), port: f.L4_SRC_PORT },
                { label: "Destination", ip: String(f.IPV4_DST_ADDR), port: f.L4_DST_PORT },
              ].map((end) => (
                <div key={end.label}>
                  <Field label={end.label} value={`${end.ip}:${end.port}`} />
                  <div className="flex justify-end py-1">
                    <Button
                      size="sm"
                      variant={graphIp === end.ip ? "default" : "outline"}
                      aria-expanded={graphIp === end.ip}
                      onClick={() => setGraphIp(graphIp === end.ip ? null : end.ip)}
                    >
                      {graphIp === end.ip ? "Hide connections" : "View connections"}
                    </Button>
                  </div>
                  {graphIp === end.ip && (
                    <ConnectionGraph
                      key={end.ip}
                      runId={runId}
                      ip={end.ip}
                      current={f}
                      onSelectFlow={onSelect}
                    />
                  )}
                </div>
              ))}
              <Field label="Protocol" value={proto(f.PROTOCOL)} />
              {service(f.L4_DST_PORT) && (
                <Field label="Service (by port)" value={service(f.L4_DST_PORT)} />
              )}
              <Field label="Bytes in / out" value={`${int(f.IN_BYTES)} / ${int(f.OUT_BYTES)}`} />
              <Field label="Packets in / out" value={`${int(f.IN_PKTS)} / ${int(f.OUT_PKTS)}`} />
              <Field label="Duration" value={`${int(f.FLOW_DURATION_MILLISECONDS)} ms`} />
              {Number(f.PROTOCOL) === 6 && <Field label="TCP flags" value={flags(f.TCP_FLAGS)} />}
              {f.FLOW_START_MILLISECONDS != null && (
                <Field
                  label="Started"
                  value={new Date(Number(f.FLOW_START_MILLISECONDS)).toLocaleString()}
                />
              )}
            </div>
            {[
              { title: "Source host", h: d.source },
              { title: "Destination host", h: d.destination },
            ].map(({ title, h }) => (
              <div key={title}>
                <h3 className="mb-1 font-medium">
                  {title} <span className="font-mono text-xs">{h.ip}</span>
                </h3>
                <Field label="Sessions it started" value={int(h.sessions)} />
                <Field label="Of those, flagged" value={int(h.flagged)} />
                <Field label="Distinct hosts contacted" value={int(h.peers)} />
                <Field label="Distinct ports contacted" value={int(h.ports)} />
                <Button
                  size="sm"
                  variant="outline"
                  className="mt-2"
                  onClick={() => onDrill({ ip: h.ip, verdict: "all" })}
                >
                  Show all its sessions
                </Button>
              </div>
            ))}
            <details>
              <summary className="cursor-pointer font-medium">All flow fields</summary>
              {Object.entries(f)
                .filter(([k]) => !SHOWN_ABOVE.has(k))
                .map(([k, v]) => (
                  <Field key={k} label={k} value={String(v ?? "–")} />
                ))}
            </details>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
