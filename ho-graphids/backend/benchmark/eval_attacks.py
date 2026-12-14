"""Per-attack-type detection of a trained model on its held-out test split.

This is evaluation, so it is the one place that looks at the dataset's labels, and
only AFTER the model has scored the traffic: the labels are removed before scoring
and are used just to group the verdicts. (The web app's Test page never sees them.)

    python eval_attacks.py --root <GraphIDS dir> --checkpoint model.ckpt \
        --config config.yaml --scaler scaler.pkl --csv data.csv \
        --dataset NF-UNSW-NB15-v2 --seed 24 --data-dir <data> --out attacks.json

Reuses the scoring code of backend/score_flows.py, so it judges sessions exactly as
the Test page does.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend/

import score_flows as sf  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="GraphIDS project directory")
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--scaler", required=True)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--seed", type=int, default=24)
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    sf.setup_repo(a.root)

    import numpy as np
    from sklearn.metrics import average_precision_score, f1_score

    cfg, scaler, features = sf.load_run(a.config, a.scaler)
    df = sf.read_test_split(a.csv, cfg, a.dataset, a.seed, a.data_dir)
    label = df["Label"].astype(int).to_numpy()
    attack = df["Attack"].astype(str).to_numpy()

    # The model gets the traffic only.
    idx, err, threshold = sf.compute_scores(
        df.drop(columns=["Label", "Attack"]), cfg, scaler, features, a.checkpoint, a.seed
    )
    flagged = err > threshold
    y, kind = label[idx], attack[idx]

    attacks = {
        str(name): {"total": int((kind == name).sum()), "flagged": int(flagged[kind == name].sum())}
        for name in np.unique(kind)
    }
    result = {
        "threshold": threshold,
        "flows": int(len(idx)),
        "attacks": attacks,
        "confusion": {
            "tp": int((flagged & (y == 1)).sum()),
            "fp": int((flagged & (y == 0)).sum()),
            "tn": int((~flagged & (y == 0)).sum()),
            "fn": int((~flagged & (y == 1)).sum()),
        },
        # Cross-check of main.py's own numbers. Not identical: main.py samples its
        # batches in another random order.
        "crossCheck": {
            "f1": float(f1_score(y, flagged.astype(int), average="macro", zero_division=0)),
            "prAuc": float(average_precision_score(y, err)) if len(set(y.tolist())) > 1 else None,
        },
    }
    Path(a.out).write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    print("Done", flush=True)


if __name__ == "__main__":
    main()
