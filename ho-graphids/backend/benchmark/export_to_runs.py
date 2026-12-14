"""Make the benchmark's trained models available to the web app's Train/Test pages.

    python export_to_runs.py [--dry-run] [--out BENCH_DIR] [--runs-dir RUNS] [--data-dir DIR]

For every completed benchmark run it creates ho-graphids/runs/train-<stamp>-<hash>/ with the
SAME model.ckpt, config.yaml and log.txt (copied byte for byte), the dataset's scaler.pkl, and
a meta.json in the format the app reads. The Test page then scores exactly the models the
benchmark measured: same weights, same threshold, same held-out test split.

Safe to run again: runs already exported are skipped (matched by dataset, config and seed).
Nothing is trained and no benchmark file is changed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import pickle
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_common import APP_DIR, default_data_dir, default_out_dir, read_json  # noqa: E402


def app_dataset(name: str) -> dict:
    return {
        "id": name.lower(),
        "pyName": name,
        "label": name,
        "source": "builtin",
        "version": "v3" if name.endswith("v3") else "v2",
    }


def run_id(m: dict) -> str:
    """train-YYYYMMDD-HHMMSS-xxxx; the time is when the run started (UTC), the hex is a
    fixed hash of dataset/config/seed so the id never changes between exports."""
    started = dt.datetime.fromisoformat(m["startedAt"]).astimezone(dt.timezone.utc)
    key = f"{m['dataset']}|{m['config']}|{m['seed']}".encode()
    return f"train-{started:%Y%m%d-%H%M%S}-{hashlib.sha1(key).hexdigest()[:4]}"


def scaler_for(data_dir: str, m: dict) -> Path:
    frac = (m.get("config_values") or {}).get("fraction")
    cache = m["dataset"] + (f"_{str(frac).replace('.', '_')}" if frac is not None else "")
    return Path(data_dir) / "pyg_graph_data" / cache / "scaler.pkl"


def feature_columns(scaler_path: Path):
    try:
        with open(scaler_path, "rb") as f:
            return [str(c) for c in pickle.load(f).feature_names_in_]
    except Exception:
        return None


def build_meta(m: dict, rid: str, log_size: int, features) -> dict:
    cfg = m.get("config_values") or {}
    test = m.get("test") or {}
    hops = int(m.get("numHops") or cfg.get("num_hops") or 1)
    epochs = int(m.get("epochs") or len(m.get("history") or []))
    meta = {
        "id": rid,
        "mode": "train",
        "status": "completed",
        "dataset": app_dataset(m["dataset"]),
        "modelType": "HO-GraphIDS" if hops > 1 else "GraphIDS",
        "numLayers": int(cfg.get("num_layers", 1)),
        "numHops": hops,
        "hopMode": m.get("hopMode") or cfg.get("hop_mode") or "edge",
        "seed": int(m["seed"]),
        "config": cfg,
        "createdAt": m["startedAt"],
        "startedAt": m["startedAt"],
        "finishedAt": m.get("finishedAt"),
        "exitCode": 0,
        "phase": "Done",
        "progress": {"epoch": epochs, "epochs": int(m.get("maxEpochs") or cfg.get("num_epochs") or epochs), "pct": 100},
        "history": [
            {k: h[k] for k in ("epoch", "trainLoss", "valLoss", "valPrAuc")} for h in (m.get("history") or [])
        ],
        "metrics": {
            "features": m.get("features"),
            "benign": test.get("benign"),
            "malicious": test.get("malicious"),
            "f1": test.get("f1"),
            "prAuc": test.get("prAuc"),
            "predictionSeconds": test.get("predictionSeconds"),
        },
        "hasCheckpoint": True,
        "logOffset": log_size,
        # which benchmark run this is a copy of
        "benchmark": {"config": m["config"], "seed": int(m["seed"])},
    }
    if features:
        meta["featureColumns"] = features
    return meta


def already_exported(runs_dir: Path) -> dict:
    found = {}
    for p in runs_dir.glob("train-*/meta.json"):
        b = (read_json(p) or {}).get("benchmark")
        d = (read_json(p) or {}).get("dataset") or {}
        if b:
            found[(d.get("pyName"), b.get("config"), b.get("seed"))] = p.parent.name
    return found


def export(out: Path, runs_dir: Path, data_dir: str | None, dry_run: bool = False, say=print) -> dict:
    done = already_exported(runs_dir) if runs_dir.exists() else {}
    counts = {"exported": 0, "skipped": 0, "problems": 0}
    for mpath in sorted((out / "runs").glob("*/*/seed-*/metrics.json")):
        m = read_json(mpath)
        if not isinstance(m, dict) or m.get("status") != "completed":
            continue
        src, tag = mpath.parent, f"{m['dataset']} {m['config']} seed {m['seed']}"
        if (m["dataset"], m["config"], m["seed"]) in done:
            counts["skipped"] += 1
            continue
        scaler = scaler_for(data_dir, m) if data_dir else None
        missing = [n for n in ("model.ckpt", "config.yaml") if not (src / n).exists()]
        if missing or not scaler or not scaler.exists():
            counts["problems"] += 1
            why = ", ".join(missing + ([] if scaler and scaler.exists() else [f"scaler ({scaler})"]))
            say(f"  SKIP {tag}: missing {why}")
            continue
        rid = run_id(m)
        dest = runs_dir / rid
        if dest.exists():
            counts["problems"] += 1
            say(f"  SKIP {tag}: {rid} already exists and is not this run")
            continue
        say(f"  {'would copy' if dry_run else 'copy'} {tag} -> {rid}")
        counts["exported"] += 1
        if dry_run:
            continue
        tmp = runs_dir / f".{rid}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for name in ("model.ckpt", "config.yaml", "log.txt"):
            if (src / name).exists():
                shutil.copy2(src / name, tmp / name)
        shutil.copy2(scaler, tmp / "scaler.pkl")
        log_size = (tmp / "log.txt").stat().st_size if (tmp / "log.txt").exists() else 0
        (tmp / "meta.json").write_text(
            json.dumps(build_meta(m, rid, log_size, feature_columns(scaler))), encoding="utf-8"
        )
        tmp.rename(dest)  # appears in the app only when complete
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=default_out_dir(), help="benchmark folder")
    ap.add_argument("--runs-dir", type=Path, default=APP_DIR / "runs", help="the app's runs folder")
    ap.add_argument("--data-dir", default=default_data_dir(), help="datasets folder (for scaler.pkl)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be copied")
    a = ap.parse_args(argv)
    if not a.data_dir:
        print("No data folder. Set GRAPHIDS_DATA_DIR or pass --data-dir.")
        return 2
    if not (a.out / "runs").exists():
        print(f"No benchmark runs in {a.out}")
        return 2
    a.runs_dir.mkdir(parents=True, exist_ok=True)
    c = export(a.out, a.runs_dir, a.data_dir, a.dry_run)
    verb = "would be exported" if a.dry_run else "exported"
    print(f"\n{c['exported']} {verb}, {c['skipped']} already there, {c['problems']} problems -> {a.runs_dir}")
    return 1 if c["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
