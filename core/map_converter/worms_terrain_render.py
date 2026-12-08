"""Read classic Level.dir/IMG resources and render the terrain or sprites."""
from functools import lru_cache
import re
import struct
import zlib

import numpy as np


TRANSPARENT = b'\x00' * 4


def read_dir(data):
    """Read the layout of the tested Tools, Urban, and Farm Level.dir files."""
    if len(data) < 12:
        raise ValueError('truncated DIR')
    magic, size, offset = struct.unpack_from('<4sII', data)
    if magic != b'DIR\x1a' or size != len(data) or not 12 <= offset <= size - 0x1010:
        raise ValueError('unsupported DIR layout')
    entries = {}
    pos = offset + 0x1008
    while pos < size:
        if pos + 9 > size:
            raise ValueError('truncated DIR entry')
        start, length = struct.unpack_from('<II', data, pos)
        end = data.find(b'\0', pos + 8, min(pos + 72, size))
        if end == -1 or not 12 <= start <= offset or not 0 < length <= offset-start:
            raise ValueError('invalid DIR entry')
        name = data[pos+8:end].decode('ascii').lower()
        if not re.fullmatch(r'[a-z0-9_.-]+', name) or name in entries:
            raise ValueError('invalid or duplicate DIR entry name')
        entries[name] = memoryview(data)[start:start+length]
        pos = ((end+4)&~3)+4
    return entries


def read_img(data):
    if 16 <= len(data) <= 256 * 1024:
        palette_size, = struct.unpack_from('<H', data, 10)
        offset = 12 + palette_size * 3
        if offset + 4 <= len(data):
            width, height = struct.unpack_from('<HH', data, offset)
            if 0 < width * height <= 256 * 256:
                return cached_img(bytes(data))
    return decode_img(data)


@lru_cache(maxsize=64)
def cached_img(data):
    return decode_img(data)


def decode_img(data):
    if len(data) < 16:
        raise ValueError('truncated IMG')
    magic,size,bpp,flags,n = struct.unpack_from('<4sIBBH',data)
    if magic != b'IMG\x1a' or size != len(data) or bpp != 8 or flags not in (0x80,0xc0) or not 1<=n<=255:
        raise ValueError('unsupported IMG layout')
    pos=12+n*3
    if len(data)<pos+4:
        raise ValueError('truncated IMG palette')
    pal=[TRANSPARENT]+[bytes(data[i:i+3])+b'\xff' for i in range(12,pos,3)]
    w,h=struct.unpack_from('<HH',data,pos)
    if not w or not h or w*h>4_000_000:
        raise ValueError('unsupported IMG dimensions')
    s=data[pos+4:]
    if flags&0x40:
        pixels=bytearray()
        p=0
        while p<len(s):
            op=s[p]; p+=1
            if op<128:
                pixels.append(op)
                if len(pixels)>w*h+3:
                    raise ValueError('IMG output overflow')
                continue
            if p==len(s):
                raise ValueError('truncated IMG command')
            dist=((op<<8)|s[p])&2047; p+=1
            length=(op>>3)&15
            if length:
                dist+=1; length+=2
            elif dist:
                if p==len(s):
                    raise ValueError('truncated IMG extended run')
                length=s[p]+18; p+=1
            else:
                break
            if not 1<=dist<=len(pixels) or len(pixels)+length>w*h+3:
                raise ValueError('invalid IMG back-reference')
            for _ in range(length):
                pixels.append(pixels[-dist])
    else:
        pixels=bytes(s)
    if not w*h<=len(pixels)<=w*h+3:
        raise ValueError('invalid IMG output')
    # Some terrain tools put up to three alignment bytes before the image's
    # indices. The native loader starts the image after that prefix.
    indices = np.frombuffer(pixels, np.uint8)[-w*h:]
    if indices.max() >= len(pal):
        raise ValueError('invalid IMG palette index')
    colors = np.frombuffer(b''.join(pal), np.uint8).reshape(-1, 4)
    return w, h, colors[indices].tobytes()


def profile(grass, width, reverse=False):
    """Build a 64-column profile from either strip of grass.img."""
    atlas = np.frombuffer(grass, np.uint8).reshape(-1, width, 4)
    strip = atlas[::-1, 64:128] if reverse else atlas[:, :64]
    solid = strip[:, :, 3] != 0
    first = np.flatnonzero(solid.any(axis=1))
    start = int(first[0]) if first.size else len(strip)
    stop = np.where(solid, np.arange(len(strip))[:, None], -1).max(axis=0)
    return strip, start, stop


def terrain_base(w, h, rows, ground, edge, *, closed_ceiling=False, legacy_thinning=False):
    return _terrain_base(w, h, b''.join(rows), ground, edge, closed_ceiling, legacy_thinning)


@lru_cache(maxsize=2)
def _terrain_base(w, h, packed, ground, edge, closed_ceiling, legacy_thinning):
    gw, gh, tex = ground
    ew, eh, grass = edge
    if (gw, gh) != (256, 256) or ew < 129 or eh < 16:
        raise ValueError('incompatible text.img or grass.img dimensions')
    top_strip, top_start, top_stop = profile(grass, ew)
    bottom_strip, bottom_start, bottom_stop = profile(grass, ew, reverse=True)
    solid = np.unpackbits(np.frombuffer(packed, np.uint8).reshape(h, -1), axis=1, count=w).view(np.bool_)

    # Treat a pixel as one word so texture sampling copies all four bytes together.
    texture = np.frombuffer(tex, np.uint32).reshape(gh, gw)
    rgba = texture[(np.arange(h) & 255)[:, None], np.arange(w) & 255]
    rgba[~solid] = 0

    # The transitions in each column are paired start/end rows of solid runs.
    transitions = np.empty((h + 1, w), dtype=bool, order='F')
    transitions[0] = solid[0]
    np.not_equal(solid[:-1], solid[1:], out=transitions[1:h])
    transitions[h] = solid[-1]
    columns, rows = transitions.T.nonzero()
    x, start, end = columns[::2], rows[::2], rows[1::2]
    length = end - start
    ceiling = (start == 0) & bool(closed_ceiling)
    strip_x = x & 63

    # The upper edge wins ties. A closed ceiling counts as one row closer.
    top_depth = np.minimum((length + 1) // 2, top_stop[strip_x] - top_start + legacy_thinning)
    bottom_depth = np.minimum((length - ceiling) // 2, bottom_stop[strip_x] - bottom_start + legacy_thinning)
    top_depth[ceiling] = 0
    bottom_depth[end == h] = 0
    _paint_fringe(rgba, top_strip, top_start, x, start, top_depth, 1)
    _paint_fringe(rgba, bottom_strip, bottom_start, x, end - 1, bottom_depth, -1)
    return rgba.tobytes()


def _paint_fringe(rgba, strip, strip_start, x, origin, depth, row_step):
    active = depth > 0
    x, origin, depth = x[active], origin[active], depth[active]
    strip_x = x & 63
    colors = strip.view(np.uint32)[..., 0]
    for offset in range(depth.max(initial=0)):
        paint = depth > offset
        rows = origin[paint] + offset * row_step
        rgba[rows, x[paint]] = colors[strip_start + offset, strip_x[paint]]


def overlay(w, h, base, entries, placements):
    if not isinstance(placements, list) or len(placements) > 256:
        raise ValueError('invalid placement list')
    if not placements:
        return base
    original = np.frombuffer(base, np.uint8).reshape(h, w, 4)
    result = original.copy()
    for placement in placements:
        name = placement['asset'].lower()
        x0, y0, flip = placement['x'], placement['y'], placement['flip_horizontal']
        if type(x0) is not int or type(y0) is not int or type(flip) is not bool:
            raise ValueError('invalid placement coordinates')
        sw, sh, sprite = read_img(entries[name])
        left, right = max(0, x0), min(w, x0 + sw)
        top, bottom = max(0, y0), min(h, y0 + sh)
        if left >= right or top >= bottom:
            continue
        pixels = np.frombuffer(sprite, np.uint8).reshape(sh, sw, 4)
        if flip:
            pixels = pixels[:, ::-1]
        source = pixels[top-y0:bottom-y0, left-x0:right-x0]
        paint = source[:, :, 3] != 0
        if not placement.get('overwrite', False):
            paint &= original[top:bottom, left:right, 3] == 0
        result[top:bottom, left:right][paint] = source[paint]
    return result.tobytes()


def png(w, h, rgba, *, compression=6):
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
    raw=b''.join(b'\0'+rgba[p:p+4*w] for p in range(0,len(rgba),4*w))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+
            chunk(b'IDAT',zlib.compress(raw,compression))+chunk(b'IEND',b''))


def read_bounded(path, cap):
    with path.open('rb') as f:
        data=f.read(cap+1)
    if len(data)>cap:
        raise ValueError(f'file too large: {path.name}')
    return data
