from io import BytesIO
from pathlib import Path
import sys
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from maps import DEFAULT_INFO, Level, generate_mask, metadata, open_level, png_placement_layout, save_level
from map_converter.theme_resources import _read_theme_archive, find_level_dir, theme_name
from map_converter.worms_spawn import natural_sites
from map_converter.worms_terrain_render import terrain_base
from browser import binary, describe, dispatch


class ConversionTests(unittest.TestCase):
    def test_fringe_at_short_runs_closed_ceiling_and_transparent_atlas_pixels(self):
        columns = ["1111111", "0100000", "0110000", "1111000", "0011111", "0001110"]
        width, height = len(columns), len(columns[0])
        mask = np.array([[pixel == "1" for pixel in column] for column in columns]).T
        rows = [row.tobytes() for row in np.packbits(mask, axis=1)]
        colors = np.array([(0, 0, 0, 0), (1, 0, 0, 255), (2, 0, 0, 255), (3, 0, 0, 255)], np.uint8)
        ground = (256, 256, colors[1].tobytes() * (256 * 256))
        fringe = np.zeros((16, 129, 4), np.uint8)
        fringe[:4, :64] = colors[2]
        fringe[-4:, 64:128] = colors[3]
        fringe[1, 4] = colors[0]
        edge = (129, 16, fringe.tobytes())
        common = ["0200000", "0230000", "2233000", "0020211", "0002230"]
        for ceiling, legacy, expected in (
            (False, False, ["2221111", *common]),
            (False, True, ["2222111", *common]),
            (True, False, ["1111111", *common[:2], "1113000", *common[3:]]),
        ):
            with self.subTest(ceiling=ceiling, legacy=legacy):
                indices = np.array([[int(pixel) for pixel in column] for column in expected]).T
                actual = terrain_base(width, height, rows, ground, edge,
                                      closed_ceiling=ceiling, legacy_thinning=legacy)
                self.assertEqual(actual, colors[indices].tobytes())

    def test_natural_sites_keep_search_order_and_water_limit(self):
        solid = np.zeros((320, 640), bool)
        solid[215:] = True
        solid[135:210, 220:360] = True
        solid[143:215, 24:100] = True
        self.assertEqual(natural_sites(solid, 1234567, 7),
                         [(249, 108), (330, 108), (384, 180), (465, 180), (546, 180), (40, 116), (130, 180)])
        self.assertEqual(natural_sites(solid, 1234567, 7, 235),
                         [(249, 108), (330, 108), (384, 180), (465, 175), (546, 175), (40, 116), (130, 175)])
        self.assertEqual(natural_sites(solid, 1234567, 7, 95), [])

    def test_png_placement_preview_and_metadata_are_separate(self):
        image = Image.new("RGB", (640, 480), (50, 90, 110))
        raw = BytesIO()
        image.save(raw, format="PNG")
        level = open_level(raw.getvalue(), ".png")
        self.assertEqual(level.holes, 0)
        level.holes = 300
        level.info["land_seed"] = 1
        layout = png_placement_layout(level)
        self.assertTrue(8 <= layout["target"] <= 13)
        self.assertEqual(layout["target"], len(layout["sites"]))
        level.info["land_seed"] = 2
        self.assertNotEqual(png_placement_layout(level)["sites"], layout["sites"])
        restored = open_level(save_level(level, ".png"), ".png")
        self.assertEqual((restored.holes, restored.info["land_seed"]), (300, 2))
        self.assertEqual(restored.mask, level.mask)
        self.assertEqual(Level(640, 480, level.mask, kind="bit", holes=50).holes, 18)

    def test_png_holes_disable_above_96_terrain_colors(self):
        for count in (96, 97):
            image = Image.new("P", (count + 1, 1))
            image.putdata(range(count + 1))
            image.putpalette([channel for value in range(count + 1) for channel in (value, 4, 8)])
            raw = BytesIO()
            image.save(raw, format="PNG", transparency=count)
            level = open_level(raw.getvalue(), ".png")
            self.assertEqual(level.palette_size, count)
            level.holes = 300
            saved = open_level(save_level(level, ".png"), ".png")
            self.assertEqual(saved.holes, 300 if count == 96 else 0)

    def test_generated_level_round_trip(self):
        original = metadata(DEFAULT_INFO | {"cavern_flag": 1, "style": 2})
        level = open_level(original, ".lev")
        bitmap = open_level(save_level(level, ".bit"), ".bit")
        self.assertEqual(bitmap.mask, level.mask)
        self.assertEqual(save_level(bitmap, ".lev"), original)
        color = save_level(level, ".png")
        self.assertEqual(save_level(open_level(color, ".png"), ".lev"), original)

    def test_edited_bitmap_preserves_pixels_and_rejects_lev(self):
        mask = bytearray(generate_mask(DEFAULT_INFO))
        mask[0] ^= 0x80
        level = Level(1920, 696, bytes(mask))
        self.assertEqual(open_level(save_level(level, ".bit"), ".bit").mask, level.mask)
        with self.assertRaisesRegex(ValueError, "generated layout"):
            save_level(level, ".lev")

    def test_editor_save_chooses_format_from_the_map(self):
        source = metadata(DEFAULT_INFO)
        seeded = open_level(source, ".lev")
        generated = dispatch({"action": "save", "level": describe(seeded)})
        self.assertEqual(generated["suffix"], ".lev")
        self.assertEqual(binary(generated["data"]), source)

        edited_mask = bytes([seeded.mask[0] ^ 0x80]) + seeded.mask[1:]
        edited = Level(seeded.width, seeded.height, edited_mask, seeded.info)
        monochrome = dispatch({"action": "save", "level": describe(edited)})
        self.assertEqual(monochrome["suffix"], ".bit")
        self.assertEqual(open_level(binary(monochrome["data"]), ".bit").mask, edited_mask)

        color = open_level(save_level(seeded, ".png"), ".png")
        color.mask = edited_mask
        color.origin = None
        painted = dispatch({"action": "save", "level": describe(color)})
        self.assertEqual(painted["suffix"], ".png")
        self.assertEqual(open_level(binary(painted["data"]), ".png").mask, edited_mask)

    def test_editor_exports_a_native_bit_ceiling_and_a_flag_only_png(self):
        original = generate_mask(DEFAULT_INFO)
        info = DEFAULT_INFO | {"cavern_flag": 1}
        bitmap = Level(1920, 696, original, info)
        ceiling = b"\xff" * (8 * 1920 // 8)

        saved = dispatch({"action": "save", "level": describe(bitmap)})
        self.assertEqual(saved["suffix"], ".bit")
        exported = open_level(binary(saved["data"]), ".bit")
        self.assertEqual(exported.mask, ceiling + original[len(ceiling):])
        self.assertEqual((exported.info["cavern_flag"], exported.info["no_indestructible_borders"]), (1, 1))

        saved = dispatch({"action": "save", "level": describe(bitmap), "suffix": ".png"})
        color = open_level(binary(saved["data"]), ".png")
        self.assertEqual(color.mask, original)
        self.assertEqual(color.info["cavern_flag"], 1)

        exported.info["cavern_flag"] = 0
        saved = dispatch({"action": "save", "level": describe(exported), "suffix": ".bit"})
        opened = open_level(binary(saved["data"]), ".bit")
        self.assertEqual(opened.mask, bytes(len(ceiling)) + original[len(ceiling):])
        self.assertEqual(exported.mask[:len(ceiling)], ceiling)

    def test_texture_versions_round_trip(self):
        for index, version, name in [(26, 1, "Tools"), (27, 1, "Tribal"), (28, 1, "Urban"),
                                     (26, -1, "Tribal"), (28, -1, "Urban"), (27, 0, "Urban")]:
            with self.subTest(index=index, version=version):
                self.assertEqual(theme_name((index, version)), name)
        original = metadata(DEFAULT_INFO | {"terrain_version": -1})
        level = open_level(original, ".lev")
        self.assertEqual(save_level(open_level(save_level(level, ".bit"), ".bit"), ".lev"), original)

    def test_nonclassic_rgba_import_and_index_transparency(self):
        pixels = np.zeros((8, 9, 4), dtype=np.uint8)
        pixels[:, 2:6] = (32, 96, 170, 255)
        data = BytesIO()
        Image.fromarray(pixels).save(data, format="PNG")
        level = open_level(data.getvalue(), ".png")
        with Image.open(BytesIO(save_level(level, ".png"))) as exported:
            self.assertEqual(exported.mode, "P")
            np.testing.assert_array_equal(np.array(exported.convert("RGBA")), pixels)
        with self.assertRaisesRegex(ValueError, "1920"):
            save_level(level, ".bit")

    def test_native_export_matrix(self):
        game = ROOT.parent
        fixtures = game / "User" / "SavedLevels" / "worms-lev-debug-matrix" / "maps"
        if not (fixtures / "a01-tools-island0.PNG").exists():
            self.skipTest("Native game fixtures are not installed")
        for source in sorted(fixtures.glob("*.LEV")):
            with self.subTest(source=source.name):
                level = open_level(source.read_bytes(), ".lev")
                bit_file, png_file = source.with_suffix(".BIT"), source.with_suffix(".PNG")
                if bit_file.exists():
                    native = open_level(bit_file.read_bytes(), ".bit")
                    self.assertEqual(level.mask, native.mask)
                    self.assertEqual(open_level(save_level(level, ".bit"), ".bit").mask, native.mask)
                if png_file.exists():
                    entries = None
                    if not source.name.startswith("a04"):
                        theme = level.info["soil_texture_index"], level.info["terrain_version"]
                        entries = _read_theme_archive(find_level_dir(game, theme).read_bytes())
                    with Image.open(png_file) as image:
                        expected = np.array(image.convert("RGBA"))
                    expected[expected[:, :, 3] == 0] = 0
                    with Image.open(BytesIO(save_level(level, ".png", entries))) as image:
                        actual = np.array(image.convert("RGBA"))
                    np.testing.assert_array_equal(actual, expected)


if __name__ == "__main__":
    unittest.main()
