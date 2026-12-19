# CrashProbe Technical Report

Crash injection and recovery in concurrent resource management

Author: Md Tanjil Rahman

[GitHub profile](https://github.com/tanjil744)

[Project repository](https://github.com/tanjil744/crashprobe)

## 1. Project overview

CrashProbe investigates what happens when a worker process disappears while holding a processing slot. A slot is an application-level permission to work. If the application forgets to return it, later jobs can remain blocked even though no worker is using that slot. The project demonstrates this failure and compares it with supervisor-managed recovery.

The implementation uses native Linux processes, POSIX threads, semaphores, pipes, and file operations. The worker workload generates a deterministic 32 KiB file, writes it, calls fsync, reads it back, and verifies its bytes. All workload data is generated locally; no external dataset is needed. The browser control panel launches the real engine and displays its recorded events.

## 2. Architecture and operating-system concepts

| Layer | Implementation and responsibility |
| --- | --- |
| Control panel | web/app.js and tools/server.py accept validated settings, display progress and results, stop runs, and preserve history. |
| Experiment orchestration | tools/experiment.py launches native cases. tools/lab.py builds repeated plans, summarizes measurements, and exports evidence. |
| Native engine | src/crashprobe.c creates workers and threads. A supervisor owns the allocation ledger; an exit-monitor thread reports child termination. |
| Recorded evidence | JSON results, JSONL event traces, CSV summaries, offline reports, and charts support inspection and comparison. |

The execution path is control panel, local server, experiment runner, native supervisor, and worker. Events and final results travel back through the reporting layer. The accompanying architecture.png diagram shows these same layers in greater detail.

| Required concept | Concrete use |
| --- | --- |
| System calls | fork, pipe, mmap, poll, kill, waitid, waitpid, open, read, write, fsync, lseek, and close provide process, IPC, and file operations. |
| Threads | A supervisor monitoring pthread observes exits; each worker creates a pthread to perform the workload. |
| Wait and signal | sem_wait blocks at gates; sem_post grants work and advances checkpoint handshakes. The broker also tracks available permits with a semaphore. |
| Optimization | Blocking exit notification is compared with periodic nonblocking checks under the same recovery policy and workload. |

POSIX semaphore and pthread functions are library APIs. The separate process, IPC, and file operations provide explicit system-call usage.

## 3. Challenges and responses using STAR

### 3.1 Recovering processing slots after a worker crash

**Situation:** A worker terminated by SIGKILL cannot execute its normal cleanup. In the deliberately naive baseline, an assigned permit is therefore lost. Losing every permit stops the remaining jobs.

**Task:** The naive baseline did not reclaim permits after abnormal exits. I needed to add recovery that restored capacity without assigning more slots than the configured limit.

**Action:** I placed the ownership ledger in the surviving supervisor and made it the only writer. Semaphore gates and pipe messages establish known crash checkpoints after acquisition and before release. The supervisor confirms process termination, checks ownership, and returns the permit under the recovery policy. Both policies use the same workload and checkpoints.

**Result:** In the 12-job, two-slot, two-crash acquisition condition, all ten recovery repetitions completed ten surviving jobs, reclaimed two permits, and lost none. The matching naive condition completed no jobs and lost both permits in all ten repetitions. Recovery restores capacity for surviving work; it does not restart killed jobs.

### 3.2 Separating a resource stall from a slow execution

**Situation:** A deadline can expire because of slow storage or scheduling. A timeout alone does not show that processing permits have been exhausted. Also, surviving jobs can finish even when one permit is permanently lost.

**Task:** I needed to replace the earlier timeout-based failure diagnosis with checks that distinguished lost capacity, exhausted capacity, and a safety deadline.

**Action:** I added a separate resource-stall state: pending work remains, no permits are available, and no active owner can return one. Deadline expiry remains a separate outcome. Final checks independently assess capacity accounting, full restoration, surviving-job progress, actual fault count, and unexpected worker errors.

**Result:** The evaluation recorded 20 confirmed stalls and no deadlines. Ten additional naive runs finished their surviving jobs but correctly failed because one permit remained lost. Automated tests separately exercise a true stall and deadline expiry, preventing one condition from being reported as the other.

### 3.3 Measuring the monitoring optimization fairly

**Situation:** Periodic exit checks can delay reclamation and make unnecessary monitoring calls. A single fast run would provide weak evidence about the alternative.

**Task:** The polling variant periodically checked for exits. I needed to compare it with blocking exit notification while preserving the broker, workload, recovery policy, and crash location.

**Action:** I implemented blocking waitid monitoring and polling through waitid with WNOHANG. The suite tests polling intervals of 10, 50, and 100 ms, repeats every condition ten times, and reverses condition order in alternate repetition blocks. It records recovery delay, wall time, supervisor CPU time, and monitor-call counts, then summarizes medians and observed ranges.

**Result:** The event-driven condition had a median per-run mean recovery delay of 2.540 ms, compared with 49.499 ms for 50 ms polling. Median waitid-call counts were 12 and 54 respectively. These measurements support faster reclamation in this local experiment; they do not establish a universal production speedup.

### 3.4 Reading live evidence reliably on WSL

**Situation:** A live reader can observe a trace while its final JSONL record is incomplete. On the mounted Windows filesystem, transient reads could also raise ENODATA while the native writer appended events.

**Task:** I was reading a trace while the engine appended records. I needed the dashboard to remain responsive during writing while keeping completed evidence strict and trustworthy.

**Action:** I separated live observation from final parsing. A live refresh can skip a transient read failure and consume only complete newline-terminated records. Final reading retries recognized transient errors with bounded delays and raises an error if the trace remains unreadable or ends with an unfinished record.

**Result:** The trace-reader test covers ENODATA, later successful reads, partial live records, and rejection of incomplete final evidence. Dashboard observation can tolerate a missed refresh without silently accepting a damaged completed trace. CSV, JSON, offline reports, and evidence downloads remain available for review.

### 3.5 Making the experiment interface understandable

**Situation:** The initial interface used small text, exposed too many settings at once, and made it difficult to understand the outcome. Progress and cancellation also needed to remain accessible across views.

**Task:** The existing panel exposed configuration and raw results. I needed to make a demonstration easy to configure and explain while retaining access to detailed experiment controls.

**Action:** I added no-crash, one-crash, and two-crash presets; moved specialist controls into Advanced settings; increased base text to 18 px and enlarged buttons; and added plain-language outcome explanations. Recovery-on/off cards show the policy comparison. Shared progress and Stop controls remain visible in experiment, charts, and history views. Course and university labels were removed from the interface and new report templates.

**Result:** Browser checks confirmed that presets populate the settings and that a six-job, two-crash comparison shows four completed survivors and two available slots with recovery. HTTP integration tests verify that comparisons execute the native engine, preserve history, export evidence, and cancel their own worker groups.

## 4. Evaluation results and provenance

The saved evaluation contains 21 fixed conditions with ten repetitions each: demand (3), concurrency (4), failure count and policy (8), crash checkpoint (2), and exit monitoring (4). Conditions execute sequentially in interleaved repetition blocks. Each worker uses a fixed 32 KiB generated payload.

| Outcome category | Runs |
| --- | --- |
| Recovery-policy runs that passed all checks | 170 |
| Healthy naive-policy runs that passed | 10 |
| Expected naive-policy failures with injected crashes | 30 |
| Total runs matching their expected outcome | 210 / 210 |
| Unexpected outcomes | 0 |

An expected baseline failure is evidence that the deliberately faulty policy exposed its known problem. It is not a successful recovery. Of the 30 baseline failures, ten lost one permit while finishing surviving jobs, and twenty exhausted both permits.

| Exit monitor | Recovery delay (ms) | Observed range (ms) | Monitor calls |
| --- | --- | --- | --- |
| Blocking event | 2.540 | 1.589-6.836 | 12 |
| Polling, 10 ms | 8.962 | 7.401-11.643 | 93 |
| Polling, 50 ms | 49.499 | 47.650-58.402 | 54 |
| Polling, 100 ms | 99.066 | 93.478-102.696 | 54 |

Recovery-delay values are medians of ten per-run mean kill-to-reclaim delays; ranges are the smallest and largest of those per-run means. Monitor-call values are medians of waitid-call counts, not counts of all system calls. The observed ranges are not confidence intervals.

Measurement provenance: clean source revision d521f45; Linux 6.18.58.1 under WSL2, x86-64, glibc 2.43; Python 3.14.4. The analysis was generated at 2026-12-19 17:26:47 UTC. The subsequent interface revision is d6fe261. The 210-run measurements belong to the earlier recorded revision; full revision identifiers are preserved in the evidence files.

## 5. Validation and limits

The project has 16 automated test methods covering healthy runs, both recovery checkpoints and monitors, permit accounting, repeated reclamation, deadline classification, argument validation, and independent byte checks of completed files. The control-panel tests cover actual native execution, request validation, evidence exports, history, cancellation, and trace reading. The latest implementation checks passed all 16 tests; the readability changes were also inspected in the browser.

The supervisor must remain alive, and the workers must use the project's checkpoint protocol. Testing covers two predefined crash locations, not arbitrary instruction interleavings. A processing slot is not a physical CPU core or a quantity of RAM. Killed jobs are not resumed. Although the workload calls fsync, the project does not guarantee file-system crash consistency or recovery after host power loss. Startup, IPC, tracing, filesystem caching, WSL, and dashboard activity can affect timing. Supervisor CPU measurements exclude worker CPU.

The project combines established mechanisms into a controlled teaching and evaluation tool. Its contribution is an inspectable comparison with reproducible failures and measured recovery, rather than a claim of a new operating-system primitive.

## 6. Reproduction and evidence

On Linux or Ubuntu under WSL, run make, then make test. Start the panel with make serve and open http://localhost:18925. For a fresh 210-run evaluation, run python3 tools/lab.py suite --repeats 10. New measurements can vary from the values in this report.

The submission evidence folder contains unchanged copies of analysis.json, results.csv, and summary.csv from runs/full-evaluation. The JSON records the source revision and environment; the CSV files preserve individual measurements and condition summaries. Full original traces and payload files remain in the local run directory and can be regenerated.

Implementation evidence: src/crashprobe.c, tools/experiment.py, tools/lab.py, tests/test_engine.py, and tests/test_lab.py in the linked repository.

GitHub access: the repository is private. A reviewer needs repository access to inspect the source through these links.
