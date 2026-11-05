"""The scan behind the clone inventory (design v4.3.1, section 2.6c).

Every place in core/ and boot.py that may assume "a Viewer is one view": the
Viewer's own view and its per-view fields, another object's `.view`, per-view
fields and methods read on a Viewer, `for_view`, `_tab`, timers, bare uses of
the Viewer's view, id-keyed state, settings by key string, `active_view`,
`getattr` by a view api's name, and `VIEWERS` outside `for_view`.

The kinds and their `what` strings are native-open's scan.py and scan2.py,
so tests/clone_inventory.txt (made by them on master 6657836) matches by
(file, function, kind, what); three blind spots closed since (the review of
C6b, P1): `x.view` is keyed by the api it calls, a getattr naming "view"
counts, and `vars(...)["view"]` and a `for_view` not called (an alias of
it) are kinds of their own. A hit is one tuple:
(file, line, function, kind, what).
"""

import ast
import os

FIELDS = {
    "visible", "back", "forward", "restore", "select", "selected_by_us",
    "suffix_watcher", "anchor", "h_anchor", "last_position", "destinations",
    "last_anchor", "_status_line", "host_line_y", "reader_position",
    "remembered_position", "remembered_page", "current_page", "landing_waits",
    "_scroll_to", "goto", "scroll_by", "scroll_to_end", "go_back",
    "go_forward", "push_history", "restore_anchor", "update_status",
    "_set_sync_status", "remember_place", "reveal_hit", "take_focus",
    "clone_goto", "clone_range", "from_clone", "to_clone"}

# Per-view fields the Viewer reads through `self` (scan.py's pass 2).
SELF_FIELDS = {
    "visible", "back", "forward", "restore", "selected_by_us",
    "suffix_watcher", "anchor", "h_anchor", "last_position", "destinations",
    "last_anchor", "_status_line", "last_refit", "ps"}

# View apis a getattr may name (scan2.py), and the view itself (P1).
NAMES = {
    "view",
    "visible", "back", "forward", "restore", "select", "selected_by_us",
    "suffix_watcher", "anchor", "h_anchor", "last_position", "destinations",
    "last_anchor", "viewport_position", "set_viewport_position",
    "viewport_extent", "layout_extent", "sel", "set_status", "settings",
    "text_to_layout", "window_to_layout", "element", "id", "window",
    "is_valid"}


def files(root):
    core = os.path.join(root, "core")
    return [os.path.join("core", name) for name in sorted(os.listdir(core))
            if name.endswith(".py")] + ["boot.py"]


def _parents(tree):
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child._parent = node


class _Scan(ast.NodeVisitor):

    def __init__(self, path, out):
        self.path = path
        self.out = out
        self.classes = []
        self.functions = []

    def visit_ClassDef(self, node):
        self.classes.append(node.name)
        self.generic_visit(node)
        self.classes.pop()

    def visit_FunctionDef(self, node):
        self.functions.append(node.name)
        self.generic_visit(node)
        self.functions.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def where(self):
        return ((self.classes[-1] + ".") if self.classes else "") \
            + (self.functions[0] if self.functions else "<module>")

    def add(self, node, kind, what):
        self.out.append((self.path, node.lineno, self.where(), kind, what))

    def visit_Attribute(self, node):
        source = ast.unparse(node.value)
        inside = self.classes[-1] if self.classes else ""
        if inside == "Viewer" and source == "self.view":
            self.add(node, "viewer.self.view", node.attr)
        elif node.attr == "view" and source not in ("self",):
            # Keyed by the api it calls (P1): a new read through a
            # `viewer.view` already inventoried in the same function is a
            # new key.
            parent = getattr(node, "_parent", None)
            called = ("." + parent.attr
                      if isinstance(parent, ast.Attribute)
                      and parent.value is node else "")
            self.add(node, "x.view", source + ".view" + called)
        elif node.attr == "view" and source == "self" \
                and inside not in ("Viewer",) \
                and not inside.endswith("Command") \
                and inside not in ("PdfPaneBase", "_ReadsTheTab"):
            self.add(node, "self.view(other class)", inside)
        if node.attr == "for_view" and self._not_called(node):
            self.add(node, "for_view.bare",
                     ast.unparse(getattr(node, "_parent", node))[:40])
        if node.attr in FIELDS and source != "self" \
                and not source.startswith("self.view"):
            on = "viewer" if ("view" in source.lower() or source in (
                "v", "held", "orphan", "heir", "tab", "viewer")) else "other"
            self.add(node, "field.on." + on, source + "." + node.attr)
        # scan2: the Viewer's view other than as a call's receiver.
        if inside == "Viewer" and node.attr == "view" \
                and isinstance(node.value, ast.Name) \
                and node.value.id == "self":
            parent = getattr(node, "_parent", None)
            if not (isinstance(parent, ast.Attribute)
                    and parent.value is node):
                context = ("arg of " + ast.unparse(parent.func)[:40]
                           if isinstance(parent, ast.Call)
                           else type(parent).__name__)
                self.add(node, "viewer.bare.self.view", context)
        self.generic_visit(node)

    def visit_Call(self, node):
        function = ast.unparse(node.func)
        args = node.args
        if function.endswith("for_view"):
            self.add(node, "for_view", ast.unparse(node)[:60])
        if function in ("_tab", "findui._tab"):
            self.add(node, "_tab", ast.unparse(node)[:60])
        timer = function.endswith("set_timeout") \
            or function.endswith("set_timeout_async")
        if timer:
            body = ast.unparse(args[0]) if args else ""
            if "view" in body:
                self.add(node, "timer.view", body[:70])
        # scan2
        last = function.split(".")[-1]
        if any(isinstance(arg, ast.Call)
               and ast.unparse(arg.func).endswith(".id") for arg in args) \
                and last in ("get", "add", "discard", "pop", "setdefault",
                             "remove"):
            self.add(node, "id.keyed", function)
        if last in ("get", "set", "erase", "has") \
                and ".settings()" in function and args \
                and isinstance(args[0], ast.Constant) \
                and isinstance(args[0].value, str) \
                and args[0].value.startswith(("pdf_pane", "pdfpane")):
            self.add(node, "settings.key", args[0].value)
        if function.endswith("active_view"):
            self.add(node, "active_view", function)
        if timer and args:
            self.add(node, "timer.any", ast.unparse(args[0])[:60])
        if function == "getattr" and len(args) > 1 \
                and isinstance(args[1], ast.Constant) \
                and args[1].value in NAMES:
            self.add(node, "getattr.name", args[1].value)
        self.generic_visit(node)

    def visit_Compare(self, node):
        for op, right in zip(node.ops, node.comparators):
            if isinstance(op, (ast.In, ast.NotIn)) \
                    and isinstance(node.left, ast.Call) \
                    and ast.unparse(node.left.func).endswith(".id"):
                self.add(node, "id.keyed", "in " + ast.unparse(right)[:30])
        self.generic_visit(node)

    def visit_Subscript(self, node):
        # vars(...)["view"] reaches a view as getattr does (P1).
        if isinstance(node.value, ast.Call) \
                and ast.unparse(node.value.func) == "vars" \
                and isinstance(node.slice, ast.Constant) \
                and node.slice.value == "view":
            self.add(node, "vars.view", ast.unparse(node)[:40])
        if isinstance(node.slice, ast.Call) \
                and ast.unparse(node.slice.func).endswith(".id"):
            self.add(node, "id.keyed", ast.unparse(node.value)[:30] + "[id]")
        if ast.unparse(node.value).endswith("VIEWERS") \
                and self.where().split(".")[-1] != "for_view":
            self.add(node, "VIEWERS.direct", ast.unparse(node)[:40])
        self.generic_visit(node)

    def _not_called(self, node):
        parent = getattr(node, "_parent", None)
        return not (isinstance(parent, ast.Call) and parent.func is node)

    def visit_Name(self, node):
        if node.id == "for_view" and self._not_called(node):
            self.add(node, "for_view.bare",
                     ast.unparse(getattr(node, "_parent", node))[:40])
        if node.id == "VIEWERS" \
                and self.where().split(".")[-1] != "for_view":
            parent = getattr(node, "_parent", None)
            if not isinstance(parent, ast.Subscript):
                self.add(node, "VIEWERS.direct",
                         ast.unparse(parent)[:40] if parent is not None
                         else "VIEWERS")
        self.generic_visit(node)


def scan(root):
    """Every hit, once per (file, line, kind) for timers (scan.py's
    `timer.view` wins over scan2's `timer.any` at the same line)."""
    hits = []
    for path in files(root):
        with open(os.path.join(root, path), encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), path)
        _parents(tree)
        _Scan(path, hits).visit(tree)
        if path == os.path.join("core", "viewer.py"):
            for cls in tree.body:
                if not (isinstance(cls, ast.ClassDef) and cls.name == "Viewer"):
                    continue
                for method in cls.body:
                    if not isinstance(method, ast.FunctionDef):
                        continue
                    for node in ast.walk(method):
                        if isinstance(node, ast.Attribute) \
                                and ast.unparse(node.value) == "self" \
                                and node.attr in SELF_FIELDS:
                            hits.append((path, node.lineno,
                                         "Viewer." + method.name,
                                         "viewer.self.field", node.attr))
    timers = {(f, line) for f, line, w, kind, what in hits
              if kind == "timer.view"}
    return [hit for hit in hits
            if not (hit[3] == "timer.any" and (hit[0], hit[1]) in timers)]


def inventory(path):
    """{(file, function, kind, what): (class, why)} from an inventory file."""
    rows = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 6:
                continue
            location, function, kind, what, klass, why = parts
            rows[(location.split(":")[0], function, kind, what)] = (klass, why)
    return rows
