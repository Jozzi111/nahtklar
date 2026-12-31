"""Nahtklar: Druck-PDFs für alle fertigen Schnitte (A4, Maßstab 1:1).

Aufruf:  python3 gen_druckschnitte.py [AUSGABEORDNER] [ID ...]   (ohne Angabe: neben das Skript, alle)
         python3 gen_druckschnitte.py --svg wal   schreibt das Vorschaubild für PIECES in index.html
Braucht: reportlab, shapely, svglib, fonttools, brotli.
Schriften und Logo werden neben dem Skript gesucht (site/, docs/ oder logo/).
Alle Längen in den Schnittteilen in mm, y zeigt nach unten. Zuschneidepläne in cm.
"""
import io, math, pathlib, re, string, sys, tempfile
from fontTools.ttLib import TTFont as FT
from reportlab.graphics import renderPDF
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from svglib.svglib import svg2rlg

MM = 72 / 25.4
HERE = pathlib.Path(__file__).resolve().parent
INK, SOFT, DEEP, ROSE, BLUE = map(HexColor, ("#16302b", "#4d6660", "#1f6b57", "#d9466c", "#2f7fd1"))
MINT, MINTL, CARD, WOOD, LINE, GREY = map(HexColor, ("#cdeee0", "#e9f7f1", "#ffffff", "#f1e2c6", "#e6e0d2", "#8a8a8a"))
OV = 10      # Überlappung beim Kleben, mm
MARGIN = 10  # Druckrand, mm


def finde(*namen):
    for basis in (HERE, HERE.parent, HERE.parent.parent):
        for n in namen:
            if (basis / n).exists():
                return basis / n
    raise SystemExit(f"nicht gefunden: {namen}")


def schriften():
    ordner = finde("site/fonts", "docs/fonts")
    tmp = pathlib.Path(tempfile.mkdtemp())
    for name, datei in (("R", "nunito-sans-latin-400-normal"), ("S", "nunito-sans-latin-600-normal"),
                        ("B", "nunito-sans-latin-700-normal"), ("H", "nunito-latin-900-normal"), ("h", "nunito-latin-800-normal")):
        f = FT(ordner / f"{datei}.woff2"); f.flavor = None
        for r in f["name"].names:  # eigener Name je Schnitt, sonst werden die Fettungen zusammengelegt
            if r.nameID in (1, 4, 6): r.string = "Nahtklar" + datei.replace("-", "")
        f.save(tmp / f"{datei}.ttf")
        pdfmetrics.registerFont(TTFont(name, str(tmp / f"{datei}.ttf")))
    pdfmetrics.registerFontFamily("R", normal="R", bold="B", italic="R", boldItalic="B")


def tw(text, font, size):
    return pdfmetrics.stringWidth(text, font, size) / MM


def cm(v):
    return f"{v:g}".replace(".", ",")


# ---------------------------------------------------------------- Schnittteile
def rechteck(w, h):
    return [(0, 0), (w, 0), (w, h), (0, h)]


def teil(name, zeilen, umriss, **k):
    d = dict(name=name, zeilen=zeilen, umriss=umriss, naht=[], knick=[], marke=[], kasten=[], bruch=None, faden="v", mitte=None, text=[], blau=[], kreis=[])
    d.update(k)
    return d


def wendeoeffnung(w, h, laenge, zusatz=""):
    """Markierung Wendeöffnung mittig an der Unterkante."""
    a, b = (w - laenge) / 2, (w + laenge) / 2
    return dict(marke=[((a, h), (0, -1)), ((b, h), (0, -1))],
                text=[(w / 2, h - 14, f"Wendeöffnung{zusatz}: {cm(laenge/10)} cm offen lassen", "S", 8.5, INK)])


def boden(w, h, t=50, sa=10):
    """Bodenecken: Nählinie im flachen Teil = Quadrat t × t an der Nahtecke."""
    y = h - sa - t
    return [([(sa, y), (sa + t, y), (sa + t, h - sa)], None), ([(w - sa, y), (w - sa - t, y), (w - sa - t, h - sa)], None)]


def ecktext(w, h):
    return [(x, h - 38 + i * 5, z, "S", 8.5, BLUE) for x in (35, w - 35) for i, z in enumerate(("Bodenecke:", "hier abnähen"))]


def henkel(w):
    """Henkel: Außenkante 10 cm neben der Seitennaht, 2 cm breit, steckt unter dem Umschlag."""
    return [((110, 40, 20, 45), "Henkel"), ((w - 130, 40, 20, 45), "Henkel")]


def schuerze_haelfte():
    halb = [(0, 0), (150, 0), (360, 300), (360, 880), (0, 880)]
    voll = Polygon([(-150, 0), (150, 0), (360, 300), (360, 880), (-360, 880), (-360, 300)])
    linien = []
    for d in (10, 20):
        ring = voll.buffer(-d, join_style=2).exterior
        l = LineString(ring.coords).intersection(box(0, -5, 400, 900))
        for g in getattr(l, "geoms", [l]):
            linien.append((list(g.coords), None))
    return halb, linien


NZ = "1 cm Nahtzugabe ist drin"


# ---- Gebogene Teile: Umriss = Nahtlinie als SVG-Pfad in mm, Schnittlinie = 1 cm außen herum
def pfad(d, n=24):
    toks = re.findall(r"[MLCQZ]|-?\d+(?:\.\d+)?", d); pts, i, cmd = [], 0, None
    while i < len(toks):
        if toks[i] in "MLCQZ": cmd = toks[i]; i += 1
        if cmd == "Z": break
        k = {"M": 1, "L": 1, "Q": 2, "C": 3}[cmd]
        q = [(float(toks[i + 2 * j]), float(toks[i + 2 * j + 1])) for j in range(k)]; i += 2 * k
        if k == 1: pts.append(q[0]); continue
        a = [pts[-1]] + q
        for t in (j / n for j in range(1, n + 1)):
            pts.append(tuple(sum(math.comb(k, m) * (1 - t) ** (k - m) * t ** m * a[m][c] for m in range(k + 1)) for c in (0, 1)))
    return pts


def schieb(pts, dx, dy): return [(x + dx, y + dy) for x, y in pts]


def zugabe(naht, rund=True):
    return list(Polygon(naht).buffer(10, join_style=1 if rund else 2, mitre_limit=3).exterior.coords)


def bei(linie, anteil):
    p = LineString(linie).interpolate(anteil, normalized=True); return p.x, p.y


def zeichen(naht, punkt, rund=True):
    """Passzeichen senkrecht zur Naht, von der Schnittkante bis 4 mm hinter die Naht: (Start, Richtung nach innen, Länge)."""
    form = Polygon(naht); schnitt = Polygon(zugabe(naht, rund)); px, py = punkt; mess = []
    for g in range(0, 360, 3):
        c, d = math.cos(math.radians(g)), math.sin(math.radians(g)); q = Point(px + 8 * c, py + 8 * d)
        if not form.contains(q): mess.append((form.exterior.distance(q), c, d))
    m = max(mess)[0]; vx, vy = (sum(k[i] for k in mess if k[0] > m - .15) for i in (1, 2)); n = math.hypot(vx, vy); vx, vy = vx / n, vy / n
    strahl = LineString([(px + .5 * vx, py + .5 * vy), (px + 60 * vx, py + 60 * vy)]).intersection(schnitt.exterior)
    t = Point(px, py).distance(strahl)
    return (px + t * vx, py + t * vy), (-vx, -vy), t + 4


def daneben(z, abst=7):
    """Platz für die Beschriftung, abst mm hinter dem Passzeichen."""
    return z[0][0] + z[1][0] * (z[2] + abst), z[0][1] + z[1][1] * (z[2] + abst)


EULE = pfad("M 20 250 C 0 200 0 120 15 60 L 20 0 L 70 40 C 90 35 110 35 130 40 L 180 0 L 185 60 C 200 120 200 200 180 250 C 140 265 60 265 20 250 Z")
LATZ = pfad("M 25 -40 C 5 -10 0 40 0 110 L 0 240 C 0 285 40 300 110 300 C 180 300 220 285 220 240 L 220 110 C 220 40 215 -10 195 -40 Q 178 -60 158 -42 C 165 -10 170 20 160 50 C 150 85 130 90 110 90 C 90 90 70 85 60 50 C 50 20 55 -10 62 -42 Q 42 -60 25 -40 Z")
WAL = pfad("M 0 120 C 0 40 80 0 170 10 C 230 18 260 60 270 90 C 285 70 300 30 330 20 C 325 60 310 90 290 110 C 315 125 330 150 335 175 C 300 160 280 140 265 130 C 240 170 180 190 110 185 C 40 180 0 160 0 120 Z")
WAL_UNTEN = pfad("M 0 120 C 0 160 40 180 110 185 C 180 190 240 170 265 130")   # Bauchnaht am Körper, A bis B
FLOSSE = pfad("M 0 0 C 28 -6 66 4 82 30 C 86 38 80 44 70 43 C 46 40 22 40 0 36 Z")  # gerade Seite = x 0


# Bauchlinse aus dem ersten PDF, 299 × 80 mm. Jede Kante ist 313 mm lang, genau wie die Bauchnaht am Körper.
BAUCH_O = pfad("M 0.0 40.0 L 7.5 34.8 L 14.9 30.9 L 22.4 27.5 L 29.9 24.4 L 37.4 21.5 L 44.9 18.7 L 52.3 16.2 L 59.8 13.9 L 67.3 11.7 L 74.8 9.7 L 82.2 7.9 L 89.7 6.2 L 97.2 4.8 L 104.7 3.5 L 112.1 2.5 L 119.6 1.6 L 127.1 0.9 L 134.6 0.4 L 142.0 0.1 L 149.5 0.0 L 157.0 0.1 L 164.4 0.4 L 171.9 0.9 L 179.4 1.6 L 186.9 2.5 L 194.3 3.5 L 201.8 4.8 L 209.3 6.2 L 216.8 7.9 L 224.2 9.7 L 231.7 11.7 L 239.2 13.9 L 246.7 16.2 L 254.2 18.7 L 261.6 21.5 L 269.1 24.4 L 276.6 27.5 L 284.1 30.9 L 291.5 34.8 L 299.0 40.0")
BAUCH_U = [(x, 80 - y) for x, y in BAUCH_O]
BAUCH = BAUCH_O + BAUCH_U[-2:0:-1]


def teil_eule():
    n = schieb(EULE, 5.7, 10); u = zugabe(n)
    unten = pfad("M 180 250 C 140 265 60 265 20 250"); unten = schieb(unten, 5.7, 10)
    l = LineString(unten).length; a, b = (zeichen(n, bei(unten, .5 + v * 40 / l)) for v in (-1, 1))
    ecken = [zeichen(n, (x + 5.7, 50)) for x in (70, 130)]
    mx = 105.7
    return teil("Eule", ["2 × zuschneiden (vorne und hinten)", NZ], u, naht=[n + n[:1]], marke=[a, b], mitte=(mx, 215),
                kreis=[(mx - 32, 108, 15), (mx + 32, 108, 15)], zart=[[(mx - 8, 128), (mx + 8, 128), (mx, 142), (mx - 8, 128)]],
                text=[(mx, 254, "Wendeöffnung: 8 cm offen lassen", "S", 8.5, INK), (mx, 60, "Zwischen den Ohren bis knapp vor die Naht einschneiden", "S", 8.5, INK),
                      (mx, 86, "Augen und Schnabel: Vorschlag zum Sticken", "R", 8, SOFT)],
                kerbe=ecken)


def teil_latz():
    voll = schieb(LATZ, 0, 60.5); unten = LineString(voll); half = Polygon(zugabe(voll)).intersection(box(110, -20, 260, 400)); u = schieb(list(half.exterior.coords), -110, 0)
    g = LineString(voll + voll[:1]).intersection(box(110, -20, 260, 400)); n = [schieb(list(x.coords), -110, 0) for x in getattr(g, "geoms", [g])]
    return teil("Lätzchen", ["1 × Baumwolle und 1 × Frottee", "jeweils im Stoffbruch zuschneiden", NZ], u, naht=n, bruch=((0, 140.5), (0, 370.5)), mitte=(62, 235),
                marke=[(lambda z: ((z[0][0] - 110, z[0][1]), z[1], z[2]))(zeichen(voll, unten.intersection(LineString([(150, 330), (150, 380)])).coords[0]))], kreis=[(66, 30, 6)],
                text=[(66, 42, "Druckknopf", "S", 8.5, INK), (44, 336, "8 cm Wendeöffnung:", "S", 8.5, INK), (44, 341, "vom Strich bis zur Falte 4 cm", "S", 8.5, INK)])


def teile_wal():
    n = schieb(WAL, 10, 1.5); un = schieb(WAL_UNTEN, 10, 1.5)
    A, B, F = (zeichen(n, bei(un, v)) for v in (0, 1, 1 / 3))
    k = [zeichen(n, (270 + 10, 91.5)), zeichen(n, (290 + 10, 111.5))]
    koerper = teil("Walkörper", ["2 × zuschneiden, davon 1 × gespiegelt", NZ], zugabe(n), naht=[n + n[:1]], blau=[un], marke=[A, B, F], kerbe=k,
                   kreis=[(62, 96, 5)], mitte=(115, 78),
                   text=[(*daneben(A), "A", "B", 13, INK), (*daneben(B), "B", "B", 13, INK), (*daneben(F), "Flosse", "B", 9.5, INK),
                         (62, 107, "Auge", "S", 8.5, SOFT), (150, 176, "Blaue Linie: hier kommt der Bauch dran", "S", 8.5, BLUE), (258, 98, "Beide Striche und B", "S", 8, INK), (258, 102.5, "einschneiden", "S", 8, INK)])
    dx, dy = 10, 10
    b, o, u = (schieb(x, dx, dy) for x in (BAUCH, BAUCH_O, BAUCH_U)); l = LineString(u).length
    A2, B2, F1, F2, W1, W2 = zeichen(b, o[0]), zeichen(b, o[-1]), zeichen(b, bei(o, 1 / 3)), zeichen(b, bei(u, 1 / 3)), zeichen(b, bei(u, .5 - 30 / l)), zeichen(b, bei(u, .5 + 30 / l))
    bt = teil("Bauch", ["1 × Kontraststoff", NZ], zugabe(b), naht=[b + b[:1]], marke=[A2, B2, F1, F2, W1, W2], mitte=(205, 47), faden="h",
              text=[(*daneben(A2), "A", "B", 13, INK), (*daneben(B2), "B", "B", 13, INK), (*daneben(F1, 5), "Flosse", "B", 9.5, INK), (*daneben(F2, 5), "Flosse", "B", 9.5, INK),
                    (bei(u, .5)[0], bei(u, .5)[1] - 7, "6 cm Wendeöffnung (nur eine Seite)", "S", 8, INK)])
    f = schieb(FLOSSE, 40, 122); m = ((30, 140), (1, 0))
    fl = teil("Flosse", ["4 × zuschneiden, davon", "2 × gespiegelt"], zugabe(f, rund=False), naht=[f[:]], marke=[m], mitte=(80, 138), klein=True,
              text=[(170, 128, "Gerade Seite: beim Nähen offen lassen.", "S", 8.5, INK), (170, 133.5, "Der Strich trifft auf das Zeichen „Flosse“ am Körper.", "S", 8.5, INK)])
    return koerper, bt, fl


W_KOERPER, W_BAUCH, W_FLOSSE = teile_wal()
HALB, SAUM = schuerze_haelfte()

SCHNITTE = {
 "kissen": dict(titel="Kissenhülle", groesse="40 × 40 cm", stufe="Stufe 1", bogen=[dict(teile=[
    teil("Kissenhülle", ["2 × zuschneiden", NZ], rechteck(420, 420),
         naht=[[(110, 410), (10, 410), (10, 10), (410, 10), (410, 410), (310, 410)]], **wendeoeffnung(420, 420, 200))])],
    plan=dict(b=140, l=50, teile=[("Kissenhülle", 2, 2, 42, 42), ("Kissenhülle", 46, 2, 42, 42)]),
    liste=[("Kissenhülle", "2 ×", "42 × 42 cm", "Schnittteil")],
    tipp="Lege das Papierteil zweimal nebeneinander auf den Stoff, stecke es fest und schneide genau an der Papierkante entlang."),

 "jute": dict(titel="Jutebeutel", groesse="ca. 38 × 41 cm", stufe="Stufe 1", bogen=[dict(teile=[
    teil("Beutel", ["2 × zuschneiden", NZ], rechteck(400, 460),
         naht=[[(10, 0), (10, 450), (390, 450), (390, 0)]],
         knick=[([(0, 10), (400, 10)], "erst 1 cm umbügeln"), ([(0, 40), (400, 40)], "dann noch einmal 3 cm umbügeln")],
         kasten=henkel(400))])],
    plan=dict(b=140, l=60, teile=[("Beutel", 2, 2, 40, 46), ("Beutel", 44, 2, 40, 46), ("Henkel", 2, 50, 65, 8), ("Henkel", 69, 50, 65, 8)]),
    liste=[("Beutel", "2 ×", "40 × 46 cm", "Schnittteil"), ("Henkel", "2 ×", "8 × 65 cm", "mit Lineal auf den Stoff zeichnen")],
    tipp="Plane 60 cm Stoff ein, dann passen auch die Henkel gut hin. Mit 50 cm klappt es nur, wenn du die Beutelteile quer legst."),

 "lavendel": dict(titel="Lavendelsäckchen", groesse="ca. 10 × 13 cm", stufe="Stufe 1", bogen=[dict(teile=[
    teil("Säckchen", ["1 × im Stoffbruch zuschneiden", "Seiten: " + NZ], rechteck(120, 150),
         naht=[[(10, 0), (10, 150)], [(110, 0), (110, 150)]],
         knick=[([(0, 10), (120, 10)], "erst 1 cm umbügeln"), ([(0, 20), (120, 20)], "dann noch einmal 1 cm")],
         bruch=((0, 150), (120, 150)))])],
    plan=dict(b=18, l=34, rest="Stoffrest", teile=[("Säckchen", 3, 2, 12, 30, "h")]),
    liste=[("Säckchen", "1 ×", "12 × 30 cm", "Schnittteil im Stoffbruch"), ("Satinband", "1 ×", "30 cm", "abmessen")],
    tipp="Stoffbruch heißt: Falte den Stoff einmal und lege die Papierkante mit den Pfeilen genau an die Falte. Nach dem Schneiden klappst du ihn auf und hast den ganzen Streifen."),

 "geschenkbeutel": dict(titel="Geschenkbeutel mit Kordel", groesse="ca. 20 × 25 cm", stufe="Stufe 1", bogen=[dict(quer=True, teile=[
    teil("Geschenkbeutel", ["1 × im Stoffbruch zuschneiden", "Seiten: " + NZ], rechteck(220, 290), faden="h",
         naht=[[(10, 50), (10, 290)], [(210, 50), (210, 290)]],
         knick=[([(0, 10), (220, 10)], "erst 1 cm umbügeln"), ([(0, 40), (220, 40)], "dann noch einmal 3 cm (Tunnel für die Kordel)")],
         marke=[((0, 50), (1, 0)), ((220, 50), (-1, 0))],
         text=[(110, 54, "Seitennaht: von unten bis zu diesen Strichen nähen, darüber offen lassen", "S", 8.5, INK)],
         bruch=((0, 290), (220, 290)))])],
    plan=dict(b=140, l=25, teile=[("Geschenkbeutel", 2, 1.5, 58, 22, "v")]),
    liste=[("Geschenkbeutel", "1 ×", "22 × 58 cm", "Schnittteil im Stoffbruch"), ("Kordel oder Band", "1 ×", "70 cm", "abmessen")],
    tipp="Stoffbruch heißt: Falte den Stoff einmal und lege die Papierkante mit den Pfeilen genau an die Falte. Die Falte wird der Boden vom Beutel."),

 "tischlaeufer": dict(titel="Tischläufer", groesse="40 × 140 cm", stufe="Stufe 1", ecke=True,
    plan=dict(b=140, l=150, teile=[("Tischläufer", 2, 2, 46, 146)]),
    liste=[("Tischläufer", "1 ×", "46 × 146 cm", "mit Lineal auf den Stoff zeichnen")],
    tipp="Der Tischläufer ist ein einziges langes Rechteck. Als Papierschnitt wären das 18 Seiten, deshalb zeichnest du es direkt auf den Stoff. Für saubere Ecken gibt es auf Seite 3 eine Schablone."),

 "hotelkissen": dict(titel="Kissen mit Hotelverschluss", groesse="40 × 40 cm", stufe="Stufe 2", bogen=[dict(teile=[
    teil("Vorderteil und Rückteil", ["Vorderteil: 1 × ganze Fläche (42 × 42 cm)", "Rückteil: 2 × nur bis zur blauen Linie (42 × 30 cm)", NZ], rechteck(420, 420),
         naht=[[(10, 10), (410, 10), (410, 410), (10, 410), (10, 10)]],
         knick=[([(0, 300), (420, 300)], "RÜCKTEIL ENDET HIER: Papier nach dem Vorderteil hier abschneiden"),
                ([(0, 290), (420, 290)], None), ([(0, 270), (420, 270)], "Nur Rückteil: erst 1 cm, dann 2 cm umbügeln")],
         mitte=(210, 160), stark=[0])])],
    plan=dict(b=140, l=50, teile=[("Vorderteil", 2, 2, 42, 42), ("Rückteil", 46, 2, 42, 30), ("Rückteil", 90, 2, 42, 30)]),
    liste=[("Vorderteil", "1 ×", "42 × 42 cm", "Schnittteil, ganze Fläche"), ("Rückteil", "2 ×", "42 × 30 cm", "Schnittteil bis zur blauen Linie")],
    tipp="Ein Papierteil reicht für alles: Schneide zuerst das Vorderteil zu. Kürze dann das Papier an der dicken blauen Linie und schneide damit die beiden Rückteile zu."),

 "schuerze": dict(titel="Latzschürze", groesse="ca. 68 × 84 cm", stufe="Stufe 2", bogen=[dict(teile=[
    teil("Schürze", ["1 × im Stoffbruch zuschneiden", "2 cm Saum sind drin"], HALB, bruch=((0, 0), (0, 880)),
         knick=SAUM, mitte=(190, 760),
         kasten=[((0, 450, 125, 180), "Hier kommt die Tasche hin"), ((124, 20, 15, 26), "Nackenband"), ((314, 308, 26, 15), "Taillenband")],
         text=[(280, 392, "Saum: erst 1 cm, dann noch einmal 1 cm umbügeln", "S", 8.5, BLUE), (280, 397, "(mit Overlock nur 1 cm)", "S", 8.5, BLUE)])]),
    dict(teile=[teil("Tasche", ["1 × zuschneiden", "Saum ist drin"], rechteck(270, 220),
         knick=[([(0, 10), (270, 10)], "erst 1 cm umbügeln"), ([(0, 30), (270, 30)], "dann noch einmal 2 cm umbügeln"),
                ([(10, 30), (10, 210), (260, 210), (260, 30)], None)],
         text=[(135, 203, "Seiten und Unterkante: 1 cm umbügeln", "S", 8.5, BLUE)], mitte=(90, 95))])],
    plan=dict(b=140, l=100, teile=[("Schürze", 2, 2, 72, 88, "schuerze"), ("Taillenband", 77, 2, 6, 80), ("Taillenband", 85, 2, 6, 80), ("Nackenband", 93, 2, 6, 65), ("Tasche", 102, 2, 27, 22)]),
    liste=[("Schürze", "1 ×", "72 × 88 cm", "Schnittteil im Stoffbruch"), ("Tasche", "1 ×", "27 × 22 cm", "Schnittteil"),
           ("Nackenband", "1 ×", "65 × 6 cm", "mit Lineal auf den Stoff zeichnen"), ("Taillenband", "2 ×", "80 × 6 cm", "mit Lineal auf den Stoff zeichnen")],
    tipp="Stoffbruch heißt: Falte den Stoff einmal und lege die Papierkante mit den Pfeilen genau an die Falte. Nach dem Schneiden klappst du ihn auf und hast die ganze Schürze. Tasche und Bänder schneidest du danach aus dem Rest."),

 "scrunchie": dict(titel="Scrunchie", groesse="Einheitsgröße", stufe="Stufe 2", bogen=[dict(teile=[
    teil("Scrunchie", ["1 × im Stoffbruch", "zuschneiden", NZ], rechteck(100, 275), y0=1,
         naht=[[(10, 0), (10, 275)], [(90, 0), (90, 275)]],
         knick=[([(50, 0), (50, 92)], None), ([(50, 168), (50, 262)], None), ([(0, 10), (100, 10)], None)], mitte=(50, 130),
         text=[(50, 17, "1 cm einschlagen (ein Ende)", "S", 7.5, BLUE), (50, 60, "Hier längs falten", "S", 8.5, BLUE)],
         bruch=((0, 275), (100, 275)))], gummi=True)],
    plan=dict(b=60, l=14, rest="Stoffrest", teile=[("Scrunchie", 2, 2, 55, 10, "v")]),
    liste=[("Scrunchie", "1 ×", "10 × 55 cm", "Schnittteil im Stoffbruch"), ("Gummiband", "1 ×", "20 cm", "an der Messlinie auf Seite 3 abmessen")],
    tipp="Stoffbruch heißt: Falte den Stoff einmal und lege die Papierkante mit den Pfeilen genau an die Falte. Nach dem Schneiden klappst du ihn auf und hast den ganzen Streifen."),

 "einkaufstasche": dict(titel="Einkaufstasche mit Boden", groesse="ca. 36 × 40 × 10 cm", stufe="Stufe 2", bogen=[dict(teile=[
    teil("Tasche", ["2 × zuschneiden", NZ], rechteck(480, 500),
         naht=[[(10, 0), (10, 490), (470, 490), (470, 0)]],
         knick=[([(0, 10), (480, 10)], "erst 1 cm umbügeln"), ([(0, 40), (480, 40)], "dann noch einmal 3 cm umbügeln")] + boden(480, 500),
         kasten=henkel(480), text=ecktext(480, 500))])],
    plan=dict(b=140, l=70, teile=[("Tasche", 2, 1, 48, 50), ("Tasche", 52, 1, 48, 50), ("Henkel", 2, 52, 70, 8), ("Henkel", 2, 61, 70, 8)]),
    liste=[("Tasche", "2 ×", "48 × 50 cm", "Schnittteil"), ("Henkel", "2 ×", "8 × 70 cm", "mit Lineal auf den Stoff zeichnen")],
    tipp="Plane 70 cm Stoff ein, dann passen auch die Henkel gut hin. Mit 60 cm passen sie nur ganz knapp nebeneinander."),

 "utensilo": dict(titel="Utensilo", groesse="ca. 20 × 10 × 15 cm", stufe="Stufe 2", bogen=[dict(teile=[
    teil("Utensilo", ["2 × Außenstoff und 2 × Futterstoff zuschneiden", "Bügelvlies: 2 × entlang der rosa Linie (30 × 24 cm)", NZ], rechteck(320, 260),
         naht=[[(10, 10), (310, 10), (310, 250), (10, 250), (10, 10)]],
         knick=[([(0, 50), (320, 50)], "Rand zum Schluss hier umkrempeln")] + boden(320, 260), mitte=(100, 105),
         **{**wendeoeffnung(320, 260, 80, " (nur im Futter)"), "text": [(160, 243, "Nur im Futter: 8 cm Wendeöffnung zwischen den Strichen", "S", 8.5, INK),
            ] + ecktext(320, 260)})])],
    plan=dict(b=140, l=30, name="Außenstoff (Futterstoff genauso)", teile=[("Außen", 2, 2, 32, 26), ("Außen", 36, 2, 32, 26)]),
    liste=[("Außen", "2 ×", "32 × 26 cm", "Schnittteil"), ("Futter", "2 ×", "32 × 26 cm", "Schnittteil"), ("Bügelvlies", "2 ×", "30 × 24 cm", "Schnittteil, rosa Linie")],
    tipp="Schneide zuerst Außenstoff und Futter zu. Kürze danach das Papier an der rosa Linie, dann hast du die Vorlage für das Bügelvlies."),

 "kosmetik": dict(titel="Kosmetiktasche mit Reißverschluss", groesse="ca. 23 × 16 cm", stufe="Stufe 4", bogen=[dict(quer=True, teile=[
    teil("Kosmetiktasche", ["2 × Außenstoff und 2 × Futterstoff zuschneiden", NZ], rechteck(250, 180),
         naht=[[(10, 0), (10, 170), (240, 170), (240, 0)]], mitte=(125, 80),
         text=[(125, 9, "Oberkante: hier kommt der Reißverschluss an", "B", 9.5, INK), (125, 163, "Nur im Futter: 10 cm Wendeöffnung zwischen den Strichen", "S", 8.5, INK)],
         marke=[((75, 180), (0, -1)), ((175, 180), (0, -1))])])],
    plan=dict(b=140, l=25, name="Außenstoff (Futterstoff genauso)", teile=[("Außen", 2, 2, 25, 18), ("Außen", 29, 2, 25, 18)]),
    liste=[("Außen", "2 ×", "25 × 18 cm", "Schnittteil"), ("Futter", "2 ×", "25 × 18 cm", "Schnittteil"), ("Reißverschluss", "1 ×", "25 cm", "kaufen, nicht teilbar")],
    tipp="Alle vier Teile haben dieselbe Form. Schneide sie mit demselben Papierteil zu."),

 "eule": dict(titel="Eulen-Körnerkissen", groesse="ca. 19 × 26 cm", stufe="Stufe 2", krumm=True, bogen=[dict(quer=True, teile=[teil_eule()])],
    plan=dict(b=140, l=30, teile=[("Eule", 2, .9, 21.1, 28.1, "form", teil_eule()["umriss"]), ("Eule", 26, .9, 21.1, 28.1, "form", teil_eule()["umriss"])]),
    liste=[("Eule", "2 ×", "nach Schnittteil", "ca. 21 × 28 cm mit Nahtzugabe")],
    tipp="Nimm Baumwolle ohne Kunstfaser, denn das Kissen wird erwärmt. Lege das Papierteil zweimal nebeneinander auf den Stoff. Die Ohren zeigen beide Male nach oben."),

 "laetzchen": dict(titel="Lätzchen", groesse="Baby, ca. 22 × 35 cm", stufe="Stufe 3", krumm=True, bogen=[dict(teile=[teil_latz()])],
    plan=dict(b=30, l=40, rest="Stoffrest", name="Je ein Stoffrest aus Baumwolle und Frottee reicht", teile=[("Lätzchen", 3, 1.5, 24, 37.05, "form", zugabe(LATZ), True)]),
    liste=[("Lätzchen", "1 ×", "nach Schnittteil", "Baumwolle, im Stoffbruch"), ("Lätzchen", "1 ×", "nach Schnittteil", "Frottee oder Molton, im Stoffbruch"), ("Druckknopf", "1 ×", "", "oder 3 cm Klettband")],
    tipp="Stoffbruch heißt: Falte den Stoff einmal und lege die gerade Papierkante mit den Pfeilen genau an die Falte. Nach dem Schneiden klappst du ihn auf und hast das ganze Lätzchen."),

 "wal": dict(titel="Kuschelwal", groesse="ca. 34 cm lang", stufe="Stufe 3", krumm=True, bogen=[dict(teile=[W_KOERPER]), dict(quer=True, teile=[W_BAUCH, W_FLOSSE])],
    plan=dict(b=140, l=40, name="Hauptstoff (der Bauch kommt aus dem Kontraststoff)", teile=[("Körper", 2, 2, 35.5, 19.7, "form", W_KOERPER["umriss"]), ("Körper", 40, 2, 35.5, 19.7, "form", [(355 - x, y) for x, y in W_KOERPER["umriss"]])]
        + [("Flosse", 79 + 13 * (i % 2), 2 + 9 * (i // 2), 10.5, 6.6, "form", W_FLOSSE["umriss"] if i < 2 else [(-x, y) for x, y in W_FLOSSE["umriss"]]) for i in range(4)]),
    liste=[("Walkörper", "2 ×", "nach Schnittteil", "einmal normal, einmal gespiegelt"), ("Flosse", "4 ×", "nach Schnittteil", "zweimal normal, zweimal gespiegelt"), ("Bauch", "1 ×", "nach Schnittteil", "aus 15 cm Kontraststoff")],
    tipp="Gespiegelt heißt: Drehe das Papierteil um, sodass die Schrift unten liegt, und schneide es noch einmal zu. So bekommst du eine linke und eine rechte Seite."),

 "neck": dict(titel="Neckholder-Top zum Binden", groesse="nach deinem Brustumfang", stufe="Stufe 2", neck=True,
    plan=dict(b=140, l=60, beispiel=88, teile=[("Dreieck", 2, 2, 25, 26.5, "dreieck"), ("Dreieck", 28, 2, 25, 26.5, "dreieck"), ("Dreieck", 54, 2, 25, 26.5, "dreieck"),
        ("Dreieck", 80, 2, 25, 26.5, "dreieck"), ("Unterband, Hälfte 1", 2, 31, 85, 6), ("Unterband, Hälfte 2", 2, 38, 85, 6), ("Nackenband", 88, 31, 50, 5), ("Nackenband", 88, 38, 50, 5)]),
    liste=[("Dreieck", "4 ×", "deine Größenlinie", "Schnittteil"), ("Unterband", "2 ×", "siehe Tabelle", "mit Lineal, zusammennähen"), ("Nackenband", "2 ×", "50 × 5 cm", "mit Lineal auf den Stoff zeichnen")],
    tipp=None),
}
GROESSEN = list(range(76, 129, 4))
neck_b = lambda br: br / 4 + 3          # Formeln wie in der App (Schnitt nach Maß)
neck_h = lambda br: br / 4 + 4.5
neck_band = lambda br: (br + 80) / 2 + 1  # halbes Unterband inkl. 1 cm Naht in der Mitte

# ---------------------------------------------------------------- Bilder (wie in der App)
ST = 'fill="#ffffff" stroke="#1f6b57" stroke-width="2"'
DS = 'fill="none" stroke="#d9466c" stroke-width="1.5" stroke-dasharray="4 3"'
BILD = {
 "kissen": f'<svg viewBox="0 0 120 120"><rect x="10" y="10" width="100" height="100" rx="4" {ST}/><rect x="18" y="18" width="84" height="84" {DS}/></svg>',
 "jute": f'<svg viewBox="0 0 120 140"><rect x="10" y="40" width="100" height="95" rx="4" {ST}/><path d="M10 52h100" {DS}/><path d="M32 42 V14 Q60 -4 88 14 V42" fill="none" stroke="#1f6b57" stroke-width="5"/></svg>',
 "utensilo": f'<svg viewBox="0 0 130 120"><path d="M15 30h100l-6 82H21z" {ST}/><path d="M12 22h106v18H12z" fill="#fff0c9" stroke="#1f6b57" stroke-width="2"/><path d="M21 100h88" {DS}/></svg>',
 "kosmetik": f'<svg viewBox="0 0 140 100"><rect x="10" y="20" width="120" height="70" rx="10" {ST}/><path d="M18 30h104" stroke="#16302b" stroke-width="3" stroke-dasharray="2 2"/><rect x="100" y="24" width="10" height="16" rx="2" fill="#d9466c"/></svg>',
 "lavendel": f'<svg viewBox="0 0 100 130"><path d="M20 40 Q50 30 80 40 L80 120 H20z" {ST}/><path d="M28 44 Q50 52 72 44" fill="none" stroke="#d9466c" stroke-width="3"/><path d="M50 48 l-14 -12 M50 48 l14 -12" stroke="#d9466c" stroke-width="3"/><circle cx="40" cy="80" r="3" fill="#b9b5f0"/><circle cx="58" cy="94" r="3" fill="#b9b5f0"/></svg>',
 "geschenkbeutel": f'<svg viewBox="0 0 110 130"><rect x="15" y="15" width="80" height="105" rx="4" {ST}/><path d="M15 32h80" {DS}/><path d="M95 24 Q108 34 100 52 M100 52 l-6 8 M100 52 l6 8" fill="none" stroke="#d9466c" stroke-width="2.5"/></svg>',
 "tischlaeufer": f'<svg viewBox="0 0 200 80"><rect x="6" y="14" width="188" height="52" rx="3" {ST}/><rect x="12" y="20" width="176" height="40" {DS}/></svg>',
 "hotelkissen": f'<svg viewBox="0 0 120 120"><rect x="10" y="10" width="100" height="100" rx="4" {ST}/><path d="M10 52h100M10 68h100" fill="none" stroke="#d9466c" stroke-width="2"/></svg>',
 "scrunchie": '<svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="38" fill="none" stroke="#fde2e8" stroke-width="26"/><circle cx="60" cy="60" r="38" fill="none" stroke="#1f6b57" stroke-width="2" stroke-dasharray="6 5"/></svg>',
 "einkaufstasche": f'<svg viewBox="0 0 130 140"><path d="M14 44h102l-8 90H22z" {ST}/><path d="M14 56h102" {DS}/><path d="M36 46 V16 Q65 -2 94 16 V46" fill="none" stroke="#1f6b57" stroke-width="5"/></svg>',
 "schuerze": f'<svg viewBox="-8 0 136 140"><path d="M42 20h36v8l30 34v68H12V62l30-34z" {ST}/><path d="M42 20 Q60 0 78 20" fill="none" stroke="#d9466c" stroke-width="3"/><path d="M12 64 L-2 74M108 64 L122 74" stroke="#d9466c" stroke-width="3"/><rect x="45" y="80" width="30" height="24" {DS}/></svg>',
 "neck": f'<svg viewBox="0 0 160 120"><path d="M20 100 L45 25 L70 100z" {ST}/><path d="M90 100 L115 25 L140 100z" {ST}/><path d="M24 90h42M94 90h42" {DS}/><path d="M2 100h156" stroke="#d9466c" stroke-width="3"/><path d="M45 25 Q60 0 80 6 Q100 0 115 25" fill="none" stroke="#d9466c" stroke-width="3"/></svg>',
}


def _d(pts, zu=True): return "M" + " L".join(f"{a:.1f} {b:.1f}" for a, b in pts) + ("Z" if zu else "")


BILD["eule"] = f'<svg viewBox="-6 -6 212 274"><path d="{_d(EULE)}" fill="#ffffff" stroke="#1f6b57" stroke-width="4"/><circle cx="68" cy="98" r="17" fill="#fff0c9" stroke="#1f6b57" stroke-width="3"/><circle cx="132" cy="98" r="17" fill="#fff0c9" stroke="#1f6b57" stroke-width="3"/><circle cx="68" cy="98" r="6" fill="#16302b"/><circle cx="132" cy="98" r="6" fill="#16302b"/><path d="M91 118 L109 118 L100 134Z" fill="#d9466c"/></svg>'
BILD["laetzchen"] = f'<svg viewBox="-6 -62 232 370"><path d="{_d(LATZ)}" fill="#ffffff" stroke="#1f6b57" stroke-width="5"/><circle cx="44" cy="-31" r="7" fill="#d9466c"/><circle cx="176" cy="-31" r="7" fill="#d9466c"/></svg>'
BILD["wal"] = (f'<svg viewBox="-6 0 350 196"><path d="{_d(WAL)}" fill="#ffffff" stroke="#1f6b57" stroke-width="5"/><path d="{_d(WAL_UNTEN + [(180, 150), (90, 152), (20, 138)])}" fill="#fde2e8" stroke="#1f6b57" stroke-width="3"/>'
    f'<path d="{_d([(110 + y * 1.1, 128 + x * .75) for x, y in FLOSSE])}" fill="#ffffff" stroke="#1f6b57" stroke-width="4"/><circle cx="52" cy="98" r="6" fill="#16302b"/></svg>')


def app_bild(pid):
    """Vorschaubild der Schnittteile für PIECES in index.html (Farben als CSS-Variablen)."""
    g, y, br = [], 8, 0
    for b in SCHNITTE[pid]["bogen"]:
        for t in b["teile"]:
            xs, ys = [p[0] for p in t["umriss"]], [p[1] for p in t["umriss"]]; dx, dy = 8 - min(xs), y - min(ys); v = lambda q: schieb(q, dx, dy)
            g.append(f'<path d="{_d(v(t["umriss"]))}" fill="var(--card)" stroke="var(--deep)" stroke-width="2"/>')
            for n in t["naht"]: g.append(f'<path d="{_d(v(n), False)}" fill="none" stroke="var(--rose)" stroke-width="1.5" stroke-dasharray="6 4"/>')
            for n in t["blau"]: g.append(f'<path d="{_d(v(n), False)}" fill="none" stroke="#2f7fd1" stroke-width="4"/>')
            for (a, c), (vx, vy), *l in t["marke"]: g.append(f'<path d="{_d(v([(a, c), (a + vx * (l or [14])[0], c + vy * (l or [14])[0])]), False)}" stroke="var(--ink)" stroke-width="2.5"/>')
            tx = [(x, yy, z, 12) for x, yy, z, f, *_ in t["text"] if z in ("A", "B", "Flosse")] + [(*(t["mitte"]), t["name"], 14)]
            for x, yy, z, sz in tx: g.append(f'<text x="{x + dx:.0f}" y="{yy + dy + 4:.0f}" text-anchor="middle" font-size="{sz}" font-weight="700" fill="var(--ink)">{z}</text>')
            y += max(ys) - min(ys) + 20; br = max(br, max(xs) - min(xs))
    return f'<svg viewBox="-20 -20 {br + 56:.0f} {y + 28:.0f}" role="img" aria-label="Schnittteile {SCHNITTE[pid]["titel"]}">' + "".join(g) + "</svg>"


# ---------------------------------------------------------------- PDF
class Pdf:
    def __init__(s, pid, d, ziel):
        s.pid, s.d = pid, d
        s.c = canvas.Canvas(str(ziel), pagesize=(210 * MM, 297 * MM))
        s.c.setTitle(f"Nahtklar Schnitt: {d['titel']}"); s.c.setAuthor("Nahtklar"); s.c.setSubject("Schnittmuster zum Ausdrucken, A4, 100 %")
        s.H = 297; s.nr = 1
        s.boegen = [Bogen(b) for b in d.get("bogen", [])]
        if d.get("neck"): s.boegen = [NeckBogen()]
        n = 3; bu = 10 if pid == "wal" else 0
        for b in s.boegen:
            b.buchst = bu; n = b.nummern(n)
            bu += sum((q, k + 1) in b.nr for q, k in b.nr) + sum((q + 1, k) in b.nr for q, k in b.nr)
        s.seiten = n - 1 + (1 if d.get("ecke") else 0)

    # Grundfunktionen, y von oben in mm
    def y(s, v): return (s.H - v) * MM

    def t(s, x, y, text, font="R", size=10, col=INK, anchor="l"):
        s.c.setFillColor(col); s.c.setFont(font, size)
        {"l": s.c.drawString, "c": s.c.drawCentredString, "r": s.c.drawRightString}[anchor](x * MM, s.y(y), text)

    def p(s, x, y, w, text, size=10, lead=None, col=INK, font="R"):
        para = Paragraph(text, ParagraphStyle("p", fontName=font, fontSize=size, leading=lead or size * 1.38, textColor=col, alignment=TA_LEFT))
        _, h = para.wrap(w * MM, 1000 * MM); para.drawOn(s.c, x * MM, s.y(y) - h)
        return y + h / MM

    def rect(s, x, y, w, h, fill=None, stroke=None, lw=1, r=0, dash=None):
        c = s.c
        if fill: c.setFillColor(fill)
        if stroke: c.setStrokeColor(stroke); c.setLineWidth(lw)
        c.setDash(list(dash)) if dash else c.setDash()
        (c.roundRect if r else c.rect)(x * MM, s.y(y + h), w * MM, h * MM, *([r * MM] if r else []), stroke=1 if stroke else 0, fill=1 if fill else 0)
        c.setDash()

    def line(s, pts, col=INK, lw=1, dash=None, close=False, fill=None):
        c = s.c; c.setStrokeColor(col); c.setLineWidth(lw)
        c.setDash(list(dash)) if dash else c.setDash()
        if fill: c.setFillColor(fill)
        q = c.beginPath(); q.moveTo(pts[0][0] * MM, s.y(pts[0][1]))
        for a, b in pts[1:]: q.lineTo(a * MM, s.y(b))
        if close: q.close()
        c.drawPath(q, stroke=1, fill=1 if fill else 0); c.setDash()

    def kopf(s, titel, unter):
        s.rect(0, 0, 210, 34, fill=MINT)
        s.c.saveState(); q = s.c.beginPath(); q.circle(24.5 * MM, s.y(17), 9.7 * MM); s.c.clipPath(q, stroke=0)
        s.c.drawImage(str(finde("logo/app-icon-512.png")), 14 * MM, s.y(27.5), 21 * MM, 21 * MM); s.c.restoreState()
        s.t(40, 15.5, "Nahtklar", "H", 12, DEEP)
        size = 21
        while tw(titel, "H", size) > 155: size -= 0.5
        s.t(40, 23.5, titel, "H", size)
        s.t(40, 29.5, unter, "S", 10, SOFT)

    def fuss(s, text):
        s.t(12, s.H - 5, text, "R", 7.5, SOFT)

    def seite_ende(s):
        s.c.showPage(); s.nr += 1

    # ---- Seite 1
    def deckblatt(s):
        d = s.d; s.kopf(d["titel"], f"{d['groesse']} · {d['stufe']} · Schnittmuster zum Ausdrucken")
        s.t(14, 47, "So druckst du den Schnitt", "h", 14)
        kleben = any(len(b.nr) > 1 for b in s.boegen)
        sch = ["Drucke zuerst nur diese Seite auf A4. Wähle im Druckfenster <b>„Tatsächliche Größe“ oder 100 %</b>, nicht „An Seite anpassen“.",
               "Miss das Kontrollquadrat mit dem Lineal nach. Es muss genau <b>5 × 5 cm</b> groß sein. Passt es, druckst du die anderen Seiten."]
        if kleben:
            sch += ["Schneide bei den Schnittseiten den linken und den oberen Rand an der <b>gestrichelten grauen Linie</b> ab, wo eine eingezeichnet ist.",
                    "Lege die Seiten nach dem Klebeplan aneinander. Die <b>Buchstaben in den Kreisen</b> liegen dann genau übereinander. Klebe alles fest."]
        if d.get("neck"): sch += ["Miss deinen Brustumfang und schneide das Papierdreieck auf <b>deiner Größenlinie</b> aus. Nahtzugabe und Tunnel sind schon drin."]
        elif d.get("ecke"): sch += ["Zeichne den Tischläufer nach dem Zuschneideplan auf den Stoff. Die Eckenschablone schneidest du aus und benutzt sie beim Säumen."]
        elif s.pid == "schuerze": sch += ["Schneide die Papierteile auf der <b>durchgezogenen Linie</b> aus. Der Saum ist schon drin, du musst nichts mehr dazurechnen."]
        else: sch += ["Schneide " + ("die Papierteile" if len(s.boegen) > 1 else "das Papierteil") + " auf der <b>durchgezogenen Linie</b> aus. Die Nahtzugabe ist schon drin, du musst nichts mehr dazurechnen."]
        y = 52
        for i, x in enumerate(sch, 1):
            s.c.setFillColor(DEEP); s.c.circle(17.5 * MM, s.y(y + 3.2), 3 * MM, stroke=0, fill=1)
            s.t(17.5, y + 4.4, str(i), "B", 9.5, CARD, "c")
            y = max(s.p(24, y, 112, x, 10), y + 8) + 2.6
        # Bild
        s.rect(146, 42, 50, 58, fill=MINTL, r=4)
        g = svg2rlg(io.BytesIO(BILD[s.pid].replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ').encode()))
        k = min(42 * MM / g.width, 42 * MM / g.height); g.scale(k, k)
        renderPDF.draw(g, s.c, 171 * MM - g.width * k / 2, s.y(67) - g.height * k / 2)
        s.t(171, 96, "So sieht es fertig aus", "S", 8, SOFT, "c")
        # Kontrollquadrat
        y0 = 142
        s.t(14, y0, "Kontrollquadrat", "h", 14)
        s.rect(14, y0 + 5, 50, 50, stroke=INK, lw=1)
        for i in range(1, 5):
            s.line([(14 + 10 * i, y0 + 5), (14 + 10 * i, y0 + 8)], lw=.6); s.line([(14, y0 + 5 + 10 * i), (17, y0 + 5 + 10 * i)], lw=.6)
        s.t(39, y0 + 29, "5 × 5 cm", "B", 13, INK, "c"); s.t(39, y0 + 35, "Bitte nachmessen", "R", 8.5, SOFT, "c")
        # Klebeplan
        if s.boegen and kleben:
            s.t(78, y0, "Klebeplan", "h", 14)
            tot = sum(b.W for b in s.boegen) + 25 * (len(s.boegen) - 1); hoch = max(b.H for b in s.boegen)
            k = min(118 / tot, 82 / hoch); x = 78
            for b in s.boegen:
                b.mini(s, x, y0 + 5, k); x += (b.W + 25) * k
            s.t(78, y0 + 5 + hoch * k + 6, "Die Zahlen sind die Seitenzahlen.", "R", 8.5, SOFT)
        else:
            s.t(78, y0, "Kein Kleben nötig", "h", 14)
            s.p(78, y0 + 4, 110, "Die Vorlage passt auf eine einzige A4-Seite." if s.boegen else "Du brauchst nur diese drei Seiten.", 10)
        # Legende
        y = 243
        nutzt = lambda k: any(t[k] for b in s.boegen for t in b.teile)
        leg = [("schnitt", "Schnittlinie: hier ausschneiden")] if not d.get("neck") else [("schnitt", "Größenlinie, Schnittlinie"), ("groesse", "Größenlinie, Schnittlinie")]
        if nutzt("naht"): leg += [("naht", "Nählinie, 1 cm vom Rand")]
        if nutzt("knick") or d.get("neck") or d.get("ecke"): leg += [("knick", "Umbügeln oder Markierung")]
        if nutzt("bruch"): leg += [("bruch", "Stoffbruch: Faltkante vom Stoff")]
        if s.pid == "wal": leg += [("bauch", "Hier kommt der Bauch dran")]
        if s.boegen: leg += [("faden", "Fadenlauf: parallel zur Webkante")]
        s.rect(14, y - 6, 182, 16 + 7 * ((len(leg) + 1) // 2), fill=MINTL, r=4); s.t(20, y + 1, "Das bedeuten die Linien", "h", 11)
        for i, (art, txt) in enumerate(leg):
            x, yy = 20 + 88 * (i % 2), y + 9 + 7 * (i // 2)
            if art == "faden": pfeil(s, x, yy - 1.2, x + 14, yy - 1.2)
            else: s.line([(x, yy - 1.2), (x + 14, yy - 1.2)], **STIL[art])
            s.t(x + 18, yy, txt, "R", 9.5)
        s.t(14, 280, "Die Nähanleitung mit Videos findest du auf nahtklar.de.", "S", 9, SOFT)
        s.fuss(f"nahtklar.de · {d['titel']} · Seite 1 von {s.seiten}"); s.seite_ende()

    # ---- Seite 2
    def plan(s):
        d, pl = s.d, s.d["plan"]; s.kopf("Zuschneideplan", f"{d['titel']} · {d['groesse']}")
        rest = pl.get("rest"); b, l = pl["b"], pl["l"]
        if d.get("neck"): name = "So liegt es auf dem Stoff (Beispiel: Brustumfang 88 cm)"
        else: name = pl.get("name") or ("Ein Stoffrest reicht" if rest else ("So liegen die Teile auf dem Stoff" if len(pl["teile"]) > 1 else "So liegt das Teil auf dem Stoff"))
        s.t(14, 46, name, "h", 13)
        x0, y0 = 24, 56; k = min(166 / b, (150 if l > 100 else 116) / l, 4.2)
        s.rect(x0, y0, b * k, l * k, fill=MINT, stroke=DEEP, lw=.8)
        def mass(txt, x1, y1, x2, y2):
            pfeil(s, x1, y1, x2, y2, SOFT, .7)
            if y1 == y2: s.t((x1 + x2) / 2, y1 - 1.5, txt, "S", 9, SOFT, "c")
            else:
                s.c.saveState(); s.c.translate((x1 - 1.5) * MM, s.y((y1 + y2) / 2)); s.c.rotate(90)
                s.c.setFont("S", 9); s.c.setFillColor(SOFT); s.c.drawCentredString(0, 0, txt); s.c.restoreState()
        mass(f"{'mindestens ' if rest else 'Stoffbreite '}{cm(b)} cm" if not rest else f"ca. {cm(b)} cm", x0, y0 - 3, x0 + b * k, y0 - 3)
        mass(f"{cm(l)} cm", x0 - 3, y0, x0 - 3, y0 + l * k)
        for tl in pl["teile"]:
            n, x, y, w, h = tl[:5]; art = tl[5] if len(tl) > 5 else None
            X, Y, W, Hh = x0 + x * k, y0 + y * k, w * k, h * k
            if art == "schuerze": pts = [(X + 21 * k, Y), (X + 51 * k, Y), (X + W, Y + 30 * k), (X + W, Y + Hh), (X, Y + Hh), (X, Y + 30 * k)]
            elif art == "form":
                f = tl[6]; fx, fy = min(a for a, _ in f), min(b_ for _, b_ in f); pts = [(X + (a - fx) / 10 * k, Y + (b_ - fy) / 10 * k) for a, b_ in f]
            elif art == "dreieck": pts = [(X + W / 2, Y), (X + W, Y + Hh), (X, Y + Hh)]
            else: pts = [(X, Y), (X + W, Y), (X + W, Y + Hh), (X, Y + Hh)]
            s.line(pts, DEEP, 1.1, close=True, fill=CARD)
            cx, cy = X + W / 2, Y + Hh / 2 + (Hh * .22 if art == "dreieck" else 0)
            m = next((z[2] for z in d["liste"] if z[0] == n and "×" in z[2]), f"{cm(w)} × {cm(h)} cm")
            br = {"schuerze": [(cx, Y), (cx, Y + Hh)], "v": [(cx, Y), (cx, Y + Hh)], "h": [(X, cy), (X + W, cy)]}.get(art)
            if art == "form" and len(tl) > 7: br = [(cx, Y + 14.05 * k), (cx, Y + Hh)]
            if br: s.line(br, **STIL["bruch"])
            sz = 9.5
            hoch = Hh > W * 1.6 and W < 24
            lang, kurz = (Hh, W) if hoch else (W, Hh)
            if art == "form": zeilen = [n]; hoch = False
            elif True: zeilen = [n, m] if kurz >= 11 and not (art in ("v",)) else [f"{n}: {m}"]
            while max(tw(z, "B", sz) for z in zeilen) > lang * (.62 if art == "dreieck" else .6 if art == "form" else .94) and sz > 5.5: sz -= .25
            if kurz < 11: sz = min(sz, kurz * MM * .62)
            s.c.saveState(); ox = 0
            if br and art in ("schuerze", "form"): ox = W * .25
            if br and art == "v":  # Text in die linke Hälfte
                zeilen = [n, m]; sz = min(8.5, sz + 2)
                while max(tw(z, "B", sz) for z in zeilen) > W * .46: sz -= .25
                ox = -W * .25
            oy = -Hh * .25 if art == "h" else 0
            s.c.translate((cx + ox) * MM, s.y(cy + oy))
            if hoch and art != "h": s.c.rotate(90)
            s.c.setFillColor(INK); lh = sz * 1.25; top = (len(zeilen) - 1) * lh / 2 - sz * .33
            if art == "schuerze": lh = 0
            for i, z in enumerate(zeilen):
                s.c.setFont("B" if i == 0 else "R", sz); 
                if art == "schuerze": s.c.drawCentredString(0, -i * sz * 1.25, z)
                else: s.c.drawCentredString(0, top - i * lh, z)
            s.c.restoreState()
        y = y0 + l * k + 5
        if not rest:
            pfeil(s, x0 + b * k + 5, y0 + 2, x0 + b * k + 5, y0 + min(l * k - 2, 40), INK, .9)
            s.c.saveState(); s.c.translate((x0 + b * k + 9) * MM, s.y(y0 + min(l * k, 42) / 2)); s.c.rotate(90)
            s.c.setFont("S", 8); s.c.setFillColor(INK); s.c.drawCentredString(0, 0, "Fadenlauf"); s.c.restoreState()
            s.t(x0, y, "Linke und rechte Kante = Webkante. Gerechnet mit 140 cm breitem Stoff. Ist deiner schmaler, miss vorher nach, ob alles passt.", "R", 8.5, SOFT)
            y += 4
        elif any(len(t) > 5 and (t[5] != "form" or len(t) > 7) for t in pl["teile"]):
            s.t(x0, y, "Die Strich-Punkt-Linie ist die Faltkante (Stoffbruch).", "R", 8.5, SOFT); y += 4
        # Liste
        y += 8; s.t(14, y, "Diese Teile brauchst du", "h", 13); y += 3
        sp = (14, 62, 80, 118)
        s.rect(14, y, 182, 7, fill=MINT)
        for x, h in zip(sp, ("Teil", "Anzahl", "Zuschneiden", "So geht es")): s.t(x + 2, y + 5, h, "B", 9.5)
        y += 7
        for z in d["liste"]:
            for x, w in zip(sp, z): s.t(x + 2, y + 5, w, "S" if x == 14 else "R", 9.5)
            y += 7; s.line([(14, y), (196, y)], LINE, .7)
        s.t(14, y + 5, "In den Schnittteilen ist die Nahtzugabe schon enthalten." if d.get("krumm") else "In allen Maßen sind Nahtzugabe und Saum schon enthalten.", "R", 8.5, SOFT); y += 11
        if d.get("neck"): s.neck_tabelle(y)
        else:
            tip = d["tipp"]; ohne = None if d.get("ecke") or d.get("krumm") else "<b>Ohne Drucker:</b> " + ("Die Teile sind gerade" if s.pid == "schuerze" else "Alle Teile sind Rechtecke") + ". Du kannst sie auch mit Lineal und Kreide in den Maßen oben direkt auf den Stoff zeichnen."
            hh = Paragraph(tip + (("<br/>" + ohne) if ohne else ""), ParagraphStyle("p", fontName="R", fontSize=10, leading=14.2)).wrap(170 * MM, 999 * MM)[1] / MM
            s.rect(14, y, 182, hh + 8, fill=HexColor("#fff0c9"), r=4)
            s.p(20, y + 3.4, 170, tip + (("<br/>" + ohne) if ohne else ""), 10, 14.2); y += hh + 8
        assert y < 284, (s.pid, "Zuschneideplan zu lang", y)
        s.fuss(f"nahtklar.de · {d['titel']} · Seite 2 von {s.seiten}"); s.seite_ende()

    def neck_tabelle(s, y):
        s.t(14, y + 1, "Deine Größe nach Brustumfang", "h", 13); y += 4
        sp = (0, 26, 54)
        n = (len(GROESSEN) + 1) // 2
        for sp0, teil_ in ((14, GROESSEN[:n]), (108, GROESSEN[n:])):
            yy = y; s.rect(sp0, yy, 88, 6, fill=MINT)
            for x, h in zip(sp, ("Brustumfang", "Dreieck B × H", "Unterband")): s.t(sp0 + x + 2, yy + 4.3, h, "B", 8.5)
            yy += 6
            for g in teil_:
                for x, w in zip(sp, (f"{g} cm", f"{cm(neck_b(g))} × {cm(neck_h(g))} cm", f"2 × {cm(neck_band(g))} × 6 cm")):
                    s.t(sp0 + x + 2, yy + 4, w, "B" if x == 0 else "R", 8.8)
                yy += 5.6; s.line([(sp0, yy), (sp0 + 88, yy)], LINE, .6)
        y += 6 + n * 5.6 + 4
        txt = ("<b>Zwischen zwei Größen</b> nimmst du die größere Linie. <b>Unterband:</b> Nähe die zwei Hälften an einer kurzen Seite mit 1 cm zusammen und bügle die Naht auseinander, "
               "weil das Band länger ist als der Stoff breit. <b>60 cm Stoff</b> reichen für alle Größen. Ab Brustumfang 120 legst du dafür jedes zweite Dreieck kopfüber.")
        hh = Paragraph(txt, ParagraphStyle("p", fontName="R", fontSize=9, leading=12.4)).wrap(172 * MM, 999 * MM)[1] / MM
        s.rect(14, y, 182, hh + 6, fill=HexColor("#fff0c9"), r=4); s.p(19, y + 2.4, 172, txt, 9, 12.4)
        assert y + hh + 6 < 288, y + hh + 6

    # ---- Eckenschablone Tischläufer
    def ecke(s):
        s.kopf("Eckenschablone", "Tischläufer · Originalgröße · für alle vier Ecken")
        x0, y0, L = 20, 48, 120
        rand = [(x0, y0 + L)] + [(x0 + i * 10, y0 + L + (3 if i % 2 else 0)) for i in range(1, 12)] + [(x0 + L, y0 + L)] + [(x0 + L + (3 if i % 2 else 0), y0 + L - i * 10) for i in range(1, 12)] + [(x0 + L, y0)]
        s.line([(x0, y0)] + rand, DEEP, 1.4, close=True)
        for v in (15, 30):
            s.line([(x0 + v, y0), (x0 + v, y0 + L)], **STIL["knick"]); s.line([(x0, y0 + v), (x0 + L, y0 + v)], **STIL["knick"])
        s.t(x0 + 66, y0 + 13, "1. Knick: 1,5 cm", "S", 8.5, BLUE); s.t(x0 + 66, y0 + 28, "2. Knick: 3 cm", "S", 8.5, BLUE)
        s.line([(x0 + 40, y0), (x0, y0 + 40)], DEEP, 2.2)
        s.line([(x0 + 60, y0), (x0, y0 + 60)], BLUE, 2.2, (5, 2, 1, 2))
        s.c.setFillColor(INK); s.c.circle((x0 + 30) * MM, s.y(y0 + 30), 1.1 * MM, stroke=0, fill=1)
        for nr, px, py, c in (("A", x0 + 20, y0 + 20, DEEP), ("B", x0 + 44, y0 + 16, BLUE)):
            s.c.setFillColor(CARD); s.c.setStrokeColor(c); s.c.setLineWidth(1.2); s.c.circle(px * MM, s.y(py), 3.4 * MM, stroke=1, fill=1); s.t(px, py + 1.3, nr, "B", 10, c, "c")
        s.t(x0 + 75, y0 + 62, "Hier in die Stoffecke legen", "B", 11, INK, "c"); s.t(x0 + 75, y0 + 68, "Linke Stoffseite liegt oben", "R", 9.5, SOFT, "c")
        s.t(x0 + 75, y0 + 82, "A = abschneiden", "S", 10, DEEP, "c"); s.t(x0 + 75, y0 + 89, "B = nach innen falten", "S", 10, BLUE, "c")
        y = y0 + L + 12; s.t(14, y, "So werden die Ecken flach und sauber", "h", 13); y += 4
        for i, x in enumerate(("Bügle alle vier Kanten wie in der Anleitung um: erst 1,5 cm, dann noch einmal 1,5 cm. Klappe die Ecken danach wieder auf. Die Knicke bleiben sichtbar.",
                "Lege die Schablone genau in die Stoffecke. Die blauen Linien liegen auf deinen Bügelknicken.",
                "Zeichne Linie A an und schneide die Stoffecke dort ab.",
                "Falte die Ecke an Linie B nach innen und bügle sie fest. Die Falte läuft genau durch den schwarzen Punkt.",
                "Klappe beide Kanten wieder zweimal um. Sie treffen sich jetzt in einer schrägen Linie. Stecke die Ecke fest und steppe alles rundherum ab."), 1):
            s.c.setFillColor(DEEP); s.c.circle(17.5 * MM, s.y(y + 3.2), 3 * MM, stroke=0, fill=1); s.t(17.5, y + 4.4, str(i), "B", 9.5, CARD, "c")
            y = max(s.p(24, y, 170, x, 10), y + 7) + 2.2
        s.fuss(f"nahtklar.de · {s.d['titel']} · Seite 3 von {s.seiten}"); s.seite_ende()

    def bauen(s):
        s.deckblatt(); s.plan()
        for b in s.boegen: b.drucken(s)
        if s.d.get("ecke"): s.ecke()
        s.c.save(); assert s.nr - 1 == s.seiten, (s.nr, s.seiten)
        return s.seiten


STIL = dict(bauch=dict(col=BLUE, lw=2.4), groesse=dict(col=INK, lw=1.1, dash=(6, 2.5)), schnitt=dict(col=DEEP, lw=1.5), naht=dict(col=ROSE, lw=1, dash=(5, 3)), knick=dict(col=BLUE, lw=.9, dash=(7, 2, 1.5, 2)), bruch=dict(col=INK, lw=1.4, dash=(10, 3, 2, 3)))


def pfeil(s, x1, y1, x2, y2, col=INK, lw=1, spitzen=2, g=2.2):
    s.line([(x1, y1), (x2, y2)], col, lw)
    a = math.atan2(y2 - y1, x2 - x1)
    for x, y, r in ((x2, y2, a),) + (((x1, y1, a + math.pi),) if spitzen == 2 else ()):
        s.line([(x, y), (x - g * math.cos(r - .42), y - g * math.sin(r - .42)), (x - g * math.cos(r + .42), y - g * math.sin(r + .42))], col, .3, close=True, fill=col)


class Bogen:
    """Ein zusammenhängender Bogen, der auf A4-Seiten verteilt wird."""
    def __init__(s, b):
        s.teile = b["teile"]; s.quer = b.get("quer", False); s.gummi = b.get("gummi")
        s.pw, s.ph = (277, 190) if s.quer else (190, 277)
        t = s.teile[0]; xs = [p[0] for q in s.teile for p in q["umriss"]]; ys = [p[1] for q in s.teile for p in q["umriss"]]
        w, h = max(xs), max(ys)
        s.cols = 1 if w <= s.pw else math.ceil((w + 2 - OV) / (s.pw - OV)); s.rows = 1 if h <= s.ph else math.ceil((h + 2 - OV) / (s.ph - OV))
        s.setzen(w, h, t.get("y0"))

    def nummern(s, n):
        """Seitenzahlen vergeben; Seiten, die nichts vom Teil zeigen, was nicht schon woanders steht, fallen weg."""
        form = unary_union([Polygon([(x + s.dx, y + s.dy) for x, y in t["umriss"]]) for t in s.teile])
        kachel = {(r, c): box(c * (s.pw - OV), r * (s.ph - OV), c * (s.pw - OV) + s.pw, r * (s.ph - OV) + s.ph) for r in range(s.rows) for c in range(s.cols)}
        for rc in list(kachel):
            rest = form
            for k, v in kachel.items():
                if k != rc: rest = rest.difference(v)
            if rest.area < 1: del kachel[rc]
        s.nr = {rc: n + i for i, rc in enumerate(kachel)}
        return n + len(s.nr)

    def setzen(s, w, h, y0=None):
        s.W = s.cols * (s.pw - OV) + OV; s.H = s.rows * (s.ph - OV) + OV
        s.w, s.h = w, h
        s.dx = (s.W - w) / 2 if s.cols == 1 and not s.gummi else min(4, (s.W - w) / 2)
        s.dy = y0 if y0 is not None else min(4, (s.H - h) / 2)

    def frei(s, x, halb, n, p):
        """Verschiebt Text so, dass er nicht auf einem Klebestreifen liegt."""
        best = None
        for k in range(n):
            a = k * (p - OV) + (OV + 1.5 if k else 0) + halb; b = k * (p - OV) + p - (OV + 1.5 if k < n - 1 else 0) - halb
            if a > b: continue
            q = min(max(x, a), b)
            if best is None or abs(q - x) < abs(best - x): best = q
        return x if best is None else best

    def mini(s, P, x, y, k):
        for t in s.teile: P.line([(x + (a + s.dx) * k, y + (b + s.dy) * k) for a, b in t["umriss"]], DEEP, .8, close=True, fill=MINT)
        s.mini_gitter(P, x, y, k)

    def mini_gitter(s, P, x, y, k):
        for (r, c), n in s.nr.items():
            a, b = c * (s.pw - OV), r * (s.ph - OV)
            P.rect(x + a * k, y + b * k, s.pw * k, s.ph * k, stroke=GREY, lw=.6)
        for (r, c), n in s.nr.items():
            a, b = x + (c * (s.pw - OV) + s.pw / 2) * k, y + (r * (s.ph - OV) + s.ph / 2) * k
            P.c.setFillColor(CARD); P.c.circle(a * MM, P.y(b), 4.6 * MM, stroke=0, fill=1); P.t(a, b + 1.9, str(n), "H", 15, INK, "c")

    def drucken(s, P):
        for (r, c), nr in s.nr.items():
            P.H = 210 if s.quer else 297
            P.c.setPageSize((297 * MM, 210 * MM) if s.quer else (210 * MM, 297 * MM))
            ox, oy = MARGIN - c * (s.pw - OV), MARGIN - r * (s.ph - OV)
            P.c.saveState(); q = P.c.beginPath(); q.rect((MARGIN - .4) * MM, (MARGIN - .4) * MM, (s.pw + .8) * MM, (s.ph + .8) * MM); P.c.clipPath(q, stroke=0)
            s.inhalt(P, ox, oy); s.kleben(P, ox, oy, r, c); P.c.restoreState()
            lage = f" · Reihe {r+1}, Spalte {c+1}" if len(s.nr) > 1 else ""
            P.fuss(f"nahtklar.de · {P.d['titel']} · Seite {nr} von {P.seiten}{lage}")
            P.seite_ende()
        P.H = 297; P.c.setPageSize((210 * MM, 297 * MM))

    def kleben(s, P, ox, oy, r, c):
        x0, y0 = MARGIN, MARGIN; x1, y1 = x0 + s.pw, y0 + s.ph
        links, oben, rechts, unten = (s.nr.get(k) for k in ((r, c - 1), (r - 1, c), (r, c + 1), (r + 1, c)))
        def senk(x, y, txt):
            P.c.saveState(); P.c.translate(x * MM, P.y(y)); P.c.rotate(90); P.c.setFont("R", 7); P.c.setFillColor(GREY); P.c.drawCentredString(0, 0, txt); P.c.restoreState()
        if links: P.line([(x0, y0), (x0, y1)], GREY, .8, (3, 2)); senk(x0 + 3.5, y0 + s.ph * .25, "an dieser Kante abschneiden")
        if oben: P.line([(x0, y0), (x1, y0)], GREY, .8, (3, 2)); P.t(x0 + s.pw * .25, y0 + 3.5, "an dieser Kante abschneiden", "R", 7, GREY, "c")
        if rechts: P.line([(x1 - OV, y0), (x1 - OV, y1)], GREY, .5); senk(x1 - 4, y0 + s.ph * .75, f"Seite {rechts} bis zu dieser Linie auflegen")
        if unten: P.line([(x0, y1 - OV), (x1, y1 - OV)], GREY, .5); P.t(x0 + s.pw * .75, y1 - 4, f"Seite {unten} bis zu dieser Linie auflegen", "R", 7, GREY, "c")
        marken = [((k + 1) * (s.pw - OV) + OV / 2, q * (s.ph - OV) + s.ph / 2) for q in range(s.rows) for k in range(s.cols - 1) if (q, k) in s.nr and (q, k + 1) in s.nr]
        marken += [(k * (s.pw - OV) + s.pw / 2, (q + 1) * (s.ph - OV) + OV / 2) for q in range(s.rows - 1) for k in range(s.cols) if (q, k) in s.nr and (q + 1, k) in s.nr]
        if len(s.nr) < s.rows * s.cols: marken.sort(key=lambda m: (m[1], m[0]))
        for b, (x, y) in zip(string.ascii_uppercase[s.buchst:], marken):
            P.c.setStrokeColor(INK); P.c.setFillColor(CARD); P.c.setLineWidth(.9); P.c.circle((x + ox) * MM, P.y(y + oy), 3.6 * MM, stroke=1, fill=1)
            P.t(x + ox, y + oy + 1.5, b, "B", 11, INK, "c")

    # Textblock mit Name, Anzahl, Fadenlauf
    def block(s, P, ox, oy, t, cx, cy):
        if t.get("klein"):
            for i, z in enumerate([t["name"]] + t["zeilen"]): P.t(cx + s.dx + ox, cy + s.dy + oy + i * 4.4, z, "H" if i == 0 else "S", 12 if i == 0 else 8, INK, "c")
            return
        zl = t["zeilen"]; w = max([tw(t["name"], "H", 17)] + [tw(z, "S", 10) for z in zl]); quer = t["faden"] == "h"
        lang = 34; h = 9 + 5 * len(zl) + (12 if quer else lang + 6)
        cx = s.frei(cx + s.dx, w / 2, s.cols, s.pw); cy = s.frei(cy + s.dy, h / 2, s.rows, s.ph)
        y = cy - h / 2 + 6; P.t(cx + ox, y + oy, t["name"], "H", 17, INK, "c")
        for z in zl: y += 5; P.t(cx + ox, y + oy, z, "S", 10, INK, "c")
        y += 5
        if quer: pfeil(P, cx + ox - lang / 2, y + oy, cx + ox + lang / 2, y + oy, INK, 1.1); P.t(cx + ox, y + oy + 4.5, "Fadenlauf", "R", 8.5, SOFT, "c")
        else:
            pfeil(P, cx + ox, y + oy, cx + ox, y + lang + oy, INK, 1.1)
            P.c.saveState(); P.c.translate((cx + ox - 1.8) * MM, P.y(y + lang / 2 + oy)); P.c.rotate(90); P.c.setFont("R", 8.5); P.c.setFillColor(SOFT); P.c.drawCentredString(0, 0, "Fadenlauf"); P.c.restoreState()

    def beschriften(s, P, ox, oy, x, y, txt, font="S", size=8.5, col=INK):
        """Text zentriert um (x, y) in Bogenkoordinaten, weiß hinterlegt, nie auf Klebestreifen."""
        w = tw(txt, font, size); x = s.frei(x, w / 2 + 1, s.cols, s.pw); y = s.frei(y, 2.6, s.rows, s.ph)
        P.rect(x + ox - w / 2 - .8, y + oy - 1.9, w + 1.6, 3.8, fill=CARD); P.t(x + ox, y + oy + 1.05, txt, font, size, col, "c")

    def inhalt(s, P, ox, oy):
        for t in s.teile:
            g = lambda pts: [(x + s.dx + ox, y + s.dy + oy) for x, y in pts]
            for l in t["naht"]: P.line(g(l), **STIL["naht"])
            for i, (l, _) in enumerate(t["knick"]):
                P.line(g(l), **{**STIL["knick"], **({"lw": 2.6} if i in t.get("stark", []) else {})})
            P.line(g(t["umriss"]), **STIL["schnitt"], close=True)
            for l in t["blau"]: P.line(g(l), BLUE, 2.4)
            for x, y, rr in t["kreis"]: P.c.setStrokeColor(SOFT); P.c.setLineWidth(1); P.c.setDash([3, 2]); P.c.circle((x + s.dx + ox) * MM, P.y(y + s.dy + oy), rr * MM, stroke=1, fill=0); P.c.setDash()
            for (x, y), (vx, vy), l in t.get("kerbe", []):  # bis 2 mm vor die Naht einschneiden
                P.line(g([(x, y), (x + vx * (l - 6), y + vy * (l - 6))]), INK, 2.2)
            for l in t.get("zart", []): P.line(g(l), SOFT, 1, (3, 2))
            for (x, y, w, h), lab in t["kasten"]:
                P.line(g([(max(x, 0), y), (x + w, y), (x + w, y + h), (max(x, 0), y + h)]), BLUE, 1.2, close=x > 0)
                if w > 60: s.beschriften(P, ox, oy, x + w / 2 + s.dx, y + h / 2 + s.dy, lab, "B", 9.5, BLUE)
                elif lab == "Taillenband": s.beschriften(P, ox, oy, x - 14 + s.dx, y + h / 2 + s.dy, lab, "B", 9, BLUE)
                elif lab == "Nackenband": s.beschriften(P, ox, oy, x - 14 + s.dx, y + h / 2 + s.dy, lab, "B", 9, BLUE)
                else: s.beschriften(P, ox, oy, x + w / 2 + s.dx, y + h + 4 + s.dy, lab, "B", 9, BLUE)
            for (x, y), (vx, vy), *l in t["marke"]: P.line(g([(x, y), (x + vx * (l or [14])[0], y + vy * (l or [14])[0])]), INK, 1.8)
            for l, lab in t["knick"]:
                if lab:  # eine Beschriftung je Spalte, sonst mittig
                    xa, xb = min(p[0] for p in l) + s.dx, max(p[0] for p in l) + s.dx; yy = l[0][1] + s.dy
                    font, col = ("B", BLUE) if lab.isupper() or "ENDET" in lab else ("S", BLUE); w = tw(lab, font, 8.5)
                    s.beschriften(P, ox, oy, (xa + xb) / 2, yy, lab, font, 8.5, col)
            for x, y, txt, f, sz, col in t["text"]: s.beschriften(P, ox, oy, x + s.dx, y + s.dy, txt, f, sz, col)
            if t["bruch"]: s.bruch(P, ox, oy, t["bruch"])
            m = t["mitte"] or (s.w / 2, s.h / 2 - (8 if t["bruch"] else 0))
            s.block(P, ox, oy, t, *m)
        if s.gummi:
            x = 140 + ox; P.line([(x, 20 + oy), (x, 220 + oy)], ROSE, 5)
            for yy in (20, 220): P.line([(x - 6, yy + oy), (x + 6, yy + oy)], INK, 1.4)
            P.c.saveState(); P.c.translate((x + 7) * MM, P.y(120 + oy)); P.c.rotate(90); P.c.setFont("B", 11); P.c.setFillColor(INK)
            P.c.drawCentredString(0, 0, "Messlinie für das Gummiband: genau so lang (20 cm)"); P.c.restoreState()

    def bruch(s, P, ox, oy, e):
        (x1, y1), (x2, y2) = [(x + s.dx, y + s.dy) for x, y in e]
        P.line([(x1 + ox, y1 + oy), (x2 + ox, y2 + oy)], CARD, 2.4); P.line([(x1 + ox, y1 + oy), (x2 + ox, y2 + oy)], **STIL["bruch"])
        txt = "Stoffbruch: diese Kante an die Falte vom Stoff legen"
        if y1 == y2:  # waagerecht, Teil liegt darüber
            n = 2 if x2 - x1 < 250 else 4
            for i in range(n):
                x = x1 + (x2 - x1) * (.14 if i == 0 else .86) if n == 2 else x1 + (x2 - x1) * (i + .5) / n
                pfeil(P, x + ox, y1 - 13 + oy, x + ox, y1 - .6 + oy, INK, 1.2, 1, 2.8)
            size = 9
            while tw(txt, "B", size) > (x2 - x1) * .66 and size > 6: size -= .25
            if tw(txt, "B", size) > (x2 - x1) * .66:
                s.beschriften(P, ox, oy, (x1 + x2) / 2, y1 - 9.4, "Stoffbruch: Kante an", "B", 8, INK); s.beschriften(P, ox, oy, (x1 + x2) / 2, y1 - 5.4, "die Stoff-Falte legen", "B", 8, INK)
            else: s.beschriften(P, ox, oy, (x1 + x2) / 2, y1 - 6, txt, "B", size, INK)
        else:
            for r in range(s.rows):
                ya, yb = max(y1, r * (s.ph - OV) + OV), min(y2, r * (s.ph - OV) + s.ph - OV)
                if yb - ya < 60: continue
                for f in (.12, .88): pfeil(P, x1 + 13 + ox, ya + (yb - ya) * f + oy, x1 + .6 + ox, ya + (yb - ya) * f + oy, INK, 1.2, 1, 2.8)
                if yb - ya < tw(txt, "B", 9) + 40: continue
                P.c.saveState(); P.c.translate((x1 + 6 + ox) * MM, P.y((ya + yb) / 2 + (45 if r == 2 else 0) + oy)); P.c.rotate(90); P.c.setFont("B", 9); P.c.setFillColor(INK); P.c.drawCentredString(0, 0, txt); P.c.restoreState()


class NeckBogen(Bogen):
    """Alle Größen ineinander, gemeinsame Unterkante."""
    def __init__(s):
        s.quer = True; s.pw, s.ph = 277, 190; s.gummi = None
        g = GROESSEN[-1]; w, h = neck_b(g) * 10, neck_h(g) * 10
        s.cols = math.ceil((w - OV) / (s.pw - OV)); s.rows = math.ceil((h - OV) / (s.ph - OV)); s.setzen(w, h)
        s.dx = 4
        s.teile = [teil("", [], [(w / 2, 0), (w, h), (0, h)])]

    def inhalt(s, P, ox, oy):
        cx, yb = s.dx + s.w / 2, s.dy + s.h
        X, Y = lambda v: v + ox, lambda v: v + oy
        for i, g in enumerate(GROESSEN):
            w, h = neck_b(g) * 10, neck_h(g) * 10
            P.line([(X(cx - w / 2), Y(yb)), (X(cx), Y(yb - h)), (X(cx + w / 2), Y(yb))], DEEP if i % 2 == 0 else INK, 1.3 if i % 2 == 0 else 1.1, None if i % 2 == 0 else (6, 2.5))
        P.line([(X(cx - s.w / 2), Y(yb)), (X(cx + s.w / 2), Y(yb))], **STIL["schnitt"])
        # Zahlen auf den Linien
        for i, g in enumerate(GROESSEN):
            w, h = neck_b(g) * 10, neck_h(g) * 10
            for sx, hh in ((1, 52 + (i % 3) * 9), (-1, 52 + (i % 3) * 9), (1, 150 + (i % 3) * 9), (-1, 150 + (i % 3) * 9)):
                x = cx + sx * (w / 2) * (1 - hh / h); y = yb - hh
                b = tw(str(g), "B", 8.5); P.rect(X(x) - b / 2 - .5, Y(y) - 1.8, b + 1, 3.6, fill=CARD); P.t(X(x), Y(y) + 1.1, str(g), "B", 8.5, INK, "c")
            P.t(X(cx), Y(yb - h) + 7.6, str(g), "B", 8.5, INK, "c")
        # Tunnel
        yt = yb - 25; b0 = neck_b(GROESSEN[0]) * 10 / 2 * (1 - 25 / (neck_h(GROESSEN[0]) * 10))
        P.line([(X(cx - b0), Y(yt)), (X(cx + b0), Y(yt))], **STIL["knick"])
        s.beschriften(P, ox, oy, cx - 45, yt, "2,5 cm umbügeln (Tunnel für das Unterband)", "S", 8.5, BLUE)
        # Block in Reihe 2, Spalte 1
        t = dict(name="Dreieck", zeilen=["4 × zuschneiden, alle auf derselben Linie", "Die Zahl ist dein Brustumfang in cm", "Nahtzugabe und Tunnel sind drin"], faden="v")
        s.block(P, ox, oy, t, cx - s.dx, yb - s.dy - 92)
        # Detail Spitze, Originalgröße (Brustumfang 88)
        w, h = neck_b(88) * 10, neck_h(88) * 10; tan = w / 2 / h; dx0, dy0 = 48, 24
        P.t(X(8), Y(12), "So nähst du die Spitze", "h", 12); 
        u = 52
        P.line([(X(dx0 - u * tan), Y(dy0 + u)), (X(dx0), Y(dy0)), (X(dx0 + u * tan), Y(dy0 + u))], **STIL["schnitt"])
        a = 10 / math.sin(math.atan(tan)); q = a + 13 / 2 / tan  # Nahtspitze, Quernaht 1,3 cm breit
        P.rect(X(dx0) - 6.25, Y(dy0) + 3, 12.5, u + 6, fill=HexColor("#fde2e8"), stroke=ROSE, lw=.6)
        P.line([(X(dx0 - u * tan), Y(dy0 + u)), (X(dx0), Y(dy0)), (X(dx0 + u * tan), Y(dy0 + u))], **STIL["schnitt"])
        P.line([(X(dx0 - (u - a) * tan), Y(dy0 + u)), (X(dx0 - 6.5), Y(dy0 + q)), (X(dx0 + 6.5), Y(dy0 + q)), (X(dx0 + (u - a) * tan), Y(dy0 + u))], ROSE, 1.6, (5, 3))
        P.p(82, Y(20), 62, "Das Nackenband (rosa) liegt zwischen den beiden Dreiecken und zeigt nach innen. Nähe die Schräge hoch, dann <b>quer über das Band</b> und an der anderen Schräge wieder hinunter. So hält das Band gut fest. Danach schneidest du die Spitze über der Quernaht knapp ab.", 9, 12.4) if ox == MARGIN and oy == MARGIN else None


if __name__ == "__main__":
    schriften()
    args = sys.argv[1:]
    if args[:1] == ["--svg"]: print(app_bild(args[1])); raise SystemExit
    ziel = pathlib.Path(args[0]) if args else HERE; ids = args[1:] or list(SCHNITTE)
    for pid in ids:
        n = Pdf(pid, SCHNITTE[pid], ziel / f"{pid}.pdf").bauen(); print(f"{pid}.pdf", n, "Seiten")
