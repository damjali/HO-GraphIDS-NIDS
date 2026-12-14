"""Turn the per-run metrics.json files into the summary the Results page shows.

    python aggregate.py [--out DIR]

writes DIR/summary.json (read by the web app), DIR/results.csv (one row per run,
for a spreadsheet) and DIR/RESULTS.md (readable tables for the write-up).
run_benchmark.py calls this after every run, so these files are always current.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import math
from pathlib import Path

from bench_common import DATASETS, config_grid, default_out_dir, read_json, write_json

SCHEMA = 1
METRICS = ("prAuc", "f1", "epochs", "trainSeconds", "secPerEpoch", "peakGpuMb", "peakRamMb")


# ---------- statistics ----------
def mean(xs):
    return sum(xs) / len(xs)


def std(xs):
    """Sample standard deviation (n - 1). None for fewer than two values."""
    if len(xs) < 2:
        return None
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def stat(values):
    xs = [float(v) for v in values if v is not None and not math.isnan(float(v))]
    if not xs:
        return None
    return {
        "n": len(xs),
        "mean": mean(xs),
        "std": std(xs),
        "min": min(xs),
        "max": max(xs),
        "values": xs,
    }


def welch_p(a, b):
    """Two-sided Welch t-test p-value, or None when it cannot be computed.

    With 3 seeds per side this has very little power: use it as a hint only.
    """
    if len(a) < 2 or len(b) < 2:
        return None
    try:
        from scipy import stats

        p = float(stats.ttest_ind(a, b, equal_var=False).pvalue)
    except Exception:  # scipy missing, or constant values
        return None
    return None if math.isnan(p) else p


def compare(cfg_runs, base_runs, key):
    """How one configuration compares with another on one metric.

    `*_runs` map seed -> run metrics. The verdict is deliberately conservative: a
    difference is "clear" only if the two groups' ranges (min to max over seeds)
    do not overlap, which with a handful of seeds is the honest bar.
    """
    a = {s: r[key] for s, r in cfg_runs.items() if r.get(key) is not None}
    b = {s: r[key] for s, r in base_runs.items() if r.get(key) is not None}
    if not a or not b:
        return None
    ma, mb = mean(list(a.values())), mean(list(b.values()))
    overlap = not (min(a.values()) > max(b.values()) or max(a.values()) < min(b.values()))
    paired = [s for s in a if s in b]
    if len(a) < 2 or len(b) < 2:
        verdict = "insufficient"
    elif overlap:
        verdict = "within-noise"
    else:
        verdict = "better" if ma > mb else "worse"
    return {
        "delta": ma - mb,
        "rangesOverlap": overlap,
        "wins": sum(1 for s in paired if a[s] > b[s]),
        "pairs": len(paired),
        "p": welch_p(list(a.values()), list(b.values())),
        "verdict": verdict,
    }


# ---------- reading runs ----------
def load_runs(out: Path) -> list[dict]:
    runs = []
    for path in sorted((out / "runs").glob("*/*/seed-*/metrics.json")):
        m = read_json(path)
        if isinstance(m, dict) and "dataset" in m and "config" in m:
            runs.append(m)
    return runs


def flat(run: dict) -> dict:
    """The numbers of one run in one flat dictionary."""
    test = run.get("test") or {}
    return {
        "prAuc": test.get("prAuc"),
        "f1": test.get("f1"),
        "epochs": run.get("epochs"),
        "trainSeconds": run.get("trainSeconds"),
        "secPerEpoch": run.get("secPerEpoch"),
        "peakGpuMb": run.get("peakGpuMb"),
        "peakRamMb": run.get("peakRamMb"),
    }


def attack_stats(done: list[dict]):
    """Per attack type: detection rate over the seeds (flagged / total, per seed)."""
    rates: dict[str, list[float]] = {}
    totals: dict[str, int] = {}
    for run in done:
        for name, v in (run.get("attacks") or {}).items():
            if v.get("total"):
                rates.setdefault(name, []).append(v["flagged"] / v["total"])
                totals[name] = v["total"]
    return {
        name: {"total": totals[name], **{k: s[k] for k in ("n", "mean", "std", "min", "max")}}
        for name, xs in rates.items()
        if (s := stat(xs))
    }


# ---------- summary ----------
def summarize(runs: list[dict], plan: dict | None = None) -> dict:
    plan = plan or {}
    seeds_planned = len(plan.get("seeds", []))
    configs_planned = {c["id"] for c in plan.get("configs", [])}
    meta = {c["id"]: c for c in config_grid((1, 2, 3, 4, 5, 6))}  # id -> hops/mode
    order = {c["id"]: i for i, c in enumerate(config_grid((1, 2, 3, 4, 5, 6)))}

    by_ds: dict[str, dict[str, list[dict]]] = {}
    for r in runs:
        by_ds.setdefault(r["dataset"], {}).setdefault(r["config"], []).append(r)

    datasets = []
    for name in sorted(by_ds, key=lambda d: DATASETS.index(d) if d in DATASETS else 99):
        cfgs = by_ds[name]
        in_plan = name in plan.get("datasets", [])
        configs = []
        for cid in sorted(cfgs, key=lambda c: order.get(c, 99)):
            rs = cfgs[cid]
            done = [r for r in rs if r.get("status") == "completed"]
            by_seed = {r["seed"]: flat(r) for r in done}
            planned = seeds_planned if in_plan and cid in configs_planned else len(rs)
            configs.append(
                {
                    "id": cid,
                    "numHops": rs[0].get("numHops", meta.get(cid, {}).get("numHops")),
                    "hopMode": rs[0].get("hopMode", meta.get(cid, {}).get("hopMode")),
                    "counts": {
                        "planned": max(planned, len(rs)),
                        "completed": len(done),
                        "failed": sum(1 for r in rs if r.get("status") == "failed"),
                    },
                    "metrics": {k: stat([v[k] for v in by_seed.values()]) for k in METRICS},
                    "attacks": attack_stats(done),
                    "_by_seed": by_seed,
                }
            )

        base = next((c for c in configs if c["id"] == "h1"), None)
        for c in configs:
            c["vsBaseline"] = (
                None
                if base is None or c is base
                else {k: compare(c["_by_seed"], base["_by_seed"], k) for k in ("prAuc", "f1")}
            )

        def best_of(key):
            ranked = [c for c in configs if c["metrics"][key]]
            ranked.sort(key=lambda c: (-c["metrics"][key]["mean"], c["numHops"] or 0))
            return ranked

        by_pr, by_f1 = best_of("prAuc"), best_of("f1")
        best = by_pr[0] if by_pr else None
        verdict = {"baseline": "h1" if base else None, "bestVsBaseline": None, "bestVsRunnerUp": None}
        if best and base and best is not base:
            verdict["bestVsBaseline"] = best["vsBaseline"]["prAuc"] if best["vsBaseline"] else None
        if best and len(by_pr) > 1:
            runner = by_pr[1]
            verdict["runnerUp"] = runner["id"]
            verdict["bestVsRunnerUp"] = compare(best["_by_seed"], runner["_by_seed"], "prAuc")

        attack_names = {a for c in configs for a in c["attacks"] if a.lower() != "benign"}
        sizes = {a: max(c["attacks"][a]["total"] for c in configs if a in c["attacks"]) for a in attack_names}
        for c in configs:
            del c["_by_seed"]

        datasets.append(
            {
                "name": name,
                "baseline": "h1" if base else None,
                "best": {
                    "prAuc": best["id"] if best else None,
                    "f1": by_f1[0]["id"] if by_f1 else None,
                },
                "verdict": verdict,
                "configs": configs,
                "attackOrder": sorted(attack_names, key=lambda a: -sizes[a]),
                "runs": [
                    {
                        "config": r["config"],
                        "seed": r["seed"],
                        "status": r.get("status"),
                        "failureKind": r.get("failureKind"),
                        "error": r.get("error"),
                        **flat(r),
                        "bestEpoch": r.get("bestEpoch"),
                        "earlyStopped": r.get("earlyStopped"),
                        "wallSeconds": r.get("wallSeconds"),
                        "attacksError": r.get("attacksError"),
                    }
                    for r in sorted(
                        (r for rs in cfgs.values() for r in rs),
                        key=lambda r: (order.get(r["config"], 99), r["seed"]),
                    )
                ],
            }
        )

    completed = sum(1 for r in runs if r.get("status") == "completed")
    return {
        "schema": SCHEMA,
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "plan": plan or None,
        "counts": {
            "completed": completed,
            "failed": sum(1 for r in runs if r.get("status") == "failed"),
            "planned": plan.get("total") if plan.get("total") else len(runs),
        },
        "datasets": datasets,
    }


# ---------- files for people ----------
def pm(s, digits=4):
    if not s:
        return "-"
    if s["std"] is None:
        return f"{s['mean']:.{digits}f}"
    return f"{s['mean']:.{digits}f} ± {s['std']:.{digits}f}"


def duration(seconds):
    if seconds is None:
        return "-"
    s = int(round(seconds))
    return f"{s // 3600}h {s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m {s % 60:02d}s"


def label(c):
    return "1 hop (GraphIDS)" if c["numHops"] == 1 else f"{c['numHops']} hops, {c['hopMode']}"


def markdown(summary: dict) -> str:
    lines = [
        "# Benchmark results",
        "",
        f"Generated {summary['generatedAt']}. "
        f"{summary['counts']['completed']} runs completed, {summary['counts']['failed']} failed.",
        "",
        "Mean ± sample standard deviation over seeds. PR-AUC is the primary metric.",
        "",
    ]
    for ds in summary["datasets"]:
        lines += [f"## {ds['name']}", ""]
        best = next((c for c in ds["configs"] if c["id"] == ds["best"]["prAuc"]), None)
        if best:
            v = ds["verdict"]["bestVsBaseline"]
            tail = ""
            if v:
                tail = f" ({v['delta']:+.4f} vs 1 hop; {v['verdict']})"
            lines += [f"Best by PR-AUC: **{label(best)}**{tail}.", ""]
        lines += [
            "| Configuration | Runs | PR-AUC | Macro F1 | Δ PR-AUC vs 1 hop | Epochs | Train time | Peak GPU (MB) |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for c in ds["configs"]:
            m, vs = c["metrics"], (c["vsBaseline"] or {}).get("prAuc")
            delta = f"{vs['delta']:+.4f} ({vs['verdict']})" if vs else "-"
            train = duration(m["trainSeconds"]["mean"]) if m["trainSeconds"] else "-"
            lines.append(
                f"| {label(c)} | {c['counts']['completed']}/{c['counts']['planned']} "
                f"| {pm(m['prAuc'])} | {pm(m['f1'])} | {delta} "
                f"| {pm(m['epochs'], 0)} | {train} | {pm(m['peakGpuMb'], 0)} |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


CSV_COLUMNS = [
    "dataset", "config", "numHops", "hopMode", "seed", "status", "failureKind",
    "prAuc", "f1", "epochs", "bestEpoch", "earlyStopped", "trainSeconds",
    "secPerEpoch", "wallSeconds", "peakGpuMb", "peakRamMb", "error",
]  # fmt: skip


def write_outputs(out: Path) -> dict:
    out = Path(out)
    runs = load_runs(out)
    status = read_json(out / "status.json") or {}
    summary = summarize(runs, status.get("plan"))
    write_json(out / "summary.json", summary)
    (out / "RESULTS.md").write_text(markdown(summary), encoding="utf-8")
    with open(out / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, CSV_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in runs:
            w.writerow({**r, **flat(r), "error": (r.get("error") or "")[:300]})
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=default_out_dir())
    a = ap.parse_args()
    s = write_outputs(a.out)
    print(f"{s['counts']['completed']} completed, {s['counts']['failed']} failed -> {a.out}")


if __name__ == "__main__":
    main()
