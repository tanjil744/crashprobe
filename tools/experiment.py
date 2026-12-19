#!/usr/bin/env python3
"""CrashProbe experiments. Uses only Python's standard library."""
from __future__ import annotations

import argparse
import datetime as dt
import errno
import html
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build" / "crashprobe"


class ExperimentCancelled(Exception):
    """An experiment was stopped by its local operator."""


def read_trace(path: Path, *, live=False) -> list[dict] | None:
    # WSL's mounted Windows filesystem can return ENODATA while a writer appends.
    # A live observer skips that refresh; completed evidence must still be read.
    text = None
    for attempt in range(5):
        try:
            text = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            if live:
                return None
            raise
        except OSError as error:
            if error.errno not in (errno.ENODATA, errno.EAGAIN, errno.EINTR):
                raise
            if live:
                return None
            if attempt == 4:
                raise
            time.sleep(0.01 * (attempt + 1))
    records = []
    for line in text.splitlines(keepends=True):
        # A concurrent reader may catch the last record before its newline.
        if line.endswith("\n"):
            records.append(json.loads(line))
        elif not live:
            raise RuntimeError("Completed trace contains an unfinished record")
    return records


def run_case(folder: Path, name: str, *, policy: str = "recover",
             monitor: str = "event", fault: str = "after-acquire",
             victims: int = 2, jobs: int = 6, slots: int = 2,
             timeout: int = 5000, poll_ms: int = 50,
             on_progress=None, cancel=None) -> dict:
    case_dir = folder / name
    case_dir.mkdir(parents=True, exist_ok=False)
    report = case_dir / "result.json"
    command = [str(BINARY), "--policy", policy, "--monitor", monitor,
               "--fault", fault, "--victims", str(victims), "--jobs", str(jobs),
               "--slots", str(slots), "--timeout-ms", str(timeout),
               "--poll-ms", str(poll_ms), "--output-dir", str(case_dir),
               "--report", str(report)]
    if cancel is not None and cancel.is_set():
        raise ExperimentCancelled()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, start_new_session=True)
    try:
        deadline = time.monotonic() + timeout / 1000 + 10
        while True:
            if cancel is not None and cancel.is_set():
                raise ExperimentCancelled()
            if time.monotonic() > deadline:
                raise RuntimeError("Engine exceeded its supervision deadline")
            if on_progress is not None:
                trace = read_trace(case_dir / "trace.jsonl", live=True)
                if trace is not None:
                    on_progress({"name": name, "pid": process.pid, "trace": trace})
            try:
                stdout, stderr = process.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                pass
    except BaseException:
        # The child is a session leader. Only this experiment's process group is killed.
        # Do not reap it until after killpg, so its PID/group cannot be reused here.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise
    print(stdout.strip(), flush=True)
    (case_dir / "stdout.txt").write_text(stdout, encoding="utf-8")
    (case_dir / "stderr.txt").write_text(stderr, encoding="utf-8")
    if process.returncode not in (0, 2) or not report.exists():
        raise RuntimeError(f"Engine error ({process.returncode}): {stderr}")
    data = json.loads(report.read_text(encoding="utf-8"))
    data["name"] = name
    data["command"] = command
    data["trace"] = read_trace(case_dir / "trace.jsonl")
    if on_progress is not None:
        on_progress(data)
    return data


REPORT_TEMPLATE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CrashProbe | Experiment Report</title>
<style>
:root{color-scheme:dark;--bg:#10151e;--panel:#19212e;--line:#303c4e;--muted:#a4b3c9;--good:#65dfb0;--bad:#ff9c80}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#ecf2fc;font:18px/1.7 system-ui,sans-serif}
main{max-width:1220px;margin:auto;padding:42px 28px 70px}header{display:flex;justify-content:space-between;align-items:center;gap:24px;border-bottom:1px solid var(--line);padding-bottom:28px}
.brand{font-size:30px;font-weight:750;letter-spacing:-1px}.brand span{color:var(--good)}.muted,small{color:var(--muted)}small{font-size:15px}
h1{font-size:clamp(32px,4vw,44px);line-height:1.2;letter-spacing:-1px;margin:35px 0 18px}h2{font-size:24px;margin:0 0 20px}p{max-width:850px}.kicker{color:var(--good);letter-spacing:1px;text-transform:uppercase;font-size:14px;font-weight:750}
.note{padding:20px 24px;border-left:3px solid #7f9eea;background:#192334;border-radius:6px;margin:26px 0}.layout{display:grid;grid-template-columns:300px minmax(0,1fr);gap:24px;margin-top:30px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:24px;min-width:0}
button{font:inherit;color:inherit;cursor:pointer;min-height:52px}button:focus-visible{outline:3px solid var(--good);outline-offset:3px}#cases{display:flex;flex-direction:column;gap:12px}#cases button{text-align:left;background:#111925;border:1px solid var(--line);border-radius:8px;padding:16px;overflow-wrap:anywhere}#cases button.active{border-color:var(--good);background:#1b302d}#cases button span{display:block;font-size:15px;color:var(--muted);margin-top:5px}
.badge{display:inline-block;padding:6px 11px;border-radius:5px;font-size:14px;font-weight:750;letter-spacing:.5px;background:#223d32;color:var(--good)}.badge.fail{background:#442c2b;color:var(--bad)}
.cards{display:grid;grid-template-columns:repeat(2,1fr);gap:16px;margin:26px 0}.card{border:1px solid var(--line);padding:18px;border-radius:8px}.card b{font-size:34px;display:block;margin-top:5px}.card small{font-size:15px}
.good{color:var(--good)}.bad{color:var(--bad)}.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:16px}th,td{text-align:left;border-bottom:1px solid var(--line);padding:15px 10px}th{color:var(--muted);font-weight:500}code{font-size:15px;color:#b5ccfa;word-break:break-word}
.timeline{margin-top:20px;max-height:500px;overflow:auto}.event{display:grid;grid-template-columns:88px 90px minmax(0,1fr);gap:12px;border-bottom:1px solid #273244;padding:13px 0;font-size:15px}.event .time{font-variant-numeric:tabular-nums;color:var(--muted)}.summary{font-size:20px;line-height:1.7}footer{margin-top:36px;color:var(--muted);font-size:14px}
@media(max-width:900px){.layout{grid-template-columns:1fr}#cases{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}header{align-items:start;flex-direction:column}.panel{padding:22px}}
@media(max-width:600px){main{padding:28px 18px 48px}.panel{padding:18px}#cases{grid-template-columns:1fr}.event{grid-template-columns:88px minmax(0,1fr)}.event span:last-child{grid-column:1/-1}.note{padding:18px}.card{padding:14px}}
</style></head><body><main>
<header><div class="brand">Crash<span>Probe</span></div><div class="muted">Md Tanjil Rahman</div></header>
<div class="kicker" style="margin-top:30px">Native processes. Controlled failures. Recorded evidence.</div>
<h1>What happens when a worker disappears?</h1>
<p class="muted">A local experiment in resource ownership and crash recovery. Each worker writes and verifies a generated 32 KiB file. The supervisor injects failures and checks whether processing slots return to the pool.</p>
<div class="note">A failed <b>naive</b> case is an intentional baseline finding. A failed <b>recover</b> case requires investigation. These experiments test worker-process failure while the supervisor remains alive.</div>
<div id="extra" class="note"></div><div class="layout"><aside class="panel"><h2>Experiments</h2><div id="cases"></div></aside><section class="panel">
<div id="status"></div><p id="explanation" class="summary"></p><div id="cards" class="cards"></div>
<h2>Checks and measurements</h2><div class="tablewrap"><table><tbody id="measurements"></tbody></table></div>
<h2 style="margin-top:28px">Execution evidence</h2><small>Recorded supervisor events in chronological order; this is an execution trace, not an animation of OS scheduling.</small><div id="timeline" class="timeline"></div>
</section></div><footer>%%STAMP%% · Generated inputs only · No external dataset or network service required · Timing varies by machine and storage</footer>
</main><script>
const cases=%%DATA%%;
const extra=%%EXTRA%%;
const el=id=>document.getElementById(id);
el('extra').textContent=extra;el('extra').hidden=!extra;
const labels={'fault-injected':'Injected SIGKILL','permit-lost':'Processing slot leaked','reclaimed':'Processing slot reclaimed','granted':'Slot assigned','released':'Slot released','deadline':'Deadline reached; remaining children cancelled','resource-stalled':'Pool exhausted with no active owner; pending jobs cancelled','after-acquire':'Checkpoint: after acquisition','before-release':'Checkpoint: before release','created':'Worker process created','completed':'Job completed and verified','terminated':'Worker process terminated'};
function select(index){const c=cases[index];document.querySelectorAll('#cases button').forEach((b,i)=>b.classList.toggle('active',i===index));
el('status').innerHTML=`<span class="badge ${c.passed?'':'fail'}">${c.passed?'CHECKS PASSED':'FAILURE FOUND'}</span> <small>${c.policy} policy · ${c.monitor} monitor · ${c.fault}</small>`;
el('explanation').textContent=c.resource_stalled?`All ${c.slots} processing slots were lost and no active worker could return one. ${c.cancelled} pending job(s) were cancelled after detecting the stall.`:c.timed_out?`The run exceeded its deadline; ${c.cancelled} remaining job(s) were cancelled. A timeout alone does not establish resource exhaustion.`:c.leaked?`Surviving jobs completed, but ${c.leaked} processing slot(s) were never returned. Progress alone did not prove recovery was correct.`:`${c.faults_injected} worker(s) were deliberately terminated. ${c.completed} surviving jobs completed, and all ${c.slots} processing slots returned to the pool.`;
el('cards').innerHTML=[['Completed jobs',c.completed],['Injected failures',c.faults_injected],['Reclaimed slots',c.reclaimed],['Lost slots',c.leaked]].map(([k,v])=>`<div class="card"><small>${k}</small><b>${v}</b></div>`).join('');
const rows=[['Capacity accounting',c.capacity_accounting_ok?'Pass':'Fail'],['All slots restored',c.resources_restored?'Pass':'Fail'],['Surviving jobs made progress',c.progress_ok?'Pass':'Fail'],['Resource stall detected',c.resource_stalled?'Yes':'No'],['Deadline exceeded',c.timed_out?'Yes':'No'],['Unexpected worker errors',c.unexpected_worker_errors],['Final available slots',`${c.available_final} / ${c.slots}`],['Wall time',`${c.wall_ms.toFixed(3)} ms`],['Supervisor CPU time',`${c.supervisor_cpu_ms.toFixed(3)} ms`],['Exit-monitor system calls',c.reaper_checks],['Mean injected-fault recovery',`${c.mean_recovery_ms.toFixed(3)} ms`]];
el('measurements').innerHTML=rows.map(([k,v])=>`<tr><th>${k}</th><td>${v}</td></tr>`).join('');
el('timeline').innerHTML=c.trace.map(e=>`<div class="event"><span class="time">${e.ms.toFixed(1)} ms</span><span>${e.job<0?'system':`worker ${e.job}`}</span><span class="${['fault-injected','permit-lost','deadline','resource-stalled'].includes(e.event)?'bad':e.event==='reclaimed'?'good':''}">${labels[e.event]||e.event}</span></div>`).join('');}
cases.forEach((c,i)=>{const b=document.createElement('button');b.textContent=c.name;b.onclick=()=>select(i);const s=document.createElement('span');s.textContent=`${c.passed?'PASS':'FAIL'} · ${c.wall_ms.toFixed(1)} ms`;b.appendChild(s);el('cases').appendChild(b)});select(0);
</script></body></html>'''


def write_report(folder: Path, cases: list[dict], extra: str = "") -> None:
    payload = json.dumps(cases, ensure_ascii=True).replace("</", "<\\/")
    page = REPORT_TEMPLATE.replace("%%DATA%%", payload)
    page = page.replace("%%EXTRA%%", json.dumps(extra).replace("</", "<\\/"))
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    page = page.replace("%%STAMP%%", html.escape(stamp))
    (folder / "report.html").write_text(page, encoding="utf-8")
    (folder / "experiments.json").write_text(json.dumps(cases, indent=2), encoding="utf-8")
    print(f"Report: {folder / 'report.html'}")


def demo(folder: Path) -> bool:
    cases = [run_case(folder, "01-healthy", fault="none"),
             run_case(folder, "02-naive-crash", policy="naive"),
             run_case(folder, "03-recovered-crash"),
             run_case(folder, "04-recovered-late-crash", fault="before-release")]
    write_report(folder, cases)
    return cases[0]["passed"] and not cases[1]["passed"] and all(c["passed"] for c in cases[2:])


def scan(folder: Path) -> bool:
    cases: list[dict] = []
    for phase in ("after-acquire", "before-release"):
        for victims in (1, 2):
            for policy in ("naive", "recover"):
                cases.append(run_case(folder, f"{phase}-{victims}-victims-{policy}",
                                      policy=policy, fault=phase, victims=victims))
    failing = [c for c in cases if c["policy"] == "naive" and c["resource_stalled"]]
    smallest = min((c["requested_victims"] for c in failing), default=None)
    text = (f"Bounded counterexample search: with 6 jobs and 2 slots, the smallest tested "
            f"number of worker terminations that stopped baseline progress was {smallest}. "
            "Search space: 1 or 2 victims at either of 2 checkpoints. This is not a proof "
            "over arbitrary program executions or thread schedules.")
    write_report(folder, cases, text)
    (folder / "search-summary.json").write_text(json.dumps({
        "jobs": 6, "slots": 2, "victim_counts_tested": [1, 2],
        "checkpoints_tested": ["after-acquire", "before-release"],
        "smallest_tested_victims_stopping_progress": smallest,
    }, indent=2), encoding="utf-8")
    return smallest == 2 and all(not c["timed_out"] and c["passed"] == (c["policy"] == "recover") for c in cases)


def benchmark(folder: Path, repeats: int) -> bool:
    cases: list[dict] = []
    # Alternate ordering to reduce systematic warm-cache/order bias.
    for index in range(repeats):
        order = ("event", "poll") if index % 2 == 0 else ("poll", "event")
        for monitor in order:
            cases.append(run_case(folder, f"{index:02d}-{monitor}", monitor=monitor,
                                  victims=2, timeout=2500))
    summary = {}
    for monitor in ("event", "poll"):
        selected = [c for c in cases if c["monitor"] == monitor]
        summary[monitor] = {f"median_{metric}": statistics.median(c[metric] for c in selected)
                            for metric in ("wall_ms", "supervisor_cpu_ms", "mean_recovery_ms", "reaper_checks")}
    (folder / "benchmark-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    extra = (f"{repeats} repetitions per monitor, alternating order; polling interval 50 ms. "
             "Event monitoring blocks in waitid; polling uses waitid(WNOHANG). "
             "Both policies must pass correctness checks. No speedup threshold is assumed.")
    write_report(folder, cases, extra)
    print(json.dumps(summary, indent=2))
    return all(c["passed"] for c in cases)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("demo", "scan", "benchmark"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if not BINARY.exists():
        parser.error("Build the native engine first: make")
    if not 1 <= args.repeats <= 50:
        parser.error("--repeats must be between 1 and 50")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = args.output or ROOT / "runs" / f"{args.mode}-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    if args.mode == "demo": ok = demo(folder)
    elif args.mode == "scan": ok = scan(folder)
    else: ok = benchmark(folder, args.repeats)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
