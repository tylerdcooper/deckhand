# SPDX-License-Identifier: AGPL-3.0-or-later
import os
import math, sys
AMBER='#f5a524'; BLACK='#151515'; LIGHT='#e8e8e8'
def f(v):
    s=f'{v:.2f}'.rstrip('0').rstrip('.'); return '0' if s=='-0' else s
# ---------- mark ----------
K=16; G=4; X0=36; TOPS=[22,18,21,29]
PALM="M36 71C48 58 82 54 108 76Q112 79.4 112 85V92A18 18 0 0 1 94 110H54A18 18 0 0 1 36 92Z"
THUMB='<rect x="37" y="54.1" width="16" height="51.9" rx="8" transform="rotate(-42.8 45 98)"/>'
KNOBS=[(50,91),(66,91),(82,91),(98,91)]
def mark(bg=AMBER, fg=BLACK, amber_key=None, indent='  ', dx=0):
    o=[f'{indent}<rect x="{f(4+dx)}" y="4" width="120" height="120" rx="28" fill="{bg}"/>']
    t = f' transform="translate({f(dx)})"' if dx else ''
    o.append(f'{indent}<g fill="{fg}"{t}>')
    for i,tp in enumerate(TOPS):
        x=X0+i*(K+G)
        for j in range(2):
            a = f' fill="{AMBER}"' if amber_key==(i,j) else ''
            o.append(f'{indent}  <rect x="{x}" y="{tp+j*(K+G)}" width="{K}" height="{K}" rx="4"{a}/>')
    o.append(f'{indent}  <path d="{PALM}"/>')
    o.append(f'{indent}  {THUMB}')
    o.append(f'{indent}</g>')
    o.append(f'{indent}<g fill="{bg}"{t}>')
    for x,y in KNOBS: o.append(f'{indent}  <circle cx="{x}" cy="{y}" r="5"/>')
    o.append(f'{indent}</g>')
    return '\n'.join(o)
# ---------- wordmark (geometric, hand-constructed) ----------
A=80; XH=56; S=14.5; R=XH/2; r=R-S; CY=A-R; T=12
def wordmark(ox, oy, sc):
    P=lambda x,y: f'{f(ox+x*sc)} {f(oy+y*sc)}'
    rad=lambda v: f(v*sc)
    def pol(cx,cy,rd,ang):
        a=math.radians(ang); return (cx+rd*math.cos(a), cy-rd*math.sin(a))
    def arc(rd,large,sweep,pt): return f'A{rad(rd)} {rad(rd)} 0 {large} {sweep} {P(*pt)}'
    def poly(pts): return 'M'+'L'.join(P(*p) for p in pts)+'Z'
    def stem(x,y0,y1,w=S): return poly([(x,y0),(x,y1),(x+w,y1),(x+w,y0)])
    def ring(x):
        cx=x+R
        return (f'M{P(cx-R,CY)}'+arc(R,1,0,(cx+R,CY))+arc(R,1,0,(cx-R,CY))+'Z'
               +f'M{P(cx-r,CY)}'+arc(r,1,1,(cx+r,CY))+arc(r,1,1,(cx-r,CY))+'Z')
    def arch(x,Rn):
        rn=Rn-S; cy=A-XH+Rn
        return (f'M{P(x+2*Rn,A)}L{P(x+2*Rn,cy)}'+arc(Rn,0,0,(x,cy))+f'L{P(x+S,cy)}'+arc(rn,0,1,(x+2*Rn-S,cy))+f'L{P(x+2*Rn-S,A)}Z')
    letters=[]; x=0
    # D
    k=18; d=f'M{P(x,0)}L{P(x,A)}L{P(x+k,A)}'+arc(A/2,0,0,(x+k,0))+'Z'+f'M{P(x+S,S)}L{P(x+k,S)}'+arc(A/2-S,0,1,(x+k,A-S))+f'L{P(x+S,A-S)}Z'
    letters.append(d); x+=k+A/2+5
    # e
    cx=x+R; a0=-math.degrees(math.asin(T/2/R)); dl=math.degrees(math.asin(T/2/r)); end=322
    d=(f'M{P(*pol(cx,CY,R,a0))}'+arc(R,1,0,pol(cx,CY,R,end))+f'L{P(*pol(cx,CY,r,end))}'+arc(r,0,1,pol(cx,CY,r,180+dl))+'Z'
       +f'M{P(*pol(cx,CY,r,180-dl))}'+arc(r,0,1,pol(cx,CY,r,dl))+'Z')
    letters.append(d); x+=2*R+5
    # c
    cx=x+R; a1=42
    d=f'M{P(*pol(cx,CY,R,a1))}'+arc(R,1,0,pol(cx,CY,R,-a1))+f'L{P(*pol(cx,CY,r,-a1))}'+arc(r,1,1,pol(cx,CY,r,a1))+'Z'
    letters.append(d); x+=R+R*math.cos(math.radians(a1))+6
    # k
    t=A-XH
    d=stem(x,0,A)+poly([(x+12,t+23),(x+12,t+43.7),(x+50,t),(x+32,t)])+poly([(x+8.65,t+28),(x+35,A),(x+52,A),(x+25.65,t+28)])
    letters.append(d); x+=52+5
    # h
    Rn=26
    letters.append(stem(x,0,A)+arch(x,Rn)); x+=2*Rn+8
    # a
    letters.append(ring(x)+stem(x+2*R-S,A-XH,A)); x+=2*R+10
    # n
    letters.append(stem(x,A-XH,A)+arch(x,Rn)); x+=2*Rn+8
    # d
    letters.append(ring(x)+stem(x+2*R-S,0,A)); x+=2*R
    return letters, x*sc
def lockup(fg, path):
    sc=0.8; gap=30
    letters,w=wordmark(128+gap, 32, sc)
    W=math.ceil(128+gap+w+4)
    o=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} 128" width="{W}" height="128">',
       '  <title>Deckhand</title>',
       '  <!-- mark: a lit key showing a hand made of the deck: 4x2 keys for fingers, four knobs in the palm -->',
       mark(),
       '  <!-- wordmark "Deckhand": geometric letterforms drawn as outlines, no font needed -->',
       f'  <g fill="{fg}">']
    for ch,d in zip('Deckhand',letters): o.append(f'    <path d="{d}"/><!-- {ch} -->')
    o+=['  </g>','</svg>','']
    open(path,'w').write('\n'.join(o))
def markfile(path, **kw):
    o=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">','  <title>Deckhand</title>',
       '  <!-- a lit key showing a hand made of the deck: 4x2 keys for fingers, four knobs in the palm -->', mark(**kw),'</svg>','']
    open(path,'w').write('\n'.join(o))
if __name__=='__main__':
    out=sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] != 'alt' else os.path.dirname(os.path.abspath(__file__))
    markfile(out+'/hand-mark.svg'); lockup(LIGHT,out+'/hand-logo.svg'); lockup(BLACK,out+'/hand-logo-light.svg')
    markfile(out+'/hand-mark-dark.svg', bg=BLACK, fg=LIGHT, amber_key=(1,0)) if 'alt' in sys.argv else None
