# OpenWorms Map Editor

A browser-based Worms Armageddon map editor and a terminal converter. The browser and the CLI run the same Python terrain engine, adapted from the neighboring RopeReplay project. The editor uses the eight classic generators and reads the original textures from an installation you select.

## Run locally

From the project directory, with Python 3.10 or later:

```powershell
python -m pip install -r requirements.txt
python serve.py
```

Open [the local editor](http://127.0.0.1:8765/). On Windows, **Start Map Editor.cmd** starts the same server after dependencies are installed. Use `python serve.py --port 8766` if port 8765 is already in use.

Enter the path to the folder containing `DATA/Level` and `User`, then click **Connect**. The local editor suggests the parent folder when installed inside Worms Armageddon. It lists only the library folder you open, loads a page at a time, and reads map files and theme archives on demand.
Right-click the map name dropdown or press Ctrl+Shift+O to change the game folder.

On a hosted copy, desktop Chrome and Edge can connect through their direct folder picker and request write access to SavedLevels. If the browser blocks direct folder access, use the local launcher to connect by path. **Continue without a folder** enables raw silhouette previews and individual file imports. Existing colour PNGs retain their embedded pixels.

## Edit maps

| Action | Control |
|---|---|
| Generate variants | **Generate** replaces all eight templates. Right-click a template to regenerate its slot and Shift-right-click to go back. |
| Load a template | Left-click, press Enter with the card focused, or tap on a touchscreen. |
| Generate from text | Enter a map name and Shift-click **Generate** to use it as the terrain seed. |
| Draw or erase | Left and right mouse buttons. Shift-click joins to the previous point, Ctrl locks the stroke to an axis, and Alt slows the stroke. Scroll on the canvas to resize the brush. |
| Fill or invert | Use **Fill** for a connected region or **Invert** for the whole terrain. |
| Border and water | **Top only** toggles the cavern border. **None** disables borders and **Full** enables the perimeter border. **Drops** enables a full border and sets the shallow water level when the map height permits it. |
| Style and details | Use the style carousel, Bridges and Objects on classic maps. Ctrl-click the style swatch for the legacy thinning preview. |
| Placement holes | **Holes** is fixed at 18 for BIT and LEV. On eligible PNG maps, drag the slider to set a target. Arrow keys step through 0, 18, 32, 48 and 300. Hold Shift with an arrow key to adjust by one. **Object seed** sets the hole arrangement for PNG. Ctrl-click its die to reseed and try the largest placement target. |
| Complexity and seeds | Set complexity below **Generate** in the Templates tab. Enter a decimal or hexadecimal seed, or click a die to randomize it. Land Seed is available for LEV maps. Shift-click the object die to restore the previous seed. |
| Preview and conversion | Toggle **Preview** for classic maps, or right-click it to export a PNG. On a PNG map, pick a brush colour from **Color Palette**. **Convert to .bit** keeps the terrain silhouette and fits it to the classic 1920 × 696 canvas when necessary. Use Undo to restore the colour map. |
| Import and save | Drop a BIT, LEV, PNG, BMP or WAgame file, or use **Load**. Scroll the name field's SavedLevels dropdown with the mouse wheel or by holding the middle mouse button and dragging. Click **Save** or press Enter in the name field to write to the selected SavedLevels directory, including maps loaded from Games. With no installation connected, the file downloads. |

SavedLevels and Games have clickable folders and paged thumbnails. Games reads the embedded map from a WAgame file for thumbnails and loads its terrain metadata when you open the map. PNG, classic BIT and classic LEV replay maps are supported. TerrainSync replays with an embedded Level.dir can use its resources when an installation is connected. Right-click **Load** to browse `User/Import` when available.

## Convert from the terminal

```powershell
python convert.py inspect "input.LEV"
python convert.py convert "input.LEV" "output.BIT"
python convert.py convert "input.BIT" "output.PNG" --game-dir "D:\Games\Worms Armageddon"
python convert.py convert "input.LEV" "outline.PNG" --silhouette
python convert.py convert "input.PNG" "output.BIT"
python convert.py convert "replay.WAgame" "map.PNG" --game-dir "D:\Games\Worms Armageddon"
```

Use `--level-dir` to select a custom Level.dir explicitly. Use `--rgba` for full-colour RGBA output. The default PNG export is indexed with transparent index zero, up to 112 terrain colours, and a W:A settings chunk. Existing output files require `--force`.

BIT stores a 1920 × 696 pixel mask. PNG imports at other sizes can be edited and saved as PNG. LEV stores a classic generator state. A mask can be saved as LEV when regenerating that state produces the same outline. Editor PNG exports can retain their original classic map in a private PNG chunk. That source is used for conversion only while the PNG image and W:A settings chunks match the export.

The border control edits settings. When saving a BIT, the editor encodes the selected cavern ceiling using W:A's top eight rows. PNG stores the cavern setting in its `waLV` chunk.

PNG maps without W:A settings default to zero placement holes. PNG palettes with more than 96 terrain colors disable Holes. The editor reduces the requested target when there is too little space and retains that smaller target for ordinary reseeds. Placement holes in the PNG preview are temporary. Saving stores the effective target and placement seed in `waLV` and leaves the image pixels intact. Online games with targets above 18 require W:A 3.6.28.0 or later, and targets above 255 require 3.7.0.0 or later.

PNG placement previews draw the girder from the connected game's terrain archive or an embedded replay theme. If no girder artwork is available, a small marker shows the landing surface.

## Catalogs

- **TUS** lists and imports maps using its public catalog and download endpoints. The editor shows a manual download link when TUS requires browser verification. [TUS maps](https://www.tus-wa.com/maps/)
- **WMDB** lists and imports maps through the local server. WMDB omits cross-origin access headers on the catalog and download endpoints. On a static host, use **Open catalog**, download the map and import it. [Worms Map Database](https://www.wmdb.org/maps)

## Host the static editor

Run `python build.py` and serve the contents of `dist/` over HTTP. Static hosting runs the Python engine in a WebAssembly worker with Pyodide 0.27.7, NumPy and Pillow. The GitHub Pages workflow bundles the runtime with the site. To bundle it for another host, pass `python build.py --runtime <directory>` with the core runtime, lock file and the NumPy and Pillow wheels for that version. A build without a bundled runtime uses the Pyodide CDN. [Pyodide distribution files](https://pyodide.org/en/0.27.7/usage/downloading-and-deploying.html)

To publish this project on GitHub Pages, add the project to a repository with a `main` branch and set **Settings → Pages → Source** to **GitHub Actions**. The included workflow builds only the browser site into the Pages artifact. Your local game archives, saves and replays are read on your device. [GitHub Pages workflow documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)

## Compatibility and verification

- The classic engine is tested against the installed game's Tools, Urban and Farm export matrix. The comparison covers all eight silhouettes, both seed series, bridges, terrain objects and fallback placement holes. The W:A PNG palette order, compression and ancillary chunk bytes can differ while decoded pixels match.
- The legacy thinning control writes W:A's signed texture version and uses the corresponding terrain index list. The legacy fringe preview is approximate. [Worms Knowledge Base format reference](https://worms2d.info/index.php?oldid=35453)
- The text-to-seed hash and the random Circles and Tunnels editing tools are implemented by this editor. Seeded LEV geometry uses the RopeReplay generator.
- Supported replays use framed WAgame versions 2–20. Unsupported map payloads and newer or unframed replay layouts display an error. PNG maps are limited to 32 million pixels and input map files to 32 MB to bound memory use.
- Test the conversion core with `python -B -m unittest discover -s tests`. The W:A output fixtures live in the game installation and are optional for the automated comparison.
