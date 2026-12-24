"""Tukar tulisan atas logo kepada PC MONITOR MASTER.

  python tools/make_logo.py branding/logo-asal.png branding/logo.png 43
"""
import math
import sys

from PIL import Image, ImageDraw, ImageFont

src, out = sys.argv[1], sys.argv[2]
TEXT = "PC MONITOR MASTER"
im = Image.open(src).convert("RGBA")
W, H = im.size
cx, cy = W / 2, H / 2
R_OUT, R_IN = 233.5, 163.5
BLUE = (31, 114, 174, 255)
SS = 4  # supersampling

# 1) tutup tulisan lama: cat cincin bahagian atas dengan biru
mask = Image.new("L", (W * SS, H * SS), 0)
d = ImageDraw.Draw(mask)
box_out = [(cx - R_OUT) * SS, (cy - R_OUT) * SS, (cx + R_OUT) * SS, (cy + R_OUT) * SS]
box_in = [(cx - R_IN) * SS, (cy - R_IN) * SS, (cx + R_IN) * SS, (cy + R_IN) * SS]
d.pieslice(box_out, 180, 360, fill=255)
d.pieslice(box_in, 180, 360, fill=0)
mask = mask.resize((W, H), Image.LANCZOS)
im.paste(Image.new("RGBA", (W, H), BLUE), (0, 0), mask)

# 2) tulis teks baharu di sepanjang lengkok atas
font_path = "/usr/share/fonts/opentype/inter/InterDisplay-Black.otf"
size = int(float(sys.argv[3]) if len(sys.argv) > 3 else 40) * SS
font = ImageFont.truetype(font_path, size)
radius = (R_IN + R_OUT) / 2 * SS
spacing = 2.5 * SS  # jarak tambahan antara huruf
widths = [font.getlength(ch) + spacing for ch in TEXT]
total = sum(widths) - spacing
layer = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
ascent, descent = font.getmetrics()
angle = -math.pi / 2 - (total / radius) / 2  # mula dari kiri, tengah di atas
for ch, wch in zip(TEXT, widths):
    mid = angle + (wch - spacing) / 2 / radius
    if ch != " ":
        g = Image.new("RGBA", (int(wch) + 8 * SS, ascent + descent + 8 * SS), (0, 0, 0, 0))
        gd = ImageDraw.Draw(g)
        gd.text((4 * SS, 4 * SS), ch, font=font, fill="white")
        bbox = font.getbbox("H")
        # pusat menegak huruf besar
        cyg = 4 * SS + (bbox[1] + bbox[3]) / 2
        cxg = 4 * SS + (wch - spacing) / 2
        rot = -math.degrees(mid + math.pi / 2)
        gr = g.rotate(rot, resample=Image.BICUBIC, expand=True, center=(cxg, cyg))
        # selepas expand, cari kedudukan pusat yang diputar
        gw, gh = g.size
        th = math.radians(-rot)
        dx, dy = cxg - gw / 2, cyg - gh / 2
        rx = dx * math.cos(th) - dy * math.sin(th) + gr.size[0] / 2
        ry = dx * math.sin(th) + dy * math.cos(th) + gr.size[1] / 2
        px = cx * SS + radius * math.cos(mid) - rx
        py = cy * SS + radius * math.sin(mid) - ry
        layer.alpha_composite(gr, (int(round(px)), int(round(py))))
    angle += wch / radius
layer = layer.resize((W, H), Image.LANCZOS)
im.alpha_composite(layer)
im.save(out)
print("ok", font_path)
