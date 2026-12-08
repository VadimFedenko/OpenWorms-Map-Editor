"""Experimental port of Worms Armageddon 3.8.1 CD decorative object placement.
Inputs: terrain occupancy, theme Level.dir, and an optional grid with reserved bridge tiles.
"""
from functools import lru_cache

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from .worms_terrain_render import read_img

def tiles(mask,sw,sh):
    a=np.zeros((sh*8,sw*8),dtype=bool)
    a[:mask.shape[0],:mask.shape[1]]=mask
    n=a.reshape(sh,8,sw,8).sum(axis=(1,3))
    return ((n>0)+(n==64).astype(np.int8)).astype(np.int8)

def decor_names(entries):
    names = bytes(entries['index.txt']).decode('ascii').casefold().split()
    return names[:names.index('!')] if '!' in names else names


def build_catalog(entries):
    resources = tuple((name, bytes(entries[name+'.inf']), bytes(entries[name+'.img']))
                      for name in decor_names(entries))
    return _build_catalog(resources)


@lru_cache(maxsize=6)
def _build_catalog(resources):
    catalog=[]
    for name, metadata, image in resources:
        weight,blend,clip_a,clip_b,reserve,direction=map(int,metadata.split()[:6])
        if weight <= 0 or direction not in range(4) or blend not in (0, 1) or (clip_a,clip_b,reserve)!=(0,1,1):
            raise ValueError(f'unsupported decor metadata: {name}.inf')
        w,h,data=read_img(image)
        mask=np.frombuffer(data,np.uint8).reshape(h,w,4)[:,:,3]!=0
        mask.flags.writeable = False
        sw=(w+7)//8;sh=(h+7)//8
        for flip in (False,True):
            m=mask[:,::-1] if flip else mask
            direction2=direction^int(flip and direction<2)
            sprite=tiles(m,sw,sh)
            req=(sprite==0).astype(np.int8)
            # Choose which edge faces terrain; the core requires empty cells
            # around the sprite, except at the band used to attach it.
            length=sw if direction2<2 else sh
            depth=min(length-1,max(1,(sw+sh)//16))
            for i in range(depth):
                sl=[(slice(None),i),(slice(None),-1-i),(i,slice(None)),(-1-i,slice(None))][direction2]
                req[sl]=np.where(sprite[sl]>0,2,1)
            for i in range(depth,min(length-1,depth+max(1,(sw+sh)//8))):
                sl=[(slice(None),i),(slice(None),-1-i),(i,slice(None)),(-1-i,slice(None))][direction2]
                req[sl]=1
            req.flags.writeable = False
            catalog.append((name+'.img',flip,weight,direction2,reserve,m,req,blend))
    if not catalog or len(catalog)>64:
        raise ValueError("invalid object catalog size")
    return tuple(catalog)

def place(mask,entries,seed,pct,initial_grid=None,*,return_state=False):
    if not 0<=pct<=100:
        raise ValueError("object percentage must be in 0..100")
    catalog=build_catalog(entries)
    state=seed
    def rand():
        nonlocal state
        state=(1664525*state+1013904223)&0xffffffff
        return state&65535
    h,w=mask.shape
    # WA ignores partial tiles at the map edge for this pass.
    h8,w8=h//8,w//8
    occ=mask.copy()
    grid=tiles(occ[:h8*8,:w8*8],w8,h8) if initial_grid is None else initial_grid.copy()
    weights=np.cumsum([p[2] for p in catalog]);ends=(weights*65536)//weights[-1]
    result=[]
    for _ in range(pct*32//100):
        idx=int(np.searchsorted(ends,rand(),side='right'))
        asset,flip,_,dir,reserve,m,req,blend=catalog[idx]
        sh,sw=req.shape
        if w8<=sw or h8<=sh:raise ValueError('map too small for decor')
        windows = sliding_window_view(grid, (sh, sw))
        required = req != 1
        for _attempt in range(16):
            x0=rand()%(w8-sw)
            y0=rand()%(h8-sh)
            found=False
            for d in (dir,dir^1):
                dx,dy=[(-1,0),(1,0),(0,-1),(0,1)][d]
                if dx:
                    candidates = windows[y0, x0::dx]
                else:
                    candidates = windows[y0::dy, x0]
                invalid = (candidates == 3) | (required & (candidates != req))
                matches = np.flatnonzero(~invalid.any(axis=(1, 2)))
                if not matches.size:
                    continue
                offset = int(matches[0])
                x, y = x0 + dx * offset, y0 + dy * offset
                placement = dict(asset=asset, x=x*8, y=y*8, flip_horizontal=flip)
                if blend:
                    placement['overwrite'] = True
                result.append(placement)
                hh,ww=m.shape
                dst=occ[y*8:y*8+hh,x*8:x*8+ww]
                dst|=m
                view = grid[y:y+sh,x:x+sw]
                if reserve:view[:]=3
                else:view[:]=tiles(occ[y*8:(y+sh)*8,x*8:(x+sw)*8],sw,sh)
                found=True
                break
            if found: break
    return (result,state) if return_state else result
