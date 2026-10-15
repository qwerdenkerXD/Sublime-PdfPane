// scriptArgs: a.png b.png -> mean |d| and count of samples > 64
var a = new Image(scriptArgs[0]).toPixmap(), b = new Image(scriptArgs[1]).toPixmap();
var W = Math.min(a.getWidth(), b.getWidth()), H = Math.min(a.getHeight(), b.getHeight()), s = 0, big = 0, n = 0;
for (var y = 0; y < H; y++) for (var x = 0; x < W; x++) for (var k = 0; k < 3; k++) { var d = Math.abs(a.getSample(x,y,k) - b.getSample(x,y,k)); s += d; n++; if (d > 64) big++; }
print((s/n).toFixed(3) + " " + big + " " + a.getWidth() + "x" + a.getHeight() + " " + b.getWidth() + "x" + b.getHeight());
