"""Assemble the static site for GitHub Pages or another HTTP host."""

import argparse
from hashlib import sha256
from pathlib import Path
from shutil import copytree

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def build(runtime=None):
    DIST.mkdir(exist_ok=True)
    web = ROOT / "web"
    core = ROOT / "core"
    digest = sha256()
    for folder in (web, core):
        for source in sorted(folder.rglob("*")):
            if source.is_file() and "__pycache__" not in source.parts:
                digest.update(source.relative_to(ROOT).as_posix().encode() + b"\0")
                digest.update(sha256(source.read_bytes()).digest())

    assets = Path("assets") / digest.hexdigest()[:16]
    copytree(web, DIST / assets, dirs_exist_ok=True,
             ignore=lambda _, names: [name for name in names if name == "index.html"])
    copytree(core, DIST / assets / "core", dirs_exist_ok=True,
             ignore=lambda _, names: [name for name in names if name == "__pycache__"])
    index = (web / "index.html").read_text(encoding="utf-8")
    for name in ("app.js", "style.css"):
        index = index.replace(f'"./{name}"', f'"./{assets.as_posix()}/{name}"')
    (DIST / "index.html").write_text(index, encoding="utf-8")
    (DIST / ".nojekyll").touch()
    if runtime:
        if runtime.resolve() != (DIST / "runtime").resolve():
            copytree(runtime, DIST / "runtime", dirs_exist_ok=True)
        (DIST / "runtime" / "local.txt").write_text("0.27.7\n", encoding="ascii")
    return DIST


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, help="copy a local Pyodide 0.27.7 distribution")
    args = parser.parse_args()
    print(build(args.runtime))
