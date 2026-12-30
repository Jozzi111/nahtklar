import re, json, math
from shapely.geometry import Polygon
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

def flatten(d, steps=24):
    toks = re.findall(r'[MLCQZ]|-?\d+(?:\.\d+)?', d)
    pts=[]; i=0; cur=(0,0); cmd=None
    def num():
        nonlocal i; v=float(toks[i]); i+=1; return v
    while i < len(toks):
        if toks[i] in 'MLCQZ': cmd=toks[i]; i+=1
        if cmd=='Z': break
        if cmd in 'ML':
            cur=(num(),num()); pts.append(cur)
        elif cmd=='C':
            p1=(num(),num());p2=(num(),num());p3=(num(),num()); p0=cur
            for k in range(1,steps+1):
                t=k/steps; u=1-t
                pts.append((u**3*p0[0]+3*u*u*t*p1[0]+3*u*t*t*p2[0]+t**3*p3[0], u**3*p0[1]+3*u*u*t*p1[1]+3*u*t*t*p2[1]+t**3*p3[1]))
            cur=p3
        elif cmd=='Q':
            p1=(num(),num());p2=(num(),num()); p0=cur
            for k in range(1,steps+1):
                t=k/steps; u=1-t
                pts.append((u*u*p0[0]+2*u*t*p1[0]+t*t*p2[0], u*u*p0[1]+2*u*t*p1[1]+t*t*p2[1]))
            cur=p2
    return pts

PATTERNS = {
 "laetzchen": {"title":"Lätzchen","pieces":[
   {"name":"Lätzchen","count":"2 × zuschneiden (1 × Baumwolle, 1 × Frottee)",
    "d":"M 25 -40 C 5 -10 0 40 0 110 L 0 240 C 0 285 40 300 110 300 C 180 300 220 285 220 240 L 220 110 C 220 40 215 -10 195 -40 Q 178 -60 158 -42 C 165 -10 170 20 160 50 C 150 85 130 90 110 90 C 90 90 70 85 60 50 C 50 20 55 -10 62 -42 Q 42 -60 25 -40 Z"}]},
 "wal": {"title":"Kuschelwal","pieces":[
   {"name":"Walkörper","count":"2 × zuschneiden (gegengleich) · blaue Linie: hier kommt der Bauch dran (A bis B)",
    "d":"M 0 120 C 0 40 80 0 170 10 C 230 18 260 60 270 90 C 285 70 300 30 330 20 C 325 60 310 90 290 110 C 315 125 330 150 335 175 C 300 160 280 140 265 130 C 240 170 180 190 110 185 C 40 180 0 160 0 120 Z"},
   {"name":"Bauch","count":"1 × zuschneiden (Kontraststoff) · A an A (Maul), B an B (Schwanzansatz)",
    "d":"M 0.0 40.0 L 7.5 34.8 L 14.9 30.9 L 22.4 27.5 L 29.9 24.4 L 37.4 21.5 L 44.9 18.7 L 52.3 16.2 L 59.8 13.9 L 67.3 11.7 L 74.8 9.7 L 82.2 7.9 L 89.7 6.2 L 97.2 4.8 L 104.7 3.5 L 112.1 2.5 L 119.6 1.6 L 127.1 0.9 L 134.6 0.4 L 142.0 0.1 L 149.5 0.0 L 157.0 0.1 L 164.4 0.4 L 171.9 0.9 L 179.4 1.6 L 186.9 2.5 L 194.3 3.5 L 201.8 4.8 L 209.3 6.2 L 216.8 7.9 L 224.2 9.7 L 231.7 11.7 L 239.2 13.9 L 246.7 16.2 L 254.2 18.7 L 261.6 21.5 L 269.1 24.4 L 276.6 27.5 L 284.1 30.9 L 291.5 34.8 L 299.0 40.0 L 291.5 45.2 L 284.1 49.1 L 276.6 52.5 L 269.1 55.6 L 261.6 58.5 L 254.2 61.3 L 246.7 63.8 L 239.2 66.1 L 231.7 68.3 L 224.2 70.3 L 216.8 72.1 L 209.3 73.8 L 201.8 75.2 L 194.3 76.5 L 186.9 77.5 L 179.4 78.4 L 171.9 79.1 L 164.4 79.6 L 157.0 79.9 L 149.5 80.0 L 142.0 79.9 L 134.6 79.6 L 127.1 79.1 L 119.6 78.4 L 112.1 77.5 L 104.7 76.5 L 97.2 75.2 L 89.7 73.8 L 82.2 72.1 L 74.8 70.3 L 67.3 68.3 L 59.8 66.1 L 52.3 63.8 L 44.9 61.3 L 37.4 58.5 L 29.9 55.6 L 22.4 52.5 L 14.9 49.1 L 7.5 45.2 Z"},
   {"name":"Flosse","count":"4 × zuschneiden (2 × gegengleich)",
    "d":"M 0 0 C 30 -10 70 10 80 40 C 50 45 15 30 0 0 Z"}]},
 "eule": {"title":"Eulen-Körnerkissen","pieces":[
   {"name":"Eule","count":"2 × zuschneiden (vorne und hinten)",
    "d":"M 20 250 C 0 200 0 120 15 60 L 20 0 L 70 40 C 90 35 110 35 130 40 L 180 0 L 185 60 C 200 120 200 200 180 250 C 140 265 60 265 20 250 Z"}
]},
}

from shapely.geometry import Point
def along(pts, frac):
    seg=[math.dist(pts[i],pts[i+1]) for i in range(len(pts)-1)]; L=sum(seg); goal=L*frac; acc=0
    for i,sl in enumerate(seg):
        if acc+sl>=goal:
            t=(goal-acc)/sl if sl else 0
            return (pts[i][0]+t*(pts[i+1][0]-pts[i][0]), pts[i][1]+t*(pts[i+1][1]-pts[i][1])), (pts[i+1][0]-pts[i][0], pts[i+1][1]-pts[i][1])
        acc+=sl
    return pts[-1],(pts[-1][0]-pts[-2][0],pts[-1][1]-pts[-2][1])
_lo = flatten("M 0 120 C 0 160 40 180 110 185 C 180 190 240 170 265 130")
_belly = PATTERNS["wal"]["pieces"][1]
_bp = flatten(_belly["d"]); _n=(len(_bp)+1)//2
_top=_bp[:_n]; _bot=[_bp[0]]+_bp[_n:][::-1] if False else None
PATTERNS["wal"]["pieces"][0]["hl"]=_lo
PATTERNS["wal"]["pieces"][0]["marks"]=[(_lo[0],None,"A"),(_lo[-1],None,"B"),(along(_lo,1/3)[0],None,"Flosse")]
_tp=_bp[:41]
_bt=[_bp[0]]+list(reversed(_bp[41:]))+[_bp[40]]
PATTERNS["wal"]["pieces"][1]["marks"]=[(_tp[0],None,"A"),(_tp[-1],None,"B"),(along(_tp,1/3)[0],None,"Flosse"),(along(_bt,1/3)[0],None,"Flosse"),
  (along(_bt,0.4)[0],None,"Wende-"),(along(_bt,0.6)[0],None,"öffnung")]
SA=10  # Nahtzugabe mm

def layout(pat, maxw=362):
    x=0; y=0; rowh=0; out=[]; W=0
    for p in pat["pieces"]:
        pts=flatten(p["d"]); poly=Polygon(pts)
        sa = 0 if p.get("applique") else SA
        cut = poly.buffer(sa, join_style=1) if sa else poly
        minx,miny,maxx,maxy = cut.bounds
        w=maxx-minx; h=maxy-miny
        if x>0 and x+w+8>maxw: x=0; y+=rowh+20; rowh=0
        dx = x - minx + 8; dy = y - miny + 8
        mk=[]
        for (mx,my),_,lab in p.get("marks",[]):
            # nach außen zeigende Normale bestimmen
            best=None
            for ang in range(0,360,10):
                vx,vy=math.cos(math.radians(ang)),math.sin(math.radians(ang))
                q=Point(mx+vx*SA*1.2,my+vy*SA*1.2)
                dd=poly.exterior.distance(q)
                if not poly.contains(q) and (best is None or dd>best[0]): best=(dd,vx,vy)
            vx,vy=best[1],best[2]
            mk.append(((mx+dx,my+dy),(vx,vy),lab))
        hl=[(a+dx,b+dy) for a,b in p.get("hl",[])]
        p=dict(p); p["_mk"]=mk; p["_hl"]=hl
        out.append((p, [(a+dx,b+dy) for a,b in pts], [(a+dx,b+dy) for a,b in cut.exterior.coords], (dx,dy)))
        x += w + 20; rowh=max(rowh,h); W=max(W,x-20+8+5)
    H = y + rowh + 8 + 5
    return out, W, H

def svg(pat):
    out,W,H = layout(pat)
    g=[]
    for p,seam,cut,_ in out:
        P=lambda pts:"M"+" L".join(f"{a:.1f} {b:.1f}" for a,b in pts)+"Z"
        g.append(f'<path d="{P(cut)}" fill="var(--card)" stroke="var(--deep)" stroke-width="2"/>')
        if not p.get("applique"): g.append(f'<path d="{P(seam)}" fill="none" stroke="var(--rose)" stroke-width="1.5" stroke-dasharray="6 4"/>')
        if p["_hl"]: g.append(f'<path d="M'+" L".join(f"{a:.1f} {b:.1f}" for a,b in p["_hl"])+'" fill="none" stroke="#2f7fd1" stroke-width="4"/>')
        for (mx,my),(vx,vy),lab in p["_mk"]:
            g.append(f'<path d="M{mx:.1f} {my:.1f} L{mx+vx*12:.1f} {my+vy*12:.1f}" stroke="var(--ink)" stroke-width="2.5"/><circle cx="{mx:.1f}" cy="{my:.1f}" r="3" fill="var(--ink)"/><text x="{mx-vx*14:.1f}" y="{my-vy*14+4:.1f}" text-anchor="middle" font-size="12" font-weight="700" fill="var(--ink)">{lab}</text>')
        cx = sum(a for a,_ in seam)/len(seam); cy=sum(b for _,b in seam)/len(seam)
        g.append(f'<text x="{cx:.0f}" y="{cy:.0f}" text-anchor="middle" font-size="14" font-weight="700" fill="var(--ink)">{p["name"]}</text>')
    return f'<svg viewBox="-20 -20 {W+40:.0f} {H+40:.0f}" role="img" aria-label="Schnittteile {pat["title"]}">'+"".join(g)+'</svg>'

def pdf(pid, pat):
    out,W,H = layout(pat)
    pw,ph = 190,277; ov=10
    cols = math.ceil((W-ov)/(pw-ov)); rows=math.ceil((H-ov)/(ph-ov))
    c = canvas.Canvas(f"/mnt/project-files/nahtklar-app/schnitte/{pid}.pdf", pagesize=A4)
    c.setTitle(f"Nahtklar Schnitt: {pat['title']}")
    # Deckblatt
    c.setFont("Helvetica-Bold",22); c.drawString(20*mm,270*mm,"Nahtklar")
    c.setFont("Helvetica-Bold",16); c.drawString(20*mm,258*mm,f"Schnitt: {pat['title']}")
    c.setFont("Helvetica",10)
    lines=["So druckst du den Schnitt:","1. Drucke alle Seiten auf A4, Skalierung 100 % (\"Tatsächliche Größe\").",
      "2. Miss das Kontrollquadrat nach. Es muss genau 5 × 5 cm groß sein.",
      "3. Schneide die Seiten am gestrichelten Rand ab und klebe sie 1 cm überlappend zusammen.",
      "4. Durchgezogene Linie = Schnittlinie. Gestrichelte Linie = Nählinie (1 cm Nahtzugabe ist schon drin).",
      "",f"Seiten zusammenkleben: {rows} Reihe(n) × {cols} Spalte(n)","","Entwurf, noch nicht probegenäht."]
    for n,l in enumerate(lines): c.drawString(20*mm,(240-n*7)*mm,l)
    for r in range(rows):
        for k in range(cols):
            c.rect((20+k*22)*mm,(150-r*30)*mm,20*mm,28*mm); c.drawCentredString((30+k*22)*mm,(163-r*30)*mm,str(r*cols+k+2))
    c.setLineWidth(0.8); x,y=20*mm,30*mm; c.rect(x,y,50*mm,50*mm)
    c.drawCentredString(x+25*mm,y+27*mm,"Kontrollquadrat"); c.drawCentredString(x+25*mm,y+22*mm,"5 × 5 cm")
    c.showPage()
    for r in range(rows):
        for k in range(cols):
            ox=k*(pw-ov); oy=r*(ph-ov)
            def T(a,b): return (10+a-ox)*mm, (A4[1]/mm-10-(b-oy))*mm
            c.saveState()
            pth=c.beginPath(); pth.rect(10*mm,10*mm,pw*mm,ph*mm); c.clipPath(pth,stroke=0)
            for p,seam,cut,_ in out:
                for pts,dash,col in ((cut,None,(0.12,0.42,0.34)),(None if p.get("applique") else seam,(4,3),(0.85,0.27,0.42))):
                    if not pts: continue
                    c.setStrokeColorRGB(*col); c.setLineWidth(1.2 if not dash else 0.8)
                    c.setDash(*dash) if dash else c.setDash()
                    pp=c.beginPath(); pp.moveTo(*T(*pts[0]))
                    for q in pts[1:]: pp.lineTo(*T(*q))
                    pp.close(); c.drawPath(pp,stroke=1,fill=0)
                c.setDash()
                if p["_hl"]:
                    c.setStrokeColorRGB(0.18,0.5,0.82); c.setLineWidth(3)
                    pp=c.beginPath(); pp.moveTo(*T(*p["_hl"][0]))
                    for q in p["_hl"][1:]: pp.lineTo(*T(*q))
                    c.drawPath(pp,stroke=1,fill=0)
                c.setStrokeColorRGB(0,0,0); c.setFillColorRGB(0,0,0); c.setLineWidth(1.2)
                for (mx,my),(vx,vy),lab in p["_mk"]:
                    c.line(*T(mx,my),*T(mx+vx*13,my+vy*13)); c.circle(*T(mx,my),1.2*mm,stroke=0,fill=1)
                    c.setFont("Helvetica-Bold",10); c.drawCentredString(*T(mx-vx*12,my-vy*12+2),lab)
                c.setFillColorRGB(0.09,0.19,0.17)
                cx=sum(a for a,_ in seam)/len(seam); cy=sum(b for _,b in seam)/len(seam)
                c.setFont("Helvetica-Bold",11); c.drawCentredString(*T(cx,cy-6),p["name"])
                c.setFont("Helvetica",8); c.drawCentredString(*T(cx,cy+2),p["count"])
                if not p.get("applique"):
                    c.drawCentredString(*T(cx,cy+8),"inkl. 1 cm Nahtzugabe")
                    x0,y0=T(cx,cy+16); x1,y1=T(cx,cy+46); c.line(x0,y0,x1,y1)
                    c.drawCentredString(*T(cx,cy+52),"Fadenlauf")
            c.restoreState()
            c.setStrokeColorRGB(0.6,0.6,0.6); c.setDash(2,2); c.setLineWidth(0.4)
            c.rect(10*mm,10*mm,pw*mm,ph*mm); c.setDash()
            c.setFillColorRGB(0.3,0.3,0.3); c.setFont("Helvetica",8)
            c.drawString(12*mm,5*mm,f"Nahtklar · {pat['title']} · Seite {r*cols+k+2} von {rows*cols+1} (Reihe {r+1}, Spalte {k+1}) · Ränder 1 cm überlappend kleben · Entwurf")
            c.showPage()
    c.save()
    return rows*cols+1

res={}
for pid,pat in PATTERNS.items():
    n=pdf(pid,pat); res[pid]={"svg":svg(pat),"pages":n}
    print(pid, n, "Seiten")
json.dump(res, open('/tmp/nk/pieces.json','w'), ensure_ascii=False)
