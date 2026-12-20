# CrashProbe submission

**Md Tanjil Rahman**

Student ID 2121305042

- [Download the video demo with English captions (MP4, 3 min 10 sec)](https://github.com/tanjil744/crashprobe/raw/refs/heads/main/docs/submission/CrashProbe_Presentation.mp4)
- [Technical report for submission (PDF)](CrashProbe_Technical_Report.pdf)
- [Editable report (Word)](CrashProbe_Technical_Report.docx)
- [Read the report on GitHub (Markdown)](CrashProbe_Technical_Report.md)
- [Original architecture diagram](architecture.png), also included on page 2 of the Word and PDF reports
- [GitHub profile](https://github.com/tanjil744).
- [Project repository](https://github.com/tanjil744/crashprobe).

I describe five challenges I faced, what I did about each one and how I checked the results. The report also includes the commands for repeating my experiments.

## Measurement evidence

The `evidence/` directory preserves unchanged copies of `analysis.json`, `results.csv`, and `summary.csv` from the completed local `runs/full-evaluation/` evaluation.

- Source revision: `d521f457329ad67b031ac45faf588d08de9e36f8`, recorded with a clean working tree.
- Generated: `2026-12-19T17:26:47.601432+00:00`.
- 21 conditions, ten repetitions each: 210 runs, 210 expected outcomes, zero unexpected outcomes.
- 170 recovery-policy passes, ten healthy naive-policy passes, and 30 expected naive-policy failures.

The interface was subsequently revised at `d6fe261c38ac03b35225599d686106379ae8f216`. The report distinguishes that version from the measured source revision. These files are recorded results; they are not regenerated during ordinary test runs. Original traces and generated payloads remain excluded from Git and can be recreated using the documented suite command.

The repository and video are public.
