# CrashProbe

**A crash-injection testbed for concurrent resource management.**

**[Download the captioned video demo](https://github.com/tanjil744/crashprobe/raw/refs/heads/main/docs/submission/CrashProbe_Presentation.mp4)** · 3 min 10 sec · 1080p MP4 · 17.4 MB

**Author:** Md Tanjil Rahman (`tanjil744`)
**Course:** CSE 323 — Operating Systems Design, North South University

CrashProbe asks a practical question: **when a worker disappears while holding a processing slot, can the surviving jobs continue, and are all slots eventually returned?**

It runs native Linux processes and POSIX threads, generates small files, deliberately terminates selected workers, and records what happens. No external dataset, machine-learning model, API key, cloud service, or additional hardware is required.

## Current version

CrashProbe includes a native C engine, a local interactive control panel, deterministic fault checkpoints, two resource-accounting policies, two process-exit monitors, integration tests, a bounded failure search, and a broader repeated experiment suite. The dashboard follows recorded native-engine events and preserves completed runs for inspection. It does not inspect or animate the OS scheduler itself.

The faulty policy demonstrates lost processing permits. The recovery policy keeps ownership records in a surviving supervisor and returns a worker's permit after confirming its termination. A deliberately failed baseline is an expected experimental result, not a successful recovery result.

## Run on Linux / Ubuntu

Requirements: a C11 compiler, Make, Python 3.10 or newer, and POSIX threads/semaphores. The engine, server, interactive charts, CSV, and JSON exports use only the standard library. Matplotlib is optional for exported PNG/SVG figures; it is already installed in the development Ubuntu environment.

```sh
make
make test
make demo
make serve
```

Open **http://localhost:18925** for the control panel. `Ctrl+C` stops the server and cancels its active experiment. The server binds only to loopback and runs one experiment plan at a time.

The generated `runs/demo-.../report.html` also works offline and contains the experiment results and trace.

On Windows, run these commands inside Ubuntu through WSL. For this checkout:

```sh
cd /mnt/c/Users/ASUS/Documents/Codex/2026-12-19/i-don-t/outputs/crashprobe
make serve
```

Keep that Ubuntu terminal open and visit **http://localhost:18925** in your Windows browser. To use another port: `python3 tools/server.py --port 18926`.

If exported figures are unavailable, install Matplotlib through your Linux package manager (`python3-matplotlib`) or into a virtual environment using `requirements-plots.txt`. The panel and data exports continue to work without it.

## Interactive control panel

- **Run an experiment:** start with a no-crash, one-crash, or two-crash example. Adjust jobs, slots, and crash count; checkpoint, monitoring, recovery policy, and deadline are under Advanced settings.
- **Compare recovery on / off:** execute the same configuration with both policies and inspect readable comparison cards and a plain-language outcome explanation.
- **Your results:** inspect the slot pool, correctness checks, and optional detailed event log. The browser refreshes about every 250 ms; short native executions can finish between refreshes. All recorded events remain inspectable. Progress and Stop controls are shared across all tabs.
- **Results & charts:** run a fixed 21-condition matrix with 1–20 repetitions per condition (10 by default). The individual configuration form does not change that matrix.
- **Downloads:** per-run CSV, summary CSV, JSON, offline reports, PNG/SVG figures when Matplotlib is available, and a complete evidence ZIP. The ZIP omits generated worker payload files.
- **History:** completed results remain available after a server restart. Interrupted tasks are labelled interrupted rather than resumed or treated as completed.
- **Stop experiment:** terminates only the native process group created for that experiment. Cancellation is labelled separately from a fault-injection result.

The server accepts validated parameters, not arbitrary commands or executables. Its mutation endpoints require a same-origin session token. It is a local teaching tool, not a server intended for deployment on a public network.

## Experiments

```sh
# Healthy run, intentionally faulty run, and two recovered runs
python3 tools/experiment.py demo

# Test 1 or 2 worker terminations at each supported checkpoint
python3 tools/experiment.py scan

# Repeated event-driven vs polling comparison; alternates execution order
python3 tools/experiment.py benchmark --repeats 7

# Five experiment families; 21 conditions x 10 repetitions = 210 native runs
python3 tools/lab.py suite --repeats 10
```

Every experiment creates a new directory containing `result.json`, `trace.jsonl`, captured output, and any generated worker files. The suite also creates `experiments.json` and `report.html`. Runs are excluded from version control.

The broader suite adds `analysis.html`, `analysis.json`, `results.csv`, `summary.csv`, and exported figures when available. It alternates condition order between repetition blocks and records the source revision, working-tree state, platform, and workload size. Charts show medians with observed min/max ranges; they are not confidence intervals. See [experiment methodology](docs/EXPERIMENTS.md) and the [demonstration guide](docs/DEMO_GUIDE.md).

The `scan` command searches a declared, small space: six jobs, two slots, one or two victims, and two checkpoints. It reports the smallest **tested victim count** that stops baseline progress. It does not find globally shortest traces or explore arbitrary instruction interleavings.

To run the engine directly:

```sh
mkdir -p runs/manual
./build/crashprobe --policy recover --monitor event \
  --jobs 6 --slots 2 --victims 2 --fault after-acquire \
  --output-dir runs/manual --report runs/manual/result.json
```

Engine exit status: `0` means all checks passed, `2` means a measured experiment failure, and `1` means a setup/internal error. The Python suites succeed only if their expected baseline failures and recovery passes occur.

## How it works

1. The supervisor creates its worker processes before starting its own monitoring thread.
2. Each worker creates a POSIX thread that waits on a process-shared semaphore.
3. The supervisor reserves a processing permit, records its owner, then signals that worker.
4. The worker reaches the acquisition checkpoint and waits for permission to proceed.
5. It generates a 32 KiB file, writes it, calls `fsync`, reads it back, and verifies every byte.
6. It reaches the release checkpoint, then exits successfully if allowed to continue.
7. A reaper thread observes process exits and notifies the supervisor through a pipe.
8. Successful jobs release their permit. The recovery policy also reclaims permits after abnormal termination. The intentionally naive policy forgets those abnormal-exit permits.

The supervisor is the sole writer of the ownership ledger. Worker termination cannot interrupt a ledger update inside the supervisor. This is the key design choice being evaluated.

```mermaid
flowchart LR
    S[Supervisor / ownership ledger] -->|sem_post: grant or continue| W[Worker process + thread]
    W -->|checkpoint through pipe| S
    W --> F[Generate, write, and verify file]
    R[Process-exit monitor thread] -->|exit event through pipe| S
    S -->|reclaim after confirmed exit| P[Processing-permit pool]
```

## Required course concepts

| Requirement | Concrete implementation |
|---|---|
| System calls | `fork`, `pipe`, `read`, `write`, `mmap`, `poll`, `kill`, `waitid`, `waitpid`, `open`, `fsync`, `lseek`, `close` |
| Threads | A monitoring pthread in the supervisor and a processing pthread inside each worker |
| Wait / signal | `sem_wait` blocks workers; `sem_post` grants work and advances checkpoints; the broker uses a semaphore for available permits |
| Optimization | Compare blocking process-exit notification with periodic nonblocking checks using identical workloads and fault checkpoints |

POSIX thread and semaphore functions are library APIs; the separate process, IPC, and file operations provide explicit system-call usage.

## What is checked

- No more processing permits are assigned simultaneously than the configured capacity.
- Final capacity accounting balances available, held, and deliberately leaked permits.
- All permits are restored after recovery.
- Every job that was not deliberately terminated completes before the deadline.
- A pool with zero available permits and zero active owners is detected as a resource stall; this is distinct from a slow run exceeding its safety deadline.
- The requested number of fault injections actually occurred.
- Generated output is read back and verified by the native worker.

The independent integration tests also verify the bytes of every successfully completed file. A run can finish all surviving jobs and still fail because a permit was lost.

## Optimization methodology

Both monitors use the same broker and recovery policy. The polling variant checks with `waitid(WNOHANG)` at a configurable interval (50 ms by default). The event variant blocks in `waitid`. Both leave the child unreaped until the supervisor processes its exit event; this prevents PID reuse during cancellation decisions. Reports include wall time, supervisor CPU time, exit-monitor checks, and kill-to-reclaim latency. The benchmark repeats each configuration and reports medians; it does not assume a particular speedup or CPU reduction.

The semaphore checkpoint handshakes and trace logging add measurement overhead. File operations and process startup are included in total wall time. Supervisor CPU time excludes worker CPU time. File-system caches, WSL, scheduling, and storage affect timings. This is a controlled comparison, not a benchmark of production services.

The dashboard adds an observation workload while it is open. Use the CLI suite with the dashboard idle or closed for a cleaner benchmark. Recovery-delay figures cover recovery-policy runs with injected failures; throughput comparisons use healthy workloads only. A policy that abandons jobs is not credited with higher throughput because it exits earlier.

## Scope and limitations

- Tests use this project's instrumented workers and two predefined crash checkpoints.
- The supervisor remains alive. Supervisor crashes, host power loss, and durable recovery are outside this version's guarantees.
- A processing permit is an application-level slot, not an actual CPU core, GPU allocation, or amount of RAM.
- Killed jobs are reported as killed; they are not automatically resumed or retried. Recovery refers to resource availability for surviving work.
- `fsync` is used during the workload; this project does not claim file-system crash consistency or transactional file output.
- The baseline deliberately omits abnormal-exit cleanup. It is not intended to represent the best existing production implementation.
- The project evaluates established mechanisms; no claim of a new synchronization primitive or worldwide novelty is made.

## Repository layout

```text
src/crashprobe.c       Native process/thread/semaphore engine
tools/experiment.py   Demo, bounded search, benchmark, HTML report
tools/lab.py          Repeated experiment matrix, analysis, CSV, Matplotlib figures
tools/server.py       Local control-panel server and experiment lifecycle
web/                  Dashboard HTML, CSS, and JavaScript
tests/test_engine.py  Integration and output-verification checks
tests/test_lab.py     HTTP, lifecycle, export, analysis, and validation checks
docs/PROJECT_PLAN.md  Milestones and experiment questions
.github/workflows/    Linux continuous integration
```

## Submission report

The [submission folder](docs/submission/README.md) contains a technical report in PDF, Word, and Markdown, five STAR challenge descriptions, the architecture diagram, GitHub links, and the recorded evaluation data used in the report.

## Background reading

- [POSIX semaphores](https://man7.org/linux/man-pages/man7/sem_overview.7.html)
- [Process waiting and exit status](https://man7.org/linux/man-pages/man2/waitpid.2.html)
- [Shopify Semian](https://github.com/Shopify/semian): related work on resource limits, failure handling, and semaphore lifetime issues.
- [Microsoft CHESS](https://www.microsoft.com/en-us/research/project/chess-find-and-reproduce-heisenbugs-in-concurrent-programs/): related systematic concurrency testing; CrashProbe's bounded checkpoint search is much narrower.

Copyright © 2026 Md Tanjil Rahman. All rights reserved.
