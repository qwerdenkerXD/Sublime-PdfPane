"""page_appearance for probes that drive a Viewer by hand (hue rev3).

Through the SETTING, never the Viewer's attribute: a probe that sets
`viewer.appearance` by hand tests a state the next restyle() undoes (the
UI attack's F3), so its "tinted" rows could pass on a page never tinted.
`appear` writes the setting and resolves the tab the way restyle() does
(viewer.resolve_for on the tab's own style), then rebuilds the placeholder,
the failed sheet, the edge and the bands from it.
"""
import PdfPane.core.viewer as V


def appear(viewer, value, style=None):
    """`value` (None: the setting erased) shown on `viewer`; what it draws."""
    settings = V.settings()
    if value is None:
        settings.erase(V.APPEARANCE_SETTING)
    else:
        settings.set(V.APPEARANCE_SETTING, value)
    V._previewed[0] = None
    style = style if style is not None else viewer.view.style()
    viewer.appearance, viewer.appearance_why = V.resolve_for(
        V.shown_appearance(), style, viewer.backend)
    viewer.refresh_placeholder(style)
    return viewer.appearance
