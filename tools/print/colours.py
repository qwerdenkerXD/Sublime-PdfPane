import sys
sys.dont_write_bytecode = True
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from pngpx import px
import struct
for f in sys.argv[1:]:
    d = open(f, "rb").read(); w, h = struct.unpack(">II", d[16:24]); g = px(f)
    red = blue = green = 0
    for y in range(h):
        for x in range(w):
            r, gg, b = g(x, y)
            if r > 180 and gg < 90 and b < 90: red += 1
            if b > 180 and r < 90 and gg < 90: blue += 1
            if gg > 120 and r < 90 and b < 90: green += 1
    print("%-34s red %5d  green %5d  blue %5d" % (f, red, green, blue))
