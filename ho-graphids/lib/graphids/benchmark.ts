import fs from "node:fs";
import path from "node:path";

import { BENCHMARK_DIR } from "./config";
import type { BenchStatus, BenchSummary, BenchmarkResponse } from "./benchmark-types";

function readJson<T>(file: string): T | null {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8")) as T;
  } catch {
    return null;
  }
}

function pidAlive(pid: unknown): boolean {
  if (typeof pid !== "number" || !Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0); // signal 0 only checks that the process exists
    return true;
  } catch (e) {
    return (e as NodeJS.ErrnoException).code === "EPERM";
  }
}

export function readBenchmark(): BenchmarkResponse {
  const summary = readJson<BenchSummary>(path.join(BENCHMARK_DIR, "summary.json"));
  const raw = readJson<Omit<BenchStatus, "alive">>(path.join(BENCHMARK_DIR, "status.json"));
  let status: BenchStatus | null = null;
  if (raw) {
    const alive = raw.state === "running" && pidAlive(raw.pid);
    // A "running" file whose process is gone means it crashed or the machine was restarted.
    status = { ...raw, state: raw.state === "running" && !alive ? "stopped" : raw.state, alive };
  }
  return { dir: BENCHMARK_DIR, summary, status };
}

/** True while run_benchmark.py is alive; used to keep the UI from starting a second GPU job. */
export function benchmarkRunning(): boolean {
  return readBenchmark().status?.alive === true;
}
