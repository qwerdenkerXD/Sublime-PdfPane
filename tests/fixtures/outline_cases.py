"""Generated PDFs whose outlines are damaged, odd or healthy, for the rows
of outlines of damaged PDFs (~/.claude-scratch/pdfpane/outline-trust/
design.md, 'Round 3 -- build spec'). Nothing here is shipped as a PDF: each
case is built in memory and written to a folder at test time.

The cases are the attack's and the design rounds' own, consolidated from
their generators (section/attack-2b-evidence/cases*.py, outline-trust/work/
q/qcases*.py, ooo.py, tree.py): attack-2b's 40 (A ... O3), q01-q24 (one
outline item's action or destination varied), r1-r6 (healthy outlines out of
page order), b1-b8 (holes and cuts across depth), c1 (a cut after a forward
entry), G4's two-defect case and outline-foreign's f1-f17 (destinations to
page objects outside the page tree, odd page targets, real page-1 spots,
nameless spans). "Lost" objects have their header broken ("5 0 obX") with
the xref still pointing at them, as SD-7 measured mutool repairs them.

    write_all(folder) -> {name: path}
"""
import os


def build(objs, corrupt=(), shift=(), free=(), bad_startxref=False):
    """A PDF from {number: body}: `corrupt` objects have a broken header,
    `shift` ones a stale xref offset (the object intact), `free` numbers
    are free in the xref; `bad_startxref` points startxref 3 bytes off."""
    out = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"
    offs = {}
    for n in sorted(objs):
        offs[n] = len(out)
        head = "%d 0 obX" % n if n in corrupt else "%d 0 obj" % n
        out += ("%s\n%s\nendobj\n" % (head, objs[n])).encode()
    xref = len(out)
    top = max(list(objs) + list(free))
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (top + 1)).encode()
    for n in range(1, top + 1):
        if n in objs:
            out += ("%010d 00000 n \n"
                    % (offs[n] + (7 if n in shift else 0))).encode()
        else:
            out += b"0000000000 00001 f \n"
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (top + 1, xref + (3 if bad_startxref else 0))).encode()
    return out


def pages(n, first=20):
    kids = list(range(first, first + n))
    objs = {2: "<< /Type /Pages /Kids [%s] /Count %d >>"
            % (" ".join("%d 0 R" % k for k in kids), n)}
    for k in kids:
        objs[k] = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] >>"
    return objs, kids


def base3(titles=("(Item one)", "(Item two)", "(Item three)"), extra=None,
          catalog_extra=""):
    """Three pages, three items, each to its page."""
    d, ks = pages(3)
    d[1] = "<< /Type /Catalog /Pages 2 0 R /Outlines 3 0 R %s >>" \
        % catalog_extra
    d[3] = "<< /Type /Outlines /First 4 0 R /Last 6 0 R /Count 3 >>"
    t = ["/Title %s" % x if x is not None else "" for x in titles]
    d[4] = "<< %s /Parent 3 0 R /Next 5 0 R /Dest [%d 0 R /Fit] >>" \
        % (t[0], ks[0])
    d[5] = ("<< %s /Parent 3 0 R /Prev 4 0 R /Next 6 0 R "
            "/Dest [%d 0 R /Fit] >>" % (t[1], ks[1]))
    d[6] = "<< %s /Parent 3 0 R /Prev 5 0 R /Dest [%d 0 R /Fit] >>" \
        % (t[2], ks[2])
    if extra:
        d.update(extra)
    return d


def _replace(d, n, old, new):
    d = dict(d)
    d[n] = d[n].replace(old, new)
    return d


def _named(corrupt=(), shift=()):
    d = base3(catalog_extra="/Names 12 0 R")
    d[4] = d[4].replace("/Dest [20 0 R /Fit]", "/Dest (one)")
    d[5] = d[5].replace("/Dest [21 0 R /Fit]", "/Dest (two)")
    d[6] = d[6].replace("/Dest [22 0 R /Fit]", "/Dest (three)")
    d[12] = "<< /Dests 13 0 R >>"
    d[13] = "<< /Kids [14 0 R] >>"
    d[14] = ("<< /Limits [(one) (two)] /Names [(one) [20 0 R /Fit] "
             "(three) [22 0 R /Fit] (two) [21 0 R /Fit]] >>")
    return build(d, corrupt=corrupt, shift=shift)


def _nested(count, children):
    """Six pages: Ch1 (p.1) with `children` [(title, page)], Ch2 (p.5)."""
    d, ks = pages(6)
    d[1] = "<< /Type /Catalog /Pages 2 0 R /Outlines 3 0 R >>"
    d[3] = "<< /Type /Outlines /First 4 0 R /Last 5 0 R /Count %d >>" % count
    nums = list(range(6, 6 + len(children)))
    d[4] = ("<< /Title (Ch1) /Parent 3 0 R /Next 5 0 R /First %d 0 R "
            "/Last %d 0 R /Count %d /Dest [%d 0 R /Fit] >>"
            % (nums[0], nums[-1], len(nums), ks[0]))
    d[5] = "<< /Title (Ch2) /Parent 3 0 R /Prev 4 0 R /Dest [%d 0 R /Fit] >>" \
        % ks[4]
    for i, (title, page) in enumerate(children):
        links = ""
        if i:
            links += " /Prev %d 0 R" % nums[i - 1]
        if i < len(nums) - 1:
            links += " /Next %d 0 R" % nums[i + 1]
        d[nums[i]] = "<< /Title (%s) /Parent 4 0 R%s /Dest [%d 0 R /Fit] >>" \
            % (title, links, ks[page - 1])
    return d


def flat(mid_action, n=5):
    """Five pages; outline one p.1, two p.2, MID (the case's action or
    destination), four p.4, five p.5."""
    d, ks = pages(n)
    d[1] = "<< /Type /Catalog /Pages 2 0 R /Outlines 3 0 R >>"
    items = [("(one)", "/Dest [%d 0 R /Fit]" % ks[0]),
             ("(two)", "/Dest [%d 0 R /Fit]" % ks[1]),
             ("(MID)", mid_action),
             ("(four)", "/Dest [%d 0 R /Fit]" % ks[3]),
             ("(five)", "/Dest [%d 0 R /Fit]" % ks[4])]
    nums = list(range(4, 4 + len(items)))
    d[3] = "<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" \
        % (nums[0], nums[-1], len(items))
    for i, (title, action) in enumerate(items):
        prev = "/Prev %d 0 R" % nums[i - 1] if i else ""
        nxt = "/Next %d 0 R" % nums[i + 1] if i < len(items) - 1 else ""
        d[nums[i]] = "<< /Title %s /Parent 3 0 R %s %s %s >>" \
            % (title, prev, nxt, action)
    return build(d)


def tree_pdf(npages, spec, extra=None):
    """`npages` pages and a nested outline from [(depth, title, target)]:
    target a 1-based page, a raw action or destination, or None (none). A
    title "!LOST..." has its object's header broken (as SD-7). `extra`:
    more objects, last (it may replace the catalog, 1)."""
    d, ks = pages(npages, first=1000)
    d[1] = "<< /Type /Catalog /Pages 2 0 R /Outlines 3 0 R >>"
    nodes = [(10 + i, dep, t, tg) for i, (dep, t, tg) in enumerate(spec)]
    parent, children, stack = {}, {3: []}, [(3, -1)]
    for num, dep, _t, _tg in nodes:
        while stack[-1][1] >= dep:
            stack.pop()
        parent[num] = stack[-1][0]
        children.setdefault(stack[-1][0], []).append(num)
        children.setdefault(num, [])
        stack.append((num, dep))
    corrupt = set()
    for num, dep, title, target in nodes:
        sib = children[parent[num]]
        j = sib.index(num)
        parts = ["/Parent %d 0 R" % parent[num]]
        if title.startswith("!LOST"):
            corrupt.add(num)
            title = title[5:]
        parts.append("/Title (%s)" % title)
        if j:
            parts.append("/Prev %d 0 R" % sib[j - 1])
        if j < len(sib) - 1:
            parts.append("/Next %d 0 R" % sib[j + 1])
        if children[num]:
            parts.append("/First %d 0 R /Last %d 0 R /Count %d"
                         % (children[num][0], children[num][-1],
                            len(children[num])))
        if isinstance(target, int):
            parts.append("/Dest [%d 0 R /Fit]" % ks[target - 1])
        elif target:
            parts.append(target)
        d[num] = "<< %s >>" % " ".join(parts)
    top = children[3]
    d[3] = "<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" \
        % (top[0], top[-1], len(top))
    d.update(extra or {})
    return build(d, corrupt=corrupt)


# outline-foreign rev 3.1's spans: page p of tree_pdf is object 999 + p; 999
# is a page deleted under the outline (mupdf deletePage's shape: /Parent 2 0 R,
# not in /Kids); _xyz(p, y) names the point y pt below page p's top (300 pt).
DELETED = {999: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] >>"}
_GONE = "/Dest [999 0 R /Fit]"
_NAMED = dict(DELETED)
_NAMED.update({
    1: "<< /Type /Catalog /Pages 2 0 R /Outlines 3 0 R /Dests 998 0 R >>",
    998: "<< /gone [999 0 R /XYZ 0 200 null] >>"})


def _xyz(page, y):
    return "/Dest [%d 0 R /XYZ 0 %d null]" % (999 + page, 300 - y)


def _cases():
    c = {}
    c["A_clean"] = build(base3())
    c["B_hdr_broken"] = build(base3(), corrupt={5})
    c["C_offset_stale"] = build(base3(), shift={5})
    c["D_no_title"] = build(base3(titles=("(Item one)", None,
                                          "(Item three)")))
    for name, title, extra in (("E1_title_empty", "()", None),
                               ("E2_title_name", "/Foo", None),
                               ("E3_title_num", "42", None),
                               ("E4_title_utf16", "<FEFF00C400DF>", None),
                               ("E5_title_indirect", "10 0 R",
                                {10: "(Indirect two)"}),
                               ("E8_title_null", "null", None)):
        c[name] = build(base3(titles=("(Item one)", title, "(Item three)"),
                              extra=extra))
    c["E6_title_ref_free"] = build(
        base3(titles=("(Item one)", "11 0 R", "(Item three)")), free={11})
    c["E7_title_ref_lost"] = build(
        base3(titles=("(Item one)", "10 0 R", "(Item three)"),
              extra={10: "(Indirect two)"}), corrupt={10})
    b = base3()
    c["F_next_cycle"] = build(_replace(b, 6, "/Prev 5 0 R",
                                       "/Prev 5 0 R /Next 4 0 R"))
    c["F2_next_self"] = build(_replace(b, 5, "/Next 6 0 R", "/Next 5 0 R"))
    c["G_first_cycle"] = build(_replace(
        b, 5, ">>", " /First 4 0 R /Last 4 0 R /Count 1 >>"))
    c["H1_last_mismatch"] = build(_replace(b, 3, "/Last 6 0 R", "/Last 5 0 R"))
    c["H2_count_wrong"] = build(_replace(b, 3, "/Count 3", "/Count 9"))
    c["H3_prev_wrong"] = build(_replace(b, 6, "/Prev 5 0 R", "/Prev 4 0 R"))
    c["H4_parent_wrong"] = build(_replace(b, 5, "/Parent 3 0 R",
                                          "/Parent 4 0 R"))
    c["I1_next_free"] = build(_replace(b, 4, "/Next 5 0 R", "/Next 11 0 R"),
                              free={11})
    c["I2_next_beyond"] = build(_replace(b, 4, "/Next 5 0 R", "/Next 99 0 R"))
    c["J_next_int"] = build(_replace(b, 4, "/Next 5 0 R", "/Next 7"))
    c["I3_first_free"] = build(_replace(b, 3, "/First 4 0 R",
                                        "/First 11 0 R"), free={11})
    c["K0_named_clean"] = _named()
    c["K1_nametree_lost"] = _named(corrupt={14})
    c["K2_nametree_stale"] = _named(shift={14})
    d = _replace(b, 5, "/Dest [21 0 R /Fit]", "/Dest 15 0 R")
    d[15] = "[21 0 R /Fit]"
    c["K3_dest_indirect_stale"] = build(d, shift={15})
    c["K4_dest_indirect_lost"] = build(d, corrupt={15})
    c["L1_page2_lost"] = build(base3(), corrupt={21})
    c["L2_page2_stale"] = build(base3(), shift={21})
    d = _replace(b, 5, "/Dest [21 0 R /Fit]", "/A 16 0 R")
    d[16] = "<< /S /GoTo /D [21 0 R /Fit] >>"
    c["K5_action_stale"] = build(d, shift={16})
    c["M1_uri_item"] = build(_replace(
        b, 5, "/Dest [21 0 R /Fit]", "/A << /S /URI /URI (http://x.invalid/) >>"))
    d = _replace(b, 5, "/Dest [21 0 R /Fit]", "/Dest [30 0 R /Fit]")
    d[30] = "<< /Type /Page /MediaBox [0 0 1 1] >>"
    c["M2_dest_not_in_tree"] = build(d)
    c["N1_prerepaired_hdr"] = build(base3(), corrupt={5}, bad_startxref=True)
    c["N2_prerepaired_nametree_lost"] = _named(corrupt={14}).replace(
        b"startxref\n", b"startxref\n9")
    nested = _nested(5, [("1.1", 2), ("1.2", 3), ("1.3", 4)])
    c["O_nested_break"] = build(nested, corrupt={7})
    c["O0_nested_clean"] = build(nested)
    d = base3(catalog_extra="/Names 12 0 R")
    d[5] = d[5].replace("/Dest [21 0 R /Fit]", "/Dest (nosuch)")
    d[12] = "<< /Dests 13 0 R >>"
    d[13] = "<< /Names [(one) [20 0 R /Fit]] >>"
    c["M3_dangling_named"] = build(d)
    c["M4_label_only"] = build(_replace(b, 5, " /Dest [21 0 R /Fit]", ""))
    c["M5_no_title_no_dest"] = build(_replace(
        _replace(b, 5, "/Title (Item two)", ""), 5, " /Dest [21 0 R /Fit]", ""))
    two = _nested(4, [("1.1", 2), ("1.2", 3)])
    c["O2_nested_first_lost"] = build(two, corrupt={6})
    c["O3_nested_last_child_lost"] = build(two, corrupt={7})
    for name, action in (
            ("q01_uri_empty", "/A << /S /URI /URI () >>"),
            ("q02_dest_emptyarr", "/Dest []"),
            ("q03_dest_null", "/Dest null"),
            ("q04_dest_number", "/Dest 7"),
            ("q05_dest_dangling_ref", "/Dest [99 0 R /Fit]"),
            ("q06_dest_int_page_inrange", "/Dest [2 /Fit]"),
            ("q07_dest_int_page_out", "/Dest [40 /Fit]"),
            ("q08_named_next", "/A << /S /Named /N /NextPage >>"),
            ("q09_goto_nosuch", "/A << /S /GoTo /D (nosuch) >>"),
            ("q10_dest_name_nodests", "/Dest /NoSuch"),
            ("q11_gotor_p0", "/A << /S /GoToR /F (x.pdf) /D [0 /Fit] >>"),
            ("q12_uri_hash", "/A << /S /URI /URI (#page=3) >>"),
            ("q13_launch", "/A << /S /Launch /F (x.pdf) >>"),
            ("q14_gotor_p4", "/A << /S /GoToR /F (x.pdf) /D [4 /Fit] >>"),
            ("q15_uri_relative", "/A << /S /URI /URI (page3.html) >>"),
            ("q16_none", ""),
            ("q17_js", "/A << /S /JavaScript /JS (this.pageNum=2) >>"),
            ("q18_dest_to_pages_node", "/Dest [2 0 R /Fit]"),
            ("q19_dest_to_catalog", "/Dest [1 0 R /Fit]"),
            ("q20_gotoe", "/A << /S /GoToE /D [0 /Fit] /T << /R /C /N (a) >> >>"),
            ("q21_gotor_p40", "/A << /S /GoToR /F (x.pdf) /D [40 /Fit] >>"),
            ("q22_launch_uri_page", "/A << /S /URI /URI (#page=40) >>"),
            ("q23_gotor_named", "/A << /S /GoToR /F (x.pdf) /D (chap2) >>"),
            ("q24_dest_int_neg", "/Dest [-1 /Fit]")):
        c[name] = flat(action)
    # outline-foreign (~/.claude-scratch/pdfpane/outline-foreign/design.md):
    # explicit destinations to page objects outside the page tree, beside real
    # page-1 ones; f3/f4 in a tree mupdf cannot map (page 3's object lost).
    orphan = {30: "<< /Type /Page /Parent 31 0 R /MediaBox [0 0 1 1] >>",
              31: "<< /Type /Pages /Kids [30 0 R] /Count 1 >>"}
    c["f1_page1_xyz"] = build(_replace(b, 4, "/Dest [20 0 R /Fit]",
                                       "/Dest [20 0 R /XYZ 10 200 null]"))
    d = _replace(b, 5, "/Dest [21 0 R /Fit]", "/Dest [30 0 R /Fit]")
    d.update(orphan)
    c["f2_orphan_parent"] = build(d)
    c["f3_slow_foreign"] = build(d, corrupt={22})
    d = dict(d)
    d[20] = ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
             "/Annots [40 0 R 41 0 R 42 0 R 43 0 R] >>")
    for k, target in enumerate(("30 0 R", "20 0 R", "null", "2.0")):
        d[40 + k] = ("<< /Type /Annot /Subtype /Link /Rect [%d 10 %d 30] "
                     "/Dest [%s /XYZ 0 200 null] >>"
                     % (10 + 50 * k, 50 + 50 * k, target))
    c["f4_slow_links"] = build(d, corrupt={22})
    d = base3()
    for n in (4, 5, 6):
        d[n] = d[n].replace("/Dest [%d 0 R /Fit]" % (16 + n), "/Dest [30 0 R /Fit]")
    d[30] = "<< /Type /Page /MediaBox [0 0 1 1] >>"
    c["f5_all_foreign"] = build(d)
    c["f6_null_target"] = flat("/Dest [null /Fit]")
    c["f7_real_target"] = flat("/Dest [1.0 /XYZ 0 100 null]")
    c["f8_real_zero"] = build(_replace(b, 4, "/Dest [20 0 R /Fit]",
                                       "/Dest [0.0 /XYZ 10 200 null]"))
    # A page deleted under an outline that kept it (mupdf's deletePage: the
    # page keeps /Parent 2 0 R but left /Kids).
    d = _replace(b, 5, "/Dest [21 0 R /Fit]", "/Dest [30 0 R /XYZ 0 200 null]")
    d[30] = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] >>"
    c["f9_deleted_page"] = build(d)
    for name, (n, spec) in (
            ("r1_appendix_first", (60, [(0, "Appendix A", 50), (0, "Ch1", 3),
                                        (0, "Ch2", 15), (0, "Ch3", 30),
                                        (0, "Appendix B", 55)])),
            ("r2_backcover_second", (40, [(0, "Cover", 1), (0, "Back cover", 40),
                                          (0, "Contents", 2), (0, "Ch1", 4),
                                          (0, "Ch2", 20)])),
            ("r3_titlepage_last", (40, [(0, "Ch1", 3), (0, "Ch2", 15),
                                        (0, "Ch3", 30), (0, "Title page", 1)])),
            ("r4_contents_back", (40, [(0, "Contents", 2), (0, "Ch1", 4),
                                       (1, "1.1", 6), (0, "Ch2", 20),
                                       (1, "Back to contents", 2),
                                       (1, "2.1", 22), (0, "Ch3", 30)])),
            ("r5_index_first_children", (40, [(0, "Index", 38), (1, "A", 38),
                                              (1, "B", 39), (0, "Ch1", 2),
                                              (0, "Ch2", 20)])),
            ("r6_parent_after_children", (30, [(0, "Part I", 10), (1, "Ch1", 3),
                                               (1, "Ch2", 12),
                                               (0, "Part II", 20),
                                               (1, "Ch3", 21)])),
            ("b1_lost_depth2", (30, [(0, "Ch1", 1), (1, "1.1", 3),
                                     (2, "!LOST1.1.1", 5), (2, "1.1.2", 7),
                                     (1, "1.2", 10), (0, "Ch2", 20)])),
            ("b2_hole_depth2", (30, [(0, "Ch1", 1), (1, "1.1", 3),
                                     (2, "1.1.1", None), (2, "1.1.2", 7),
                                     (1, "1.2", 10), (0, "Ch2", 20)])),
            ("b3_hole_parent_children", (30, [(0, "Ch1", 1), (0, "Part", None),
                                              (1, "Ch2", 10), (1, "Ch3", 15),
                                              (0, "Ch4", 25)])),
            ("b4_hole_last_child", (30, [(0, "Ch1", 1), (1, "1.1", 3),
                                         (1, "1.2", None), (0, "Ch2", 20)])),
            ("b5_children_same_page", (30, [(0, "Ch1", 5), (1, "1.1", 5),
                                            (1, "!LOST1.2", 5), (0, "Ch2", 20)])),
            ("b6_hole_children_all_holes", (30, [(0, "Ch1", 1), (0, "Part", None),
                                                 (1, "Ch2", None), (1, "Ch3", 15),
                                                 (0, "Ch4", 25)])),
            ("b7_hole_then_ooo", (30, [(0, "Ch1", 1), (0, "X", None),
                                       (0, "Ch2", 10), (0, "Wrong", 2),
                                       (0, "Ch3", 20)])),
            ("b8_lost_parent_first", (30, [(0, "Ch1", 1), (1, "1.1", 3),
                                           (0, "Ch2", 10), (1, "!LOST2.1", 12),
                                           (1, "2.2", 15), (0, "Ch3", 20)])),
            ("c1_cut_after_forward", (60, [(0, "Ch1", 2), (0, "Appendix", 50),
                                           (0, "!LOSTCh2", 10), (0, "Ch3", 20)])),
            ("g4_two_defects", (210, [(0, "Ch1", 3), (0, "Ch2", 200),
                                      (0, "X", 1), (0, "Ch3", 20)])),
            # The review's F1: a web link, then a lost item, then entries
            # that point to pages -- never read.
            ("f10_deleted_inside", (5, [(0, "Ch1", _xyz(1, 100)), (0, "Ch2", _GONE),
                                        (0, "Ch3", _xyz(3, 100)), (0, "Ch4", 4)])),
            ("f11_same_page", (3, [(0, "Ch1", _xyz(1, 100)), (0, "Ch2", _GONE),
                                   (0, "Ch3", _xyz(1, 200)), (0, "Ch4", 3)])),
            ("f12_out_of_order", (6, [(0, "Late", _xyz(5, 100)), (0, "F", _GONE),
                                      (0, "Early", _xyz(2, 200))])),
            ("f13_two_in_a_row", (5, [(0, "Ch1", _xyz(1, 100)), (0, "F1", _GONE),
                                      (0, "F2", _GONE), (0, "Ch4", _xyz(4, 100))])),
            ("f14_foreign_parent", (5, [(0, "Ch1", _xyz(1, 100)), (0, "Part", _GONE),
                                        (1, "c1", _xyz(3, 100)), (1, "c2", 4)])),
            ("f15_first_foreign", (5, [(0, "F", _GONE), (0, "Ch2", _xyz(3, 100)),
                                       (0, "Ch3", 4)])),
            ("f16_last_foreign", (4, [(0, "Ch1", _xyz(1, 100)), (0, "Ch2", _xyz(2, 100)),
                                      (0, "F", _GONE)])),
            ("f17_titles", (4, [(0, "Ch1", _xyz(1, 100)), (0, "F", _GONE),
                                (0, "Ch3", _xyz(3, 100)), (1, "3.1", _xyz(3, 200))])),
            # A NAMED destination (a PDF 1.1 catalog /Dests) to the deleted page.
            ("f18_named_deleted", (5, [(0, "Ch1", _xyz(1, 100)), (0, "Ch2", "/Dest /gone"),
                                       (0, "Ch3", _xyz(3, 100)), (0, "Ch4", 4)])),
            ("xcut_web_then_break", (3, [
                (0, "Web", "/A << /S /URI /URI (http://x.invalid/) >>"),
                (0, "!LOSTCh1", 2), (0, "Ch2", 3)]))):
        c[name] = tree_pdf(n, spec, _NAMED if name == "f18_named_deleted"
                           else DELETED if name.startswith("f") else None)
    return c


def big_explicit(path, pages, items, foreign):
    """F10's fixture (outline-foreign): `pages` pages and a flat outline of
    `items` explicit /XYZ entries -- to page objects outside the tree (each
    with an orphan /Parent, as a merge leaves) when `foreign`, else to the
    real pages 2.. (never page 1: no entry asks the raw check)."""
    objs = {}
    p0, f0 = 10, 10 + pages
    orphan = f0 + pages
    for i in range(pages):
        objs[p0 + i] = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>"
        objs[f0 + i] = ("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] >>"
                        % orphan)
    objs[orphan] = "<< /Type /Pages /Count %d /Kids [%s] >>" % (
        pages, " ".join("%d 0 R" % (f0 + i) for i in range(pages)))
    outl, first = orphan + 1, orphan + 2
    for k in range(items):
        target = f0 + k % pages if foreign else p0 + 1 + k % (pages - 1)
        s = "<< /Title (Item %d) /Parent %d 0 R /Dest [%d 0 R /XYZ 72 %d null]" % (
            k, outl, target, 700 - (k % 30) * 20)
        if k:
            s += " /Prev %d 0 R" % (first + k - 1)
        if k < items - 1:
            s += " /Next %d 0 R" % (first + k + 1)
        objs[first + k] = s + " >>"
    objs[outl] = "<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (
        first, first + items - 1, items)
    objs[1] = "<< /Type /Catalog /Pages 2 0 R /Outlines %d 0 R >>" % outl
    objs[2] = "<< /Type /Pages /Count %d /Kids [%s] >>" % (
        pages, " ".join("%d 0 R" % (p0 + i) for i in range(pages)))
    with open(path, "wb") as fh:
        fh.write(build(objs))


def write_all(folder):
    """Every case written into `folder`: {name: path}."""
    paths = {}
    for name, data in sorted(_cases().items()):
        path = os.path.join(folder, name + ".pdf")
        with open(path, "wb") as fh:
            fh.write(data)
        paths[name] = path
    return paths
