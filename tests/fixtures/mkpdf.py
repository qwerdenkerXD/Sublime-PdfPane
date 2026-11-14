"""Tiny raw PDF writer for fidelity fixtures."""
import zlib
def build(path, pages, extra_objs=None, catalog_extra=""):
    """pages: list of dicts {media, extra (page dict text), content (bytes/str), res (str)}.
    extra_objs: dict num->str for objects referenced as 'N 0 R' (numbers >= 1000 mapped)."""
    objs = {}
    n_pages = len(pages)
    # 1 catalog, 2 pages, then per page: page obj, content obj
    kids = []
    num = 3
    for pg in pages:
        pnum, cnum = num, num + 1; num += 2
        kids.append(pnum)
        c = pg["content"]; c = c.encode() if isinstance(c, str) else c
        objs[cnum] = b"<< /Length %d >>\nstream\n" % len(c) + c + b"\nendstream"
        objs[pnum] = ("<< /Type /Page /Parent 2 0 R /MediaBox [%s] /Resources << %s >> /Contents %d 0 R %s >>"
                      % (pg["media"], pg.get("res", ""), cnum, pg.get("extra", ""))).encode()
    for k, v in (extra_objs or {}).items():
        objs[k] = v.encode() if isinstance(v, str) else v
    objs[1] = ("<< /Type /Catalog /Pages 2 0 R %s >>" % catalog_extra).encode()
    objs[2] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), n_pages)).encode()
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offs = {}
    for k in sorted(objs):
        offs[k] = len(out)
        out += b"%d 0 obj\n" % k + objs[k] + b"\nendobj\n"
    mx = max(objs)
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (mx + 1)
    for k in range(1, mx + 1):
        out += (b"%010d 00000 n \n" % offs[k]) if k in offs else b"0000000000 65535 f \n"
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (mx + 1, x)
    with open(path, "wb") as f:
        f.write(out)


# The three pages of mapped_glyph(): "needle A here" on the second, where
# the "A" is the glyph whose text the font's /ToUnicode decides.
MAPPED_GLYPH_PAGES = ("page one hay", "needle A here", "page three")


def mapped_glyph(path, utf16_hex, base_font="/Helvetica"):
    """Three pages in Helvetica, whose /ToUnicode maps the "A" on page 2
    to `utf16_hex` (UTF-16BE, so "FFFF" is U+FFFF and "0001FFFF" two
    characters) -- the text layer a broken font gives mutool. `base_font`
    is the font's /BaseFont, a PDF name: "/A#26B" is "A&B"."""
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
            "/CMapName /X def 1 begincodespacerange <00> <FF> "
            "endcodespacerange 1 beginbfchar <41> <%s> endbfchar endcmap "
            "CMapName currentdict /CMap defineresource pop end end"
            % utf16_hex)
    fonts = {1000: "<< /Length %d >>\nstream\n%s\nendstream"
                   % (len(cmap), cmap),
             1001: "<< /Type /Font /Subtype /Type1 /BaseFont %s "
                   "/ToUnicode 1000 0 R >>" % base_font}
    build(path, [{"media": "0 0 612 792", "res": "/Font << /F1 1001 0 R >>",
                  "content": "BT /F1 24 Tf 72 700 Td (%s) Tj ET" % text}
                 for text in MAPPED_GLYPH_PAGES], fonts)
