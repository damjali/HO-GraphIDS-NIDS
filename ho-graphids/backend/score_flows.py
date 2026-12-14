"""Score a NetFlow CSV (an upload, or a dataset's held-out test split) with a model trained by GraphIDS / HO-GraphIDS.

This is pure inference, as on live traffic: any Label / Attack columns are thrown
away before scoring, and nothing is compared with them. Evaluating a model against
labels happens at the end of training (main.py).

GraphIDS' own main.py can only evaluate the held-out split of one of its four
datasets. This script is the missing "inference on new data" path. It does NOT
modify the GraphIDS repository: it imports the repo's own model, window dataset
and error function and repeats the preprocessing of utils/dataloaders.py
(_process) using the scaler that was saved when the model was trained.

Usage (run with the GraphIDS virtualenv's python, cwd anywhere):
    python score_flows.py --root <GraphIDS dir> --checkpoint model.ckpt \
        --config config.yaml --scaler scaler.pkl --csv flows.csv --out result.json \
        [--db flows.db] [--test-split --seed 24 --dataset NF-UNSW-NB15-v2]

--db stores every scored flow (all CSV columns + score and verdict) in SQLite for
the web UI's session explorer.

Progress is printed as "PROGRESS: <phase>|<percent>" lines for the web UI.
"""

import argparse
import json
import math
import os
import pickle
import sqlite3
import sys
import time
import warnings


def progress(phase, pct):
    print(f"PROGRESS: {phase}|{int(pct)}", flush=True)


def fail(msg):
    print(f"Error: {msg}", flush=True)
    sys.exit(1)


def clean(v):
    """JSON cannot hold NaN/inf; turn them into null."""
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def setup_repo(root):
    """Make the unmodified GraphIDS code importable (it also expects cwd = its root)."""
    sys.path.insert(0, root)
    os.chdir(root)
    warnings.filterwarnings(
        "ignore", message="The PyTorch API of nested tensors is in prototype stage"
    )


def read_test_split(path, cfg, name, seed, data_dir=None):
    """The rows of main.py's test split, without loading the whole CSV into RAM.

    The repo's split depends only on row order, Attack and (for v3) the start
    time, so pick the rows from those columns, then read just those rows.

    The split is made with the seed the data cache was BUILT with (its .seed
    file), not the seed of the model: a model trained with another seed still
    reuses that cache, so its held-out rows are the cache's.
    """
    import pandas as pd
    from utils.dataloaders import NetFlowDataset

    split = NetFlowDataset.__new__(NetFlowDataset)
    split.name = name
    split.fraction = cfg.get("fraction")
    split.split_mode = cfg.get("split_mode", "stratified")
    split.distribution_segment = cfg.get("distribution_segment", "pre_shift")
    if data_dir:
        seed_file = os.path.join(data_dir, "pyg_graph_data", split._cache_name(), ".seed")
        if os.path.exists(seed_file):
            with open(seed_file) as f:
                seed = int(f.read().strip())
    split.seed = seed
    keys = pd.read_csv(path, usecols=lambda c: c in ("Attack", split.TIMESTAMP_COL))
    if cfg.get("fraction") is not None:
        keys = keys.groupby(by="Attack").sample(frac=cfg["fraction"], random_state=seed)
    order = split._split_dataframe(keys)[2].index
    del keys
    wanted = order.sort_values()
    parts = [c.loc[c.index.intersection(wanted)] for c in pd.read_csv(path, chunksize=500_000)]
    return pd.concat(parts).loc[order]


def load_run(config_path, scaler_path):
    """(config, scaler, feature names) of a trained run. The config is wandb style
    (key -> {value: v}); it is flattened to key -> v."""
    import yaml

    with open(config_path) as f:
        raw = yaml.safe_load(f)
    cfg = {k: (v["value"] if isinstance(v, dict) and "value" in v else v) for k, v in raw.items()}
    with open(scaler_path, "rb") as f:
        scaler = pickle.load(f)
    if not hasattr(scaler, "feature_names_in_"):
        fail("the saved scaler has no feature names; retrain the model")
    return cfg, scaler, list(scaler.feature_names_in_)


def compute_scores(df, cfg, scaler, features, checkpoint, seed):
    """Anomaly score of every row of `df`, which must have no label columns.

    Returns (idx, err, threshold): the positions of the rows that could be scored,
    their reconstruction errors and the checkpoint's threshold. setup_repo() must
    have been called.
    """
    import numpy as np
    import pandas as pd
    import torch
    from torch.utils.data import DataLoader
    from torch_geometric.data import Data
    from torch_geometric.loader import LinkNeighborLoader

    from models.graphids import GraphIDS
    from utils.dataloaders import SequentialDataset, collate_fn
    from utils.trainers import calculate_errors

    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.manual_seed(seed)
    n_features = len(features)
    n = len(df)

    # ---- preprocess exactly like NetFlowDataset._process ----
    progress("Scaling features", 15)
    x = df[features].replace([np.inf, -np.inf], np.nan).fillna(0)
    x = np.clip(scaler.transform(x), -10, 10)  # same as the val/test path in training

    progress("Building graph", 25)
    codes, uniques = pd.factorize(pd.concat([df["IPV4_SRC_ADDR"], df["IPV4_DST_ADDR"]]))
    src, dst = codes[:n], codes[n:]
    num_nodes = len(uniques)
    graph = Data(
        x=torch.ones(num_nodes, n_features, dtype=torch.float),
        edge_index=torch.tensor(np.array([src, dst]), dtype=torch.long),
        edge_attr=torch.tensor(x, dtype=torch.float),
        edge_labels=torch.zeros(n, dtype=torch.long),  # unused; the loader wants one
        num_nodes=num_nodes,
    )

    # ---- model: same constructor call as main.py ----
    model = GraphIDS(
        ndim_in=n_features,
        edim_in=n_features,
        edim_out=cfg["edim_out"],
        embed_dim=cfg["ae_embedding_dim"],
        num_heads=4,
        num_layers=cfg["num_layers"],
        window_size=cfg["window_size"],
        dropout=cfg["dropout"],
        ae_dropout=cfg["ae_dropout"],
        positional_encoding=cfg["positional_encoding"],
        agg_type=cfg["agg_type"],
        mask_ratio=cfg["mask_ratio"],
        ae_feedforward_dim=cfg.get("ae_feedforward_dim", 256),
        # Older configs have no multi-hop keys: that is the single-hop GraphIDS.
        num_hops=cfg.get("num_hops", 1),
        hop_mode=cfg.get("hop_mode", "edge"),
    ).to(device)
    _, threshold = model.load_checkpoint(checkpoint)
    if threshold is None:
        fail("the checkpoint has no threshold; train it to completion first")
    model.eval()

    # ---- score: mirrors utils.trainers._collect_errors_and_labels, but keeps
    # the original row of every flow (the loader may shuffle) ----
    shuffle = cfg["positional_encoding"] == "None"
    # One sampling entry per hop, exactly as main.py does.
    fanout = [cfg["fanout"]] * cfg.get("num_hops", 1)
    loader = LinkNeighborLoader(
        data=graph,
        num_neighbors=fanout,
        edge_label_index=graph.edge_index,
        edge_label=graph.edge_labels,
        batch_size=cfg["batch_size"],
        shuffle=shuffle,
        num_workers=0,
        drop_last=False,
    )
    errors = torch.zeros(n)
    scored = torch.zeros(n, dtype=torch.bool)
    total_batches = max(1, math.ceil(n / cfg["batch_size"]))
    window = cfg["window_size"]
    with torch.inference_mode():
        for bi, batch in enumerate(loader):
            if not hasattr(batch, "input_id") or batch.input_id is None:
                fail("this PyG version does not expose input_id on link batches")
            ids = batch.input_id.cpu()
            batch.batch_edge_couples = batch.edge_label_index.t()
            batch = batch.to(device)
            emb = model.encoder(
                batch.edge_index, batch.edge_attr, batch.batch_edge_couples, batch.num_nodes
            )
            ae_loader = DataLoader(
                SequentialDataset(emb, window=window, step=window, device=device),
                batch_size=cfg["ae_batch_size"],
                collate_fn=collate_fn,
            )
            parts = []
            for ae_batch, mask in ae_loader:
                out = model.transformer(ae_batch, mask)
                parts.append(calculate_errors(out, ae_batch, mask).cpu())
            if parts:
                e = torch.cat(parts)
                if len(e) == len(ids):
                    errors[ids] = e
                    scored[ids] = True
            progress("Scoring flows", 30 + 65 * (bi + 1) / total_batches)

    idx = scored.nonzero().squeeze(1).numpy()
    if len(idx) == 0:
        fail("no flows could be scored")
    return idx, errors[idx].numpy(), float(threshold)


def write_db(path, flows):
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    flows.to_sql("flows", con, index=False, chunksize=50_000)
    for col in ["id", "score", "flagged", "IPV4_SRC_ADDR", "IPV4_DST_ADDR"]:
        con.execute(f'CREATE INDEX "ix_{col}" ON flows ("{col}")')
    con.commit()
    con.close()
    os.replace(tmp, path)


def analytics(flows):
    """Aggregates for the analyst overview. `flows` has one row per scored flow."""
    size = sum(flows[c] for c in ["IN_BYTES", "OUT_BYTES"] if c in flows.columns)
    f = flows.assign(_bytes=size)
    bad = f[f["flagged"] == 1]

    def ranked(col, n=10):
        if col not in f.columns:
            return []
        g = bad.groupby(col).agg(flagged=("flagged", "size"), bytes=("_bytes", "sum"))
        g = g.sort_values("flagged", ascending=False).head(n)
        total = f.loc[f[col].isin(g.index), col].value_counts()
        return [
            {"name": str(k), "flagged": int(r.flagged), "total": int(total[k]), "bytes": int(r.bytes)}
            for k, r in g.iterrows()
        ]

    out = {
        "totalBytes": int(f["_bytes"].sum()) if "IN_BYTES" in f.columns else 0,
        "flaggedBytes": int(bad["_bytes"].sum()) if "IN_BYTES" in f.columns else 0,
        "sourceHosts": int(bad["IPV4_SRC_ADDR"].nunique()),
        "destinationHosts": int(bad["IPV4_DST_ADDR"].nunique()),
        "sources": ranked("IPV4_SRC_ADDR"),
        "destinations": ranked("IPV4_DST_ADDR"),
        "ports": ranked("L4_DST_PORT"),
        "protocols": ranked("PROTOCOL", 6),
        "timeline": [],
    }
    # Only v3 data has timestamps.
    if "FLOW_START_MILLISECONDS" in f.columns:
        t = f["FLOW_START_MILLISECONDS"]
        lo, hi = int(t.min()), int(t.max())
        step = max(1, (hi - lo) // 48 + 1)
        g = f.groupby((t - lo) // step)["flagged"].agg(["size", "sum"])
        out["timeline"] = [
            {"start": lo + int(k) * step, "total": int(r["size"]), "flagged": int(r["sum"])}
            for k, r in g.iterrows()
        ]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="GraphIDS project directory")
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--config", required=True, help="the run's config.yaml")
    ap.add_argument("--scaler", required=True, help="scaler.pkl saved with the model")
    ap.add_argument("--csv", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--db", help="write every scored flow to this SQLite file")
    ap.add_argument("--test-split", action="store_true", help="score only the held-out split")
    ap.add_argument("--dataset", help="dataset name (with --test-split)")
    ap.add_argument("--seed", type=int, default=24)
    ap.add_argument("--data-dir", help="the data directory; its cache decides which rows are held out")
    ap.add_argument("--sample", type=float, default=100, help="percent of the rows to score")
    a = ap.parse_args()

    setup_repo(a.root)

    import numpy as np
    import pandas as pd

    started = time.perf_counter()

    progress("Loading model", 2)
    cfg, scaler, features = load_run(a.config, a.scaler)

    progress("Reading CSV", 5)
    if a.test_split:
        # Same rows as main.py --test: reuse the repo's own split code. The split
        # needs Attack only to pick those rows; it is dropped below.
        progress("Reading the test split", 10)
        df = read_test_split(a.csv, cfg, a.dataset, a.seed, a.data_dir)
    else:
        df = pd.read_csv(a.csv)
    df = df.drop(columns=["Label", "Attack"], errors="ignore")
    if a.sample < 100 and len(df):
        # Random rows, kept in their original order (v3 splits are sorted by time).
        keep = max(1, round(len(df) * a.sample / 100))
        rows = np.random.default_rng(a.seed).choice(len(df), size=keep, replace=False)
        df = df.iloc[np.sort(rows)]
    need = features + ["IPV4_SRC_ADDR", "IPV4_DST_ADDR"]
    missing = [c for c in need if c not in df.columns]
    if missing:
        fail("CSV is missing columns the model needs: " + ", ".join(missing[:10]))
    n = len(df)
    if n == 0:
        fail("the CSV has no rows")

    idx, err, threshold = compute_scores(df, cfg, scaler, features, a.checkpoint, a.seed)
    progress("Summarising", 96)
    pred = (err > threshold).astype(int)

    result = {
        "flows": int(n),
        "scoredFlows": int(len(idx)),
        "threshold": clean(float(threshold)),
        "predictedBenign": int((pred == 0).sum()),
        "predictedMalicious": int((pred == 1).sum()),
        "errorStats": {
            "min": clean(float(err.min())),
            "median": clean(float(np.median(err))),
            "mean": clean(float(err.mean())),
            "p99": clean(float(np.percentile(err, 99))),
            "max": clean(float(err.max())),
        },
        "seconds": round(time.perf_counter() - started, 2),
    }

    # One record per scored flow: the original columns plus the verdict.
    flows = df.iloc[idx].copy()
    flows.insert(0, "id", range(1, len(idx) + 1))
    flows.insert(1, "csv_row", flows.index + 2)
    flows["score"] = err.astype(float)
    flows["flagged"] = pred
    result["analytics"] = analytics(flows)
    if a.db:
        progress("Saving sessions", 98)
        write_db(a.db, flows)

    # Most anomalous flows and the hosts involved in the most flagged flows.
    cols = [
        c
        for c in [
            "IPV4_SRC_ADDR",
            "L4_SRC_PORT",
            "IPV4_DST_ADDR",
            "L4_DST_PORT",
            "PROTOCOL",
            "IN_BYTES",
            "OUT_BYTES",
        ]
        if c in df.columns
    ]
    order = np.argsort(-err)[: a.top]
    top = []
    for k in order:
        row = int(idx[k])
        rec = {"row": int(df.index[row]) + 2, "error": clean(float(err[k])), "flagged": bool(pred[k])}
        for c in cols:
            v = df.iloc[row][c]
            rec[c] = v.item() if hasattr(v, "item") else v
        top.append(rec)
    result["top"] = top

    flagged = df.iloc[idx[pred == 1]]
    hosts = pd.concat([flagged["IPV4_SRC_ADDR"], flagged["IPV4_DST_ADDR"]]).value_counts().head(10)
    result["topHosts"] = [{"ip": str(ip), "flaggedFlows": int(c)} for ip, c in hosts.items()]

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(result, f, allow_nan=False)
    progress("Done", 100)


if __name__ == "__main__":
    main()
