"""Assemble the static site for GitHub Pages or another HTTP host."""

import argparse
from pathlib import Path
from shutil import copytree

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def build(runtime=None):
    DIST.mkdir(exist_ok=True)
    copytree(ROOT / "web", DIST, dirs_exist_ok=True)
    copytree(ROOT / "core", DIST / "core", dirs_exist_ok=True,
             ignore=lambda _, names: [name for name in names if name == "__pycache__"])
    (DIST / ".nojekyll").touch()
    if runtime:
        copytree(runtime, DIST / "runtime", dirs_exist_ok=True)
        (DIST / "runtime" / "local.txt").write_text("0.27.7\n", encoding="ascii")
    return DIST


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, help="copy a local Pyodide 0.27.7 distribution")
    args = parser.parse_args()
    print(build(args.runtime))
