# Actual local subprocess workflow and evidence verification

Executed December 27, 2026 UTC. This is a new actual local deterministic workflow, not an AI-agent benchmark, retrospective reconstruction, or proof of log authenticity. The payload is a harmless benchmark of four deliberately chosen integers. The workflow plan declares two distinct roles, cross-role dependency, 2 attempts for preparation, 1 for review, 15-second attempt budgets, 30-second run budget and zero paid cost. The actual workers are separate Python subprocesses. A first prepare process fails because its input does not exist, then the host creates the input, launches a retry, hashes the actual stdout and hands off its content address. The reviewer independently verifies the predecessor hash, the item count and sum, and returns its own output evidence. Each event timestamp uses the host monotonic clock, not fabricated ordinal timestamps.

## Results (real execution)

| Scenario | CLI exit | Completed required steps | Observed result |
|---|---:|---:|---|
| Actual execution | 0 | 2/2 | 3 attempts; 1 controlled failure recovered; 1 handoff; 179 ms logged span; all 3 evidence checks valid; 0 blockers |
| Remove handoff from copied log | 1 | 1/2 | HANDOFF_MISSING, UNVERIFIED_SUCCESS, STEP_INCOMPLETE |
| Reduce recorded budget to zero (copied plan) | 1 | 2/2 | RUN_TIME_LIMIT |
| Actually alter reviewed artifact bytes | 1 | 1/2 | EVIDENCE_INVALID, UNVERIFIED_SUCCESS, STEP_INCOMPLETE; 2 of 3 content checks valid |

Original observed event offsets (ms): 0, 44, 44, 102, 102, 102, 179. The first provided role has two distinct process IDs and reviewer has a third observed PID. PIDs are merely local observations, not authentication. First and second rows use real run execution including one controlled retry, while negative checks deliberately mutate copies or one actual file and restore it afterward. The reviewer independently asserted sum = 81 and count = 4. Program verifies hashes and handoff binding, not file semantics; that assertion resides in benchmark harness. Original accepted prepare blob `d78ad634a7ee5e510d3c45cb6d2f559d4350c5d930aa1538a1d26326d665127e`, accepted review blob `568e4b493746e2886b8b2d46901436524eb087a79e6517f3a71ddc9320872abf`.

## Reproduce

Run with Python 3.10+ at a fresh checkout containing this report and new evidence-verification feature:

```sh
python validation/run_local_workflow.py /tmp/taskcheck-workflow-fresh
python -m unittest discover -s tests -v
```

Choose a fresh, nonexistent output directory. Observed times and process IDs vary with machine load. Run outputs remain local and include a JSON bundle, copied controls and content-addressed blobs. The four exit checks are asserted in the harness. No paid GPU/API, network, files outside the specified scratch output, real customer data or private agent logs. The workload is manually constructed and narrowly scoped; the existing external SWE-agent audit remains separate. No confidence in semantic correctness or tamper-proof acquisition is implied.
