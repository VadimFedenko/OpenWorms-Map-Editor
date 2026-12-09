# Worms Armageddon map formats

OpenWorms reverse-engineered both the compressed bitmap stream in `.bit` maps and the deterministic terrain generator that expands a `.lev` file into a bitmap. To our knowledge, these are the first public implementations of the W:A decoder that runs without LEADTOOLS and of the exact W:A `.lev` generator. The legacy codec served as a reference during the `.bit` investigation. Earlier tools such as BIT Monkey used the LEADTOOLS runtime to read the compressed image. The `.lev` implementation originated in RopeReplay. [Worms Knowledge Base format history](https://worms2d.info/index.php?oldid=35453) · [RopeReplay map generator](https://github.com/VadimFedenko/RopeReplay/tree/main/map_converter)

| Format | What the file stores | How the editor gets the terrain |
| --- | --- | --- |
| `.bit` | Map settings and a compressed 1920 × 696 monochrome bitmap | Decodes the `LTRI` stream into solid and empty pixels. |
| `.lev` | 40 bytes of map settings, including the land seed, cavern flag and style | Runs the classic generator to reconstruct the 1920 × 696 silhouette. |
| `.png` | Colour pixels and optional map settings | Uses the stored pixels and derives the mask from transparency or the legacy background convention. |

## Shared map settings

All three formats use the same 40-byte settings structure. It starts at file offset `0x00` in BIT and LEV and at payload offset `0x00` in PNG's `waLV` or `w2lv` chunk. All values in this structure are little-endian. [Metadata layout in the decoder](../core/map_converter/worms_bit.py) · [Worms Knowledge Base field reference](https://worms2d.info/index.php?oldid=35453)

| Offset | Type | Field | Role |
| --- | --- | --- | --- |
| `0x00` | `u32` | Land seed | Drives LEV silhouette generation. PNG placement preview also uses this field. |
| `0x04` | `u32` | Object seed | Seeds bridge and object placement for classic terrain. |
| `0x08` | `u32` | Cavern flag | `0` for an island, `1` for a cavern in the LEV generator. |
| `0x0C` | `u32` | Style | Selects one of four shapes within the island or cavern family. |
| `0x10` | `u32` | No indestructible borders | `0` enables the indestructible boundary. |
| `0x14` | `u32` | Object percentage | Sets the decorative object placement budget. |
| `0x18` | `u32` | Bridge percentage | Sets the bridge placement budget. |
| `0x1C` | `u32` | Water level | Stores the initial water setting. |
| `0x20` | `u16` | Soil texture index | Selects a terrain theme. |
| `0x22` | `i16` | Terrain version | Selects the legacy theme mapping and thinning behaviour. |
| `0x24` | `u32` | Water colour | Stores the legacy water colour setting. |

### The classic mask

The unpacked BIT and LEV result is the same kind of mask. Rows run from top to bottom and contain 240 bytes each, for a total of 167,040 bytes. The most significant bit comes first in each byte. A set bit represents solid terrain and a cleared bit represents empty space. The land seed and style can remain in BIT metadata from the original generation, while the decoded pixels define the current shape.

## BIT compressed monochrome maps

### File layout

| File offset | Length | Contents |
| --- | ---: | --- |
| `0x00` | 40 bytes | Shared map settings. |
| `0x28` | 28 bytes | The LEAD 1-Bit CMP header, starting with the ASCII signature `LTRI`. |
| `0x32`, `0x34` | 2 bytes each | Width and height within the CMP header, little-endian `u16`. The supported layout is 1920 × 696. |
| `0x44` | Variable | Adaptive arithmetic-coded bitmap stream. |

The reader accepts the observed `LTRI` header variants with values `0x01` and `0x41` in the little-endian `u32` at `0x2C`. This specification covers the classic W:A layout. [BIT decoder](../core/map_converter/worms_bit.py) · [LEAD 1-Bit format reference](https://www.leadtools.com/help/sdk/dh/to/file-formats-lead-1-bit-format-cmp.html)

### Decoding the bitmap

The decoder reads the compressed bits most significant bit first. It starts with the half-open interval `[0, 0x20000)` and reads 17 bits into the code register. Each symbol narrows the interval using an adaptive cumulative frequency table. It then doubles the interval and reads another bit as long as it can renormalize through the lower half, upper half or middle half. Each table starts with frequency 1 per symbol. After a symbol is read, it moves to the start of its equal-frequency group and its frequency increases. At a total of 32,767 the frequencies are halved with rounding up on the next update.

There are 81 command models with nine symbols each, indexed by the two previous commands as `older * 9 + last`. The initial history is `(4, 4)`. Two additional models of 104 symbols encode run lengths, one for empty pixels and one for terrain. Command history and all model state carry across row boundaries.

Each row begins at `x = -1` in the empty colour. The decoder remembers the previous row's solid-span boundaries, or just end sentinels for the first row.

| Command | Operation |
| --- | --- |
| `0` | Start at `max(x, 0)` and read two literal runs, first in the current colour and then in its opposite. The current colour is retained for the next command. |
| `1`–`7` | Find the next previous-row boundary to the right of `x` whose index parity matches the current colour. Clamp that boundary to the width, then add `4 - command` to get the next `x`. Output the intervening span in the current colour and flip the colour. |
| `8` | Use the boundary after that same reference boundary, clamped to the width. Output the intervening span and retain the current colour. |

A run symbol below 64 ends the run and adds that value to its length. A symbol of 64 or above adds `(symbol - 63) * 64` pixels and continues the run. The current row ends when `x` reaches the width. The solid spans become the reference for the next row. [Arithmetic model and row decoder](../core/map_converter/worms_bit.py)

The writer can represent any classic mask using command `0` alone, with an empty run followed by a solid run. It emits the compressed payload directly. When a BIT's mask matches its source, the editor can reuse the original compressed payload and write updated settings in front of it. [BIT writer](../core/bit_writer.py) · [Save logic](../core/maps.py)

### Cavern ceilings

When indestructible borders are off, native BIT export from the editor applies W:A's eight-row ceiling convention. For a cavern, the top eight rows are filled with terrain. Switching a BIT with a fully filled ceiling back to island mode clears those eight rows. PNG carries the cavern flag separately and keeps the original top-row pixels. [Ceiling export and PNG conversion](../core/maps.py)

## LEV procedural maps

A classic `.lev` ends after the 40-byte settings structure. Three values determine every pixel of its base silhouette: `land_seed`, `cavern_flag` and `style`. The generator works in signed 16.16 fixed-point coordinates. Integer division truncates toward zero where specified, arithmetic right shifts round toward negative infinity, and the random number generator wraps at 32 bits. Those details affect the final pixels. [Reference generator](../core/map_converter/land_shape.py) · [Browser implementation](../web/land-shape.js)

### 1. Select the outline and initialize the seed

Each family has four starting outlines. The following anchor coordinates are in pixels and are shifted left by 16 before subdivision. Island outlines are open polylines. Cavern outlines close the loop, starting with the edge from the last anchor to the first.

| Family | Style | Anchors in order |
| --- | ---: | --- |
| Island | `0` | `(120,695) (240,261) (1680,261) (1800,695)` |
| Island | `1` | `(120,695) (240,261) (600,261) (720,696) (1200,696) (1320,261) (1680,261) (1800,695)` |
| Island | `2` | `(120,695) (240,522) (1680,522) (1800,695)` |
| Island | `3` | `(120,695) (240,174) (960,739) (1680,174) (1800,695)` |
| Cavern | `0` | `(120,43) (1800,43) (1800,565) (120,565)` |
| Cavern | `1` | `(-120,43) (2040,43) (2040,261) (-120,261) (-120,478) (2040,478) (2040,652) (-120,652)` |
| Cavern | `2` | `(120,43) (1800,43) (1440,696) (360,696)` |
| Cavern | `3` | `(-120,43) (2040,43) (2040,652) (-120,652)` |

Two successive draws provide the axis scales. The complexity coefficients come from the first two signed base-101 digits of the original seed. Here `trunc_div` means division rounded toward zero and `signed32` interprets the seed bits as a two's-complement integer.

```text
next(s) = (1664525 * s + 1013904223) & 0xFFFFFFFF
a = next(land_seed)
b = next(a)
scale_x = 65536 + (a & 65535)
scale_y = 65536 + ((b >> 1) & 32767)

s = signed32(land_seed)
q = trunc_div(s, 101)
r0 = s - 101 * q
r1 = q - 101 * trunc_div(q, 101)
c0 = 32768 + trunc_div(r0 << 16, 50)
c1 = 32768 + trunc_div(r1 << 16, 50)
```

### 2. Subdivide the anchors into control points

The generator first draws the anchor edges into a temporary one-byte-per-pixel outline. It visits each edge in order, advancing the outer PRNG from `b` once per edge. Each edge starts its subdivision from that draw. The random state used inside subdivision is local to the edge.

1. For a segment from `p0` to `p1`, let `(dx, dy) = p1 - p0`. Estimate its length in fixed-point with the normalized integer square root below. If `length >> 16 < 64`, append `p0` to the control points and finish that branch.
2. Erase the segment from the temporary outline and compute its midpoint `(mx, my)` with division toward zero. If the midpoint is at least 16 pixels inside each boundary (`16 <= x < 1904`, `16 <= y < 680` in whole-pixel coordinates), calculate this perpendicular displacement.

   ```text
   weight = min(length // 1920, 65536)
   gain = c0 + (((c1 - c0) * weight) >> 16)
   amplitude = (((gain * length) >> 16) * ((seed & 65535) - 32768)) >> 16
   ux = trunc_div(dx << 16, length)
   uy = trunc_div(dy << 16, length)
   cx = mx - ((((uy * amplitude) >> 16) * scale_x) >> 16)
   cy = my + ((((ux * amplitude) >> 16) * scale_y) >> 16)
   ```

3. Use `(cx, cy)` if it stays within the same margin and both new segments pass the outline collision test. Otherwise keep `(mx, my)`. Draw both segments before subdividing them. The collision test walks along the dominant axis and checks the current and next minor-axis pixel when they differ.
4. Visit the half from `p0` to the chosen midpoint with `next(seed)`, then the half from the midpoint to `p1` with `(1164525 * seed - 1281063073) & 0xFFFFFFFF`. Both expressions use the parent seed.

The length calculation starts with `z = dx*dx + dy*dy` and returns zero for `z = 0`. Otherwise, set `e = bit_length(z) - 15`, scale `z` by `2^-e` with integer shifts, then compute the integer square root after a further left shift of `e & 1`. Scale the result by `2^floor(e/2)`, again with integer shifts. This approximation affects the subdivision cutoff and displacement. [Subdivision and outline collision code](../core/map_converter/land_shape.py)

### 3. Sample the spline and fill the mask

An island prepends three copies of its first anchor and appends three copies of its last anchor. A cavern appends its first three generated control points to close the spline. For each consecutive window of four control points, the generator samples a uniform cubic B-spline at `t = 0, 0x3333, 0x6666, 0x9999, 0xCCCC, 0xFFFF`. It computes the weights in fixed-point.

```text
t2 = (t * t) >> 16
t3 = (t2 * t) >> 16
w0 = 65536 + 3 * (t2 - t) - t3
w1 = 4 * 65536 + 3 * (t3 - 2 * t2)
w2 = 65536 + 3 * (t2 - t3 + t)
w3 = t3
```

For each coordinate, shift each weight–coordinate product right by 16, sum the four terms, then divide by 6 with truncation toward zero. The order of these operations preserves the game's rounding.

For each pair of adjacent samples, the rasterizer orders the endpoints by x and converts coordinates to 8.8 by shifting right 8 bits. It walks the half-open column range from `(x0 + 127) >> 8` to `(x1 + 127) >> 8`, clipped to the map width. Using those 8.8 coordinates, the intersection calculation is as follows. Here `a` and `b` are the original, unclipped column endpoints.

```text
slope = trunc_div((y1 - y0) << 8, x1 - x0)
start = (y0 << 8) + ((a << 8) - x0 + 128) * slope + 32768
finish = (y1 << 8) + ((b << 8) - x1 + 128) * slope
step = trunc_div(finish - start, b - a)
y = max(0, (start + (x - a) * step) >> 16)
```

Segments with `a >= b` contribute no intersections. Each intersection within the height toggles a crossing at `(x, y)`, so two crossings in the same pixel cancel. For each column, sort the remaining crossing rows and toggle the mask between each successive pair. If a column has an odd number of crossings, pair the last crossing with row 696. The initial mask is empty for an island and solid for a cavern. [Spline and column rasterizer](../core/map_converter/land_shape.py)

### 4. Render textured terrain when needed

The base silhouette is enough for monochrome export. A colour preview uses the installed game's `Level.dir` for the chosen theme. The renderer tiles the soil texture, applies the edge profiles, places bridges and then places decorative objects. Both placement passes start with the same object seed and use an 8 × 8 occupancy grid. The object pass gets the grid with bridge reservations and passes its resulting PRNG state to the placement-site search. [Classic render pipeline](../core/map_converter/render_map.py) · [Bridges](../core/map_converter/worms_bridges.py) · [Decorative objects](../core/map_converter/worms_decor.py)

The classic editor colour-export pass targets 18 placement sites. It finds usable sites on the existing terrain and cuts circles with short girders at spare sites if needed. The number of girders depends on how many natural sites were available. Legacy thinning (`terrain_version = -1`) uses an approximate fringe preview. [Placement-site search and cutouts](../core/map_converter/worms_spawn.py) · [Terrain edge renderer](../core/map_converter/worms_terrain_render.py)

A 1920 × 696 map can be saved as LEV when regenerating its recorded land seed, cavern flag and style reproduces its mask byte for byte. Freehand edits can be stored in BIT or PNG. [LEV save check](../core/maps.py)

## PNG colour maps

PNG stores the image itself. The editor supports variable dimensions and treats pixels with zero alpha as empty space. It also treats a black palette entry `0` as empty on indexed images that have no transparency table. For fully opaque images without a W:A settings chunk, it treats pure black as empty. Indexed export reserves palette entry `0` for transparency and quantizes the terrain if it exceeds 112 colours. The CLI's `--rgba` option exports full-colour RGBA. For maps intended for W:A, the game has its own size and palette requirements. [PNG reader and writer](../core/maps.py) · [Worms Knowledge Base colour map reference](https://worms2d.info/index.php?oldid=36512)

### Game settings in `waLV`

The editor reads `waLV` and the older `w2lv` chunk name and writes `waLV`. The payload begins with the shared little-endian settings, including the cavern, border, water and seed fields. At offset `0x28`, legacy chunks can store a one-byte placement target. OpenWorms writes a two-byte little-endian target. A settings chunk with just the 40-byte header uses the classic default of 18 in OpenWorms. Imports without map settings start with 0.

The target includes natural sites and any extra holes needed to reach it. Placement holes are disabled with more than 96 terrain colours. When exporting a textured classic map to PNG, the colour rendering pass handles cutouts and girders. OpenWorms writes a target of 0 so the game can use the existing terrain. [PNG read, placement preview and export](../core/maps.py)

### Original classic data in `owMS`

OpenWorms can embed the classic source in an ancillary chunk of its own. The payload is a 32-byte SHA-256 digest, a one-byte format tag (`1` for BIT, `2` for LEV), and the original file bytes. The digest covers the relevant PNG chunks in file order (`IHDR`, `PLTE`, `tRNS`, `IDAT`, `waLV`, `w2lv`). For each chunk it includes the big-endian payload length, the four-byte name and the payload.

On import, a matching digest allows the editor to recover the classic source. Changes that alter any covered chunk, including re-encoding `IDAT` or changing `waLV` in an external editor, invalidate the saved digest. When converting back to a classic format, OpenWorms can use the recovered source mask and apply the current settings. [PNG fingerprint and classic recovery](../core/maps.py)

## Verification against native exports

The W:A 3.8.1 editor export matrix covers all eight silhouettes with two seed sets, including a seed with the high bit set. All 22 available native BIT masks matched the masks generated from their LEV files byte for byte. All 25 textured PNGs matched the native exports pixel for pixel after normalizing fully transparent pixels. The remaining PNG was a silhouette export and matched the generated mask. The coloured cases cover Tools, Urban and Farm, bridges, decorative objects and fallback placement holes. [Native export matrix test](../tests/test_conversion.py)

These two reference cases can be reproduced from the three geometry settings alone. The hash is over the 167,040 raw mask bytes described above.

| Land seed | Cavern | Style | Control points | Mask SHA-256 |
| --- | ---: | ---: | ---: | --- |
| `0x13579BDF` | 0 | 0 | 152 | `9a25c8b3f0b1a809260dcd06cc9be5f85908cc6f88bcfcf22ebec57092ae01cc` |
| `0xB62D91E7` | 1 | 2 | 149 | `209c6fb4bac97310c7eb5efab2b0f62f47b07cdcbd3cb58a5f312faab1f42c71` |

Run the test suite from the repository root with `python -B -m unittest discover -s tests`. The native matrix test runs when the reference exports are present in `../User/SavedLevels/worms-lev-debug-matrix/maps/`.
