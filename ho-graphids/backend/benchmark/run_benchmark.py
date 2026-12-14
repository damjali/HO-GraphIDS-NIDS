"""Does a multi-hop encoder beat the original single-hop GraphIDS? Run the experiment.

For every dataset it trains each configuration with several seeds, measures the
held-out test PR-AUC and macro F1 (the repo's own evaluation in main.py), the
training time and the peak GPU and RAM use, and the detection rate per attack type.
Results are written under benchmark/ and shown on the web app's Results page.

Configurations (per dataset):
    h1        1 hop: the original GraphIDS (hop_mode does not apply)
    h2-edge   2 hops, extra hops aggregate neighbouring edges     } HO-GraphIDS
    h2-node   2 hops, extra hops aggregate neighbouring nodes     }
    h3-edge, h3-node   the same with 3 hops

Run it with the GraphIDS virtualenv's python (it needs torch):

    backend\\graphids\\.venv\\Scripts\\python.exe backend\\benchmark\\run_benchmark.py --dry-run
    backend\\graphids\\.venv\\Scripts\\python.exe backend\\benchmark\\run_benchmark.py --smoke
    backend\\graphids\\.venv\\Scripts\\python.exe backend\\benchmark\\run_benchmark.py

It can be stopped (Ctrl+C) and started again: finished runs are skipped. See
backend/benchmark/README.md for the design and how to read the results.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import importlib.metadata
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import aggregate  # noqa: E402
from bench_common import (  # noqa: E402
    APP_DIR,
    BACKEND_DIR,
    DATASETS,
    GRAPHIDS_ROOT,
    config_grid,
    dataset_name,
    default_data_dir,
    default_out_dir,
    read_json,
    run_dir,
    write_json,
)

EPOCH_RE = re.compile(r"^EPOCH:\s*(\d+)/(\d+)\|([^|]+)\|([^|]+)\|([^|]+)$")
NUM = r"([-+0-9.eE]+|nan|inf)"
# Rough seconds per epoch measured on an RTX 3060, only to size the --dry-run estimate.
SEC_PER_EPOCH = {"UNSW": 30, "CSE": 110}
TYPICAL_EPOCHS = 60


def finite(text: str):
    """A float from the log, or None for nan / inf (JSON cannot hold them)."""
    v = float(text)
    return v if v == v and v not in (float("inf"), float("-inf")) else None


# ---------- plan ----------
def build_plan(datasets, configs, seeds):
    """Dataset by dataset; within one, seed by seed, so after the first seed every
    configuration already has a result."""
    return [
        {"dataset": d, "config": c, "seed": s}
        for d in datasets
        for s in seeds
        for c in configs
    ]


def state_of(out: Path, task: dict) -> str:
    """"done", "failed" or "pending" for one planned run."""
    m = read_json(run_dir(out, task["dataset"], task["config"]["id"], task["seed"]) / "metrics.json")
    if not isinstance(m, dict):
        return "pending"
    return {"completed": "done", "failed": "failed"}.get(m.get("status"), "pending")


# ---------- reading the training process's output ----------
class OutputParser:
    """Turns the raw bytes main.py writes into the facts we record.

    tqdm redraws its bar with "\\r" and never ends the line, so both "\\r" and "\\n"
    end a line. Every line is stamped with the time it arrived, which is how epoch
    durations and the training time are measured.
    """

    def __init__(self):
        self.buf = b""
        self.tail = collections.deque(maxlen=60)  # last real lines (no progress bars)
        self.features = None
        self.epochs: list[dict] = []
        self.t_train = None
        self.t_eval = None
        self.early_stopped = False
        self.test: dict = {}
        self.peak_gpu_mb = None

    def feed(self, data: bytes, now: float):
        self.buf += data
        *lines, self.buf = re.split(rb"[\r\n]+", self.buf)
        for raw in lines:
            self.line(raw.decode("utf-8", "replace").strip(), now)

    def close(self, now: float):
        if self.buf:
            self.line(self.buf.decode("utf-8", "replace").strip(), now)
            self.buf = b""

    def line(self, text: str, now: float):
        if not text:
            return
        if not text.startswith("Epochs:"):
            self.tail.append(text)
        m = EPOCH_RE.match(text)
        if m:
            self.epochs.append(
                {
                    "epoch": int(m[1]),
                    "of": int(m[2]),
                    "trainLoss": float(m[3]),
                    "valLoss": float(m[4]),
                    "valPrAuc": float(m[5]),
                    "t": now,
                }
            )
            return
        if "Starting training" in text:
            self.t_train = now
        elif "Evaluating on test set" in text:
            self.t_eval = now
        elif "Early stopping" in text:
            self.early_stopped = True
        m = re.search(r"Number of features:\s*(\d+)", text)
        if m:
            self.features = int(m[1])
        m = re.search(rf"Peak GPU memory usage:\s*{NUM}\s*MB", text)
        if m:
            self.peak_gpu_mb = finite(m[1])
        for key, pattern in (
            ("benign", r"Detected Benign:\s*(\d+)"),
            ("malicious", r"Detected Malicious:\s*(\d+)"),
            ("f1", rf"Test macro F1-score:\s*{NUM}"),
            ("prAuc", rf"Test PR-AUC/AP:\s*{NUM}"),
            ("predictionSeconds", rf"Test prediction time:\s*{NUM}"),
        ):
            m = re.search(pattern, text)
            if m:
                self.test[key] = int(m[1]) if key in ("benign", "malicious") else finite(m[1])

    # ---- derived ----
    def history(self):
        out, prev = [], self.t_train
        for e in self.epochs:
            out.append(
                {
                    "epoch": e["epoch"],
                    "trainLoss": e["trainLoss"],
                    "valLoss": e["valLoss"],
                    "valPrAuc": e["valPrAuc"],
                    "seconds": round(e["t"] - prev, 2) if prev is not None else None,
                }
            )
            prev = e["t"]
        return out

    def error_text(self) -> str | None:
        """The most telling error line of a failed run."""
        pattern = re.compile(r"(Error|Exception|Killed|out of memory|WinError)", re.I)
        hits = [l for l in self.tail if pattern.search(l)]
        return hits[-1][:400] if hits else None


def failure_kind(tail_text: str) -> str:
    """Which resource a failed run ran out of, if it did."""
    t = tail_text.lower()
    if "cuda out of memory" in t or ("outofmemoryerror" in t and "cuda" in t):
        return "gpu-oom"
    if "memoryerror" in t or "winerror 1455" in t or "paging file" in t or "not enough memory" in t:
        return "ram-oom"
    return "other"


# ---------- processes ----------
def kill_tree(pid: int):
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        import signal

        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass


def tree_rss_mb(pid: int):
    """Resident memory of a process and everything it started, in MB."""
    try:
        import psutil

        root = psutil.Process(pid)
        total = 0
        for p in [root, *root.children(recursive=True)]:
            try:
                total += p.memory_info().rss
            except psutil.Error:
                pass
        return total / (1024 * 1024)
    except Exception:
        return None


def free_ram_gb():
    try:
        import psutil

        return psutil.virtual_memory().available / 2**30
    except Exception:
        return None


def free_vram_mb():
    try:
        q = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return float(q.stdout.strip().splitlines()[0]) if q.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def wait_for_resources(min_ram_gb, min_vram_mb, timeout=1800, say=print, sleep=time.sleep, poll=30):
    """Pause until enough RAM and VRAM are free (you opened a browser, a game, ...).

    Starting a run into a full machine is how long runs die. After `timeout` seconds
    it carries on anyway rather than wait forever. Returns the seconds waited.
    """
    waited, told = 0, False
    while True:
        ram, vram = free_ram_gb(), free_vram_mb()
        low_ram = ram is not None and ram < min_ram_gb
        low_vram = vram is not None and vram < min_vram_mb
        if not (low_ram or low_vram):
            return waited
        if waited >= timeout:
            say(f"  still low on memory after {fmt_time(waited)}; starting anyway")
            return waited
        if not told:
            told = True
            say(
                f"  waiting for memory: {ram:.1f} GB RAM free (need {min_ram_gb:g}), "
                f"{vram or 0:.0f} MB VRAM free (need {min_vram_mb:g}). Close other programs."
            )
        sleep(poll)
        waited += poll


def environment() -> dict:
    """What the numbers were measured on."""
    env = {"python": platform.python_version(), "platform": platform.platform()}
    for pkg in ("torch", "torch-geometric"):
        try:
            env[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            pass
    try:
        q = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if q.returncode == 0 and q.stdout.strip():
            env["gpu"] = q.stdout.strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return env


def keep_awake(on: bool):
    """Stop Windows from sleeping while a long benchmark runs."""
    if sys.platform != "win32":
        return
    import ctypes

    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(
        ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
    )


def pid_alive(pid) -> bool:
    if not pid:
        return False
    try:
        import psutil

        return psutil.pid_exists(int(pid))
    except Exception:
        return False


# ---------- status file (read by the web app) ----------
class Status:
    def __init__(self, path: Path, plan: dict, args: dict):
        self.path = path
        self.data = {
            "state": "running",
            "pid": os.getpid(),
            "startedAt": now_iso(),
            "plan": plan,
            "args": args,
            "environment": environment(),
            "done": 0,
            "failed": 0,
            "skipped": 0,
            "current": None,
        }

    def save(self, **changes):
        self.data.update(changes)
        self.data["updatedAt"] = now_iso()
        write_json(self.path, self.data)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


# ---------- one run ----------
class Runner:
    def __init__(self, out: Path, data_dir: str, python: str, workers: int, attacks: bool):
        self.out, self.data_dir, self.python = out, data_dir, python
        self.workers, self.attacks = workers, attacks

    # -- configuration of one run --
    def write_config(self, task: dict, args) -> dict:
        import yaml

        base = GRAPHIDS_ROOT / "configs" / f"{task['dataset']}.yaml"
        raw = yaml.safe_load(base.read_text(encoding="utf-8"))
        cfg = {k: (v["value"] if isinstance(v, dict) and "value" in v else v) for k, v in raw.items()}
        cfg["num_hops"] = task["config"]["numHops"]
        cfg["hop_mode"] = task["config"]["hopMode"]
        if args.max_epochs:
            cfg["num_epochs"] = args.max_epochs
        if args.patience:
            cfg["patience"] = args.patience
        d = run_dir(self.out, task["dataset"], task["config"]["id"], task["seed"])
        (d / "config.yaml").write_text(
            yaml.safe_dump({k: {"value": v} for k, v in cfg.items()}, sort_keys=False),
            encoding="utf-8",
        )
        return cfg

    def command(self, task: dict, d: Path) -> list[str]:
        return [
            self.python,
            "main.py",
            "--data_dir",
            self.data_dir,
            "--config",
            str(d / "config.yaml"),
            "--checkpoint",
            str(d / "model.ckpt"),
            "--seed",
            str(task["seed"]),
        ]

    # -- execute --
    def execute(self, task: dict, args, status: Status | None = None) -> dict:
        d = run_dir(self.out, task["dataset"], task["config"]["id"], task["seed"])
        if d.exists():  # an interrupted attempt: start clean, never resume from its checkpoint
            shutil.rmtree(d)
        d.mkdir(parents=True)
        cfg = self.write_config(task, args)
        cmd = self.command(task, d)

        env = {
            **os.environ,
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            "WANDB_MODE": "offline",
            "WANDB_SILENT": "true",
            "WANDB_DIR": str(d),
            "GRAPHIDS_NUM_WORKERS": str(self.workers),
        }
        parser = OutputParser()
        started_at = now_iso()
        t0 = time.monotonic()
        log = open(d / "log.txt", "wb")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            cmd,
            cwd=GRAPHIDS_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=flags,
            start_new_session=sys.platform != "win32",
        )

        def pump():
            while True:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                log.write(chunk)
                log.flush()
                parser.feed(chunk, time.monotonic())

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()

        peak_ram, last_beat = 0.0, 0.0
        try:
            while proc.poll() is None:
                rss = tree_rss_mb(proc.pid)
                if rss:
                    peak_ram = max(peak_ram, rss)
                if status and time.monotonic() - last_beat > 5:
                    last_beat = time.monotonic()
                    last = parser.epochs[-1] if parser.epochs else None
                    cur = dict(status.data.get("current") or {})
                    cur.update(
                        epoch=last["epoch"] if last else 0,
                        maxEpochs=cfg.get("num_epochs"),
                        valPrAuc=last["valPrAuc"] if last else None,
                        phase="training" if parser.t_train else "preparing",
                    )
                    status.save(current=cur)
                time.sleep(1)
        except BaseException:
            kill_tree(proc.pid)
            log.close()
            raise
        reader.join(timeout=10)
        parser.close(time.monotonic())
        log.close()
        t_end = time.monotonic()
        shutil.rmtree(d / "wandb", ignore_errors=True)  # offline wandb files; the log has it all

        metrics = self.collect(task, cfg, parser, proc.returncode, t0, t_end, peak_ram, started_at, cmd)
        if metrics["status"] == "completed" and self.attacks:
            self.evaluate_attacks(task, cfg, d, metrics)
        write_json(d / "metrics.json", metrics)
        return metrics

    def collect(self, task, cfg, p: OutputParser, code, t0, t_end, peak_ram, started_at, cmd) -> dict:
        ok = code == 0 and p.test.get("f1") is not None and p.test.get("prAuc") is not None
        hist = p.history()
        epochs = len(hist)
        best_epoch = None
        if hist:  # the saved model is the LAST epoch that reached the best validation PR-AUC
            top = max(h["valPrAuc"] for h in hist)
            best_epoch = [h["epoch"] for h in hist if h["valPrAuc"] == top][-1]
        durations = [h["seconds"] for h in hist if h["seconds"] is not None]
        tail = "\n".join(p.tail)
        return {
            "schema": aggregate.SCHEMA,
            "dataset": task["dataset"],
            "config": task["config"]["id"],
            "numHops": task["config"]["numHops"],
            "hopMode": task["config"]["hopMode"],
            "seed": task["seed"],
            "status": "completed" if ok else "failed",
            "failureKind": None if ok else failure_kind(tail),
            "error": None if ok else (p.error_text() or f"main.py exited with code {code}"),
            "exitCode": code,
            "startedAt": started_at,
            "finishedAt": now_iso(),
            "wallSeconds": round(t_end - t0, 1),
            "trainSeconds": round(p.t_eval - p.t_train, 1) if p.t_train and p.t_eval else None,
            "epochs": epochs,
            "maxEpochs": cfg.get("num_epochs"),
            "bestEpoch": best_epoch,
            "earlyStopped": p.early_stopped,
            "secPerEpoch": round(sum(durations) / len(durations), 2) if durations else None,
            "peakGpuMb": p.peak_gpu_mb,
            "peakRamMb": round(peak_ram, 1) if peak_ram else None,
            "features": p.features,
            "test": {
                "prAuc": p.test.get("prAuc"),
                "f1": p.test.get("f1"),
                "benign": p.test.get("benign"),
                "malicious": p.test.get("malicious"),
                "predictionSeconds": p.test.get("predictionSeconds"),
            },
            "history": hist,
            "attacks": None,
            "config_values": cfg,
            "command": cmd,
        }

    def cache_dir(self, dataset: str, cfg: dict) -> Path:
        name = dataset
        if cfg.get("fraction") is not None:
            name += "_" + str(cfg["fraction"]).replace(".", "_")
        return Path(self.data_dir) / "pyg_graph_data" / name

    def evaluate_attacks(self, task, cfg, d: Path, metrics: dict):
        """Detection per attack type, in a separate process so its memory is freed."""
        out = d / "attacks.json"
        cmd = [
            self.python,
            str(Path(__file__).with_name("eval_attacks.py")),
            "--root", str(GRAPHIDS_ROOT),
            "--checkpoint", str(d / "model.ckpt"),
            "--config", str(d / "config.yaml"),
            "--scaler", str(self.cache_dir(task["dataset"], cfg) / "scaler.pkl"),
            "--csv", str(Path(self.data_dir) / task["dataset"] / f"{task['dataset']}.csv"),
            "--dataset", task["dataset"],
            "--seed", str(task["seed"]),
            "--data-dir", self.data_dir,
            "--out", str(out),
        ]  # fmt: skip
        r = subprocess.run(cmd, cwd=GRAPHIDS_ROOT, capture_output=True, text=True, errors="replace")
        data = read_json(out) if r.returncode == 0 else None
        if data:
            metrics["attacks"] = data["attacks"]
            metrics["evalCheck"] = {"threshold": data["threshold"], **data["crossCheck"]}
            out.unlink(missing_ok=True)
        else:
            lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
            metrics["attacksError"] = (lines[-1] if lines else f"exit code {r.returncode}")[:400]


# ---------- command line ----------
def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="Benchmark GraphIDS (1 hop) against HO-GraphIDS (2 and 3 hops).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("--datasets", default=",".join(DATASETS), help="comma list; names or unsw-v2, unsw-v3, cse-v2, cse-v3")
    ap.add_argument("--hops", default="1,2,3", help="hop counts")
    ap.add_argument("--modes", default="edge,node", help="hop_mode for 2+ hops")
    ap.add_argument("--seeds", default="24,25,26", help="comma list of seeds")
    ap.add_argument("--max-epochs", type=int, help="cap num_epochs (the dataset's tuned value otherwise)")
    ap.add_argument("--patience", type=int, help="early stopping patience (tuned value otherwise)")
    ap.add_argument("--out", type=Path, default=default_out_dir(), help="where results are written")
    ap.add_argument("--data-dir", default=default_data_dir(), help="datasets directory (GRAPHIDS_DATA_DIR)")
    ap.add_argument("--python", default=sys.executable, help="interpreter that runs main.py")
    ap.add_argument("--workers", type=int, default=0, help="DataLoader workers (0 avoids WinError 1455)")
    ap.add_argument("--min-free-ram-gb", type=float, default=5.0, help="wait before each run until this much RAM is free")
    ap.add_argument("--min-free-vram-mb", type=float, default=2500, help="wait before each run until this much VRAM is free")
    ap.add_argument("--attempts", type=int, default=2, help="tries per run when it fails with an out-of-memory error")
    ap.add_argument("--no-attacks", action="store_true", help="skip the per-attack evaluation")
    ap.add_argument("--retry-failed", action="store_true", help="run again the runs that failed")
    ap.add_argument("--no-keep-awake", action="store_true", help="let Windows sleep")
    ap.add_argument("--dry-run", action="store_true", help="show the plan and exit; trains nothing")
    ap.add_argument("--smoke", action="store_true", help="quick check: 1 epoch, 1 seed, 1 and 2 hops, one dataset, separate output folder")
    a = ap.parse_args(argv)

    explicit = {x.split("=")[0] for x in (argv if argv is not None else sys.argv[1:]) if x.startswith("--")}
    if a.smoke:
        if "--datasets" not in explicit:
            a.datasets = DATASETS[0]
        a.seeds = a.seeds.split(",")[0]
        a.hops, a.modes, a.max_epochs = "1,2", "edge", 1
        a.out = a.out.with_name(a.out.name + "-smoke")
    a.dataset_list = [dataset_name(x) for x in a.datasets.split(",") if x.strip()]
    a.seed_list = [int(x) for x in a.seeds.split(",") if x.strip()]
    a.config_list = config_grid(
        [int(x) for x in a.hops.split(",") if x.strip()],
        [x.strip() for x in a.modes.split(",") if x.strip()],
    )
    return a


def fmt_time(seconds: float) -> str:
    h, m = divmod(int(seconds) // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def print_plan(a, tasks):
    print(f"Output folder : {a.out}")
    print(f"Data folder   : {a.data_dir}")
    print(f"Datasets      : {', '.join(a.dataset_list)}")
    print(f"Configurations: {', '.join(c['id'] for c in a.config_list)}")
    print(f"Seeds         : {', '.join(map(str, a.seed_list))}")
    print(f"Epoch cap     : {a.max_epochs or 'dataset default (100)'}\n")
    counts = collections.Counter()
    seconds = 0.0
    for t in tasks:
        s = state_of(a.out, t)
        counts[s] += 1
        if s == "pending" or (s == "failed" and a.retry_failed):
            per = SEC_PER_EPOCH["UNSW" if "UNSW" in t["dataset"] else "CSE"]
            seconds += per * (a.max_epochs or TYPICAL_EPOCHS)
    for d in a.dataset_list:
        row = [state_of(a.out, t)[0].upper() for t in tasks if t["dataset"] == d]
        print(f"  {d:<24} {len(row):>3} runs   done {row.count('D')}  failed {row.count('F')}  pending {row.count('P')}")
    print(f"\n{len(tasks)} runs: {counts['done']} done, {counts['failed']} failed, {counts['pending']} pending")
    print(f"Very rough time for the pending runs: {fmt_time(seconds)} (assumes ~{TYPICAL_EPOCHS} epochs each)")


def preflight(a) -> list[str]:
    """Everything that would make a run fail hours in, checked up front."""
    problems = []
    if not a.data_dir:
        problems.append("No data folder. Set GRAPHIDS_DATA_DIR (it is read from .env.local too) or pass --data-dir.")
        return problems
    if not (GRAPHIDS_ROOT / "main.py").exists():
        problems.append(f"main.py not found in {GRAPHIDS_ROOT}")
    if free_vram_mb() is None:
        problems.append("No NVIDIA GPU found (nvidia-smi failed). Training on the CPU would take weeks.")
    try:
        a.out.mkdir(parents=True, exist_ok=True)
        free_disk = shutil.disk_usage(a.out).free / 2**30
        if free_disk < 5:
            problems.append(f"Only {free_disk:.1f} GB of disk space free where results are written ({a.out}); need at least 5 GB.")
    except OSError as e:
        problems.append(f"Cannot write to {a.out}: {e}")
    for d in a.dataset_list:
        if not (GRAPHIDS_ROOT / "configs" / f"{d}.yaml").exists():
            problems.append(f"{d}: no tuned config in backend/graphids/configs/")
        csv = Path(a.data_dir) / d / f"{d}.csv"
        if not a.no_attacks and not csv.exists():  # only the per-attack evaluation reads it
            problems.append(f"{d}: CSV not found at {csv}")
        # main.py would silently build a missing cache from the whole CSV with the
        # FIRST seed, and reuse it for the others. The 20% CSE caches cannot be rebuilt
        # in 16 GB of RAM, so insist they exist.
        import yaml

        cfg = yaml.safe_load((GRAPHIDS_ROOT / "configs" / f"{d}.yaml").read_text(encoding="utf-8")) or {}
        frac = (cfg.get("fraction") or {}).get("value") if isinstance(cfg.get("fraction"), dict) else cfg.get("fraction")
        name = d + (f"_{str(frac).replace('.', '_')}" if frac is not None else "")
        cache = Path(a.data_dir) / "pyg_graph_data" / name
        missing = [f for f in ("train.pt", "val.pt", "test.pt", "scaler.pkl") if not (cache / f).exists()]
        if missing:
            problems.append(f"{d}: prepared data cache is missing {', '.join(missing)} in {cache}. Train it once from the app first.")
    return problems


def main(argv=None) -> int:
    a = parse_args(argv)
    tasks = build_plan(a.dataset_list, a.config_list, a.seed_list)

    if a.dry_run:
        print_plan(a, tasks)
        return 0

    problems = preflight(a)
    if problems:
        print("Cannot start:\n  - " + "\n  - ".join(problems))
        return 2

    a.out.mkdir(parents=True, exist_ok=True)
    old = read_json(a.out / "status.json") or {}
    if old.get("state") == "running" and old.get("pid") != os.getpid() and pid_alive(old.get("pid")):
        print(f"A benchmark is already running (pid {old['pid']}). Stop it first.")
        return 2

    plan = {
        "datasets": a.dataset_list,
        "configs": a.config_list,
        "seeds": a.seed_list,
        "total": len(tasks),
        "maxEpochs": a.max_epochs,
    }
    status = Status(a.out / "status.json", plan, {k: str(v) for k, v in vars(a).items() if k in ("datasets", "hops", "modes", "seeds", "max_epochs", "patience", "workers", "smoke")})
    status.save()
    runner = Runner(a.out, a.data_dir, a.python, a.workers, not a.no_attacks)
    if not a.no_keep_awake:
        keep_awake(True)

    started = time.monotonic()
    print(f"{len(tasks)} runs planned -> {a.out}\nPress Ctrl+C to stop; run the same command again to continue.\n")
    try:
        for i, task in enumerate(tasks, 1):
            s = state_of(a.out, task)
            tag = f"[{i:>3}/{len(tasks)}] {task['dataset']} {task['config']['id']} seed {task['seed']}"
            if s == "done" or (s == "failed" and not a.retry_failed):
                status.save(skipped=status.data["skipped"] + 1)
                print(f"{tag}: skipped ({s})")
                continue
            status.save(current={"dataset": task["dataset"], "config": task["config"]["id"], "seed": task["seed"], "index": i, "startedAt": now_iso(), "epoch": 0, "maxEpochs": a.max_epochs, "phase": "preparing"})
            print(f"{tag}: started {dt.datetime.now():%H:%M}", flush=True)
            for attempt in range(1, max(1, a.attempts) + 1):
                if wait_for_resources(a.min_free_ram_gb, a.min_free_vram_mb, say=print):
                    status.save(current={**status.data["current"], "phase": "preparing"})
                m = runner.execute(task, a, status)
                if m["status"] == "completed" or m.get("failureKind") not in ("gpu-oom", "ram-oom") or attempt >= a.attempts:
                    break
                print(f"{tag}: {m['failureKind']}; trying again in 60 s (attempt {attempt + 1}/{a.attempts})", flush=True)
                time.sleep(60)
            if m["status"] == "completed":
                status.save(done=status.data["done"] + 1, current=None)
                note = f" (attacks: {m['attacksError']})" if m.get("attacksError") else ""
                print(f"{tag}: PR-AUC {m['test']['prAuc']:.4f}  F1 {m['test']['f1']:.4f}  {m['epochs']} epochs  {fmt_time(m['wallSeconds'])}{note}")
            else:
                status.save(failed=status.data["failed"] + 1, current=None)
                print(f"{tag}: FAILED [{m['failureKind']}] {m['error']}")
            aggregate.write_outputs(a.out)
    except KeyboardInterrupt:
        status.save(state="stopped", current=None)
        aggregate.write_outputs(a.out)
        print("\nStopped. The run in progress was discarded; run the same command to continue.")
        return 130
    finally:
        keep_awake(False)

    status.save(state="finished", current=None)
    s = aggregate.write_outputs(a.out)
    print(f"\nFinished in {fmt_time(time.monotonic() - started)}: {s['counts']['completed']} completed, {s['counts']['failed']} failed.")
    print(f"Open the Results page in the app, or read {a.out / 'RESULTS.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
