"""Generate classic Worms Armageddon foreground pixels."""
import numpy as np
from .land_shape import W,H,generate_controls,raster
from .worms_bit import META,NAMES,decode_bit
from .worms_terrain_render import read_img,terrain_base,overlay
from .worms_bridges import bridge_spans,bridge_render
from .worms_decor import place
from .worms_spawn import spare_sites,cut_and_girder

def read_map(source,suffix):
    if suffix=='.lev':
        if len(source)!=META.size:
            raise ValueError('expected a 40-byte classic LEV')
        info=dict(zip(NAMES,META.unpack(source)))
        points=generate_controls(info['land_seed'],info['cavern_flag'],info['style'])
        rows=raster(points,bool(info['cavern_flag']))
        return info,W,H,rows,len(points)
    if suffix=='.bit':
        info,w,h,rows=decode_bit(source)
        return info,w,h,rows,None
    raise ValueError('expected .BIT or .LEV')

def render(info,w,h,rows,entries=None,*,spawn_report=None,match_sites=None,editor_sites=18,legacy_thinning=False):
    if entries is None:  # raw mask with a white foreground and transparent background
        a=np.unpackbits(np.frombuffer(b''.join(rows),np.uint8)).reshape(h,w)*255
        return np.repeat(a[:,:,None],4,axis=2).tobytes(),[],[]
    b,o=info['bridge_percentage'],info['object_percentage']
    if not (0<=b<=100 and 0<=o<=100):
        raise ValueError('expected percentages in the range 0..100')
    grass=read_img(entries['grass.img'])
    closed_ceiling = bool(info['cavern_flag'] or not info['no_indestructible_borders'])
    base=terrain_base(w,h,rows,read_img(entries['text.img']),grass,
                      closed_ceiling=closed_ceiling or match_sites is not None,
                      legacy_thinning=legacy_thinning)
    base=np.frombuffer(base,np.uint8).reshape(h,w,4)
    seed=info['object_seed']
    spans,grid=bridge_spans(base[:,:,3]!=0,seed,b)
    bridged=bridge_render(base,entries,spans)
    objects,state=place(bridged[:,:,3]!=0,entries,seed,o,initial_grid=grid,return_state=True) if o else ([],seed)
    rgba=overlay(w,h,bridged.tobytes(),entries,objects) if objects else bridged.tobytes()
    current=np.frombuffer(rgba,np.uint8).reshape(h,w,4)
    minimum, maximum = (editor_sites, editor_sites) if match_sites is None else match_sites
    dry_height = h if match_sites is None else h * (100 - info['water_level']) // 100
    normal, spare = spare_sites(current[:, :, 3] != 0, state, minimum,
                                dry_height=dry_height, natural_limit=maximum)
    if spare:rgba=cut_and_girder(current,entries,spare).tobytes()
    if spawn_report is not None:spawn_report.update(natural_sites=normal,added_sites=spare)
    bridges=[dict(slot=slot+1,attempt=attempt+1,x=x,y=y,middle_segments=n)
             for slot,attempt,x,y,n in spans]
    return rgba,bridges,objects
