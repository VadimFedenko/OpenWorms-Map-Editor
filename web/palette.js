import { encode, pngURL } from "./io.js";

const hexColor = color => `#${color.toString(16).padStart(6, "0").toUpperCase()}`;
const pixelBatch = 262144;
const swatchSize = 18;

export class ColorLayer {
  constructor(width, height) {
    this.canvas = document.createElement("canvas");
    this.canvas.width = width;
    this.canvas.height = height;
    this.context = this.canvas.getContext("2d", { willReadFrequently: true });
  }

  static async load(width, height, paper) {
    const url = pngURL(paper);
    try {
      const image = new Image();
      image.src = url;
      await image.decode();
      const layer = new ColorLayer(width, height);
      layer.context.drawImage(image, 0, 0);
      return layer;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  copy() {
    const layer = new ColorLayer(this.canvas.width, this.canvas.height);
    layer.context.drawImage(this.canvas, 0, 0);
    return layer;
  }

  painter(solid, color) {
    if (!solid) return (x, y, length) => this.context.clearRect(x, y, length, 1);
    this.context.fillStyle = hexColor(color);
    return (x, y, length) => this.context.fillRect(x, y, length, 1);
  }

  paintMask(terrain, color) {
    const { width, height } = terrain;
    const step = Math.max(1, Math.floor(pixelBatch / width));
    for (let top = 0; top < height; top += step) {
      const image = this.context.createImageData(width, Math.min(step, height - top));
      for (let y = 0; y < image.height; y++) {
        for (let x = 0; x < width; x++) {
          if (!terrain.solid(x, top + y)) continue;
          const offset = (y * width + x) * 4;
          image.data[offset] = color >> 16;
          image.data[offset + 1] = (color >> 8) & 255;
          image.data[offset + 2] = color & 255;
          image.data[offset + 3] = 255;
        }
      }
      this.context.putImageData(image, 0, top);
    }
  }

  async packed() {
    const blob = await new Promise(resolve => this.canvas.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("The edited PNG could not be encoded.");
    return encode(new Uint8Array(await blob.arrayBuffer()));
  }
}

export function sourceColors(layer) {
  return { layer, values: new Uint32Array(256), count: 0, row: 0, selected: null };
}

export class PalettePicker {
  constructor(scroll, space, swatches, onPick) {
    this.scroll = scroll;
    this.space = space;
    this.swatches = swatches;
    this.onPick = onPick;
    this.source = null;
    this.version = 0;
    scroll.addEventListener("scroll", () => this.render());
    new ResizeObserver(() => this.render()).observe(scroll);
  }

  show(source) {
    if (source === this.source) return;
    this.source = source;
    this.version++;
    this.scroll.scrollTop = 0;
    this.render();
    if (source?.layer) this.scan(source, this.version);
  }

  async scan(source, version) {
    const { layer } = source;
    const { width, height } = layer.canvas;
    const step = Math.max(1, Math.floor(pixelBatch / width));
    source.seen ??= new Uint8Array(1 << 21);
    while (source.row < height) {
      const count = Math.min(step, height - source.row);
      const pixels = layer.context.getImageData(0, source.row, width, count).data;
      for (let index = 0; index < pixels.length; index += 4) {
        if (!pixels[index + 3]) continue;
        const color = (pixels[index] << 16) | (pixels[index + 1] << 8) | pixels[index + 2];
        const bit = 1 << (color & 7);
        const byte = color >> 3;
        if (source.seen[byte] & bit) continue;
        source.seen[byte] |= bit;
        if (source.count === source.values.length) {
          const larger = new Uint32Array(source.count * 2);
          larger.set(source.values);
          source.values = larger;
        }
        source.values[source.count++] = color;
        source.selected ??= color;
      }
      source.row += count;
      this.render();
      if (source.row < height) {
        await new Promise(resolve => requestAnimationFrame(resolve));
        if (this.version !== version) return;
      }
    }
    source.layer = source.seen = null;
    if (!source.count) {
      source.values[source.count++] = 0xffffff;
      source.selected = 0xffffff;
      this.render();
    }
  }

  render() {
    const source = this.source;
    if (!source || !this.scroll.clientWidth) return;
    const columns = Math.max(1, Math.floor(this.scroll.clientWidth / swatchSize));
    const rows = Math.ceil(source.count / columns);
    const naturalHeight = rows * swatchSize + 2;
    const viewportRows = Math.ceil(this.scroll.clientHeight / swatchSize);
    // Keep the scroll range within browser layout limits even for truecolor art.
    const height = Math.min(naturalHeight, 8_000_000);
    const compressed = height < naturalHeight;
    const top = this.scroll.scrollTop;
    const first = compressed ? Math.floor(top * (rows - viewportRows) / (height - this.scroll.clientHeight))
      : Math.floor(top / swatchSize);
    const start = first * columns;
    const end = Math.min(source.count, start + (viewportRows + 1) * columns);
    this.space.style.height = `${height}px`;
    this.swatches.style.top = `${compressed ? top : first * swatchSize}px`;
    this.swatches.style.gridTemplateColumns = `repeat(${columns}, minmax(0, 1fr))`;
    const buttons = [];
    for (let index = start; index < end; index++) {
      const color = source.values[index];
      const hex = hexColor(color);
      const button = document.createElement("button");
      button.type = "button";
      button.title = hex;
      button.setAttribute("aria-label", `Use color ${hex}`);
      button.setAttribute("aria-pressed", color === source.selected);
      button.className = "palette-color";
      button.style.backgroundColor = hex;
      button.onclick = () => {
        source.selected = color;
        for (const swatch of this.swatches.children) {
          swatch.setAttribute("aria-pressed", swatch === button);
        }
        this.onPick();
      };
      buttons.push(button);
    }
    this.swatches.replaceChildren(...buttons);
  }
}
