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

## Next milestones

1. Broaden failure positions while preserving explicit ownership guarantees.
2. Add controlled task durations and workload sizes; compare under low and high contention.
3. Add a live experiment control panel backed by the same native engine.
4. Expand bounded test reduction and explain exactly which dimensions were searched.
5. Produce the course report, benchmark figures, and a demonstration script from recorded results.

These are planned extensions, not claims about the current implementation. Supervisor crash recovery and arbitrary application instrumentation would require separate designs.

## Demonstration story

Start with six workers and two processing slots. Terminate the first two workers after their slots are granted. The naive policy loses both slots, so the remaining workers cannot start. Repeat with recovery enabled: the supervisor confirms each death, restores its slot, and surviving jobs finish. Show that one worker crash can leak capacity even when the remaining slot lets all survivors finish. Finish with a repeated monitor comparison.

## Dataset policy

No collected dataset. All payloads, job requests, and fault configurations are generated locally. Preserve experiment configuration and software revision when reporting measurements. Never present generated data as observations of a real university service.
