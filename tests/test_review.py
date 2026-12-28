import http.client
import json
import threading
import http.server

import pytest
from PIL import Image

from uwphoto.project import Project
from uwphoto.review import Review, clean_picks, handler


def jpg(path, colour=(20, 120, 140), size=(80, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)
    return path


@pytest.fixture
def trip(tmp_path):
    for pid in ("IMG_1", "IMG_2", "IMG_3"):
        jpg(tmp_path / "orig" / f"reef-{pid}.JPG")
    for pid in ("IMG_1", "IMG_2"):
        jpg(tmp_path / "ai" / f"reef-{pid}-natural.png", (150, 110, 90))
        jpg(tmp_path / "edits" / f"{pid}-photoshop_style.png", (140, 110, 95))
    jpg(tmp_path / "cand" / "IMG_2-photoshop_style.png")
    jpg(tmp_path / "cand" / "IMG_2-photoshop_style-contrast-105.png")
    (tmp_path / "cand" / "qc.csv").write_text("file,variant,dE_new\nIMG_2-photoshop_style.png,base,4.2\n")
    cfg = {
        "title": "Test trip",
        "originals": [{"dir": str(tmp_path / "orig"), "glob": "*.JPG"}],
        "id_rule": "after_last_dash",
        "ai_reference": {"dir": str(tmp_path / "ai"), "glob": "*{id}-natural.png"},
        "edits": {"dir": str(tmp_path / "edits"), "pattern": "{id}-photoshop_style.png"},
        "candidates": {"dir": str(tmp_path / "cand"), "glob": "{id}-photoshop_style*.png", "qc": "qc.csv"},
        "review": str(tmp_path / "review"),
    }
    p = tmp_path / "project.json"
    p.write_text(json.dumps(cfg))
    return p


def test_project_paths(trip):
    p = Project(trip)
    assert set(p.originals()) == {"IMG_1", "IMG_2", "IMG_3"}
    assert p.reference("IMG_1").name == "reef-IMG_1-natural.png"
    assert p.reference("IMG_3") is None
    assert p.edit("IMG_2").name == "IMG_2-photoshop_style.png" and p.edit("IMG_3") is None
    assert p.candidates() == {"IMG_2": ["IMG_2-photoshop_style.png", "IMG_2-photoshop_style-contrast-105.png"]}
    assert p.candidate_qc()["IMG_2-photoshop_style.png"]["dE_new"] == "4.2"
    assert p.review_ids() == ["IMG_1", "IMG_2"]
    assert p.picks_path == p.review_dir / "picks.json"


def test_stem_ids_with_dashes_and_spaces(tmp_path):
    jpg(tmp_path / "o" / "P829 (1).jpeg")
    jpg(tmp_path / "e" / "P829 (1)-photoshop_style.png")
    cfg = {"originals": [{"dir": str(tmp_path / "o"), "glob": "*.jpeg"}],
           "edits": {"dir": str(tmp_path / "e"), "pattern": "{id}-photoshop_style.png"}, "working_dir": str(tmp_path)}
    (tmp_path / "p.json").write_text(json.dumps(cfg))
    assert Project(tmp_path / "p.json").review_ids() == ["P829 (1)"]


def test_clean_picks_keeps_format_and_drops_junk():
    actions = [["ai", "Closer to AI"], ["cw", "Rotate"]]
    cands = {"A": ["A-x.png"]}
    data = {"A": {"actions": ["ai", "bogus"], "note": " n ", "candidate": "A-x.png", "candidate_note": "c"},
            "B": {"actions": [], "note": "", "candidate": "../../etc/passwd"},
            "ZZ": {"actions": ["ai"], "note": ""}}
    assert clean_picks(data, {"A", "B"}, actions, cands) == {
        "A": {"actions": ["ai"], "note": "n", "candidate": "A-x.png", "candidate_note": "c"}}


def test_save_keeps_entries_for_photos_not_shown(trip):
    r = Review(trip)
    r.p.picks_path.parent.mkdir(parents=True)
    r.p.picks_path.write_text(json.dumps({"OLD": {"actions": ["ai"], "note": "keep me"}}))
    r.save({"IMG_1": {"actions": ["cw"], "note": ""}})
    assert json.loads(r.p.picks_path.read_text()) == {
        "IMG_1": {"actions": ["cw"], "note": ""}, "OLD": {"actions": ["ai"], "note": "keep me"}}


def test_images_cached_outside_sources_and_unknown_refused(trip, tmp_path):
    r = Review(trip)
    before = {f: f.stat().st_mtime for f in (tmp_path / "orig").iterdir()}
    out = r.image("o", "t", "IMG_1")
    assert out.parent == r.cache and out.exists()
    assert r.image("c", "f", "IMG_2", "IMG_2-photoshop_style-contrast-105.png").exists()
    assert r.image("c", "f", "IMG_2", "../edits/IMG_1-photoshop_style.png") is None
    assert r.image("o", "t", "IMG_3") is None  # not under review (no edit, no candidate)
    assert r.image("o", "x", "IMG_1") is None
    assert {f: f.stat().st_mtime for f in (tmp_path / "orig").iterdir()} == before


def test_server_round_trip(trip):
    r = Review(trip)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler(r))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        c.request("GET", "/data")
        d = json.loads(c.getresponse().read())
        assert d["ids"] == ["IMG_1", "IMG_2"] and d["cqc"]["IMG_2-photoshop_style.png"] == {"variant": "base", "dE_new": "4.2"}
        body = json.dumps({"IMG_2": {"actions": [], "note": "", "candidate": "rejected"}})
        c.request("POST", "/picks", body, {"Content-Length": str(len(body))})
        assert c.getresponse().status == 200
        assert json.loads(r.p.picks_path.read_text()) == {"IMG_2": {"actions": [], "candidate": "rejected", "note": ""}}
        c.request("GET", "/img/e/t/IMG_1")
        resp = c.getresponse()
        assert resp.status == 200 and resp.getheader("Content-Type") == "image/jpeg"
        resp.read()
        c.request("GET", "/img/o/t/..%2F..%2Fsecret")
        assert c.getresponse().status == 404
    finally:
        srv.shutdown()
