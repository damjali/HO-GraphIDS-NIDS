// Read-only queries on a test run's flows.db (written by backend/score_flows.py).
import fs from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { flowsDbPath, isRunId } from "./runs";
import type { Connections, Flow, HostSummary, Peer } from "./types";

const SORTS: Record<string, string> = {
  score: '"score"',
  original: '"csv_row"',
  bytes: '("IN_BYTES" + "OUT_BYTES")',
  duration: '"FLOW_DURATION_MILLISECONDS"',
};

function open<T>(runId: string, read: (db: DatabaseSync) => T): T | null {
  if (!isRunId(runId) || !fs.existsSync(flowsDbPath(runId))) return null;
  const db = new DatabaseSync(flowsDbPath(runId), { readOnly: true });
  try {
    return read(db);
  } finally {
    db.close();
  }
}

// Filters come from the query string; values are always bound, never concatenated.
function where(q: URLSearchParams) {
  const parts: string[] = [];
  const args: (string | number)[] = [];
  const verdict = q.get("verdict");
  if (verdict === "flagged" || verdict === "benign") {
    parts.push('"flagged" = ?');
    args.push(verdict === "flagged" ? 1 : 0);
  }
  // Exactly the sessions between two hosts, in either direction.
  const host = q.get("host");
  const peer = q.get("peer");
  if (host && peer) {
    parts.push(
      '(("IPV4_SRC_ADDR" = ? AND "IPV4_DST_ADDR" = ?) OR ("IPV4_SRC_ADDR" = ? AND "IPV4_DST_ADDR" = ?))'
    );
    args.push(host, peer, peer, host);
  }
  const ip = q.get("ip")?.trim();
  if (ip) {
    // Prefix match, so "10.0." finds a subnet.
    const like = `${ip.replace(/[%_\\]/g, "\\$&")}%`;
    parts.push(`("IPV4_SRC_ADDR" LIKE ? ESCAPE '\\' OR "IPV4_DST_ADDR" LIKE ? ESCAPE '\\')`);
    args.push(like, like);
  }
  const port = Number(q.get("port") || NaN);
  if (Number.isInteger(port)) {
    parts.push('("L4_SRC_PORT" = ? OR "L4_DST_PORT" = ?)');
    args.push(port, port);
  }
  const protocol = Number(q.get("protocol") || NaN);
  if (Number.isInteger(protocol)) {
    parts.push('"PROTOCOL" = ?');
    args.push(protocol);
  }
  return { sql: parts.length ? `WHERE ${parts.join(" AND ")}` : "", args };
}

function orderBy(q: URLSearchParams) {
  const sort = q.get("sort") ?? "";
  const col = SORTS[sort] ?? SORTS.score;
  // Original order reads top-down like the file; everything else is "most first".
  return `ORDER BY ${col} ${sort === "original" ? "ASC" : "DESC"}, "id"`;
}

export function queryFlows(runId: string, q: URLSearchParams) {
  const pageSize = Math.min(200, Math.max(1, Number(q.get("pageSize")) || 25));
  const page = Math.max(1, Math.floor(Number(q.get("page")) || 1));
  return open(runId, (db) => {
    const w = where(q);
    const { n } = db.prepare(`SELECT COUNT(*) AS n FROM flows ${w.sql}`).get(...w.args) as {
      n: number;
    };
    const flows = db
      .prepare(`SELECT * FROM flows ${w.sql} ${orderBy(q)} LIMIT ? OFFSET ?`)
      .all(...w.args, pageSize, (page - 1) * pageSize) as Flow[];
    return { total: n, page, pageSize, flows };
  });
}

function hostSummary(db: DatabaseSync, ip: string): HostSummary {
  const r = db
    .prepare(
      `SELECT COUNT(*) AS sessions, COALESCE(SUM("flagged"), 0) AS flagged,
              COUNT(DISTINCT "IPV4_DST_ADDR") AS peers, COUNT(DISTINCT "L4_DST_PORT") AS ports
       FROM flows WHERE "IPV4_SRC_ADDR" = ?`
    )
    .get(ip) as Omit<HostSummary, "ip">;
  return { ip, ...r };
}

// One session plus what its two endpoints did as sources in the rest of the capture.
export function getFlow(runId: string, flowId: number) {
  return open(runId, (db) => {
    const flow = db.prepare(`SELECT * FROM flows WHERE "id" = ?`).get(flowId) as Flow | undefined;
    if (!flow) return null;
    return {
      flow,
      source: hostSummary(db, String(flow.IPV4_SRC_ADDR)),
      destination: hostSummary(db, String(flow.IPV4_DST_ADDR)),
    };
  });
}

export const PEER_LIMIT = 24;

// Who one host talked to. Peers with flagged sessions come first, so the limit
// never hides an intrusion behind busier benign peers.
export function getConnections(runId: string, ip: string): Connections | null {
  return open(runId, (db) => {
    const all = db
      .prepare(
        `SELECT peer AS ip, SUM(out) AS outgoing, SUM(1 - out) AS incoming,
                SUM(flagged) AS flagged, SUM(bytes) AS bytes
         FROM (
           SELECT "IPV4_DST_ADDR" AS peer, 1 AS out, "flagged" AS flagged,
                  "IN_BYTES" + "OUT_BYTES" AS bytes
           FROM flows WHERE "IPV4_SRC_ADDR" = ?
           UNION ALL
           SELECT "IPV4_SRC_ADDR", 0, "flagged", "IN_BYTES" + "OUT_BYTES"
           FROM flows WHERE "IPV4_DST_ADDR" = ? AND "IPV4_SRC_ADDR" <> ?
         )
         GROUP BY peer
         ORDER BY SUM(flagged) DESC, COUNT(*) DESC`
      )
      .all(ip, ip, ip) as Peer[];
    return {
      ip,
      totalPeers: all.length,
      flaggedPeers: all.filter((p) => p.flagged > 0).length,
      peers: all.slice(0, PEER_LIMIT),
    };
  });
}

export const EXPORT_LIMIT = 50_000;

// The filtered sessions as CSV, for handing to another tool.
export function exportFlows(runId: string, q: URLSearchParams): string | null {
  return open(runId, (db) => {
    const w = where(q);
    const rows = db
      .prepare(`SELECT * FROM flows ${w.sql} ${orderBy(q)} LIMIT ?`)
      .all(...w.args, EXPORT_LIMIT) as Flow[];
    if (!rows.length) return "";
    const cell = (v: unknown) => {
      let s = v == null ? "" : String(v);
      // Uploaded text must not run as a spreadsheet formula.
      if (typeof v === "string" && /^[=+\-@]/.test(s)) s = `'${s}`;
      return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const cols = Object.keys(rows[0]);
    return [cols, ...rows.map((r) => cols.map((c) => r[c]))]
      .map((line) => line.map(cell).join(","))
      .join("\n");
  });
}
