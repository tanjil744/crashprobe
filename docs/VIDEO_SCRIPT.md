# CrashProbe video script

**Md Tanjil Rahman** · Student ID 2121305042

Aim for four minutes. Read only the quoted paragraphs. The screen directions tell you when to click, where to point and when to give viewers a moment to read the result.

## Before recording

1. **Start the project.** If the dashboard is already running, open [CrashProbe](http://localhost:18925/). Otherwise, open Ubuntu in WSL, enter the project folder and run `make serve`. Leave the terminal open. Wait for **Ready to run locally**.
2. **Prepare three tabs in one browser window.** In tab 1, open **Run an experiment** and select **No crashes**. In tab 2, open [the exit handler in crashprobe.c](https://github.com/tanjil744/crashprobe/blob/d6fe261c38ac03b35225599d686106379ae8f216/src/crashprobe.c#L341-L361) while signed in, or use the local file in your editor. In tab 3, open the [report PDF](submission/CrashProbe_Technical_Report.pdf) on page 5. Zoom in so the two tables are easy to read.
3. **Set up the recording.** Capture the browser window in landscape at 1080p with your microphone on. If you use a webcam, keep the small camera view away from the controls and result cards. Put the script on your phone or a second screen. Record ten seconds and play it back to check your voice and the text size.
4. **Rehearse the reveal.** Pause on the identical job counts before pointing to the free slots. The runs finish quickly. Wait for the results, then scroll down to the comparison cards. If you see **Needs attention**, check the log before recording again.

## 0:00 to 0:18 | Ask the audience a question

**Show** the CrashProbe heading in tab 1 with **Available slots** set to 2. Add your name and student ID as a caption for the first five seconds.

> Hi, I’m Tanjil Rahman. Can a program lose half its capacity and still finish every remaining job? I built CrashProbe to see what happens when workers crash. Keep an eye on these two slots.

## 0:18 to 0:44 | Show a normal run

**Show** the **No crashes** preset. Point to 6 jobs, 2 slots and 0 workers to crash. Click **Run one experiment**. Under **Your results**, point to **Jobs finished** and the two available slots.

> I have six jobs waiting to run. Each job writes a small file, reads it back and checks the contents. A slot lets one worker do that work, so only two can work at once. Here, all six jobs finish and both slots are free again.

## 0:44 to 1:18 | Let viewers spot the missing slot

**Show** the setup again. Select **One crash**, then click **Compare recovery on / off**. Wait for both runs. Scroll to **Did recovery make a difference?** Point to **Jobs finished** on both cards. Pause for two seconds, then move to **Slots available at the end**.

> Now I’ll stop one worker just after it takes a slot. CrashProbe runs the same test twice, first with recovery off and then with it on. Both sides show five jobs finished. Did you catch the difference? Look at the available slots. On the left, only one is free. On the right, both are free.

## 1:18 to 1:56 | Make the failure visible

**Show** the setup again. Select **Two crashes** and click **Compare recovery on / off**. Scroll to the cards. Point to 0 of 6 under **Recovery off**, then 4 of 6 and 2 of 2 slots available under **Recovery on**.

> What happens if I stop both workers while they’re holding the only two slots? On the left, I’ve deliberately turned off cleanup after a crash. Both slots are lost. The four waiting jobs can’t start because nobody can return a slot. Now look at the right side. Recovery gives both slots back, so all four waiting jobs finish. The two crashed jobs aren’t restarted.

## 1:56 to 2:27 | Trace one worker

**Show** **Your results**. Under **Choose a run to inspect**, select **Recovery on · run 1**. Open **Show the detailed event log**. Follow worker 0 through **SIGKILL injected into this worker**, **Worker termination confirmed** and **Abandoned slot reclaimed**. Other workers’ entries may appear between them.

> Let’s follow worker zero. Here it takes a slot. I send a kill signal, and then the supervisor confirms that the worker has exited. This next line is the key. The supervisor takes back the abandoned slot, which means a waiting job can use it. That’s how the remaining work gets going again.

## 2:27 to 3:02 | Explain the code behind the result

**Show** tab 2. Point to `waitpid`, then `if (job->held)`, then `sem_post(&slots)` in `src/crashprobe.c`. Pause on each line as you explain it. Say “wait P I D” and “sem post”.

> Here’s how the C code handles that. Each worker runs in a Linux process. A separate thread watches for exits. Since a crashed worker can’t clean up after itself, I keep track of slot ownership in the supervisor. Here, wait P I D confirms the exit. I check whether the worker held a slot, then use sem post to make it available again.

## 3:02 to 3:40 | Show the measured improvement

**Show** tab 3, page 5 of the report. Point to the 210 runs and the baseline failures. In the second table, follow **Median delay (ms)** from **Poll every 50 ms** (49.499) to **Blocking wait** (2.540).

> I also wanted to know how quickly a slot comes back. I tested twenty-one setups ten times each. All two hundred and ten runs behaved as expected, including thirty deliberate failures with recovery off. In this comparison, checking every fifty milliseconds gave a median delay of about forty-nine and a half milliseconds. Waiting for an exit notification brought that down to about two and a half milliseconds on my machine.

## 3:40 to 4:00 | Answer the opening question

**Show** tab 1. Collapse the log and return to the two comparison cards. Hold them still for the last sentence. Put **github.com/tanjil744/crashprobe** on screen for the final three seconds.

> So yes, a program can lose half its capacity and still finish the remaining jobs. That’s why I check two things in CrashProbe. Did the waiting jobs finish? And did every slot come back? Thank you.

## Assemble the video

Use the screen recording as the main picture during the demo. If you film your introduction separately, cut from your face to the recording at 0:18 and keep narrating. Trim loading time and long silences, but leave the two-second pause before revealing the lost slot. Export one MP4 with the demo in the video itself. Play it back and check that the numbers are readable, the microphone is clear and the total length is between two and five minutes.
