#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to break out.

Reads one snapshot (JSON: {"snapshot_date": ..., "games": [...]}) from the
single *.in file in the input directory (MAKEFUN_INPUT_DIR, or /input in the
grader's container) and writes {"ranked": [...]} to the output directory
(MAKEFUN_OUTPUT_DIR, or /output in the grader's container), as
<id>.out with the input file's <id>.

Method (fitted and validated on the kit's 12 public practice snapshots):

* For each eligible game, take a robust recent level: the median of its last
  7 daily visits.  Estimate its daily growth rate with a log-linear fit over
  those 7 days after replacing one-day spikes (days above 3x the window
  median) with the median, so a single viral day cannot fake sustained
  growth.  Project the next 30 days as level^0.85 times exponential growth
  at the fitted rate, capped per week kind, and divide by the visits still
  needed to reach 100,000.
* New launches (5 days or fewer since release) have almost no history, so
  they get a fixed modest prior growth rate, a level taken from their
  nonzero days and capped at 1,000 (very high launch levels only ever fade),
  and the same staying-power adjustments as older games.
* Staying power adjusts the score: games whose visits became favorites more
  often, and with longer average sessions, keep growing longer.  Games whose
  last two days fell well below their recent peak are fading after a spike
  and are penalised.  Games older than 60 days never break out in the
  practice data, and older games have less runway left, so growth is
  discounted with age past 30 days.
* The kind of week is read from the platform itself: the ratio of total
  visits on the last day to the first day across all games.  A ratio below
  1.08 means a week where nothing breaks out, so the answer is empty.
  Otherwise the list length matches how many breakouts the week kind
  carries: 2 picks in a quiet week, 6 in a normal week, 10 in a viral week,
  because extra picks past the number of breakouts only dilute the score.

Standard library only, deterministic (ties broken by game id), no network.
"""

import glob
import json
import math
import os
import statistics

INPUT_DIR = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
OUTPUT_DIR = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")

# A game needs this many total visits to break out.
BREAKOUT_VISITS = 100000
# Only games below this many visits are eligible.
ELIGIBLE_VISITS = 25000
# No game older than this ever broke out in the practice snapshots.
MAX_AGE_DAYS = 60
# A launch is "new" when it has this many days of history or fewer.
NEW_LAUNCH_DAYS = 5
# New launches: fixed prior daily growth rate and level cap.
NEW_GROWTH = 0.03
NEW_LEVEL_CAP = 1000.0
# Growth-rate caps by week kind (quiet / normal / viral).
GROWTH_CAPS = (0.10, 0.15, 0.18)
# Week-kind boundaries on the platform drift ratio.
DRIFT_EMPTY_BELOW = 1.08
DRIFT_QUIET_BELOW = 1.30
DRIFT_NORMAL_BELOW = 1.70
# List lengths by week kind (quiet / normal / viral).
LIST_LENGTHS = (2, 6, 10)
# Level enters the projection compressed: high levels saturate.
LEVEL_POWER = 0.85
# Spike days above this multiple of the window median are replaced by it.
SPIKE_MULTIPLE = 3.0
# Recency gate: last-two-days median below this share of the recent peak
# means the game is fading after a spike.
RECENCY_THRESHOLD = 0.6
RECENCY_PENALTY = 0.4
# Staying-power adjustments.
FAVORITE_WEIGHT = 3.0
FAVORITE_CENTER = 0.05
SESSION_WEIGHT = 0.3
SESSION_CENTER = 13.0
# Growth runway discounts past this age.
AGE_DISCOUNT_START = 30
AGE_DISCOUNT_RATE = 0.01
# Projection horizon in days.
HORIZON = 30


def median(values):
    return statistics.median(values) if values else 0.0


def robust_slope_level(daily):
    """Log-linear daily growth rate and robust level over the last 7 days.

    Spike days are replaced by the window median before fitting, so a
    one-day jump cannot masquerade as sustained growth.  Returns
    (slope_per_day, level).  A window of all zeros yields slope 0 and the
    median of the nonzero days as the level.
    """
    window = daily[-7:]
    med = median(window)
    if med <= 0:
        nonzero = [v for v in daily if v > 0]
        return 0.0, median(nonzero)
    cleaned = [med if v > SPIKE_MULTIPLE * med else v for v in window]
    points = [(k, math.log(v)) for k, v in enumerate(cleaned) if v > 0]
    if len(points) < 2:
        return 0.0, med
    n = len(points)
    mean_x = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mean_x) ** 2 for p in points)
    if sxx <= 0:
        return 0.0, med
    slope = sum((p[0] - mean_x) * (p[1] - mean_y) for p in points) / sxx
    return slope, med


def recency_ratio(daily):
    """Median of the last 2 days over the max of the last 4 days.

    Near 1 for a game holding or rising; well below 1 for a game fading
    after a spike.
    """
    if not daily:
        return 1.0
    tail = daily[-4:]
    peak = max(tail)
    if peak <= 0:
        return 1.0
    return median(daily[-2:]) / peak


def clamp(value, low, high):
    return low if value < low else high if value > high else value


def score_game(game, growth_cap):
    """Breakout score for one eligible game, or None to skip it."""
    visits = game.get("visits", 0)
    if visits >= ELIGIBLE_VISITS:
        return None
    days = game.get("days_since_release", 0)
    if days > MAX_AGE_DAYS or days < 1:
        return None
    daily = game.get("daily_visits") or []
    if not daily:
        return None

    if days <= NEW_LAUNCH_DAYS:
        nonzero = [v for v in daily if v > 0]
        level = median(nonzero)
        if level <= 0:
            return None
        level = min(level, NEW_LEVEL_CAP)
        slope = NEW_GROWTH
    else:
        slope, level = robust_slope_level(daily)
        if level <= 0:
            return None

    growth = min(max(slope, 0.0), growth_cap)
    # Projected visits over the next 30 days at the (capped) growth rate.
    projected = (level ** LEVEL_POWER) * sum(
        math.exp(growth * t) for t in range(1, HORIZON + 1)
    )
    score = projected / (BREAKOUT_VISITS - visits)

    # Fading after a spike: the recent peak is already behind it.
    if recency_ratio(daily) < RECENCY_THRESHOLD:
        score *= RECENCY_PENALTY

    # Staying power: favorites share and session length.
    favorites = game.get("favorites", 0)
    fav_ratio = favorites / visits if visits > 0 else 0.0
    score *= clamp(1.0 + FAVORITE_WEIGHT * (fav_ratio - FAVORITE_CENTER),
                   0.4, 1.6)
    session = game.get("avg_session_min", 0.0) or 0.0
    score *= clamp(1.0 + SESSION_WEIGHT * (session - SESSION_CENTER) / 10.0,
                   0.5, 1.5)

    # Older games have less growth runway left.
    if days > AGE_DISCOUNT_START:
        score *= math.exp(-AGE_DISCOUNT_RATE * (days - AGE_DISCOUNT_START))

    return score


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    if not games:
        return []

    # Platform drift: total visits on the last day over the first day.
    first_total = sum((g.get("daily_visits") or [0])[0] for g in games)
    last_total = sum((g.get("daily_visits") or [0])[-1] for g in games)
    drift = last_total / first_total if first_total > 0 else 0.0

    if drift < DRIFT_EMPTY_BELOW:
        # A week where nothing breaks out: an empty list is the only
        # answer that scores.
        return []
    if drift < DRIFT_QUIET_BELOW:
        kind = 0
    elif drift < DRIFT_NORMAL_BELOW:
        kind = 1
    else:
        kind = 2

    growth_cap = GROWTH_CAPS[kind]
    scored = []
    for game in games:
        score = score_game(game, growth_cap)
        if score is not None and score > 0:
            scored.append((score, game["id"]))
    # Likeliest first; game id breaks ties deterministically.
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [game_id for _, game_id in scored[:LIST_LENGTHS[kind]]]


def find_input():
    """The single *.in file the grader mounts in the input directory."""
    for directory in (INPUT_DIR, "input", "."):
        paths = sorted(glob.glob(os.path.join(directory, "*.in")))
        if paths:
            return paths[0]
    return None


def main():
    input_path = find_input()
    case_id = "answer"
    snapshot = {"games": []}
    if input_path:
        case_id = os.path.splitext(os.path.basename(input_path))[0]
        with open(input_path, "r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
    ranked = rank_snapshot(snapshot)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_path = os.path.join(OUTPUT_DIR, case_id + ".out")
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump({"ranked": ranked}, handle)
        handle.write("\n")


if __name__ == "__main__":
    main()
