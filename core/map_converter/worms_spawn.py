"""W:A's spare-placement-site pass (separate from decorative bridges)."""
import numpy as np
from .land_shape import prng,trunc_div
from .worms_decor import tiles
from .worms_terrain_render import read_img
from .spawn_geometry import MAX_PLACEMENT_SITES,spare_site_centers,cut_radius,girder_origin

def span_clip(y1,y2,x1,x2,h,w):
    return slice(max(y1,0),min(y2,h)),slice(max(x1,0),min(x2,w))

def natural_sites(solid, seed, limit, dry_height=None):
    """Return possible start centers in the engine's search order."""
    h, w = solid.shape
    if dry_height is None:
        dry_height = h
    start = min(h - 1, dry_height // 2)
    end = min(h - 1, dry_height - 60)
    # Search below the start first, then above it, including the shared row.
    down = np.arange(start, end)
    up = np.arange(min(h - 1, start + 60) - 60, 20, -1)
    candidates = np.concatenate((down, up))
    if not limit or not candidates.size:
        return []
    ground_rows = candidates + 60
    tile_start = candidates // 8
    tile_end = (candidates + 47) // 8
    h8, w8 = h // 8, w // 8
    grid = tiles(solid[:h8 * 8, :w8 * 8], w8, h8)
    prefix = np.zeros(h8 + 1, dtype=np.int32)
    x = prng(seed) >> 16
    sites = []
    for _ in range(limit):
        for _attempt in range(500):
            x = (x + w // 70 - 20) % (w - 80) + 20
            ground = solid[ground_rows, x + 20] != 0
            if not ground.any():
                continue
            # A clearance window is empty if its two row-prefix sums are equal.
            occupied_rows = grid[:, x // 8:(x + 47) // 8].any(axis=1)
            np.cumsum(occupied_rows, out=prefix[1:])
            valid = ground & (prefix[tile_start] == prefix[tile_end])
            first = valid.argmax()
            if not valid[first]:
                continue
            y = int(candidates[first])
            u, v = x - 30, y - 30
            grid[span_clip(trunc_div(v, 8), trunc_div(v + 107, 8),
                           trunc_div(u, 8), trunc_div(u + 107, 8), h8, w8)] = 3
            sites.append((x + 20, y + 20))
            break
        else:
            break
    return sites

def spare_sites(solid,seed,wanted,*,dry_height=None,natural_limit=None):
    """Seed is RNG state just after decoration, before the one warmup draw."""
    h,w=solid.shape
    if dry_height is None:dry_height=h
    if not (0<=wanted<=MAX_PLACEMENT_SITES and 0<=dry_height<=h):raise ValueError('invalid placement settings')
    natural=natural_sites(solid,seed,wanted if natural_limit is None else natural_limit,dry_height)
    return natural,list(spare_site_centers(w,dry_height,seed,natural,wanted))


def editor_sites(solid,seed):
    # Standard editor color-export profile in the 3.8.1 fixtures.
    # This is the target number of sites, not the number of short girders.
    return spare_sites(solid,seed,18)


def disk(r):
    # The original scanline radius is truncated and its endpoints excluded.
    d=np.arange(-55,56)
    radii=np.array([cut_radius(r,int(j)) for j in d])
    return (np.abs(d[:,None])<r)&(np.abs(d[None,:])<radii[:,None])

INNER=disk(50)
RIM=disk(55)&~INNER

def cut_and_girder(rgba,entries,centers):
    out=rgba.copy()
    sprite_w,sprite_h,raw=read_img(entries['bridge.img'])
    atlas_w,_,grass=read_img(entries['grass.img'])
    if atlas_w<=128:raise ValueError('theme does not have a cutout rim color at grass.img x=128')
    rimcolor=np.frombuffer(grass[128*4:129*4],np.uint8)
    sprite=np.frombuffer(raw,np.uint8).reshape(sprite_h,sprite_w,4)
    for x,y in centers:
        if not (55<=x<out.shape[1]-55 and 55<=y<out.shape[0]-55):
            raise ValueError('placement site touches map edge')
        cut=out[y-55:y+56,x-55:x+56]
        cut[INNER]=0
        cut[RIM & (cut[:,:,3]!=0)]=rimcolor
        sx,sy=girder_origin(x,y,sprite_w,sprite_h)
        out[sy:sy+sprite_h,sx:sx+sprite_w][sprite[:,:,3]!=0]=sprite[sprite[:,:,3]!=0]
    return out
