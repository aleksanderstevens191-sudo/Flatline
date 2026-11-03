# 3-minute demo script

Record your screen with the latest live `report.html` open in one tab and a terminal in another.
Speak the lines in quotes. Times are targets, not limits; stay under 3:00.

**0:00–0:03 — Title card:** `docs/cover.jpg` (generated with Muse Image), no voice.

**0:03–0:20 — The problem (README figure on screen)**
"Everything you'll see was built during this hackathon. This is real power data: 64 H100s training Llama-2-70B, measured by NREL. Every node swings in perfect
lockstep. Scaled to a 16,000-GPU cluster, the grid sees a 2.7-megawatt square wave every ten seconds, and an
eight-megawatt step when the job starts. Utilities now require new AI campuses to prove they can control this.
Microsoft, OpenAI and NVIDIA described the problem last year, and nobody released a tool."

**0:20–0:45 — The input (report: "Spec, as read by Muse Spark")**
"Flatline takes the utility's requirements as plain English. Muse Spark turns them into exact limits and
quotes the sentence each number came from. Two percent of nameplate per second. Half a percent RMS between
0.1 and 20 hertz."

**0:45–1:05 — What exists today (report: the four cards)**
"Without control, it fails every check. The standard fix is a GPU power floor. It passes the grid checks but
burns 14 percent of all the energy the site uses, 870 thousand dollars a year. A tuned classical controller,
best of 500 designs, needs a battery the size of a building."

**1:05–2:05 — The agent (screen-record the Replay page for the default run; press Play)**
"Muse Wonder writes a controller from scratch, in Python, along with the storage it needs. A deterministic
verifier simulates it on the measured trace. Then Muse Spark actually looks at the plots: here it reads the
spectrum and says what is failing and why. Wonder rewrites." Open iteration 1 critique, then the best
iteration rationale. "By iteration 8 it found what grid search never could: it uses the scheduler's
announcement of the job start to ramp up early, so it needs a fraction of the storage."

**2:05–2:35 — The result (report: waveform chart, zoom on a training minute; spectrum)**
"Before, after. The square wave becomes a gentle line. In the regulated band, the power is down by orders of
magnitude. It passes every limit for 86 thousand dollars a year: three and a half times cheaper than the best classical design, with a battery an eighth of the size."

**2:35–2:55 — Why it holds up (README "What is measured and what is assumed")**
"We ran it 20 more times: it passed in 16 and beat classical in 14, and where no classical design can pass at all, it passed every time. Only the verifier can say pass. The model never sees future demand. Every number is in the run file, and the
whole thing cost under a dollar of API credit to run. Change the spec and it redesigns." Show the index page: the
strict weak-grid spec, where the power floor fails outright, passes at $178k/yr vs $301k classical.

**2:55–3:00**
"Flatline. Open source, on Meta's Muse models."

Numbers are from the live run 20261103-194306-nlr (8 iterations, $0.91 of API credit).

## X post (for the Most Viral bonus, post Nov 4 and submit the link)

AI training makes 16,000 GPUs spike and drop together every 10 seconds. To the grid, that's a 2.7 MW square
wave, and utilities are starting to say no.

I built Flatline for @Meta's hackathon: Muse Wonder writes the controller that flattens it, a simulator checks
it against the utility's limits, and Muse Spark *looks at the plots* and tells it what to fix.

Real NREL data. Open source. [video] [repo]

Attach `docs/cover.jpg` if you post without the video; the site link also shows it as the preview card.
