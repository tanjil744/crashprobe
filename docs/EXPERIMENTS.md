# Experiment methodology

**Author:** Md Tanjil Rahman · CSE 323

## Fixed matrix

| Family | Vary | Hold fixed |
|---|---|---|
| Demand (3 conditions) | 6, 24, 48 jobs | 2 slots, no injected failures, recovery policy, event monitor |
| Concurrency (4 conditions) | 1, 2, 4, 8 slots | 24 jobs, no injected failures, recovery policy, event monitor |
| Failure count (8 conditions) | 0, 1, 2, 3 requested victims; both policies | 12 jobs, 2 slots, acquisition checkpoint, event monitor |
| Crash checkpoint (2 conditions) | After acquisition / before release | 12 jobs, 2 slots, 2 victims, recovery policy, event monitor |
| Exit monitoring (4 conditions) | Blocking event notification; polling at 10, 50, 100 ms | 12 jobs, 2 slots, 2 victims, acquisition checkpoint, recovery policy |

Each worker generates a 32 KiB file with deterministic content, writes it, calls `fsync`, reads it back, and verifies its bytes. There is no external dataset. Task size is fixed in this version. The suite varies the number of jobs and simultaneous owners, not the Linux kernel's scheduler policy.

The default ten repetitions create 210 native runs. Repetition blocks are interleaved across conditions, and every other block reverses condition order. This reduces one source of order bias without removing cache, storage, thermal, or scheduling effects. Experiments are sequential so two test configurations do not intentionally compete with each other.

## Expected outcomes

Healthy configurations should pass under either policy. Recovery-policy runs should return all processing permits and finish all workers that were not deliberately terminated. A naive-policy run with injected victims should lose permits. Its failure is an expected baseline finding if capacity accounting remains valid and there is no timeout, internal error, or unexpected worker error.

When a naive policy has two slots and three requested victims, only two victims may ever receive slots. After both slots are lost, later jobs cannot start. Reports preserve both requested and actual injection counts. No third termination is invented to match the request.

Resource exhaustion is established from zero available permits and zero active owners while unfinished jobs remain. A run exceeding its safety deadline is a separate unexpected outcome and is not accepted as evidence that resource exhaustion occurred.

## Measurements

- **Wall time:** native-engine start through final accounting, including process startup, synchronization, I/O, and tracing.
- **Supervisor CPU time:** CPU consumed by the supervisor process and its monitoring thread; excludes child-worker CPU.
- **Recovery delay:** time between issuing an injected termination and reclaiming its permit. Relevant to recovery-policy cases with injected failures.
- **Exit-monitor calls:** calls to `waitid`, not a count of all OS system calls.
- **Lost / reclaimed permits:** allocation outcomes recorded by the broker.
- **Healthy throughput:** successful jobs divided by total native wall time. Compare it only across healthy workloads. Early exit or cancellation is not an optimization.

For each fixed condition, save the median and observed minimum/maximum. Error bars are observed ranges, not confidence intervals. Do not infer statistical significance or general production performance from a small local experiment.

## Reproduction

```sh
make test
python3 tools/lab.py suite --repeats 10
```

Record the generated `analysis.json`, `results.csv`, `summary.csv`, figure files, trace report, source revision, and platform. The source metadata records whether the working tree was modified. Run with the dashboard idle or closed for lower observer overhead. A dashboard-launched suite remains useful for demonstration, but page refreshes and report generation consume additional resources on the same machine.

If Matplotlib is installed, the exporter saves both PNG and SVG charts. If absent, the dashboard still provides interactive charts and raw data exports. No measurement or result is fabricated to fill a missing run.
