# FortiGate data: cleaning and attack injection

Input: 57,079 rows. After cleaning: 49,254 rows of real traffic.

| Step | Removed | Rows left | Why |
|---|---|---|---|
| sessions started before the capture window | 5,776 | 51,303 | session-table snapshot: these carry days to months of accumulated bytes and time |
| sessions with no packets either way | 2,049 | 49,254 | connections that never exchanged data |
| exact duplicate rows | 0 | 49,254 | repeated records |
| source port column | (column) | | random ephemeral number, no information |
| log(1+x) of IN_BYTES, OUT_BYTES, IN_PKTS, OUT_PKTS, FLOW_DURATION_MILLISECONDS, IN_BYTES_PER_PKT, OUT_BYTES_PER_PKT | - | | outliers squashed everything else to ~0 after 0-1 scaling |

FortiGate's "Suspicious" flows (1,040 after cleaning) are kept as `Label=0`, `Attack=Unverified-Suspicious`: not counted as attacks; if flagged they count as false alarms; their flag rate is reported separately. Because training uses `Label=0` flows, the ones that fall in the training split are learned as normal traffic (about 2% of it); if some were real attacks, this makes them less likely to be flagged later.

Capture window: 2026-11-05 02:00:20.576000 to 2026-11-05 02:59:26.193000 UTC.

## Injected attacks

| Attack | Flows | Pattern |
|---|---|---|
| PortScan | 400 | one host to one server, hundreds of ports, 1-2 packets each |
| BruteForce | 300 | one host to port 22 or 3389, a login attempt every 1-3.5 s |
| DDoS | 500 | 80 existing hosts flood one server's port 80 within 3 minutes |
| Exfiltration | 60 | an internal host uploads 20-200 MB per flow to a new external IP, every 30-60 s |
| Beaconing | 178 | 3 internal hosts contact one new external IP every 60 s (5% jitter) |

Total: 1,438 attack flows in 50,692 (2.84%).

Attackers and victims are hosts that already exist in the data (except the new exfiltration and
C2 servers); application columns are copied from real benign flows to the same port; sizes and
timings are random within realistic ranges. Limitations: injected attacks are cleaner than
real ones; the background is one hour of traffic.

Files: C:\graphids-data\FORTIGATE-CLEAN-v3\FORTIGATE-CLEAN-v3.csv, C:\graphids-data\FORTIGATE-INJECTED-v3\FORTIGATE-INJECTED-v3.csv
