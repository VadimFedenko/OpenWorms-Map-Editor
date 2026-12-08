"""Read a selected W:A installation for the loopback editor."""

from collections import OrderedDict
from functools import lru_cache
import os
from pathlib import Path
import re
import secrets
import stat
from tempfile import NamedTemporaryFile
from threading import Lock

from browser import binary, describe, encoded, thumbnail
from convert import read_source
from maps import MAX_MAP, MAX_THEME, open_level
from map_converter.worms_terrain_render import read_bounded


MAP_EXTENSIONS = {".bit", ".lev", ".png", ".bmp"}
OUTPUT_EXTENSIONS = {".bit", ".lev", ".png"}
SOURCE_NAMES = {"saved": "SavedLevels", "games": "Games", "imports": "Import"}
PAGE_SIZE = 8
SESSIONS = OrderedDict()
SESSION_LOCK = Lock()


def segment(value):
    if (not isinstance(value, str) or not value or value.endswith((".", " ")) or
            re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or Path(value).is_reserved()):
        raise ValueError("Invalid folder or file name")
    return value


def regular(path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)


def find_child(parent, name, directory=False):
    direct = parent / segment(name)
    if regular(direct, directory):
        return direct
    for candidate in parent.iterdir():
        if candidate.name.casefold() == name.casefold() and regular(candidate, directory):
            return candidate
    return None


def required_child(parent, name, directory=False):
    child = find_child(parent, name, directory)
    if child is None:
        raise ValueError(f"{name} is unavailable in the selected folder")
    return child


def natural_key(name):
    return tuple((0, int(part)) if part.isdecimal() else (1, part)
                 for part in re.split(r"(\d+)", name.casefold()))


@lru_cache(maxsize=24)
def directory_index(folder, source, mtime):
    # Read a single directory. The mtime lets adjacent pages reuse its index.
    del mtime
    entries = []
    extensions = {".wagame"} if source == "games" else MAP_EXTENSIONS
    with os.scandir(folder) as listing:
        for item in listing:
            if item.is_dir(follow_symlinks=False) and regular(Path(item.path), True):
                entries.append((item.name, "directory"))
            elif Path(item.name).suffix.lower() in extensions and item.is_file(follow_symlinks=False):
                entries.append((item.name, "file"))
    entries.sort(key=lambda item: (item[1], natural_key(item[0])))
    return tuple(entries)


class Installation:
    def __init__(self, path):
        source = Path(path)
        if not source.is_absolute() or source.drive.startswith("\\"):
            raise ValueError("Enter the full path to a local Worms Armageddon installation")
        self.root = source.resolve(strict=True)
        data = required_child(self.root, "DATA", True)
        self.themes = required_child(data, "Level", True)
        user = required_child(self.root, "User", True)
        self.folders = {key: find_child(user, name, True) for key, name in SOURCE_NAMES.items()}

    def folder(self, request):
        source = request["source"]
        base = self.folders.get(source)
        parts = request.get("parts", [])
        if base is None or not isinstance(parts, list) or len(parts) > 24:
            raise ValueError("This library folder is unavailable")
        if base.resolve(strict=True) != base:
            raise ValueError("The library folder moved. Reconnect your game folder.")
        for name in parts:
            base = required_child(base, name, True)
        return base

    def page(self, folder, request):
        items = directory_index(folder, request["source"], folder.stat().st_mtime_ns)
        size = min(10, max(1, int(request.get("size", PAGE_SIZE))))
        pages = max(1, (len(items) + size - 1) // size)
        page = min(pages - 1, max(0, int(request.get("page", 0))))
        start = page * size
        entries = [{"name": name, "kind": kind} for name, kind in items[start:start + size]]
        return {"entries": entries, "page": page, "pages": pages}

    def theme(self, name):
        if self.themes.resolve(strict=True) != self.themes:
            raise ValueError("The terrain folder moved. Reconnect your game folder.")
        folder = find_child(self.themes, name, True)
        archive = find_child(folder, "Level.dir") if folder else None
        return encoded(read_bounded(archive, MAX_THEME)) if archive else None

    def lookup(self, folder, request):
        choices = [name.casefold() for name in request["names"]]
        available = {name.casefold(): name for name, kind in directory_index(
            folder, request["source"], folder.stat().st_mtime_ns) if kind == "file"}
        return next((available[key] for key in choices if key in available), None)

    def open(self, folder, request):
        path = required_child(folder, request["name"])
        suffix = path.suffix.lower()
        extensions = {".wagame"} if request["source"] == "games" else MAP_EXTENSIONS
        if suffix not in extensions:
            raise ValueError("Choose a supported map or replay")
        small = request.get("thumb", False)
        raw = read_source(path, thumbnail=small)
        return thumbnail(raw, suffix) if small else describe(open_level(raw, suffix))

    def write(self, folder, request):
        name = segment(request["name"])
        target = folder / name
        if request["source"] != "saved" or target.suffix.lower() not in OUTPUT_EXTENSIONS:
            raise ValueError("Save a BIT, LEV or PNG file to SavedLevels")
        data = binary(request["data"])
        if not data or len(data) > MAX_MAP:
            raise ValueError("The output map is empty or larger than 32 MB")
        existing = find_child(folder, name)
        replace = bool(request.get("replace", False))
        if existing and not replace:
            return {"exists": existing.name}
        if existing:
            target = existing
        pending = None
        try:
            with NamedTemporaryFile(dir=folder, delete=False) as stream:
                pending = Path(stream.name)
                stream.write(data)
            if replace and existing:
                if not regular(target):
                    raise ValueError("The selected file changed before it could be saved")
                os.replace(pending, target)
            elif os.name == "nt":
                os.rename(pending, target)
            else:
                # Linking on the same volume publishes a complete file exclusively.
                os.link(pending, target)
        except FileExistsError:
            return {"exists": name}
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        directory_index.cache_clear()
        return {"name": target.name}

def installation_request(request):
    action = request["action"]
    if action == "local_attach":
        path = request["path"].strip().strip('"')
        installation = Installation(path)
        token = secrets.token_urlsafe(24)
        with SESSION_LOCK:
            if len(SESSIONS) >= 16:
                SESSIONS.popitem(last=False)
            SESSIONS[token] = installation
        return dict(token=token, path=str(installation.root), name=installation.root.name,
                    sources=[key for key, folder in installation.folders.items() if folder])
    with SESSION_LOCK:
        installation = SESSIONS.get(request["token"])
    if installation is None:
        raise ValueError("The connection expired. Reconnect your game folder.")
    if action == "local_theme":
        return installation.theme(request["name"])
    methods = {
        "local_page": installation.page, "local_lookup": installation.lookup,
        "local_open": installation.open, "local_write": installation.write,
    }
    if action not in methods:
        raise ValueError("Unknown installation operation")
    return methods[action](installation.folder(request), request)
