#!/usr/bin/env python3
"""Controlled CrashProbe experiment plans, analysis, and figure export."""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass, replace
import datetime as dt
import html
import json
from pathlib import Path
import platform
import statistics
import subprocess
import threading

try:
    from .experiment import ROOT, run_case, write_report
except ImportError:
    from experiment import ROOT, run_case, write_report


@dataclass(frozen=True)
class Configuration:
    jobs: int = 12
    slots: int = 3
    victims: int = 2
    fault: str = "after-acquire"
    policy: str = "recover"
    monitor: str = "event"
    poll_ms: int = 50
    timeout: int = 10000

    @classmethod
    def validate(cls, value: dict) -> "Configuration":
        if not isinstance(value, dict):
            raise ValueError("Configuration must be a JSON object")
        defaults = asdict(cls())
        if set(value) - set(defaults):
            raise ValueError("Unrecognized configuration field")
        defaults.update(value)
        for key, low, high in (("jobs", 1, 64), ("slots", 1, 64), ("victims", 0, 64),
                               ("poll_ms", 10, 1000), ("timeout", 500, 15000)):
            if type(defaults[key]) is not int or not low <= defaults[key] <= high:
                raise ValueError(f"{key} must be an integer between {low} and {high}")
        for key, choices in (("fault", ("none", "after-acquire", "before-release")),
                              ("policy", ("naive", "recover")), ("monitor", ("event", "poll"))):
            if defaults[key] not in choices:
                raise ValueError(f"Invalid {key}")
        if defaults["slots"] > defaults["jobs"] or defaults["victims"] > defaults["jobs"]:
            raise ValueError("Slots and victims cannot exceed the number of jobs")
        if defaults["fault"] == "none":
            defaults["victims"] = 0
        return cls(**defaults)


@dataclass(frozen=True)
class Condition:
    group: str
    label: str
    config: Configuration


def suite_conditions() -> list[Condition]:
    healthy = Configuration(jobs=24, slots=2, victims=0, fault="none")
    faulted = Configuration(jobs=12, slots=2, victims=2)
    conditions = [Condition("Demand", f"{jobs} jobs", replace(healthy, jobs=jobs))
                  for jobs in (6, 24, 48)]
    conditions += [Condition("Concurrency", f"{slots} slots", replace(healthy, slots=slots))
                   for slots in (1, 2, 4, 8)]
    conditions += [Condition("Failure count", f"{policy} / {victims} victims",
                             replace(faulted, policy=policy, victims=victims))
                   for victims in (0, 1, 2, 3) for policy in ("naive", "recover")]
    conditions += [Condition("Crash checkpoint", phase, replace(faulted, fault=phase))
                   for phase in ("after-acquire", "before-release")]
    conditions += [Condition("Exit monitoring", "event-driven", faulted)]
    conditions += [Condition("Exit monitoring", f"poll / {interval} ms",
                             replace(faulted, monitor="poll", poll_ms=interval))
                   for interval in (10, 50, 100)]
    return conditions


def build_plan(kind: str, config: Configuration, repeats: int) -> list[tuple[Condition, int]]:
    if type(repeats) is not int or not 1 <= repeats <= 20:
        raise ValueError("Repetitions must be between 1 and 20")
    if kind == "single":
        return [(Condition("Single experiment", config.policy, config), 0)]
    if kind == "compare":
        return [(Condition("Policy comparison", policy, replace(config, policy=policy)), 0)
                for policy in ("naive", "recover")]
    if kind != "suite":
        raise ValueError("Unknown experiment mode")
    conditions = suite_conditions()
    plan = []
    # Repeat in interleaved blocks and reverse alternating blocks to reduce order bias.
    for index in range(repeats):
        ordered = conditions if index % 2 == 0 else list(reversed(conditions))
        plan.extend((condition, index) for condition in ordered)
    return plan


def annotate(result: dict, condition: Condition, repeat: int) -> dict:
    config = condition.config
    result.update(group=condition.group, condition=condition.label, repeat=repeat + 1,
                  configuration=asdict(config))
    expects_failure = config.policy == "naive" and config.fault != "none" and config.victims > 0
    result["expected_failure"] = expects_failure
    if expects_failure:
        deaths = min(config.victims, config.slots)
        result["matches_expectation"] = (
            not result["passed"] and not result["timed_out"] and not result["internal_error"]
            and result["unexpected_worker_errors"] == 0 and result["capacity_accounting_ok"]
            and result["leaked"] == deaths and result["faults_injected"] == deaths)
    else:
        result["matches_expectation"] = bool(result["passed"])
    result["jobs_per_second"] = result["completed"] * 1000 / max(result["wall_ms"], 0.001)
    return result


METRICS = ("wall_ms", "supervisor_cpu_ms", "mean_recovery_ms", "reaper_checks",
           "leaked", "reclaimed", "completed", "jobs_per_second")


def summarize(cases: list[dict]) -> dict:
    groups: dict[tuple, list] = {}
    for case in cases:
        groups.setdefault((case["group"], case["condition"]), []).append(case)
    conditions = []
    for (group, label), records in groups.items():
        entry = {"group": group, "condition": label, "n": len(records),
                 "expected": sum(bool(r["matches_expectation"]) for r in records),
                 "configuration": records[0]["configuration"], "metrics": {}}
        for metric in METRICS:
            values = [r[metric] for r in records]
            entry["metrics"][metric] = {"median": statistics.median(values),
                                        "min": min(values), "max": max(values)}
        conditions.append(entry)
    return {"runs": len(cases), "expected_outcomes": sum(bool(c["matches_expectation"]) for c in cases),
            "unexpected_outcomes": sum(not c["matches_expectation"] for c in cases),
            "baseline_failures": sum(c["expected_failure"] and not c["passed"] for c in cases),
            "recovery_passes": sum(c["policy"] == "recover" and c["passed"] for c in cases),
            "conditions": conditions}


def metadata() -> dict:
    def git(*args):
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=5)
        return result.stdout.strip() if result.returncode == 0 else None
    return {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "platform": platform.platform(), "python": platform.python_version(),
            "revision": git("rev-parse", "HEAD"), "working_tree_modified": bool(git("status", "--porcelain")),
            "payload_bytes_per_worker": 32768,
            "method": "Interleaved repetitions; alternating condition order; medians with observed min/max.",
            "limits": "Generated 32 KiB file workload, instrumented workers, two crash checkpoints, supervisor survives. CPU measurements exclude worker CPU. Charts include startup, IPC, file I/O, and trace overhead. Throughput comparisons use healthy runs only."}


def export_figures(folder: Path, analysis: dict) -> list[str]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return []
    figures = folder / "figures"
    figures.mkdir(exist_ok=True)
    plots = [("Demand", "wall_ms", "Completion time (ms)", "demand"),
             ("Concurrency", "jobs_per_second", "Completed jobs / second", "concurrency"),
             ("Failure count", "leaked", "Lost processing slots", "failures"),
             ("Crash checkpoint", "mean_recovery_ms", "Recovery delay (ms)", "checkpoints"),
             ("Exit monitoring", "mean_recovery_ms", "Recovery delay (ms)", "monitoring"),
             ("Exit monitoring", "supervisor_cpu_ms", "Supervisor CPU time (ms)", "monitor-cpu")]
    files = []
    with plt.rc_context({"font.size": 12, "axes.spines.top": False, "axes.spines.right": False,
                         "svg.fonttype": "none", "axes.titleweight": "bold"}):
        for group, metric, label, stem in plots:
            rows = [row for row in analysis["conditions"] if row["group"] == group]
            if not rows:
                continue
            medians = [r["metrics"][metric]["median"] for r in rows]
            errors = [[m - r["metrics"][metric]["min"] for m, r in zip(medians, rows)],
                      [r["metrics"][metric]["max"] - m for m, r in zip(medians, rows)]]
            fig, ax = plt.subplots(figsize=(max(6.4, len(rows) * 1.05), 4.2), layout="constrained")
            ax.bar(range(len(rows)), medians, color=["#416b9f" if r["configuration"]["policy"] == "naive" else "#158077" for r in rows],
                   yerr=errors, capsize=4, error_kw={"elinewidth": 1})
            ax.set_xticks(range(len(rows)), [r["condition"] for r in rows], rotation=25 if len(rows) > 4 else 0,
                          ha="right" if len(rows) > 4 else "center")
            ax.set_ylabel(label)
            ax.set_title(group + " · median and observed range")
            ax.set_ylim(bottom=0)
            ax.grid(axis="y", alpha=0.18)
            ax.set_axisbelow(True)
            fig.supxlabel(f"Md Tanjil Rahman · {rows[0]['n']} repetition(s) per condition", fontsize=11)
            for extension in ("svg", "png"):
                name = f"figures/{stem}.{extension}"
                fig.savefig(folder / name, dpi=160)
                files.append(name)
            plt.close(fig)
    return files


def write_analysis(folder: Path, cases: list[dict], *, figures: bool = True) -> dict:
    analysis = summarize(cases)
    analysis["environment"] = metadata()
    analysis["figures"] = export_figures(folder, analysis) if figures else []
    (folder / "analysis.json").write_text(json.dumps(analysis, indent=2), encoding="utf-8")
    columns = ("group", "condition", "repeat", "policy", "monitor", "fault", "jobs", "slots",
               "requested_victims", "faults_injected", "poll_ms", "passed", "expected_failure",
               "matches_expectation", "resource_stalled", "timed_out", *METRICS)
    with (folder / "results.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for case in cases:
            record = {key: case.get(key) for key in columns}
            record["poll_ms"] = case["configuration"]["poll_ms"]
            writer.writerow(record)
    summary_columns = ["group", "condition", "n", "expected"]
    summary_columns += [f"{metric}_{stat}" for metric in METRICS for stat in ("median", "min", "max")]
    with (folder / "summary.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=summary_columns)
        writer.writeheader()
        for row in analysis["conditions"]:
            record = {key: row[key] for key in ("group", "condition", "n", "expected")}
            record.update({f"{metric}_{stat}": value for metric, stats in row["metrics"].items() for stat, value in stats.items()})
            writer.writerow(record)
    rows = "".join(f"<tr><td>{html.escape(r['group'])}</td><td>{html.escape(r['condition'])}</td>"
                   f"<td>{r['n']}</td><td>{r['expected']}/{r['n']}</td>"
                   f"<td>{r['metrics']['wall_ms']['median']:.3f}</td>"
                   f"<td>{r['metrics']['mean_recovery_ms']['median']:.3f}</td>"
                   f"<td>{r['metrics']['supervisor_cpu_ms']['median']:.3f}</td></tr>"
                   for r in analysis["conditions"])
    images = "".join(f'<figure><img src="{name}" alt="{html.escape(Path(name).stem)} experiment chart">'
                     f'<figcaption><a href="{name}">Download SVG</a></figcaption></figure>'
                     for name in analysis["figures"] if name.endswith(".svg"))
    page = f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CrashProbe · Experiment analysis</title><style>*{{box-sizing:border-box}}body{{font:18px/1.7 system-ui;color:#163047;margin:40px auto;padding:0 28px;max-width:1200px}}h1{{font-size:clamp(32px,4.5vw,44px);line-height:1.2;letter-spacing:-1px}}h2{{font-size:26px}}p{{max-width:88ch;overflow-wrap:anywhere}}table{{border-collapse:collapse;width:100%;min-width:850px;font-size:16px}}td,th{{text-align:left;padding:15px 12px;border-bottom:1px solid #d6e1e9}}th{{font-weight:600}}.scroll{{overflow:auto}}img{{max-width:100%;height:auto}}figure{{margin:32px 0}}figcaption{{font-size:15px}}a{{display:inline-flex;align-items:center;min-height:48px;padding:8px 12px;color:#087b70;border:1px solid #bbd8d3;border-radius:7px;text-decoration:none}}a:hover{{background:#edf5f4}}a:focus-visible{{outline:3px solid #158077;outline-offset:3px}}.downloads{{display:flex;gap:12px;flex-wrap:wrap;margin:24px 0}}.note{{padding:22px;background:#edf5f4;border-left:4px solid #158077;border-radius:5px}}@media(max-width:600px){{body{{margin:24px auto;padding:0 18px}}.note{{padding:18px}}}}</style>
<p>Md Tanjil Rahman</p><h1>CrashProbe experiment analysis</h1>
<p>{analysis['runs']} runs · {analysis['expected_outcomes']} expected outcomes · {analysis['unexpected_outcomes']} unexpected outcomes.</p>
<div class="note">Intentional naive-policy failures are expected findings. Timeouts and unexpected worker errors are not accepted as proof of resource exhaustion. Bars show medians; whiskers show the observed minimum and maximum, not confidence intervals.</div>
<nav class="downloads" aria-label="Download results"><a href="results.csv">Per-run CSV</a><a href="summary.csv">Summary CSV</a><a href="analysis.json">Analysis JSON</a><a href="report.html">Execution traces</a></nav>
<div class="scroll"><table><thead><tr><th>Experiment</th><th>Condition</th><th>Runs</th><th>Expected</th><th>Wall median (ms)</th><th>Recovery median (ms)</th><th>Supervisor CPU median (ms)</th></tr></thead><tbody>{rows}</tbody></table></div>
{images}<h2>Method and scope</h2><p>{html.escape(analysis['environment']['method'])}</p><p>{html.escape(analysis['environment']['limits'])}</p>
<p>Source revision: {html.escape(analysis['environment']['revision'] or 'unavailable')}; modified working tree: {analysis['environment']['working_tree_modified']}.</p>
<p>Generated at {html.escape(analysis['environment']['generated_at'])}. Platform: {html.escape(analysis['environment']['platform'])}.</p></html>'''
    (folder / "analysis.html").write_text(page, encoding="utf-8")
    return analysis


def execute_plan(folder: Path, plan: list[tuple[Condition, int]], *,
                 cancel=None, on_progress=None, on_result=None, figures=True) -> tuple[list[dict], dict]:
    cases = []
    for index, (condition, repeat) in enumerate(plan):
        result = run_case(folder, f"{index + 1:03d}-r{repeat + 1}", **asdict(condition.config),
                          cancel=cancel, on_progress=on_progress)
        annotate(result, condition, repeat)
        cases.append(result)
        if on_result:
            on_result(result)
    write_report(folder, cases, "Recorded executions from a controlled experiment plan. Intentional naive-policy failures are expected findings.")
    return cases, write_analysis(folder, cases, figures=figures)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("suite",))
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--no-figures", action="store_true")
    args = parser.parse_args()
    try:
        plan = build_plan(args.mode, Configuration(), args.repeats)
    except ValueError as error:
        parser.error(str(error))
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = args.output or ROOT / "runs" / f"suite-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    _, analysis = execute_plan(folder, plan, cancel=threading.Event(), figures=not args.no_figures)
    print(f"{analysis['runs']} runs; {analysis['unexpected_outcomes']} unexpected outcomes")
    print(f"Analysis: {folder / 'analysis.html'}")
    return 1 if analysis["unexpected_outcomes"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
