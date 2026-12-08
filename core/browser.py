"""JSON entry point for the local server and the WebAssembly worker."""

from base64 import b64decode, b64encode
from functools import lru_cache
from io import BytesIO
import json

from PIL import Image

from maps import (DEFAULT_INFO, MAX_MAP, Level, generate_mask, metadata, open_level, png_placement_layout,
                  preview, replay_section, representable_as_lev, save_level, theme_swatches, valid_dimensions)
from map_converter.land_shape import W, H
from map_converter.theme_resources import _read_theme_archive
from map_converter.worms_terrain_render import png, read_img


def binary(text):
    return b64decode(text, validate=True) if text else None


def encoded(raw):
    return b64encode(raw).decode("ascii") if raw is not None else None


def theme_data(entries):
    return {key: encoded(bytes(value)) for key, value in entries.items()} if entries else None


@lru_cache(maxsize=6)
def decode_theme(raw):
    return _read_theme_archive(raw)


def decode_level(payload):
    return Level(payload["width"], payload["height"], binary(payload["mask"]),
                 payload["info"], payload["kind"], payload["holes"],
                 binary(payload.get("paper")), binary(payload.get("origin")),
                 palette_size=payload.get("paletteSize"))


def describe(level):
    return {
        "width": level.width, "height": level.height, "mask": encoded(level.mask),
        "info": level.info, "kind": level.kind, "holes": level.holes,
        "paper": encoded(level.paper), "origin": encoded(level.origin),
        "embeddedTheme": theme_data(level.embedded_theme),
        "paletteSize": level.palette_size,
    }


def thumbnail(raw, suffix):
    if suffix == ".wagame":
        suffix, raw, _ = replay_section(raw)
    if len(raw) > MAX_MAP:
        raise ValueError("Map file exceeds the format size limit")
    if suffix in (".png", ".bmp"):
        with Image.open(BytesIO(raw), formats=("PNG", "BMP", "DIB")) as source:
            valid_dimensions(*source.size)
            if source.mode == "P":
                if "transparency" not in source.info and not any(source.getpalette()[:3]):
                    source.info["transparency"] = 0
                source.thumbnail((220, 100), Image.Resampling.NEAREST)
            else:
                source.thumbnail((220, 100), Image.Resampling.LANCZOS)
            image = source.convert("RGBA")
    else:
        level = open_level(raw, suffix)
        stride = (level.width + 7) // 8
        image = Image.frombytes("1", (level.width, level.height), level.mask, "raw", "1", stride)
        image.thumbnail((220, 100), Image.Resampling.NEAREST)
        alpha = image.convert("L")
        image = Image.new("RGBA", image.size, "white")
        image.putalpha(alpha)
    return encoded(png(*image.size, image.tobytes()))


def dispatch(request):
    operation = request["action"]
    if operation == "generate":
        results = []
        for overrides in request["settings"]:
            info = DEFAULT_INFO | overrides
            level = Level(W, H, generate_mask(info), info, "lev")
            results.append(describe(level))
        return results
    if operation == "open":
        raw, suffix = binary(request["file"]), request["suffix"]
        return thumbnail(raw, suffix) if request.get("thumb") else describe(open_level(raw, suffix))
    if operation == "swatch":
        return encoded(theme_swatches(binary(request["theme"])))
    if operation == "placement-girder":
        source = request.get("sprite")
        raw = binary(source) if source else decode_theme(binary(request["theme"]))["bridge.img"]
        width, height, rgba = read_img(raw)
        return encoded(png(width, height, rgba))
    if operation == "holes":
        return png_placement_layout(decode_level(request["level"]))
    if operation in ("render", "save"):
        level = decode_level(request["level"])
        entries = None
        if request.get("theme"):
            entries = decode_theme(binary(request["theme"]))
        elif request.get("embeddedTheme"):
            entries = {name: binary(raw) for name, raw in request["embeddedTheme"].items()}
        if operation == "render":
            rgba = preview(level, entries, silhouette=request.get("silhouette", False))
            if request.get("viewport"):
                if level.width > 1920 or level.height > 1080:
                    image = Image.frombytes("RGBA", (level.width, level.height), rgba)
                    image.thumbnail((1920, 1080), Image.Resampling.BILINEAR)
                    return encoded(png(*image.size, image.tobytes(), compression=1))
                return encoded(png(level.width, level.height, rgba, compression=1))
            return encoded(png(level.width, level.height, rgba))
        suffix = request.get("suffix")
        if suffix is None:
            if level.kind == "png" or (level.width, level.height) != (W, H):
                suffix = ".png"
            elif representable_as_lev(level):
                return {"suffix": ".lev", "data": encoded(metadata(level.info))}
            else:
                suffix = ".bit"
        data = save_level(level, suffix, entries, silhouette=request.get("silhouette", False),
                          native_bit_ceiling=True)
        return {"suffix": suffix, "data": encoded(data)}
    raise ValueError(f"Unknown editor operation {operation!r}")


def process(message):
    try:
        return json.dumps({"result": dispatch(json.loads(message))}, separators=(",", ":"))
    except Exception as error:
        return json.dumps({"error": str(error) or type(error).__name__})
