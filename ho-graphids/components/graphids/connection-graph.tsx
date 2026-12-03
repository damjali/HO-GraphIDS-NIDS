"use client";

import { useEffect, useState } from "react";

import type { Connections, Flow, Peer } from "@/lib/graphids/types";

const W = 640;
const H = 460;
const CX = W / 2;
const CY = H / 2;
const R = 165;
const PAIR_LIMIT = 50;

const total = (p: Peer) => p.outgoing + p.incoming;
const color = (flagged: number) => (flagged ? "var(--destructive)" : "var(--muted-foreground)");

/** One host in the middle, the hosts it exchanged sessions with around it. */
export function ConnectionGraph({
  runId,
  ip,
  current,
  onSelectFlow,
}: {
  runId: string;
  ip: string;
  current: Flow;
  onSelectFlow: (id: number) => void;
}) {
  const currentPeer = String(
    current.IPV4_SRC_ADDR === ip ? current.IPV4_DST_ADDR : current.IPV4_SRC_ADDR
  );
  const [data, setData] = useState<Connections | null>(null);
  const [error, setError] = useState(false);
  const [peer, setPeer] = useState(currentPeer);
  const [pair, setPair] = useState<{ peer: string; total: number; flows: Flow[] } | null>(null);

  useEffect(() => {
    const ctl = new AbortController();
    fetch(`/api/runs/${runId}/flows?graph=${encodeURIComponent(ip)}`, { signal: ctl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setData)
      .catch(() => !ctl.signal.aborted && setError(true));
    return () => ctl.abort();
  }, [runId, ip]);

  // The individual sessions on the selected link, highest score (so flagged) first.
  useEffect(() => {
    const ctl = new AbortController();
    const q = new URLSearchParams({ host: ip, peer, sort: "score", pageSize: String(PAIR_LIMIT) });
    fetch(`/api/runs/${runId}/flows?${q}`, { signal: ctl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((b) => setPair({ peer, total: b.total, flows: b.flows }))
      .catch(() => {});
    return () => ctl.abort();
  }, [runId, ip, peer]);

  if (error) return <p className="text-sm text-destructive">Could not load the connections.</p>;
  if (!data) return <p className="text-sm text-muted-foreground">Loading connections…</p>;

  const peers = data.peers.map((p, i) => {
    const angle = (2 * Math.PI * i) / data.peers.length - Math.PI / 2;
    return { ...p, cos: Math.cos(angle), sin: Math.sin(angle) };
  });

  return (
    <div className="mb-3 flex flex-col gap-2 rounded-md border p-2">
      <p className="text-xs text-muted-foreground">
        <span className="font-mono">{ip}</span> connected to {data.totalPeers} hosts,{" "}
        {data.flaggedPeers} of them with flagged sessions.
        {data.totalPeers > data.peers.length &&
          ` Showing ${data.peers.length}, flagged ones first.`}{" "}
        <span className="text-destructive">Red</span> links carry at least one anomaly; the number
        is flagged / all sessions. Dashed is the link of this session. Click a host for its
        sessions.
      </p>

      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="group" aria-label={`Connections of ${ip}`}>
        {peers.map((p) => (
          <line
            key={p.ip}
            x1={CX}
            y1={CY}
            x2={CX + R * p.cos}
            y2={CY + R * p.sin}
            stroke={color(p.flagged)}
            strokeOpacity={p.flagged ? 0.9 : 0.45}
            strokeWidth={1 + Math.min(5, Math.log10(total(p)) * 1.5)}
            strokeDasharray={p.ip === currentPeer ? "8 4" : undefined}
          />
        ))}
        {peers.map((p) => {
          const x = CX + R * p.cos;
          const y = CY + R * p.sin;
          const side = Math.abs(p.cos) < 0.3 ? "middle" : p.cos > 0 ? "start" : "end";
          const lx = x + p.cos * 16;
          const ly = y + p.sin * 20;
          return (
            <g
              key={p.ip}
              role="button"
              tabIndex={0}
              aria-pressed={peer === p.ip}
              className="cursor-pointer"
              onClick={() => setPeer(p.ip)}
              onKeyDown={(e) => e.key === "Enter" && setPeer(p.ip)}
            >
              <title>
                {`${p.ip}: ${p.outgoing} sent, ${p.incoming} received, ${p.flagged} flagged`}
              </title>
              <circle
                cx={x}
                cy={y}
                r={peer === p.ip ? 11 : 8}
                fill={color(p.flagged)}
                stroke="var(--foreground)"
                strokeWidth={peer === p.ip ? 2.5 : 0}
              />
              <text x={lx} y={ly} textAnchor={side} fontSize={11} fill="var(--foreground)">
                {p.ip}
              </text>
              <text x={lx} y={ly + 12} textAnchor={side} fontSize={10} fill={color(p.flagged)}>
                {p.flagged} / {total(p)}
              </text>
            </g>
          );
        })}
        <circle cx={CX} cy={CY} r={16} fill="var(--primary)" />
        <text x={CX} y={CY + 32} textAnchor="middle" fontSize={12} fontWeight={600} fill="var(--foreground)">
          {ip}
        </text>
      </svg>

      {pair && pair.peer === peer && (
        <div>
          <p className="mb-1 text-xs font-medium">
            Sessions with <span className="font-mono">{peer}</span> ({pair.total.toLocaleString("en-US")}
            {pair.total > pair.flows.length ? `, top ${pair.flows.length} by score` : ""})
          </p>
          <div className="max-h-52 overflow-auto">
            {pair.flows.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => onSelectFlow(f.id)}
                aria-current={f.id === current.id}
                className={`flex w-full justify-between gap-2 border-t px-1 py-1 text-left font-mono text-xs hover:bg-muted aria-[current=true]:bg-muted ${
                  f.flagged ? "text-destructive" : ""
                }`}
              >
                <span>
                  {f.IPV4_SRC_ADDR}:{f.L4_SRC_PORT} → {f.IPV4_DST_ADDR}:{f.L4_DST_PORT}
                </span>
                <span className="shrink-0">{f.flagged ? "Intrusion" : "Benign"}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
