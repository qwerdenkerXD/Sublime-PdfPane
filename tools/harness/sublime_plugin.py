import re


def _command_name(cls):
    """As Sublime derives it (sublime_plugin.Command.name): FooBarCommand
    -> foo_bar."""
    name = re.sub(r"(?<!^)(?=[A-Z])", "_", cls.__name__).lower()
    return name[:-8] if name.endswith("_command") else name


class TextCommand:
    def __init__(self, view=None): self.view = view
    def name(self): return _command_name(type(self))
class WindowCommand:
    def __init__(self, window=None): self.window = window
    def name(self): return _command_name(type(self))
class ApplicationCommand: pass
class EventListener: pass
# Every TextCommand class registered, in load order, as the real module
# keeps them: printing.py walks it to find the html_print it hands on to.
# Empty here unless a probe fills it.
text_command_classes = []
