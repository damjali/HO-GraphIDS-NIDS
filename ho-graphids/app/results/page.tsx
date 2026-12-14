"use client";

import { useState } from "react";

import { ResultsTabs, StatusBanner, useBenchmark } from "@/components/graphids/benchmark-results";

export default function ResultsPage() {
  const { data, error } = useBenchmark();
  const [tab, setTab] = useState("overview");

  return (
    <div className="space-y-4 p-6">
      <div>
        <h1 className="text-2xl font-semibold">Results</h1>
        <p className="text-sm text-muted-foreground">
          Benchmark of GraphIDS (1 hop) against HO-GraphIDS (2 and 3 hops, edge and node mode) on all four datasets.
        </p>
      </div>
      {error && <p className="text-sm text-red-600 dark:text-red-400">Could not load results: {error}</p>}
      {!data && !error && <p className="text-sm text-muted-foreground">Loading…</p>}
      {data && (
        <>
          <StatusBanner status={data.status} summary={data.summary} dir={data.dir} />
          {data.summary && data.summary.datasets.length > 0 && (
            <ResultsTabs summary={data.summary} tab={tab} onTab={setTab} />
          )}
        </>
      )}
    </div>
  );
}
