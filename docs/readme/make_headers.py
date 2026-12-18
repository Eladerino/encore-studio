import sys
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from pathlib import Path
from fontTools.varLib.instancer import instantiateVariableFont
# README section headers: the bundled Inter Italic at weight 900, drawn as paths.
# Usage: python make_headers.py OUT_DIR slug="Header text" ...
FONT = Path(__file__).resolve().parents[2] / "src/encore_studio/assets/fonts/Inter-Italic[opsz,wght].ttf"
font = instantiateVariableFont(TTFont(FONT), {"wght": 900, "opsz": 32})
gs = font.getGlyphSet(); cmap = font.getBestCmap(); upm = font["head"].unitsPerEm
hmtx = font["hmtx"]
def text_path(text, size, x0, base, track=0.02):
    pen = SVGPathPen(gs); s = size/upm; x = x0
    for ch in text:
        g = cmap.get(ord(ch))
        if g is None: continue
        tp = TransformPen(pen, (s,0,0,-s,x,base)); gs[g].draw(tp)
        x += hmtx[g][0]*s + track*size
    return pen.getCommands(), x
def header(text, out):
    H=64; size=30; base=43
    d, end = text_path(text.upper(), size, 92, base)
    W = int(end + 46)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W+20}" height="{H+14}" viewBox="0 0 {W+20} {H+14}" role="img" aria-label="{text}">
<title>{text}</title>
<defs><linearGradient id="y" x1="0" x2="1"><stop offset="0" stop-color="#ffe646"/><stop offset="1" stop-color="#f6ac00"/></linearGradient>
<linearGradient id="c" x1="0" x2="1"><stop offset="0" stop-color="#7ceeff"/><stop offset="1" stop-color="#10ace2"/></linearGradient>
<linearGradient id="p" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#282834"/><stop offset="1" stop-color="#16161e"/></linearGradient></defs>
<polygon points="8,{H+6} {W+18},{H+6} {W+6},{H+12} 0,{H+12}" fill="url(#y)"/>
<polygon points="0,0 {W+18},0 {W},{H} 0,{H}" fill="url(#p)"/>
<polygon points="0,{H-5} {W+1.6},{H-5} {W},{H} 0,{H}" fill="url(#c)"/>
<g fill="url(#c)"><polygon points="30,16 40,16 32,48 22,48"/><polygon points="46,16 56,16 48,48 38,48"/><polygon points="62,16 72,16 64,48 54,48"/></g>
<path fill="#ffffff" d="{d}"/>
</svg>'''
    open(out,"w").write(svg)
for slug, t in [a.split("=",1) for a in sys.argv[2:]]:
    header(t, f"{sys.argv[1]}/h-{slug}.svg")
