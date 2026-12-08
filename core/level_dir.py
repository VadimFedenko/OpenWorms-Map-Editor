"""Read named resources from the DIR archives used by W:A level themes."""

from dataclasses import dataclass
import re
from struct import unpack_from


DIR_MAGIC = b"DIR\x1a"
DIR_BUCKET_BYTES = 0x1000
_RESOURCE_NAME = re.compile(rb"[A-Za-z0-9_.#-]{1,64}\.[A-Za-z0-9]{2,4}\x00")


@dataclass(frozen=True)
class DirResource:
    name: str
    offset: int
    size: int


class LevelDirArchive:
    """Read resources whose offsets and names are stored in a W:A DIR index."""

    def __init__(self, raw):
        self.raw = memoryview(raw)
        if len(self.raw) < 12 or self.raw[:4] != DIR_MAGIC:
            raise ValueError("Expected a W:A DIR archive")
        size, directory = unpack_from("<II", self.raw, 4)
        if size != len(self.raw) or directory + DIR_BUCKET_BYTES + 8 > size:
            raise ValueError("Invalid W:A DIR size or directory offset")
        self.directory_offset = directory
        self.data_end = directory
        self.resources = self._scan_resources(directory + DIR_BUCKET_BYTES + 8)
        if not self.resources:
            raise ValueError("W:A DIR archive contains no indexed resources")

    def _scan_resources(self, start):
        resources = {}
        for match in _RESOURCE_NAME.finditer(self.raw, start):
            name = match.group()[:-1].decode("ascii").lower()
            if match.start() < start + 8:
                continue
            offset, size = unpack_from("<II", self.raw, match.start() - 8)
            if offset < 12 or size == 0 or offset + size > self.data_end:
                continue
            resources.setdefault(name, DirResource(name, offset, size))
        return resources

    def names(self):
        """Return indexed resource names in archive-table order."""
        return tuple(resource.name for resource in sorted(self.resources.values(),
                                                           key=lambda item: item.offset))

    def read(self, name):
        """Return the raw bytes for a case-insensitive archived resource name."""
        try:
            resource = self.resources[name.lower()]
        except KeyError as error:
            raise KeyError(f"W:A DIR resource not found: {name}") from error
        return bytes(self.raw[resource.offset:resource.offset + resource.size])
