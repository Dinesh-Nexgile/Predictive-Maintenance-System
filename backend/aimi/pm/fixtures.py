"""Populate exactly one disposable local run from the public V3.2 catalogue."""

import json
from datetime import date, timedelta

from sqlalchemy import Connection

from aimi.core import history, permissions
from aimi.core.clock import now_ms, parse_instant
from aimi.core.errors import Problem
from aimi.feed.simulation import DAY, HOUR, generate_slice, script_digest

from .catalogue import ROOT, canonical, conditions, digest, publish, reference, stable, verified
from .master import resolve

CATALOGUE_FIXTURES = ("june", "land-extra", "factory", "air", "marine")
ALL_EQUIPMENT = "all-equipment"
FIXTURES = (*CATALOGUE_FIXTURES, ALL_EQUIPMENT)
DEFAULT_SEED = 20260601
START = parse_instant("2026-06-01T06:00:00+05:30")
DAY_ONE = date(2026, 6, 1)


def _members(fixture):
    return CATALOGUE_FIXTURES if fixture == ALL_EQUIPMENT else (fixture,)


def _recipe(fixture):
    if "june" not in _members(fixture):
        return {}
    recipe = json.loads((ROOT / "fixtures/june/starting.json").read_text("utf8"))
    if parse_instant(recipe["start_local"]) != START or recipe["history_days"] != 60:
        raise ValueError("Unexpected start or history length.")
    return recipe


def fixture_groups(fixture: str) -> list[str]:
    if fixture not in FIXTURES:
        raise Problem(422, "VALIDATION_FAILED", "Unknown fixture.")
    members = _members(fixture)
    return [code for code, group in reference()["groups"].items() if group["fixture"] in members]


def _binding(data, fixture):
    bindings = [data["fixtures"][member] for member in _members(fixture)]
    return {
        "parent_profiles": {
            tag: codes for binding in bindings for tag, codes in binding["parent_profiles"].items()
        },
        "distinct_parents": sum(binding["distinct_parents"] for binding in bindings),
        "hourly_slots": sum(binding["hourly_slots"] for binding in bindings),
    }


def fixture_equipment(data, fixture):
    """Read the same synthetic asset and profile bindings used for seed and preview."""
    profiles = {item["code"]: item for item in data["profiles"]}
    for tag, codes in _binding(data, fixture)["parent_profiles"].items():
        assigned = [profiles[code] for code in codes]
        examples = assigned[0]["examples"]
        platform = next(
            (e["platform"] for e in examples if e["tag"] == tag), examples[0]["platform"]
        )
        yield tag, platform, assigned


def ensure_groups(c: Connection, fixture: str) -> dict[str, str]:
    groups = {}
    for code in fixture_groups(fixture):
        c.exec_driver_sql(
            "INSERT INTO pm_asset_group VALUES (?,?,?) ON CONFLICT(code) DO NOTHING",
            (stable("group", code), code, code.replace("-", " ").title()),
        )
        groups[code] = resolve(c, "groups", code)
    return groups


def grant_new_demo_groups(c: Connection, actor: history.Actor, groups: set[str]) -> None:
    """Extend the original demo roles to newly provisioned synthetic groups."""
    if not groups:
        return
    for role in sorted(permissions.MATRIX.keys() - permissions.GLOBAL):
        uid = c.exec_driver_sql(
            """SELECT u.id FROM core_user u JOIN core_role_assignment a
            ON u.id=a.user_id WHERE u.username=? AND u.status='active'
            AND a.role_code=? AND a.revoked_at IS NULL
            AND NOT EXISTS(SELECT 1 FROM core_role_assignment old WHERE old.user_id=u.id
               AND old.role_code=a.role_code AND old.revoked_at IS NOT NULL) LIMIT 1""",
            (role.lower(), role),
        ).scalar()
        if uid:
            for group in sorted(groups):
                permissions.grant(c, actor, uid, role, group)


def provision_demo_fixtures(c: Connection, actor: history.Actor) -> None:
    previous = set(c.exec_driver_sql("SELECT id FROM pm_asset_group").scalars())
    selected = set(ensure_groups(c, ALL_EQUIPMENT).values())
    grant_new_demo_groups(c, actor, selected - previous)


def _catalogue(c: Connection, ctx: history.Actor, used: set[str]):
    """All twenty definitions are available. Only selected profiles enter the run."""
    condition_ids = conditions(c)
    profiles = {}
    for raw in reference()["profiles"]:
        view = publish(c, raw, ctx, condition_ids=condition_ids)
        if raw["code"] in used:
            modes = {
                row.issue_group: row.id
                for row in c.exec_driver_sql(
                    "SELECT id,issue_group FROM pm_failure_mode WHERE component_type_id=? AND version_no=?",
                    (view.type_id, view.revision),
                )
            }
            profiles[view.code] = {
                "profile_id": view.profile_id,
                "type_id": view.type_id,
                "revision": view.revision,
                "code": view.code,
                "digest": view.digest,
                "mode_ids": modes,
            }
    return condition_ids, profiles


def _resources(c, site, service):
    kit = service["kit"]
    skill = service["skill"]
    c.exec_driver_sql(
        "INSERT INTO pm_part VALUES(?,?,?,1,1) ON CONFLICT(code) DO NOTHING",
        (stable("part", kit), kit, kit.title() + " kit"),
    )
    c.exec_driver_sql(
        "INSERT INTO pm_part_stock(part_id,site_id,on_hand,as_of_at) VALUES(?,?,1,?) ON CONFLICT DO NOTHING",
        (stable("part", kit), site, START),
    )
    c.exec_driver_sql(
        "INSERT INTO pm_skill VALUES(?,?,?) ON CONFLICT(code) DO NOTHING",
        (stable("skill", skill), skill, skill),
    )
    c.exec_driver_sql(
        """INSERT INTO pm_crew_capacity(site_id,skill_id,capacity_date,capacity_min)
                          VALUES (?,?,?,480) ON CONFLICT DO NOTHING""",
        [
            (site, stable("skill", skill), (DAY_ONE + timedelta(days=day)).isoformat())
            for day in range(121)
        ],
    )


def _site(c, fixture, tag):
    name = next(
        (code for code, tags in reference()["mock_site_assignments"].items() if tag in tags),
        fixture.upper(),
    )
    site = stable("site", name)
    c.exec_driver_sql(
        "INSERT INTO pm_site VALUES(?,?,?,'Asia/Kolkata') ON CONFLICT(code) DO NOTHING",
        (site, name, name.title()),
    )
    return site


def _feed_component(tag, profile):
    code = profile["code"]
    key = tag + ":" + code
    env = reference()["contexts"].get(tag, {})
    signals = []
    for item in profile["signals"]:
        offset = env.get("offset_by_signal", {}).get(item["code"], 0)
        signals.append(
            {
                **item,
                "component_signal_id": stable("channel", key, item["code"]),
                **{k: item[k] + offset for k in ("low", "high", "threshold")},
            }
        )
    return {
        "key": key,
        "tag": tag,
        "asset_id": stable("asset", tag),
        "component_id": stable("component", key),
        "hours_per_day": profile["hours_per_day"],
        "environment": env.get("code", "standard"),
        "signals": signals,
    }


def fixture_preview(fixture, equipment):
    """Generate a labelled sample without importing readings or advancing a run."""
    recipe = _recipe(fixture)
    components = [
        {**_feed_component(tag, profile), "high_load": tag == recipe.get("high_load")}
        for tag, _, assigned in equipment
        for profile in assigned
    ]
    condition_codes = {
        f"{environment}_{load}".upper()
        for environment in {component["environment"] for component in components}
        for load in ("low", "high", "startup", "stopped")
    }
    sample_at = START + HOUR
    sample = generate_slice(
        {
            "seed": DEFAULT_SEED,
            "start_at": START,
            "components": components,
            "conditions": {key: stable("condition", key) for key in condition_codes},
        },
        sample_at,
        sample_at + HOUR,
        defaults=False,
    )
    lookup = {row["component_signal_id"]: row["value"] for row in sample["readings"]}
    values = {
        (component["key"], signal["code"]): lookup.get(signal["component_signal_id"])
        for component in components
        for signal in component["signals"]
    }
    return sample_at, values


def _component(c, asset, tag, group, info, profile):
    feed = _feed_component(tag, profile)
    cid = feed["component_id"]
    history_start = START - 60 * DAY
    c.exec_driver_sql(
        """INSERT INTO pm_component(id,asset_id,component_type_id,name,installed_at,trend_start_at)
                         VALUES (?,?,?,?,?,?)""",
        (cid, asset, info["type_id"], profile["component"], history_start, history_start),
    )
    for item in feed["signals"]:
        issue_group = "alternate_drift" if item["slot"] == "alternate" else "primary_drift"
        c.exec_driver_sql(
            "INSERT INTO pm_component_signal VALUES (?,?,?,?,?)",
            (
                item["component_signal_id"],
                cid,
                resolve(c, "signal_types", item["code"]),
                issue_group,
                int(item["required"]),
            ),
        )
    return {**info, **feed, "asset_id": asset, "asset_group_id": group}


def _bind(c, fixture, groups, profiles, recipe):
    data = reference()
    binding = _binding(data, fixture)
    fleet = stable("fleet", fixture)
    c.exec_driver_sql(
        "INSERT INTO pm_fleet VALUES(?,?,?)", (fleet, fixture.upper(), fixture.title())
    )
    for code, gid in groups.items():
        minimum = data["groups"][code]["minimum"]
        if minimum is not None:
            c.exec_driver_sql(
                """INSERT INTO pm_minimum_requirement
                (id,asset_group_id,min_available,from_date) VALUES(?,?,?,?)""",
                (stable("minimum", code), gid, minimum, DAY_ONE.isoformat()),
            )
    planner = c.exec_driver_sql("SELECT id FROM core_user WHERE username='pm_planner'").scalar_one()
    capacities = set()
    components = []
    statuses = []
    for tag, equipment, assigned in fixture_equipment(data, fixture):
        group = next(code for code in groups if tag in data["groups"][code]["tags"])
        site = _site(c, data["groups"][group]["fixture"], tag)
        report = stable("reporting", site, group)
        c.exec_driver_sql(
            """INSERT INTO pm_reporting_group(id,code,name,site_id,last_contact_at)
                             VALUES(?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
            (report, group + "-" + site[:8], group, site, START),
        )
        first = assigned[0]
        equipment_id = stable("equipment", equipment)
        c.exec_driver_sql(
            "INSERT INTO pm_equipment_type VALUES (?,?,?) ON CONFLICT(id) DO NOTHING",
            (equipment_id, equipment.upper().replace(" ", "-"), equipment),
        )
        asset = stable("asset", tag)
        c.exec_driver_sql(
            """INSERT INTO pm_asset(id,tag,name,asset_group_id,site_id,fleet_id,
            equipment_type_id,reporting_group_id,asset_class,operational_importance)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                asset,
                tag,
                equipment + " " + tag,
                groups[group],
                site,
                fleet,
                equipment_id,
                report,
                first["domain"],
                recipe.get("importance", {}).get(tag, 2),
            ),
        )
        c.exec_driver_sql(
            """INSERT INTO pm_usage_plan(id,asset_id,from_date,to_date,
            daily_usage,is_reliable,entered_by,entered_at) VALUES(?,?,?,?,?,1,?,?)""",
            (
                stable("usage", tag),
                asset,
                (DAY_ONE - timedelta(days=60)).isoformat(),
                (DAY_ONE + timedelta(days=120)).isoformat(),
                first["hours_per_day"],
                planner,
                START,
            ),
        )
        repair = recipe.get("repair") == tag
        statuses.append(
            {
                "asset_id": asset,
                "observed_at": START,
                "status": "known_unavailable" if repair else "known_available",
                "note": "Long-term repair" if repair else "Initial recorded availability",
            }
        )
        for p in assigned:
            code = p["code"]
            comp = _component(c, asset, tag, groups[group], profiles[code], p)
            comp.update(group=group, high_load=tag == recipe.get("high_load"))
            components.append(comp)
            if (site, code) not in capacities:
                _resources(c, site, p["corrective_action"])
                capacities.add((site, code))
    if (
        len(statuses) != binding["distinct_parents"]
        or sum(len(x["signals"]) for x in components) != binding["hourly_slots"]
    ):
        raise ValueError("Invalid fixture binding.")
    return components, statuses


def _june_planning(c, recipe):
    downtime = recipe["outage"]
    start = START + (downtime["day"] - 1) * DAY + (downtime["hour"] - 6) * HOUR
    c.exec_driver_sql(
        """INSERT INTO pm_downtime(id,asset_id,start_at,end_at,reason)
                         VALUES(?,?,?,?,'Existing planned downtime')""",
        (
            stable("downtime", downtime["tag"]),
            resolve(c, "assets", downtime["tag"]),
            start,
            start + downtime["duration_hours"] * HOUR,
        ),
    )
    windows = recipe["windows"]
    for day in windows["days"]:
        start = START + (day - 1) * DAY + (windows["hour"] - 6) * HOUR
        c.exec_driver_sql(
            """INSERT INTO pm_service_window(id,asset_id,start_at,end_at,note)
                             VALUES(?,?,?,?,'Local service window')""",
            (
                stable("window", windows["tag"], day),
                resolve(c, "assets", windows["tag"]),
                start,
                start + windows["duration_hours"] * HOUR,
            ),
        )


def _domain_planning(c, fixture, tags):
    """Each day starts at local 06:00. Odd/even numbering continues across months."""
    special = {"factory": "M-01", "air": "A-04", "marine": "N-01"}
    for row in c.exec_driver_sql("SELECT id,tag,site_id,asset_group_id FROM pm_asset").all():
        if row.tag not in tags:
            continue
        periods = []
        for offset in range(121):
            start = START + offset * DAY + 2 * HOUR
            periods.append((stable("window", row.tag, offset + 1), row.id, start, start + 8 * HOUR))
            if offset % 2 or row.tag != special.get(fixture):
                continue
            if fixture == "factory":
                c.exec_driver_sql(
                    """INSERT INTO pm_commitment(id,name,asset_group_id,asset_id,required_assets,start_at,end_at)
                  VALUES(?,'Production',?,?,1,?,?)""",
                    (
                        stable("production", row.tag, offset),
                        row.asset_group_id,
                        row.id,
                        start,
                        start + 4 * HOUR,
                    ),
                )
            elif fixture == "air":
                result = c.exec_driver_sql(
                    """UPDATE pm_crew_capacity SET capacity_min=0 WHERE site_id=?
                  AND skill_id=(SELECT id FROM pm_skill WHERE code='Electrician') AND capacity_date=?""",
                    (row.site_id, (DAY_ONE + timedelta(days=offset)).isoformat()),
                )
                if result.rowcount != 1:
                    raise ValueError("Missing own-site avionics skill")
            elif fixture == "marine":
                c.exec_driver_sql(
                    """INSERT INTO pm_downtime(id,asset_id,start_at,end_at,reason)
                   VALUES(?,?,?,?,'Existing propulsion stop')""",
                    (stable("stop", row.tag, offset), row.id, start, start + 4 * HOUR),
                )
        c.exec_driver_sql(
            """INSERT INTO pm_service_window(id,asset_id,start_at,end_at,note)
                   VALUES(?,?,?,?,'Local service window')""",
            periods,
        )


def warmup(c: Connection, manifest: dict, uid: str) -> dict:
    """Use the same permission, unit, duplicate and limit checks as POST /readings."""
    from .ingest import import_rows

    # Bound each chunk by expected hourly slots, before applying any missing masks.
    hours = 5000 // manifest["slots_per_hour"]
    history_days = max(
        60,
        max(
            (72 + comp["hours_per_day"] - 2) // (comp["hours_per_day"] - 1)
            for comp in manifest["components"]
        ),
    )
    first = START - history_days * DAY
    # Warm-up reads only public starting conditions. Future script contents
    # are consumed exclusively by the running feed.
    silent = _recipe(manifest["fixture"]).get("silent")
    masks = []
    if silent:
        component = next(
            c
            for c in manifest["components"]
            if c["tag"] == silent["tag"] and c["code"] == silent["profile"]
        )
        masks.append(
            {
                "code": "S06",
                "start_at": first,
                "component_id": component["component_id"],
                "profile_id": component["profile_id"],
                "channels": [silent["channel"]],
            }
        )
    result = {
        "days": history_days,
        "slots": 0,
        "accepted": 0,
        "duplicates": 0,
        "missing": 0,
        "chunks": 0,
    }
    checks = []
    for start in range(first, START, hours * HOUR):
        batch = generate_slice(
            manifest, start, min(START, start + hours * HOUR), masks, defaults=False
        )
        report = import_rows(c, uid, batch["readings"], now=START, queue=False)
        if report["rejected_count"] or report["accepted_count"] + report["duplicates"] != len(
            batch["readings"]
        ):
            raise ValueError("History import did not reconcile.")
        result["slots"] += batch["expected"]
        result["accepted"] += report["accepted_count"]
        result["duplicates"] += report["duplicates"]
        result["missing"] += len(batch["gaps"])
        result["chunks"] += 1
        checks.append(batch["digest"])
    return {**result, "digest": digest(checks)}


def seed(conn: Connection, fixture: str, run_id: str, seed: int = DEFAULT_SEED) -> dict:
    """Operate only on a fresh, isolated candidate, before the supervisor swaps it in."""
    from .ingest import import_rows
    from .pipeline import prepare, publish

    current = conn.exec_driver_sql("SELECT id,fixture,seed FROM demo_run").first()
    if current:
        if tuple(current) == (run_id, fixture, seed):
            return load_manifest(conn)
        raise Problem(409, "INVALID_TRANSITION", "Archive and switch the current fixture first.")
    groups = ensure_groups(conn, fixture)
    ctx = history.system()
    data = reference()
    binding = _binding(data, fixture)
    used = {code for codes in binding["parent_profiles"].values() for code in codes}
    condition_ids, profiles = _catalogue(conn, ctx, used)
    recipe = _recipe(fixture)
    components, statuses = _bind(conn, fixture, groups, profiles, recipe)
    for member in _members(fixture):
        if member == "june":
            _june_planning(conn, recipe)
        else:
            _domain_planning(conn, member, data["fixtures"][member]["parent_profiles"])
    checkpoint = {}
    if story := recipe.get("story_component"):
        checkpoint["selected_component"] = next(
            item["component_id"] for item in components if item["key"] == story
        )
    manifest = {
        "fixture": fixture,
        "seed": seed,
        "start_at": START,
        "slots_per_hour": binding["hourly_slots"],
        "data_origin": "synthetic",
        "components": components,
        "profiles": profiles,
        "conditions": condition_ids,
        "catalogue_digest": digest(data),
        "planning_recipe": {"june": "june-v1", ALL_EQUIPMENT: "combined-v1"}.get(
            fixture, "odd-even-v1"
        ),
        "script_digest": script_digest(fixture),
    }
    conn.exec_driver_sql(
        """INSERT INTO demo_run(id,seed,fixture,manifest_json,script_digest,state,started_at,
                               checkpoint_json) VALUES(?,?,?,?,?,'paused',?,?)""",
        (
            run_id,
            seed,
            fixture,
            canonical(manifest),
            manifest["script_digest"],
            now_ms(),
            canonical(checkpoint),
        ),
    )
    conn.exec_driver_sql(
        """INSERT INTO core_feed(id,scenario_code,scenario_seed,batch_from_at,batch_to_at)
                             VALUES(1,'S01',?,?,?)""",
        (seed, START, START),
    )
    uid = conn.exec_driver_sql(
        "SELECT id FROM core_user WHERE username='ingest_service' AND status='active'"
    ).scalar()
    if not uid:
        raise Problem(
            403, "PERMISSION_DENIED", "Enable the feed account before preparing this fixture."
        )
    import_rows(conn, uid, [], statuses=statuses, now=START, queue=False)
    manifest["history"] = warmup(conn, manifest, uid)
    manifest["digest"] = _manifest_digest(manifest)
    conn.exec_driver_sql(
        "UPDATE demo_run SET manifest_json=? WHERE id=?", (canonical(manifest), run_id)
    )
    # Publish one opening snapshot, without replaying the entire historical seed.
    publish(conn, prepare(conn, [START]))
    history.record(
        conn,
        ctx,
        "fixture.seed",
        "run",
        run_id,
        after={
            "fixture": fixture,
            "catalogue_digest": manifest["catalogue_digest"],
            "history": manifest["history"],
            "manifest_digest": manifest["digest"],
        },
    )
    return manifest


def _manifest_digest(manifest):
    # Group UUIDs originate in account bootstrap and vary across installations.
    # Hash their stable group codes and check the UUIDs against SQLite on use.
    components = [
        {k: v for k, v in item.items() if k != "asset_group_id"} for item in manifest["components"]
    ]
    return digest({**manifest, "components": components})


def load_manifest(conn: Connection) -> dict:
    row = conn.exec_driver_sql(
        "SELECT seed,fixture,manifest_json,script_digest FROM demo_run WHERE singleton=1"
    ).first()
    if not row:
        raise Problem(409, "INVALID_TRANSITION", "No active run.")
    try:
        manifest = json.loads(row.manifest_json)
        expected = manifest.pop("digest", None)
        actual = _manifest_digest(manifest)
    except AttributeError, TypeError, ValueError, KeyError, RecursionError:
        raise Problem(409, "INVALID_TRANSITION", "Invalid run manifest.") from None
    if (
        not expected
        or expected != actual
        or manifest["seed"] != row.seed
        or manifest["fixture"] != row.fixture
        or row.script_digest != manifest["script_digest"]
    ):
        raise Problem(409, "INVALID_TRANSITION", "Run bindings failed verification.")
    for code, info in manifest["profiles"].items():
        config = verified(conn, info["profile_id"])
        modes = {
            r.issue_group: r.id
            for r in conn.exec_driver_sql(
                "SELECT id,issue_group FROM pm_failure_mode WHERE component_type_id=? AND version_no=?",
                (info["type_id"], info["revision"]),
            )
        }
        if (
            code != config["code"]
            or digest(config) != info["digest"]
            or resolve(conn, "component_types", code) != info["type_id"]
            or modes != info["mode_ids"]
        ):
            raise Problem(409, "INVALID_TRANSITION", "Profile binding failed verification.")
    installed = {
        row[0]: tuple(row)[1:]
        for row in conn.exec_driver_sql("""
        SELECT c.id,c.component_type_id,a.id,a.asset_group_id,g.code FROM pm_component c
        JOIN pm_asset a ON a.id=c.asset_id JOIN pm_asset_group g ON g.id=a.asset_group_id""")
    }
    for comp in manifest["components"]:
        binding = (comp["type_id"], comp["asset_id"], comp["asset_group_id"], comp["group"])
        if installed.get(comp["component_id"]) != binding:
            raise Problem(409, "INVALID_TRANSITION", "Component binding failed verification.")
    return {**manifest, "digest": expected}
