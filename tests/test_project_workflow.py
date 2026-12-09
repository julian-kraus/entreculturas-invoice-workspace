"""Cross-project workflows run against a disposable local server and generated pages."""

import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import shutil
import sys
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]

import common
import project
import results
import server


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("INVOICE_PROJECT", raising=False)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    monkeypatch.setattr(common, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(common, "WORKSPACE_FILE", tmp_path / "workspace.json")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    monkeypatch.setattr(server, "PROJECTS", common.PROJECTS)
    return tmp_path


@pytest.fixture
def api(workspace):
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()

    def call(path, data=None, method=None):
        raw = json.dumps(data).encode() if data is not None else None
        request = Request(f"http://127.0.0.1:{http.server_port}{path}", data=raw, method=method,
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            if response.headers.get_content_type() == "application/json":
                return json.load(response)
            return response.read()

    try:
        yield call
    finally:
        http.shutdown()
        thread.join(timeout=3)
        http.server_close()


def image_upload(name, fmt="PNG"):
    buf = BytesIO()
    Image.new("RGB", (90, 120), "white").save(buf, fmt)
    return {"name": name, "data": base64.b64encode(buf.getvalue()).decode()}


def test_review_targets_project_screen_was_opened_in(api):
    draft = {"type_id": "INVOICE", "fields": {"total_amount": {"value": "15", "status": "found"}}}
    for slug in ("alpha", "beta"):
        api("/api/project/create", {"name": slug})
        config = api(f"/api/config?project={slug}")
        assert config["invoice_types"] and config["fields"] and config["rules"] == []
        api(f"/api/invoices/upload?project={slug}", image_upload("Receipt.png"))
        results.save(slug, "receipt", draft, "invoices")
    api("/api/project/switch", {"slug": "alpha"})
    detail = api("/api/result/receipt?project=alpha")
    api("/api/project/switch", {"slug": "beta"})
    body = {"status": "confirmed", "fields": {"total_amount": "18"}, "revision": detail["revision"]}
    with pytest.raises(HTTPError, match="400"):
        api("/api/result/receipt/review", body)
    api("/api/result/receipt/review?project=alpha", body)
    approved = api("/api/result/receipt?project=alpha")
    assert approved["result"]["review"]["fields"] == {"total_amount": "18"}
    assert not api("/api/result/receipt?project=beta")["result"].get("review")
    assert api(approved["marked_pdf_url"]).startswith(b"%PDF")
    with pytest.raises(HTTPError, match="403"):
        api(approved["marked_pdf_url"].replace("project=alpha", "project=beta"))


def test_uploads_preserve_display_names_and_distinct_ids(api):
    api("/api/project/create", {"name": "A"})
    payloads = [image_upload("Quarterly Receipt.PNG"), image_upload("Quarterly Receipt.JPG", "JPEG"),
                image_upload("Quarterly Receipt.PNG")]
    with ThreadPoolExecutor(max_workers=3) as pool:
        saved = list(pool.map(lambda upload: api("/api/invoices/upload?project=a", upload), payloads))
    ids = {row["id"] for row in saved}
    assert len(ids) == 3
    rows = api("/api/invoices?project=a")
    assert {row["id"] for row in rows} == ids
    assert sorted(row["file"] for row in rows) == sorted(item["name"] for item in payloads)
    for row in saved:
        assert common.invoice_path("a", row["id"]).suffix.lower() == Path(row["file"]).suffix.lower()


def test_legacy_same_stem_uses_evidence_in_saved_result(workspace):
    slug = project.create("Example", None)
    folder, records = common.set_dirs(slug, "invoices")
    (folder / "receipt.jpg").write_bytes(b"jpeg")
    (folder / "receipt.png").write_bytes(b"png")
    common.save_json(records / "receipt.json", {"file": "receipt.jpg"})
    files = common.invoice_files(slug)
    assert files["receipt"].name == "receipt.jpg"
    other_id = next(key for key, value in files.items() if value.name.endswith(".png"))
    assert common.invoice_path(slug, other_id) == folder / "receipt.png"
    evaluation, _ = common.set_dirs(slug, "evaluation")
    shutil.copy(folder / "receipt.png", evaluation)
    assert common.invoice_path(slug, other_id, "evaluation").name == "receipt.png"


def test_environment_pin_wins_over_selection_and_bad_pin_fails(workspace, monkeypatch):
    project.create("A", None)
    project.create("B", None)
    common.set_current_project("b")
    monkeypatch.setenv("INVOICE_PROJECT", "a")
    assert common.current_project() == "a" and common.selected_project() == "b"
    monkeypatch.setenv("INVOICE_PROJECT", "missing")
    with pytest.raises(common.WorkspaceError, match="no project"):
        common.current_project()


def test_failed_setup_preparation_leaves_project_name_available(workspace):
    with pytest.raises(common.WorkspaceError, match="no project"):
        project.create("New desk", "missing-source")
    assert not (common.PROJECTS / "new-desk").exists()
    with pytest.raises(common.WorkspaceError, match="own id"):
        project.import_setup("New desk", {"format": project.SETUP_FORMAT, "rules": [{"id": "r"}, {"id": "r"}]})
    slug = project.create("New desk", None)
    assert common.load_config(slug)["fields"]


def test_invalid_desktop_config_preserves_local_preference_file(workspace, monkeypatch):
    import sync_skills

    config = workspace / "config.toml"
    config.write_text("unclosed = [")
    local = workspace / "assistant-settings.local.json"
    monkeypatch.setattr(sync_skills, "CODEX_CONFIG", config)
    monkeypatch.setattr(sync_skills, "SETTINGS_FILE", local)
    monkeypatch.setattr(server, "SETTINGS_FILE", local)
    with pytest.raises(ValueError):
        server.save_settings({"value": {"codex": {"effort": "high"}}})
    assert not local.exists()
    assert config.read_text() == "unclosed = ["


# -- #1 project information (free-text notes) ----------------------------------

NOTES = ("Project runs from 1 March 2025 to 28 February 2026.\n"
         "Exchange rate agreed with the funder: 1 EUR = 650 XAF.\n"
         "Implementing partner: Proveedor Ejemplo SL.")


def history_entries(slug, action):
    return [entry for entry in common.read_history(slug) if entry["action"] == action]


def project_file(slug):
    return common.PROJECTS / slug / "project.json"


def test_create_with_notes_stores_shows_and_logs_them(workspace):
    slug = project.create("Asociación Ejemplo Sur", None, notes=f"  {NOTES}\n\n")
    assert common.load_json(project_file(slug))["notes"] == NOTES
    assert project.show(slug)["project"]["notes"] == NOTES
    created = history_entries(slug, "project created")
    assert created and created[0]["detail"]["notes"] == NOTES


def test_create_without_notes_defaults_to_empty_text(workspace):
    slug = project.create("Asociación Ejemplo Sur", None)
    assert common.load_json(project_file(slug))["notes"] == ""
    assert project.show(slug)["project"]["notes"] == ""


def test_cli_create_accepts_notes(workspace, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["project.py", "create", "Asociación Ejemplo Sur", "--notes", NOTES])
    assert project.main() == 0
    slug = json.loads(capsys.readouterr().out)["created"]
    assert common.load_json(project_file(slug))["notes"] == NOTES
    monkeypatch.setattr(sys, "argv", ["project.py", "show"])
    assert project.main() == 0
    assert json.loads(capsys.readouterr().out)["project"]["notes"] == NOTES


def test_api_create_and_import_store_notes(api):
    created = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    assert api(f"/api/config?project={created}")["project"]["notes"] == NOTES
    setup = api(f"/api/export/setup.json?project={created}")
    assert setup["format"] == "invoice-workspace-setup/1"
    assert setup["project"]["notes"] == NOTES
    copy = api("/api/project/import", {"name": "Copia Ejemplo", "setup": setup})["current"]
    assert api(f"/api/config?project={copy}")["project"]["notes"] == NOTES
    override = api("/api/project/import", {"name": "Copia Nueva", "setup": setup, "notes": "Budget: 10000 EUR."})["current"]
    assert api(f"/api/config?project={override}")["project"]["notes"] == "Budget: 10000 EUR."
    blank = api("/api/project/import", {"name": "Copia Vacia", "setup": setup, "notes": "   "})["current"]
    assert api(f"/api/config?project={blank}")["project"]["notes"] == NOTES


@pytest.mark.parametrize("notes", [123, ["a list"], {"text": "x"}, True])
def test_api_rejects_non_string_notes(api, notes):
    with pytest.raises(HTTPError, match="400"):
        api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": notes})
    assert not (common.PROJECTS / "asociacion-ejemplo-sur").exists()
    slug = project.create("Base Ejemplo", None)
    setup = project.export_setup(slug)
    with pytest.raises(HTTPError, match="400"):
        api("/api/project/import", {"name": "Copia Ejemplo", "setup": setup, "notes": notes})
    assert not (common.PROJECTS / "copia-ejemplo").exists()
    current = common.load_json(project_file(slug))
    with pytest.raises(HTTPError, match="400"):
        api(f"/api/config/project?project={slug}", {"value": current | {"notes": notes}}, method="PUT")
    assert common.load_json(project_file(slug)) == current


def test_project_setup_notes_edit_is_logged_with_before_and_after(api):
    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    details = api(f"/api/config?project={slug}")["project"]
    edited = NOTES + "\nPartner budget: 5000 EUR."
    api(f"/api/config/project?project={slug}", {"value": details | {"notes": edited}}, method="PUT")
    assert api(f"/api/config?project={slug}")["project"]["notes"] == edited
    entries = history_entries(slug, "project edited")
    assert entries
    assert {"what": "notes", "before": NOTES, "after": edited} in entries[0]["detail"]["changed"]


def test_setup_export_import_round_trip_keeps_notes(workspace):
    slug = project.create("Asociación Ejemplo Sur", None, notes=NOTES)
    setup = project.export_setup(slug)
    assert project.SETUP_FORMAT == "invoice-workspace-setup/1"
    assert setup["format"] == project.SETUP_FORMAT
    assert setup["project"]["notes"] == NOTES
    setup = json.loads(json.dumps(setup))  # as written to and read from a file
    copy = project.import_setup("Copia Ejemplo", setup)
    assert project.show(copy)["project"]["notes"] == NOTES
    assert project.export_setup(copy)["project"]["notes"] == NOTES


def test_import_notes_argument_overrides_file_notes_and_blank_keeps_them(workspace):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None, notes=NOTES))
    replaced = project.import_setup("Copia Nueva", setup, notes="  Period: 2025-04-01 to 2026-03-31.  ")
    assert project.show(replaced)["project"]["notes"] == "Period: 2025-04-01 to 2026-03-31."
    kept = project.import_setup("Copia Vacia", setup, notes="  ")
    assert project.show(kept)["project"]["notes"] == NOTES
    default = project.import_setup("Copia Normal", setup)
    assert project.show(default)["project"]["notes"] == NOTES


def test_import_refuses_non_string_notes_in_setup_file(workspace):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None))
    setup["project"]["notes"] = ["not", "text"]
    with pytest.raises(common.WorkspaceError):
        project.import_setup("Copia Ejemplo", setup)
    assert not (common.PROJECTS / "copia-ejemplo").exists()


def test_old_project_without_notes_is_read_as_empty_and_not_rewritten(api):
    slug = project.create("Asociación Ejemplo Sur", None)
    old = {"name": "Asociación Ejemplo Sur", "funder": "Fundación Ejemplo", "period_start": "2025-01-01",
           "period_end": "2025-12-31", "currency": "EUR"}
    common.save_json(project_file(slug), old)
    raw = project_file(slug).read_bytes()
    assert project.show(slug)["project"]["notes"] == ""
    assert project.export_setup(slug)["project"]["notes"] == ""
    assert project.project_summary(slug)["name"] == "Asociación Ejemplo Sur"
    api(f"/api/config?project={slug}")
    api("/api/state")
    assert project_file(slug).read_bytes() == raw


def test_old_setup_file_without_notes_still_imports(workspace):
    setup = project.export_setup(project.create("Asociación Ejemplo Sur", None))
    setup["project"].pop("notes", None)
    slug = project.import_setup("Copia Antigua", setup)
    assert project.show(slug)["project"]["notes"] == ""
    assert common.load_json(common.PROJECTS / slug / "rules.json") == setup["rules"]


def test_example_template_still_imports(workspace):
    setup = json.loads((ROOT / "templates" / "example-aexcid.json").read_text(encoding="utf-8"))
    assert setup["format"] == project.SETUP_FORMAT
    slug = project.import_setup("Plantilla Ejemplo", setup)
    config = common.load_config(slug)
    for key in ("invoice_types", "fields", "rules", "learnings"):
        assert config[key] == setup.get(key, [])
    assert config["project"]["period_start"] == setup["project"]["period_start"]
    assert project.show(slug)["project"]["notes"] == setup["project"].get("notes", "")


# -- #2 project detail proposals through the API --------------------------------

def test_api_lists_and_approves_project_detail_proposals(api):
    import proposals

    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    ids = proposals.propose(slug, [{"kind": "project", "target": "project",
                                    "changes": {"period_start": "2025-03-01", "period_end": "2026-02-28"},
                                    "reason": "The project information states the project period.",
                                    "evidence": ["Project information"]}])
    waiting = api(f"/api/proposals?project={slug}")["changes"]
    assert [p["id"] for p in waiting] == ids
    assert waiting[0]["kind"] == "project" and waiting[0]["target_name"] == "Project details"
    assert waiting[0]["before"] == {"period_start": "", "period_end": ""}
    assert api(f"/api/config?project={slug}")["project"]["period_start"] == ""
    decided = api(f"/api/proposals/{ids[0]}?project={slug}", {"approve": True})
    assert decided["status"] == "approved"
    details = api(f"/api/config?project={slug}")["project"]
    assert (details["period_start"], details["period_end"]) == ("2025-03-01", "2026-02-28")
    assert details["notes"] == NOTES
    assert api(f"/api/proposals?project={slug}")["changes"] == []


def test_api_rejects_project_detail_proposal_without_changing_project(api):
    import proposals

    slug = api("/api/project/create", {"name": "Asociación Ejemplo Sur", "notes": NOTES})["current"]
    before = common.load_json(project_file(slug))
    ids = proposals.propose(slug, [{"kind": "project", "target": "project", "changes": {"currency": "XAF"},
                                    "reason": "The project information names the currency.",
                                    "evidence": ["Project information"]}])
    decided = api(f"/api/proposals/{ids[0]}?project={slug}", {"approve": False})
    assert decided["status"] == "rejected"
    assert common.load_json(project_file(slug)) == before
