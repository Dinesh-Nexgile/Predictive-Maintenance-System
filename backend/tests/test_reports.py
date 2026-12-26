"""Wave 6 report contracts against real files, local queue leases and protected HTTP endpoints."""

import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO, StringIO
from typing import get_args
from uuid import uuid4

import pytest
import test_simulator_api as simulator
from aimi.core import backup, db
from aimi.core.clock import iso
from aimi.pm import report_data, report_render, reports
from aimi.worker.queue import Worker
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy.exc import IntegrityError
from test_simulator_api import PM, Session

site = simulator.site
seeded = simulator.seeded
KINDS = get_args(reports.Kind)


def selection(path, kind="health", fmt="csv"):
    with db.connect(path) as c:
        group = c.exec_driver_sql(
            "SELECT asset_group_id FROM pm_asset WHERE in_scope=1 ORDER BY tag LIMIT 1"
        ).scalar()
        at = c.exec_driver_sql("SELECT batch_to_at FROM core_feed").scalar()
    return {
        "kind": kind,
        "format": fmt,
        "scope_ids": [group],
        "from_at": iso(at - 86400000),
        "to_at": iso(at),
        "as_of": iso(at),
    }


def render(path):
    worker = Worker(path)
    worker.register(reports.TASK, reports.report_handler(path))
    assert worker.once()


def frozen(path, key):
    with db.connect(path) as c:
        return json.loads(
            c.exec_driver_sql(
                "SELECT snapshot_json FROM demo_report WHERE id=?", (key,)
            ).scalar_one()
        )


def csv_rows(data):
    return list(csv.DictReader(StringIO(data.decode("utf-8"), newline="")))


def pdf_text(data):
    reader = PdfReader(BytesIO(data))
    pages = [page.extract_text() for page in reader.pages]
    for i, page in enumerate(pages, 1):
        assert f"Page {i}" in page and report_data.LABEL in page
    return "\n".join(pages)


def test_request_pair_archive_and_integrity(site):
    planner = Session(site, "pm_planner")
    other = Session(site, "pm_reviewer")
    body = selection(planner.path)
    key = str(uuid4())
    result = planner.send("/reports", body, 202, key=key)
    assert result["state"] == "queued"
    assert planner.send("/reports", body, 202, key=key) == result
    alternate = {**body, "format": "pdf", "source_report_id": result["report_id"]}
    planner.send("/reports", alternate, 409, key=key)
    url = "/reports/" + result["report_id"]
    planner.send(url + "/file", status=409)
    for path in (url, url + "/file"):
        other.send(path, status=404)
    other.send("/reports", alternate, 404)
    planner.send("/reports", {**alternate, "format": "csv"}, 409)
    planner.send("/reports", {**alternate, "from_at": body["as_of"]}, 409)
    render(planner.path)
    original = frozen(planner.path, result["report_id"])
    assert len(original["rows"]) > 0
    db.write(
        planner.path,
        lambda c: c.exec_driver_sql(
            "UPDATE pm_asset SET tag='CHANGED' WHERE id=?", (original["rows"][0]["asset_id"],)
        ),
    )
    pair = planner.send("/reports", alternate, 202)
    assert pair["report_id"] != result["report_id"]
    assert frozen(planner.path, pair["report_id"]) == original
    render(planner.path)
    for state in (result, pair):
        path = "/reports/" + state["report_id"]
        status = planner.send(path)
        assert status["state"] == "ready"
        file = planner.client.get(PM + path + "/file")
        assert file.status_code == 200
        assert file.headers["content-type"] == reports.MEDIA[state["format"]]
        assert file.headers["x-data-origin"] == "synthetic"
        assert int(file.headers["content-length"]) == status["size"] == len(file.content)
        assert (
            file.headers["x-content-sha256"]
            == status["digest"]
            == hashlib.sha256(file.content).hexdigest()
        )
        assert "attachment" in file.headers["content-disposition"]
        if state["format"] == "csv":
            records = csv_rows(file.content)
            assert [r["row_id"] for r in records] == [r["row_id"] for r in original["rows"]]
        else:
            text = pdf_text(file.content)
            assert "CHANGED" not in text
            assert all(r["row_id"] in text for r in original["rows"])
    with pytest.raises(IntegrityError):
        db.write(
            planner.path,
            lambda c: c.exec_driver_sql(
                "UPDATE demo_report SET file_bytes=x'00' WHERE id=?", (result["report_id"],)
            ),
        )
    archive = backup.backup(planner.path).stem
    query = "?archive=" + archive
    assert planner.send(url + query)["state"] == "ready"
    assert (
        planner.client.get(PM + url + "/file" + query).content
        == planner.client.get(PM + url + "/file").content
    )
    other.send(url + "/file" + query, status=404)
    planner.send(url + "?archive=../aimi", status=404)
    db.write(
        planner.path,
        lambda c: c.exec_driver_sql(
            """UPDATE core_role_assignment SET revoked_at=granted_at,
        revoked_by=user_id,revoke_reason='revoked' WHERE role_code='PM_PLANNER' AND asset_group_id=?""",
            (body["scope_ids"][0],),
        ),
    )
    for path in (url, url + "/file"):
        planner.send(path, status=403)
        planner.send(path + query, status=403)
    planner.send("/reports", body, status=403, key=key)


def test_anonymous_forbidden_validation_and_failure(site, monkeypatch):
    planner = Session(site, "pm_planner")
    admin = Session(site, "platform_admin")
    guest = TestClient(site[0])
    body = selection(planner.path)
    assert guest.post(PM + "/reports", json=body).status_code == 401
    admin.send("/reports", body, 403)
    for path in ("/reports/unknown", "/reports/unknown/file"):
        assert guest.get(PM + path).status_code == 401
        planner.send(path, status=404)
        admin.send(path, status=403)
    for change in (
        {"kind": "invalid"},
        {"format": "html"},
        {"additional": 1},
        {"scope_ids": []},
        {"scope_ids": body["scope_ids"] * 2},
        {"as_of": body["from_at"]},
        {"from_at": "2030-01-01T00:00:00Z"},
        {"as_of": "2030-01-01T00:00:00Z"},
    ):
        planner.send("/reports", {**body, **change}, 422)
    planner.send("/reports", {**body, "scope_ids": [*body["scope_ids"], "unknown"]}, 403)
    planner.send("/reports", {**body, "source_report_id": "unknown"}, 404)

    def fail(*_):
        raise RuntimeError("secret file path")

    monkeypatch.setattr(report_render, "render_file", fail)
    task = planner.send("/reports", body, 202)
    render(planner.path)
    url = "/reports/" + task["report_id"]
    status = planner.send(url)
    assert status["state"] == "failed" and status["error_code"] == "RENDER_FAILED"
    assert "secret" not in str(status)
    planner.send(url + "/file", status=409)


def test_archive_checks_current_grant_after_integrity_scan(site, monkeypatch):
    planner = Session(site, "pm_planner")
    body = selection(planner.path)
    result = planner.send("/reports", body, 202)
    render(planner.path)
    archive = backup.backup(planner.path).stem
    original = backup.verify_archive

    def revoke(path):
        info = original(path)
        db.write(
            planner.path,
            lambda c: c.exec_driver_sql(
                """UPDATE core_role_assignment SET revoked_at=granted_at,
                   revoked_by=user_id,revoke_reason='revoked during verification'
                   WHERE role_code='PM_PLANNER' AND asset_group_id=?""",
                (body["scope_ids"][0],),
            ),
        )
        return info

    monkeypatch.setattr(backup, "verify_archive", revoke)
    planner.send(f"/reports/{result['report_id']}/file?archive={archive}", status=403)


def test_concurrent_create(site):
    key = str(uuid4())
    clients = [Session(site, "pm_planner") for _ in range(2)]
    body = selection(clients[0].path)
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda s: s.send("/reports", body, 202, key=key), clients)
    assert a == b
    for table, condition in (
        ("demo_report", "1"),
        ("core_task", "kind='pm.report'"),
        ("core_audit_event", "action='report.request'"),
    ):
        assert simulator.scalar(site, f"SELECT count(*) FROM {table} WHERE {condition}") == 1


def test_provider_and_renderer_matrix(site):
    path = site[0].state.db_path
    with db.connect(path) as c:
        run = c.exec_driver_sql("SELECT id FROM demo_run").scalar()
        for kind in KINDS:
            request = reports.ReportRequest.model_validate(selection(path, kind))
            source = report_data.snapshot(c, run, request)
            assert source["totals"]["count"] == len(source["rows"])
            keys = [(r["event_time"], r["row_id"]) for r in source["rows"]]
            assert keys == sorted(set(keys))
            if kind == "model":
                assert len(keys) == 20 and "asset_id" not in json.dumps(source)
            if kind == "sensors":
                expected = c.exec_driver_sql(
                    """SELECT count(*) FROM pm_observation o
                    JOIN pm_component_signal s ON s.id=o.component_signal_id
                    JOIN pm_component m ON m.id=s.component_id JOIN pm_asset a ON a.id=m.asset_id
                    WHERE a.asset_group_id=? AND a.in_scope AND o.observed_at BETWEEN ? AND ? AND o.received_at<=?""",
                    (request.scope_ids[0], request.from_at, request.to_at, request.as_of),
                ).scalar()
                assert source["totals"]["observations"] == expected > 0
            for rows in (
                source["rows"][:2] or [report_data.detail("row-1", request.as_of, "minutes")],
                [],
            ):
                snap = {**source, "rows": rows, "totals": {"count": len(rows)}}
                records = csv_rows(report_render.render_file(snap, "csv"))
                text = pdf_text(report_render.render_file(snap, "pdf"))
                assert f"{len(rows)} detail rows" in text
                assert records[0]["total_count"] == str(len(rows))
                assert records[0]["label"] == report_data.LABEL and records[0]["as_of"] in text
                if rows:
                    assert [r["row_id"] for r in records] == [r["row_id"] for r in rows]
                    assert all(r["row_id"] in text and r["unit"] in text for r in rows)
                    if kind == "sensors":
                        assert "Reading sources" in text and "Import batches" in text
                        assert text.count("Channel C1") >= 2 and text.count("Batch B1") >= 2
                        for record in records:
                            for key in (
                                "group_id",
                                "asset_id",
                                "component_id",
                                "signal_id",
                                "batch_id",
                                "time_zone",
                                "value",
                                "usage_reading",
                                "observed_at",
                                "received_at",
                            ):
                                assert record[key] in text
                else:
                    assert "No data" in text and "No data" in records[0]["record_type"]


def test_escape_preserve_types_and_multipage():
    values = [" =2+2", "\t+5", "\n-3", "\ufeff@A", "−6", '°C, "été"\nline', -853, None, 0]
    snap = {
        "meta": {
            "kind": "savings",
            "label": report_data.LABEL,
            "run_id": "run",
            "generated_at": "now",
            "as_of": "then",
        },
        "rows": [report_data.detail(i, i, "minor units", value=v) for i, v in enumerate(values)],
        "totals": {"count": len(values)},
    }
    rows = csv_rows(report_render.render_file(snap, "csv"))
    assert [r["value"] for r in rows] == ["'" + v for v in values[:4]] + [
        values[4],
        values[5],
        "-853",
        "Not available",
        "0",
    ]
    text = pdf_text(report_render.render_file(snap, "pdf"))
    assert all(value in text for value in ('°C, "été"', "line", "-853", "Not available", "Page 2"))


def test_empty_and_saved_comparison_totals_and_history_grants(site):
    from test_operations import INPUT

    user = Session(site, "pm_planner")
    asset = user.send("/cost-assumptions")["assets"][0]
    body = {**selection(user.path, "savings"), "scope_ids": [asset["group_id"]]}
    empty = user.send("/reports", body, 202)
    render(user.path)
    empty_file = user.client.get(PM + "/reports/" + empty["report_id"] + "/file")
    assert csv_rows(empty_file.content)[0]["total_count"] == "0"
    assumptions = user.send(
        "/cost-assumptions",
        {**INPUT, "group_id": asset["group_id"], "equipment_type_id": asset["equipment_type_id"]},
        201,
    )
    saved = user.send(
        "/cost-comparisons",
        {
            "from_date": "2026-06-01",
            "to_date": "2026-06-30",
            "asset_ids": [asset["id"]],
            "assumption_set_id": assumptions["id"],
            "save": True,
        },
    )
    result = user.send("/reports", body, 202)
    rows = frozen(user.path, result["report_id"])["rows"]
    assert len(rows) == 1 and rows[0]["row_id"] == saved["id"]
    assert rows[0]["planned"] == saved["result"]["planned"]
    assert rows[0]["assumptions"] == saved["assumptions"]
    assert rows[0]["difference_minor"] == saved["result"]["difference"]["amount_minor"]
    render(user.path)
    history = {**body, "kind": "history"}
    record = user.send("/reports", history, 202)
    render(user.path)
    archive = backup.backup(user.path).stem
    db.write(
        user.path,
        lambda c: c.exec_driver_sql("""DELETE FROM core_role_permission
          WHERE permission_code='pm.history.read' AND role_code='PM_PLANNER'"""),
    )
    user.send("/reports", history, 403)
    for end in ("", "/file"):
        path = "/reports/" + record["report_id"] + end
        user.send(path, status=403)
        user.send(path + "?archive=" + archive, status=403)
    assert user.send("/reports/" + result["report_id"])["state"] == "ready"
