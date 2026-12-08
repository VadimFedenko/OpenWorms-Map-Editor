"""Experimental native-logic port, Worms Armageddon CD 3.8.1.0."""
import numpy as np
from .worms_decor import tiles
from .worms_terrain_render import overlay

def bridge_spans(pixels,seed,pct):
    h,w=pixels.shape
    h8,w8=h//8,w//8
    grid=tiles(pixels[:h8*8,:w8*8],w8,h8)
    def rand():
        nonlocal seed
        seed=(1664525*seed+1013904223)&0xffffffff
        return seed&65535
    result=[]
    for i in range(pct*32//100):
        placed=False
        for a in range(16):
            sx,y=rand()%((w-192)//8),rand()%((h-64)//8)
            empty=lambda x1,x2,y1,y2: not grid[max(0,y1):min(h8,y2),max(0,x1):min(w8,x2)].any()
            anchors = (grid[y+3:y+6] == 2).all(axis=0)
            columns = np.flatnonzero(anchors)
            deck = grid[max(0, y-3):min(h8, y+4)].any(axis=0)
            deck_prefix = np.r_[0, np.cumsum(deck, dtype=np.int16)]
            for xs in (columns[columns <= sx][::-1], columns[columns >= sx]):
                for column in xs:
                    x = int(column)
                    for n in range(1,(w8-1-x)//8+1):
                        l=x+n*8
                        if deck_prefix[min(w8, l+8)] != deck_prefix[l]:break
                        r=l+15
                        if r>=w8 or not anchors[r]:continue
                        if n<4:break
                        # Check a triangular clearance envelope below the deck.
                        L=n*8
                        if any(not empty(x+8+j,x+9+j,y,y+(j if j<L//2 else L-j)) for j in range(L)):
                            break
                        result.append((i,a,x*8,y*8,n))
                        grid[y:y+6,x:x+n*8+16]=3
                        placed=True
                        break
                    if placed:break
                if placed:break
            if placed:break
    return result,grid

def spriteplacements(spans):
    for _,_,x,y,n in spans:
        yield dict(asset='bridge-l.img',x=x,y=y,flip_horizontal=False)
        for t in range(n):
            yield dict(asset='bridge.img',x=x+64*(t+1),y=y,flip_horizontal=False)
        yield dict(asset='bridge-r.img',x=x+64*(n+1),y=y,flip_horizontal=False)

def bridge_render(base,entries,spans):
    if not spans:
        return base
    h,w=base.shape[:2]
    return np.frombuffer(overlay(w,h,base.tobytes(),entries,list(spriteplacements(spans))),np.uint8).reshape(h,w,4)
