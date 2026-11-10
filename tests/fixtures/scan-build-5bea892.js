
var doc = Document.openDocument(scriptArgs[0]);
var pw = scriptArgs.length > 1 ? scriptArgs[1] : "";
var locked = doc.needsPassword() && !doc.authenticatePassword(pw);
function reportLock() { print(pw ? "BADPASSWORD" : "PASSWORD"); }
function saveIncremental() {
	doc.getTrailer().delete("XRefStm");
	doc.save(scriptArgs[0], "incremental");
}

var STOP = new Error("PdfPane: the pass is done");
var FLAT = 0.1;                 // curves flattened to within this, in pt
function tr(m, x, y) {
	return [x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]];
}
function corners(m) { return [tr(m, 0, 0), tr(m, 1, 0), tr(m, 1, 1), tr(m, 0, 1)]; }
function boxOf(points, grow) {
	var b = [Infinity, Infinity, -Infinity, -Infinity];
	for (var i = 0; i < points.length; i++) {
		b[0] = Math.min(b[0], points[i][0]); b[1] = Math.min(b[1], points[i][1]);
		b[2] = Math.max(b[2], points[i][0]); b[3] = Math.max(b[3], points[i][1]);
	}
	grow = grow || 0;
	return [b[0] - grow, b[1] - grow, b[2] + grow, b[3] + grow];
}
function meet(a, b) {
	return [Math.max(a[0], b[0]), Math.max(a[1], b[1]),
	        Math.min(a[2], b[2]), Math.min(a[3], b[3])];
}
function overlaps(a, b) {
	return a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
}
// A path in page space: its rings, each a list of points, curves cut into
// lines no further than FLAT from the curve. A closed ring ends where it
// started, so a stroke's band follows the closing line too.
function flatten(path, ctm) {
	var rings = [], ring = null, last = null, start = null;
	function begin(q) { ring = [q]; rings.push(ring); start = q; last = q; }
	path.walk({
		moveTo: function (x, y) { begin(tr(ctm, x, y)); },
		lineTo: function (x, y) {
			var q = tr(ctm, x, y);
			if (!ring) begin(q); else { ring.push(q); last = q; }
		},
		curveTo: function (x1, y1, x2, y2, x3, y3) {
			var p0 = last, p1 = tr(ctm, x1, y1), p2 = tr(ctm, x2, y2), p3 = tr(ctm, x3, y3);
			if (!ring) begin(p0 = p1);
			var d = Math.max(Math.abs(p0[0] - 2 * p1[0] + p2[0]) + Math.abs(p0[1] - 2 * p1[1] + p2[1]),
			                 Math.abs(p1[0] - 2 * p2[0] + p3[0]) + Math.abs(p1[1] - 2 * p2[1] + p3[1]));
			var n = Math.max(1, Math.ceil(Math.sqrt(d * 0.75 / FLAT)));
			for (var i = 1; i <= n; i++) {
				var t = i / n, u = 1 - t;
				ring.push([u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
				           u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]]);
			}
			last = p3;
		},
		closePath: function () {
			if (ring && start) { ring.push(start); last = start; }
			ring = null;
		}
	});
	return rings;
}
// A glyph's box in page space: its advance across, from 0.2 em below the
// baseline to 0.8 em above it.
function glyphBoxes(text, ctm, each) {
	text.walk({ showGlyph: function (font, trm, glyph, unicode, wmode) {
		var m = Matrix.concat(trm, ctm), advance = 0.6;
		try { advance = font.advanceGlyph(glyph, wmode) || 0.6; } catch (e) {}
		each(boxOf([tr(m, 0, -0.2), tr(m, advance, -0.2), tr(m, 0, 0.8), tr(m, advance, 0.8)]));
	} });
}
// The device. `on` holds what a pass does with what it meets: image(z,
// image, ctm, alpha) at depth 0, text(text, ctm, alpha), stencil(image,
// ctm), and clips: whether the clip stack is kept. `on.armed` says which of
// text and stencil are handled from the start; the rest are armed at the
// page's first image (A4: a handler costs a call per op, even one that does
// nothing). The pass's state is on the device, for its hooks to read.
function pictureDevice(on) {
	var dev = { z: -1, depth: 0, clips: [], alphas: [1], error: null };
	function guard(name, fn) {
		return function () {
			if (dev.error) throw STOP;
			try { return fn.apply(null, arguments); }
			catch (e) {
				if (e !== STOP) dev.error = "handler " + name + ": " + e;
				throw e;
			}
		};
	}
	function push(clip) { dev.clips.push(on.clips ? clip : null); }
	function shape(rule, rings, half) {
		var points = [];
		for (var i = 0; i < rings.length; i++) points = points.concat(rings[i]);
		return { rule: rule, half: half, rings: rings, box: boxOf(points, half) };
	}
	function textRings(text, ctm) {
		var rings = [];
		glyphBoxes(text, ctm, function (b) {
			rings.push([[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]);
		});
		return rings;
	}
	function scale(ctm) { return Math.sqrt(Math.abs(ctm[0] * ctm[3] - ctm[1] * ctm[2])); }
	dev.clipPath = guard("clipPath", function (path, evenOdd, ctm) {
		push(on.clips && shape(evenOdd ? "e" : "n", flatten(path, ctm), 0));
	});
	dev.clipStrokePath = guard("clipStrokePath", function (path, stroke, ctm) {
		push(on.clips && shape("s", flatten(path, ctm), stroke.lineWidth * scale(ctm) / 2));
	});
	dev.clipText = guard("clipText", function (text, ctm) {
		push(on.clips && shape("n", textRings(text, ctm), 0));
	});
	dev.clipStrokeText = guard("clipStrokeText", function (text, stroke, ctm) {
		push(on.clips && shape("n", textRings(text, ctm), 0));
	});
	dev.clipImageMask = guard("clipImageMask", function (image, ctm) {
		push(on.clips && shape("n", [corners(ctm)], 0));
	});
	dev.popClip = guard("popClip", function () { dev.clips.pop(); });
	dev.beginMask = guard("beginMask", function () { dev.depth++; });
	dev.endMask = guard("endMask", function () {
		dev.depth--;
		dev.clips.push(null);           // the mask's own popClip takes it (V5)
	});
	dev.beginGroup = guard("beginGroup", function () {
		dev.alphas.push(dev.alphas[dev.alphas.length - 1] * arguments[4]);
	});
	dev.endGroup = guard("endGroup", function () { dev.alphas.pop(); });
	dev.groupAlpha = function () { return dev.alphas[dev.alphas.length - 1]; };
	var text = guard("fillText", function (t, ctm, cs, colour, alpha) {
		if (dev.depth == 0) on.text(t, ctm, alpha * dev.groupAlpha());
	});
	var stencil = guard("fillImageMask", function (image, ctm) {
		if (dev.depth == 0) on.stencil(image, ctm);
	});
	function arm() {
		if (on.text) dev.fillText = text;
		if (on.stencil) dev.fillImageMask = stencil;
	}
	dev.fillImage = guard("fillImage", function (image, ctm, alpha) {
		dev.z++;
		if (on.image(dev.z, image, ctm, alpha) === false) return;
		if (!dev.fillText && !dev.fillImageMask) arm();
	});
	if (on.armed) arm();
	return dev;
}

var LAZY = true;                // A4; the test of laziness turns it off
var TRACE = false;              // its counter: fillText calls per page
var folder = scriptArgs[2];
function f2(v) { return String(Math.round(v * 100) / 100); }
function f4(v) { return String(Math.round(v * 10000) / 10000); }
function points(ps) {
	var out = [];
	for (var i = 0; i < ps.length; i++) out.push(f2(ps[i][0]), f2(ps[i][1]));
	return out.join(" ");
}
function same(a, b) { return Math.abs(a[0] - b[0]) <= 0.5 && Math.abs(a[1] - b[1]) <= 0.5; }
// Within 0.5 pt corner for corner, in any order (W1).
function coincide(a, b) {
	for (var i = 0; i < 4; i++) {
		var found = false;
		for (var j = 0; j < 4; j++) if (same(a[i], b[j])) found = true;
		if (!found) return false;
	}
	return true;
}
function scanPage(n) {
	var page = doc.loadPage(n - 1);
	var bounds = page.getBounds();
	var list = page.toDisplayList(false);
	var lines = ["P " + n + " " + [bounds[0], bounds[1], bounds[2], bounds[3]].map(f2).join(" ")];
	var images = [], calls = 0;
	// Glyphs merged into runs as they come, one run per image they lie on:
	// a glyph extends the image's open run when it sits on the same line
	// and touches it, moving right. Touching boxes of one height are one
	// box exactly, for span_at's distance (W6, 3.9).
	function runs(t, ctm, alpha, chosen) {
		calls++;
		if (!(alpha > 0)) return;
		var open = {};
		glyphBoxes(t, ctm, function (b) {
			for (var i = 0; i < images.length; i++) {
				var image = images[i];
				if (!chosen(image) || !overlaps(image.box, b)) continue;
				var run = open[image.z];
				if (run && Math.abs(run[1] - b[1]) < 0.01 && Math.abs(run[3] - b[3]) < 0.01
				    && b[0] <= run[2] + 0.01 && b[0] >= run[0] - 0.01) {
					run[2] = Math.max(run[2], b[2]);
				} else {
					if (run) image.runs.push(run);
					open[image.z] = [b[0], b[1], b[2], b[3]];
				}
			}
		});
		for (var z in open) for (var i = 0; i < images.length; i++)
			if (images[i].z == z) images[i].runs.push(open[z]);
	}
	var layers = [];
	function layer(quad, box) { layers.push([quad, box]); }
	var first = pictureDevice({ clips: true, armed: !LAZY,
		image: function (z, image, ctm, alpha) {
			if (first.depth > 0) return false;  // a soft mask's own content (A5)
			var quad = corners(ctm), box = meet(boxOf(quad), bounds), clips = [];
			for (var i = 0; i < first.clips.length; i++) {
				var clip = first.clips[i];
				if (!clip) continue;            // a soft mask's placeholder
				clips.push(clip);
				box = meet(box, clip.box);
			}
			var masked = !!(image.getMask() || image.getColorKey());
			var group = first.groupAlpha();
			var record = { z: z, box: box, runs: [], quad: quad,
				line: "I " + z + " " + image.getWidth() + " " + image.getHeight() + " "
				      + ctm.map(f4).join(" ") + " " + (masked || alpha < 1 || group < 1 ? 1 : 0)
				      + " " + f4(group) + " " + box.map(f2).join(" "),
				clips: clips, alphaCheap: masked || alpha < 1 || group < 1 };
			for (var j = 0; j < images.length && masked; j++) {
				if (coincide(images[j].quad, quad)) { layer(quad, box); break; }
			}
			images.push(record);
		},
		text: function (t, ctm, alpha) {
			var now = first.z;
			runs(t, ctm, alpha, function (image) { return image.z <= now; });
		},
		stencil: function (image, ctm) {
			var quad = corners(ctm), box = meet(boxOf(quad), bounds);
			for (var i = 0; i < first.clips.length; i++)
				if (first.clips[i]) box = meet(box, first.clips[i].box);
			for (var j = 0; j < images.length; j++) {
				if (overlaps(images[j].box, box)) { layer(quad, box); break; }
			}
		} });
	list.run(first, Matrix.identity);
	if (first.error) throw new Error(first.error);
	// Text drawn BEFORE an image that can have alpha shows through it (V7):
	// a second pass, text armed from its start, stopped at the last such
	// image. z is the same count as the first pass's (W8).
	var last = -1;
	for (var i = 0; i < images.length; i++) if (images[i].alphaCheap) last = images[i].z;
	if (last >= 0) {
		var second = pictureDevice({ clips: false, armed: true,
			image: function (z) { if (z >= last) throw STOP; return false; },
			text: function (t, ctm, alpha) {
				var now = second.z;
				runs(t, ctm, alpha, function (image) { return image.alphaCheap && image.z > now; });
			},
			stencil: null });
		list.run(second, Matrix.identity);
		if (second.error) throw new Error(second.error);
	}
	for (var i = 0; i < images.length; i++) {
		var image = images[i];
		lines.push(image.line);
		for (var k = 0; k < image.clips.length; k++) {
			var clip = image.clips[k];
			if (!clip.rings.length) lines.push("C " + image.z + " " + k + " " + clip.rule + " 0");
			for (var r = 0; r < clip.rings.length; r++)
				lines.push("C " + image.z + " " + k + " " + clip.rule + " " + f4(clip.half) + " " + points(clip.rings[r]));
		}
		for (var r = 0; r < image.runs.length; r++)
			lines.push("R " + image.z + " " + image.runs[r].map(f2).join(" "));
	}
	for (var i = 0; i < layers.length; i++)
		lines.push("L " + points(layers[i][0]) + " " + layers[i][1].map(f2).join(" "));
	if (TRACE) print("N " + n + " fillText " + calls);
	return lines;
}
if (locked) {
	reportLock();
} else {
	var out = new Buffer();
	for (var a = 3; a < scriptArgs.length; a++) {
		var n = parseInt(scriptArgs[a]);
		try {
			var lines = scanPage(n);
			for (var i = 0; i < lines.length; i++) out.writeLine(lines[i]);
		} catch (e) {
			out.writeLine("E " + n + " " + String(e).split("\n")[0]);
		}
	}
	out.writeLine("D");
	out.save(folder + "/job.rec");
}
