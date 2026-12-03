// Client-safe types for what the /api/runs, /api/models and /api/datasets routes return.
import type { DatasetInfo } from "./config";
import type { RunMeta } from "./runs";

export type { DatasetInfo, RunMeta };

export type Ranked = { name: string; flagged: number; total: number; bytes: number };

export type Analytics = {
  totalBytes: number;
  flaggedBytes: number;
  sourceHosts: number;
  destinationHosts: number;
  sources: Ranked[];
  destinations: Ranked[];
  ports: Ranked[];
  protocols: Ranked[];
  timeline: { start: number; total: number; flagged: number }[];
};

// One scored session: every CSV column plus these.
export type Flow = Record<string, string | number | null> & {
  id: number;
  csv_row: number;
  score: number;
  flagged: number;
};

export type HostSummary = {
  ip: string;
  sessions: number;
  flagged: number;
  peers: number;
  ports: number;
};

// Everything one host exchanged with one other host.
export type Peer = {
  ip: string;
  outgoing: number; // sessions the centre host started
  incoming: number; // sessions the peer started
  flagged: number;
  bytes: number;
};

export type Connections = { ip: string; totalPeers: number; flaggedPeers: number; peers: Peer[] };

export type ScoreResult = {
  flows: number;
  scoredFlows: number;
  threshold: number | null;
  predictedBenign: number;
  predictedMalicious: number;
  errorStats: {
    min: number | null;
    median: number | null;
    mean: number | null;
    p99: number | null;
    max: number | null;
  };
  seconds: number;
  top: Record<string, string | number | boolean | null>[];
  topHosts: { ip: string; flaggedFlows: number }[];
  analytics?: Analytics;
};

export type RunDetail = RunMeta & { logTail: string[]; result?: ScoreResult };

export type ModelInfo = {
  id: string;
  dataset: RunMeta["dataset"];
  modelType: RunMeta["modelType"];
  numLayers: number;
  numHops: number;
  hopMode: "edge" | "node";
  seed: number;
  metrics?: RunMeta["metrics"];
  canScoreUploads: boolean;
  createdAt: string;
  finishedAt?: string;
};
