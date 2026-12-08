"""Locate local W:A terrain archives and decode embedded TerrainSync themes."""

from base64 import b64decode
import json
from pathlib import Path
from struct import unpack_from
from zlib import decompressobj, error as ZlibError

from level_dir import LevelDirArchive

from .worms_terrain_render import read_dir


# The indices at the end of the list depend on the texture version.
STOCK_THEMES = (
    '-Beach', '-Desert', '-Farm', '-Forest', '-Hell', 'Art', 'Cheese',
    'Construction', 'Desert', 'Dungeon', 'Easter', 'Forest', 'Fruit', 'Gulf',
    'Hell', 'Hospital', 'Jungle', 'Manhattan', 'Medieval', 'Music', 'Pirate',
    'Snow', 'Space', 'Sports', 'Tentacle', 'Time', 'Tribal', 'Urban',
)
MAX_DIR_SIZE = 16 * 1024 * 1024
TERRAIN_SYNC_TRAILER = 0x37218814


def theme_name(theme):
    index, version = theme
    if version == 0 and 0 <= index < len(STOCK_THEMES):
        return STOCK_THEMES[index]
    if version in (-1, 1) and 0 <= index <= 28:
        if index < 26:
            return STOCK_THEMES[index]
        if index == 26 and version == 1:
            return 'Tools'
        return 'Urban' if index == 28 else 'Tribal'
    raise ValueError(f'Unsupported stock terrain index/version {theme}; supply its Level.dir')


def find_level_dir(game, theme):
    name = theme_name(theme)
    directory = Path(game)
    for part in ('DATA', 'Level', name, 'Level.dir'):
        matches = [entry for entry in directory.iterdir() if entry.name.casefold() == part.casefold()]
        if len(matches) != 1:
            raise OSError(f'Expected one theme resource at {directory / part}')
        directory = matches[0]
    return directory


def _read_theme_archive(raw):
    try:
        return read_dir(raw)
    except ValueError:
        # TerrainSync archives can contain directory records outside the
        # original stock directory-table layout.
        archive = LevelDirArchive(raw)
        return {name: archive.read(name) for name in archive.names()}


def embedded_terrain_sync_theme(settings):
    """Read an embedded TerrainSync Level.dir directly from the replay settings."""
    if len(settings) < 8:
        return None
    size, marker = unpack_from('<2I', settings, len(settings) - 8)
    if marker != TERRAIN_SYNC_TRAILER:
        return None
    if not 8 <= size <= min(len(settings), 2 * MAX_DIR_SIZE):
        raise ValueError('Invalid TerrainSync replay extension length')
    records = json.loads(bytes(settings[-size:-8]))
    if not isinstance(records, list):
        raise ValueError('Invalid TerrainSync replay extension')
    for record in records:
        if not isinstance(record, dict) or record.get('module') != 'wkTerrainSync':
            continue
        files = record.get('TerrainFiles')
        if files is None:
            continue
        if not isinstance(files, dict) or not isinstance(files.get('Level.dir'), str):
            raise ValueError('TerrainSync extension has no valid Level.dir')
        try:
            compressed = b64decode(files['Level.dir'], validate=True)
            inflater = decompressobj()
            raw = inflater.decompress(compressed, MAX_DIR_SIZE + 1)
        except (ValueError, ZlibError) as error:
            raise ValueError('Invalid compressed TerrainSync Level.dir') from error
        if len(raw) > MAX_DIR_SIZE or not inflater.eof or inflater.unused_data:
            raise ValueError('Incomplete or oversized TerrainSync Level.dir')
        return _read_theme_archive(raw)
    return None
