"""Convert Worms Armageddon map files in a terminal."""

import argparse
import json
from pathlib import Path
from struct import unpack
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "core"))

from maps import MAX_HOLE_COLORS, MAX_MAP, MAX_PLACEMENT_SITES, MAX_THEME, open_level, save_level
from map_converter.theme_resources import _read_theme_archive, find_level_dir
from map_converter.worms_terrain_render import read_bounded


def read_source(path, *, thumbnail=False):
    if path.suffix.lower() != ".wagame":
        return read_bounded(path, MAX_MAP)
    with path.open("rb") as stream:
        header = stream.read(8)
        if len(header) != 8:
            raise ValueError("Truncated WAgame header")
        if header[:2] != b"WA":
            raise ValueError("Invalid WAgame header")
        map_size, = unpack("<I", header[4:])
        if not map_size:
            raise ValueError("This replay has no embedded map")
        if not 4 <= map_size <= MAX_MAP:
            raise ValueError("Invalid WAgame map block length")
        map_payload = stream.read(map_size)
        settings_length = stream.read(4)
        if len(settings_length) != 4:
            raise ValueError("Truncated WAgame settings length")
        if thumbnail:
            return header + map_payload + bytes(4)
        settings_size, = unpack("<I", settings_length)
        if settings_size > 2 * MAX_THEME:
            raise ValueError("WAgame settings block exceeds the size limit")
        return header + map_payload + settings_length + stream.read(settings_size)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    convert = commands.add_parser("convert", help="convert or extract a map")
    convert.add_argument("input", type=Path)
    convert.add_argument("output", type=Path)
    themes = convert.add_mutually_exclusive_group()
    themes.add_argument("--game-dir", type=Path, help="read the matching texture from DATA/Level")
    themes.add_argument("--level-dir", type=Path, help="use a specific Level.dir archive")
    themes.add_argument("--silhouette", action="store_true", help="export a white terrain mask")
    convert.add_argument("--rgba", action="store_true", help="preserve full RGBA in PNG instead of indexing")
    convert.add_argument("--holes", type=int, choices=range(MAX_PLACEMENT_SITES + 1), metavar="0–300",
                         help="set the placement target when saving a PNG map as PNG")
    convert.add_argument("--force", action="store_true", help="replace the output if it exists")
    inspect = commands.add_parser("inspect", help="print level settings as JSON")
    inspect.add_argument("input", type=Path)
    args = parser.parse_args(argv)
    try:
        source = read_source(args.input)
        level = open_level(source, args.input.suffix)
        if args.command == "inspect":
            print(json.dumps({"format": level.kind, "width": level.width, "height": level.height,
                              "holes": level.holes, "metadata": level.info}, indent=2))
            return
        if args.input.resolve() == args.output.resolve():
            raise ValueError("Input and output must be different files")
        if args.holes is not None:
            if level.kind != "png" or args.output.suffix.lower() != ".png":
                raise ValueError("Only PNG maps support a custom placement target")
            if (level.palette_size or 0) > MAX_HOLE_COLORS:
                raise ValueError("Placement holes require a palette of up to 96 terrain colors")
            level.holes = args.holes
        entries = None
        if args.output.suffix.lower() == ".png" and level.kind != "png" and not args.silhouette:
            entries = level.embedded_theme
            archive = args.level_dir
            if archive is None and entries is None and args.game_dir:
                theme = level.info["soil_texture_index"], level.info["terrain_version"]
                archive = find_level_dir(args.game_dir, theme)
            if archive:
                entries = _read_theme_archive(read_bounded(archive, MAX_THEME))
        output = save_level(level, args.output.suffix, entries, silhouette=args.silhouette,
                            rgba_png=args.rgba)
        with args.output.open("wb" if args.force else "xb") as stream:
            stream.write(output)
        print(args.output)
    except (OSError, KeyError, ValueError, ImportError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
