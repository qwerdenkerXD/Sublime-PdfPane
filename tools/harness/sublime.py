LAYOUT_BLOCK = 2
OP_EQUAL = 0
OP_NOT_EQUAL = 1
_pending = []
def set_timeout(fn, delay=0): _pending.append(fn)
def set_timeout_async(fn, delay=0): _pending.append(fn)
def drain(limit=200):
    n = 0
    while _pending and n < limit:
        _pending.pop(0)()
        n += 1
    return n
def status_message(msg): pass
def version(): return "4200"
def platform(): return "linux"
def arch(): return "x64"
class Region:
    def __init__(self, a, b=None): self.a, self.b = a, b if b is not None else a
class Phantom:
    def __init__(self, region, content, layout, on_navigate=None):
        self.content = content
class PhantomSet:
    def __init__(self, view, key): self.phantoms = []
    def update(self, ph): self.phantoms = ph
class _Settings(dict):
    def get(self, k, d=None): return dict.get(self, k, d)
    def add_on_change(self, *a): pass
    def clear_on_change(self, *a): pass
def load_settings(name): return _Settings()
