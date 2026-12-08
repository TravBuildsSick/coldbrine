"""Themed file browser used for every open / save / import / export.

Replaces QFileDialog: a places sidebar (standard folders, the current
project's folder, recently used folders), clickable breadcrumbs, list and
thumbnail-grid views, and a preview pane that shows PNGs and summarises
Coldbrine JSON files (project / rig / limb) before you commit to opening one.

Each call site passes a `kind` ("rig", "limb", "export", ...) and the last
folder used for that kind is remembered, so saving a second rig starts where
the first one went rather than wherever the process happened to launch.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDir, QIdentityProxyModel, QLocale, QModelIndex, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileSystemModel, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter, QStackedWidget,
    QStyle, QToolButton, QTreeView, QVBoxLayout, QWidget,
)

from .. import theme as theme_mod
from ..project.serializer import read_data

FileFilter = tuple[str, tuple[str, ...]]

PROJECT_FILTERS: list[FileFilter] = [("Coldbrine Project", ("*.cold",))]
RIG_FILTERS: list[FileFilter] = [("Coldbrine Rig", ("*.cold",))]
LIMB_FILTERS: list[FileFilter] = [("Coldbrine Limb", ("*.cold",))]
RIG_OR_PROJECT_FILTERS: list[FileFilter] = [("Coldbrine Rig or Project", ("*.cold",))]
PNG_FILTERS: list[FileFilter] = [("PNG Images", ("*.png",))]
WEBP_FILTERS: list[FileFilter] = [("WebP Animation", ("*.webp",))]
MP4_FILTERS: list[FileFilter] = [("MP4 Video", ("*.mp4",))]

_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_THUMB = 88
_PREVIEW = 220
_RECENT_DIRS_KEY = "file_browser/recent_dirs"
_RECENT_DIRS_CAP = 6


def _last_dir(kind: str) -> Path | None:
    raw = QSettings().value(f"file_browser/last_dir/{kind}", "")
    return Path(raw) if raw and Path(raw).is_dir() else None


def _remember_dir(kind: str, folder: Path) -> None:
    settings = QSettings()
    settings.setValue(f"file_browser/last_dir/{kind}", str(folder))
    entries = [str(folder)] + [p for p in _recent_dirs() if p != str(folder)]
    settings.setValue(_RECENT_DIRS_KEY, entries[:_RECENT_DIRS_CAP])


def _recent_dirs() -> list[str]:
    raw = QSettings().value(_RECENT_DIRS_KEY, []) or []
    if isinstance(raw, str):
        raw = [raw]
    return [p for p in raw if p and Path(p).is_dir()]


def _human_size(n: int) -> str:
    return QLocale().formattedDataSize(n)


def _thumbnail(path: str, size: int) -> QPixmap:
    reader = QImageReader(path)
    src = reader.size()
    if src.isValid() and (src.width() > size or src.height() > size):
        reader.setScaledSize(src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio))
    return QPixmap.fromImage(reader.read())


def _describe_file(path: Path) -> str:
    try:
        data = read_data(path)
    except ValueError:
        return "Not a Coldbrine file (or damaged)"
    kind = data.get("type")
    if kind == "coldbrine-rig":
        sk = data.get("skeleton", data)
        return (f"Coldbrine rig\n{len(sk.get('bones', []))} bones · "
                f"{len(sk.get('images', []))} images")
    if kind == "coldbrine-limb":
        return (f"Coldbrine limb “{data.get('name', '?')}”\n{len(data.get('bones', []))} bones · "
                f"{len(data.get('motions', []))} motions")
    if isinstance(data.get("rigs"), list):
        rigs = data["rigs"]
        bones = sum(len(r.get("skeleton", {}).get("bones", [])) for r in rigs if isinstance(r, dict))
        return f"Coldbrine project\n{len(rigs)} rig{'s' if len(rigs) != 1 else ''} · {bones} bones"
    return "Coldbrine file"


class _ThumbnailProxy(QIdentityProxyModel):
    """Swaps the generic file icon for a real thumbnail on image files —
    only while the grid view is showing, since the list view's 16px icons
    gain nothing from decoding every PNG in the folder."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.thumbnails = False
        self._cache: dict[str, QIcon] = {}

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if self.thumbnails and role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            path = self.sourceModel().filePath(self.mapToSource(index))
            if path.lower().endswith(_IMAGE_SUFFIXES):
                icon = self._cache.get(path)
                if icon is None:
                    if len(self._cache) > 400:
                        self._cache.clear()
                    pix = _thumbnail(path, _THUMB)
                    icon = QIcon(pix) if not pix.isNull() else QIcon()
                    self._cache[path] = icon
                if not icon.isNull():
                    return icon
        return super().data(index, role)


class FileBrowser(QDialog):
    def __init__(self, parent, title: str, kind: str, filters: list[FileFilter], *, save: bool,
                 multi: bool = False, default_name: str = "", accept_label: str | None = None,
                 start_dir: Path | None = None, project_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("FileBrowser")
        self._kind = kind
        self._filters = filters or [("All Files", ("*",))]
        self._save = save
        self._multi = multi and not save
        self._project_dir = project_dir if project_dir and project_dir.is_dir() else None
        self._back: list[Path] = []
        self._forward: list[Path] = []
        self._current: Path | None = None
        self.selected_paths: list[Path] = []

        self._fs = QFileSystemModel(self)
        self._fs.setReadOnly(True)
        self._fs.setNameFilterDisables(False)
        self._proxy = _ThumbnailProxy(self)
        self._proxy.setSourceModel(self._fs)
        # QFileSystemModel populates a folder's rows in the background, then
        # re-sorts once more shortly after directoryLoaded fires — a click on
        # what looks like row N right in that window can land on a different
        # file once the reorder lands. _navigate blocks clicking until
        # directoryLoaded fires for that folder (_arm_settle), then this
        # fixed buffer covers the trailing resort landing a beat later.
        #
        # NOT hooked to every later layoutChanged: QFileSystemModel emits
        # those for reasons that don't reorder anything (icons/dates
        # resolving in the background), and disabling on each one turned
        # into a live game of musical chairs — a shift-click's second click
        # could land in one of those windows and get silently dropped,
        # leaving only the first-clicked file selected. One quiet buffer
        # right after the initial load is the actual race; nothing after
        # that has ever been observed to reorder an already-settled folder.
        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.timeout.connect(self._settle_view)
        self._fs.directoryLoaded.connect(self._arm_settle)

        self._build_ui(title, accept_label or ("Save" if save else "Open"))
        self._apply_hidden(False)
        self._apply_filters()
        self._apply_theme()
        theme_mod.theme_manager.theme_changed.connect(self._apply_theme)

        settings = QSettings()
        geometry = settings.value("file_browser/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1020, 620)
        self._set_grid(settings.value("file_browser/grid", kind == "image", type=bool))

        start = _last_dir(kind) or (start_dir if start_dir and start_dir.is_dir() else None) or Path.home()
        self._navigate(start, record=False)
        if save:
            self.name_edit.setText(default_name)
            stem_len = len(Path(default_name).stem)
            self.name_edit.setSelection(0, stem_len)
            self.name_edit.setFocus()
        else:
            self._active_view().setFocus()

    # ------------------------------------------------------------------ UI
    def _build_ui(self, title: str, accept_label: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        self._heading = QLabel(title)
        self._heading.setObjectName("fbHeading")
        root.addWidget(self._heading)

        st = self.style()
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.back_btn = self._tool_btn(st.standardIcon(QStyle.StandardPixmap.SP_ArrowBack), "Back (Alt+Left)",
                                       self._go_back)
        self.fwd_btn = self._tool_btn(st.standardIcon(QStyle.StandardPixmap.SP_ArrowForward),
                                      "Forward (Alt+Right)", self._go_forward)
        self.up_btn = self._tool_btn(st.standardIcon(QStyle.StandardPixmap.SP_ArrowUp),
                                     "Up one folder (Alt+Up / Backspace)", self._go_up)
        for b in (self.back_btn, self.fwd_btn, self.up_btn):
            bar.addWidget(b)

        self._path_stack = QStackedWidget()
        self._crumbs = QWidget()
        self._crumbs.setObjectName("fbCrumbs")
        self._crumbs_layout = QHBoxLayout(self._crumbs)
        self._crumbs_layout.setContentsMargins(4, 0, 4, 0)
        self._crumbs_layout.setSpacing(0)
        self._path_edit = QLineEdit()
        self._path_edit.setPlaceholderText("Type a folder path and press Enter")
        self._path_edit.returnPressed.connect(self._path_entered)
        self._path_edit.editingFinished.connect(lambda: self._path_stack.setCurrentIndex(0))
        self._path_stack.addWidget(self._crumbs)
        self._path_stack.addWidget(self._path_edit)
        self._path_stack.setFixedHeight(30)
        bar.addWidget(self._path_stack, 1)
        bar.addWidget(self._tool_btn(st.standardIcon(QStyle.StandardPixmap.SP_FileDialogContentsView),
                                     "Type a path (Ctrl+L)", self._edit_path))

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter this folder…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFixedWidth(190)
        self.search_edit.textChanged.connect(self._apply_filters)
        bar.addWidget(self.search_edit)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        self.places = QListWidget()
        self.places.setObjectName("fbPlaces")
        self.places.setIconSize(QSize(18, 18))
        self.places.itemClicked.connect(self._place_clicked)
        self._populate_places()
        splitter.addWidget(self.places)

        center = QWidget()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(4)
        view_bar = QHBoxLayout()
        view_bar.setSpacing(4)
        self.new_folder_btn = QPushButton(st.standardIcon(QStyle.StandardPixmap.SP_FileDialogNewFolder),
                                          "New Folder")
        self.new_folder_btn.setToolTip("Create a folder here (Ctrl+Shift+N)")
        self.new_folder_btn.clicked.connect(self._new_folder)
        view_bar.addWidget(self.new_folder_btn)
        view_bar.addStretch()
        self.hidden_btn = self._tool_btn(None, "Show hidden files (Ctrl+H)", self._apply_hidden, text="Hidden",
                                         checkable=True)
        self.list_btn = self._tool_btn(st.standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView),
                                       "Details view", lambda *_: self._set_grid(False), checkable=True)
        self.grid_btn = self._tool_btn(st.standardIcon(QStyle.StandardPixmap.SP_FileDialogListView),
                                       "Thumbnail grid", lambda *_: self._set_grid(True), checkable=True)
        for b in (self.hidden_btn, self.list_btn, self.grid_btn):
            view_bar.addWidget(b)
        center_layout.addLayout(view_bar)

        selection_mode = (QAbstractItemView.SelectionMode.ExtendedSelection if self._multi
                          else QAbstractItemView.SelectionMode.SingleSelection)
        self.tree = QTreeView()
        self.tree.setModel(self._proxy)
        self.tree.setRootIsDecorated(False)
        self.tree.setItemsExpandable(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tree.setSelectionMode(selection_mode)
        self.tree.setColumnHidden(2, True)  # "Type" — the extension already says it
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        self.grid = QListView()
        self.grid.setModel(self._proxy)
        self.grid.setSelectionModel(self.tree.selectionModel())
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setIconSize(QSize(_THUMB, _THUMB))
        self.grid.setGridSize(QSize(_THUMB + 36, _THUMB + 40))
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setWordWrap(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setSelectionMode(selection_mode)

        for view in (self.tree, self.grid):
            view.activated.connect(self._activated)
        self.tree.selectionModel().selectionChanged.connect(self._selection_changed)
        self.tree.selectionModel().currentChanged.connect(lambda *_: self._update_preview())

        self._views = QStackedWidget()
        self._views.addWidget(self.tree)
        self._views.addWidget(self.grid)
        center_layout.addWidget(self._views, 1)
        splitter.addWidget(center)

        preview = QWidget()
        preview.setObjectName("fbPreview")
        preview.setFixedWidth(_PREVIEW + 24)
        pv = QVBoxLayout(preview)
        pv.setContentsMargins(12, 12, 12, 12)
        self.preview_image = QLabel()
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image.setMinimumHeight(_PREVIEW // 2)
        self.preview_name = QLabel()
        self.preview_name.setObjectName("fbPreviewName")
        self.preview_name.setWordWrap(True)
        self.preview_info = QLabel()
        self.preview_info.setObjectName("fbPreviewInfo")
        self.preview_info.setWordWrap(True)
        self.preview_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pv.addWidget(self.preview_image)
        pv.addWidget(self.preview_name)
        pv.addWidget(self.preview_info)
        pv.addStretch()
        splitter.addWidget(preview)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([180, 600, _PREVIEW + 24])
        root.addWidget(splitter, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        bottom.addWidget(QLabel("Save as:" if self._save else "File:"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("file name" if self._save else "select or type a file name")
        self.name_edit.returnPressed.connect(self._accept)
        bottom.addWidget(self.name_edit, 1)
        self.filter_combo = QComboBox()
        for label, patterns in self._filters:
            self.filter_combo.addItem(f"{label} ({' '.join(patterns)})")
        self.filter_combo.currentIndexChanged.connect(self._filter_changed)
        bottom.addWidget(self.filter_combo)
        root.addLayout(bottom)

        buttons = QHBoxLayout()
        self.location_label = QLabel()
        self.location_label.setObjectName("fbLocation")
        buttons.addWidget(self.location_label, 1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.accept_btn = QPushButton(accept_label)
        self.accept_btn.setObjectName("fbAccept")
        self.accept_btn.clicked.connect(self._accept)
        for b in (cancel, self.accept_btn):
            # Enter is routed explicitly (name field, path field, view
            # activation); a default button would steal it from the path
            # field and accept the dialog instead of navigating.
            b.setAutoDefault(False)
            b.setDefault(False)
            buttons.addWidget(b)
        root.addLayout(buttons)

        QShortcut(QKeySequence("Alt+Left"), self, self._go_back)
        QShortcut(QKeySequence("Alt+Right"), self, self._go_forward)
        QShortcut(QKeySequence("Alt+Up"), self, self._go_up)
        QShortcut(QKeySequence("Ctrl+L"), self, self._edit_path)
        QShortcut(QKeySequence("Ctrl+H"), self, self.hidden_btn.toggle)
        QShortcut(QKeySequence("Ctrl+Shift+N"), self, self._new_folder)
        QShortcut(QKeySequence("Ctrl+F"), self, self.search_edit.setFocus)

    def _tool_btn(self, icon, tip: str, slot, *, text: str = "", checkable: bool = False) -> QToolButton:
        btn = QToolButton()
        if icon is not None:
            btn.setIcon(icon)
        if text:
            btn.setText(text)
        btn.setToolTip(tip)
        btn.setCheckable(checkable)
        btn.setAutoRaise(True)
        if checkable:
            btn.toggled.connect(slot)
        else:
            btn.clicked.connect(slot)
        return btn

    def _populate_places(self) -> None:
        st = self.style()
        home = Path.home()
        dir_icon = st.standardIcon(QStyle.StandardPixmap.SP_DirIcon)

        def header(text: str) -> None:
            item = QListWidgetItem(text.upper())
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setData(Qt.ItemDataRole.UserRole + 1, "header")
            self.places.addItem(item)

        def place(label: str, path: Path, icon: QIcon) -> None:
            if path.is_dir():
                item = QListWidgetItem(icon, label)
                item.setData(Qt.ItemDataRole.UserRole, str(path))
                item.setToolTip(str(path))
                self.places.addItem(item)

        if self._project_dir:
            header("Project")
            place(self._project_dir.name or str(self._project_dir), self._project_dir,
                  st.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        header("Places")
        place("Home", home, st.standardIcon(QStyle.StandardPixmap.SP_DirHomeIcon))
        place("Desktop", home / "Desktop", st.standardIcon(QStyle.StandardPixmap.SP_DesktopIcon))
        for name in ("Projects", "Documents", "Downloads", "Pictures", "Videos"):
            place(name, home / name, dir_icon)
        place("Computer", Path("/"), st.standardIcon(QStyle.StandardPixmap.SP_DriveHDIcon))
        recent = [p for p in _recent_dirs() if Path(p) != self._project_dir]
        if recent:
            header("Recent")
            for p in recent:
                place(Path(p).name or p, Path(p), dir_icon)

    def _apply_theme(self, *_args) -> None:
        t = theme_mod
        self.setStyleSheet(f"""
            QDialog#FileBrowser {{ background: {t.ABYSS_HEX}; }}
            QLabel#fbHeading {{ font-size: 16px; font-weight: 600; color: {t.TEXT_HEX}; padding: 0 2px 4px 2px; }}
            QLabel#fbLocation {{ color: {t.TEXT_MUTED_HEX}; }}
            QWidget#fbCrumbs {{
                background: {t.CANVAS_HEX}; border: 1px solid {t.HAIRLINE_HEX}; border-radius: 6px;
            }}
            QWidget#fbCrumbs QPushButton {{
                background: transparent; border: none; border-radius: 4px;
                padding: 3px 7px; color: {t.TEXT_MUTED_HEX};
            }}
            QWidget#fbCrumbs QPushButton:hover {{ background: {t.RAISED_HEX}; color: {t.TEXT_HEX}; }}
            QWidget#fbCrumbs QPushButton[current="true"] {{ color: {t.PLASMA_HEX}; font-weight: 600; }}
            QWidget#fbCrumbs QLabel {{ color: {t.TEXT_DISABLED_HEX}; }}
            QListWidget#fbPlaces {{
                background: {t.PANEL_HEX}; border: 1px solid {t.HAIRLINE_HEX}; border-radius: 6px; padding: 4px;
            }}
            QListWidget#fbPlaces::item {{ padding: 5px 6px; border-radius: 4px; color: {t.TEXT_HEX}; }}
            QListWidget#fbPlaces::item:disabled {{
                color: {t.TEXT_MUTED_HEX}; font-size: 10px; font-weight: 700; padding: 10px 6px 2px 6px;
            }}
            QListWidget#fbPlaces::item:hover {{ background: {t.RAISED_HEX}; }}
            QListWidget#fbPlaces::item:selected {{ background: {t.HAIRLINE_HEX}; color: {t.PLASMA_HEX}; }}
            QWidget#fbPreview {{
                background: {t.PANEL_HEX}; border: 1px solid {t.HAIRLINE_HEX}; border-radius: 6px;
            }}
            QLabel#fbPreviewName {{ font-weight: 600; color: {t.TEXT_HEX}; }}
            QLabel#fbPreviewInfo {{ color: {t.TEXT_MUTED_HEX}; }}
            QToolButton {{ border-radius: 4px; padding: 3px 6px; color: {t.TEXT_HEX}; }}
            QToolButton:hover {{ background: {t.RAISED_HEX}; }}
            QToolButton:checked {{ background: {t.HAIRLINE_HEX}; color: {t.PLASMA_HEX}; }}
            QPushButton#fbAccept {{
                background: {t.GEL_HEX}; color: {t.ABYSS_HEX}; font-weight: 600;
                border: none; border-radius: 5px; padding: 6px 18px;
            }}
            QPushButton#fbAccept:disabled {{ background: {t.HAIRLINE_HEX}; color: {t.TEXT_DISABLED_HEX}; }}
        """)
        if self._current is not None:
            self._rebuild_crumbs()

    # ---------------------------------------------------------- navigation
    def _navigate(self, path: Path, record: bool = True) -> None:
        path = path.expanduser()
        if not path.is_dir():
            return
        path = path.resolve()
        if record and self._current is not None and path != self._current:
            self._back.append(self._current)
            self._forward.clear()
        self._current = path
        root = self._proxy.mapFromSource(self._fs.setRootPath(str(path)))
        self.tree.setRootIndex(root)
        self.grid.setRootIndex(root)
        self.tree.clearSelection()
        self._nav_id = getattr(self, "_nav_id", 0) + 1
        self._arm_settle()
        # Hard backstop in case no layoutChanged/directoryLoaded ever arrives
        # for this path (e.g. an empty folder, or a platform quirk) — tagged
        # with _nav_id so a stale timer from an older navigation can't
        # re-enable the view for whichever folder is showing now.
        nav_id = self._nav_id
        QTimer.singleShot(3000, lambda: self._nav_id == nav_id and self._settle_view())
        self._rebuild_crumbs()
        self.back_btn.setEnabled(bool(self._back))
        self.fwd_btn.setEnabled(bool(self._forward))
        self.up_btn.setEnabled(path.parent != path)
        self.location_label.setText(str(path))
        self._sync_places()
        self._update_preview()

    def _arm_settle(self, *_args) -> None:
        """Disable clicking and (re)start the settle timer — called once from
        _navigate (immediately) and once from directoryLoaded (when this
        folder's initial background listing finishes). The interval between
        them covers the trailing re-sort landing a beat after
        directoryLoaded fires."""
        if not hasattr(self, "grid"):
            return  # fires from setSourceModel()'s own initial layoutChanged, before _build_ui
        self.tree.setEnabled(False)
        self.grid.setEnabled(False)
        self._settle_timer.start(300)

    def _settle_view(self) -> None:
        if not hasattr(self, "grid"):
            return
        self.tree.setEnabled(True)
        self.grid.setEnabled(True)

    def _go_back(self) -> None:
        if self._back:
            self._forward.append(self._current)
            self._navigate(self._back.pop(), record=False)

    def _go_forward(self) -> None:
        if self._forward:
            self._back.append(self._current)
            self._navigate(self._forward.pop(), record=False)

    def _go_up(self) -> None:
        if self._current and self._current.parent != self._current:
            child = self._current
            self._navigate(self._current.parent)
            self._select_path(child)

    def _rebuild_crumbs(self) -> None:
        while self._crumbs_layout.count():
            item = self._crumbs_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        parts = [self._current, *self._current.parents][::-1]
        home = Path.home()
        # Collapse everything above ~ into a single "Home" crumb; it's where
        # nearly every path here lives, and it keeps the bar short.
        if home in parts:
            parts = parts[parts.index(home):]
        hidden = parts[:-6] if len(parts) > 6 else []
        if hidden:
            parts = parts[-6:]
            self._add_crumb("…", hidden[-1], sep=False)
        for i, p in enumerate(parts):
            label = "Home" if p == home else (p.name or "/")
            self._add_crumb(label, p, sep=bool(i or hidden), current=(p == self._current))
        self._crumbs_layout.addStretch()

    def _add_crumb(self, label: str, path: Path, *, sep: bool, current: bool = False) -> None:
        if sep:
            self._crumbs_layout.addWidget(QLabel("›"))
        btn = QPushButton(label)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setAutoDefault(False)
        btn.setToolTip(str(path))
        btn.setProperty("current", "true" if current else "false")
        btn.clicked.connect(lambda _=False, p=path: self._navigate(p))
        self._crumbs_layout.addWidget(btn)

    def _edit_path(self) -> None:
        self._path_edit.setText(str(self._current))
        self._path_stack.setCurrentIndex(1)
        self._path_edit.setFocus()
        self._path_edit.selectAll()

    def _path_entered(self) -> None:
        target = Path(self._path_edit.text().strip()).expanduser()
        self._path_stack.setCurrentIndex(0)
        if target.is_dir():
            self._navigate(target)
        elif target.parent.is_dir():
            self._navigate(target.parent)
            self.name_edit.setText(target.name)
            self._select_path(target)
        self._active_view().setFocus()

    def _place_clicked(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self._navigate(Path(path))

    def _sync_places(self) -> None:
        self.places.blockSignals(True)
        self.places.clearSelection()
        for i in range(self.places.count()):
            item = self.places.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == str(self._current):
                item.setSelected(True)
                break
        self.places.blockSignals(False)

    def _new_folder(self) -> None:
        name, ok = QInputDialog.getText(self, "New Folder", f"New folder in {self._current}:", text="New Folder")
        name = name.strip()
        if not ok or not name:
            return
        target = self._current / name
        try:
            target.mkdir()
        except OSError as exc:
            QMessageBox.warning(self, "New Folder", f"Couldn't create “{name}”:\n{exc}")
            return
        self._navigate(target)

    # ------------------------------------------------------------- viewing
    def _active_view(self) -> QAbstractItemView:
        return self._views.currentWidget()

    def _set_grid(self, grid: bool) -> None:
        self._proxy.thumbnails = grid
        self._views.setCurrentIndex(1 if grid else 0)
        for btn, on in ((self.list_btn, not grid), (self.grid_btn, grid)):
            btn.blockSignals(True)
            btn.setChecked(on)
            btn.blockSignals(False)
        QSettings().setValue("file_browser/grid", grid)

    def _apply_hidden(self, show: bool) -> None:
        flags = QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot | QDir.Filter.Drives
        if show:
            flags |= QDir.Filter.Hidden
        self._fs.setFilter(flags)

    def _current_patterns(self) -> tuple[str, ...]:
        return self._filters[max(0, self.filter_combo.currentIndex())][1]

    def _filter_changed(self) -> None:
        self._apply_filters()
        if self._save:
            text = self.name_edit.text().strip()
            ext = self._default_suffix()
            if text and ext and not self._matches(text):
                self.name_edit.setText(str(Path(text).with_suffix(ext)))

    def _apply_filters(self) -> None:
        query = self.search_edit.text().strip()
        patterns = list(self._current_patterns())
        if query:
            # "*.png" + "arm" → "*arm*.png": name filters are plain OR'd
            # wildcards, so the search term is folded into each pattern.
            patterns = [f"*{query}*{p[1:]}" if p.startswith("*") else f"*{query}*{p}" for p in patterns]
        self._fs.setNameFilters(patterns)

    def _default_suffix(self) -> str:
        first = self._current_patterns()[0]
        return first[1:] if first.startswith("*.") else ""

    def _matches(self, name: str) -> bool:
        return QDir.match(list(self._current_patterns()), name)

    def _select_path(self, path: Path) -> None:
        idx = self._proxy.mapFromSource(self._fs.index(str(path)))
        if idx.isValid():
            self.tree.setCurrentIndex(idx)
            self._active_view().scrollTo(idx)

    def _path_at(self, index: QModelIndex) -> Path:
        return Path(self._fs.filePath(self._proxy.mapToSource(index)))

    def _selected_files(self) -> list[Path]:
        # Not selectedRows(): that only counts rows with every column
        # selected, and the thumbnail grid (which shares this selection
        # model) only ever selects the name column — so a multi-select made
        # in grid view came back empty.
        rows = sorted({i.siblingAtColumn(0) for i in self.tree.selectionModel().selectedIndexes()},
                      key=lambda i: i.row())
        return [p for p in (self._path_at(i) for i in rows) if p.is_file()]

    def _selection_changed(self, *_args) -> None:
        files = self._selected_files()
        if not files:
            return
        if self._multi and len(files) > 1:
            self.name_edit.setText(" ".join(f'"{f.name}"' for f in files))
        else:
            self.name_edit.setText(files[0].name)

    def _update_preview(self) -> None:
        idx = self.tree.currentIndex()
        path = self._path_at(idx) if idx.isValid() else self._current
        self.preview_image.clear()
        if path is None:
            return
        if path.is_dir():
            self.preview_image.setPixmap(
                self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon).pixmap(64, 64))
            self.preview_name.setText(path.name or str(path))
            try:
                count = sum(1 for _ in path.iterdir())
                self.preview_info.setText(f"Folder · {count} item{'s' if count != 1 else ''}")
            except OSError:
                self.preview_info.setText("Folder (not readable)")
            return
        self.preview_name.setText(path.name)
        try:
            stat = path.stat()
        except OSError:
            self.preview_info.setText("")
            return
        modified = self._fs.lastModified(self._proxy.mapToSource(idx)).toString("yyyy-MM-dd  HH:mm")
        details = f"{_human_size(stat.st_size)}\nModified {modified}"
        suffix = path.suffix.lower()
        if suffix in _IMAGE_SUFFIXES:
            pix = _thumbnail(str(path), _PREVIEW)
            if not pix.isNull():
                self.preview_image.setPixmap(pix)
                size = QImageReader(str(path)).size()
                details = f"{size.width()} × {size.height()} px\n{details}"
        elif suffix == ".cold":
            details = f"{_describe_file(path)}\n\n{details}"
        else:
            self.preview_image.setPixmap(self._fs.fileIcon(self._proxy.mapToSource(idx)).pixmap(64, 64))
        self.preview_info.setText(details)

    # ------------------------------------------------------------ accepting
    def _activated(self, index: QModelIndex) -> None:
        """Fires on double-click AND on pressing Enter/Return with focus in
        the tree/grid — not just double-click. `index` is only the one
        activated item, so blindly setting name_edit to its name and
        accepting (the old behavior) silently threw away a multi-selection
        whenever Enter was used instead of the Import button: the button
        reads whatever _selection_changed already put in name_edit (every
        selected file), Enter overwrote that with just this one first.
        """
        path = self._path_at(index)
        if path.is_dir():
            self._navigate(path)
            return
        selected = self._selected_files()
        if self._multi and len(selected) > 1 and path in selected:
            self._accept()  # keep the whole selection name_edit already has
            return
        self.name_edit.setText(path.name)
        self._accept()

    def _typed_paths(self) -> list[Path]:
        text = self.name_edit.text().strip()
        if not text:
            return []
        if self._multi and text.startswith('"'):
            names = [n for n in text.split('"') if n.strip()]
        else:
            names = [text]
        return [(self._current / Path(n).expanduser()) for n in names]

    def _accept(self) -> None:
        typed = self._typed_paths()
        if len(typed) == 1 and typed[0].is_dir():
            self._navigate(typed[0])
            self.name_edit.clear()
            return
        if self._save:
            self._accept_save(typed[0] if typed else None)
        else:
            self._accept_open(typed)

    def _accept_open(self, typed: list[Path]) -> None:
        files = [p for p in typed if p.is_file()] or self._selected_files()
        if not files:
            missing = next((p for p in typed if not p.exists()), None)
            if missing is not None:
                QMessageBox.warning(self, self.windowTitle(), f"“{missing.name}” doesn't exist in this folder.")
            return
        self._finish(files)

    def _accept_save(self, target: Path | None) -> None:
        if target is None:
            self.name_edit.setFocus()
            return
        ext = self._default_suffix()
        if ext and not self._matches(target.name):
            target = target.with_name(target.name + ext)
        if not target.parent.is_dir():
            QMessageBox.warning(self, self.windowTitle(), f"The folder “{target.parent}” doesn't exist.")
            return
        if target.exists():
            answer = QMessageBox.question(
                self, "Replace file?",
                f"“{target.name}” already exists in {target.parent.name or target.parent}.\n\nReplace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._finish([target])

    def _finish(self, paths: list[Path]) -> None:
        self.selected_paths = [p.resolve() for p in paths]
        _remember_dir(self._kind, self.selected_paths[0].parent)
        self.accept()

    def done(self, result: int) -> None:
        QSettings().setValue("file_browser/geometry", self.saveGeometry())
        theme_mod.theme_manager.theme_changed.disconnect(self._apply_theme)
        super().done(result)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Backspace and not isinstance(self.focusWidget(), QLineEdit):
            self._go_up()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return  # handled per-widget; never let QDialog auto-accept
        super().keyPressEvent(event)


def _run(parent, title, kind, filters, **kwargs) -> list[Path]:
    dlg = FileBrowser(parent, title, kind, filters, **kwargs)
    try:
        return dlg.selected_paths if dlg.exec() else []
    finally:
        dlg.deleteLater()


def get_open_path(parent, title: str, kind: str, filters: list[FileFilter], *, accept_label: str = "Open",
                  start_dir: Path | None = None, project_dir: Path | None = None) -> Path | None:
    paths = _run(parent, title, kind, filters, save=False, accept_label=accept_label,
                 start_dir=start_dir, project_dir=project_dir)
    return paths[0] if paths else None


def get_open_paths(parent, title: str, kind: str, filters: list[FileFilter], *, accept_label: str = "Open",
                   start_dir: Path | None = None, project_dir: Path | None = None) -> list[Path]:
    return _run(parent, title, kind, filters, save=False, multi=True, accept_label=accept_label,
                start_dir=start_dir, project_dir=project_dir)


def get_save_path(parent, title: str, kind: str, filters: list[FileFilter], default_name: str, *,
                  accept_label: str = "Save", start_dir: Path | None = None,
                  project_dir: Path | None = None) -> Path | None:
    paths = _run(parent, title, kind, filters, save=True, default_name=default_name, accept_label=accept_label,
                 start_dir=start_dir, project_dir=project_dir)
    return paths[0] if paths else None


def safe_filename(name: str, fallback: str) -> str:
    """A user-typed rig/limb/project name made safe to use as a default file
    name: path separators and control characters dropped, whitespace kept."""
    cleaned = "".join(c for c in name if c not in '/\\:*?"<>|' and c.isprintable()).strip(" .")
    return cleaned or fallback
