"""Build the print fixtures (tests/fixtures/print/) from nothing but python3 and mutool.

    python3 tests/fixtures/build-print-fixtures.py [OUTDIR]

annot-flags.pdf  one page, three filled squares: red = Print flag, green = no flags (must not print),
                 blue = NoView|Print (hidden on screen, must print)
links.pdf        two Link annotations without /F: /Border [0 0 1] red, dashed /BS W2 blue, no AP
                 (pdftoppm draws both borders on screen; neither may print)
links-f4.pdf     links.pdf with /F 4 on both (pins the Poppler-only border residue)
fid.pdf          p1 overprint (cyan, then yellow with /OP: green overlap), p2 K-only black,
                 p3 hairlines 0/0.05/0.1/0.25/0.5 pt, p4 layers (PrintState OFF/ViewState ON, and the
                 reverse), p5 CMYK transparency group
userunit.pdf     100 x 50 units with /UserUnit 10 (MuPDF: 1000 x 500 pt; Poppler ignores it)
noprint.pdf      one page, AES-256, empty user password, owner "owner", printing not allowed (-P -2056)
"""
import os, subprocess, sys, tempfile
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mkpdf import build

OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "print"))
os.makedirs(OUT, exist_ok=True)

def mutool_js(script, *args):
    fd, path = tempfile.mkstemp(suffix=".js")
    with os.fdopen(fd, "w") as f:
        f.write(script)
    try:
        subprocess.run(["mutool", "run", path] + list(args), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        os.unlink(path)

ANNOT_FLAGS_JS = r'''
var doc = new PDFDocument();
doc.insertPage(-1, doc.addPage([0,0,300,200], 0, null, ""));
var p = doc.loadPage(0);
function sq(x, flags, rgb) {
  var a = p.createAnnotation("Square");
  a.setRect([x, 50, x + 60, 110]); a.setInteriorColor(rgb); a.setColor(rgb);
  a.setFlags(flags); a.update();
}
sq(20, 4, [1,0,0]); sq(120, 0, [0,0.6,0]); sq(220, 32|4, [0,0,1]);
doc.save(scriptArgs[0]);
'''
LINKS_JS = r'''
var doc = new PDFDocument();
var page = doc.addPage([0,0,300,200], 0, doc.addObject({}), "");
doc.insertPage(-1, page);
var p = doc.findPage(0);
var f = +scriptArgs[1];
var l1 = {Type:"Annot", Subtype:"Link", Rect:[40,90,120,115], Border:[0,0,1], C:[1,0,0], A:{S:"URI", URI:"https://example.org"}};
var l2 = {Type:"Annot", Subtype:"Link", Rect:[40,30,120,55], BS:{W:2,S:"D",D:[3]}, C:[0,0,1], A:{S:"URI", URI:"https://example.org"}};
if (f) { l1.F = f; l2.F = f; }
p.Annots = [doc.addObject(l1), doc.addObject(l2)];
doc.save(scriptArgs[0]);
'''

def main():
    mutool_js(ANNOT_FLAGS_JS, os.path.join(OUT, "annot-flags.pdf"))
    mutool_js(LINKS_JS, os.path.join(OUT, "links.pdf"), "0")
    mutool_js(LINKS_JS, os.path.join(OUT, "links-f4.pdf"), "4")
    p1 = dict(media="0 0 300 200", res="/ExtGState << /OP << /Type /ExtGState /OP true /op true /OPM 1 >> >>",
              content="0 0 0 0 k 1 0 0 0 k 20 40 160 120 re f /OP gs 0 0 1 0 k 120 40 160 120 re f")
    font = "/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >>"
    p2 = dict(media="0 0 300 200", res=font,
              content="0 0 0 1 k 20 120 60 60 re f 0 0 0 rg 120 120 60 60 re f "
                      "0 0 0 1 k BT /F1 24 Tf 20 60 Td (K-only text) Tj ET")
    p3 = dict(media="0 0 300 200", content="0 0 0 RG " + " ".join(
        "%g w 20 %d m 280 %d l S" % (w, 30 + 35 * i, 30 + 35 * i)
        for i, w in enumerate([0, 0.05, 0.1, 0.25, 0.5])))
    ocg = {1000: "<< /Type /OCG /Name (screen only) /Usage << /Print << /PrintState /OFF >> /View << /ViewState /ON >> >> >>",
           1001: "<< /Type /OCG /Name (print only) /Usage << /Print << /PrintState /ON >> /View << /ViewState /OFF >> >> >>"}
    p4 = dict(media="0 0 300 200", res="/Properties << /A 1000 0 R /B 1001 0 R >>",
              content="/OC /A BDC 1 0 0 rg 20 40 100 120 re f EMC /OC /B BDC 0 0 1 rg 180 40 100 120 re f EMC")
    cat = ("/OCProperties << /OCGs [1000 0 R 1001 0 R] /D << /Order [1000 0 R 1001 0 R] /AS [ "
           "<< /Event /View /OCGs [1000 0 R 1001 0 R] /Category [/View] >> "
           "<< /Event /Print /OCGs [1000 0 R 1001 0 R] /Category [/Print] >> ] >> >>")
    p5 = dict(media="0 0 300 200", extra="/Group << /S /Transparency /CS /DeviceCMYK /I true >>",
              res="/ExtGState << /M << /Type /ExtGState /BM /Multiply /ca 1 /CA 1 >> /D << /Type /ExtGState /BM /Difference >> >>",
              content="0 1 0 0 k 20 40 160 120 re f /M gs 1 0 0 0 k 120 40 160 120 re f /D gs 0 0 1 0 k 60 10 100 60 re f")
    build(os.path.join(OUT, "fid.pdf"), [p1, p2, p3, p4, p5], ocg, cat)
    build(os.path.join(OUT, "userunit.pdf"), [dict(media="0 0 100 50", extra="/UserUnit 10",
          content="1 0 0 rg 0 0 50 50 re f 0 0 1 rg 50 0 50 50 re f")])
    plain = os.path.join(OUT, "noprint-plain.tmp.pdf")
    build(plain, [dict(media="0 0 300 200", res=font, content="BT /F1 18 Tf 20 100 Td (do not print) Tj ET")])
    try:
        subprocess.run(["mutool", "clean", "-E", "aes-256", "-O", "owner", "-U", "", "-P", "-2056",
                        plain, os.path.join(OUT, "noprint.pdf")], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        os.unlink(plain)
    print("wrote", OUT)

if __name__ == "__main__":
    main()
