from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from .. import ASSETS

# Shared widget geometry lives in style.qss. These palettes supply light and dark colors.
COLORS = {
    "canvas": ("#eef3f8", "#0e1722"),
    "surface": ("#ffffff", "#152231"),
    "alternate": ("#f5f8fc", "#192939"),
    "panel": ("#eaf0f7", "#203246"),
    "hover": ("#e3edf6", "#263b50"),
    "pressed": ("#d7e6f2", "#2c4660"),
    "border": ("#cbd8e5", "#344a60"),
    "divider": ("#dbe5ef", "#2a4054"),
    "border-hover": ("#92b1c9", "#517490"),
    "text": ("#172c40", "#e8f2fb"),
    "muted": ("#4e6378", "#acc0d3"),
    "accent": ("#08729c", "#177da8"),
    "accent-hover": ("#086383", "#137296"),
    "accent-pressed": ("#09516f", "#145e81"),
    "accent-tint": ("#dceef9", "#22445e"),
    "accent-tint-hover": ("#cde8f7", "#2a506c"),
    "accent-text": ("#094e71", "#c2edff"),
    "focus": ("#097ca8", "#6fcaed"),
    "danger": ("#a62f49", "#aa4560"),
    "danger-hover": ("#8d233d", "#b94c6a"),
    "danger-text": ("#9e2b43", "#ffabc1"),
    "danger-tint": ("#fae9ef", "#422838"),
    "red-tint": ("#ffeded", "#44272e"),
    "red-border": ("#ed9a9a", "#a94c56"),
    "red-text": ("#9f2025", "#ffb5b5"),
    "yellow-tint": ("#fff4c4", "#40351a"),
    "yellow-border": ("#e5bf45", "#98762c"),
    "yellow-text": ("#735000", "#ffe185"),
    "green-tint": ("#def7e9", "#163b32"),
    "green-border": ("#78c7a2", "#318565"),
    "green-text": ("#09633f", "#9af1c6"),
    "disabled": ("#edf2f7", "#172635"),
    "disabled-text": ("#738598", "#879cae"),
    "thumb": ("#aec1d1", "#496a81"),
    "thumb-hover": ("#829eb6", "#658aa1"),
}


def apply_theme(theme: str) -> None:
    app = QApplication.instance()
    dark = theme == "dark"
    colors = {name: pair[int(dark)] for name, pair in COLORS.items()}
    palette = app.style().standardPalette()
    role = QPalette.ColorRole
    for color_role, name in (
        (role.Window, "canvas"),
        (role.WindowText, "text"),
        (role.Base, "surface"),
        (role.AlternateBase, "alternate"),
        (role.Text, "text"),
        (role.Button, "surface"),
        (role.ButtonText, "text"),
        (role.Mid, "border"),
        (role.Accent, "focus"),
        (role.Highlight, "accent-tint"),
        (role.HighlightedText, "accent-text"),
        (role.PlaceholderText, "muted"),
        (role.ToolTipBase, "panel"),
        (role.ToolTipText, "text"),
        (role.Link, "accent-text"),
    ):
        palette.setColor(color_role, QColor(colors[name]))
    for color_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(
            QPalette.ColorGroup.Disabled, color_role, QColor(colors["disabled-text"])
        )

    tokens = {
        **colors,
        "chevron": (
            ASSETS / ("chevron-dark.png" if dark else "chevron-light.png")
        ).as_posix(),
        "checkmark": (ASSETS / "checkmark.png").as_posix(),
    }
    stylesheet = (ASSETS / "style.qss").read_text(encoding="utf-8")
    for name, value in tokens.items():
        stylesheet = stylesheet.replace(f"@{name}@", value)
    app.setPalette(palette)
    app.setStyleSheet(stylesheet)
