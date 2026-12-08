"""Decode the classic Worms Armageddon LTRI bitmap and its map settings."""

from bisect import bisect_right
import struct

META = struct.Struct('<8IHhI')
NAMES = ('land_seed', 'object_seed', 'cavern_flag', 'style',
         'no_indestructible_borders', 'object_percentage', 'bridge_percentage',
         'water_level', 'soil_texture_index', 'terrain_version', 'water_color')
CMP_HEADER = bytes.fromhex('4c5452490100000001008007b80200000000020000000000ffffff00')


class Model:
    def __init__(self, size):
        self.symbol = [None, *range(size)]
        self.freq = [0] + [1]*size
        self.tail = list(range(size, -1, -1))

    def bump(self, rank):
        if self.tail[0] >= 32767:
            for i in range(len(self.freq)-1, 0, -1):
                self.freq[i] = (self.freq[i]+1)//2
                self.tail[i-1] = self.tail[i] + self.freq[i]
        i = rank
        while self.freq[i-1] == self.freq[i]:
            i -= 1
        self.symbol[i], self.symbol[rank] = self.symbol[rank], self.symbol[i]
        self.freq[i] += 1
        for k in range(i):
            self.tail[k] += 1
        return i


class Arithmetic:
    def __init__(self, data):
        self.data = data
        self.bitpos = 0
        self.low, self.high, self.code = 0, 0x20000, 0
        for _ in range(17):
            self.code = self.code*2+self.bit()

    def bit(self):
        p = self.bitpos
        if p >= len(self.data)*8:
            raise ValueError('truncated LTRI stream')
        self.bitpos = p+1
        return (self.data[p//8] >> (7-p%8)) & 1

    def symbol(self, model):
        tail = model.tail
        low, high, code = self.low, self.high, self.code
        span = high-low
        if not low <= code < high:
            raise ValueError('invalid arithmetic state')
        target = ((code-low+1)*tail[0]-1)//span
        lo, hi = 1, len(tail)-1
        while lo < hi:
            mid = (lo+hi)//2
            if tail[mid] > target:
                lo = mid+1
            else:
                hi = mid
        high = low+span*tail[lo-1]//tail[0]
        low += span*tail[lo]//tail[0]
        while True:
            if low >= 0x10000:
                offset = 0x10000
            elif low >= 0x8000 and high <= 0x18000:
                offset = 0x8000
            elif high <= 0x10000:
                offset = 0
            else:
                break
            low, high, code = 2*(low-offset), 2*(high-offset), 2*(code-offset)+self.bit()
        self.low, self.high, self.code = low, high, code
        sym = model.symbol[lo]
        model.bump(lo)
        return sym

    def length(self, model, width):
        n = 0
        while True:
            sym = self.symbol(model)
            if sym < 64:
                return n+sym
            n += (sym-63)*64
            if n > width + 64:
                raise ValueError('run length out of range')


def decode_bit(data):
    """Return (metadata, width, height, rows); rows are MSB-first packed bits."""
    header = data[40:68]
    if (len(data) < 71 or header[:4] != CMP_HEADER[:4] or
            header[4:8] not in (b'\x01\0\0\0', b'\x41\0\0\0') or
            header[8:14] != CMP_HEADER[8:14] or header[18:] != CMP_HEADER[18:]):
        raise ValueError('unsupported .BIT layout (expected classic 1920x696 LTRI)')
    meta = dict(zip(NAMES, META.unpack_from(data)))
    width, height = struct.unpack_from('<HH', data, 50)
    coder = Arithmetic(data[68:])
    modes = [Model(9) for _ in range(81)]
    runs = [Model(104), Model(104)]
    last = older = 4
    infinity = 30000
    prev = [infinity]*3
    rows = []
    for y in range(height):
        x, color = -1, 0
        spans = []
        def paint(start, end):
            start, end = max(0,start), min(width,end)
            if end < start:
                raise ValueError(f'negative terrain span on row {y}')
            if start == end:
                return
            if spans and start < spans[-1]:
                raise ValueError(f'overlapping terrain spans on row {y}')
            if spans and start == spans[-1]:
                spans[-1] = end
            else:
                spans.extend((start,end))
        for _ in range(2*width+2):
            mode = coder.symbol(modes[older*9+last])
            older,last = last,mode
            if mode == 0:
                x = max(x,0)
                for c in (color, color^1):
                    end = min(width,x+coder.length(runs[c],width))
                    if c:
                        paint(x,end)
                    x = end
            else:
                # The reference transitions are indexed from 0, with virtual
                # all-empty rows handled by width-clamping the sentinels.
                b = bisect_right(prev,x)
                if (b & 1) != color:
                    b += 1
                end = min(width,prev[b+(mode==8)])
                if mode != 8:
                    end += 4-mode
                if color:
                    paint(x,end)
                if mode != 8:
                    color ^= 1
                x=end
            if x >= width:
                break
        else:
            raise ValueError(f'row {y} did not terminate')
        prev = spans + [infinity]*3
        packed = bytearray((width+7)//8)
        for start,end in zip(spans[::2],spans[1::2]):
            first,last_byte = start//8,(end-1)//8
            if first == last_byte:
                packed[first] |= (0xff >> (start%8)) & ((0xff << ((-end)%8))&0xff)
            else:
                packed[first] |= 0xff >> (start%8)
                packed[first+1:last_byte] = b'\xff'*(last_byte-first-1)
                packed[last_byte] |= (0xff << ((-end)%8))&0xff
        rows.append(bytes(packed))
    return meta,width,height,rows
