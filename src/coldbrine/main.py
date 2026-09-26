import sys
from PySide6.QtWidgets import QApplication
from .editor.editor import EditorWindow
from .editor.welcome import WelcomeWindow
from .theme import apply_theme
from .project.settings import get_theme_id


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Coldbrine")
    app.setOrganizationName("Coldbrine")
    app.setStyle("Fusion")
    apply_theme(get_theme_id())

    windows: dict[str, object] = {}

    def open_editor(path: str | None = None) -> None:
        editor = EditorWindow()
        if path:
            editor.load_path(path)
        editor.show()
        windows["editor"] = editor
        windows.pop("welcome", None)

    welcome = WelcomeWindow()
    welcome.new_requested.connect(lambda: (open_editor(), welcome.close()))
    welcome.open_requested.connect(lambda p: (open_editor(p), welcome.close()))
    welcome.show()
    windows["welcome"] = welcome

    sys.exit(app.exec())