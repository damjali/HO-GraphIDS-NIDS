"""Clean a FortiGate session export and inject labelled attacks (semi-synthetic evaluation).

    python prepare_fortigate.py --csv C:\\path\\fortigate_graphids.csv [--seed 7]

Writes, under the data folder (GRAPHIDS_DATA_DIR):
    FORTIGATE-CLEAN-v3/FORTIGATE-CLEAN-v3.csv        the real traffic, cleaned
    FORTIGATE-INJECTED-v3/FORTIGATE-INJECTED-v3.csv  the same plus labelled attacks
and a report (what was removed, what was injected) to benchmark/FORTIGATE_DATA_REPORT.md.

Cleaning (all decisions are counted in the report):
 1. keep only sessions that started inside the capture window (the export is a snapshot of
    the session table; older sessions carry weeks of accumulated counters)
 2. log(1 + x) of bytes, packets, duration and bytes/packet, so a handful of huge values no
    longer squash every other flow to 0 after the model's 0-1 scaling
 3. drop sessions with no packets in either direction
 4. drop the source port (a random ephemeral number)
 5. drop exact duplicates
 6. FortiGate's "Suspicious" flows are unverified: kept with Label=0 and
    Attack="Unverified-Suspicious", so they are not counted as attacks (if the model flags
    them they count as false alarms) and their flag rate is reported on its own.

Injected attacks reuse hosts that exist in the data, sit inside the same time window, copy
the application columns from real benign flows of the same port, and draw sizes and timings
at random from realistic ranges. Fixed seed, so the dataset can be recreated exactly.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_common import GRAPHIDS_ROOT, default_data_dir, default_out_dir  # noqa: E402

CLEAN, INJECTED = "FORTIGATE-CLEAN-v3", "FORTIGATE-INJECTED-v3"
LOG_COLS = [
    "IN_BYTES", "OUT_BYTES", "IN_PKTS", "OUT_PKTS",
    "FLOW_DURATION_MILLISECONDS", "IN_BYTES_PER_PKT", "OUT_BYTES_PER_PKT",
]  # fmt: skip
START, END, DUR = "FLOW_START_MILLISECONDS", "FLOW_END_MILLISECONDS", "FLOW_DURATION_MILLISECONDS"


# ---------- cleaning ----------
def clean(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df, steps = raw.copy(), []

    def step(name, keep, why):
        nonlocal df
        before = len(df)
        df = df[keep].copy()
        steps.append({"step": name, "removed": before - len(df), "left": len(df), "why": why})

    window_start = int(df[END].min())
    step(
        "sessions started before the capture window",
        df[START] >= window_start,
        "session-table snapshot: these carry days to months of accumulated bytes and time",
    )
    step(
        "sessions with no packets either way",
        (df["IN_PKTS"] > 0) | (df["OUT_PKTS"] > 0),
        "connections that never exchanged data",
    )
    step("exact duplicate rows", ~df.duplicated(), "repeated records")
    if "L4_SRC_PORT" in df:
        df = df.drop(columns=["L4_SRC_PORT"])
    sus = df["Label"] == 1
    df.loc[sus, "Attack"] = "Unverified-Suspicious"
    df.loc[sus, "Label"] = 0
    info = {
        "rows_in": len(raw),
        "rows_out": len(df),
        "window": [window_start, int(df[END].max())],
        "steps": steps,
        "unverified_suspicious": int(sus.sum()),
    }
    return df.reset_index(drop=True), info


# ---------- attacks ----------
class Injector:
    def __init__(self, df: pd.DataFrame, seed: int):
        self.df, self.rng = df, np.random.default_rng(seed)
        self.t0, self.t1 = int(df[END].min()), int(df[END].max())
        self.app_cols = [c for c in df.columns if c.startswith("APP_")]
        self.benign = df[df["Label"] == 0]
        dst_deg = df["IPV4_DST_ADDR"].value_counts()
        src_deg = df["IPV4_SRC_ADDR"].value_counts()
        private = lambda s: [ip for ip in s if ipaddress.ip_address(ip).is_private]  # noqa: E731
        self.servers = list(dst_deg[dst_deg >= 20].index)
        # occasional hosts make the least conspicuous attackers; any host if there are none
        self.clients = list(src_deg[(src_deg >= 2) & (src_deg <= 30)].index) or list(src_deg.index)
        self.servers = self.servers or list(dst_deg.index[:5])
        self.internal = private(src_deg.index) or self.clients
        self.used: set[str] = set()
        self.existing = set(df["IPV4_SRC_ADDR"]) | set(df["IPV4_DST_ADDR"])

    def pick(self, pool, n=1):
        pool = [p for p in pool if p not in self.used] or list(pool)
        out = list(self.rng.choice(pool, size=min(n, len(pool)), replace=False))  # small data: fewer
        self.used.update(out)
        return out

    def new_ip(self):
        while True:
            ip = f"{self.rng.integers(45, 223)}.{self.rng.integers(0, 256)}.{self.rng.integers(0, 256)}.{self.rng.integers(1, 255)}"
            if ip not in self.existing and not ipaddress.ip_address(ip).is_private:
                self.existing.add(ip)
                return ip

    def app_like(self, port: int, proto: int) -> dict:
        """Application columns copied from a real benign flow to the same port, so they
        give nothing away."""
        same = self.benign[(self.benign["L4_DST_PORT"] == port) & (self.benign["PROTOCOL"] == proto)]
        if same.empty:
            same = self.benign[self.benign[self.app_cols].drop(columns="APP_RISK", errors="ignore").sum(axis=1) == 0]
        return same.iloc[int(self.rng.integers(len(same)))][self.app_cols].to_dict()

    def real_duration(self, port, proto, in_p, in_b):
        """A duration taken from a real benign flow of the same kind. FortiGate counts a
        session until it times out, in whole seconds, so invented durations (e.g. 300 ms)
        would give an injected flow away on their own."""
        b = self.benign
        if in_b > 1e6:
            pool = b[b["IN_BYTES"] > 1e6]
        else:
            pool = b[(b["L4_DST_PORT"] == port) & (b["PROTOCOL"] == proto)]
            if in_p <= 3:
                tiny = (pool if len(pool) >= 20 else b)
                pool = tiny[tiny["IN_PKTS"] <= 3]
            if len(pool) < 20:
                pool = b[(b["PROTOCOL"] == proto) & (b["IN_PKTS"].between(max(1, in_p / 2), in_p * 2 + 1))]
        if len(pool) < 20:
            pool = b
        return int(pool[DUR].iloc[int(self.rng.integers(len(pool)))])

    def flow(self, src, dst, port, start, dur, in_b, out_b, in_p, out_p, attack, proto=6):
        dur = self.real_duration(port, proto, in_p, in_b)  # the argument is only a hint
        start = int(max(self.t0, min(start, self.t1 - dur)))
        row = {
            "IPV4_SRC_ADDR": src, "IPV4_DST_ADDR": dst, START: start, END: start + int(dur),
            "L4_DST_PORT": float(port), "PROTOCOL": proto,
            "IN_BYTES": float(in_b), "OUT_BYTES": float(out_b), "IN_PKTS": float(in_p), "OUT_PKTS": float(out_p),
            DUR: int(dur),
            "IN_BYTES_PER_PKT": in_b / in_p if in_p else 0.0, "OUT_BYTES_PER_PKT": out_b / out_p if out_p else 0.0,
            "Label": 1, "Attack": attack,
        }  # fmt: skip
        row.update(self.app_like(port, proto))
        return row

    def when(self, span_ms):
        """A random start for an episode of `span_ms` inside the window."""
        return int(self.rng.integers(self.t0, max(self.t0 + 1, self.t1 - span_ms)))

    def port_scan(self, n=400):
        r, (src,), (dst,) = self.rng, self.pick(self.clients), self.pick(self.servers)
        ports = r.choice(np.arange(1, 65536), size=n, replace=False)
        t, rows = self.when(150_000), []
        for p in np.sort(ports) if r.random() < 0.5 else ports:
            t += int(r.integers(50, 600))
            rows.append(self.flow(src, dst, p, t, r.integers(0, 6), r.integers(40, 89), r.choice([0, 40, 54]), r.integers(1, 3), r.integers(0, 2), "PortScan"))
        return rows

    def brute_force(self, n=300):
        r, (src,), (dst,) = self.rng, self.pick(self.clients), self.pick(self.servers)
        port = int(r.choice([22, 3389]))
        t, rows = self.when(n * 3000), []
        for _ in range(n):
            t += int(r.integers(1000, 3500))
            rows.append(self.flow(src, dst, port, t, r.integers(1500, 4500), r.integers(1600, 3200), r.integers(2200, 4200), r.integers(10, 21), r.integers(10, 23), "BruteForce"))
        return rows

    def ddos(self, n=500, sources=80):
        r, (dst,) = self.rng, self.pick(self.servers)
        srcs = self.pick(sorted(self.existing - set(self.servers)), sources)  # sorted: set order changes per process
        t, rows = self.when(180_000), []
        for _ in range(n):
            ip = srcs[int(r.integers(len(srcs)))]
            pk = int(r.integers(2, 60))
            rows.append(self.flow(ip, dst, 80, t + int(r.integers(0, 180_000)), r.integers(0, 2000), pk * r.integers(60, 400), r.integers(0, 300), pk, r.integers(0, 3), "DDoS"))
        return rows

    def exfiltration(self, n=60):
        r, (src,), dst = self.rng, self.pick(self.internal), self.new_ip()
        t, rows = self.when(n * 50_000), []
        for _ in range(n):
            b = int(r.integers(20, 200)) * 1_000_000
            t += int(r.integers(30_000, 60_000))
            rows.append(self.flow(src, dst, 443, t, r.integers(30_000, 300_000), b, b // 60, b // 1400, b // 1400 // 2, "Exfiltration"))
        return rows

    def beaconing(self, hosts=3, every_ms=60_000):
        r, c2, rows = self.rng, self.new_ip(), []
        for src in self.pick(self.internal, hosts):
            t = self.t0 + int(r.integers(0, every_ms))
            while t < self.t1 - 1000:
                rows.append(self.flow(src, c2, 443, t, r.integers(100, 500), r.integers(300, 600), r.integers(200, 500), r.integers(5, 9), r.integers(4, 8), "Beaconing"))
                t += every_ms + int(r.normal(0, every_ms * 0.05))
        return rows

    def all(self) -> pd.DataFrame:
        rows = self.port_scan() + self.brute_force() + self.ddos() + self.exfiltration() + self.beaconing()
        return pd.DataFrame(rows)


def log_transform(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in LOG_COLS:
        if c in df:
            df[c] = np.log1p(df[c].clip(lower=0))
    return df


def write_config(name: str):
    """Tuned settings of UNSW v3, with a batch size that suits ~50k flows."""
    src = (GRAPHIDS_ROOT / "configs" / "NF-UNSW-NB15-v3.yaml").read_text(encoding="utf-8")
    out = []
    lines = src.splitlines()
    for i, line in enumerate(lines):
        prev = lines[i - 1].strip() if i else ""
        if prev == "dataset:" and line.strip().startswith("value:"):
            line = f"  value: {name}"
        elif prev == "batch_size:" and line.strip().startswith("value:"):
            line = "  value: 1024"
        out.append(line)
    (GRAPHIDS_ROOT / "configs" / f"{name}.yaml").write_text("\n".join(out) + "\n", encoding="utf-8")


def build_cache(name: str, data_dir: str, seed: int = 24):
    """The split the benchmark (and the Test page) will reuse, made once with seed 24."""
    sys.path.insert(0, str(GRAPHIDS_ROOT))
    from utils.dataloaders import NetFlowDataset

    NetFlowDataset(name, data_dir, force_reload=True, fraction=None, data_type="benign", seed=seed)


def report(info, clean_df, injected, out_csvs) -> str:
    vc = injected["Attack"].value_counts()
    lines = [
        "# FortiGate data: cleaning and attack injection",
        "",
        f"Input: {info['rows_in']:,} rows. After cleaning: {info['rows_out']:,} rows of real traffic.",
        "",
        "| Step | Removed | Rows left | Why |",
        "|---|---|---|---|",
        *[f"| {s['step']} | {s['removed']:,} | {s['left']:,} | {s['why']} |" for s in info["steps"]],
        "| source port column | (column) | | random ephemeral number, no information |",
        f"| log(1+x) of {', '.join(LOG_COLS)} | - | | outliers squashed everything else to ~0 after 0-1 scaling |",
        "",
        f"FortiGate's \"Suspicious\" flows ({info['unverified_suspicious']:,} after cleaning) are kept as "
        "`Label=0`, `Attack=Unverified-Suspicious`: not counted as attacks; if flagged they count as "
        "false alarms; their flag rate is reported separately. Because training uses `Label=0` flows, the ones that fall in the training split are learned as normal traffic (about 2% of it); if some were real attacks, this makes them less likely to be flagged later.",
        "",
        f"Capture window: {pd.to_datetime(info['window'][0], unit='ms')} to {pd.to_datetime(info['window'][1], unit='ms')} UTC.",
        "",
        "## Injected attacks",
        "",
        "| Attack | Flows | Pattern |",
        "|---|---|---|",
        f"| PortScan | {vc.get('PortScan', 0)} | one host to one server, hundreds of ports, 1-2 packets each |",
        f"| BruteForce | {vc.get('BruteForce', 0)} | one host to port 22 or 3389, a login attempt every 1-3.5 s |",
        f"| DDoS | {vc.get('DDoS', 0)} | 80 existing hosts flood one server's port 80 within 3 minutes |",
        f"| Exfiltration | {vc.get('Exfiltration', 0)} | an internal host uploads 20-200 MB per flow to a new external IP, every 30-60 s |",
        f"| Beaconing | {vc.get('Beaconing', 0)} | 3 internal hosts contact one new external IP every 60 s (5% jitter) |",
        "",
        f"Total: {int((injected['Label'] == 1).sum()):,} attack flows in {len(injected):,} "
        f"({(injected['Label'] == 1).mean():.2%}).",
        "",
        "Attackers and victims are hosts that already exist in the data (except the new exfiltration and",
        "C2 servers); application columns are copied from real benign flows to the same port; sizes and",
        "timings are random within realistic ranges. Limitations: injected attacks are cleaner than",
        "real ones; the background is one hour of traffic.",
        "",
        "Files: " + ", ".join(str(p) for p in out_csvs),
    ]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--csv", required=True, type=Path)
    ap.add_argument("--seed", type=int, default=7, help="injection seed")
    ap.add_argument("--data-dir", default=default_data_dir())
    ap.add_argument("--no-cache", action="store_true", help="do not build the training cache")
    a = ap.parse_args(argv)

    raw = pd.read_csv(a.csv)
    clean_df, info = clean(raw)
    attacks = Injector(clean_df, a.seed).all()
    injected = pd.concat([clean_df, attacks[clean_df.columns]], ignore_index=True)
    injected = injected.sort_values(START, kind="stable").reset_index(drop=True)

    outs = []
    for name, frame in ((CLEAN, clean_df), (INJECTED, injected)):
        p = Path(a.data_dir) / name / f"{name}.csv"
        p.parent.mkdir(parents=True, exist_ok=True)
        log_transform(frame).to_csv(p, index=False)
        outs.append(p)
    write_config(INJECTED)
    text = report(info, clean_df, injected, outs)
    (default_out_dir() / "FORTIGATE_DATA_REPORT.md").parent.mkdir(parents=True, exist_ok=True)
    (default_out_dir() / "FORTIGATE_DATA_REPORT.md").write_text(text, encoding="utf-8")
    (Path(a.data_dir) / INJECTED / "injection.json").write_text(
        json.dumps({"seed": a.seed, "source": str(a.csv), **{k: v for k, v in info.items()}}, indent=2), encoding="utf-8"
    )
    print(text)
    if not a.no_cache:
        build_cache(INJECTED, a.data_dir)
        print(f"Training cache built for {INJECTED}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
