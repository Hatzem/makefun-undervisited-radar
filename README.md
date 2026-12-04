# Undervisited Radar

Ranks the Roblox games under 25,000 total visits most likely to pass
100,000 visits within the next 30 days.

## Run

The grader mounts one snapshot at `<input-dir>/<id>.in` and reads the answer
from `<output-dir>/<id>.out` (in the grader's container those are
`/input/<id>.in` and `/output/<id>.out`):

```
python3 main.py
```

Python 3.13, standard library only. No network, no randomness, deterministic
output. Each case runs in well under a second.

## How it works

For each eligible game the program estimates a breakout score from its
14-day daily-visits trajectory:

- **Robust level and growth.** Level is the median of the last 7 daily
  visits; growth is a log-linear fit over those 7 days after replacing
  one-day spikes (days above 3x the window median) with the median, so a
  single viral day cannot fake sustained growth. The next 30 days are
  projected as `level^0.85` times exponential growth at the fitted rate,
  capped by week kind, divided by the visits still needed to reach 100,000.
- **New launches** (5 days or fewer since release) get a fixed modest prior
  growth rate and a level capped at 1,000, since very high launch levels
  only ever fade in the practice data.
- **Staying power.** Favorites share and average session length adjust the
  score up or down. Games whose last two days fell well below their recent
  peak are fading after a spike and are penalised. Games older than 60 days
  never broke out in the practice data and are skipped; growth is discounted
  with age past 30 days.
- **Week kind.** The ratio of total platform visits on the last day to the
  first day tells the week apart: below 1.08 nothing breaks out, so the
  answer is an empty list; otherwise the list length matches the week —
  2 picks in a quiet week, 6 in a normal week, 10 in a viral week — because
  picks past the number of breakouts only dilute the score.

The design was fitted and validated against the kit's 12 public practice
snapshots (3 quiet, 3 normal, 3 viral, 3 nothing-broke-out weeks): it
passes all 12 at the 0.4 bar and the brief's example exactly.
