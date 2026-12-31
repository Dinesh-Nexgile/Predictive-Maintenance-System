"""Read-only DR-04 replay on a separate seed with operator-registered artifacts."""

import argparse
import json
from pathlib import Path

import numpy as np
from aimi.core import db
from aimi.ml import artifacts, comparison, data, explanations, features, scoring
from aimi.pm import runtime
from threadpoolctl import threadpool_limits


def observed(profile, h, at):
    offset = 2 if h["altitude"] else 0
    signals = [
        {
            **s,
            "component_signal_id": s["code"],
            **{k: s[k] + offset for k in ("low", "high", "threshold")},
        }
        for s in profile["signals"]
    ]
    rows = []
    for i in range(at - 71, at + 1):
        context = {
            "state": "steady",
            "epoch": 1,
            "ambient": float(h["ambient"][i]),
            "load": "high" if h["load"][i] else "low",
            "environment": "high_altitude" if offset else "standard",
        }
        for j, s in enumerate(signals):
            rows.append(
                {
                    "id": i * 3 + j,
                    "component_signal_id": s["code"],
                    "unit": s["unit"],
                    "value": h["raw"][i, j],
                    "usage_reading": h["usage"][i],
                    "observed_at": i,
                    "received_at": i,
                    "context": context,
                }
            )
    return features.build(rows, signals, cutoff=at, epoch=1, revision=profile["revision"]), signals


def replay(parent, models, meta):
    code = parent["profile"]
    source = {**parent, "offset": 0, "short": False, "perturbation": "none"}
    history = data.history(source)
    cache, count = data.checkpoints(source, history)
    source["count"] = count
    scores = scoring.model_scores(models, cache["x"])
    decision = scoring.sequences([source], cache, scores, meta["policy"])
    indices = np.flatnonzero(decision["eligible"])
    record = {
        "profile": code,
        "days": parent["days"],
        "driver": data.DRIVERS[parent["role"]],
        "confirmed": bool(decision["known"].any()),
        "selected": False,
    }
    if not len(indices):
        return {**record, "reason": "no supported confirmation"}
    ix = int(indices[0])
    at = int(cache["index"][ix])
    inputs, signals = observed(data.PROFILES[code], history, at)
    x = inputs["x"]
    np.testing.assert_array_equal(x, cache["x"][ix])
    novelty, vector = explanations.detector(models, x)
    np.testing.assert_allclose(
        [novelty, *(vector[k] for k in data.DRIVERS)],
        [scores["novelty"][ix], *scores["scores"][ix]],
        rtol=0,
        atol=1e-9,
    )
    winner = max(vector, key=vector.get)
    packet = {
        "formula": {
            "hours": comparison.formula(history, np.array([at]), code)[0],
            "signal_id": None,
        },
        "channels": [{"signal_id": s["code"]} for s in signals],
        "usage": float(x[-1]),
        "profile": code,
        "cutoff": at,
    }
    result = {"problem_class": winner, "method": "formula", "consumed": 0}
    runtime._life(packet, result, models, meta, x, inputs)
    if "diagnostic" in result:
        np.testing.assert_allclose(result["diagnostic"], scores["point"][ix], rtol=0, atol=1e-9)
    impacts, ranking = explanations.explain(
        inputs,
        signals,
        meta["references"][code],
        models,
        meta["policy"],
        novelty=novelty,
        winner=winner,
        score=vector[winner],
        point=result.get("diagnostic"),
    )
    if len(impacts) != len(signals) or len(ranking["novelty"]) != len(signals):
        raise ValueError("incomplete sensitivity replay")
    return {
        **record,
        "winner": winner,
        "selected": result["method"] == "model",
        "hours": result.get("hours"),
        "reason": result.get("reason"),
        "ranking": ranking,
    }


def check(home, seed, replay_seed):
    home = home.absolute()
    path = home / "aimi.db"
    if not path.is_file():
        raise ValueError("initialize the catalogue and register a candidate first")
    with db.connect(path) as c:
        c.exec_driver_sql("PRAGMA query_only=ON")
        c.exec_driver_sql("BEGIN")
        versions = c.exec_driver_sql("SELECT * FROM pm_model_version").all()
    if replay_seed in {json.loads(r.training_json)["seed"] for r in versions}:
        raise ValueError("use a separate replay seed")
    releases = {
        json.loads(r.training_json)["code"]: r
        for r in versions
        if json.loads(r.training_json)["seed"] == seed
    }
    if len(releases) != 20:
        raise ValueError("expected all 20 outcomes")
    eligible = {k: artifacts.load(home, r) for k, r in releases.items() if r.targets_met}
    records = []
    seen = set()
    profile_campaign = any("score_hours" in meta["policy"] for _, meta, _ in eligible.values())
    with threadpool_limits(limits=1):
        for parent in data.plan(replay_seed, profile_campaign=profile_campaign):
            code = parent["profile"]
            key = (code, parent["days"], parent["role"])
            if (
                code in eligible
                and parent["split"] == "validation"
                and parent["role"]
                and key not in seen
            ):
                seen.add(key)
                models, meta, _ = eligible[code]
                records.append(replay(parent, models, meta))
    return {
        "seed": seed,
        "replay_seed": replay_seed,
        "qualified": sorted(eligible),
        "blocked": sorted(releases.keys() - eligible.keys()),
        "confirmations": sum(r["confirmed"] for r in records),
        "selected": sum(r["selected"] for r in records),
        "checks": records,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, default=Path("runtime"))
    parser.add_argument("--seed", type=int, default=731904)
    parser.add_argument("--replay-seed", type=int, default=831904)
    args = parser.parse_args()
    print(json.dumps(check(db.local_path(args.home), args.seed, args.replay_seed), allow_nan=False))
