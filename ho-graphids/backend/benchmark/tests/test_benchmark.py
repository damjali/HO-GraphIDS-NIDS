"""Tests for the benchmark scripts. No GPU or dataset needed.

    backend\\graphids\\.venv\\Scripts\\python.exe -m pytest backend/benchmark/tests -q
"""

import json
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aggregate  # noqa: E402
import run_benchmark as rb  # noqa: E402
from bench_common import config_grid, dataset_name, run_dir, write_json  # noqa: E402

ARGS = SimpleNamespace(max_epochs=None, patience=None)
TASK = {"dataset": "NF-UNSW-NB15-v2", "config": config_grid()[1], "seed": 24}  # h2-edge


# ---------- plan ----------
def test_config_grid_runs_single_hop_once():
    assert [c["id"] for c in config_grid()] == ["h1", "h2-edge", "h2-node", "h3-edge", "h3-node"]
    assert [c["id"] for c in config_grid((1, 2), ("edge",))] == ["h1", "h2-edge"]


def test_dataset_aliases():
    assert dataset_name("unsw-v2") == "NF-UNSW-NB15-v2"
    assert dataset_name("nf-cse-cic-ids2018-v3") == "NF-CSE-CIC-IDS2018-v3"
    with pytest.raises(ValueError):
        dataset_name("kdd")


def test_plan_goes_seed_by_seed_within_a_dataset():
    cfgs = config_grid((1, 2), ("edge",))
    plan = rb.build_plan(["A", "B"], cfgs, [1, 2])
    assert [(t["dataset"], t["seed"], t["config"]["id"]) for t in plan] == [
        ("A", 1, "h1"), ("A", 1, "h2-edge"), ("A", 2, "h1"), ("A", 2, "h2-edge"),
        ("B", 1, "h1"), ("B", 1, "h2-edge"), ("B", 2, "h1"), ("B", 2, "h2-edge"),
    ]  # fmt: skip


def test_default_plan_is_sixty_runs():
    a = rb.parse_args([])
    assert len(rb.build_plan(a.dataset_list, a.config_list, a.seed_list)) == 60


def test_smoke_is_small_and_separate(tmp_path):
    a = rb.parse_args(["--smoke", "--out", str(tmp_path / "benchmark")])
    assert a.out.name == "benchmark-smoke"
    assert (a.dataset_list, a.seed_list, a.max_epochs) == (["NF-UNSW-NB15-v2"], [24], 1)
    assert [c["id"] for c in a.config_list] == ["h1", "h2-edge"]


def test_dry_run_trains_nothing(tmp_path, capsys):
    assert rb.main(["--dry-run", "--out", str(tmp_path)]) == 0
    assert "60 runs" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_preflight_names_what_is_missing(tmp_path):
    a = rb.parse_args(["--datasets", "unsw-v2", "--data-dir", str(tmp_path)])
    problems = " ".join(rb.preflight(a))
    assert "CSV not found" in problems and "cache is missing" in problems
    assert any("No data folder" in p for p in rb.preflight(rb.parse_args(["--data-dir", ""])))


# ---------- reading the training output ----------
def test_parser_handles_tqdm_and_split_chunks():
    p = rb.OutputParser()
    stream = (
        b"Number of features: 41\nStarting training...\n"
        b"\rEpochs:   0%|          | 0/3 [00:00<?, ?it/s]"
        b"\nEPOCH: 1/3|0.5|0.6|0.7\n"
        b"\rEpochs:  33%|###3      | 1/3 [00:10<00:20]\nEPOCH: 2/3|0.4|0.5|0.8\n"
        b"EPOCH: 3/3|0.3|0.4|0.8\nEarly stopping!\nEvaluating on test set...\n"
        b"Detected Benign: 90\nDetected Malicious: 10\nTest macro F1-score: 0.9123\n"
        b"Test PR-AUC/AP: 0.8456\nTest prediction time: 1.5000 seconds\n"
        b"Peak GPU memory usage: 808.71 MB\n"
    )
    # Feed in awkward 7-byte pieces, with the clock advancing one second per piece.
    t = 100.0
    for i in range(0, len(stream), 7):
        p.feed(stream[i : i + 7], t)
        t += 1
    p.close(t)
    assert p.features == 41 and p.early_stopped
    assert [e["epoch"] for e in p.epochs] == [1, 2, 3]
    assert p.epochs[1]["valPrAuc"] == 0.8
    assert p.test == {
        "benign": 90, "malicious": 10, "f1": 0.9123, "prAuc": 0.8456, "predictionSeconds": 1.5,
    }  # fmt: skip
    assert p.peak_gpu_mb == pytest.approx(808.71)
    assert p.t_eval > p.t_train
    assert not any(line.startswith("Epochs:") for line in p.tail)  # bars are not kept
    assert all(h["seconds"] > 0 for h in p.history())


def test_parser_turns_nan_into_none():
    p = rb.OutputParser()
    p.feed(b"Test macro F1-score: nan\n", 1.0)
    assert p.test["f1"] is None


def test_failure_kinds():
    assert rb.failure_kind("torch.OutOfMemoryError: CUDA out of memory. Tried") == "gpu-oom"
    assert rb.failure_kind("OSError: [WinError 1455] The paging file is too small") == "ram-oom"
    assert rb.failure_kind("MemoryError") == "ram-oom"
    assert rb.failure_kind("ValueError: boom") == "other"


# ---------- a whole run, with a fake training process ----------
FAKE_OK = textwrap.dedent(
    """
    import sys, time
    print("Number of features: 41"); print("Starting training..."); sys.stdout.flush()
    for e in (1, 2, 3):
        sys.stdout.write("\\rEpochs: %d/3 [bar]" % (e - 1)); sys.stdout.flush()
        time.sleep(0.3)
        print("\\nEPOCH: %d/3|0.5|0.6|%s" % (e, [0.5, 0.9, 0.7][e - 1]), flush=True)
    print("Evaluating on test set...")
    print("Detected Benign: 90"); print("Detected Malicious: 10")
    print("Test macro F1-score: 0.9123"); print("Test PR-AUC/AP: 0.8456")
    print("Test prediction time: 1.5000 seconds"); print("Peak GPU memory usage: 808.71 MB")
    """
)
FAKE_OOM = "import sys; print('torch.OutOfMemoryError: CUDA out of memory.'); sys.exit(1)"


def runner(tmp_path, monkeypatch, script):
    r = rb.Runner(tmp_path, "unused", sys.executable, 0, attacks=False)
    monkeypatch.setattr(r, "command", lambda task, d: [sys.executable, "-c", script])
    return r


def test_a_completed_run_is_recorded(tmp_path, monkeypatch):
    m = runner(tmp_path, monkeypatch, FAKE_OK).execute(TASK, ARGS)
    assert m["status"] == "completed" and m["failureKind"] is None
    assert m["test"]["prAuc"] == 0.8456 and m["test"]["f1"] == 0.9123
    assert m["epochs"] == 3 and m["bestEpoch"] == 2  # highest validation PR-AUC
    assert m["peakGpuMb"] == pytest.approx(808.71)
    assert m["trainSeconds"] > 0.5 and m["secPerEpoch"] > 0.2
    assert m["numHops"] == 2 and m["hopMode"] == "edge" and m["config_values"]["num_hops"] == 2
    d = run_dir(tmp_path, TASK["dataset"], "h2-edge", 24)
    assert "num_hops:\n  value: 2" in (d / "config.yaml").read_text()
    assert (d / "log.txt").read_bytes().count(b"EPOCH:") == 3  # the raw log is kept
    assert rb.state_of(tmp_path, TASK) == "done"


def test_a_failed_run_says_what_ran_out(tmp_path, monkeypatch):
    m = runner(tmp_path, monkeypatch, FAKE_OOM).execute(TASK, ARGS)
    assert m["status"] == "failed" and m["failureKind"] == "gpu-oom"
    assert "out of memory" in m["error"]
    assert rb.state_of(tmp_path, TASK) == "failed"


def test_an_interrupted_attempt_starts_clean(tmp_path, monkeypatch):
    d = run_dir(tmp_path, TASK["dataset"], "h2-edge", 24)
    d.mkdir(parents=True)
    (d / "model.ckpt").write_bytes(b"stale")  # main.py would resume from this
    assert rb.state_of(tmp_path, TASK) == "pending"
    runner(tmp_path, monkeypatch, FAKE_OK).execute(TASK, ARGS)
    assert not (d / "model.ckpt").exists()


def test_epoch_cap_and_patience_go_into_the_config(tmp_path, monkeypatch):
    args = SimpleNamespace(max_epochs=7, patience=3)
    m = runner(tmp_path, monkeypatch, FAKE_OK).execute(TASK, args)
    assert m["maxEpochs"] == 7 and m["config_values"]["patience"] == 3


# ---------- aggregation ----------
def fake_run(dataset, cfg, seed, pr, f1=0.9, status="completed", attacks=None):
    c = {x["id"]: x for x in config_grid()}[cfg]
    return {
        "dataset": dataset, "config": cfg, "numHops": c["numHops"], "hopMode": c["hopMode"],
        "seed": seed, "status": status, "epochs": 30, "trainSeconds": 600.0, "secPerEpoch": 20.0,
        "peakGpuMb": 900.0, "peakRamMb": 4000.0, "bestEpoch": 20, "earlyStopped": True,
        "test": {"prAuc": pr, "f1": f1}, "attacks": attacks,
    }  # fmt: skip


def write_runs(out, runs):
    for r in runs:
        write_json(run_dir(out, r["dataset"], r["config"], r["seed"]) / "metrics.json", r)


DS = "NF-UNSW-NB15-v2"
PLAN = {"datasets": [DS], "configs": config_grid(), "seeds": [24, 25, 26], "total": 15}


def sample_runs():
    atk = {"Benign": {"total": 100, "flagged": 10}, "DoS": {"total": 50, "flagged": 45}}
    runs = []
    for s, (a, b, c) in zip((24, 25, 26), [(0.900, 0.920, 0.908), (0.910, 0.930, 0.912), (0.905, 0.925, 0.904)]):
        runs += [
            fake_run(DS, "h1", s, a, attacks=atk),
            fake_run(DS, "h2-edge", s, b, attacks=atk),
            fake_run(DS, "h3-edge", s, c),
        ]
    return runs


def test_statistics():
    s = aggregate.stat([1, 2, 3])
    assert s["mean"] == 2 and s["std"] == 1 and (s["min"], s["max"]) == (1, 3)  # n - 1
    assert aggregate.stat([5])["std"] is None
    assert aggregate.stat([None, float("nan")]) is None


def test_best_configuration_and_verdicts():
    ds = aggregate.summarize(sample_runs(), PLAN)["datasets"][0]
    by = {c["id"]: c for c in ds["configs"]}
    assert ds["best"]["prAuc"] == "h2-edge" and ds["baseline"] == "h1"
    assert by["h1"]["metrics"]["prAuc"]["mean"] == pytest.approx(0.905)
    clear = by["h2-edge"]["vsBaseline"]["prAuc"]  # 0.925 vs 0.905, ranges do not overlap
    assert clear["verdict"] == "better" and clear["wins"] == 3 and clear["delta"] == pytest.approx(0.02)
    assert not clear["rangesOverlap"] and clear["p"] < 0.05
    assert by["h3-edge"]["vsBaseline"]["prAuc"]["verdict"] == "within-noise"
    assert by["h1"]["vsBaseline"] is None
    assert by["h2-edge"]["counts"] == {"planned": 3, "completed": 3, "failed": 0}
    assert by["h2-node"]["counts"] if "h2-node" in by else True  # not run: simply absent
    assert ds["verdict"]["bestVsBaseline"]["verdict"] == "better"
    assert ds["verdict"]["runnerUp"] == "h3-edge"


def test_one_seed_is_never_called_clear():
    runs = [fake_run(DS, "h1", 24, 0.90), fake_run(DS, "h2-edge", 24, 0.95)]
    ds = aggregate.summarize(runs, PLAN)["datasets"][0]
    assert ds["best"]["prAuc"] == "h2-edge"
    assert ds["configs"][1]["vsBaseline"]["prAuc"]["verdict"] == "insufficient"


def test_failed_runs_are_counted_not_averaged():
    runs = sample_runs() + [fake_run(DS, "h3-node", 24, None, status="failed")]
    runs[-1]["test"] = {}
    runs[-1]["failureKind"] = "ram-oom"
    ds = aggregate.summarize(runs, PLAN)["datasets"][0]
    node = next(c for c in ds["configs"] if c["id"] == "h3-node")
    assert node["counts"] == {"planned": 3, "completed": 0, "failed": 1}
    assert node["metrics"]["prAuc"] is None
    assert ds["best"]["prAuc"] == "h2-edge"
    assert any(r["failureKind"] == "ram-oom" for r in ds["runs"])


def test_per_attack_detection_rates():
    ds = aggregate.summarize(sample_runs(), PLAN)["datasets"][0]
    h1 = next(c for c in ds["configs"] if c["id"] == "h1")
    assert h1["attacks"]["DoS"]["mean"] == pytest.approx(0.9)
    assert h1["attacks"]["Benign"]["mean"] == pytest.approx(0.1)  # false alarm rate
    assert ds["attackOrder"] == ["DoS"]  # Benign is not an attack


def test_outputs_are_written_and_valid_json(tmp_path):
    write_runs(tmp_path, sample_runs())
    write_json(tmp_path / "status.json", {"state": "finished", "plan": PLAN})
    summary = aggregate.write_outputs(tmp_path)
    assert json.loads((tmp_path / "summary.json").read_text())["counts"]["completed"] == 9
    assert summary["plan"]["total"] == 15
    md = (tmp_path / "RESULTS.md").read_text(encoding="utf-8")
    assert "Best by PR-AUC: **2 hops, edge**" in md and "0.9250 ± 0.0050" in md
    assert len((tmp_path / "results.csv").read_text().splitlines()) == 10  # header + 9


# ---------- crash guards ----------
def test_waits_for_memory_then_goes(monkeypatch):
    free = iter([2.0, 2.0, 8.0])
    monkeypatch.setattr(rb, "free_ram_gb", lambda: next(free))
    monkeypatch.setattr(rb, "free_vram_mb", lambda: 9000.0)
    said, naps = [], []
    waited = rb.wait_for_resources(5, 2500, say=said.append, sleep=naps.append, poll=30)
    assert waited == 60 and naps == [30, 30] and len(said) == 1  # told once, not every poll


def test_stops_waiting_after_the_timeout(monkeypatch):
    monkeypatch.setattr(rb, "free_ram_gb", lambda: 1.0)
    monkeypatch.setattr(rb, "free_vram_mb", lambda: 9000.0)
    said = []
    waited = rb.wait_for_resources(5, 2500, timeout=90, say=said.append, sleep=lambda s: None, poll=30)
    assert waited == 90 and "starting anyway" in said[-1]


def test_unknown_memory_never_blocks(monkeypatch):
    monkeypatch.setattr(rb, "free_ram_gb", lambda: None)
    monkeypatch.setattr(rb, "free_vram_mb", lambda: None)
    assert rb.wait_for_resources(5, 2500, sleep=lambda s: pytest.fail("slept")) == 0


# ---------- export to the app's runs folder ----------
def test_export_copies_the_exact_model_and_is_repeatable(tmp_path):
    import export_to_runs as ex

    out, runs, data = tmp_path / "bench", tmp_path / "runs", tmp_path / "data"
    run = fake_run(DS, "h2-node", 24, 0.85)
    run.update(startedAt="2026-12-09T15:32:17+00:00", finishedAt="2026-12-09T15:40:47+00:00", features=41,
               maxEpochs=100, config_values={"num_hops": 2, "hop_mode": "node", "num_layers": 1, "fraction": None},
               history=[{"epoch": 1, "trainLoss": 1.0, "valLoss": 0.5, "valPrAuc": 0.8, "seconds": 20}])  # fmt: skip
    run["test"].update(benign=90, malicious=10, predictionSeconds=1.0)
    write_runs(out, [run])
    d = run_dir(out, DS, "h2-node", 24)
    (d / "model.ckpt").write_bytes(b"weights")
    (d / "config.yaml").write_text("num_hops:\n  value: 2\n")
    (data / "pyg_graph_data" / DS).mkdir(parents=True)
    (data / "pyg_graph_data" / DS / "scaler.pkl").write_bytes(b"not a real scaler")

    c = ex.export(out, runs, str(data), say=lambda *_: None)
    assert c == {"exported": 1, "skipped": 0, "problems": 0}
    [new] = list(runs.iterdir())
    assert new.name.startswith("train-20261209-153217-") and (new / "model.ckpt").read_bytes() == b"weights"
    meta = json.loads((new / "meta.json").read_text())
    assert meta["id"] == new.name and meta["modelType"] == "HO-GraphIDS" and meta["hopMode"] == "node"
    assert meta["status"] == "completed" and meta["hasCheckpoint"] and meta["metrics"]["prAuc"] == 0.85
    assert meta["benchmark"] == {"config": "h2-node", "seed": 24} and meta["dataset"]["id"] == "nf-unsw-nb15-v2"
    assert (new / "scaler.pkl").exists()

    assert ex.export(out, runs, str(data), say=lambda *_: None) == {"exported": 0, "skipped": 1, "problems": 0}


def test_export_reports_a_missing_scaler_instead_of_a_broken_model(tmp_path):
    import export_to_runs as ex

    out, runs = tmp_path / "bench", tmp_path / "runs"
    run = fake_run(DS, "h1", 24, 0.8)
    run.update(startedAt="2026-12-09T15:32:17+00:00", config_values={})
    write_runs(out, [run])
    d = run_dir(out, DS, "h1", 24)
    (d / "model.ckpt").write_bytes(b"w")
    (d / "config.yaml").write_text("x: 1\n")
    runs.mkdir()
    assert ex.export(out, runs, str(tmp_path / "nodata"), say=lambda *_: None)["problems"] == 1
    assert list(runs.iterdir()) == []


# ---------- FortiGate cleaning and attack injection ----------
def fortigate_like(n=400, seed=0):
    import numpy as np
    import pandas as pd

    r = np.random.default_rng(seed)
    t1 = 1_000_000_000
    end = t1 - r.integers(0, 3_000_000, n)
    dur = r.choice([2, 6, 13, 180, 181], n) * 1000
    hosts = [f"8.8.{i}.{j}" for i in range(4) for j in range(1, 6)] + ["10.0.0.5", "10.0.0.6", "10.0.0.7", "10.0.0.8"]
    df = pd.DataFrame({
        "IPV4_SRC_ADDR": r.choice(hosts, n), "IPV4_DST_ADDR": r.choice(hosts[:6], n),
        "FLOW_START_MILLISECONDS": end - dur, "FLOW_END_MILLISECONDS": end, "L4_SRC_PORT": r.integers(1024, 65535, n).astype(float),
        "L4_DST_PORT": r.choice([443.0, 53.0, 80.0, 22.0], n), "PROTOCOL": 6, "IN_BYTES": r.integers(100, 9000, n).astype(float),
        "OUT_BYTES": r.integers(100, 9000, n).astype(float), "IN_PKTS": r.integers(1, 30, n).astype(float), "OUT_PKTS": r.integers(1, 30, n).astype(float),
        "FLOW_DURATION_MILLISECONDS": dur, "APP_RISK": 2.0, "IN_BYTES_PER_PKT": 100.0, "OUT_BYTES_PER_PKT": 100.0, "APP_SSL": 0,
        "Label": (r.random(n) < 0.03).astype(int), "Attack": "Benign",
    })  # fmt: skip
    df.loc[df.Label == 1, "Attack"] = "Suspicious"
    df.loc[0, "FLOW_START_MILLISECONDS"] = df.FLOW_END_MILLISECONDS.min() - 10**9  # an old session
    df.loc[1, ["IN_PKTS", "OUT_PKTS"]] = 0  # an empty one
    return df


def test_fortigate_cleaning_steps():
    import prepare_fortigate as pf

    raw = fortigate_like()
    clean, info = pf.clean(raw)
    assert "L4_SRC_PORT" not in clean
    assert (clean.FLOW_START_MILLISECONDS >= raw.FLOW_END_MILLISECONDS.min()).all()
    assert ((clean.IN_PKTS > 0) | (clean.OUT_PKTS > 0)).all()
    assert (clean.Label == 0).all() and (clean.Attack == "Unverified-Suspicious").sum() == info["unverified_suspicious"]


def test_injected_attacks_follow_the_real_data_conventions():
    import prepare_fortigate as pf

    clean, _ = pf.clean(fortigate_like(1500))
    inj = pf.Injector(clean, seed=1)
    att = inj.all()
    assert set(att.Attack) == {"PortScan", "BruteForce", "DDoS", "Exfiltration", "Beaconing"} and (att.Label == 1).all()
    assert (att.FLOW_DURATION_MILLISECONDS % 1000 == 0).all()  # whole seconds, like FortiGate
    assert set(att.FLOW_DURATION_MILLISECONDS) <= set(clean.FLOW_DURATION_MILLISECONDS)  # real durations
    assert (att.FLOW_START_MILLISECONDS >= inj.t0).all() and (att.FLOW_END_MILLISECONDS <= inj.t1).all()
    assert (att.FLOW_END_MILLISECONDS - att.FLOW_START_MILLISECONDS == att.FLOW_DURATION_MILLISECONDS).all()
    again = pf.Injector(clean, seed=1).all()
    assert again.equals(att)  # reproducible


def test_log_transform_tames_outliers():
    import numpy as np
    import prepare_fortigate as pf

    df = fortigate_like(50)
    df.loc[2, "IN_BYTES"] = 78e9
    out = pf.log_transform(df)
    assert out.IN_BYTES.max() == pytest.approx(np.log1p(78e9)) and out.IN_BYTES.max() < 30


def test_injection_is_identical_in_separate_processes(tmp_path):
    """Python randomises set ordering per process; the dataset must not depend on it."""
    import os
    import subprocess

    fortigate_like(1500).to_csv(tmp_path / "raw.csv", index=False)
    code = (
        "import sys, hashlib, pandas as pd; sys.path.insert(0, sys.argv[1]); import prepare_fortigate as pf;"
        "c, _ = pf.clean(pd.read_csv(sys.argv[2])); a = pf.Injector(c, 3).all();"
        "print(hashlib.sha1(a.to_csv(index=False).encode()).hexdigest())"
    )
    here = str(Path(__file__).resolve().parents[1])
    out = {
        subprocess.run(
            [sys.executable, "-c", code, here, str(tmp_path / "raw.csv")],
            capture_output=True, text=True, check=True, env={**os.environ, "PYTHONHASHSEED": seed},
        ).stdout.strip()
        for seed in ("1", "2")
    }  # fmt: skip
    assert len(out) == 1
