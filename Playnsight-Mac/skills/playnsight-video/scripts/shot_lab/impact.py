"""Rank ball turns in the upper half of the fixed 1080p camera view.

Input audio times are recording peaks (seconds), not propagation-adjusted.
Keep missing or competing evidence explicit. No score or shot labels required.
"""
import math
import numpy as np


def choose_far_turn(anchor, traces, timestamps, centers, activity, audio, *, serve=False, extended=False):
    """Return a candidate and its cues or None. Coordinates use source pixels."""
    if not len(timestamps) == len(centers) == len(activity) or not timestamps:
        raise ValueError("inconsistent frame data")
    candidates = []
    motion = np.asarray(activity)
    for q, i, x, y, vx, vy, ux, uy in traces:
        if not 0 <= i < len(timestamps):
            raise ValueError("invalid frame index")
        t = timestamps[i]
        dt = abs(t - anchor)
        reach = abs(x - centers[i])
        if dt > (1.28 if extended else .68) or reach > 106:
            continue
        # A fast continuous pass in the same direction or a bounce on the floor
        # is not sufficient evidence of racket contact.
        incoming, outgoing = math.hypot(vx, vy), math.hypot(ux, uy)
        if q < .37 or incoming > 5 or outgoing < .8:
            continue
        if serve:
            if y > 474 or vy < .4 or uy > vy or abs(vx) > 2.2:
                continue
        elif y > 534 or y < 390 or uy > 1.1 or (y > 528 and vy > 3 and abs(vx - ux) < 1):
            continue
        if incoming > 2.5 and vx * ux + vy * uy > .94 * incoming * outgoing:
            continue
        has_audio = any(.005 <= peak - t <= .14 for peak in audio)
        local = max(motion[max(0, i-3):i+6])
        moves = bool(local > max(.22, np.percentile(motion, 65)))
        strong_change = incoming <= 2.8 and (serve or uy < -.7) and outgoing >= 1.5
        score = (q + .12 * has_audio + .06 * moves + .13 * strong_change
                 - .14 * (reach > 65) - .13 * (reach < 9 and not serve)
                 - .13 * (incoming > 3.3) - .11 * (not serve and uy > .4)
                 - (.03 if extended else .14) * dt)
        if score < .62 or (q < .50 and not (has_audio or moves)):
            continue
        cues = ["軌道変化"] + (["音"] if has_audio else []) + (["動作"] if moves else [])
        candidates.append(dict(time=t, hit=i, x=x, y=y, dx=x-centers[i], score=round(score,4),
                               cues="・".join(cues), quality=q))
    candidates.sort(key=lambda a: -a["score"])
    if not candidates:
        return None
    top = candidates[0]
    if any(abs(a["time"] - top["time"]) > .1 and top["score"] - a["score"] < .075
           for a in candidates[1:]):
        return None
    return top

