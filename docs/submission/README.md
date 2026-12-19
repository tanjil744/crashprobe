# CrashProbe submission

**Md Tanjil Rahman**

Student ID 2121305042

- [Technical report for submission (PDF)](CrashProbe_Technical_Report.pdf)
- [Editable report (Word)](CrashProbe_Technical_Report.docx)
- [Read the report on GitHub (Markdown)](CrashProbe_Technical_Report.md)
- [Original architecture diagram](architecture.png), also included on page 2 of the Word and PDF reports
- [GitHub profile](https://github.com/tanjil744).
- [Project repository](https://github.com/tanjil744/crashprobe).

I used the STAR format (Situation, Task, Action and Result) to explain five challenges I faced. The report also includes the results of my experiments and the commands for repeating them.

## Measurement evidence

The `evidence/` directory preserves unchanged copies of `analysis.json`, `results.csv`, and `summary.csv` from the completed local `runs/full-evaluation/` evaluation.

- Source revision: `d521f457329ad67b031ac45faf588d08de9e36f8`, recorded with a clean working tree.
- Generated: `2026-12-19T17:26:47.601432+00:00`.
- 21 conditions, ten repetitions each: 210 runs, 210 expected outcomes, zero unexpected outcomes.
- 170 recovery-policy passes, ten healthy naive-policy passes, and 30 expected naive-policy failures.

The interface was subsequently revised at `d6fe261c38ac03b35225599d686106379ae8f216`. The report distinguishes that version from the measured source revision. These files are recorded results; they are not regenerated during ordinary test runs. Original traces and generated payloads remain excluded from Git and can be recreated using the documented suite command.

The repository is private. Give the reviewer access before submitting its link.
