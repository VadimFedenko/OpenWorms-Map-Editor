import { decode, encode } from "./io.js";

export const cap = (value, min, max) => Math.min(max, Math.max(min, value));

export class Terrain {
  constructor(width, height, mask) {
    this.width = width;
    this.height = height;
    this.stride = Math.ceil(width / 8);
    this.bits = typeof mask === "string" ? decode(mask) : mask;
  }

  copy() {
    return new Terrain(this.width, this.height, this.bits.slice());
  }

  packed() {
    return encode(this.bits);
  }

  solid(x, y) {
    return Boolean(this.bits[y * this.stride + (x >> 3)] & (128 >> (x & 7)));
  }

  set(x, y, solid) {
    const index = y * this.stride + (x >> 3);
    const bit = 128 >> (x & 7);
    if (solid) this.bits[index] |= bit;
    else this.bits[index] &= ~bit;
  }

  clearPadding() {
    if (this.width % 8) {
      const keep = 255 << (8 - this.width % 8);
      for (let y = 0; y < this.height; y++) this.bits[(y + 1) * this.stride - 1] &= keep;
    }
  }

  invert() {
    for (let index = 0; index < this.bits.length; index++) this.bits[index] ^= 255;
    this.clearPadding();
  }

  bounds(x, y) {
    return x >= 0 && x < this.width && y >= 0 && y < this.height;
  }

  disk(x, y, size, solid, paint) {
    const radius = Math.max(.5, size / 2);
    for (let row = Math.max(0, Math.ceil(y - radius)); row <= Math.min(this.height - 1, y + radius); row++) {
      const reach = Math.sqrt(radius * radius - (row - y) ** 2);
      const end = Math.min(this.width - 1, Math.floor(x + reach));
      const start = Math.max(0, Math.ceil(x - reach));
      if (start > end) continue;
      for (let col = start; col <= end; col++) this.set(col, row, solid);
      paint?.(start, row, end - start + 1);
    }
  }

  line(from, to, size, solid, paint) {
    const distance = Math.hypot(to.x - from.x, to.y - from.y);
    const steps = Math.max(1, Math.ceil(distance / Math.max(1, size / 3)));
    for (let n = 0; n <= steps; n++) {
      const x = Math.round(from.x + (to.x - from.x) * n / steps);
      const y = Math.round(from.y + (to.y - from.y) * n / steps);
      this.disk(x, y, size, solid, paint);
    }
  }

  fill(x, y, solid, paint) {
    if (!this.bounds(x, y) || this.solid(x, y) === solid) return;
    const stack = [y * this.width + x];
    while (stack.length) {
      const at = stack.pop();
      const row = Math.floor(at / this.width);
      let first = at % this.width;
      if (this.solid(first, row) === solid) continue;
      while (first > 0 && this.solid(first - 1, row) !== solid) first--;
      let above = false;
      let below = false;
      let col = first;
      for (; col < this.width && this.solid(col, row) !== solid; col++) {
        this.set(col, row, solid);
        const searchAbove = row > 0 && this.solid(col, row - 1) !== solid;
        const searchBelow = row + 1 < this.height && this.solid(col, row + 1) !== solid;
        if (searchAbove && !above) stack.push((row - 1) * this.width + col);
        if (searchBelow && !below) stack.push((row + 1) * this.width + col);
        above = searchAbove;
        below = searchBelow;
      }
      paint?.(first, row, col - first);
    }
  }

  paint(canvas) {
    const width = canvas.width;
    const height = canvas.height;
    const context = canvas.getContext("2d");
    const image = context.createImageData(width, height);
    const pixels = new Uint32Array(image.data.buffer);
    for (let y = 0; y < height; y++) {
      const sourceY = Math.floor(y * this.height / height);
      const offset = y * width;
      for (let x = 0; x < width; x++) {
        if (this.solid(Math.floor(x * this.width / width), sourceY)) pixels[offset + x] = 0xffffffff;
      }
    }
    context.putImageData(image, 0, 0);
  }

  fit(width, height) {
    if (this.width === width && this.height === height) return this;
    const terrain = new Terrain(width, height, new Uint8Array(Math.ceil(width / 8) * height));
    const scale = Math.min(width / this.width, height / this.height);
    const fittedWidth = Math.max(1, Math.round(this.width * scale));
    const fittedHeight = Math.max(1, Math.round(this.height * scale));
    const left = Math.floor((width - fittedWidth) / 2);
    const top = Math.floor((height - fittedHeight) / 2);
    for (let y = 0; y < fittedHeight; y++) {
      const sourceY = Math.floor((y + .5) * this.height / fittedHeight);
      for (let x = 0; x < fittedWidth; x++) {
        const sourceX = Math.floor((x + .5) * this.width / fittedWidth);
        if (this.solid(sourceX, sourceY)) terrain.set(left + x, top + y, true);
      }
    }
    return terrain;
  }
}

export function randomSeed() {
  return crypto.getRandomValues(new Uint32Array(1))[0];
}

export function nextSeed(seed) {
  return (Math.imul(seed, 1664525) + 1013904223) >>> 0;
}

export function textSeed(text) {
  let seed = 2166136261;
  for (const byte of new TextEncoder().encode(text)) seed = Math.imul(seed ^ byte, 16777619);
  return seed >>> 0;
}

export function complexitySeed(raw, complexity) {
  // The classic generator reads two base-101 digits from a signed land seed.
  const magnitude = raw % (210000 * 10201);
  return ((magnitude - magnitude % 10201) + 102 * complexity) >>> 0;
}
