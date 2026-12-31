"""Causal decision service. Prepare costly inference on a read snapshot, commit all evidence together."""

import json
from uuid import uuid4

from aimi.ml import artifacts

from . import demo_mode
from .catalogue import canonical
from .registry import home


def _version(c, p):
    return c.exec_driver_sql(
        """SELECT * FROM pm_model_version WHERE status='active'
        AND component_type_id=? AND profile_id=?""",
        (p["component_type_id"], p["profile_id"]),
    ).first()


def _last(c, cid):
    row = c.exec_driver_sql(
        """SELECT id,explanation_json,inputs_json FROM pm_model_result
        WHERE component_id=? AND backup_reason IS NOT 'earlier_observation'
        ORDER BY assessed_at DESC,rowid DESC LIMIT 1""",
        (cid,),
    ).first()
    if row:
        return row.id, json.loads(row.explanation_json or "{}"), json.loads(row.inputs_json)
    return None, {}, {}


def prime(c, frames):
    selection = demo_mode.selected(c)
    if (
        selection[0] == "synthetic_fallback"
        or not c.exec_driver_sql(
            "SELECT 1 FROM pm_model_version WHERE status='active' LIMIT 1"
        ).first()
    ):
        return
    previous = {}
    releases = {}
    for _, packets in frames:
        for p in packets:
            if p.get("historical"):
                continue
            v = _version(c, p)
            if v:
                cid = p["component_id"]
                prior = previous.get(cid) or _last(c, cid)
                result = _assess(c, p, v, prior, selection, releases=releases)
                p["_prepared"] = (v.id, v.activated_at, prior[0], selection, result)
                # An older slice has its own audit row but cannot rewind the serving checkpoint.
                if result[0]["reason"] != "earlier_observation":
                    previous[cid] = (result[0]["model_result_id"], *result[:2])


def decide(c, packet):
    selection = demo_mode.selected(c)
    v = None if selection[0] == "synthetic_fallback" else _version(c, packet)
    cid = packet["component_id"]
    prior = _last(c, cid) if v else (None, {}, {})
    ready = packet.pop("_prepared", None)
    reuse = v and ready and ready[:4] == (v.id, v.activated_at, prior[0], selection)
    if reuse and ready[4][2]:
        try:
            reuse = artifacts.fingerprint(home(c), ready[4][1]["bundle"]) == ready[4][2]
        except OSError, ValueError:
            reuse = False
    decision, inputs, _ = ready[4] if reuse else _assess(c, packet, v, prior, selection)
    c.exec_driver_sql(
        """INSERT INTO pm_model_result(id,component_id,assessed_at,method,backup_reason,
        model_version_id,score,remaining_early,remaining_expected,remaining_late,explanation_json,
        inputs_json,formula_json,problem_class,failure_mode_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            decision["model_result_id"],
            cid,
            packet["cutoff"],
            "model" if decision["origin"] == "model" else "formula",
            decision["reason"],
            v.id if v else None,
            decision.get("score"),
            *(decision["hours"] or (None, None, None)),
            canonical(decision),
            canonical(inputs),
            canonical(packet["formula"]),
            decision.get("problem_class"),
            decision.get("failure_mode_id"),
        ),
    )
    if decision.get("fault"):
        from aimi.core import history

        history.record(
            c,
            history.system(),
            "model.fallback",
            "model",
            v.id,
            after={"reason": decision["fault"]},
        )
    return decision


def _assess(c, p, v, prior, selection, *, releases=None):
    f = p["formula"]
    d = {
        "model_result_id": str(uuid4()),
        "method": "formula",
        "origin": "formula",
        "hours": f["hours"],
        "signal_id": f["signal_id"],
        "issued_at": p["cutoff"],
        "issued_usage": p["usage"],
        "consumed": 0 if p["usage"] is not None else None,
        "reason": "no_active_model",
        "warnings": [],
        "decision": "statistical" if p["statistical"] else "no_confirmation",
    }
    inputs = {
        k: p[k]
        for k in (
            "cutoff",
            "observed_at",
            "epoch",
            "profile_id",
            "profile",
            "revision",
            "usage",
            "trend_start_at",
        )
    }
    inputs["evidence_ids"] = f["evidence_ids"]
    inputs["channels"] = [{k: ch[k] for k in ("signal_id", "code", "unit")} for ch in p["channels"]]
    mode, version = selection
    if mode is not None:
        d.update(demo_mode=mode, demo_mode_version=version)
        inputs["demo_mode_version"] = version
    if mode == "trained_models":
        d.update(origin="unavailable", hours=None, decision="unavailable")
    elif mode == "synthetic_fallback":
        d["reason"] = "synthetic_fallback_selected"
    if f["observed_limit"]:
        d.update(reason="observed_limit", decision="critical", hours=[0, 0, 0])
        if mode is not None:
            d["origin"] = "observed"
    elif p["gap"] or f["is_incomplete"]:
        d.update(reason="missing_input", decision="incomplete")
    elif v:
        inputs.update(version=v.id, activated_at=v.activated_at)
        try:
            release = releases.get(v.id) if releases is not None else None
            if release is None:
                release = artifacts.load(home(c), v)
                if releases is not None:
                    # Reuse the validated registration within this read snapshot.
                    # decide() still checks the artifact fingerprint before publish.
                    releases[v.id] = release
            models, meta, stamp = release
        except FileNotFoundError:
            d.update(reason="missing_artifact", fault="missing_artifact")
        except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
            d.update(reason="invalid_artifact", fault="invalid_artifact")
        else:
            inputs["bundle"] = meta["candidate_digest"]
            stamp_keys = (
                "bundle",
                "version",
                "activated_at",
                "epoch",
                "profile_id",
                "revision",
                "trend_start_at",
            )
            old = (
                prior[1]
                if all(inputs[k] == prior[2].get(k) for k in stamp_keys)
                and version == prior[2].get("demo_mode_version")
                else {}
            )
            try:
                _score(c, p, d, inputs, models, meta, old, prior[2])
            except (KeyError, TypeError, ValueError, IndexError, StopIteration) as exc:
                d["reason"] = _invalid(exc)
            except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
                d.update(reason="detector_failure", fault="detector_failure")
            return d, inputs, stamp
    return d, inputs, None


def _invalid(exc):
    # Only fixed messages from the shared input builder are published.
    safe = {
        "unsupported context",
        "mismatched unit or context",
        "missing required observation",
        "invalid, duplicate or interrupted usage",
        "insufficient comparable observations",
        "conflicting duplicate",
        "nonfinite observation or reference",
        "incompatible profile",
        "nonfinite feature or unsupported load",
        "unexpected profile slots",
    }
    return str(exc) if str(exc) in safe else "invalid_input"


def _mode(c, p, winner):
    if winner == "normal":
        return None
    slot = {"primary_drift": 0, "alternate_drift": 1}[winner]
    ch = p["channels"][slot]
    row = c.exec_driver_sql(
        """SELECT f.id,f.pattern_json FROM pm_failure_mode f JOIN pm_component m
        ON m.component_type_id=f.component_type_id JOIN demo_profile d ON d.type_id=f.component_type_id
        AND d.revision=f.version_no WHERE f.issue_group=? AND d.id=? AND d.revision=?
        AND m.id=? AND f.component_type_id=?""",
        (winner, p["profile_id"], p["revision"], p["component_id"], p["component_type_id"]),
    ).one_or_none()
    if not row or json.loads(row.pattern_json) != {
        "driver": ch["code"],
        "slot": winner.split("_")[0],
    }:
        raise ValueError("incompatible profile")
    return row.id


def _warning(p, state):
    known = state["known"]
    if not known and not state["unknown"]:
        return []
    idx = 1 if known == "alternate_drift" else 0
    affected = [p["channels"][idx]] if known else p["channels"]
    return [
        {
            "issue_group": known or "unclassified",
            "severity": "watch",
            "method": "model",
            "signal_ids": [ch["signal_id"] for ch in affected],
            "operating_condition_id": affected[0]["operating_condition_id"],
            "confirmed_at": state["confirmed_at"] if known else state["unknown_at"],
            "change_began_at": state["known_onset"] if known else state["unknown_onset"],
            "observed_at": p["observed_at"],
            "deviation": state["score"] if known else state["novelty"],
        }
    ]


def _score(c, p, d, inputs, models, meta, old, prior):
    from threadpoolctl import threadpool_limits

    from aimi.ml import explanations, features, hybrid, scoring

    state = old.get("state")
    usage = p["usage"]
    if usage is None or usage < 0:
        d["reason"] = "missing_usage"
        return
    if p["fresh"]:
        latest = [ch["samples"][-1]["context"] for ch in p["channels"]]
        if any(ctx.get("load") not in features.LOAD or ctx != latest[0] for ctx in latest):
            d["reason"] = "unsupported context"
            return
    if state and p["observed_at"] < prior["observed_at"]:
        d["reason"] = "earlier_observation"
        return
    if state and usage < state["boundary"]:
        d["reason"] = "usage_decreased"
        return
    score_hours = meta["policy"].get("score_hours", features.STANDARD_SCORE_HOURS)
    if state and (usage - state["boundary"] < score_hours or not p["fresh"]):
        for key in (
            "origin",
            "problem_class",
            "failure_mode_id",
            "score",
            "novelty",
            "scores",
            "decision",
            "state",
            "reason",
            "rankings",
            "impacts",
            "diagnostic",
            "score_at",
            "fault",
            "review",
        ):
            if key in old:
                d[key] = old[key]
        if not prior.get("x"):
            d.pop("state", None)
            return
        for key in (
            "x",
            "schema",
            "signals",
            "evidence_ids",
            "feature_cutoff",
            "references",
            "policy",
        ):
            inputs[key] = prior[key]
        d["warnings"] = _warning(p, state)
        d["retained"] = True
        if old["method"] == "model":
            for key in (
                "method",
                "hours",
                "q",
                "signal_id",
                "issued_usage",
                "issued_at",
                "evidence_ids",
            ):
                d[key] = old[key]
            d["consumed"] = usage - old["issued_usage"]
            _deadline(p, d)
        return
    if not p["fresh"]:
        d["reason"] = "not_steady"
        return
    if meta["revisions"].get(p["profile"]) != p["revision"]:
        raise ValueError("incompatible profile")
    from aimi.ml.inputs import from_channels

    from .catalogue import verified

    signals, window = from_channels(verified(c, p["profile_id"]), p)
    x = window["x"]
    policy = scoring.profile_policy(meta["policy"], p["profile"])
    reference = meta["references"][p["profile"]]
    inputs.update(
        schema=features.SCHEMA,
        x=x.tolist(),
        signals=signals,
        evidence_ids=window["evidence_ids"],
        feature_cutoff=p["cutoff"],
        references=reference,
        policy=policy,
    )
    with threadpool_limits(limits=1):
        try:
            novelty, scores = explanations.detector(models, x)
        except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
            d.update(reason="detector_failure", fault="detector_failure")
            return
        winner = max(scores, key=scores.get)
        mode = _mode(c, p, winner)
        known_cutoff, novelty_cutoff, opposition = scoring.warning_thresholds(x, policy)
        joint = bool(
            opposition
            or ((x[36:39] < policy["joint_low"]) | (x[36:39] > policy["joint_high"])).any()
        )
        a, b = (1, 13) if winner == "primary_drift" else (13, 1)
        agreement = bool(x[a] > max(0, x[b]))
        state = hybrid.advance(
            state,
            boundary=usage,
            at=p["cutoff"],
            scores=scores,
            novelty=novelty,
            known_cutoff=float(known_cutoff),
            novelty_cutoff=float(novelty_cutoff),
            joint=joint,
            persistent=bool(p["statistical"]),
            agreement=agreement,
        )
        state["novelty"] = novelty
        d.update(
            origin="model",
            problem_class=winner,
            failure_mode_id=mode,
            score=scores[winner],
            novelty=novelty,
            scores=scores,
            state=state,
            warnings=_warning(p, state),
            score_at=p["cutoff"],
            reason="unconfirmed_pattern",
        )
        if d.get("demo_mode") == "trained_models":
            d["decision"] = "no_confirmation"
        if state["review"]:
            d.update(decision="review", reason="contradictory_profile")
        elif state["known"]:
            d["decision"] = "provisional_known"
            if state["known"] == state["candidate"] and agreement:
                _life(p, d, models, meta, x, window)
            else:
                d["reason"] = "inconsistent_pattern"
        elif state["unknown"]:
            d.update(decision="inspection", reason="unclassified_novelty")
        d["impacts"], d["rankings"] = explanations.explain(
            window,
            signals,
            reference,
            models,
            policy,
            novelty=novelty,
            winner=winner,
            score=scores[winner],
            point=d.get("diagnostic"),
        )


def _life(p, d, models, meta, x, window):
    from aimi.ml import calibration, explanations, features

    failed = features.unsupported(x, meta["policy"])
    if failed:
        d["reason"] = "outside_support: " + failed
        return
    try:
        point = explanations.predict(models, x)
    except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
        d.update(reason="regressor_failure", fault="regressor_failure")
        return
    d["diagnostic"] = point
    try:
        binding, checksum, profile = (
            meta["calibration"],
            meta["checksums"]["life"],
            p.get("profile"),
        )
        hours = calibration.interval(point, binding, checksum, profile)
        radius = calibration.radius(binding, checksum, profile)
    except ValueError:
        d.update(reason="unavailable_calibration", fault="unavailable_calibration")
        return
    slot = 0 if d["problem_class"] == "primary_drift" else 1
    d.update(
        method="model",
        hours=list(hours),
        q=radius,
        signal_id=p["channels"][slot]["signal_id"],
        reason=None,
        evidence_ids=window["evidence_ids"],
    )
    _deadline(p, d)


def _deadline(p, d):
    f = p["formula"]
    if f["hours"] and f["hours"][0] < max(0, d["hours"][0] - d["consumed"]):
        d["review"] = "earlier_statistical_deadline"
        if d.get("demo_mode") == "trained_models":
            return  # The scheduling layer still enforces the earlier independent boundary.
        d.update(
            method="formula",
            hours=f["hours"],
            reason=d["review"],
            signal_id=f["signal_id"],
            issued_at=p["cutoff"],
            issued_usage=p["usage"],
            consumed=0,
        )
        d.pop("q", None)
        d.pop("evidence_ids", None)
