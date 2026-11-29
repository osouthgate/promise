"""Use the canonical starter reader in temporary copies of the minimap."""

import json
import shlex
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MINIMAP = REPO / "examples" / "minimap"
SKILL = REPO / "skills" / "promise"
READER = SKILL / "templates" / "starter-map" / "capability_find.py"
PREVIEW = SKILL / "scripts" / "lookup_preview.py"


def install_reader(project: Path) -> None:
    shutil.copyfile(READER, project / READER.name)
    shutil.copyfile(PREVIEW, project / PREVIEW.name)


def write_config(project: Path) -> None:
    config = json.loads((MINIMAP / "promise.config.json").read_text(encoding="utf-8"))
    for key in ("find", "row", "nextId", "learn", "refsSync", "code"):
        command = shlex.split(config["map"][key])
        config["map"][key] = shlex.join([sys.executable, READER.name, *command[2:]])
    config["map"]["checks"] = [
        shlex.join([sys.executable, READER.name, *shlex.split(command)[2:]])
        for command in config["map"]["checks"]
    ]
    (project / "promise.config.json").write_text(json.dumps(config), encoding="utf-8")


def copy_minimap(project: Path) -> None:
    shutil.copytree(MINIMAP, project, dirs_exist_ok=True)
    install_reader(project)
    write_config(project)
