// Keep the fixed-point geometry in sync with core/map_converter/land_shape.py.
export const classicWidth = 1920;
export const classicHeight = 696;
const unit = 65536;
const anchors = [
  [
    [[120, 695], [240, 261], [1680, 261], [1800, 695]],
    [[120, 695], [240, 261], [600, 261], [720, 696], [1200, 696], [1320, 261], [1680, 261], [1800, 695]],
    [[120, 695], [240, 522], [1680, 522], [1800, 695]],
    [[120, 695], [240, 174], [960, 739], [1680, 174], [1800, 695]],
  ],
  [
    [[120, 43], [1800, 43], [1800, 565], [120, 565]],
    [[-120, 43], [2040, 43], [2040, 261], [-120, 261], [-120, 478], [2040, 478], [2040, 652], [-120, 652]],
    [[120, 43], [1800, 43], [1440, 696], [360, 696]],
    [[-120, 43], [2040, 43], [2040, 652], [-120, 652]],
  ],
];

export function nextSeed(seed) {
  return (Math.imul(seed, 1664525) + 1013904223) >>> 0;
}

const whole = value => Math.floor(value / unit);

function vectorLength(dx, dy) {
  // The squares of long 16.16 vectors can exceed Number's integer precision.
  const square = BigInt(dx) ** 2n + BigInt(dy) ** 2n;
  if (!square) return 0;
  const exponent = square.toString(2).length - 15;
  const mantissa = Number(square >> BigInt(exponent));
  const root = Math.floor(Math.sqrt(mantissa << (exponent & 1)));
  return Math.floor(root * 2 ** (exponent >> 1));
}

function inside(x, y) {
  return x >= 16 * unit && x < (classicWidth - 16) * unit && y >= 16 * unit && y < (classicHeight - 16) * unit;
}

class Controls {
  constructor(seed) {
    const first = nextSeed(seed);
    this.seed = nextSeed(first);
    const signed = seed | 0;
    const quotient = Math.trunc(signed / 101);
    this.gainNear = 32768 + Math.trunc((signed % 101) * unit / 50);
    this.gainFar = 32768 + Math.trunc((quotient % 101) * unit / 50);
    this.scaleX = unit + (first & 65535);
    this.scaleY = unit + ((this.seed >>> 1) & 32767);
    this.stroke = new Uint8Array(classicWidth * classicHeight);
    this.points = [];
  }

  segment(from, to, paint) {
    let [x0, y0] = [from[0] >> 8, from[1] >> 8];
    let [x1, y1] = [to[0] >> 8, to[1] >> 8];
    const steep = Math.abs(y1 - y0) > Math.abs(x1 - x0);
    if (steep) [x0, y0, x1, y1] = [y0, x0, y1, x1];
    const a = (x0 + 127) >> 8;
    const b = (x1 + 127) >> 8;
    if (a === b) return false;
    const slope = Math.trunc((y1 - y0) * 256 / (x1 - x0));
    let y = y0 * 256 + (a * 256 - x0 + 128) * slope;
    const end = y1 * 256 + (b * 256 - x1 + 128) * slope;
    const dy = Math.trunc((end - y) / Math.abs(b - a));
    y += unit / 2;
    const major = steep ? classicHeight : classicWidth;
    const minor = steep ? classicWidth : classicHeight;
    const stride = steep ? 1 : classicWidth;
    const step = steep ? classicWidth : 1;
    const direction = b > a ? 1 : -1;
    const stroke = this.stroke;
    if (paint === undefined) {
      for (let x = a; x !== b; x += direction) {
        const row = whole(y);
        y += dy;
        const nextRow = whole(y);
        if (x >= 0 && x < major && (
          (row >= 0 && row < minor && stroke[row * stride + x * step]) ||
          (nextRow !== row && nextRow >= 0 && nextRow < minor && stroke[nextRow * stride + x * step])
        )) return true;
      }
    } else {
      for (let x = a; x !== b; x += direction) {
        const row = whole(y);
        if (x >= 0 && x < major && row >= 0 && row < minor) stroke[row * stride + x * step] = paint;
        y += dy;
      }
    }
    return false;
  }

  split(from, to, seed) {
    while (true) {
      const dx = to[0] - from[0];
      const dy = to[1] - from[1];
      const length = vectorLength(dx, dy);
      if (length < 64 * unit) {
        this.points.push(from);
        return;
      }
      this.segment(from, to, 0);
      const x = Math.trunc((from[0] + to[0]) / 2);
      const y = Math.trunc((from[1] + to[1]) / 2);
      let midpoint = [x, y];
      if (inside(x, y)) {
        const weight = Math.min(Math.floor(length / classicWidth), unit);
        const gain = this.gainNear + whole((this.gainFar - this.gainNear) * weight);
        const amplitude = whole(whole(gain * length) * ((seed & 65535) - 32768));
        const ux = Math.trunc(dx * unit / length);
        const uy = Math.trunc(dy * unit / length);
        const candidate = [x - whole(whole(uy * amplitude) * this.scaleX), y + whole(whole(ux * amplitude) * this.scaleY)];
        if (inside(...candidate) && !this.segment(from, candidate) && !this.segment(candidate, to)) midpoint = candidate;
      }
      this.segment(from, midpoint, 1);
      this.segment(midpoint, to, 1);
      this.split(from, midpoint, nextSeed(seed));
      from = midpoint;
      seed = (Math.imul(seed, 1164525) - 1281063073) >>> 0;
    }
  }
}

function controlPoints(seed, cavern, style) {
  const corners = anchors[cavern][style].map(([x, y]) => [x * unit, y * unit]);
  const controls = new Controls(seed);
  const pairs = corners.slice(cavern ? 0 : 1).map((to, i) => [corners.at(i - cavern), to]);
  if (!cavern) controls.points.push(corners[0], corners[0], corners[0]);
  for (const [from, to] of pairs) controls.segment(from, to, 1);
  for (const [from, to] of pairs) {
    controls.seed = nextSeed(controls.seed);
    controls.split(from, to, controls.seed);
  }
  const last = corners.at(-1);
  controls.points.push(...(cavern ? controls.points.slice(0, 3) : [last, last, last]));
  return controls.points;
}

const splineWeights = [0, 0x3333, 0x6666, 0x9999, 0xcccc, 0xffff].map(t => {
  const squared = whole(t * t);
  const cubed = whole(squared * t);
  return [unit + 3 * (squared - t) - cubed, 4 * unit + 3 * (cubed - 2 * squared),
    unit + 3 * (squared - cubed + t), cubed];
});

export function landMask({ land_seed, cavern_flag, style }, width = classicWidth, height = classicHeight) {
  const points = controlPoints(land_seed, cavern_flag, style);
  const vertices = [];
  for (let i = 0; i + 3 < points.length; i++) {
    for (const weights of splineWeights) {
      const vertex = [0, 0];
      for (const [j, weight] of weights.entries()) {
        vertex[0] += whole(weight * points[i + j][0]);
        vertex[1] += whole(weight * points[i + j][1]);
      }
      vertices.push(vertex.map(value => Math.trunc(value / 6) >> 8));
    }
  }

  const crossings = Array.from({ length: width }, () => new Set());
  for (let i = 1; i < vertices.length; i++) {
    let [x0, y0] = vertices[i - 1];
    let [x1, y1] = vertices[i];
    if (x0 > x1) [x0, y0, x1, y1] = [x1, y1, x0, y0];
    const a = (x0 + 127) >> 8;
    const b = (x1 + 127) >> 8;
    if (a >= b) continue;
    const slope = Math.trunc((y1 - y0) * 256 / (x1 - x0));
    const start = y0 * 256 + (a * 256 - x0 + 128) * slope + unit / 2;
    const finish = y1 * 256 + (b * 256 - x1 + 128) * slope;
    const step = Math.trunc((finish - start) / (b - a));
    // Sample exactly the original columns Terrain.paint would pick from a full mask.
    const first = Math.max(0, Math.ceil(a * width / classicWidth));
    const end = Math.min(width, Math.ceil(b * width / classicWidth));
    for (let col = first; col < end; col++) {
      const x = Math.floor(col * classicWidth / width);
      const y = Math.max(0, whole(start + (x - a) * step));
      if (y < classicHeight && !crossings[col].delete(y)) crossings[col].add(y);
    }
  }

  const stride = Math.ceil(width / 8);
  const mask = new Uint8Array(stride * height);
  if (cavern_flag) {
    mask.fill(255);
    if (width % 8) {
      for (let i = stride - 1; i < mask.length; i += stride) mask[i] = 255 << (8 - width % 8);
    }
  }
  for (const [col, events] of crossings.entries()) {
    const rows = [...events].sort((a, b) => a - b);
    const byte = col >> 3;
    const bit = 128 >> (col & 7);
    for (let i = 0; i < rows.length; i += 2) {
      const first = Math.ceil(rows[i] * height / classicHeight);
      const end = Math.ceil((rows[i + 1] ?? classicHeight) * height / classicHeight);
      for (let offset = first * stride + byte; offset < end * stride + byte; offset += stride) mask[offset] ^= bit;
    }
  }
  return mask;
}
