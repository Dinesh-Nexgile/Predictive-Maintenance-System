"""Boundary-only detection state. The caller isolates component, epoch and release."""

from math import isfinite


def advance(
    previous,
    *,
    boundary,
    at,
    scores,
    novelty,
    known_cutoff,
    novelty_cutoff,
    joint,
    persistent,
    agreement=True,
):
    old = previous or {}
    if old and boundary <= old["boundary"]:
        return old
    if (
        not isfinite(novelty)
        or not all(isfinite(v) and 0 <= v <= 1 for v in scores.values())
        or abs(sum(scores.values()) - 1) > 1e-8
    ):
        raise ValueError("invalid detector output")
    winner = max(scores, key=scores.get)
    score = scores[winner]
    candidate = winner if winner != "normal" and score > known_cutoff else None
    same = candidate and candidate == old.get("candidate")
    streak = old["streak"] + 1 if same else int(bool(candidate))
    onset = old["onset"] if same else at if candidate else None
    known = old.get("known")
    confirmed_at = old.get("confirmed_at")
    known_onset = old.get("known_onset")
    below = old.get("below", 0) + 1 if not known or candidate != known else 0
    if streak >= 3 and agreement and candidate != known:
        known, known_onset, confirmed_at, below = candidate, onset, at, 0
    elif below >= 3:
        known = known_onset = confirmed_at = None
    novel = novelty > novelty_cutoff
    count = old.get("novel_streak", 0) + 1 if novel else 0
    supporting = (old.get("joint", []) + [bool(joint)])[-3:]
    times = (old.get("times", []) + [at])[-3:]
    quiet = 0 if novel else old.get("quiet", 0) + 1
    unknown_at = old.get("unknown_at")
    unknown_onset = old.get("unknown_onset")
    if known or quiet >= 3:
        unknown_at = unknown_onset = None
    elif unknown_at is None and count >= 3 and (persistent or sum(supporting) >= 2):
        unknown_at, unknown_onset = at, times[0]
    return {
        "boundary": boundary,
        "winner": winner,
        "score": score,
        "candidate": candidate,
        "streak": streak,
        "onset": onset,
        "known": known,
        "known_onset": known_onset,
        "confirmed_at": confirmed_at,
        "below": below,
        "review": bool(streak >= 3 and not agreement),
        "novel_streak": count,
        "joint": supporting,
        "times": times,
        "quiet": quiet,
        "unknown": unknown_at is not None,
        "unknown_at": unknown_at,
        "unknown_onset": unknown_onset,
    }
