const MAP_LIMIT = 32 * 1024 * 1024;
const SETTINGS_LIMIT = 32 * 1024 * 1024;
const DIR_LIMIT = 16 * 1024 * 1024;
export const suffixOf = name => name.slice(name.lastIndexOf(".")).toLowerCase();
export const baseName = name => name.replace(/\.[^.]+$/, "");
export const isMap = name => /\.(bit|lev|png|bmp)$/i.test(name);
export const isReplay = name => /\.wagame$/i.test(name);

export function encode(bytes) {
  if (bytes.toBase64) return bytes.toBase64();
  const parts = [];
  for (let offset = 0; offset < bytes.length; offset += 16384) {
    parts.push(String.fromCharCode(...bytes.subarray(offset, offset + 16384)));
  }
  return btoa(parts.join(""));
}

export function decode(value) {
  return Uint8Array.fromBase64 ? Uint8Array.fromBase64(value) : Uint8Array.from(atob(value), c => c.charCodeAt(0));
}

export const pngURL = data => URL.createObjectURL(new Blob([decode(data)], { type: "image/png" }));

export async function fileData(file, thumbnail = false) {
  if (!isReplay(file.name)) {
    if (file.size > MAP_LIMIT) throw new Error("The map is larger than 32 MB.");
    return encode(new Uint8Array(await file.arrayBuffer()));
  }
  const header = new DataView(await file.slice(0, 8).arrayBuffer());
  if (header.byteLength !== 8 || header.getUint16(0) !== 0x5741) throw new Error("Invalid WAgame header.");
  const mapSize = header.getUint32(4, true);
  if (!mapSize) throw new Error("This replay has no embedded map.");
  const offset = 8 + mapSize;
  if (mapSize < 4 || mapSize > MAP_LIMIT || offset + 4 > file.size) {
    throw new Error("The replay map block is incomplete or too large.");
  }
  if (thumbnail) {
    const bytes = new Uint8Array(offset + 4);
    bytes.set(new Uint8Array(await file.slice(0, offset).arrayBuffer()));
    return encode(bytes);
  }
  const settings = new DataView(await file.slice(offset, offset + 4).arrayBuffer()).getUint32(0, true);
  if (settings > SETTINGS_LIMIT || offset + 4 + settings > file.size) {
    throw new Error("The replay settings are incomplete or too large.");
  }
  return encode(new Uint8Array(await file.slice(0, offset + 4 + settings).arrayBuffer()));
}

const engineEndpoint = new URL("__editor", location.href);
export const nativeServer = /^(127\.0\.0\.1|localhost)$/.test(location.hostname)
  ? fetch(engineEndpoint, { cache: "no-store" }).then(async response => {
    if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) return null;
    const server = await response.json();
    return server.native === true ? server : null;
  }).catch(() => null) : Promise.resolve(null);
export const nativeEngine = nativeServer.then(server => Boolean(server));

let worker;
let nextID = 0;
const waiting = new Map();

export async function engine(request) {
  if (await nativeEngine) {
    const response = await fetch(engineEndpoint, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request),
    });
    if (!response.ok) throw new Error(`The local engine returned HTTP ${response.status}.`);
    const { error, result } = await response.json();
    if (error) throw new Error(error);
    return result;
  }
  if (!worker) {
    worker = new Worker(new URL("./worker.js", import.meta.url));
    worker.onmessage = ({ data: { id, error, result } }) => {
      const request = waiting.get(id);
      if (!request) return;
      waiting.delete(id);
      if (error) request.reject(new Error(error));
      else request.resolve(result);
    };
    worker.onerror = event => {
      for (const { reject } of waiting.values()) reject(new Error(event.message || "The browser engine failed to start."));
      waiting.clear();
      worker.terminate();
      worker = undefined;
    };
  }
  return new Promise((resolve, reject) => {
    const id = ++nextID;
    waiting.set(id, { resolve, reject });
    worker.postMessage({ id, request });
  });
}

export async function openMap(file, thumb = false) {
  return engine({ action: "open", file: await fileData(file, thumb), suffix: suffixOf(file.name), thumb });
}

async function children(directory) {
  if (!directory) return [];
  if (directory.entries) return [...directory.entries.values()];
  const result = [];
  for await (const handle of directory.handle.values()) {
    result.push({ name: handle.name, kind: handle.kind, handle });
  }
  return result;
}

export async function child(directory, name, kind) {
  if (!directory) return null;
  const key = name.toLowerCase();
  if (directory.entries) {
    const exact = directory.entries.get(name);
    if (exact?.kind === kind) return exact;
    return [...directory.entries.values()]
      .find(item => item.kind === kind && item.name.toLowerCase() === key) ?? null;
  }
  try {
    const handle = kind === "directory" ? await directory.handle.getDirectoryHandle(name)
      : await directory.handle.getFileHandle(name);
    return { name: handle.name, kind: handle.kind, handle };
  } catch (error) {
    if (!["TypeError", "NotFoundError", "TypeMismatchError"].includes(error.name)) throw error;
  }
  return (await children(directory)).find(entry => entry.kind === kind && entry.name.toLowerCase() === key) || null;
}

function localAction(action, folder, extra = {}) {
  const { token, source, parts } = folder.local;
  return engine({ action, token, source, parts, ...extra });
}

export async function connectPath(path) {
  const result = await engine({ action: "local_attach", path });
  const installation = { root: { name: result.name }, path: result.path, token: result.token };
  for (const source of result.sources) {
    installation[source] = {
      kind: "directory", local: { token: result.token, source, parts: [] },
    };
  }
  return installation;
}

export async function readInstallation(root) {
  const data = await child(root, "Data", "directory");
  const users = await child(root, "User", "directory");
  const themes = await child(data, "Level", "directory");
  if (!themes || !users) throw new Error("Choose the installation containing both DATA/Level and User.");
  return installationFromFolders(root, themes, users);
}

export async function readInstallationFiles(files) {
  const folder = name => ({ name, kind: "directory", entries: new Map() });
  let root;
  for (const file of files) {
    const [rootName, ...parts] = file.webkitRelativePath.split("/");
    if (!rootName || !parts.length) continue;
    root ??= folder(rootName);
    if (rootName !== root.name) throw new Error("Choose one game folder at a time.");
    const name = parts.pop();
    let parent = root;
    for (const part of parts) {
      if (!parent.entries.has(part)) parent.entries.set(part, folder(part));
      parent = parent.entries.get(part);
    }
    parent.entries.set(name, { name, kind: "file", file });
  }
  const data = await child(root, "Data", "directory");
  const level = await child(data, "Level", "directory");
  const users = level ? await child(root, "User", "directory") : null;
  const installation = await installationFromFolders(root, level ?? root, users);
  const archives = await Promise.all([...installation.themes.values()].map(theme => child(theme, "Level.dir", "file")));
  if (!archives.some(Boolean)) {
    throw new Error("Choose the Worms Armageddon folder or its DATA/Level folder containing the terrain archives.");
  }
  return { ...installation, readOnly: true };
}

async function installationFromFolders(root, themes, users) {
  const [saved, games, imports, available] = await Promise.all([
    child(users, "SavedLevels", "directory"), child(users, "Games", "directory"),
    child(users, "Import", "directory"), children(themes),
  ]);
  return { root, saved, games, imports, themes: new Map(available.filter(item => item.kind === "directory")
    .map(item => [item.name.toLowerCase(), item])) };
}

const listings = new WeakMap();

async function listMaps(directory) {
  const filter = directory.source === "games" ? isReplay : isMap;
  return (await children(directory))
    .filter(entry => entry.kind === "directory" || filter(entry.name))
    .sort((a, b) => a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name, "en", { numeric: true, sensitivity: "base" }));
}

function browserListing(directory, source) {
  if (!listings.has(directory)) {
    listings.set(directory, listMaps({ ...directory, source }).catch(error => {
      listings.delete(directory);
      throw error;
    }));
  }
  return listings.get(directory);
}

export async function listPage(folder, source, page, size) {
  if (folder.local) {
    const result = await localAction("local_page", folder, { page, size });
    for (const entry of result.entries) {
      if (entry.kind === "directory") {
        entry.local = { ...folder.local, parts: [...folder.local.parts, entry.name] };
      }
    }
    return result;
  }
  const entries = await browserListing(folder, source);
  const pages = Math.max(1, Math.ceil(entries.length / size));
  page = Math.min(page, pages - 1);
  return { entries: entries.slice(page * size, (page + 1) * size), page, pages };
}

export async function lookupMap(folder, names) {
  if (folder.local) {
    const name = await localAction("local_lookup", folder, { names });
    return name ? { name, kind: "file" } : null;
  }
  const entries = await browserListing(folder, "saved");
  for (const name of names) {
    const entry = entries.find(item => item.kind === "file" && item.name.toLowerCase() === name.toLowerCase());
    if (entry) return entry;
  }
  return null;
}

export async function openEntry(folder, entry, thumb = false) {
  if (folder.local) return localAction("local_open", folder, { name: entry.name, thumb });
  return openMap(entry.file ?? await entry.handle.getFile(), thumb);
}

export const writableFolder = folder => folder?.local ? true :
  folder?.handle ? folder.handle.requestPermission({ mode: "readwrite" })
    .then(result => result === "granted").catch(() => false) : false;

export async function saveEntry(folder, name, data, replace = false) {
  if (folder.local) {
    const result = await localAction("local_write", folder, { name, data, replace });
    return result.exists ? result : { entry: { name: result.name, kind: "file" } };
  }
  const existing = await child(folder, name, "file");
  if (existing && !replace) return { exists: existing.name };
  const handle = existing?.handle || await folder.handle.getFileHandle(name, { create: true });
  const file = await handle.createWritable();
  try {
    await file.write(decode(data));
    await file.close();
  } catch (error) {
    await file.abort().catch(() => {});
    throw error;
  }
  listings.delete(folder);
  return { entry: { name: handle.name, kind: handle.kind, handle } };
}

export async function getTheme(installation, name) {
  if (installation?.token) return engine({ action: "local_theme", token: installation.token, name });
  const folder = installation?.themes.get(name.toLowerCase());
  const archive = await child(folder, "Level.dir", "file");
  if (!archive) return null;
  const file = archive.file ?? await archive.handle.getFile();
  if (file.size > DIR_LIMIT) throw new Error("The terrain archive exceeds 16 MB.");
  return encode(new Uint8Array(await file.arrayBuffer()));
}

function preferences() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("openworms-map-editor", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("settings");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function storedFolder(handle = undefined) {
  const database = await preferences();
  try {
    return await new Promise((resolve, reject) => {
      const mode = handle === undefined ? "readonly" : "readwrite";
      const transaction = database.transaction("settings", mode);
      const store = transaction.objectStore("settings");
      const request = handle === undefined ? store.get("installation")
        : handle === null ? store.delete("installation") : store.put(handle, "installation");
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    database.close();
  }
}

export function download(data, filename) {
  const url = URL.createObjectURL(new Blob([decode(data)], { type: "application/octet-stream" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export const sources = {
  wmdb: {
    origin: "https://www.wmdb.org",
    catalog: "https://www.wmdb.org/maps",
    page: n => `/maps/?page=${n}`,
    item: id => `/${id}`,
    file: id => `/maps/${id}-download`,
    thumb: id => `/images/maps/medium/${id}.jpg`,
  },
  tus: {
    origin: "https://www.tus-wa.com",
    catalog: "https://www.tus-wa.com/maps/",
    page: n => `/maps/?sort=id;desc;start=${(n - 1) * 50}`,
    item: id => `/maps/map-${id}/`,
    file: id => `/maps/download/map-${id}/`,
  },
};

async function fetchCatalog(tab, url, localPath) {
  const target = tab === "wmdb" && await nativeEngine ? new URL(localPath, location.href) : url;
  const response = await fetch(target, { credentials: "omit", signal: AbortSignal.timeout(18000) });
  if (!response.ok) throw new Error(`The catalog returned HTTP ${response.status}.`);
  return response;
}

export async function remotePage(tab, page) {
  const source = sources[tab];
  const response = await fetchCatalog(tab, source.origin + source.page(page), `__wmdb/list/${page}`);
  const html = await response.text();
  // Extract links from an inert template. External markup is never attached.
  const parser = document.createElement("template");
  parser.innerHTML = html;
  const images = new Map();
  if (tab === "tus") {
    for (const image of parser.content.querySelectorAll("img[src]")) {
      const path = new URL(image.getAttribute("src"), source.origin);
      const match = /^\/maps\/\d+\/thumbs2\/(\d+)\.(?:png|jpe?g)$/i.exec(path.pathname);
      if (match && path.origin === source.origin) images.set(match[1], path.href);
    }
  }
  const found = new Map();
  for (const link of parser.content.querySelectorAll("a[href]")) {
    const url = new URL(link.getAttribute("href"), source.origin);
    if (url.origin !== source.origin) continue;
    const match = (tab === "wmdb" ? /^\/(\d+)\/?$/ : /^\/maps\/map-(\d+)\/$/).exec(url.pathname);
    const name = link.textContent.trim();
    if (!match || !name || found.has(match[1])) continue;
    const id = match[1];
    found.set(id, { id, name, image: tab === "wmdb" ? source.origin + source.thumb(id) : images.get(id) });
  }
  if (!found.size && /verify|captcha|not a robot/i.test(html)) {
    throw new Error("The catalog requested a browser verification. Open the catalog to complete it or import the downloaded map.");
  }
  return [...found.values()];
}

export async function remoteFile(tab, id, label) {
  if (!/^[1-9][0-9]{0,7}$/.test(id)) throw new Error("Enter a map ID.");
  const source = sources[tab];
  const response = await fetchCatalog(tab, source.origin + source.file(id), `__wmdb/map/${id}`);
  const content = await response.blob();
  if (content.size > MAP_LIMIT) throw new Error("The downloaded map exceeds 32 MB.");
  const prefix = new Uint8Array(await content.slice(0, 68).arrayBuffer());
  let suffix;
  if (prefix[0] === 137 && prefix[1] === 80 && prefix[2] === 78 && prefix[3] === 71) suffix = ".png";
  if (prefix[40] === 76 && prefix[41] === 84 && prefix[42] === 82 && prefix[43] === 73) suffix = ".bit";
  if (content.size === 40 && !content.type.includes("text")) suffix = ".lev";
  if (!suffix) throw new Error("The site returned a page instead of a map download.");
  return new File([content], (label || `${tab.toUpperCase()} ${id}`) + suffix);
}
