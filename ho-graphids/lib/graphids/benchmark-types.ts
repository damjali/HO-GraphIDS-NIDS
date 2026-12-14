// Shapes of benchmark/summary.json and benchmark/status.json (written by
// backend/benchmark). Client-safe: no node imports.

export type Stat = {
  n: number;
  mean: number;
  std: number | null;
  min: number;
  max: number;
  values: number[];
};

export type MetricKey =
  | "prAuc"
  | "f1"
  | "epochs"
  | "trainSeconds"
  | "secPerEpoch"
  | "peakGpuMb"
  | "peakRamMb";

export type Verdict = "better" | "worse" | "within-noise" | "insufficient";

export type Comparison = {
  delta: number;
  rangesOverlap: boolean;
  wins: number;
  pairs: number;
  p: number | null;
  verdict: Verdict;
};

export type AttackStat = { total: number; n: number; mean: number; std: number | null; min: number; max: number };

export type BenchConfig = {
  id: string;
  numHops: number;
  hopMode: string;
  counts: { planned: number; completed: number; failed: number };
  metrics: Record<MetricKey, Stat | null>;
  attacks: Record<string, AttackStat>;
  vsBaseline: Record<"prAuc" | "f1", Comparison | null> | null;
};

export type BenchRun = {
  config: string;
  seed: number;
  status: string | null;
  failureKind: string | null;
  error: string | null;
  prAuc: number | null;
  f1: number | null;
  epochs: number | null;
  trainSeconds: number | null;
  secPerEpoch: number | null;
  peakGpuMb: number | null;
  peakRamMb: number | null;
  bestEpoch: number | null;
  earlyStopped: boolean | null;
  wallSeconds: number | null;
  attacksError: string | null;
};

export type BenchDataset = {
  name: string;
  baseline: string | null;
  best: { prAuc: string | null; f1: string | null };
  verdict: {
    baseline: string | null;
    bestVsBaseline: Comparison | null;
    bestVsRunnerUp: Comparison | null;
    runnerUp?: string;
  };
  configs: BenchConfig[];
  attackOrder: string[];
  runs: BenchRun[];
};

export type BenchSummary = {
  schema: number;
  generatedAt: string;
  plan: { datasets: string[]; configs: { id: string; numHops: number; hopMode: string }[]; seeds: number[]; total: number; maxEpochs?: number | null } | null;
  counts: { completed: number; failed: number; planned: number };
  datasets: BenchDataset[];
};

export type BenchStatus = {
  state: "running" | "finished" | "stopped";
  pid?: number;
  startedAt?: string;
  updatedAt?: string;
  done: number;
  failed: number;
  skipped: number;
  plan?: BenchSummary["plan"];
  args?: Record<string, string>;
  environment?: Record<string, unknown>;
  current: {
    dataset: string;
    config: string;
    seed: number;
    index: number;
    startedAt: string;
    epoch: number;
    maxEpochs?: number | null;
    valPrAuc?: number | null;
    phase: string;
  } | null;
  // true only when status says "running" AND that process is alive.
  alive: boolean;
};

export type BenchmarkResponse = {
  dir: string;
  summary: BenchSummary | null;
  status: BenchStatus | null;
};
