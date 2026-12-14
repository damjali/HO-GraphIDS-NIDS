# Benchmark: does more hops help?

Trains GraphIDS (1 hop) and HO-GraphIDS (2 and 3 hops, in both multi-hop modes) on all four
datasets, several times each, and records everything needed to answer: **which hop count is
best per dataset, and is the difference real or noise?**

The **Results** page of the web app reads what this script writes.

## What is run

| Config id | Model | `num_hops` | `hop_mode` |
|---|---|---|---|
| `h1` | GraphIDS (original) | 1 | - (irrelevant: no extra layers) |
| `h2-edge` | HO-GraphIDS | 2 | edge |
| `h2-node` | HO-GraphIDS | 2 | node |
| `h3-edge` | HO-GraphIDS | 3 | edge |
| `h3-node` | HO-GraphIDS | 3 | node |

With one hop, edge and node mode are the same model, so it runs once (5 configs, not 6).

Datasets, in this order (small first, so useful results appear early):
`NF-UNSW-NB15-v2`, `NF-UNSW-NB15-v3`, `NF-CSE-CIC-IDS2018-v2`, `NF-CSE-CIC-IDS2018-v3`.

Default: **4 datasets x 5 configs x 3 seeds = 60 runs.** Order is dataset by dataset, and
within a dataset seed by seed (every config gets seed 24 before any gets seed 25), so if you
stop early you still have a fair comparison on whatever finished.

## Commands

Run from `ho-graphids/`. Nothing here starts training except the last two.

```powershell
$py = "backend\graphids\.venv\Scripts\python.exe"

# 1. Show the plan and check data/caches exist. Trains nothing.
& $py backend\benchmark\run_benchmark.py --dry-run

# 2. Unit tests of the tooling (no GPU, no dataset).
& $py -m pytest backend/benchmark/tests -q

# 3. Smoke test: UNSW v2, h1 and h2-edge, 1 seed, 1 epoch. A few minutes.
#    Writes to benchmark-smoke/, never into the real results.
& $py backend\benchmark\run_benchmark.py --smoke

# 4. The real thing (days). Safe to stop with Ctrl+C and start again.
& $py backend\benchmark\run_benchmark.py
```

Useful options:

| Option | Meaning |
|---|---|
| `--datasets unsw-v2 cse-v3` | only these (aliases: `unsw-v2 unsw-v3 cse-v2 cse-v3`) |
| `--hops 1 2` / `--modes edge` | restrict the grid |
| `--seeds 24 25 26` | seeds (default 24 25 26) |
| `--max-epochs 50` / `--patience 10` | cap training length (changes the config; recorded in results) |
| `--out DIR` | output folder (default `ho-graphids/benchmark`, or `GRAPHIDS_BENCHMARK_DIR`) |
| `--data-dir DIR` | datasets folder (default `GRAPHIDS_DATA_DIR` from `.env.local`) |
| `--retry-failed` | re-run runs that failed before (they are skipped otherwise) |
| `--no-attacks` | skip the per-attack-type evaluation |
| `--no-keep-awake` | allow Windows to sleep during the run |
| `--workers N` | DataLoader workers (default 0, required on Windows) |

## Resume

Each finished run writes `metrics.json`. Starting the script again skips every run that has
one. A run that was interrupted mid-way has no `metrics.json`; it is restarted **from scratch**
(its stale checkpoint is deleted first, because `main.py` would otherwise resume from it and
the epoch count and timing would be wrong). Only one benchmark can run at a time; the web app
also refuses to start training or testing while one is running (GPU and RAM are shared).

## Fairness: what is the same and what differs

- **Same data split for every run of a dataset.** The train/validation/test split is cached by
  the first run (`pyg_graph_data/<dataset>/`, seed 24) and re-used. Seeds 25 and 26 therefore
  vary only the *training randomness* (weight initialisation, batch order, dropout), not the
  test set. This is deliberate: different test sets would add noise that has nothing to do with
  hops.
- **Same hyperparameters** (the defaults from `config.yaml` of the repo) except `num_hops`,
  `hop_mode`, `seed` and, if you pass them, `--max-epochs` / `--patience`.
- **Labels are used only for training, validation and scoring** the final numbers. Per-attack
  detection reads the labels *after* the model has produced its scores.

## What is measured (per run)

| Field | Meaning |
|---|---|
| PR-AUC (test) | **Primary metric.** Area under the precision-recall curve; right choice when attacks are rare. |
| Macro F1 (test) | Secondary. Threshold-dependent (threshold picked on validation data). |
| Epochs, best epoch, early stopped | Training length; best epoch = highest validation PR-AUC. |
| Train time, s/epoch | Wall clock of the training phase. |
| Peak GPU (MB) | `torch.cuda.max_memory_allocated`, printed by `main.py`. |
| Peak RAM (MB) | Peak resident memory of the training process tree, sampled every second. |
| Per-attack detection | For each attack type, share of its test flows flagged. For `Benign` this is the **false-alarm rate**. |
| Failure kind | `gpu-oom`, `ram-oom` or `other`, with the error text. |

## How "best" and "clearly better" are decided

- **Best** = highest *mean* test PR-AUC over seeds (ties go to fewer hops).
- A difference vs 1 hop (or vs the runner-up) is called **clearly better/worse** only if the
  two groups' **ranges (min to max over seeds) do not overlap**. Otherwise it is
  **within noise**. With fewer than 2 seeds on either side it is **insufficient**.
- A Welch t-test p-value is shown as a hint only. With 3 seeds per side it has very little
  power; do not treat p < 0.05 as proof.
- Seeds vary training randomness only (see above), so the ranges **under-estimate** the true
  uncertainty from the choice of data split. Keep that in mind when writing conclusions.

## Output files (`ho-graphids/benchmark/`)

```
status.json            live progress (state, current run, epoch, counts); read by the web app
summary.json           everything the Results page shows
RESULTS.md             readable tables for the write-up
results.csv            one row per run, for a spreadsheet
runs/<dataset>/<config>/seed-<n>/
    metrics.json       the numbers of that run
    config.yaml        the exact configuration used
    log.txt            raw training output
    model.ckpt         the trained model (large; git-ignored)
```

`summary.json`, `RESULTS.md` and `results.csv` are rewritten after every run.

## Limitations to state in the report

- **3 seeds is few.** Ranges and p-values are weak evidence; more seeds tighten them.
- **One fixed split per dataset** (see Fairness).
- **UNSW-NB15 contains duplicate rows**; some may land in both train and test and inflate scores
  for every config alike. It affects the absolute numbers more than the comparison.
- **Time-ordered traffic**: scores depend on how the split was cut; they are not a deployment
  forecast.
- **Early stopping** means configs train for different numbers of epochs; compare train time
  together with epochs.
- **Hardware**: times are for this machine (12 GB GPU, 16 GB RAM). 3 hops on the CSE datasets
  may run out of RAM before GPU memory; such runs are recorded as failed with `ram-oom`, not
  silently dropped, and appear in the Results page.

## Expected cost

Measured earlier: UNSW about 30 s/epoch, CSE about 110 s/epoch (about 3 h for 100 epochs).
The full 60 runs are roughly 3 to 4.5 days. To shorten: `--seeds 24` on CSE, or
`--max-epochs 50`. The run can be spread over several sittings.

## Glossary

- **Hop**: how far a message travels in the graph. 1 hop sees only the flow's own endpoints;
  more hops also see neighbours of neighbours.
- **Edge / node mode**: whether the extra hops are aggregated over edges (flows) or nodes (hosts).
- **Seed**: the starting number of the random generator. Same seed, same randomness.
- **PR-AUC**: ranking quality of the anomaly scores for the attack class, 1.0 is perfect.
- **Macro F1**: F1 averaged over benign and attack classes, equal weight.

## Out-of-memory and crash protection

Measured on CSE v3 (the largest case), 3 hops, with the real sampler and encoder: about
**4 to 5 GB of RAM and under 1 GB of the 12 GB VRAM**. Each batch pulls in about half of the
training graph (the sampling fanout is effectively "all neighbours"), whatever the hop count.
So an out-of-memory crash comes from a crowded machine, not from the model.

Why the GPU cannot take over more: neighbour sampling in PyTorch Geometric runs on the CPU.
Moving it to the GPU would change the algorithm and the results, so it is not done.

What the script does instead:

- `main.py` no longer pins host memory when there are no worker processes (a wasted copy and
  about 0.6 GB of RAM; results unchanged).
- **Before every run** it waits until `--min-free-ram-gb` (default 5) and `--min-free-vram-mb`
  (default 2500) are free, and says so. Close the browser or games and it carries on. After 30
  minutes it starts anyway.
- A run that fails with a GPU or RAM out-of-memory error is **retried once** after 60 s
  (`--attempts`, default 2). Other errors are not retried (they would fail again).
- **Preflight** refuses to start without an NVIDIA GPU, with under 5 GB of free disk, or with
  a missing data cache.
- Windows is kept awake; Ctrl+C or a reboot loses at most the run in progress.

Tips: close Chrome, Discord and the dev server (`npm run dev`) during the run; leave the laptop
plugged in and on a hard surface for the days it takes.

## Using the benchmark models on the Test page

The benchmark keeps its models in `benchmark/runs/`; the app's Train/Test pages only look in
`runs/`. To test exactly the models the benchmark measured:

```powershell
backend\graphids\.venv\Scripts\python.exe backend\benchmark\export_to_runs.py
```

It copies, for every completed run, the **same** `model.ckpt` (same weights and threshold),
`config.yaml` and `log.txt` into `runs/train-<start time>-<hash>/`, adds the dataset's
`scaler.pkl` and a `meta.json` (which records `benchmark: {config, seed}`). Run it again after
more benchmark runs: already exported runs are skipped. `--dry-run` lists what it would copy.
Checked: scoring the exported UNSW v2 / 2 hops node / seed 24 model on the Test page at 100%
gives 227,600 benign and 11,428 malicious, identical to the benchmark's own test result.

The Test page's model list shows the seed, so the three seeds of a configuration can be told apart.

## Real FortiGate traffic with injected attacks (semi-synthetic evaluation)

```powershell
& $py backend\benchmark\prepare_fortigate.py --csv C:\path\fortigate_graphids.csv   # clean + inject + cache
& $py backend\benchmark\run_benchmark.py --datasets fortigate                       # 15 runs
& $py backend\benchmark\export_to_runs.py                                           # use the models on the Test page
```

`prepare_fortigate.py` cleans the session-table export (keeps sessions that started in the
capture window, drops empty sessions, duplicates and the source port, log-transforms bytes,
packets and duration), keeps FortiGate's "Suspicious" flows as `Unverified-Suspicious` with
`Label=0`, and injects five labelled attack types (PortScan, BruteForce, DDoS, Exfiltration,
Beaconing). Realism safeguards, each covered by a test:

- attackers and victims are hosts that already exist in the data;
- application columns are copied from real benign flows to the same port;
- durations are taken from real flows of the same kind (FortiGate reports whole seconds and
  counts sessions until they time out; invented millisecond durations gave attacks away);
- everything is inside the capture window;
- a fixed seed reproduces the dataset byte for byte, in any Python process.

The report of what was removed and injected is written to `benchmark/FORTIGATE_DATA_REPORT.md`.
