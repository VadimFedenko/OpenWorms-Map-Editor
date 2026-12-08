"""Write the classic LTRI bitmap stream used by W:A BIT maps."""

import numpy as np

from map_converter.worms_bit import CMP_HEADER, Model


class EncodingModel(Model):
    def __init__(self, size):
        super().__init__(size)
        self.rank = {symbol: rank for rank, symbol in enumerate(self.symbol) if rank}

    def bump(self, rank):
        symbol = self.symbol[rank]
        target = super().bump(rank)
        if rank != target:
            self.rank[symbol] = target
            self.rank[self.symbol[rank]] = rank
        return target


class LtriWriter:
    def __init__(self):
        self.low = 0
        self.high = 0x20000
        self.pending = 0
        self.byte = 0
        self.bits = 0
        self.output = bytearray()

    def bit(self, bit):
        self.byte = (self.byte << 1) | bit
        self.bits += 1
        if self.bits == 8:
            self.output.append(self.byte)
            self.byte = self.bits = 0

    def emit(self, bit):
        self.bit(bit)
        for _ in range(self.pending):
            self.bit(bit ^ 1)
        self.pending = 0

    def symbol(self, model, symbol):
        rank = model.rank[symbol]
        span = self.high - self.low
        self.high = self.low + span * model.tail[rank - 1] // model.tail[0]
        self.low += span * model.tail[rank] // model.tail[0]
        while True:
            if self.low >= 0x10000:
                self.emit(1)
                offset = 0x10000
            elif self.low >= 0x8000 and self.high <= 0x18000:
                self.pending += 1
                offset = 0x8000
            elif self.high <= 0x10000:
                self.emit(0)
                offset = 0
            else:
                break
            self.low = 2 * (self.low - offset)
            self.high = 2 * (self.high - offset)
        model.bump(rank)

    def run(self, model, length):
        blocks, remainder = divmod(length, 64)
        if blocks:
            self.symbol(model, 63 + blocks)
        self.symbol(model, remainder)

    def finish(self):
        self.pending += 1
        self.emit(int(self.low >= 0x8000))
        if self.bits:
            self.output.append(self.byte << (8 - self.bits))
        # The decoder reads a 17-bit code window and may look ahead at EOF.
        return bytes(self.output) + b"\0" * 3


def encode_bit(header, width, height, packed):
    if (width, height) != (1920, 696) or len(packed) != width * height // 8:
        raise ValueError("BIT requires a 1920 × 696 terrain mask")
    pixels = np.unpackbits(np.frombuffer(packed, np.uint8)).reshape(height, width)
    coder = LtriWriter()
    modes = [EncodingModel(9) for _ in range(3)]
    empty, solid = EncodingModel(104), EncodingModel(104)
    row_edges = np.diff(pixels, axis=1)
    command = 0
    for row, edges in zip(pixels, row_edges):
        changes = (np.flatnonzero(edges) + 1).tolist()
        if row[0]:
            changes.insert(0, 0)
        changes.append(width)
        if len(changes) % 2:
            changes.append(width)
        start = 0
        for empty_end, solid_end in zip(changes[::2], changes[1::2]):
            # Mode zero encodes a pair of literal runs. The first two command
            # contexts follow the decoder's initial history of modes 4, 4.
            coder.symbol(modes[min(command, 2)], 0)
            command += 1
            coder.run(empty, empty_end - start)
            coder.run(solid, solid_end - empty_end)
            start = solid_end
    return header + CMP_HEADER + coder.finish()
