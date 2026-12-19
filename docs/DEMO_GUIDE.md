# Faculty demonstration guide

**Presenter:** Md Tanjil Rahman · CSE 323

## Start

Inside Ubuntu/WSL, enter the repository and run `make serve`. Open `http://localhost:18925` in a browser.

Explain the question: "When a worker dies while holding an application-level processing permit, what allows the remaining work to continue?"

## Demonstration 1: ordinary completion

Choose 6 jobs, 2 slots, and no injected failure. Run the experiment. All six jobs should complete, both permits should return, and correctness checks should pass. Each worker really writes and verifies a generated file.

## Demonstration 2: a fault that consumes the entire pool

Choose the **Two crashes** example, which uses 6 jobs, 2 slots, 2 victims, and the after-acquisition checkpoint. Click **Compare recovery on / off**.

The naive policy loses both permits, and four pending jobs are cancelled after the broker detects that no owner can return a permit. The recovery policy confirms the two worker deaths, reclaims their permits, and completes the other four jobs. Show the comparison table and use the run selector to inspect each trace.

Explain that the naive behavior is deliberate; it is not a claim about a real university system or all existing synchronization implementations.

## Demonstration 3: finishing does not prove correctness

Keep 6 jobs and 2 slots, but request only 1 victim. Compare the policies. The naive policy can finish its five surviving jobs through the remaining slot and still fail the all-permits-restored check. This distinguishes progress from correct resource accounting.

## Demonstration 4: repeated measurements

Open **Results & charts**. Use 1 repetition for a short live demonstration or 10 for the full 210-run evaluation. Explain that this suite uses a fixed matrix rather than the individual form settings.

Inspect the five experiment families, the expected-outcome counts, medians and observed ranges, and monitoring recovery-delay/CPU charts. Report the measured results, including tradeoffs. Do not promise that more slots always improve performance or that event-driven monitoring always uses less CPU.

Download the evidence ZIP and per-run CSV. The bundle contains reports, traces, data, source metadata, and exported figures when Matplotlib is installed. Generated binary payloads are excluded to keep the bundle small.

## Scope statement

Workers belong to this experiment. Cancellation affects only its created process group. The supervisor remains alive during measured crash tests; killed jobs are not resumed. The project evaluates resource recovery for instrumented jobs, not arbitrary program repair, kernel scheduling, or host power-loss recovery.
