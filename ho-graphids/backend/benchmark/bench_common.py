"""Names, paths and small helpers shared by the benchmark scripts."""

from __future__ import annotations

import json
import os
from pathlib import Path

# backend/benchmark/ -> backend/ -> ho-graphids/ (the Next.js app)
APP_DIR = Path(__file__).resolve().parents[2]
GRAPHIDS_ROOT = APP_DIR / "backend" / "graphids"
BACKEND_DIR = APP_DIR / "backend"

# Run order. Small datasets first, so useful results appear early.
DATASETS = [
    "NF-UNSW-NB15-v2",
    "NF-UNSW-NB15-v3",
    "NF-CSE-CIC-IDS2018-v2",
    "NF-CSE-CIC-IDS2018-v3",
]
ALIASES = {
    "unsw-v2": "NF-UNSW-NB15-v2",
    "unsw-v3": "NF-UNSW-NB15-v3",
    "cse-v2": "NF-CSE-CIC-IDS2018-v2",
    "cse-v3": "NF-CSE-CIC-IDS2018-v3",
    "fortigate": "FORTIGATE-INJECTED-v3",
}


def dataset_name(text: str) -> str:
    """Accept a full dataset name or a short alias such as "unsw-v2"."""
    key = text.strip().lower()
    for full in DATASETS:
        if key == full.lower():
            return full
    if key in ALIASES:
        return ALIASES[key]
    # any other dataset that has a tuned config (e.g. made by prepare_fortigate.py)
    for cfg in (GRAPHIDS_ROOT / "configs").glob("*.yaml"):
        if cfg.stem.lower() == key:
            return cfg.stem
    raise ValueError(f"unknown dataset {text!r}; use one of: {', '.join(DATASETS)}")


def config_id(num_hops: int, hop_mode: str) -> str:
    """"h1" for the original single-hop GraphIDS, "h2-edge", "h3-node", ... otherwise.

    With one hop there are no extra layers, so hop_mode changes nothing and the
    two modes would be the same model: it is run once.
    """
    return "h1" if num_hops == 1 else f"h{num_hops}-{hop_mode}"


def config_grid(hops=(1, 2, 3), modes=("edge", "node")) -> list[dict]:
    grid, seen = [], set()
    for h in hops:
        for m in ("edge",) if h == 1 else modes:
            cid = config_id(h, m)
            if cid not in seen:
                seen.add(cid)
                grid.append({"id": cid, "numHops": h, "hopMode": m})
    return grid


def env_file_value(key: str) -> str | None:
    """A value from ho-graphids/.env.local, which the web app reads as well."""
    try:
        for line in (APP_DIR / ".env.local").read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name.strip() == key:
                return value.strip().strip("'\"")
    except OSError:
        pass
    return None


def default_data_dir() -> str | None:
    return os.environ.get("GRAPHIDS_DATA_DIR") or env_file_value("GRAPHIDS_DATA_DIR")


def default_out_dir() -> Path:
    custom = os.environ.get("GRAPHIDS_BENCHMARK_DIR") or env_file_value("GRAPHIDS_BENCHMARK_DIR")
    return Path(custom) if custom else APP_DIR / "benchmark"


def run_dir(out: Path, dataset: str, config: str, seed: int) -> Path:
    return out / "runs" / dataset / config / f"seed-{seed}"


def read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path: Path, obj) -> None:
    """Write atomically, so the web app never reads half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj, indent=2, allow_nan=False))
        f.flush()
        os.fsync(f.fileno())  # on disk before the rename, or a crash can leave zeros
    os.replace(tmp, path)
