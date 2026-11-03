# 3-minute demo script

## Before you record (5 minutes)

Open these five tabs in Chrome, in this order, and hard-refresh each one (Cmd+Shift+R):

1. `docs/cover.jpg` from the repo (or just the image file on your computer) — the title card
2. https://aleksanderstevens191-sudo.github.io/Flatline/ — the 3D scene
3. https://aleksanderstevens191-sudo.github.io/Flatline/runs/20261103-194306-nlr.html — the run report
4. https://aleksanderstevens191-sudo.github.io/Flatline/runs/20261103-194306-nlr-replay.html — the replay
5. https://aleksanderstevens191-sudo.github.io/Flatline/ again, scrolled down to the "20 more live runs" table

Make the browser full screen (Ctrl+Cmd+F), hide the bookmarks bar, close notifications. Record with Cmd+Shift+5
(Record Entire Screen, microphone on). Speak at a normal pace; the words below run about 2:45.
Upload to YouTube as **Unlisted** so the link works for judges.

## The script

**0:00 – 0:04 · Tab 1, cover image.** Say nothing, or just: "Flatline."

**0:04 – 0:30 · Tab 2, the 3D scene, on "Uncontrolled".** Reload the page so the camera walks up the aisle.
> "Everything here was built during this hackathon. When thousands of GPUs train a model together, they all
> speed up and slow down at the same moment. This is real data: 64 H100s training Llama-2-70B, measured by
> NREL, scaled to a 16,000-GPU site. That coral line is the power, swinging 2.7 megawatts every ten seconds,
> and it goes straight out onto the grid. Utilities now require new AI campuses to prove they can control
> this. Microsoft, OpenAI and NVIDIA described the problem last year, and released no tool."

**0:30 – 0:45 · Still tab 2. Click "With Flatline".** Point at the glass wall and the green line.
> "This is Flatline switched on. The GPUs still draw exactly the same power inside the hall. The glass wall is
> the controller, a battery and a supercapacitor, and what leaves it for the grid is calm. It passes every
> limit the utility set."

**0:45 – 1:05 · Tab 3, the report. Scroll to "Spec, as read by muse-spark-1.3".**
> "Here's how it works. You give Flatline the utility's requirements in plain English. Muse Spark turns them
> into exact limits and quotes the sentence each number came from: two percent of capacity per second, half a
> percent oscillation between 0.1 and 20 hertz."

**1:05 – 1:50 · Tab 4, the replay. Press Play.** Let it run through the eight attempts.
> "Then Muse Wonder writes the controller itself, as Python code, and picks the battery and supercapacitor
> sizes. A simulator runs it on the real trace, and only that simulator can say pass. Muse Spark looks at the
> plots, the way an engineer would, and explains what failed. On the third attempt it spots that the grid
> snaps back whenever storage runs out. Wonder rewrites. By the fourth attempt it passes, and then it keeps going to make it cheaper: it
> learned to read the job scheduler and start ramping before a job begins, and it shrank the battery from 900
> to 300 kilowatt-hours."
Stop on the final frame that says PASS.

**1:50 – 2:15 · Tab 3, the report. Scroll to the four cards at the top, then the waveform chart.**
> "Here's what that's worth. The standard fix, a GPU power floor, burns 14 percent of all the site's energy:
> 870 thousand dollars a year. The best of 500 tuned classical designs needs a battery eight times bigger:
> 291 thousand. Flatline's design passes for 86 thousand dollars a year, and that run cost 91 cents of API
> credit."

**2:15 – 2:45 · Tab 5, the "20 more live runs" section.**
> "One run can be luck, so we ran it 20 more times: a second real workload, Stable Diffusion, a stricter
> spec, and Muse Wonder against Muse Spark as the designer. It passed in 16 of 20 and beat the best classical
> design in 14. On Stable Diffusion under the strict spec, no classical design and no power floor can meet the
> limits at all, and Flatline passed every time. We also report what didn't help: the vision critic showed no
> clear benefit in this sample."

**2:45 – 3:00 · Stay on tab 5, or switch to the GitHub repo.**
> "Muse Code built three features of this project, including a review that found and fixed four bugs in my
> simulator. Everything is open source, on Meta's Muse models. This is Flatline."

## X post (for the Most Viral bonus; post Nov 4 and paste the link in the submission form)

AI training makes 16,000 GPUs surge and stall together every 10 seconds. To the grid that's a 2.7 MW square
wave, and utilities are starting to say no.

I built Flatline for the Meta hackathon: Muse Wonder writes the controller that flattens it, a simulator
checks it against the utility's limits, and Muse Spark looks at the plots and tells it what to fix.

Passed 16 of 20 live runs. Real NREL data. Open source.
[video] https://aleksanderstevens191-sudo.github.io/Flatline/

Attach the video. If you post without it, the site link shows the cover image as its preview card.
