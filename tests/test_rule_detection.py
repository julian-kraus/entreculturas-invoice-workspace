"""Rule detection publishes only validated, project-scoped proposals."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import common
import backup
import detect_rules
import rules
from project import create


def test_detection_start_during_maintenance_fails_without_project_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Maintenance", None)
    project = common.project_dir(slug)
    (project / "guidelines" / "source.txt").write_text("Include the date.", encoding="utf-8")
    monkeypatch.setattr(detect_rules.shutil, "which", lambda name: "/fake/codex")
    before = {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()}
    before_dirs = {p.relative_to(project) for p in project.rglob("*") if p.is_dir()}
    with backup.detection_guard(tmp_path):
        with pytest.raises(common.WorkspaceError, match="maintenance is in progress"):
            detect_rules.start(slug)
        assert {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()} == before
        assert {p.relative_to(project) for p in project.rglob("*") if p.is_dir()} == before_dirs
    assert not (project / "work" / "rule-detection-queued.json").exists()


def test_manual_proposals_report_matches_across_statuses_and_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Matches", None)
    path = common.project_dir(slug) / "rules.json"
    common.save_json(path, [{"id": "P001", "name": "Date present", "type_id": "ALL", "status": "rejected"}])
    base = {"name": " date   PRESENT ", "description": "Include a date.", "hint": "Invoice",
            "type_id": "ALL", "source": "source.txt, page 1", "check": "visual", "reason": "The source requires a date."}
    fresh = base | {"name": "Signature present"}
    skipped = []
    assert len(rules.propose(slug, [base, fresh, fresh], skipped=skipped)) == 1
    assert [item["status"] for item in skipped] == ["rejected", "proposed"]
    assert len(common.load_json(path)) == 2


def test_detection_validates_citations_and_reserves_project(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Detection", None)
    guidelines = common.project_dir(slug) / "guidelines"
    (guidelines / "source.txt").write_text("Invoices must include a date.", encoding="utf-8")
    monkeypatch.setattr(detect_rules.shutil, "which", lambda name: "/fake/codex")

    class Completed:
        returncode = 0

    def run(args, **kwargs):
        result = {"rules": [{"name": "Date present", "description": "Include a date.",
            "hint": "Invoice date", "reason": "Required by the guideline.", "type_id": "ALL",
            "source_file": "source.txt", "source_page": 1}]}
        Path(args[args.index("-o") + 1]).write_text(json.dumps(result))
        return Completed()

    monkeypatch.setattr(detect_rules.subprocess, "run", run)
    reservation = detect_rules._reservation(slug)
    with pytest.raises(Exception):
        detect_rules._reservation(slug)
    detect_rules._running.add(slug)
    detect_rules._run(slug, reservation)
    assert detect_rules.status(slug)["count"] == 1
    rule = common.load_config(slug)["rules"][0]
    assert rule["status"] == "proposed"
    assert rule["source"] == "source.txt, page 1"


def test_detection_skips_scans_and_never_changes_confirmed_setup(tmp_path, monkeypatch):
    from PIL import Image

    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Documents", None)
    directory = common.project_dir(slug)
    (directory / "guidelines" / "readable.txt").write_text("Include the date.", encoding="utf-8")
    Image.new("RGB", (40, 40), "white").save(directory / "guidelines" / "scan.pdf", "PDF")
    before_project = (directory / "project.json").read_bytes()
    before_rules = (directory / "rules.json").read_bytes()
    monkeypatch.setattr(detect_rules.shutil, "which", lambda name: "/fake/codex")

    class Completed:
        returncode = 0

    def run(args, **kwargs):
        assert "readable.txt" in kwargs["input"]
        assert "scan.pdf" not in kwargs["input"]
        Path(args[args.index("-o") + 1]).write_text('{"rules": []}')
        return Completed()

    monkeypatch.setattr(detect_rules.subprocess, "run", run)
    reservation = detect_rules._reservation(slug)
    detect_rules._running.add(slug)
    detect_rules._run(slug, reservation)
    assert detect_rules.status(slug)["status"] == "completed"
    assert detect_rules.status(slug)["excluded_files"] == ["scan.pdf"]
    assert (directory / "project.json").read_bytes() == before_project
    assert (directory / "rules.json").read_bytes() == before_rules


def test_detection_recovers_interrupted_job(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Interrupted", None)
    common.save_json(detect_rules._state_path(slug), {"status": "running"})
    assert detect_rules.status(slug)["status"] == "failed"


def test_dismiss_failure_persists_without_clearing_running_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Dismiss", None)
    common.save_json(detect_rules._state_path(slug), {"status": "failed", "message": "Detection failed."})
    assert detect_rules.dismiss_failure(slug) == {"status": "idle"}
    assert detect_rules.status(slug) == {"status": "idle"}
    common.save_json(detect_rules._state_path(slug), {"status": "running"})
    detect_rules._running.add(slug)
    try:
        assert detect_rules.dismiss_failure(slug)["status"] == "running"
    finally:
        detect_rules._running.discard(slug)
    common.save_json(detect_rules._state_path(slug), {"status": "failed", "message": "Old failure"})
    reservation = detect_rules._reservation(slug)
    try:
        assert detect_rules.dismiss_failure(slug)["status"] == "running"
        assert common.load_json(detect_rules._state_path(slug))["status"] == "failed"
    finally:
        reservation.close()


def test_unexpected_detection_error_is_logged(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Diagnostic", None)
    monkeypatch.setattr(detect_rules, "load_config", lambda slug: (_ for _ in ()).throw(RuntimeError("diagnostic detail")))
    state = detect_rules._run_once(slug)
    assert state["status"] == "failed"
    assert "diagnostic detail" in caplog.text
    assert "diagnostic detail" not in state["message"]


def test_guideline_added_during_detection_is_in_next_run(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Race", None)
    guidelines = common.project_dir(slug) / "guidelines"
    (guidelines / "first.txt").write_text("First rule", encoding="utf-8")
    monkeypatch.setattr(detect_rules.shutil, "which", lambda name: "/fake/codex")
    calls = []

    class Completed:
        returncode = 0

    def run(args, **kwargs):
        calls.append(kwargs["input"])
        if len(calls) == 1:
            with detect_rules.review_lock(slug):
                (guidelines / "second.txt").write_text("Second rule", encoding="utf-8")
        else:
            assert "second.txt" in kwargs["input"]
        result = {"rules": [{"name": "First", "description": "First rule",
            "hint": "Invoice", "reason": "Required", "type_id": "ALL",
            "source_file": "first.txt", "source_page": 1}]}
        Path(args[args.index("-o") + 1]).write_text(json.dumps(result))
        return Completed()

    monkeypatch.setattr(detect_rules.subprocess, "run", run)
    reservation = detect_rules._reservation(slug)
    detect_rules._running.add(slug)
    detect_rules._run(slug, reservation)
    assert len(calls) == 2
    assert detect_rules.status(slug)["status"] == "completed"
    assert len(common.load_config(slug)["rules"]) == 1


def test_request_during_final_run_queues_followup(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    slug = create("Queue", None)
    (common.project_dir(slug) / "guidelines" / "source.txt").write_text("Requirement", encoding="utf-8")
    monkeypatch.setattr(detect_rules.shutil, "which", lambda name: "/fake/codex")
    calls = []

    class Completed:
        returncode = 0

    def run(args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            assert detect_rules.start(slug)["status"] == "running"
        Path(args[args.index("-o") + 1]).write_text('{"rules": []}')
        return Completed()

    monkeypatch.setattr(detect_rules.subprocess, "run", run)
    reservation = detect_rules._reservation(slug)
    detect_rules._running.add(slug)
    detect_rules._run(slug, reservation)
    assert len(calls) == 2
    assert detect_rules.status(slug)["status"] == "completed"
