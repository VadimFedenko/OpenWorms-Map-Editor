import { listPage, openEntry, pngURL, remoteFile, remotePage, sources } from "./io.js";
import { Terrain } from "./terrain.js";

const PAGE_SIZE = 8;
const labels = {
  templates: ["Island 1", "Island 2", "Island 3", "Island 4", "Cavern 1", "Cavern 2", "Cavern 3", "Cavern 4"],
  saved: "SavedLevels", games: "Games", imports: "Import", wmdb: "WMDB", tus: "TUS",
};

const $ = id => document.getElementById(id);

function button(text, title = text) {
  const item = document.createElement("button");
  item.type = "button";
  item.textContent = text;
  item.title = title;
  return item;
}

function useIcon(name) {
  const namespace = "http://www.w3.org/2000/svg";
  const icon = document.createElementNS(namespace, "svg");
  const use = document.createElementNS(namespace, "use");
  use.setAttribute("href", `#i-${name}`);
  icon.append(use);
  return icon;
}

export class Library {
  constructor({ load, loadEntry, regenerate, apply, status }) {
    Object.assign(this, { load, loadEntry, regenerate, apply, status });
    this.tab = "templates";
    this.templates = [];
    this.selectedTemplate = 0;
    this.selected = null;
    this.paths = {};
    this.cursors = {};
    this.thumbnails = new Map();
    this.remoteCache = new Map();
    this.revision = 0;
    $("library-prev").onclick = () => this.shift(-1);
    $("library-next").onclick = () => this.shift(1);
    $("library-up").onclick = () => this.navigate(this.tab);
    for (const tab of document.querySelectorAll("[data-tab]")) {
      tab.onclick = () => this.select(tab.dataset.tab);
    }
  }

  folder(tab = this.tab) {
    return this.paths[tab]?.at(-1) || null;
  }

  folderPath(tab) {
    return [labels[tab], ...(this.paths[tab] ?? []).slice(1).map(entry => entry.name)].join(" / ");
  }

  navigate(tab, directory) {
    const path = this.paths[tab];
    if (!path?.length) return;
    if (directory) path.push(directory);
    else if (path.length > 1) path.pop();
    if (this.cursors[tab]) this.cursors[tab].local = 0;
    if (this.tab === tab) this.render();
  }

  attach(installation) {
    this.paths = {};
    for (const name of ["saved", "games", "imports"]) {
      this.paths[name] = installation?.[name] ? [installation[name]] : [];
      const tab = document.querySelector(`[data-tab="${name}"]`);
      if (tab) tab.disabled = !installation?.[name];
    }
    this.cursors = {};
    this.thumbnails.clear();
    this.selected = null;
    if (!sources[this.tab] && this.tab !== "templates" && !this.folder()) this.tab = "templates";
    return this.render();
  }

  select(tab) {
    if (tab !== "templates" && !sources[tab] && !this.folder(tab)) return;
    this.tab = tab;
    return this.render();
  }

  setTemplates(templates, selected = this.selectedTemplate) {
    this.templates = templates;
    this.selectedTemplate = selected;
    if (this.tab === "templates") this.render();
  }

  setSelection(entry) {
    this.selected = entry;
  }

  get cursor() {
    return this.cursors[this.tab] ??= { local: 0, remote: 1 };
  }

  shift(direction) {
    const cursor = this.cursor;
    if (sources[this.tab] && cursor.local + direction < 0 && cursor.remote > 1) {
      cursor.remote--;
      cursor.local = -1;
    } else if (sources[this.tab] && cursor.local + direction >= this.pageCount) {
      cursor.remote++;
      cursor.local = 0;
    } else {
      cursor.local = Math.max(0, cursor.local + direction);
    }
    this.render(direction);
  }

  renderTemplates(panel) {
    for (const [index, template] of this.templates.entries()) {
      const card = this.card(labels.templates[index], "mountain",
        `${labels.templates[index]} · Load with left-click, regenerate with right-click`, false);
      card.classList.add("template-card");
      card.classList.toggle("selected", index === this.selectedTemplate);
      if (template) {
        const thumb = document.createElement("canvas");
        thumb.className = "thumb";
        thumb.width = 152;
        thumb.height = 55;
        new Terrain(template.width, template.height, template.mask).paint(thumb);
        card.firstChild.replaceWith(thumb);
        card.onclick = () => this.apply(index);
        card.oncontextmenu = event => {
          event.preventDefault();
          this.regenerate(index, event.shiftKey);
        };
      }
      panel.append(card);
    }
    if (!this.templates.length) this.empty(panel, "Generating eight templates…");
  }

  card(label, icon, title = label, caption = true) {
    const item = button("", title);
    item.className = "card";
    item.setAttribute("aria-label", label);
    item.append(useIcon(icon));
    if (caption) {
      const text = document.createElement("small");
      text.textContent = label;
      item.append(text);
    }
    return item;
  }

  empty(panel, message) {
    const line = document.createElement("p");
    line.className = "library-empty";
    line.textContent = message;
    panel.append(line);
  }

  async localRows(tab, panel, revision) {
    const folder = this.folder(tab);
    const path = this.paths[tab];
    panel.setAttribute("aria-label", this.folderPath(tab));
    const { entries, page, pages } = await listPage(folder, tab, this.cursor.local, PAGE_SIZE);
    if (revision !== this.revision) return;
    this.cursor.local = page;
    this.pageCount = pages;
    if (!entries.length) this.empty(panel, "This folder has no supported maps.");
    const thumbnails = [];
    for (const entry of entries) {
      const folderEntry = entry.kind === "directory";
      const card = this.card(entry.name, folderEntry ? "folder" : "mountain");
      if (folderEntry) card.onclick = () => this.navigate(tab, entry);
      else {
        card.classList.toggle("selected", this.selected?.entry.name === entry.name && this.selected?.folder === folder);
        card.onclick = async () => {
          const selection = tab === "saved" ? { entry, folder } : null;
          try {
            if (await this.loadEntry(folder, entry, selection)) this.render();
          } catch (error) {
            this.status(error.message, true);
          }
        };
        thumbnails.push({ entry, card, key: `${tab}:${path.map(item => item.name).join("/")}/${entry.name}` });
      }
      panel.append(card);
    }
    this.queueThumbnails(folder, thumbnails, revision);
  }

  async queueThumbnails(folder, items, revision) {
    this.thumbnailJob = { folder, items, revision };
    if (this.thumbnailBusy) return;
    this.thumbnailBusy = true;
    try {
      while (this.thumbnailJob) {
        const job = this.thumbnailJob;
        this.thumbnailJob = null;
        for (const { entry, card, key } of job.items) {
          if (job.revision !== this.revision) break;
          try {
            let raw = this.thumbnails.get(key);
            if (!raw) {
              raw = await openEntry(job.folder, entry, true);
              if (job.revision !== this.revision) break;
              if (this.thumbnails.size >= 96) this.thumbnails.delete(this.thumbnails.keys().next().value);
              this.thumbnails.set(key, raw);
            }
            const url = pngURL(raw);
            const image = new Image();
            image.className = "thumb";
            image.alt = "";
            image.onload = image.onerror = () => URL.revokeObjectURL(url);
            image.src = url;
            card.firstChild.replaceWith(image);
          } catch {
            card.title = `${entry.name} · Preview unavailable`;
          }
        }
      }
    } finally {
      this.thumbnailBusy = false;
    }
  }

  pageItems(items) {
    this.pageCount = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
    const cursor = this.cursor;
    if (cursor.local < 0) cursor.local = this.pageCount - 1;
    cursor.local = Math.min(cursor.local, this.pageCount - 1);
    const start = cursor.local * PAGE_SIZE;
    return items.slice(start, start + PAGE_SIZE);
  }

  async remoteRows(tab, panel, actions, revision) {
    const page = this.cursor.remote;
    const source = sources[tab];
    panel.setAttribute("aria-label", `${labels[tab]} · Page ${page}`);
    const link = document.createElement("a");
    link.href = source.catalog;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Open catalog";
    const input = document.createElement("input");
    input.type = "search";
    input.placeholder = "Map ID";
    input.inputMode = "numeric";
    input.setAttribute("aria-label", `${labels[tab]} map ID`);
    const fetch = button("Import ID");
    fetch.className = "quiet";
    fetch.onclick = () => this.loadRemote(tab, input.value.trim());
    input.onkeydown = event => {
      if (event.key === "Enter") fetch.click();
    };
    actions.append(input, fetch, link);
    try {
      const key = `${tab}:${page}`;
      const entries = this.remoteCache.get(key) || await remotePage(tab, page);
      if (this.remoteCache.size >= 24) this.remoteCache.delete(this.remoteCache.keys().next().value);
      this.remoteCache.set(key, entries);
      if (revision !== this.revision) return;
      const items = this.pageItems(entries);
      this.remoteHasMore = items.length > 0;
      if (!items.length) this.empty(panel, "No maps on this page.");
      for (const item of items) {
        const card = this.card(item.name, "mountain");
        if (item.image) {
          const image = new Image();
          image.className = "thumb";
          image.alt = "";
          image.src = item.image;
          image.onerror = () => image.replaceWith(useIcon("mountain"));
          card.firstChild.replaceWith(image);
        }
        card.onclick = () => this.loadRemote(tab, item.id, item.name);
        panel.append(card);
      }
    } catch (error) {
      if (revision !== this.revision) return;
      this.remoteHasMore = false;
      const note = tab === "wmdb"
        ? "WMDB could not be reached in this browser session. Open its catalog to download and import a map."
        : "TUS could not be reached. Open its catalog to verify your browser or download a map.";
      this.empty(panel, note);
    }
  }

  async loadRemote(tab, id, label) {
    if (!/^[1-9][0-9]{0,7}$/.test(id)) return this.status("Enter a numeric map ID.", true);
    this.status(`Downloading ${label || `${labels[tab]} ${id}`}…`);
    try {
      await this.load(await remoteFile(tab, id, label));
    } catch (error) {
      this.status(`${error.message} `, true);
      const fallback = document.createElement("a");
      fallback.className = "remote-link";
      fallback.href = sources[tab].origin + sources[tab].item(id);
      fallback.target = "_blank";
      fallback.rel = "noopener noreferrer";
      fallback.textContent = `Open ${labels[tab]} map ${id}`;
      $("status").append(fallback);
    }
  }

  swapPage(panel, direction) {
    const previous = $("cards");
    const viewport = previous.parentElement;
    viewport.querySelector(".cards-outgoing")?.remove();
    if (!direction || matchMedia("(prefers-reduced-motion: reduce)").matches || !previous.childElementCount) {
      previous.replaceWith(panel);
      return;
    }
    previous.getAnimations().forEach(animation => animation.cancel());
    previous.removeAttribute("id");
    previous.inert = true;
    previous.classList.add("cards-outgoing");
    viewport.append(panel);
    const timing = { duration: 180, easing: "cubic-bezier(.2,.7,.25,1)" };
    previous.animate([{ transform: "translateX(0)" }, { transform: `translateX(${-100 * direction}%)` }], timing)
      .finished.then(() => previous.remove(), () => previous.remove());
    panel.animate([{ transform: `translateX(${100 * direction}%)` }, { transform: "translateX(0)" }], timing);
  }

  async render(direction = 0) {
    const revision = ++this.revision;
    const tab = this.tab;
    for (const button of document.querySelectorAll("[data-tab]")) {
      const active = tab === button.dataset.tab;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", active);
    }
    const panel = document.createElement("div");
    panel.className = "cards";
    panel.setAttribute("aria-label", "Available maps");
    const actions = $("catalog-actions");
    actions.replaceChildren();
    actions.hidden = !sources[tab];
    $("generate").hidden = tab !== "templates";
    $("library-leading").hidden = tab === "templates";
    $("library-up").hidden = (this.paths[tab]?.length ?? 0) < 2;
    $("library-next").hidden = tab === "templates";
    $("library-next").disabled = $("library-prev").disabled = true;
    if (!direction) {
      const pending = document.createElement("div");
      pending.id = "cards";
      pending.className = "cards";
      if (sources[tab]) this.empty(pending, "Loading maps…");
      this.swapPage(pending, 0);
    }
    this.remoteHasMore = false;
    try {
      if (tab === "templates") this.renderTemplates(panel);
      else if (sources[tab]) await this.remoteRows(tab, panel, actions, revision);
      else await this.localRows(tab, panel, revision);
    } catch (error) {
      if (revision === this.revision) this.empty(panel, error.message);
    }
    if (revision !== this.revision) return;
    panel.id = "cards";
    this.swapPage(panel, direction);
    if (tab !== "templates") {
      $("library-prev").disabled = this.cursor.local <= 0 && this.cursor.remote <= 1;
      $("library-next").disabled = this.cursor.local + 1 >= this.pageCount && !this.remoteHasMore;
    }
  }
}

export class SavedLevelsMenu {
  constructor(library, connect) {
    this.library = library;
    this.menu = $("saved-menu");
    this.toggleButton = $("name-menu");
    this.entries = $("saved-menu-entries");
    this.listing = null;
    this.toggleButton.onclick = () => {
      if (!this.menu.hidden) return this.close();
      if (!this.library.folder("saved")) return connect();
      this.menu.hidden = false;
      this.toggleButton.setAttribute("aria-expanded", true);
      this.render();
    };
    $("saved-menu-up").onclick = () => this.navigate();
    this.entries.addEventListener("scroll", () => this.loadNearEnd());
    this.entries.addEventListener("pointerdown", event => {
      if (event.button !== 1) return;
      event.preventDefault();
      this.entries.setPointerCapture(event.pointerId);
      this.drag = { id: event.pointerId, y: event.clientY, top: this.entries.scrollTop };
    });
    this.entries.addEventListener("pointermove", event => {
      if (this.drag?.id === event.pointerId) {
        this.entries.scrollTop = this.drag.top + this.drag.y - event.clientY;
      }
    });
    this.entries.addEventListener("lostpointercapture", () => { this.drag = null; });
    document.addEventListener("pointerdown", event => {
      if (!this.menu.hidden && !this.toggleButton.contains(event.target) && !this.menu.contains(event.target)) this.close();
    });
    document.addEventListener("keydown", event => {
      if (!this.menu.hidden && event.key === "Escape") {
        event.preventDefault();
        this.close();
        this.toggleButton.focus();
      }
    });
  }

  close() {
    this.listing = null;
    this.menu.hidden = true;
    this.toggleButton.setAttribute("aria-expanded", false);
  }

  navigate(directory) {
    this.library.navigate("saved", directory);
    this.render();
  }

  message(text) {
    const line = document.createElement("p");
    line.textContent = text;
    this.entries.replaceChildren(line);
  }

  render() {
    const folder = this.library.folder("saved");
    const path = this.library.folderPath("saved");
    $("saved-menu-path").textContent = path;
    $("saved-menu-path").title = path;
    $("saved-menu-up").disabled = folder === this.library.paths.saved[0];
    this.listing = { folder, next: 0, more: true, loading: false };
    this.entries.scrollTop = 0;
    this.message("Loading maps…");
    this.loadNearEnd();
  }

  async loadNearEnd() {
    const listing = this.listing;
    if (!listing?.more || listing.loading) return;
    if (this.entries.scrollHeight - this.entries.scrollTop - this.entries.clientHeight > 120) return;
    listing.loading = true;
    const { folder, next } = listing;
    try {
      const { entries, page, pages } = await listPage(folder, "saved", next, 10);
      if (this.listing !== listing) return;
      listing.next = page + 1;
      listing.more = listing.next < pages;
      if (page < next) return;
      if (!next) this.entries.replaceChildren();
      if (!entries.length && !next) return this.message("This folder has no supported maps.");
      const rows = entries.map(entry => {
        const row = button("", entry.name);
        const directory = entry.kind === "directory";
        const caption = document.createElement("span");
        caption.textContent = entry.name;
        row.append(useIcon(directory ? "folder" : "file"), caption);
        row.onclick = async () => {
          if (directory) return this.navigate(entry);
          this.close();
          if (await this.library.loadEntry(folder, entry, { entry, folder }) && this.library.tab === "saved") {
            this.library.render();
          }
        };
        return row;
      });
      this.entries.append(...rows);
    } catch (error) {
      if (this.listing !== listing) return;
      listing.more = false;
      if (!next) this.message(error.message);
      else {
        const line = document.createElement("p");
        line.textContent = error.message;
        this.entries.append(line);
      }
    } finally {
      listing.loading = false;
    }
    if (this.listing === listing && listing.more) this.loadNearEnd();
  }
}
