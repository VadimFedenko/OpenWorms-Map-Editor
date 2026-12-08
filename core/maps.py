"""Map models, preview rendering and file conversion shared by both clients."""

from dataclasses import dataclass, field, replace
from hashlib import sha256
from io import BytesIO
from struct import error as StructError, pack, unpack_from
from zlib import crc32, compress

import numpy as np
from PIL import Image

from bit_writer import encode_bit
from map_converter.land_shape import W, H, generate_controls, raster
from map_converter.render_map import read_map, render
from map_converter.spawn_geometry import MAX_PLACEMENT_SITES, spare_site_centers
from map_converter.theme_resources import embedded_terrain_sync_theme, _read_theme_archive
from map_converter.worms_bit import META, NAMES
from map_converter.worms_spawn import spare_sites
from map_converter.worms_terrain_render import png, read_img


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_PIXELS = 32_000_000
MAX_MAP = 32 * 1024 * 1024
MAX_CLASSIC = 4 * 1024 * 1024
MAX_THEME = 16 * 1024 * 1024
CLASSIC_HOLES = 18
MAX_HOLE_COLORS = 96
DEFAULT_INFO = dict(zip(NAMES, (324508639, 0, 0, 0, 1, 50, 40, 0, 6, 0, 0)))


def valid_dimensions(width, height):
    if not (0 < width <= 32704 and 0 < height <= 32704 and width * height <= MAX_PIXELS):
        raise ValueError("Map exceeds the editor's size limit of 32 million pixels")


def metadata(info):
    try:
        return META.pack(*(info[key] for key in NAMES))
    except (TypeError, KeyError, ValueError, OverflowError, StructError) as error:
        raise ValueError("Invalid W:A level settings") from error


def unpack_metadata(raw):
    return dict(zip(NAMES, META.unpack_from(raw)))


def generate_mask(info):
    cavern = info["cavern_flag"]
    points = generate_controls(info["land_seed"], cavern, info["style"])
    return b"".join(raster(points, bool(cavern)))


def chunk(kind, raw):
    return pack(">I", len(raw)) + kind + raw + pack(">I", crc32(kind + raw))


def png_chunks(raw):
    if not raw.startswith(PNG_MAGIC):
        raise ValueError("Expected a PNG map")
    offset = len(PNG_MAGIC)
    while offset + 12 <= len(raw):
        size, kind = unpack_from(">I4s", raw, offset)
        end = offset + 12 + size
        if end > len(raw):
            raise ValueError("Truncated PNG chunk")
        yield kind, raw[offset + 8:end - 4]
        if kind == b"IEND":
            return
        offset = end
    raise ValueError("PNG has no complete end chunk")


def image_fingerprint(chunks):
    digest = sha256()
    for kind, raw in chunks:
        if kind in (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"waLV", b"w2lv"):
            digest.update(pack(">I4s", len(raw), kind))
            digest.update(raw)
    return digest.digest()


@dataclass
class Level:
    width: int
    height: int
    mask: bytes
    info: dict = field(default_factory=DEFAULT_INFO.copy)
    kind: str = "bit"
    holes: int = CLASSIC_HOLES
    paper: bytes | None = None
    origin: bytes | None = None
    embedded_theme: dict | None = None
    palette_size: int | None = None

    def __post_init__(self):
        valid_dimensions(self.width, self.height)
        if len(self.mask) != ((self.width + 7) // 8) * self.height:
            raise ValueError("Invalid packed terrain mask size")
        if self.kind != "png":
            self.holes = CLASSIC_HOLES
            self.palette_size = None
        if not 0 <= self.holes <= MAX_PLACEMENT_SITES:
            raise ValueError("Worm placement target must be from 0 to 300")

    def pixels(self):
        rows = np.frombuffer(self.mask, np.uint8).reshape(self.height, -1)
        return np.unpackbits(rows, axis=1, count=self.width)


def png_color_count(image, chunks, rgba, transparent, indexed_background):
    if image.mode == "P":
        palette = next((data for kind, data in chunks if kind == b"PLTE"), b"")
        size = len(palette) // 3
        alpha = next((data for kind, data in chunks if kind == b"tRNS"), b"")
        excluded = {i for i, value in enumerate(alpha[:size]) if not value}
        if indexed_background and size:
            excluded.add(0)
        return size - len(excluded)
    seen = set()
    step = max(1, 262144 // image.width)
    for y in range(0, image.height, step):
        colors = rgba[y:y + step][~transparent[y:y + step], :3]
        if not len(colors):
            continue
        distinct = Image.frombytes("RGB", (len(colors), 1), colors.tobytes()).getcolors(MAX_HOLE_COLORS)
        if distinct is None:
            return MAX_HOLE_COLORS + 1
        seen.update(rgb for _, rgb in distinct)
        if len(seen) > MAX_HOLE_COLORS:
            return MAX_HOLE_COLORS + 1
    return len(seen)


def read_png(raw):
    chunks = list(png_chunks(raw))
    if not chunks or chunks[0][0] != b"IHDR" or len(chunks[0][1]) != 13:
        raise ValueError("Invalid PNG image header")
    width, height = unpack_from(">II", chunks[0][1])
    valid_dimensions(width, height)
    map_chunk = next((data for kind, data in chunks if kind in (b"waLV", b"w2lv")), None)
    info = DEFAULT_INFO.copy()
    info.update(style=0xFFFFFFFF, object_percentage=0, bridge_percentage=0)
    holes = 0
    if map_chunk is not None and len(map_chunk) >= META.size:
        info = unpack_metadata(map_chunk)
        holes = (min(MAX_PLACEMENT_SITES, int.from_bytes(map_chunk[40:42], "little"))
                 if len(map_chunk) > 40 else CLASSIC_HOLES)
    with Image.open(BytesIO(raw)) as image:
        rgba = np.array(image.convert("RGBA"))
        transparent = rgba[:, :, 3] == 0
        indexed_background = (image.mode == "P" and "transparency" not in image.info
                              and not any(image.getpalette()[:3]))
        if indexed_background:
            transparent |= np.asarray(image) == 0
        elif not transparent.any() and map_chunk is None:
            # A common import format is a solid foreground on opaque black.
            transparent = ~np.any(rgba[:, :, :3], axis=2)
        palette_size = png_color_count(image, chunks, rgba, transparent, indexed_background)
    rgba[transparent] = 0
    mask = np.packbits(~transparent, axis=1).tobytes()
    provenance = next((data for kind, data in chunks if kind == b"owMS"), b"")
    origin = None
    if len(provenance) >= 33 and provenance[:32] == image_fingerprint(chunks):
        tag = provenance[32]
        candidate = provenance[33:]
        if tag == 1 and 71 <= len(candidate) <= MAX_CLASSIC:
            origin = candidate
        if tag == 2 and len(candidate) == META.size:
            origin = candidate
    return Level(width, height, mask, info, "png", holes, png(width, height, rgba.tobytes()),
                 origin, palette_size=palette_size)


def png_placement_layout(level):
    water = min(100, max(0, level.info["water_level"]))
    dry_height = level.height * (100 - water) // 100
    if (level.kind != "png" or not level.holes or (level.palette_size or 0) > MAX_HOLE_COLORS
            or level.width <= 80 or dry_height <= 80):
        return {"target": 0, "sites": []}
    solid = level.pixels().view(np.bool_)
    seed = level.info["land_seed"]
    if solid.all() or not solid.any():
        natural = ()
        spare = spare_site_centers(level.width, dry_height, seed, natural, level.holes)
    else:
        natural, spare = spare_sites(solid, seed, level.holes, dry_height=dry_height)
    return {"target": len(natural) + len(spare), "sites": spare}


def replay_section(raw):
    if len(raw) < 16 or raw[:2] != b"WA":
        raise ValueError("Invalid WAgame header")
    version, map_size = unpack_from("<HI", raw, 2)
    if not 2 <= version <= 20:
        raise ValueError(f"Unsupported WAgame format version {version}")
    settings_start = 8 + map_size
    if not map_size:
        raise ValueError("This replay has no embedded map")
    if map_size < 4 or map_size > MAX_MAP or settings_start + 4 > len(raw):
        raise ValueError("Truncated or oversized WAgame map block")
    settings_size, = unpack_from("<I", raw, settings_start)
    settings_end = settings_start + 4 + settings_size
    if settings_size > 2 * MAX_THEME or settings_end > len(raw):
        raise ValueError("Truncated or oversized WAgame settings block")
    map_type, = unpack_from("<I", raw, 8)
    payload = raw[12:settings_start]
    if map_type == 2 and len(payload) == META.size + 1:
        payload = payload[:META.size]
    suffix = {1: ".bit", 2: ".lev", 3: ".png"}.get(map_type)
    if suffix is None:
        raise ValueError(f"Unsupported WAgame map type 0x{map_type:08X}")
    entries = embedded_terrain_sync_theme(memoryview(raw)[settings_start + 4:settings_end])
    return suffix, payload, entries


def open_level(raw, suffix):
    suffix = suffix.lower()
    embedded = None
    if suffix == ".wagame":
        suffix, raw, embedded = replay_section(raw)
    if len(raw) > MAX_MAP or (suffix in (".bit", ".lev") and len(raw) > MAX_CLASSIC):
        raise ValueError("Map file exceeds the format size limit")
    if suffix == ".png":
        result = read_png(raw)
    elif suffix == ".bmp":
        with Image.open(BytesIO(raw), formats=("BMP", "DIB")) as image:
            valid_dimensions(*image.size)
            result = read_png(png(*image.size, image.convert("RGBA").tobytes()))
    else:
        info, width, height, rows, _ = read_map(raw, suffix)
        result = Level(width, height, b"".join(rows), info, suffix[1:], origin=raw)
    result.embedded_theme = embedded
    return result


def preview(level, entries=None, *, silhouette=False):
    if silhouette or (entries is None and level.kind != "png"):
        solid = level.pixels() * np.uint8(255)
        return np.repeat(solid[:, :, None], 4, axis=2).tobytes()
    if level.kind == "png" and level.paper is not None:
        with Image.open(BytesIO(level.paper)) as paper:
            if paper.size != (level.width, level.height):
                raise ValueError("Source image has different dimensions from its mask")
            rgba = np.array(paper.convert("RGBA"))
        solid = level.pixels() != 0
        rgba[~solid] = 0
        rgba[solid & (rgba[:, :, 3] == 0)] = 255
        return rgba.tobytes()
    stride = level.width // 8
    if (level.width, level.height) != (W, H):
        raise ValueError("Classic theme rendering requires a 1920 × 696 map")
    rows = [level.mask[start:start + stride] for start in range(0, len(level.mask), stride)]
    return render(level.info, level.width, level.height, rows, entries,
                  editor_sites=CLASSIC_HOLES, legacy_thinning=level.info["terrain_version"] == -1)[0]


def theme_swatches(raw):
    entries = _read_theme_archive(raw)
    width, height, rgba = read_img(entries["text.img"])
    image = Image.frombytes("RGBA", (width, height), rgba)
    image.thumbnail((180, 90))
    return png(*image.size, image.tobytes())


def indexed_png(level, rgba):
    pixels = np.frombuffer(rgba, np.uint8).reshape(level.height, level.width, 4)
    solid = pixels[:, :, 3] != 0
    foreground = pixels[solid, :3]
    indices = np.zeros(solid.shape, np.uint8)
    if foreground.size:
        # Find at most 113 distinct RGB triples. More than 112 requires
        # quantization, so no complete histogram is needed on large maps.
        used = Image.frombytes("RGB", (len(foreground), 1), foreground.tobytes()).getcolors(113)
        if used is not None and len(used) <= 112:
            colors = np.array(sorted(color for _, color in used), np.uint8)
            weights = np.array([65536, 256, 1], np.uint32)
            indices[solid] = np.searchsorted(colors @ weights, foreground @ weights) + 1
            palette = colors.tobytes()
        else:
            # Quantize only foreground samples so transparency gets its own index.
            columns = min(4096, len(foreground))
            lines = (len(foreground) + columns - 1) // columns
            flat = foreground.tobytes().ljust(columns * lines * 3, b"\0")
            sample = Image.frombytes("RGB", (columns, lines), flat)
            quantized = sample.quantize(colors=112, dither=Image.Dither.NONE)
            indices[solid] = np.asarray(quantized).ravel()[:len(foreground)] + 1
            palette = bytes(quantized.getpalette()[:112 * 3])
    else:
        palette = b"\xff\xff\xff"
    scanlines = b"".join(b"\0" + row.tobytes() for row in indices)
    return [
        (b"IHDR", pack(">IIBBBBB", level.width, level.height, 8, 3, 0, 0, 0)),
        (b"PLTE", b"\0\0\0" + palette),
        (b"tRNS", b"\0"),
        (b"IDAT", compress(scanlines, 6)),
    ]


def representable_as_lev(level):
    return ((level.width, level.height) == (W, H) and level.info["style"] in range(4)
            and level.info["cavern_flag"] in (0, 1) and level.mask == generate_mask(level.info))


def _with_bit_ceiling(level):
    """Encode W:A's eight-row monochrome ceiling in the exported mask."""
    if (level.width, level.height) != (W, H) or not level.info["no_indestructible_borders"]:
        return level
    ceiling_size = 8 * (W // 8)
    ceiling = b"\xff" * ceiling_size
    filled = level.mask.startswith(ceiling)
    cavern = bool(level.info["cavern_flag"])
    if filled == cavern:
        return level
    upper_rows = ceiling if cavern else bytes(ceiling_size)
    return replace(level, mask=upper_rows + level.mask[ceiling_size:])


def save_level(level, suffix, entries=None, *, silhouette=False, rgba_png=False, native_bit_ceiling=False):
    suffix = suffix.lower()
    header = metadata(level.info)
    if suffix in (".bit", ".lev") and level.kind == "png" and level.origin:
        original_suffix = ".lev" if len(level.origin) == META.size else ".bit"
        original = open_level(level.origin, original_suffix)
        original.info.update((key, value) for key, value in level.info.items() if key not in ("land_seed", "style"))
        if suffix == ".bit" or representable_as_lev(original):
            return save_level(original, suffix, native_bit_ceiling=native_bit_ceiling)
    if suffix == ".lev":
        if not representable_as_lev(level):
            raise ValueError("LEV stores a generated layout. Save edited or imported terrain as BIT or PNG.")
        return header
    if suffix == ".bit":
        if native_bit_ceiling:
            level = _with_bit_ceiling(level)
        if level.kind == "bit" and level.origin:
            existing = open_level(level.origin, ".bit")
            if level.mask == existing.mask:
                return header + level.origin[META.size:]
        return encode_bit(header, level.width, level.height, level.mask)
    if suffix != ".png":
        raise ValueError("Output must be .PNG, .BIT or .LEV")
    rgba = preview(level, entries, silhouette=silhouette)
    chunks = list(png_chunks(png(level.width, level.height, rgba)))[:-1] if rgba_png else indexed_png(level, rgba)
    wire_info = level.info.copy()
    # Colour exports already include fallback holes baked into their pixels.
    # A raw silhouette retains its requested in-game placement target.
    baked = entries is not None and level.kind != "png" and not silhouette
    palette = next((data for kind, data in chunks if kind == b"PLTE"), None)
    palette_limited = (level.palette_size or 0) > MAX_HOLE_COLORS or (
        palette is not None and len(palette) // 3 - 1 > MAX_HOLE_COLORS)
    wire_holes = 0 if baked or palette_limited else level.holes
    chunks.insert(1, (b"waLV", metadata(wire_info) + pack("<H", wire_holes)))
    if level.kind == "png":
        origin = level.origin
    elif level.kind == "lev" and representable_as_lev(level):
        origin = header
    elif (level.width, level.height) == (W, H):
        origin = save_level(level, ".bit")
    else:
        origin = None
    if origin:
        tag = 2 if len(origin) == META.size else 1
        payload = image_fingerprint(chunks) + bytes([tag]) + origin
        chunks.insert(2, (b"owMS", payload))
    return PNG_MAGIC + b"".join(chunk(kind, raw) for kind, raw in chunks) + chunk(b"IEND", b"")
