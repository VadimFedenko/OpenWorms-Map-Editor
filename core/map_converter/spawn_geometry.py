"""Geometry shared by the W:A editor and match fallback placement pass."""

from math import isqrt

from .land_shape import prng

MAX_PLACEMENT_SITES = 300


def spare_site_centers(width, dry_height, seed, natural, wanted):
    """Extend a pre-existing point pool using the post-decoration seed."""
    if not 0 <= wanted <= MAX_PLACEMENT_SITES:
        raise ValueError("Invalid spare placement site count")
    if len(natural) >= wanted or width <= 130 or dry_height <= 130:
        return ()
    seed = prng(seed)
    spare = []
    cells = {}
    for x, y in natural:
        cells.setdefault((x // 130, y // 130), []).append((x, y))
    for _ in range(wanted - len(natural)):
        for _try in range(32768):
            seed = prng(seed)
            x = 65 + (seed & 65535) % (width - 130)
            seed = prng(seed)
            y = 65 + (seed & 65535) % (dry_height - 130)
            col, row = x // 130, y // 130
            neighbors = (point for cy in range(row - 1, row + 2) for cx in range(col - 1, col + 2)
                         for point in cells.get((cx, cy), ()))
            if all((x-u)**2 + (y-v)**2 >= 130**2 for u, v in neighbors):
                cells.setdefault((col, row), []).append((x, y))
                spare.append((x, y))
                break
        else:
            break
    return tuple(spare)


def cut_radius(radius, row):
    return isqrt(max(0, radius*radius + radius - abs(row)*(abs(row)+1)))


def girder_origin(x, y, width, height):
    return x - width // 2, y - height // 2 + 24
