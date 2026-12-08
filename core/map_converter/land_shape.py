"""Standalone fixed-point control-point generator for classic 1920x696 maps."""
from math import isqrt
W,H=1920,696
ANCHORS=(
 (((120,695),(240,261),(1680,261),(1800,695)),
 ((120,695),(240,261),(600,261),(720,696),(1200,696),(1320,261),(1680,261),(1800,695)),
 ((120,695),(240,522),(1680,522),(1800,695)),
 ((120,695),(240,174),(960,739),(1680,174),(1800,695))),
 (((120,43),(1800,43),(1800,565),(120,565)),
 ((-120,43),(2040,43),(2040,261),(-120,261),(-120,478),(2040,478),(2040,652),(-120,652)),
 ((120,43),(1800,43),(1440,696),(360,696)),
 ((-120,43),(2040,43),(2040,652),(-120,652))),
)

def trunc_div(a,b):
    return -(abs(a)//abs(b)) if (a<0)!=(b<0) else abs(a)//abs(b)

def s32(x):
    return ((x+0x80000000)&0xffffffff)-0x80000000

def prng(seed):
    return (1664525*seed+1013904223)&0xffffffff

def complexity(seed):
    seed=s32(seed)
    q=trunc_div(seed,101)
    return tuple(0x8000+trunc_div(n<<16,50) for n in (seed-101*q,q-101*trunc_div(q,101)))

def norm(dx,dy):
    z=dx*dx+dy*dy
    if not z:return 0
    e=z.bit_length()-15
    uf=(z>>e) if e>=0 else (z<<-e)
    a=isqrt(uf<<(e&1))
    e//=2
    return (a<<e) if e>=0 else (a>>-e)

class Controls:
    def __init__(self,seed):
        a,b=prng(seed),prng(prng(seed))
        self.seed=b
        self.c0,self.c1=complexity(seed)
        self.sx=65536+(a&65535)
        self.sy=65536+((b>>1)&32767)
        self.stroke=bytearray(W*H)
        self.points=[]

    def segment(self,p0,p1,paint=None):
        x0,y0=p0[0]>>8,p0[1]>>8
        x1,y1=p1[0]>>8,p1[1]>>8
        steep=abs(y1-y0)>abs(x1-x0)
        if steep:x0,y0,x1,y1=y0,x0,y1,x1
        a,b=(x0+127)>>8,(x1+127)>>8
        if a==b:return False
        slope=trunc_div((y1-y0)<<8,x1-x0)
        y=(y0<<8)+((a<<8)-x0+128)*slope
        end=(y1<<8)+((b<<8)-x1+128)*slope
        dy=trunc_div(end-y,abs(b-a))
        y+=32768
        m,n=(H,W) if steep else (W,H)
        stride,step=(1,W) if steep else (W,1)
        buf=self.stroke
        if paint is None:
            for x in range(a,b,1 if b>a else -1):
                iy=y>>16
                y+=dy
                ny=y>>16
                if 0<=x<m and ((0<=iy<n and buf[iy*stride+x*step]) or
                    (iy!=ny and 0<=ny<n and buf[ny*stride+x*step])):
                    return True
        else:
            for x in range(a,b,1 if b>a else -1):
                iy=y>>16
                if 0<=x<m and 0<=iy<n:buf[iy*stride+x*step]=paint
                y+=dy
        return False

    def split(self,p0,p1,stop,seed):
        while True:
            x0,y0=p0
            x1,y1=p1
            dx,dy=x1-x0,y1-y0
            length=norm(dx,dy)
            if length>>16 < stop:
                self.points.append(p0)
                return
            self.segment(p0,p1,0)
            x=trunc_div(x0+x1,2)
            y=trunc_div(y0+y1,2)
            mid=x,y
            if 16<=x>>16<W-16 and 16<=y>>16<H-16:
                weight=min(max(length//W,0),65536)
                gain=self.c0+(((self.c1-self.c0)*weight)>>16)
                s=((gain*length)>>16)
                amp=(s*((seed&65535)-32768))>>16
                ux,uy=trunc_div(dx<<16,length),trunc_div(dy<<16,length)
                cx=x-((((uy*amp)>>16)*self.sx)>>16)
                cy=y+((((ux*amp)>>16)*self.sy)>>16)
                cand=cx,cy
                if (16<=cx>>16<W-16 and 16<=cy>>16<H-16 and
                    not self.segment(p0,cand) and not self.segment(cand,p1)):
                    mid=cand
            self.segment(p0,mid,1)
            self.segment(mid,p1,1)
            self.split(p0,mid,stop,prng(seed))
            p0=mid
            seed=(1164525*seed-1281063073)&0xffffffff

def generate_controls(seed,cavern,style):
    if cavern not in (0,1) or not 0<=style<=3:
        raise ValueError('unsupported style or cavern flag')
    points=[(x<<16,y<<16) for x,y in ANCHORS[cavern][style]]
    c=Controls(seed)
    if cavern:
        pairs=list(zip(points[-1:]+points[:-1],points))
    else:
        pairs=list(zip(points,points[1:]))
        c.points.extend([points[0]]*3)
    for a,b in pairs:c.segment(a,b,1)
    for a,b in pairs:
        c.seed=prng(c.seed)
        c.split(a,b,64,c.seed)
    if cavern:
        c.points.extend(c.points[:3])
    else:
        c.points.extend([points[-1]]*3)
    return c.points
def curve(seg,t):
    t2=t*t>>16; t3=t2*t>>16
    weights=(65536+3*(t2-t)-t3, 4*65536+3*(t3-2*t2), 65536+3*(t2-t3+t), t3)
    return tuple(trunc_div(sum((f*v)>>16 for f,v in zip(weights,vs)),6) for vs in zip(*seg))


def raster(controls,cavern=False):
    if len(controls)<5:
        raise ValueError('expected spline control points')
    vertices=[curve(controls[i:i+4],t) for i in range(len(controls)-3)
              for t in range(0,65536,0x3333)]
    events=[set() for _ in range(W)]
    for (x0,y0),(x1,y1) in zip(vertices,vertices[1:]):
        if x0>x1:x0,x1,y0,y1=x1,x0,y1,y0
        x0,y0,x1,y1=(v>>8 for v in (x0,y0,x1,y1))
        a,b=(x0+127)>>8,(x1+127)>>8
        if a>=b:
            continue
        slope=trunc_div((y1-y0)<<8,x1-x0)
        start=(y0<<8)+((a<<8)-x0+128)*slope+32768
        finish=(y1<<8)+((b<<8)-x1+128)*slope
        step=trunc_div(finish-start,b-a)
        for x in range(max(a,0),min(b,W)):
            y=max(0,(start+(x-a)*step)>>16)
            if y<H:
                if y in events[x]:events[x].remove(y)
                else:events[x].add(y)
    rows=[bytearray([255 if cavern else 0])*(W//8) for _ in range(H)]
    for x,toggles in enumerate(events):
        ys=sorted(toggles)
        if len(ys)%2:ys.append(H)
        for y0,y1 in zip(ys[::2],ys[1::2]):
            for y in range(y0,y1):
                rows[y][x//8]^=0x80>>(x%8)
    return [bytes(v) for v in rows]
