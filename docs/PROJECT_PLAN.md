# CrashProbe project plan

**Project owner:** Md Tanjil Rahman
**Course:** CSE 323, North South University

## Research questions

1. Can worker termination leave an application with fewer usable processing permits?
2. Can a supervisor-owned allocation ledger reclaim permits without assigning more than the configured capacity?
3. Does event-driven exit monitoring change recovery latency and monitoring overhead relative to periodic checks?
4. How many worker terminations, within the declared experiment space, stop baseline progress completely?

## First milestone: working systems prototype

- Native Linux child processes and pthreads.
- Generated, byte-verified file workloads.
- POSIX semaphore wait/signal checkpoints.
- Explicit abnormal worker termination using SIGKILL.
- Naive and recovery policies with correctness checks.
- Polling and blocking process-exit monitors.
- Reproducible CLI experiments, JSON evidence, offline report, and CI.

## Implemented extension: control panel and broader evaluation

1. Local dashboard launches the same C engine with validated settings.
2. Policy comparison, recorded event feed, permit-pool reconstruction, cancellation, history, and evidence downloads.
3. Five experiment families: demand, concurrency, failure count, crash checkpoint, and exit monitoring.
4. Interleaved repeated runs; median/min/max summaries; per-run CSV and JSON; PNG/SVG figures.
5. Documentation for scope, reproducibility, and the faculty demonstration.

## Remaining course-submission work

The [technical submission report](submission/README.md) is prepared with STAR challenge descriptions and verified measurements. A presentation remains separate work. Further technical extensions could add payload-size variation, additional checkpoints, and broader bounded test reduction. Supervisor crash recovery and arbitrary application instrumentation would require separate designs.

## Demonstration story

Start with six workers and two processing slots. Terminate the first two workers after their slots are granted. The naive policy loses both slots, so the remaining workers cannot start. Repeat with recovery enabled: the supervisor confirms each death, restores its slot, and surviving jobs finish. Show that one worker crash can leak capacity even when the remaining slot lets all survivors finish. Finish with a repeated monitor comparison.

## Dataset policy

No collected dataset. All payloads, job requests, and fault configurations are generated locally. Preserve experiment configuration and software revision when reporting measurements. Never present generated data as observations of a real university service.
