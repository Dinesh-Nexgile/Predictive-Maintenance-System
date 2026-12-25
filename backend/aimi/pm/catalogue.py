"""Portable V3.2 profile validation and publication on an existing transaction."""

import hashlib
import json
from functools import cache
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import Query, Request
from pydantic import Field, ValidationError, field_validator
from sqlalchemy import Connection

from aimi.core import history, identity, permissions
from aimi.core.errors import Problem
from aimi.core.wire import Input, Output, Page

from .equipment_api import routes, transact

ROOT = Path(__file__).resolve().parents[3]
CATALOGUE = ROOT / "Documentation/PIMS_V3.2_Equipment_Catalogue.json"
# Reviewed against the independent profile, action, evidence and binding tables in §5.18.
REFERENCE_DIGEST = "0139255dc7ec01505cd3ca363bf6c5646f5f51b411fad875633742b18c096a9b"


def canonical(payload) -> str:
    return json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def digest(payload) -> str:
    return hashlib.sha256(canonical(payload).encode()).hexdigest()


def stable(*parts) -> str:
    return str(uuid5(NAMESPACE_URL, "aimi/v3.2/" + canonical(parts)))


def _unique(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Repeated JSON key")
    return values


@cache
def reference() -> dict:
    data = json.loads(CATALOGUE.read_text("utf8"), object_pairs_hook=_unique)
    if digest(data) != REFERENCE_DIGEST:
        raise ValueError("The reviewed V3.2 catalogue has changed.")
    return data


class Signal(Input):
    code: str
    name: str
    unit: str
    slot: Literal["primary", "alternate", "context"]
    low: float
    high: float
    threshold: float
    direction: Literal["above", "below"]
    required: Literal[True]

    @field_validator("required", mode="before")
    @classmethod
    def only_required(cls, value):
        if value is not True:
            raise ValueError("Declare a required channel with JSON true.")
        return value


class Example(Input):
    tag: str
    platform: str


class Service(Input):
    name: str = Field(min_length=1)
    skill: str = Field(min_length=1)
    duration_min: int = Field(gt=0, le=2**63 - 1)
    kit: str = Field(min_length=1)
    quantity: int = Field(ge=1, le=1)


class Modes(Input):
    primary_drift: str = Field(min_length=1)
    alternate_drift: str = Field(min_length=1)


class Profile(Input):
    code: str
    revision: int = Field(ge=1, le=2_147_483_647)
    domain: Literal["land", "factory", "air", "marine"]
    examples: list[Example]
    component: str
    hours_per_day: int = Field(ge=2, le=24)
    signals: list[Signal] = Field(min_length=2, max_length=3)
    modes: Modes
    check: str = Field(min_length=1)
    corrective_action: Service
    verify: str = Field(min_length=1)


class Publish(Input):
    profile: Profile


class ProfileView(Output):
    profile_id: str
    type_id: str
    code: str
    revision: int
    domain: str
    digest: str
    ml_status: str
    signals: list[Signal]
    hours_per_day: int


def _compare(actual, expected, field: str, errors: list) -> None:
    """Compare nested bindings against the independently pinned V3.2 defaults."""

    def problem(message):
        errors.append({"field": field, "message": message})

    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(expected.keys() | actual.keys()):
            if key not in actual or key not in expected:
                errors.append(
                    {
                        "field": f"{field}.{key}",
                        "message": "Unexpected field." if key in actual else "Required field.",
                    }
                )
            else:
                _compare(actual[key], expected[key], f"{field}.{key}", errors)
    elif isinstance(expected, list) and isinstance(actual, list):
        if len(actual) != len(expected):
            problem(f"Expected {len(expected)} entries.")
        for i, (a, b) in enumerate(zip(actual, expected, strict=False)):
            _compare(a, b, f"{field}[{i}]", errors)
    elif actual != expected or (
        type(actual) is not type(expected) and not (type(expected) is float and type(actual) is int)
    ):
        problem("Does not match the reviewed profile or binding.")


def _profile_errors(profile: dict, original: dict, path: str, errors: list):
    for index, channel in enumerate(profile["signals"]):
        low, high = channel["low"], channel["high"]
        threshold = channel["threshold"]
        field = f"{path}.signals[{index}]"
        if low >= high:
            errors.append(
                {"field": field + ".high", "message": "The band must have positive width."}
            )
        if not (threshold > high if channel["direction"] == "above" else threshold < low):
            errors.append(
                {
                    "field": field + ".threshold",
                    "message": "The directional limit must be outside the normal band.",
                }
            )
    if profile["revision"] == 1:
        _compare(profile, original, path, errors)
    else:
        # Revisions can change parameters and evidence, never the identity or
        # meaning of an existing channel, type, unit, resource, or diagnostic slot.
        for key in ("code", "domain", "component", "examples"):
            _compare(profile[key], original[key], f"{path}.{key}", errors)
        keep = ("code", "name", "unit", "slot", "direction", "required")
        if len(profile["signals"]) != len(original["signals"]):
            errors.append(
                {"field": f"{path}.signals", "message": "Wrong signal count in revised profile."}
            )
        for i, (signal, expected) in enumerate(
            zip(profile["signals"], original["signals"], strict=False)
        ):
            for key in keep:
                _compare(signal[key], expected[key], f"{path}.signals[{i}].{key}", errors)
        for key in ("kit", "skill"):
            _compare(
                profile["corrective_action"][key],
                original["corrective_action"][key],
                f"{path}.corrective_action.{key}",
                errors,
            )


def validate_catalogue(file=CATALOGUE) -> dict:
    """Parse without opening the database or writing files. Report all bad paths."""
    errors = []
    counts = {}
    result = {
        "valid": False,
        "errors": errors,
        "counts": counts,
        "digest": None,
        "file_sha256": None,
    }
    try:
        blob = Path(file).read_bytes()
        result["file_sha256"] = hashlib.sha256(blob).hexdigest()
        raw = json.loads(blob.decode("utf8"), object_pairs_hook=_unique)
        result["digest"] = digest(raw)
    except OSError, ValueError, RecursionError:
        errors.append(
            {
                "field": "catalogue",
                "message": "Supply readable, finite UTF-8 JSON with unique keys.",
            }
        )
        return result
    if not isinstance(raw, dict):
        errors.append({"field": "catalogue", "message": "Expected a JSON object."})
        return result
    try:
        baseline = reference()
    except OSError, ValueError, RecursionError:
        errors.append(
            {
                "field": "catalogue",
                "message": "The reviewed V3.2 reference is unavailable or has changed.",
            }
        )
        return result
    _compare(
        {k: v for k, v in raw.items() if k != "profiles"},
        {k: v for k, v in baseline.items() if k != "profiles"},
        "catalogue",
        errors,
    )
    expected = {p["code"]: p for p in baseline["profiles"]}
    entries = raw.get("profiles")
    if not isinstance(entries, list):
        errors.append({"field": "profiles", "message": "Supply all twenty profiles."})
        return result
    profiles = {}
    for index, entry in enumerate(entries):
        try:
            p = Profile.model_validate(entry).model_dump()
        except ValidationError as error:
            for issue in error.errors(include_input=False):
                field = ".".join(map(str, issue["loc"]))
                code = entry.get("code", "?") if isinstance(entry, dict) else "?"
                errors.append(
                    {"field": f"profiles[{index}].{field}", "message": f"{code}: {issue['msg']}"}
                )
            continue
        code = p["code"]
        if code not in expected or code in profiles:
            errors.append(
                {
                    "field": f"profiles[{index}].code",
                    "message": f"Unsupported or repeated code {code}.",
                }
            )
            continue
        _profile_errors(p, expected[code], f"profiles.{code}", errors)
        profiles[code] = p
    for code in sorted(expected.keys() - profiles.keys()):
        errors.append({"field": f"profiles.{code}", "message": "Missing or invalid profile."})
    counts.update(
        profiles=len(profiles),
        signals=sum(len(p["signals"]) for p in profiles.values()),
        modes=sum(len(p["modes"]) for p in profiles.values()),
        fixtures={},
    )
    if errors:
        return result
    for name, binding in raw["fixtures"].items():
        parents = binding["parent_profiles"]
        counts["fixtures"][name] = {
            "distinct_parents": len(parents),
            "hourly_slots": sum(
                len(profiles[code]["signals"]) for codes in parents.values() for code in codes
            ),
        }
    counts.update(
        groups=len(raw["groups"]),
        sites=len(raw["mock_site_assignments"]),
        journeys=len(raw["journeys"]),
    )
    result["valid"] = True
    return result


def conditions(c: Connection) -> dict:
    result = {}
    for env in ("standard", "high_altitude"):
        for state in ("low", "high", "startup", "stopped"):
            key = f"{env}_{state}".upper()
            match = {"environment": env, "state": "steady" if state in ("low", "high") else state}
            if state in ("low", "high"):
                match["load"] = state
            c.exec_driver_sql(
                """INSERT INTO pm_operating_condition VALUES(?,?,?,?,?)
                   ON CONFLICT(code) DO NOTHING""",
                (
                    stable("condition", key),
                    key,
                    key.replace("_", " ").title(),
                    canonical(match),
                    len(result) + 1,
                ),
            )
            result[key] = c.exec_driver_sql(
                "SELECT id FROM pm_operating_condition WHERE code=?", (key,)
            ).scalar_one()
    return result


def resolved(profile: dict) -> dict:
    data = reference()
    return {
        **profile,
        "defaults": data["defaults"],
        "evidence_fields": data["profile_checks"].get(profile["code"], []),
        "contexts": ["standard", "high_altitude"] if profile["code"] == "L03" else ["standard"],
        "inspection": {
            "skill": profile["corrective_action"]["skill"],
            "duration_min": 60,
            "quantity": 0,
        },
    }


def verified(c: Connection, profile_id: str) -> dict:
    row = (
        c.exec_driver_sql(
            """SELECT p.*,t.code FROM demo_profile p JOIN pm_component_type t ON p.type_id=t.id WHERE p.id=?""",
            (profile_id,),
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise Problem(404, "NOT_FOUND")
    profile = json.loads(row["config_json"])
    if (
        not isinstance(profile, dict)
        or row["digest"] != digest(profile)
        or row["code"] != profile.get("code")
        or row["revision"] != profile.get("revision")
        or row["domain"] != profile.get("domain")
    ):
        raise Problem(
            409, "INVALID_TRANSITION", "Frozen profile no longer matches its published definition."
        )
    return profile


def _view(c, profile, profile_id, type_id):
    status = c.exec_driver_sql(
        """SELECT CASE WHEN targets_met=1 THEN 'qualified' ELSE 'blocked' END
        FROM pm_model_version WHERE profile_id=? ORDER BY (status='active') DESC, version_no DESC LIMIT 1""",
        (profile_id,),
    ).scalar()
    return ProfileView(
        profile_id=profile_id,
        type_id=type_id,
        code=profile["code"],
        revision=profile["revision"],
        domain=profile["domain"],
        digest=digest(profile),
        ml_status=status or "pending",
        signals=profile["signals"],
        hours_per_day=profile["hours_per_day"],
    )


def publish(
    c: Connection, profile: dict, ctx: history.Actor, *, resolver=None, condition_ids=None
) -> ProfileView:
    """Install one immutable revision. The caller owns authorization and transaction."""
    if resolver is None:
        from .master import resolve as resolver
    try:
        profile = Profile.model_validate(profile).model_dump()
    except ValidationError as exc:
        raise Problem(
            422,
            "VALIDATION_FAILED",
            errors=[
                {"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
                for e in exc.errors(include_input=False)
            ],
        ) from None
    code = profile["code"]
    rev = profile["revision"]
    original = next((p for p in reference()["profiles"] if p["code"] == code), None)
    if original is None:
        raise Problem(422, "VALIDATION_FAILED", "Unknown profile code.")
    config = resolved(profile)
    existing = c.exec_driver_sql(
        """SELECT p.id,p.type_id,p.revision FROM demo_profile p JOIN pm_component_type t ON p.type_id=t.id
           WHERE t.code=? ORDER BY p.revision DESC""",
        (code,),
    ).all()
    for pk, type_id, installed in existing:
        if installed == rev:
            if digest(verified(c, pk)) != digest(config):
                raise Problem(
                    409,
                    "VERSION_CONFLICT",
                    "Publish a new profile revision.",
                    current_version=existing[0].revision,
                )
            return _view(c, config, pk, type_id)
    if rev != (existing[0].revision + 1 if existing else 1):
        raise Problem(
            409, "VERSION_CONFLICT", current_version=existing[0].revision if existing else 0
        )
    errors = []
    _profile_errors(profile, original, code, errors)
    if errors:
        raise Problem(422, "VALIDATION_FAILED", errors=errors)
    c.exec_driver_sql(
        "INSERT INTO pm_component_type VALUES (?,?,?) ON CONFLICT(code) DO NOTHING",
        (stable("type", code), code, profile["component"]),
    )
    type_id = resolver(c, "component_types", code)
    pk = stable("profile", code, rev)
    c.exec_driver_sql(
        "INSERT INTO demo_profile VALUES(?,?,?,?,?,?)",
        (pk, type_id, rev, profile["domain"], canonical(config), digest(config)),
    )
    condition_ids = condition_ids or conditions(c)
    for channel in profile["signals"]:
        signal = channel["code"]
        c.exec_driver_sql(
            "INSERT INTO pm_signal_type VALUES (?,?,?,?) ON CONFLICT(code) DO NOTHING",
            (stable("signal", signal), signal, channel["name"], channel["unit"]),
        )
        sid = resolver(c, "signal_types", signal)
        if (
            c.exec_driver_sql("SELECT unit FROM pm_signal_type WHERE id=?", (sid,)).scalar()
            != channel["unit"]
        ):
            raise Problem(422, "VALIDATION_FAILED", "Signal unit mismatch.")
        c.exec_driver_sql(
            "INSERT INTO pm_freshness_rule(id,signal_type_id,max_age_min) VALUES (?,?,120) ON CONFLICT DO NOTHING",
            (stable("fresh", signal), sid),
        )
        for condition, cid in condition_ids.items():
            if condition.startswith("HIGH_ALTITUDE") and code != "L03":
                continue
            offset = 2 if condition.startswith("HIGH_ALTITUDE") else 0
            low, high = channel["low"] + offset, channel["high"] + offset
            if condition.endswith("STARTUP"):
                high += (high - low) * 0.1
            elif condition.endswith("_LOW"):
                high = (high + low) / 2
            elif condition.endswith("_HIGH"):
                low = (high + low) / 2
            c.exec_driver_sql(
                "INSERT INTO pm_expected_profile VALUES(?,?,?,?,?,?,?)",
                (stable("band", pk, signal, cid), type_id, sid, cid, low, high, rev),
            )
            c.exec_driver_sql(
                "INSERT INTO pm_maintenance_threshold VALUES(?,?,?,?,?,?,?,?)",
                (
                    stable("limit", pk, signal, cid),
                    type_id,
                    sid,
                    cid,
                    channel["threshold"] + offset,
                    channel["direction"],
                    config["defaults"]["lead_time_days"],
                    rev,
                ),
            )
    service = profile["corrective_action"]
    for slot, channel in zip(
        ("primary_drift", "alternate_drift"), profile["signals"][:2], strict=True
    ):
        mode = stable("mode", pk, slot)
        c.exec_driver_sql(
            "INSERT INTO pm_failure_mode VALUES(?,?,?,?,?,?,?)",
            (
                mode,
                type_id,
                slot,
                canonical({"driver": channel["code"], "slot": channel["slot"]}),
                profile["modes"][slot],
                profile["check"],
                rev,
            ),
        )
        c.exec_driver_sql(
            "INSERT INTO pm_action_option VALUES(?,?,?,?,?,?,?,?,?)",
            (
                stable("correct", mode),
                mode,
                service["name"],
                service["duration_min"],
                service["duration_min"],
                profile["verify"],
                code,
                canonical({service["kit"]: service["quantity"]}),
                canonical({service["skill"]: service["duration_min"]}),
            ),
        )
    c.exec_driver_sql(
        "INSERT INTO pm_action_option VALUES(?,?,?,?,?,?,?,?,?)",
        (
            stable("inspect", pk),
            None,
            "Inspection",
            60,
            60,
            profile["check"],
            code,
            canonical({}),
            canonical({service["skill"]: 60}),
        ),
    )
    history.record(
        c,
        ctx,
        "profile.publish",
        "profile",
        pk,
        after={"code": code, "digest": digest(config), "revision": rev, "ml_status": "pending"},
    )
    return _view(c, config, pk, type_id)


router = routes("Profile catalogue")


@router.post("/profiles", status_code=201, dependencies=identity.CREATE)
@identity.requires("pm.master.manage")
def create_profile(request: Request, body: Publish) -> ProfileView:
    return transact(
        request,
        body.model_dump(),
        lambda c, ctx: publish(c, body.profile.model_dump(), ctx).model_dump(),
        created=True,
    )


@router.get("/profiles")
@identity.requires("pm.asset.read")
def profiles(
    request: Request,
    component_id: str = Query(min_length=1),
    limit: int = Query(50, ge=1, le=200),
    cursor: int = Query(0, ge=0, lt=2**31),
) -> Page[ProfileView]:
    def read(c, user, scope):
        type_id = c.exec_driver_sql(
            f"""SELECT comp.component_type_id FROM pm_component comp
                JOIN ({permissions.SCOPED_ASSETS}) a ON a.id=comp.asset_id WHERE comp.id=?""",
            (scope.group_json, component_id),
        ).scalar()
        if not type_id:
            raise Problem(404, "NOT_FOUND")
        rows = c.exec_driver_sql(
            "SELECT id,revision FROM demo_profile WHERE type_id=? AND revision>? ORDER BY revision LIMIT ?",
            (type_id, cursor, limit + 1),
        ).all()
        total = c.exec_driver_sql(
            "SELECT count(*) FROM demo_profile WHERE type_id=?", (type_id,)
        ).scalar_one()
        return Page[ProfileView](
            items=[_view(c, verified(c, r.id), r.id, type_id) for r in rows[:limit]],
            total=total,
            next_cursor=str(rows[limit - 1].revision) if len(rows) > limit else None,
        )

    return identity._read(request, read)
