import zlib, struct, sys
def px(path):
    d = open(path, "rb").read(); i = 8; idat = b""
    while i < len(d):
        n, t = struct.unpack(">I4s", d[i:i+8]); c = d[i+8:i+8+n]
        if t == b"IHDR": w, h, bd, ct = struct.unpack(">IIBB", c[:10])
        if t == b"IDAT": idat += c
        i += 12 + n
    raw = zlib.decompress(idat); bpp = {2: 3, 6: 4, 0: 1}[ct]; stride = w * bpp
    rows = []; prev = bytearray(stride)
    for y in range(h):
        f = raw[y*(stride+1)]; line = bytearray(raw[y*(stride+1)+1:(y+1)*(stride+1)])
        for x in range(stride):
            a = line[x-bpp] if x >= bpp else 0; b = prev[x]; c2 = prev[x-bpp] if x >= bpp else 0
            if f == 1: line[x] = (line[x] + a) & 255
            elif f == 2: line[x] = (line[x] + b) & 255
            elif f == 3: line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c2; pa, pb, pc = abs(p-a), abs(p-b), abs(p-c2)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c2)) & 255
        rows.append(line); prev = line
    return lambda x, y: tuple(rows[y][x*bpp:x*bpp+3])
if __name__ == "__main__":
    for f in sys.argv[1:]:
        g = px(f); print(f, "red/print:", g(50, 80), "green/noflag:", g(150, 80), "blue/noview+print:", g(250, 80))
