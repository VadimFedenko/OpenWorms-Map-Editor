import { baseName, connectPath, download, engine, getTheme, isMap, isReplay,
  lookupMap, nativeServer, openEntry, openMap, pngURL, readDroppedInstallation,
  readInstallation, readTerrainArchive, saveEntry, storedFolder, writableFolder } from "./io.js";
import { Library, SavedLevelsMenu } from "./library.js";
import { ColorLayer, PalettePicker, sourceColors } from "./palette.js";
import { Terrain, cap, complexitySeed, nextSeed, randomSeed, textSeed } from "./terrain.js";

const $ = id => document.getElementById(id);
const canvas = $("canvas");
const context = canvas.getContext("2d");
const preview = $("preview-toggle");
const classicWidth = 1920;
const classicHeight = 696;
const classicHoles = 18;
const holeSteps = [0, 18, 32, 48, 300];
const maxHoles = holeSteps.at(-1);
const maxHoleColors = 96;
const themes = ["-Beach", "-Desert", "-Farm", "-Forest", "-Hell", "Art", "Cheese",
  "Construction", "Desert", "Dungeon", "Easter", "Forest", "Fruit", "Gulf", "Hell",
  "Hospital", "Jungle", "Manhattan", "Medieval", "Music", "Pirate", "Snow", "Space",
  "Sports", "Tentacle", "Time", "Tribal", "Urban", "Tools"];

let installation = null;
let level;
let dirty = false;
let tool = "brush";
let stroke;
let anchor;
let frame;
let previewRevision = 0;
let previewJob;
let previewBusy = false;
let lastPreview;
let shownPlacement;
const placementJobs = new WeakMap();
let styleRevision = 0;
let loadRevision = 0;
let generationRevision = 0;
let objectHistory = [];
const templateHistory = Array.from({ length: 8 }, () => []);
const undo = [];
const redo = [];
const themeCache = new Map();
const swatchCache = new Map();
const girderCache = new Map();

function status(message, error = false) {
  $("status").textContent = message;
  $("status").dataset.error = error;
}

function pickFile() {
  $("file-input").click();
}

const library = new Library({ load: loadFile, loadEntry: loadLibraryEntry, regenerate: regenerateTemplate,
  apply: applyTemplate, status });
const savedMenu = new SavedLevelsMenu(library, showInstallation);
const palettePicker = new PalettePicker($("palette-scroll"), $("palette-space"), $("palette-swatches"),
  () => activateTool("brush"));
const pngLocked = ["bridges", "objects", "complexity"];

function showInstallation() {
  savedMenu.close();
  const style = level && !level.embeddedTheme ? currentStyle(level) : "Cheese";
  $("pick-terrain").textContent = `Choose ${style} Level.dir`;
  $("installation-dialog").showModal();
}

function levelData(raw) {
  const { mask, ...data } = raw;
  return { ...data, terrain: new Terrain(data.width, data.height, mask) };
}

function placementMode(item) {
  if (!item.info.no_indestructible_borders) return "full";
  return item.info.cavern_flag ? "top" : "none";
}

function stockStyle(info) {
  const { soil_texture_index: index, terrain_version: version } = info;
  if (index >= 26 && index <= 28 && (version === -1 || version === 1)) {
    if (version === 1 && index === 26) return 28;
    return index === 28 ? 27 : 26;
  }
  return index;
}

function styleSettings(index, legacy = false) {
  if (legacy) return { soil_texture_index: index === 27 ? 28 : index, terrain_version: -1 };
  return { soil_texture_index: index === 28 ? 26 : index, terrain_version: Number(index === 28) };
}

function currentStyle(item) {
  if (item.embeddedTheme) return "Replay terrain";
  return themes[stockStyle(item.info)] || `Terrain ${item.info.soil_texture_index}`;
}

function hasColourSource(item) {
  return Boolean(item.embeddedTheme || (installation && (!installation.themeOnly ||
    installation.themes.has(currentStyle(item).toLowerCase()))));
}

function themeFor(name) {
  if (!installation) return Promise.resolve(null);
  if (!themeCache.has(name)) {
    const output = getTheme(installation, name).catch(error => {
      themeCache.delete(name);
      throw error;
    });
    themeCache.set(name, output);
  }
  return themeCache.get(name);
}

async function updateStyle(item = level) {
  const revision = ++styleRevision;
  const isPng = item?.kind === "png";
  $("style-panel").hidden = isPng;
  $("palette-panel").hidden = !isPng;
  palettePicker.show(item?.palette ?? null);
  if (isPng) return;
  const name = item ? currentStyle(item) : "Cheese";
  $("theme-name").textContent = name + (item?.info.terrain_version === -1 ? " · Legacy" : "");
  const swatch = $("theme-art");
  swatch.style.backgroundImage = "";
  if (!installation || item?.embeddedTheme) return;
  try {
    if (!swatchCache.has(name)) {
      const theme = await themeFor(name);
      if (!theme) return;
      const raw = await engine({ action: "swatch", theme });
      if (revision !== styleRevision) return;
      swatchCache.set(name, pngURL(raw));
    }
    if (revision === styleRevision) swatch.style.backgroundImage = `url("${swatchCache.get(name)}")`;
  } catch {
    // Archive failures are reported by the main preview.
  }
}

function mappedLevel(item) {
  const { terrain, embeddedTheme, colorLayer, palette, ...data } = item;
  return { ...data, mask: terrain.packed() };
}

async function renderOptions(item) {
  if (item.kind === "png" || !hasColourSource(item)) return {};
  if (item.embeddedTheme) return { embeddedTheme: item.embeddedTheme };
  const theme = await themeFor(currentStyle(item));
  if (!theme) throw new Error(`The installation has no Level.dir for ${currentStyle(item)}.`);
  return { theme };
}

function canSetHoles(item) {
  return item?.kind === "png" && (item.paletteSize ?? 0) <= maxHoleColors;
}

function objectSeed(item) {
  return item.kind === "png" ? item.info.land_seed : item.info.object_seed;
}

function pngPlacement(item) {
  if (!placementJobs.has(item)) {
    const { width, height, info, holes, terrain } = item;
    const request = engine({ action: "holes", level: { width, height, info, holes, kind: "png",
      mask: terrain.packed() } }).catch(error => {
      placementJobs.delete(item);
      throw error;
    });
    placementJobs.set(item, request);
  }
  return placementJobs.get(item);
}

const holeRadius = 50;
const holeRows = Array.from({ length: 2 * holeRadius - 1 }, (_, index) => {
  const y = index - holeRadius + 1;
  const dy = Math.abs(y);
  const radius = Math.floor(Math.sqrt(holeRadius * (holeRadius + 1) - dy * (dy + 1)));
  return { y, radius };
});

async function placementGirder(item) {
  const sprite = item.embeddedTheme?.["bridge.img"];
  if (!sprite && !installation) return null;
  const style = currentStyle(item);
  const name = themes.includes(style) ? style : "-Beach";
  const key = sprite || name;
  if (!girderCache.has(key)) {
    const request = (async () => {
      const source = sprite ? { sprite } : { theme: await themeFor(name) ?? await themeFor("-Beach") };
      if (!source.sprite && !source.theme) return null;
      const raw = await engine({ action: "placement-girder", ...source });
      return decodePreviewImage(raw);
    })().catch(() => null);
    girderCache.set(key, request);
  }
  return girderCache.get(key);
}

function paintPlacement({ sites, girder }) {
  if (!sites.length) return;
  context.save();
  context.scale(canvas.width / level.width, canvas.height / level.height);
  for (const [x, y] of sites) {
    for (const row of holeRows) {
      context.clearRect(x - row.radius + 1, y + row.y, row.radius * 2 - 1, 1);
    }
    if (girder) {
      context.imageSmoothingEnabled = false;
      const left = x - Math.floor(girder.width / 2);
      const top = y - Math.floor(girder.height / 2) + 24;
      context.drawImage(girder, left, top);
    } else {
      context.fillStyle = "#9ca9b9";
      context.fillRect(x - 16, y + 24, 32, 2);
    }
  }
  context.restore();
}

function showCanvas() {
  if (!level) return;
  const scale = Math.min(1, 1920 / level.width, 1080 / level.height);
  const width = Math.max(1, Math.round(level.width * scale));
  const height = Math.max(1, Math.round(level.height * scale));
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
  if (level.colorLayer) {
    context.clearRect(0, 0, width, height);
    context.drawImage(level.colorLayer.canvas, 0, 0, width, height);
    if (!stroke && shownPlacement?.item === level) paintPlacement(shownPlacement);
  } else level.terrain.paint(canvas);
}

function queueCanvas() {
  if (frame) return;
  frame = requestAnimationFrame(() => { frame = undefined; showCanvas(); });
}

function previewKey(level) {
  const { terrain, info, holes, embeddedTheme } = level;
  return [terrain, installation, embeddedTheme, info.cavern_flag, info.no_indestructible_borders, info.object_seed,
    info.soil_texture_index, info.terrain_version, info.bridge_percentage, info.object_percentage, holes];
}

function showColour(image, current) {
  context.clearRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  $("map-mode").textContent = `${current.kind.toUpperCase()} · Colour preview`;
}

function updatePreview() {
  const revision = ++previewRevision;
  previewJob = null;
  if (!level) return;
  const current = level;
  if (level.kind === "png") {
    showCanvas();
    $("map-mode").textContent = "PNG · Colour preview";
    if (!canSetHoles(current) || !current.holes || shownPlacement?.item === current) return;
  } else if (!preview.checked || !hasColourSource(current)) {
    showCanvas();
    $("map-mode").textContent = preview.checked ? "Silhouette preview" : "Draw mode";
    return;
  }
  const key = current.kind === "png" ? null : previewKey(current);
  if (key && lastPreview?.key.length === key.length && key.every((part, index) => part === lastPreview.key[index])) {
    showColour(lastPreview.image, current);
    return;
  }
  if (key) $("map-mode").textContent = "Rendering preview…";
  previewJob = { current, revision, key };
  runPreview();
}

async function runPreview() {
  if (previewBusy) return;
  previewBusy = true;
  try {
    while (previewJob) {
      const { current, revision, key } = previewJob;
      previewJob = null;
      if (revision !== previewRevision) continue;
      await paintPreview(current, revision, key);
    }
  } finally {
    previewBusy = false;
  }
}

async function decodePreviewImage(raw) {
  const url = pngURL(raw);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    return image;
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function paintPreview(current, revision, key) {
  try {
    if (current.kind === "png") {
      const { target, sites } = await pngPlacement(current);
      if (revision !== previewRevision) return;
      const girder = sites.length ? await placementGirder(current) : null;
      if (revision !== previewRevision) return;
      current.holes = target;
      shownPlacement = { item: current, sites, girder };
      displayHoles(current);
      showCanvas();
      return;
    }
    const options = await renderOptions(current);
    if (revision !== previewRevision) return;
    const raw = await engine({ action: "render", level: mappedLevel(current), viewport: true, ...options });
    if (revision !== previewRevision) return;
    const image = await decodePreviewImage(raw);
    if (revision !== previewRevision) return;
    lastPreview = { key, image };
    showColour(image, current);
  } catch (error) {
    if (revision !== previewRevision) return;
    showCanvas();
    $("map-mode").textContent = current.kind === "png" ? "PNG · Colour preview" : "Silhouette preview";
    status(error.message, true);
  }
}

function displayRange(input, value) {
  input.value = value;
  input.style.setProperty("--range", `${100 * Number(input.value) / Number(input.max)}%`);
}

function displayHoles(item) {
  const enabled = canSetHoles(item);
  $("holes").disabled = !enabled;
  $("holes-value").textContent = item.kind !== "png" ? classicHoles : enabled ? item.holes : 0;
  $("holes").title = enabled ? "Left/right-click to step through targets. Shift-click to adjust by one."
    : item.kind === "png" ? "Placement holes require a palette of up to 96 terrain colors."
      : "Classic BIT and LEV maps have a fixed placement target of 18.";
}

function displayTerrainSettings() {
  if (!level) return;
  const { info } = level;
  const isPng = level.kind === "png";
  for (const id of pngLocked) $(id).disabled = isPng;
  for (const [label, key] of [["bridges", "bridge_percentage"], ["objects", "object_percentage"]]) {
    displayRange($(label), info[key]);
    $(`${label}-value`).value = Number((info[key] / 10).toFixed(1));
  }
  displayHoles(level);
  $("land-seed").value = info.land_seed;
  const seeded = level.kind === "lev";
  $("land-seed").disabled = !seeded;
  $("randomize-land").disabled = !seeded;
  $("object-seed").value = objectSeed(level);
  $("preview-control").hidden = isPng;
  $("convert-to-bit").hidden = !isPng;
  displayWater(info.water_level);
  const mode = placementMode(level);
  $("map-screen").dataset.borderPreview = mode;
  for (const item of document.querySelectorAll("[data-border]")) {
    const active = item.dataset.border === mode;
    item.classList.toggle("active", active);
    item.setAttribute("aria-pressed", active);
  }
  $("drops").setAttribute("aria-pressed", mode === "full" && info.water_level === waterDropLevel());
  $("undo").disabled = !undo.length;
  $("redo").disabled = !redo.length;
}

function displayWater(value) {
  displayRange($("water-level"), value);
  $("water-value").value = `${value}%`;
  $("water-back").hidden = $("water-front").hidden = !value;
  $("map-screen").style.setProperty("--water-level", `${cap(value, 0, 100)}%`);
}

function snapshot() {
  return { level, name: $("name").value, dirty };
}

function keep(stack, item) {
  stack.push(item);
  let bytes = 0;
  const masks = new Set();
  const layers = new Set();
  for (let i = stack.length - 1; i >= 0; i--) {
    const { terrain, colorLayer } = stack[i].level;
    const mask = terrain.bits;
    if (!masks.has(mask)) {
      masks.add(mask);
      bytes += mask.byteLength;
    }
    if (colorLayer && !layers.has(colorLayer)) {
      layers.add(colorLayer);
      bytes += 4 * terrain.width * terrain.height;
    }
    if (bytes > 48 * 1024 * 1024 || stack.length - i > 50) {
      stack.splice(0, Math.min(i + 1, stack.length - 1));
      break;
    }
  }
}

function replaceLevel(next, { history = true, name, changed = true } = {}) {
  const terrainChanged = level?.terrain !== next.terrain;
  if (level && history) {
    keep(undo, snapshot());
    redo.length = 0;
  }
  shownPlacement = null;
  level = next;
  dirty = changed;
  anchor = undefined;
  if (name !== undefined) $("name").value = name;
  $("map-screen").style.setProperty("--map-ratio", level.width / level.height);
  $("coordinates").textContent = `${level.width} × ${level.height}`;
  $("map-message").hidden = true;
  displayTerrainSettings();
  updateStyle();
  if (terrainChanged && level.kind !== "png" && preview.checked && hasColourSource(level)) showCanvas();
  updatePreview();
}

function travel(from, to) {
  if (!level || !from.length) return;
  keep(to, snapshot());
  const previous = from.pop();
  replaceLevel(previous.level, { history: false, name: previous.name, changed: previous.dirty });
}

function loadFile(file) {
  if (!(isMap(file.name) || isReplay(file.name))) {
    status("Choose a BIT, LEV, PNG, BMP or WAgame file.", true);
    return false;
  }
  return loadLevel(file.name, () => openMap(file));
}

function loadLibraryEntry(folder, entry, selected) {
  return loadLevel(entry.name, () => openEntry(folder, entry), selected);
}

async function loadLevel(filename, read, selected = null) {
  const revision = ++loadRevision;
  status(`Loading ${filename}…`);
  try {
    const data = await read();
    if (revision !== loadRevision) return false;
    const item = levelData(data);
    if (item.kind === "png") {
      item.colorLayer = await ColorLayer.load(item.width, item.height, item.paper);
      item.palette = sourceColors(item.colorLayer);
    }
    if (revision !== loadRevision) return false;
    replaceLevel(item, { name: baseName(filename), changed: false });
    objectHistory = [];
    library.setSelection(selected);
    status(`Loaded ${filename}`);
    return true;
  } catch (error) {
    if (revision === loadRevision) status(error.message, true);
    return false;
  }
}

function complexity() {
  return Number($("complexity").value);
}

function templateInfo(index, seed) {
  const current = level?.info;
  return {
    land_seed: seed, style: index % 4, cavern_flag: index >= 4 ? 1 : 0,
    no_indestructible_borders: 1, object_seed: current?.object_seed ?? 0,
    object_percentage: current?.object_percentage ?? 50, bridge_percentage: current?.bridge_percentage ?? 40,
    soil_texture_index: current?.soil_texture_index ?? 6, terrain_version: current?.terrain_version ?? 0,
    water_level: current?.water_level ?? 0, water_color: current?.water_color ?? 0,
  };
}

async function batch(seed, { initial = false, apply = false } = {}) {
  const revision = ++generationRevision;
  const loadAtStart = loadRevision;
  const selected = initial ? 0 : library.selectedTemplate;
  const named = seed !== undefined;
  const base = named ? seed : randomSeed();
  let running = base;
  const settings = Array.from({ length: 8 }, (_, index) => {
    const land = initial ? base : complexitySeed(running, complexity());
    running = nextSeed(running);
    return templateInfo(index, land);
  });
  $("generate").disabled = true;
  if (initial) library.render();
  else status("Generating eight templates…");
  try {
    const variants = await engine({ action: "generate", settings });
    if (revision !== generationRevision) return;
    for (const [index, template] of library.templates.entries()) {
      templateHistory[index].push(template);
      if (templateHistory[index].length > 12) templateHistory[index].shift();
    }
    library.setTemplates(variants, selected);
    if ((initial && !level || apply) && loadAtStart === loadRevision) applyTemplate(selected, initial);
    if (!initial) status("Eight new templates generated.");
  } catch (error) {
    status(error.message, true);
    if (!level) $("map-message").textContent = "Terrain engine unavailable";
  } finally {
    $("generate").disabled = false;
  }
}

async function regenerateTemplate(index, back) {
  if (!$("generate").disabled) {
    const variants = library.templates.slice();
    if (back) {
      const previous = templateHistory[index].pop();
      if (!previous) return status("There is no earlier template in this slot.");
      variants[index] = previous;
      library.setTemplates(variants);
      return;
    }
    const revision = ++generationRevision;
    try {
      const [variant] = await engine({ action: "generate", settings: [templateInfo(
        index, complexitySeed(randomSeed(), complexity()))] });
      if (revision !== generationRevision) return;
      templateHistory[index].push(variants[index]);
      if (templateHistory[index].length > 12) templateHistory[index].shift();
      variants[index] = variant;
      library.setTemplates(variants);
    } catch (error) {
      status(error.message, true);
    }
  }
}

function applyTemplate(index, initial = false) {
  const template = library.templates[index];
  if (!template) return;
  loadRevision++;
  library.selectedTemplate = index;
  library.setSelection(null);
  const item = levelData(template);
  replaceLevel(item, { history: !initial, changed: !initial });
  if (!initial) status("");
  if (library.tab === "templates") library.render();
}

function modifySettings(changes, flags = {}) {
  if (!level) return;
  replaceLevel({ ...level, info: { ...level.info, ...changes }, ...flags });
}

function parseSeed(value) {
  const text = value.trim();
  if (!/^(?:-?\d+|0x[\da-f]+)$/i.test(text)) throw new Error("Use a decimal or hexadecimal 32-bit seed.");
  const seed = Number(text);
  if (!Number.isInteger(seed) || seed < -2147483648 || seed > 4294967295) {
    throw new Error("The seed is outside the 32-bit range.");
  }
  return seed >>> 0;
}

async function setLandSeed(seed) {
  if (level?.kind !== "lev" || seed === level.info.land_seed) return;
  const original = level;
  const revision = ++loadRevision;
  try {
    const [item] = await engine({ action: "generate", settings: [{ ...original.info, land_seed: seed }] });
    if (revision !== loadRevision || original !== level) return;
    replaceLevel(levelData(item));
  } catch (error) {
    status(error.message, true);
  }
}

function cycleStyle(direction) {
  if (!level) return;
  const current = stockStyle(level.info);
  const legacy = level.info.terrain_version === -1;
  const length = legacy ? themes.length - 1 : themes.length;
  const next = ((Number.isInteger(current) && current < length ? current : 6) + length + direction) % length;
  if (level.kind === "png") return status("PNG colours are embedded. Convert to BIT to apply a terrain texture.", true);
  modifySettings(styleSettings(next, legacy), { embeddedTheme: null });
}

function toggleThinning() {
  if (!level) return;
  const style = stockStyle(level.info);
  if (style === 28 || !themes[style] || level.embeddedTheme) {
    status("Choose a terrain from the version 3.0 style list to use legacy thinning.", true);
    return;
  }
  modifySettings(styleSettings(style, level.info.terrain_version !== -1));
}

function setBorder(mode) {
  if (!level || stroke) return;
  const current = placementMode(level);
  if (mode === "top" && current === "top") mode = "none";
  if (mode === current) return;
  const cavern = mode === "full" ? level.info.cavern_flag : Number(mode === "top");
  const changes = { cavern_flag: cavern, no_indestructible_borders: Number(mode !== "full") };
  if (current === "full" && level.info.water_level === waterDropLevel()) changes.water_level = 0;
  // LEV uses this flag to generate the shape, so keep the existing shape as a bitmap.
  const frozen = level.kind === "lev" && cavern !== level.info.cavern_flag;
  modifySettings(changes, frozen ? { kind: "bit", origin: null } : {});
}

function waterDropLevel() {
  if (!level) return null;
  const percent = Math.round(1300 / level.height);
  return percent > 0 && Math.floor(level.height * percent / 100) === 13 ? percent : null;
}

function setDrops() {
  if (!level) return;
  const percent = waterDropLevel();
  if (percent === null) {
    status("Water drops are unavailable at this map height.", true);
    return;
  }
  const active = placementMode(level) === "full" && level.info.water_level === percent;
  modifySettings({ no_indestructible_borders: 0, water_level: active ? 0 : percent });
}

async function attach(connected) {
  savedMenu.close();
  installation = connected;
  themeCache.clear();
  girderCache.clear();
  shownPlacement = null;
  for (const url of swatchCache.values()) URL.revokeObjectURL(url);
  swatchCache.clear();
  $("name-menu").title = `Browse saved maps in ${connected.root.name}. Right-click to change the game folder.`;
  status(connected.readOnly ? "Local files connected. Save downloads the map." : "");
  if ($("installation-dialog").open) $("installation-dialog").close();
  if (connected.readOnly) storedFolder(null).catch(() => {});
  else if (connected.root.handle) storedFolder(connected.root.handle).catch(() => {});
  if (connected.path) localStorage.setItem("openworms-installation-path", connected.path);
  localStorage.setItem("openworms-folder-choice", "connected");
  await library.attach(connected);
  updateStyle();
  updatePreview();
}

function disconnect() {
  savedMenu.close();
  installation = null;
  storedFolder(null).catch(() => {});
  themeCache.clear();
  girderCache.clear();
  shownPlacement = null;
  for (const url of swatchCache.values()) URL.revokeObjectURL(url);
  swatchCache.clear();
  if ($("installation-dialog").open) $("installation-dialog").close();
  localStorage.setItem("openworms-folder-choice", "silhouette");
  $("name-menu").title = "Browse saved maps. Right-click to connect a game folder.";
  library.attach(null);
  updateStyle();
  updatePreview();
  status("Local files are disconnected.");
}

let folderServer;

function folderError(message) {
  $("folder-error").textContent = message;
  $("folder-error").hidden = false;
}

async function chooseFolder() {
  $("folder-error").hidden = true;
  if (folderServer?.localFolders) {
    const path = $("folder-path").value.trim();
    if (!path) {
      folderError("Enter the full path to your Worms Armageddon folder.");
      $("folder-path").focus();
      return;
    }
    const button = $("pick-install");
    button.disabled = true;
    try {
      await attach(await connectPath(path));
    } catch (error) {
      folderError(error.message);
    } finally {
      button.disabled = false;
    }
    return;
  }
  if (typeof window.showDirectoryPicker !== "function") return;
  try {
    const handle = await window.showDirectoryPicker({ id: "openworms-installation", mode: "read" });
    await attach(await readInstallation({ name: handle.name, kind: "directory", handle }));
  } catch (error) {
    if (error.name === "AbortError") return;
    if (error.name === "SecurityError") {
      folderError("Direct folder access was blocked. Drop the game folder here or choose a Level.dir file.");
    } else folderError(error.message);
  }
}

async function startInstallation() {
  folderServer = await nativeServer;
  const choice = localStorage.getItem("openworms-folder-choice");
  if (folderServer?.localFolders) {
    const previousPath = localStorage.getItem("openworms-installation-path");
    $("folder-path-row").hidden = false;
    $("folder-path").value = previousPath || folderServer.installationPath || "";
    $("pick-install").textContent = "Connect";
    $("web-folder-options").hidden = true;
    $("pick-terrain").hidden = true;
    $("folder-description").textContent = "Enter the installation path. The local editor reads game files as you open them.";
    if (choice === "connected" && previousPath) {
      try {
        await attach(await connectPath(previousPath));
        return;
      } catch (error) {
        folderError(error.message);
      }
    }
  } else if (typeof window.showDirectoryPicker !== "function") {
    $("pick-install").hidden = true;
  }
  if (choice === "silhouette") {
    disconnect();
    return;
  }
  if (!folderServer?.localFolders) {
    try {
      const handle = await storedFolder();
      if (handle && await handle.queryPermission({ mode: "read" }) === "granted") {
        await attach(await readInstallation({ name: handle.name, kind: "directory", handle }));
        return;
      }
    } catch {
      // A folder may have moved or the browser may have revoked permission.
    }
  }
  if (!$("installation-dialog").open) showInstallation();
}

function copyForEdit() {
  const item = { ...level, terrain: level.terrain.copy(), origin: null };
  if (level.colorLayer) {
    item.colorLayer = level.colorLayer.copy();
    item.paper = null;
  } else item.kind = "bit";
  return item;
}

function brushColor(item) {
  return item.palette?.selected ?? 0xffffff;
}

function editTerrain(operation) {
  if (!level) return;
  const item = copyForEdit();
  operation(item);
  replaceLevel(item);
}

function convertToBit() {
  if (level?.kind !== "png") return;
  const terrain = level.terrain.fit(classicWidth, classicHeight);
  const resized = terrain !== level.terrain;
  preview.checked = false;
  const { colorLayer, palette, paletteSize, ...classic } = level;
  replaceLevel({
    ...classic, width: terrain.width, height: terrain.height, terrain, kind: "bit", paper: null,
    origin: null, embeddedTheme: null, holes: classicHoles, info: { ...level.info, style: 0xffffffff },
  });
  status(resized ? "Converted to BIT and fitted to 1920 × 696. Save to write the map." :
    "Converted to BIT. Save to write the map.");
}

function point(event) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: cap(Math.floor((event.clientX - rect.left) * level.width / rect.width), 0, level.width - 1),
    y: cap(Math.floor((event.clientY - rect.top) * level.height / rect.height), 0, level.height - 1),
  };
}

function strokePosition(event) {
  const input = point(event);
  if (event.ctrlKey) {
    if (Math.abs(input.x - stroke.start.x) >= Math.abs(input.y - stroke.start.y)) input.y = stroke.start.y;
    else input.x = stroke.start.x;
  }
  if (event.altKey) {
    const dx = input.x - stroke.last.x, dy = input.y - stroke.last.y;
    const ratio = Math.min(1, 8 / (Math.hypot(dx, dy) || 1));
    input.x = stroke.last.x + Math.round(dx * ratio);
    input.y = stroke.last.y + Math.round(dy * ratio);
  }
  return input;
}

canvas.addEventListener("pointerdown", event => {
  if (!level || stroke || ![0, 2].includes(event.button)) return;
  event.preventDefault();
  const current = point(event);
  const from = event.shiftKey && anchor ? anchor : current;
  const solid = tool === "erase" ? event.button === 2 : event.button === 0;
  if (tool === "fill") {
    editTerrain(item => {
      item.terrain.fill(current.x, current.y, solid, item.colorLayer?.painter(solid, brushColor(item)));
    });
    anchor = current;
    return;
  }
  ++previewRevision;
  previewJob = null;
  keep(undo, snapshot());
  redo.length = 0;
  level = copyForEdit();
  dirty = true;
  canvas.setPointerCapture(event.pointerId);
  stroke = { id: event.pointerId, start: from, last: from, solid, size: Number($("brush-size").value),
    paint: level.colorLayer?.painter(solid, brushColor(level)) };
  const end = strokePosition(event);
  level.terrain.line(from, end, stroke.size, solid, stroke.paint);
  stroke.last = end;
  queueCanvas();
});

canvas.addEventListener("pointermove", event => {
  if (!level) return;
  const cursor = point(event);
  $("coordinates").textContent = `${cursor.x}, ${cursor.y} · ${level.width} × ${level.height}`;
  if (stroke?.id !== event.pointerId) return;
  const end = strokePosition(event);
  level.terrain.line(stroke.last, end, stroke.size, stroke.solid, stroke.paint);
  stroke.last = end;
  queueCanvas();
});

function finishStroke(event) {
  if (stroke?.id !== event.pointerId) return;
  anchor = stroke.last;
  stroke = undefined;
  if (frame) cancelAnimationFrame(frame);
  frame = undefined;
  if (!level.colorLayer) showCanvas();
  displayTerrainSettings();
  updatePreview();
}

for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) canvas.addEventListener(name, finishStroke);
canvas.addEventListener("pointerleave", () => {
  if (level) $("coordinates").textContent = `${level.width} × ${level.height}`;
});
canvas.addEventListener("contextmenu", event => event.preventDefault());
canvas.addEventListener("wheel", event => {
  if (!level) return;
  event.preventDefault();
  const size = Number($("brush-size").value);
  brushSize(cap(size - Math.sign(event.deltaY) * (size < 12 ? 2 : 8), 1, 192));
}, { passive: false });

function brushSize(size) {
  displayRange($("brush-size"), size);
  $("brush-size-value").value = `${size} px`;
}

function activateTool(name) {
  tool = name;
  for (const button of document.querySelectorAll("[data-tool]")) {
    const active = button.dataset.tool === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", active);
  }
}

function filename(raw, suffix) {
  raw = raw.trim();
  const cleaned = (/\.(png|lev|bit)$/i.test(raw) ? baseName(raw) : raw)
    .replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").replace(/[. ]+$/, "").trim();
  if (/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(cleaned)) return `Map-${cleaned}${suffix}`;
  return `${cleaned || "Untitled"}${suffix}`;
}

let saving = false;
async function save(suffix) {
  if (!level || saving || stroke) return;
  saving = true;
  const current = level;
  const title = $("name").value;
  const folder = library.folder("saved");
  const destination = library.folderPath("saved");
  try {
    const directSave = installation && !installation.readOnly;
    if (directSave && !folder) throw new Error("The connected installation has no SavedLevels folder.");
    const writable = await writableFolder(folder);
    if (directSave && folder && !writable) throw new Error(`Allow write access to ${destination} to save the map.`);
    status(writable ? `Saving map to ${destination}…` : "Preparing map download…");
    let options = {};
    if (suffix === ".png") {
      try {
        options = await renderOptions(current);
      } catch (error) {
        options = { silhouette: true };
        status(`${error.message} Saving a silhouette.`, true);
      }
    }
    const payload = mappedLevel(current);
    if (canSetHoles(current) && current.holes) payload.holes = (await pngPlacement(current)).target;
    if (current.colorLayer && !payload.paper) payload.paper = await current.colorLayer.packed();
    const output = await engine({ action: "save", level: payload, suffix, ...options });
    const name = filename(title, output.suffix);
    const data = output.data;
    if (writable) {
      let result = await saveEntry(folder, name, data);
      if (result.exists) {
        if (!confirm(`Replace "${result.exists}" in ${destination}?`)) return status("Save cancelled.");
        result = await saveEntry(folder, result.exists, data, true);
      }
      if (!result.entry) throw new Error("The file changed before it could be saved.");
      library.thumbnails.clear();
      if (level === current) library.setSelection({ entry: result.entry, folder });
      if (library.tab === "saved") library.render();
      status(`Saved ${name} in ${destination}`);
    } else {
      download(data, name);
      status(`Downloaded ${name}`);
    }
    if (level === current) dirty = false;
  } catch (error) {
    status(error.message, true);
  } finally {
    saving = false;
  }
}

function rightClick(element, handler) {
  element.addEventListener("contextmenu", event => { event.preventDefault(); handler(event); });
}

for (const item of document.querySelectorAll("[data-tool]")) item.onclick = () => activateTool(item.dataset.tool);
for (const item of document.querySelectorAll("[data-border]")) item.onclick = () => setBorder(item.dataset.border);
for (const [id, key] of [["bridges", "bridge_percentage"], ["objects", "object_percentage"]]) {
  $(id).oninput = () => {
    const value = Number($(id).value);
    displayRange($(id), value);
    $(`${id}-value`).value = Number((value / 10).toFixed(1));
  };
  $(id).onchange = () => {
    const value = Number($(id).value);
    modifySettings({ [key]: value });
  };
}

function stepHoles(direction, fine) {
  if (!canSetHoles(level)) return;
  const current = level.holes;
  const holes = fine ? cap(current + direction, 0, maxHoles)
    : direction > 0 ? holeSteps.find(value => value > current) ?? maxHoles
      : holeSteps.findLast(value => value < current) ?? 0;
  if (holes !== current) modifySettings({}, { holes });
}

$("holes").onclick = event => stepHoles(1, event.shiftKey);
rightClick($("holes"), event => stepHoles(-1, event.shiftKey));
$("holes").onkeydown = event => {
  if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  stepHoles(["ArrowUp", "ArrowRight"].includes(event.key) ? 1 : -1, event.shiftKey);
};
$("complexity").oninput = () => {
  const value = complexity();
  displayRange($("complexity"), value);
  $("complexity-value").value = value;
};

$("undo").onclick = () => travel(undo, redo);
$("redo").onclick = () => travel(redo, undo);
$("invert").onclick = () => editTerrain(item => {
  item.terrain.invert();
  item.colorLayer?.paintMask(item.terrain, brushColor(item));
});
$("brush-size").oninput = event => brushSize(Number(event.target.value));
preview.onchange = updatePreview;
rightClick($("preview-control"), () => save(".png"));
$("convert-to-bit").onclick = convertToBit;
$("water-level").oninput = event => displayWater(Number(event.target.value));
$("water-level").onchange = event => modifySettings({ water_level: Number(event.target.value) });
$("drops").onclick = setDrops;
rightClick($("water-level"), setDrops);
$("theme-prev").onclick = () => cycleStyle(-1);
$("theme-next").onclick = () => cycleStyle(1);
$("theme").onclick = event => {
  if (!level) return;
  if (event.ctrlKey) toggleThinning();
  else cycleStyle(1);
};
rightClick($("theme"), event => {
  if (event.ctrlKey) toggleThinning();
  else cycleStyle(-1);
});
$("generate").onclick = event => {
  if (event.shiftKey) batch(textSeed($("name").value), { apply: true });
  else batch();
};
$("name").onkeydown = event => {
  if (event.key === "Enter") {
    library.select("templates");
    batch(textSeed(event.currentTarget.value), { apply: true });
  }
};
$("land-seed").onchange = event => {
  try { setLandSeed(parseSeed(event.target.value)); }
  catch (error) { status(error.message, true); displayTerrainSettings(); }
};
$("object-seed").onchange = event => {
  try {
    if (!level) return;
    const seed = parseSeed(event.target.value);
    rememberObjectSeed();
    setObjectSeed(seed, level.holes);
  } catch (error) { status(error.message, true); displayTerrainSettings(); }
};
for (const id of ["land-seed", "object-seed"]) $(id).onkeydown = event => {
  if (event.key === "Enter") event.currentTarget.blur();
};
$("randomize-land").onclick = () => setLandSeed(complexitySeed(randomSeed(), complexity()));
function rememberObjectSeed() {
  objectHistory.push({ seed: objectSeed(level), holes: level.holes });
}

function setObjectSeed(seed, holes) {
  // Color maps use the first waLV word for placement in W:A.
  const settings = level.kind === "png" ? { land_seed: seed, object_seed: seed } : { object_seed: seed };
  modifySettings(settings, { holes });
}

$("reseed").onclick = event => {
  if (!level) return;
  if (event.shiftKey) {
    const previous = objectHistory.pop();
    if (previous) setObjectSeed(previous.seed, previous.holes);
  } else {
    rememberObjectSeed();
    setObjectSeed(randomSeed(), event.ctrlKey && canSetHoles(level) ? maxHoles : level.holes);
  }
};
$("installation-dialog").addEventListener("cancel", event => {
  if (!installation) { event.preventDefault(); disconnect(); }
});
$("pick-install").onclick = chooseFolder;
$("connect-files").onclick = showInstallation;
$("pick-terrain").onclick = () => $("terrain-file").click();
$("terrain-file").onchange = async event => {
  const [file] = event.target.files;
  event.target.value = "";
  if (!file) return;
  const style = level && !level.embeddedTheme ? currentStyle(level) : "Cheese";
  try {
    const archive = await readTerrainArchive(file);
    await engine({ action: "swatch", theme: archive });
    await attach({ root: { name: style }, readOnly: true, themeOnly: true,
      themes: new Map([[style.toLowerCase(), { archive }]]) });
  } catch (error) {
    folderError(error.message);
  }
};
$("skip-install").onclick = disconnect;
$("folder-path").onkeydown = event => {
  if (event.key === "Enter" && !$("pick-install").disabled) chooseFolder();
};
$("file-input").onchange = async event => {
  const [file] = event.target.files;
  if (file) await loadFile(file);
  event.target.value = "";
};
rightClick($("name-menu"), showInstallation);
rightClick($("load"), () => installation?.imports ? library.select("imports") : pickFile());
$("load").onclick = async () => {
  const raw = $("name").value.trim().toLowerCase();
  const folder = library.folder("saved");
  if (folder && raw) {
    try {
      const names = [raw, ...["lev", "bit", "png", "bmp"].map(extension => `${raw}.${extension}`)];
      const entry = await lookupMap(folder, names);
      if (entry) return void await loadLibraryEntry(folder, entry, { entry, folder });
    } catch (error) { status(error.message, true); return; }
  }
  pickFile();
};
$("save").onclick = () => save();
$("exit").onclick = () => {
  if (dirty && !confirm("Exit the editor with unsaved changes?")) return;
  if (window.opener) window.close();
  $("exit-dialog").showModal();
};
document.addEventListener("dragover", event => {
  if (event.dataTransfer.types.includes("Files")) event.preventDefault();
});
document.addEventListener("drop", async event => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  const entries = Array.from(event.dataTransfer.items, item => item.getAsEntry?.() ?? item.webkitGetAsEntry?.());
  const folder = entries.find(entry => entry?.isDirectory);
  if (folder) {
    try {
      if (!$("installation-dialog").open) showInstallation();
      $("folder-error").hidden = true;
      await attach(await readDroppedInstallation(folder));
    } catch (error) {
      folderError(error.message);
    }
    return;
  }
  const [file] = event.dataTransfer.files;
  if (!file) return;
  if ($("installation-dialog").open) $("installation-dialog").close();
  loadFile(file);
});
document.addEventListener("keydown", event => {
  if (document.querySelector("dialog[open]")) return;
  const key = event.key.toLowerCase();
  if (event.ctrlKey || event.metaKey) {
    if (key === "s") { event.preventDefault(); save(); }
    if (key === "o") {
      event.preventDefault();
      if (event.shiftKey) showInstallation();
      else pickFile();
    }
  }
  if (event.target.matches("input") || event.altKey) return;
  if (event.ctrlKey || event.metaKey) {
    if (key === "z" || key === "y") {
      event.preventDefault();
      if (event.shiftKey || key === "y") travel(redo, undo);
      else travel(undo, redo);
    }
  } else if (["b", "e", "f"].includes(key)) activateTool({ b: "brush", e: "erase", f: "fill" }[key]);
});

brushSize(32);
displayRange($("complexity"), complexity());
showCanvas();
startInstallation();
batch(324508639, { initial: true });
