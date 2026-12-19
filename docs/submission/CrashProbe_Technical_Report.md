# CrashProbe Technical Report

*What happens to a processing slot when its worker crashes?*

**Md Tanjil Rahman**  Student ID 2121305042

GitHub profile [https://github.com/tanjil744](https://github.com/tanjil744)

Project repository [https://github.com/tanjil744/crashprobe](https://github.com/tanjil744/crashprobe)

## Why I built CrashProbe

I built CrashProbe to see what happens to the jobs waiting in line when a worker crashes. In one experiment, I started 12 jobs and allowed two to work at a time. I then stopped one worker as soon as it got a slot. The other 11 jobs finished, whether I turned recovery on or off.

The difference showed up when I counted the free slots. With recovery off, all 11 jobs had gone through the one remaining slot. The program had lost half its capacity. If I had checked only how many jobs finished, I would have missed the problem.

### What changed when I stopped a second worker

| Workers stopped | Recovery | Jobs completed | Free slots at the end |
| ---: | --- | ---: | ---: |
| 1 | Off | 11 | 1 of 2 |
| 1 | On | 11 | 2 of 2 |
| 2 | Off | 0 | 0 of 2 |
| 2 | On | 10 | 2 of 2 |

Each row shows the outcome I recorded in all ten repetitions of that setup. I stopped the selected workers just after they received their slots. With both slots gone, the ten waiting jobs had no way to start.

### How I set up the experiment

I used a slot to represent permission to work. With two slots, at most two workers can run their file tasks at once. The limit belongs to my program and is independent of how many CPU cores the computer has.

The supervisor calls `fork` to create a Linux process for each job. Inside that process, a POSIX thread writes a 32 KiB file, calls `fsync`, reads the file back and checks every byte. I used a predictable pattern so I could verify each file without collecting a dataset.

I used shared memory and POSIX semaphores to control when workers could proceed. Workers sent messages back through a pipe. That let me stop a worker at a specific step, even when Linux scheduled the processes in a different order on the next run.

## How a run moves through CrashProbe

![CrashProbe architecture showing the control panel, experiment runner, native engine and recorded results](architecture.png)

*Figure 1. CrashProbe system architecture. Diagram from GitDiagram.*

### Interactive panel

I choose the jobs, slots and crashes in the browser. The local Python server checks those settings and saves the run in History.

### Experiment runner

For a comparison, I run the same setup twice, once with recovery off and once with it on. The Python runner starts the C program for each case.

### Native engine

The supervisor records which worker holds each slot. A separate thread watches for exits and sends a message through a pipe. The supervisor can then return the slot to the pool.

### Recorded results

The event log shows when a worker got a slot and what happened after it exited. I use the run report to check the final counts and the suite results to compare timings. The dashboard reads these same records.

## Challenges I faced (STAR)

### 1. Returning a slot after a crash

**Situation** I used `SIGKILL` to stop a worker while it held a slot. The worker couldn’t run any cleanup code. In my baseline, the supervisor returned slots only when jobs finished normally.

**Task** I wanted the next job to use the slot safely. Returning it too early could let two workers use the same slot. Waiting for the stopped worker to return it would leave the slot unavailable.

**Action** I kept the ownership record in the supervisor. It records each assignment before waking the worker with `sem_post`. The worker calls `sem_wait` at two checkpoints, just after getting a slot and just before giving it up. I used those pauses to control when a crash happened. With recovery on, the supervisor confirms the exit with `waitpid`, checks ownership and returns the slot once.

**Result** With recovery on, all ten remaining jobs finished in the 12-job test. Both slots were free at the end. CrashProbe recovered the slots without restarting either of the two interrupted jobs.

### 2. Telling a slow run from a stalled one

**Situation** My first version relied on a time limit. Slow file operations and a complete loss of slots could both leave jobs waiting when the time ran out.

**Task** I needed a way to tell whether any worker could still free a slot. A longer timeout would only postpone the decision.

**Action** I made the supervisor report a stall only when jobs were still waiting, no slots were free and no worker held a slot it could return. I tested the deadline separately by allowing 50 ms for a run and setting the monitor to check for exits once every 1,000 ms.

**Result** The short test triggered a timeout without reporting a stall. In the 210 experimental runs, I recorded 20 stalls and no timeouts. In ten other runs, every surviving job finished, but the missing slot still caused the recovery check to fail.

One case made the distinction especially clear. I asked CrashProbe to stop three workers with recovery off. It could only stop two at the checkpoint. Once both slots were gone, the third worker could never reach it. I kept separate counts for the crashes I requested and the ones that actually happened.

## Monitoring, file reads and the interface

### 3. Reducing the wait for a freed slot

**Situation** When a worker exited between checks, its slot could sit unused until the next poll.

**Task** I wanted to compare monitors with the same jobs, crash point and recovery policy.

**Action** I compared a thread that waits in `waitid` for a child to exit with one that polls using `WNOHANG` every 10, 50 or 100 ms. I timed each slot’s return from the moment I sent the kill signal.

**Result** With 50 ms polling, the median delay was 49.499 ms. With blocking waits it was 2.540 ms. The median number of calls to `waitid` fell from 54 to 12. On this machine, the blocking monitor returned slots sooner while making fewer calls.

### 4. Reading a log while the engine was writing it

**Situation** On Windows Subsystem for Linux (WSL), the dashboard sometimes caught the last line halfway through a write. The mounted Windows drive could also return a temporary `ENODATA` error.

**Task** I could skip a live refresh, but I needed the reader to flag an unfinished line in the final log.

**Action** During a run, the reader displays complete lines and skips a refresh if a temporary read fails. After the run, it retries temporary errors up to four times and rejects an unfinished last line.

**Result** In the test, the reader recovered from a temporary error and flagged a partial final line that the live display had skipped.

### 5. Making the comparison easier to read

**Situation** I found the original text too small. With so many settings on screen, it was hard to spot the result of a crash.

**Task** I wanted to show what happened to waiting jobs without opening the event log.

**Action** I added presets for zero, one and two crashes and moved extra controls into Advanced settings. I increased the text size to 18 px and made the buttons larger. Progress and Stop stay visible across tabs.

**Result** I checked the two-crash preset in the browser with six jobs and two slots. With recovery off, the result card showed zero completed jobs. With recovery on, four jobs finished and both slots came back.

## What the experiments showed

I ran 21 setups ten times each, changing the job count, slot count, number of crashes, crash point or exit monitor. I ran one case at a time and reversed the order every other round. All 210 outcomes matched my expectations, including 30 failures in the deliberately faulty baseline.

| Recovery setting | What happened | Runs |
| --- | --- | ---: |
| On | All checks passed, including runs without crashes | 170 |
| Off | No crashes occurred and all checks passed | 10 |
| Off | One slot was lost, but the remaining jobs finished | 10 |
| Off | Both slots were lost and the waiting jobs stalled | 20 |

### How quickly the supervisor returned a slot

I used 12 jobs, two slots and two crashes for each monitor. I averaged the two recovery times in each run, then took the median of the ten averages. The range gives the lowest and highest averages I observed. The final column counts calls to `waitid` only.

| Exit monitor | Median delay (ms) | Range (ms) | Median calls |
| --- | ---: | ---: | ---: |
| Blocking wait | 2.540 | 1.589 to 6.836 | 12 |
| Poll every 10 ms | 8.962 | 7.401 to 11.643 | 93 |
| Poll every 50 ms | 49.499 | 47.650 to 58.402 | 54 |
| Poll every 100 ms | 99.066 | 93.478 to 102.696 | 54 |

### What I could verify

All 16 automated tests passed. The file checks showed why the crash point mattered. A worker stopped just before releasing its slot had already written a file. One stopped just after getting a slot had written nothing. Counting files alone would have given me two different answers for the same number of crashes. I used the exit status to count completed jobs and checked their file contents in the engine tests.

My results cover two crash points and assume the supervisor stays alive. I didn’t test power loss or a supervisor crash. Storage, scheduling, tracing and dashboard activity can affect the timings on another machine.

### Repeating the experiment

I used Linux under WSL2 and Python 3.14.4 at revision `d521f45`. The interface update followed at `d6fe261`. The evidence folder contains the run data, summaries and environment details. To repeat the tests and the full experiment from the project directory, run these commands in order.

```sh
make test
python3 tools/lab.py suite --repeats 10
```
