"""A trip's project file: where its originals, AI references, edits and candidates are.

Only the folders and file-name patterns come from the file; nothing here assumes a layout.
See templates/project.example.json. Paths may start with ~. In patterns, {id} is the photo id
and * matches anything.

  originals     list of {"dir", "glob"} or {"dir", "ids_file"} (comma-separated ids; files <dir>/<id>.*)
  id_rule       "stem" (default: IMG_0001.JPG -> IMG_0001) or "after_last_dash" (reef-IMG_0001.JPG -> IMG_0001)
  ai_reference  {"dir", "glob"}, e.g. {"dir": "~/trip/ai", "glob": "{id}-natural.png"}
  edits         {"dir", "pattern"}, e.g. {"dir": "~/trip/edits", "pattern": "{id}-photoshop_style.png"}
  candidates    optional {"dir", "glob", "qc"}: alternative edits to choose between, and a CSV with a
                "file" column holding their QC numbers
  review        folder for review files (default <working_dir>/review)
  picker        optional {"picks", "flags", "actions"}: picks file (default <review>/picks.json),
                a JSON file {id: text shown on the card}, and the action buttons [[key, label], ...]
"""
import csv
import glob
import json
import os
import re
from pathlib import Path

DEFAULT_ACTIONS = [["ai", "Closer to AI"], ["sharp", "Sharper"], ["cw", "Rotate ↻"],
                   ["ccw", "Rotate ↺"], ["remove", "Remove"]]


def _p(path):
    return Path(os.path.expanduser(str(path))) if path else None


def _pattern_regex(pattern):
    """'{id}-photoshop_style*.png' -> regex with an 'id' group."""
    parts = re.split(r"(\{id\}|\*)", pattern)
    out = []
    for part in parts:
        out.append("(?P<id>.+?)" if part == "{id}" else ".*" if part == "*" else re.escape(part))
    return re.compile("".join(out) + r"\Z")


class Project:
    def __init__(self, path):
        self.path = Path(path)
        self.cfg = json.loads(self.path.read_text())
        c = self.cfg
        self.title = c.get("title") or self.path.parent.name
        self.id_rule = c.get("id_rule", "stem")
        if self.id_rule not in ("stem", "after_last_dash"):
            raise ValueError(f"{path}: unknown id_rule {self.id_rule!r}")
        work = _p(c.get("working_dir")) or self.path.parent
        self.review_dir = _p(c.get("review")) or work / "review"
        picker = c.get("picker") or {}
        self.picks_path = _p(picker.get("picks")) or self.review_dir / "picks.json"
        self.flags_path = _p(picker.get("flags"))
        self.actions = picker.get("actions") or DEFAULT_ACTIONS
        self._originals = None

    # photo ids and files
    def photo_id(self, path):
        stem = Path(path).stem
        return stem.rsplit("-", 1)[-1] if self.id_rule == "after_last_dash" else stem

    def originals(self):
        if self._originals is None:
            out = {}
            for s in self.cfg.get("originals", []):
                d = _p(s["dir"])
                if "glob" in s:
                    files = glob.glob(str(d / s["glob"]))
                else:
                    ids = [i.strip() for i in _p(s["ids_file"]).read_text().split(",") if i.strip()]
                    files = [f for i in ids for f in glob.glob(str(d / (glob.escape(i) + ".*")))]
                for f in sorted(files):
                    out.setdefault(self.photo_id(f), Path(f))
            self._originals = out
        return self._originals

    def original(self, pid):
        return self.originals().get(pid)

    def reference(self, pid):
        ai = self.cfg.get("ai_reference")
        if not ai:
            return None
        g = glob.glob(str(_p(ai["dir"]) / ai["glob"].replace("{id}", glob.escape(pid))))
        if len(g) > 1:
            raise ValueError(f"{pid}: more than one AI reference: {g}")
        return Path(g[0]) if g else None

    def edit(self, pid):
        e = self.cfg.get("edits")
        if not e:
            return None
        p = _p(e["dir"]) / e["pattern"].replace("{id}", pid)
        return p if p.exists() else None

    def edited_ids(self):
        e = self.cfg.get("edits")
        if not e or not _p(e["dir"]).is_dir():
            return set()
        rx = _pattern_regex(e["pattern"])
        return {m["id"] for f in os.listdir(_p(e["dir"])) if (m := rx.match(f))}

    # candidates
    def candidates(self):
        """{id: [file names]}, the plain candidate (shortest name) first."""
        c = self.cfg.get("candidates")
        if not c or not _p(c["dir"]).is_dir():
            return {}
        rx = _pattern_regex(c["glob"])
        known = set(self.originals())
        out = {}
        for f in sorted(os.listdir(_p(c["dir"]))):
            m = rx.match(f)
            if not m:
                continue
            pid = m["id"]
            if pid not in known:  # an id containing the pattern's separator: try known ids, longest first
                pid = next((k for k in sorted(known, key=len, reverse=True)
                            if _pattern_regex(c["glob"].replace("{id}", k.replace("*", ""))).match(f)), None)
            if pid:
                out.setdefault(pid, []).append(f)
        for v in out.values():
            v.sort(key=lambda f: (len(f), f))
        return out

    def candidate_path(self, name):
        c = self.cfg.get("candidates")
        return _p(c["dir"]) / name if c else None

    def candidate_qc(self):
        c = self.cfg.get("candidates") or {}
        qc = c.get("qc")
        if not qc:
            return {}
        p = _p(qc) if os.path.isabs(os.path.expanduser(qc)) else _p(c["dir"]) / qc
        try:
            with open(p, encoding="utf-8") as fh:
                return {r["file"]: r for r in csv.DictReader(fh)}
        except OSError:
            return {}

    def flags(self):
        if not self.flags_path:
            return {}
        try:
            return json.loads(self.flags_path.read_text())
        except (OSError, ValueError):
            return {}

    def review_ids(self):
        """Photos to review: every photo with an edit or a candidate."""
        return sorted(self.edited_ids() | set(self.candidates()))
