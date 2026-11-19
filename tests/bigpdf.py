"""A generated PDF of many pages, for the rows that need a long read: attack
2's mkbig.py (R2-1), used by test_timed_save, test_loading and
savenet_probe's row 267."""


def big_pdf(path, pages=20000):
    """Attack 2's mkbig.py: `pages` pages sharing one content stream."""
    objs = {1: b"<< /Type /Catalog /Pages 2 0 R >>"}
    kids = " ".join("%d 0 R" % (4 + i) for i in range(pages))
    objs[2] = ("<< /Type /Pages /Count %d /Kids [%s] >>"
               % (pages, kids)).encode()
    stream = b"BT /F1 12 Tf 72 720 Td (Hello) Tj ET"
    objs[3] = (b"<< /Length %d >>\nstream\n" % len(stream) + stream
               + b"\nendstream")
    for i in range(pages):
        objs[4 + i] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 "
                       b"792] /Contents 3 0 R >>")
    out = bytearray(b"%PDF-1.7\n")
    offsets = {}
    for number in sorted(objs):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objs[number] + b"\nendobj\n"
    xref = len(out)
    size = max(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        out += b"%010d 00000 n \n" % offsets[number]
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (size, xref))
    with open(path, "wb") as f:
        f.write(out)
    return path
