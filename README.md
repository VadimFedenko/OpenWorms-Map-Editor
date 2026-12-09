# OpenWorms Map Editor

A browser-based map editor and cross-platform CLI converter for **Worms Armageddon**, powered by an open-source Python engine.

![OpenWorms Map Editor](demo.gif)

## A bit of a story here

In 1994, LEAD Technologies created `.bit` — a proprietary 1-bit image format built for fax machines and document imaging. Team17 licensed LEADTOOLS to store monochrome maps in *Worms Armageddon*, and over time the game became practically the only place where `.bit` survived. Because decoding it required shipping legacy Windows DLLs, the [Worms Armageddon 4.0 plan](https://worms2d.info/4.0_Facts) noted that `.bit` maps would have to be dropped on non-Windows platforms altogether.

Those 1990s patents have long expired, and reverse engineering file formats for interoperability is protected under EU law. OpenWorms replaces the proprietary LEADTOOLS dependency with an open-source, cross-platform Python implementation that runs in the terminal or directly in the browser via WebAssembly.

Beyond freeing `.bit` from Windows DLLs, this project is a playable prototype of what a modernized W:A map editor could look like, combining the original engine functionality with modern QoL features.

## Highlights

- **Pure Python without Windows DLLs:** Read, edit, and convert `.bit`, `.lev`, `.png`, and framed `.WAgame` replay maps (versions 2–20) on any OS.
- **Faithful classic engine:** All 8 classic silhouette generators, both seed series, bridges, terrain objects, water level, cavern borders, and placement holes; verified against W:A's own exports.
- **Modern editor in the browser:** Live colour previews using your original W:A textures, undo/redo, brush/fill/invert/circles/tunnels tools, and built-in map browsing for [TUS](https://www.tus-wa.com/maps/) and [WMDB](https://www.wmdb.org/maps) (just for a demo).
- **Local or static hosting:** Run locally with Python or use deployed as a static site (GitHub Pages bundles the same Python engine in a WebAssembly worker via Pyodide).

## Quick start

Requires **Python 3.10+**.

```powershell
python -m pip install -r requirements.txt
python serve.py
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/) (on Windows, you can also run **Start Map Editor.cmd** after installing dependencies; use `python serve.py --port 8766` if the default port is busy).

**Connecting your game folder:**
1. Enter the path to the folder containing `DATA/Level` and `User` (auto-suggested if placed inside W:A) and click **Connect**.
2. Press `Ctrl+Shift+O` or right-click the map dropdown at any time to switch folders.
3. On a hosted build, desktop Chrome and Edge can pick your W:A folder directly and write to `SavedLevels`. You can also click **Continue without a folder** for silhouette previews and standalone file imports.

## CLI converter

The terminal tool uses the exact same terrain engine as the browser editor:

```powershell
python convert.py inspect "input.LEV"
python convert.py convert "input.LEV" "output.BIT"
python convert.py convert "input.BIT" "output.PNG" --game-dir "D:\Games\Worms Armageddon"
python convert.py convert "input.LEV" "outline.PNG" --silhouette
python convert.py convert "input.PNG" "output.BIT"
python convert.py convert "replay.WAgame" "map.PNG" --game-dir "D:\Games\Worms Armageddon"
```

Default PNG exports are indexed (transparent index `0`, up to 112 terrain colours) with W:A's `waLV` settings chunk. Useful flags:
- `--game-dir` / `--level-dir` — point to your W:A installation or a custom `Level.dir`
- `--silhouette` — export raw monochrome outlines
- `--rgba` — export full-colour RGBA instead of indexed PNG
- `--force` — overwrite existing output files

<details>
<summary><strong>Format details & testing</strong></summary>

- **Two reverse-engineering firsts.** This is the first public decoder of W:A's compressed `.bit` map data that runs without LEADTOOLS, and the first public reimplementation of the exact terrain generator behind W:A's `.lev` maps.
- **BIT / LEV / PNG specifics.** `.bit` stores a 1920 × 696 monochrome mask, including W:A's eight-row cavern ceiling convention. `.lev` stores 40 bytes of generator settings and can be saved when those settings reproduce the outline exactly. `.png` stores the map pixels at variable dimensions, carries W:A settings in `waLV`, and can retain the original classic map for a round trip. [BIT compression](docs/map-formats.md#bit-compressed-monochrome-maps) · [LEV generation algorithm](docs/map-formats.md#lev-procedural-maps) · [PNG metadata and round trips](docs/map-formats.md#png-colour-maps)
- **Placement holes:** PNG maps without map settings default to 0 holes, and palettes with more than 96 terrain colours disable Holes. Placement hole previews are non-destructive and use the connected game's girder art (or a fallback marker). In online games, targets above 18 require W:A 3.6.28.0+, and targets above 255 require 3.7.0.0+.
- The GitHub Pages workflow bundles Pyodide 0.27.7, NumPy, and Pillow to run the terrain engine in a WebAssembly worker.
- **Verification & limits:** Tested against W:A's Tools, Urban, and Farm export matrix across all 8 silhouettes, both seed series, bridges, objects, and fallback holes. Legacy thinning writes W:A's signed texture version with an approximate fringe preview ([format reference](https://worms2d.info/index.php?oldid=35453)). Inputs are bounded to 32 MB and 32M pixels.
- **Run tests:** `python -B -m unittest discover -s tests` (game installation fixtures are optional).

</details>
