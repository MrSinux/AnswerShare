"""Build the static dashboard: the page template plus one data.json file."""

from __future__ import annotations

import json
import shutil
from importlib import resources
from pathlib import Path

from .config import Project
from .memo import build_memo, firstparty_verdicts
from .report import build_report
from .store import Store

ASSETS = ("index.html", "app.js", "style.css")


def build_site(project: Project, out: Path, demo: bool = False) -> Path:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with Store(project.db_path) as store:
        report = build_report(project, store)
    report["demo"] = demo
    report["memo"] = build_memo(report)
    report["firstparty_check"] = firstparty_verdicts(report)
    payload = json.dumps(report, separators=(",", ":"))
    (out / "data.json").write_text(payload, encoding="utf-8", newline="\n")
    # data.js lets index.html open straight from disk (file://), where fetch() is blocked.
    (out / "data.js").write_text(f"window.ANSWERSHARE_DATA = {payload};\n", encoding="utf-8", newline="\n")
    web = resources.files("answershare").joinpath("web")
    for name in ASSETS:
        src = web.joinpath(name)
        if src.is_file():
            with resources.as_file(src) as path:
                shutil.copyfile(path, out / name)
    return out
