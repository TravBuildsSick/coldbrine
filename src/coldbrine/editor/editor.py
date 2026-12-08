from __future__ import annotations
import copy
import dataclasses
from pathlib import Path
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFormLayout, QGroupBox,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QProgressDialog, QPushButton, QScrollArea,
    QDoubleSpinBox, QCheckBox, QSpinBox, QSplitter, QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator,
    QVBoxLayout, QWidget)
from .. import theme as theme_mod
from .animate_mode import AnimateMode
from .edit_mode import EditMode
from .drag_mode_palette import DragModePalette
from .file_browser import (LIMB_FILTERS, RIG_OR_PROJECT_FILTERS, MP4_FILTERS, PNG_FILTERS, PROJECT_FILTERS, RIG_FILTERS, WEBP_FILTERS,
    get_open_path, get_open_paths, get_save_path, safe_filename)
from .hover_card import HoverCard
from .layer_tree import LayerTree
from .mode_toggle import ModeToggle
from .selection import Selection
from .timeline import TimelineWidget, format_span, format_time, seconds_to_frame
from .tool_palette import ToolPalette
from .tools import Tool
from ..model import (
    Attachment,
    Collider,
    DRAG_MODES,
    EaseCurve,
    Limb,
    Rig,
    Skeleton,
    capture_motion,
    capture_pose,
    insert_motion,
    resolve_frame,
    solve_segment,
)
from ..project.project import Project
from ..project.project import Backdrop, FrameBorder
from ..project.recent import add_recent
from ..project.settings import (get_block_compositing, get_bone_width, get_handle_size, get_pivot_size,
    get_show_frame_border, get_show_handles, set_show_frame_border, set_show_handles)
from ..x11 import set_block_compositing
from ..project.serializer import (clone_rig, load_limb, load_project, load_rig, load_rigs, project_snapshot,
    save_limb, save_project, save_rig, save_rig_file)
from ..viewport.canvas import RigCanvas


class EditorWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Coldbrine")
        self.resize(1400, 900)
        self.project = Project(skeleton=Skeleton())
        self.selection = Selection()
        self.mode = EditMode()
        self.tool = Tool.SELECT
        # Pivot drag behavior for RigCanvas.mouseMoveEvent — one of DRAG_MODES,
        # shown/changed via drag_mode_palette or cycled with G. Defaults to
        # "stiff" so a freshly placed rig is free to be pulled from any
        # pivot instead of anchoring at whichever pivot was placed first.
        # See Skeleton.drag_pivot.
        self.drag_mode = "stiff"
        # Each entry: (rig id -> Rig snapshot, active rig id, colliders,
        # backdrop, frame border). See push_undo.
        self._undo_stack: list[tuple[dict[str, Rig], str, list, object, object]] = []
        self._undo_tag: str | None = None
        # Solve start/end marking (see _on_timeline_right_click) and the
        # canvas/UI lock that's active while a pair is pending.
        self._solve_pending_start: int | None = None
        self._posing_locked = False
        # Scratch pacing curve for whichever Solve is currently pending —
        # reset fresh on every _mark_solve_start, discarded (never saved)
        # once that Solve fires or is canceled. The persistent, saved curve
        # lives on the model instead: self.project.animation.easing.
        self._solve_scoped_easing = EaseCurve()
        self._ease_mode = "global"  # "global" or "scoped" — which curve the timeline is showing
        # Mount start marking (see _on_canvas_pivot_right_click) — which
        # detached limb, if any, is waiting for a host pivot to be picked.
        self._pending_mount_limb_id: str | None = None
        # Second half of a Fuse pair: a pivot on a *non-active* rig, marked
        # by Ctrl-click (see RigCanvas.mousePressEvent). The first half is
        # the one selected pivot on the active rig, which becomes the host.
        self.fuse_partner: str | None = None
        # Every QAction that can modify the rig/canvas or leave Animate
        # context — disabled as a group while a Solve pair is pending.
        self._lockable_actions: list[QAction] = []
        self._build_ui()
        self._refresh_all()
        self._mark_saved()
        self.apply_block_compositing(get_block_compositing())
        self._title_timer = QTimer(self)
        self._title_timer.timeout.connect(self._update_title)
        self._title_timer.start(1000)

    def _section_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("section", "true")
        return label

    def _theme_stylesheet(self) -> str:
        return f"""
            QMainWindow, QWidget {{
                background: {theme_mod.ABYSS_HEX};
                color: {theme_mod.TEXT_HEX};
            }}
            QLabel {{
                color: {theme_mod.TEXT_HEX};
                background: transparent;
            }}
            QLabel[section="true"] {{
                color: {theme_mod.TEXT_MUTED_HEX};
                font-weight: 700;
                letter-spacing: 1px;
                padding: 6px 2px 2px 2px;
            }}
            QTreeWidget {{
                background: {theme_mod.PANEL_HEX};
                color: {theme_mod.TEXT_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: 6px;
                padding: 4px;
                outline: none;
            }}
            QTreeWidget::item {{
                padding: 3px 4px;
                border-radius: 4px;
            }}
            QTreeWidget::item:hover {{
                background: {theme_mod.RAISED_HEX};
            }}
            QTreeWidget::item:selected {{
                background: {theme_mod.PLASMA_HEX};
                color: {theme_mod.ABYSS_HEX};
            }}
            QGroupBox {{
                background: {theme_mod.PANEL_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: 8px;
                margin-top: 14px;
                padding: 10px 8px 8px 8px;
                font-weight: 700;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                top: 2px;
                padding: 0 4px;
                color: {theme_mod.ION_HEX};
            }}
            QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
                background: {theme_mod.RAISED_HEX};
                color: {theme_mod.TEXT_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: 5px;
                padding: 3px 6px;
                selection-background-color: {theme_mod.PLASMA_HEX};
            }}
            QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
                border: 1px solid {theme_mod.PLASMA_HEX};
            }}
            QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
                color: {theme_mod.TEXT_MUTED_HEX};
            }}
            QComboBox QAbstractItemView {{
                background: {theme_mod.PANEL_HEX};
                color: {theme_mod.TEXT_HEX};
                selection-background-color: {theme_mod.PLASMA_HEX};
                selection-color: {theme_mod.ABYSS_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
            }}
            QPushButton {{
                background: {theme_mod.RAISED_HEX};
                color: {theme_mod.TEXT_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                border-radius: 6px;
                padding: 5px 12px;
            }}
            QPushButton:hover {{
                border: 1px solid {theme_mod.PLASMA_HEX};
            }}
            QPushButton:pressed {{
                background: {theme_mod.HAIRLINE_HEX};
            }}
            QPushButton:disabled {{
                color: {theme_mod.TEXT_MUTED_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
            }}
            QPushButton:checked {{
                background: {theme_mod.ACID_HEX};
                color: {theme_mod.ABYSS_HEX};
                border: 1px solid {theme_mod.ACID_HEX};
                font-weight: 700;
            }}
            QCheckBox {{
                color: {theme_mod.TEXT_HEX};
                spacing: 6px;
            }}
            QCheckBox::indicator {{
                width: 14px;
                height: 14px;
                border-radius: 3px;
                border: 1px solid {theme_mod.HAIRLINE_HEX};
                background: {theme_mod.RAISED_HEX};
            }}
            QCheckBox::indicator:checked {{
                background: {theme_mod.PLASMA_HEX};
                border: 1px solid {theme_mod.PLASMA_HEX};
            }}
            QSplitter::handle {{
                background: {theme_mod.HAIRLINE_HEX};
            }}
            QStatusBar {{
                background: {theme_mod.PANEL_HEX};
                color: {theme_mod.TEXT_MUTED_HEX};
                border-top: 1px solid {theme_mod.HAIRLINE_HEX};
            }}
            QScrollBar:vertical, QScrollBar:horizontal {{
                background: {theme_mod.PANEL_HEX};
                border: none;
                margin: 0;
            }}
            QScrollBar::handle {{
                background: {theme_mod.HAIRLINE_HEX};
                border-radius: 4px;
            }}
            QScrollBar::handle:hover {{
                background: {theme_mod.RAISED_HEX};
            }}
            QScrollBar::add-line, QScrollBar::sub-line {{
                width: 0; height: 0; border: none; background: none;
            }}
            QMenu {{
                background: {theme_mod.PANEL_HEX};
                color: {theme_mod.TEXT_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
            }}
            QMenu::item:selected {{
                background: {theme_mod.PLASMA_HEX};
                color: {theme_mod.ABYSS_HEX};
            }}
            QToolTip {{
                background: {theme_mod.RAISED_HEX};
                color: {theme_mod.TEXT_HEX};
                border: 1px solid {theme_mod.HAIRLINE_HEX};
            }}
        """

    def _build_ui(self) -> None:
        self.setStyleSheet(self._theme_stylesheet())
        theme_mod.theme_manager.theme_changed.connect(self._on_theme_changed)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(6, 6, 6, 6)
        self.setCentralWidget(root)

        menubar = self.menuBar()
        file_menu = menubar.addMenu("File")
        self._add_action(file_menu, "New", self.new_project)
        self._add_action(file_menu, "Open…", self.open_project).setShortcut(QKeySequence.Open)
        self._add_action(file_menu, "Save", self.save_project).setShortcut(QKeySequence.Save)
        self._add_action(file_menu, "Save As…", self.save_project_as).setShortcut(QKeySequence.SaveAs)
        file_menu.addSeparator()
        self._add_action(file_menu, "Import PNG…", self.import_image)
        file_menu.addSeparator()
        self._add_action(file_menu, "New Rig", self.new_rig)
        self._add_action(file_menu, "Add Rig from File…", self.import_rig_as_new_rig_dialog)
        self._add_action(file_menu, "Duplicate Rig", self.duplicate_rig)
        self._add_action(file_menu, "Save Rig…", self.save_rig_dialog)
        self._add_action(file_menu, "Save Selected Bones as Rig…", self.save_selection_as_rig_dialog)
        self._add_action(file_menu, "Merge Rig File into Active Rig…", self.import_rig_dialog)
        file_menu.addSeparator()
        self._add_action(file_menu, "Save Limb…", self.save_limb_dialog)
        self._add_action(file_menu, "Import Limb…", self.import_limb_dialog)
        file_menu.addSeparator()
        self._add_action(file_menu, "Export WebP…", self.export_webp_dialog)
        self._add_action(file_menu, "Export MP4…", self.export_mp4_dialog)
        file_menu.addSeparator()
        self._add_action(file_menu, "Quit", self.close).setShortcut(QKeySequence.Quit)

        edit_menu = menubar.addMenu("Edit")
        self.undo_action = self._add_action(edit_menu, "Undo", self.undo)
        self.undo_action.setShortcut(QKeySequence.Undo)
        self.duplicate_action = self._add_action(edit_menu, "Duplicate", self.duplicate_selected)
        self.duplicate_action.setShortcut("Ctrl+D")
        edit_menu.addSeparator()
        self.copy_frames_action = self._add_action(edit_menu, "Copy Frames", self.copy_frames)
        self.copy_frames_action.setShortcut(QKeySequence.Copy)
        self.paste_frames_action = self._add_action(edit_menu, "Paste Frames", self.paste_frames)
        self.paste_frames_action.setShortcut(QKeySequence.Paste)
        edit_menu.addSeparator()
        self._add_action(edit_menu, "Flip Horizontal", lambda: self.flip_current("h")).setShortcut("H")
        self._add_action(edit_menu, "Flip Vertical", lambda: self.flip_current("v")).setShortcut("V")
        edit_menu.addSeparator()
        self._add_action(edit_menu, "Frame Border…", self.edit_frame_border)
        self._add_action(edit_menu, "Settings…", self.open_settings_dialog)
        # Delete keeps its shortcut live at window scope — the button that
        # triggers it moved into the selection-context Actions box.
        self.delete_action = QAction("Delete", self)
        self.delete_action.setShortcut(QKeySequence.Delete)
        self.delete_action.triggered.connect(self.delete_selected)
        self.addAction(self.delete_action)
        self._lockable_actions.append(self.delete_action)

        scene_menu = menubar.addMenu("Scene")
        self._add_action(scene_menu, "Set Backdrop…", self.set_backdrop_dialog)
        self._add_action(scene_menu, "Fit Backdrop to Frame Border", self.fit_backdrop_to_frame)
        self._add_action(scene_menu, "Remove Backdrop", self.remove_backdrop)
        self.backdrop_export_action = self._add_action(scene_menu, "Include Backdrop in Export",
                                                       self._toggle_backdrop_export)
        self.backdrop_export_action.setCheckable(True)
        scene_menu.addSeparator()
        self._add_action(scene_menu, "Draw Floor/Wall", lambda: self.set_tool(Tool.WALL))
        self._add_action(scene_menu, "Measure", lambda: self.set_tool(Tool.MEASURE)).setShortcut("M")
        self._add_action(scene_menu, "Cycle Pivot Drag Mode", self.cycle_drag_mode).setShortcut("G")

        select_menu = menubar.addMenu("Select")
        self._add_action(select_menu, "Select All Bones", self.select_all_bones)
        self._add_action(select_menu, "Select None", self.select_none)
        self._add_action(select_menu, "Invert Selection", self.invert_selection)

        view_menu = menubar.addMenu("View")
        self.layers_view_action = self._add_action(view_menu, "Layers Panel", self._toggle_layers_panel)
        self.layers_view_action.setCheckable(True)
        self.layers_view_action.setChecked(True)
        self.frame_border_view_action = self._add_action(view_menu, "Frame Border", self._toggle_frame_border)
        self.frame_border_view_action.setCheckable(True)
        self.frame_border_view_action.setChecked(get_show_frame_border())
        view_menu.addSeparator()
        self._add_action(view_menu, "Reload Window", self.reload_window).setShortcut("Ctrl+Shift+R")

        self.mode_toggle = ModeToggle()
        self.mode_toggle.toggled.connect(
            lambda name: self.set_mode(EditMode() if name == "Edit" else AnimateMode())
        )
        menubar.setCornerWidget(self.mode_toggle)

        splitter = QSplitter(Qt.Horizontal)
        layout.addWidget(splitter, 1)

        self.layers_panel = QWidget()
        left_layout = QVBoxLayout(self.layers_panel)
        left_layout.addWidget(self._section_label("LAYERS"))
        self.tree = LayerTree()
        self.tree.setHeaderHidden(True)
        self.tree.images_reordered.connect(self._on_images_reordered)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.itemSelectionChanged.connect(self._tree_selected)
        left_layout.addWidget(self.tree, 1)
        splitter.addWidget(self.layers_panel)

        self.canvas = RigCanvas(self)
        self.canvas.show_frame_border = get_show_frame_border()
        self.canvas.bone_width = get_bone_width()
        self.canvas.pivot_size = get_pivot_size()
        self.canvas.handle_size = get_handle_size()
        self.canvas.show_handles = get_show_handles()
        self.canvas.pivot_right_clicked.connect(self._on_canvas_pivot_right_click)
        self.canvas.hovered_changed.connect(self._on_canvas_hovered)
        splitter.addWidget(self.canvas)

        self.tool_palette = ToolPalette(self.canvas)
        self.tool_palette.tool_chosen.connect(self.set_tool)
        self.tool_palette.set_active(self.tool)
        self.tool_palette.handles_btn.setChecked(self.canvas.show_handles)
        self.tool_palette.handles_toggled.connect(self._toggle_handles)
        self.tool_palette.reposition()

        self.drag_mode_palette = DragModePalette(self.canvas)
        self.drag_mode_palette.mode_chosen.connect(self.set_drag_mode)
        self.drag_mode_palette.set_active(self.drag_mode)
        self.drag_mode_palette.reposition(self.tool_palette.y() + self.tool_palette.height() + 8)

        self.hover_card = HoverCard(self.canvas)

        right = QWidget()
        # Fixed width: the inspector's QFormLayout rows show/hide per
        # selection, and letting the splitter follow that natural-width
        # change was what made the canvas pane resize (and its view jump)
        # every time something got selected.
        right.setMinimumWidth(360)
        right.setMaximumWidth(360)
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(self._section_label("RIG"))
        # Which rig is being edited, plus its Animate-mode attachment. The
        # combo is the only way back to a rig with nothing clickable on the
        # canvas yet (e.g. a freshly created, still-empty one).
        self.rig_box = QGroupBox("Active rig")
        rig_form = QFormLayout(self.rig_box)
        # One row per rig: checkbox = visible (Rig.active), current row =
        # the rig being edited.
        self.rig_list = QListWidget()
        self.rig_list.setMaximumHeight(110)
        self.rig_list.currentRowChanged.connect(self._rig_row_changed)
        self.rig_list.itemChanged.connect(self._rig_item_changed)
        self.rig_delete_btn = QPushButton("Delete Rig")
        self.rig_delete_btn.setToolTip("Permanently remove the selected rig (undoable)")
        self.rig_delete_btn.clicked.connect(self.delete_rig)
        self.rig_attach_label = QLabel("not attached")
        self.rig_detach_btn = QPushButton("Detach from this frame")
        self.rig_detach_btn.setToolTip("Stop following the target rig from the current frame on (Shift+D)")
        self.rig_detach_btn.clicked.connect(self.detach_rig)
        self.rig_add_btn = QPushButton("Add from File…")
        self.rig_add_btn.setToolTip("Load a rig or project file as new rig(s) — the same file can be added any number of times")
        self.rig_add_btn.clicked.connect(self.import_rig_as_new_rig_dialog)
        self.rig_duplicate_btn = QPushButton("Duplicate")
        self.rig_duplicate_btn.setToolTip("Copy the selected rig, animation included")
        self.rig_duplicate_btn.clicked.connect(self.duplicate_rig)
        rig_buttons = QWidget()
        rig_buttons_layout = QHBoxLayout(rig_buttons)
        rig_buttons_layout.setContentsMargins(0, 0, 0, 0)
        for b in (self.rig_add_btn, self.rig_duplicate_btn, self.rig_delete_btn):
            rig_buttons_layout.addWidget(b)
        self.rig_delete_btn.setText("Delete")
        rig_form.addRow(self.rig_list)
        rig_form.addRow(rig_buttons)
        rig_form.addRow("Follows", self.rig_attach_label)
        rig_form.addRow(self.rig_detach_btn)
        right_layout.addWidget(self.rig_box)
        right_layout.addWidget(self._section_label("INSPECTOR"))
        self.inspector = QGroupBox("Nothing selected")
        form = QFormLayout(self.inspector)
        self._form = form
        self.name_edit = QLineEdit()
        self.rot_spin = self._spin(-360, 360, 1)
        self.length_spin = self._spin(1, 10000, 1)
        self.lock_check = QCheckBox("")
        self.lock_check.setToolTip("Lock length — drag stays rigid, pivots on its joints")
        self.group_label = QLabel("")
        self.group_lock_check = QCheckBox("Fuse group")
        self.group_lock_check.setToolTip("Fuse group — its bones move as one, like a single locked bone")
        self.group_lock_check.toggled.connect(self._apply_group_lock)
        self.px_spin = self._spin(-100000, 100000, 1)
        self.py_spin = self._spin(-100000, 100000, 1)
        self.elasticity_spin = self._spin(0.0, 1.0, 0.05)
        self.magnet_spin = QSpinBox()
        self.magnet_spin.setRange(0, 100)
        self.magnet_spin.setSuffix(" %")
        self.magnet_spin.setToolTip(
            "Pulls nearby joints onto this surface when you let go of a drag and in Solve's\n"
            "in-betweens, so feet stay planted. Higher = reaches further and pulls harder.\n"
            "0 % = a plain solid surface. What you're dragging is never pulled."
        )
        self.magnet_spin.valueChanged.connect(self._set_collider_magnet)
        self.pin_label = QLabel("free")
        self.slide_spin = self._spin(0.0, 1.0, 0.02)
        self.slide_spin.valueChanged.connect(self._apply_slide)
        self.spawn_child_btn = QPushButton("Spawn child bone")
        self.spawn_child_btn.clicked.connect(self.spawn_child_bone)
        self.merge_combo = QComboBox()
        self.merge_btn = QPushButton("Merge into selected")
        self.merge_btn.clicked.connect(self.merge_pivot)
        self.scale_x_spin = self._spin(0.05, 20.0, 0.1)
        self.scale_y_spin = self._spin(0.05, 20.0, 0.1)
        self.scale_x_spin.valueChanged.connect(self._apply_image_scale)
        self.scale_y_spin.valueChanged.connect(self._apply_image_scale)
        self.image_rot_spin = self._spin(-360, 360, 1)
        self.image_rot_spin.valueChanged.connect(self._apply_image_rotation)
        self.flip_h_btn = QPushButton("Flip H")
        self.flip_h_btn.clicked.connect(lambda: self.flip_image("h"))
        self.flip_v_btn = QPushButton("Flip V")
        self.flip_v_btn.clicked.connect(lambda: self.flip_image("v"))
        self.flip_row = QWidget()
        flip_layout = QHBoxLayout(self.flip_row)
        flip_layout.setContentsMargins(0, 0, 0, 0)
        flip_layout.addWidget(self.flip_h_btn)
        flip_layout.addWidget(self.flip_v_btn)
        self.attach_count_combo = QComboBox()
        for n in range(2, 7):
            self.attach_count_combo.addItem(str(n), n)
        self.attach_count_combo.currentIndexChanged.connect(self._rebuild_attach_point_rows)
        self.attach_points_widget = QWidget()
        self.attach_points_layout = QVBoxLayout(self.attach_points_widget)
        self.attach_points_layout.setContentsMargins(0, 0, 0, 0)
        self._attach_point_combos: list[QComboBox] = []
        self._attach_preselect: list[str] = []
        self.attach_btn = QPushButton("Attach")
        self.attach_btn.clicked.connect(self.attach_image_to_points)
        self.attached_points_widget = QWidget()
        self.attached_points_layout = QVBoxLayout(self.attached_points_widget)
        self.attached_points_layout.setContentsMargins(0, 0, 0, 0)
        self.detach_btn = QPushButton("Detach from pivots")
        self.detach_btn.clicked.connect(self.detach_image)
        self.raise_btn = QPushButton("Bring forward")
        self.raise_btn.clicked.connect(lambda: self._restack_image(1))
        self.lower_btn = QPushButton("Send back")
        self.lower_btn.clicked.connect(lambda: self._restack_image(-1))
        # Limb/Motion — only shown for a bone belonging to a mounted Limb.
        self.limb_label = QLabel("")
        self.motion_combo = QComboBox()
        self.insert_motion_btn = QPushButton("Insert at current frame")
        self.insert_motion_btn.clicked.connect(self._insert_motion_dialog)
        self.capture_motion_btn = QPushButton("Capture Motion…")
        self.capture_motion_btn.clicked.connect(self._capture_motion_dialog)
        self._bone_rows = (self.name_edit, self.length_spin, self.lock_check, self.rot_spin)
        self._group_rows = (self.group_label, self.group_lock_check)
        self._limb_rows = (self.limb_label, self.motion_combo, self.insert_motion_btn, self.capture_motion_btn)
        self._pivot_rows = (self.px_spin, self.py_spin, self.elasticity_spin, self.pin_label, self.slide_spin,
                            self.spawn_child_btn, self.merge_combo, self.merge_btn)
        self._image_rows = (self.image_rot_spin, self.scale_x_spin, self.scale_y_spin, self.flip_row,
                            self.attach_count_combo, self.attach_points_widget, self.attach_btn,
                            self.attached_points_widget, self.detach_btn, self.raise_btn, self.lower_btn)
        self._free_image_rows = (self.image_rot_spin, self.scale_x_spin, self.scale_y_spin, self.flip_row)
        form.addRow("Name", self.name_edit)
        form.addRow("Length", self.length_spin)
        form.addRow("Rigid", self.lock_check)
        form.addRow("Folder", self.group_label)
        form.addRow(self.group_lock_check)
        form.addRow("Limb", self.limb_label)
        form.addRow("Motion", self.motion_combo)
        form.addRow(self.insert_motion_btn)
        form.addRow(self.capture_motion_btn)
        form.addRow("Rotation", self.rot_spin)
        form.addRow("X", self.px_spin)
        form.addRow("Y", self.py_spin)
        form.addRow("Joint give", self.elasticity_spin)
        form.addRow("Pinned", self.pin_label)
        form.addRow("Slide on bone", self.slide_spin)
        form.addRow(self.spawn_child_btn)
        form.addRow("Combine with", self.merge_combo)
        form.addRow(self.merge_btn)
        form.addRow("Rotation", self.image_rot_spin)
        form.addRow("Scale X", self.scale_x_spin)
        form.addRow("Scale Y", self.scale_y_spin)
        form.addRow(self.flip_row)
        form.addRow("Attachment points", self.attach_count_combo)
        form.addRow(self.attach_points_widget)
        form.addRow(self.attach_btn)
        form.addRow("Attached to", self.attached_points_widget)
        form.addRow(self.detach_btn)
        form.addRow(self.raise_btn)
        form.addRow(self.lower_btn)
        form.addRow("Magnet", self.magnet_spin)
        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(lambda: self.apply_inspector())
        form.addRow(apply_btn)
        right_layout.addWidget(self.inspector)

        # Context actions — only meaningful once a bone or pivot is selected;
        # visibility is driven from _sync_selection_ui, the single place
        # that already knows what's selected.
        self.actions_box = QGroupBox("Actions")
        actions_layout = QVBoxLayout(self.actions_box)
        self.action_delete_btn = QPushButton("Delete")
        self.action_delete_btn.clicked.connect(self.delete_selected)
        self.action_flip_h_btn = QPushButton("Flip H")
        self.action_flip_h_btn.clicked.connect(lambda: self.flip_selected("h"))
        self.action_flip_v_btn = QPushButton("Flip V")
        self.action_flip_v_btn.clicked.connect(lambda: self.flip_selected("v"))
        flip_row = QHBoxLayout()
        flip_row.addWidget(self.action_flip_h_btn)
        flip_row.addWidget(self.action_flip_v_btn)
        self.action_group_btn = QPushButton("Group")
        self.action_group_btn.clicked.connect(self.group_selected)
        self.action_ungroup_btn = QPushButton("Ungroup")
        self.action_ungroup_btn.clicked.connect(self.ungroup_selected)
        group_row = QHBoxLayout()
        group_row.addWidget(self.action_group_btn)
        group_row.addWidget(self.action_ungroup_btn)
        self.action_save_limb_btn = QPushButton("Save Limb…")
        self.action_save_limb_btn.clicked.connect(self.save_limb_dialog)
        self.action_fuse_btn = QPushButton("Fuse Rigs")
        self.action_fuse_btn.setToolTip("Permanently merge the other rig into this one at these two pivots")
        self.action_fuse_btn.clicked.connect(self.fuse_rigs)
        actions_layout.addWidget(self.action_delete_btn)
        actions_layout.addLayout(flip_row)
        actions_layout.addLayout(group_row)
        actions_layout.addWidget(self.action_save_limb_btn)
        actions_layout.addWidget(self.action_fuse_btn)
        right_layout.addWidget(self.actions_box)
        self.actions_box.setVisible(False)

        right_layout.addStretch()
        # Scrolls instead of growing: the inspector's height depends on the
        # selection, and as a plain widget its minimum height became the
        # window's, pushing the timeline off-screen.
        right_scroll = QScrollArea()
        right_scroll.setWidget(right)
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setFrameShape(QScrollArea.NoFrame)
        right_scroll.setFixedWidth(360 + right_scroll.verticalScrollBar().sizeHint().width())
        splitter.addWidget(right_scroll)
        splitter.setSizes([240, 900, 280])

        self.statusBar().showMessage("Edit mode · Select tool")

        self.timeline = TimelineWidget()
        self.timeline.setVisible(False)
        self.timeline.frame_changed.connect(self._on_timeline_frame)
        self.timeline.frame_right_clicked.connect(self._on_timeline_right_click)
        self.timeline.cancel_posing_requested.connect(self._cancel_posing)
        self.timeline.mark_requested.connect(self._mark_pose)
        self.timeline.clear_requested.connect(self._clear_pose)
        self.timeline.play_toggled.connect(self._play_toggled)
        self.timeline.frame_count_changed.connect(self._set_frame_count)
        self.timeline.fps_changed.connect(self._set_fps)
        self.timeline.blend_gaps_toggled.connect(self._set_blend_gaps)
        self.timeline.copy_requested.connect(self.copy_frames)
        self.timeline.paste_requested.connect(self.paste_frames)
        self.timeline.frames_clear_requested.connect(self._clear_frame_range)
        self.timeline.frames_remove_requested.connect(self._remove_frame_range)
        self.timeline.onion_skin_toggled.connect(self._onion_skin_toggled)
        self.timeline.onion_range_changed.connect(self._onion_range_changed)
        self.timeline.onion_mode_changed.connect(self._onion_mode_changed)
        self.timeline.ease_mode_toggled.connect(self._ease_mode_toggled)
        self.timeline.ease_markers_changed.connect(self._ease_markers_changed)
        layout.addWidget(self.timeline)
        self._anim_frame = 0
        self._play_timer = None


        self.name_edit.editingFinished.connect(lambda: self.apply_inspector(changed="name"))
        self.rot_spin.valueChanged.connect(lambda *_: self._inspector_changed(changed="rotation"))
        self.length_spin.valueChanged.connect(lambda *_: self._inspector_changed(changed="length"))
        self.lock_check.toggled.connect(lambda *_: self._inspector_changed(changed="lock"))
        self.px_spin.valueChanged.connect(self._apply_pivot_inspector)
        self.py_spin.valueChanged.connect(self._apply_pivot_inspector)
        self.elasticity_spin.valueChanged.connect(self._apply_pivot_inspector)

        # Ctrl+S / Ctrl+O live on the File menu actions only — a second
        # window-level QAction with the same key makes Qt treat the shortcut
        # as ambiguous, and then neither fires.
        spawn_child = QAction(self)
        spawn_child.setShortcut("Shift+S")
        spawn_child.triggered.connect(self.spawn_child_bone)
        self.addAction(spawn_child)
        solve_action = QAction(self)
        solve_action.setShortcut("S")
        solve_action.triggered.connect(self._solve_shortcut)
        self.addAction(solve_action)
        # Not added to _lockable_actions on purpose: it needs to keep working
        # while a Solve is pending (that's how you mark the end / cancel).
        # These bypass the toolbar, so they need to be locked explicitly too.
        detach_rig = QAction(self)
        detach_rig.setShortcut("Shift+D")
        detach_rig.triggered.connect(self.detach_rig)
        self.addAction(detach_rig)
        self._lockable_actions.extend([spawn_child, detach_rig])
        self._apply_shortcut_tips()

    def _apply_shortcut_tips(self) -> None:
        """Buttons that have a keyboard shortcut show just that key on hover."""
        tips = {
            "Del": (self.action_delete_btn,),
            "H": (self.action_flip_h_btn, self.flip_h_btn),
            "V": (self.action_flip_v_btn, self.flip_v_btn),
            "Shift+S": (self.spawn_child_btn,),
            "Shift+D": (self.rig_detach_btn,),
            QKeySequence(QKeySequence.Copy).toString(QKeySequence.NativeText): (self.timeline.copy_btn,),
            QKeySequence(QKeySequence.Paste).toString(QKeySequence.NativeText): (self.timeline.paste_btn,),
        }
        for key, buttons in tips.items():
            for button in buttons:
                button.setToolTip(key)

    def _add_action(self, menu: QMenu, text: str, callback) -> QAction:
        action = QAction(text, self)
        action.triggered.connect(callback)
        menu.addAction(action)
        self._lockable_actions.append(action)
        return action

    @staticmethod
    def _spin(lo: float, hi: float, step: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(2)
        return s

    def set_mode(self, mode) -> None:
        leaving_animate = self.mode.name == "Animate" and mode.name != "Animate"
        entering_animate = mode.name == "Animate" and self.mode.name != "Animate"
        if leaving_animate:
            self._stop_playback()
            if self._solve_pending_start is not None:
                self._cancel_posing()
            # Leave skeleton at the current frame's pose so Edit continues from it.
        if self._pending_mount_limb_id is not None:
            self._cancel_mount()
        self.fuse_partner = None
        self.mode = mode
        self.canvas.mode = mode
        self.timeline.setVisible(mode.name == "Animate")
        self.mode_toggle.set_active(mode.name)
        if entering_animate:
            self._enter_animate()
        self.canvas.rebuild()
        self.canvas.update()
        self.tool_palette.set_enabled_tools(
            {t for t in Tool if mode.can_use(t)}
        )
        if not mode.can_use(self.tool):
            self.set_tool(Tool.SELECT)
        self._refresh_rig_box()
        self.statusBar().showMessage(f"{mode.name} mode · {self.tool.value.title()} tool")

    def set_tool(self, tool: Tool) -> None:
        if not self.mode.can_use(tool):
            self.statusBar().showMessage("Only the Select and Box tools are available in Animate mode.")
            return
        self.tool = tool
        self.canvas.tool = tool
        self.canvas.reset_interaction()
        self.tool_palette.set_active(tool)
        self.statusBar().showMessage(f"{self.mode.name} mode · {tool.value.title()} tool")

    def set_drag_mode(self, mode_id: str) -> None:
        self.drag_mode = mode_id
        self.drag_mode_palette.set_active(mode_id)
        self.statusBar().showMessage(f"Pivot drag mode: {dict(DRAG_MODES)[mode_id]}")

    def cycle_drag_mode(self) -> None:
        ids = [mode_id for mode_id, _label in DRAG_MODES]
        self.set_drag_mode(ids[(ids.index(self.drag_mode) + 1) % len(ids)])

    def push_undo(self, coalesce: str | None = None) -> None:
        """Snapshot every rig, not just the active one — Fuse removes a whole
        rig, and restoring only the host's skeleton could never bring it
        back. Skeletons, attachments and animations (poses, fps, easing,
        frame_count) are all deep-copied, so Undo can revert a Solve bake or
        any other change to keyframe data, not just the live pose.
        """
        if coalesce is not None and coalesce == getattr(self, "_undo_tag", None) and self._undo_stack:
            return
        self._undo_tag = coalesce
        # dataclasses.replace so any Rig field not listed here (e.g. active)
        # is carried into the snapshot as-is instead of silently defaulted.
        rigs = {
            rid: dataclasses.replace(r, skeleton=copy.deepcopy(r.skeleton),
                                     attached_to=copy.deepcopy(r.attached_to),
                                     animation=copy.deepcopy(r.animation))
            for rid, r in self.project.rigs.items()
        }
        # Floors/walls, the backdrop and the frame border are scene-level, so
        # they're snapshotted alongside the rigs.
        self._undo_stack.append((rigs, self.project.active_rig_id,
                                 copy.deepcopy(self.project.colliders), copy.deepcopy(self.project.backdrop),
                                 copy.deepcopy(self.project.frame)))
        del self._undo_stack[:-50]
        self._update_undo_action()

    def _update_undo_action(self) -> None:
        self.undo_action.setEnabled(bool(self._undo_stack))

    def undo(self) -> None:
        if not self._undo_stack:
            return
        rigs, active, colliders, backdrop, frame = self._undo_stack.pop()
        self.project.rigs, self.project.active_rig_id = rigs, active
        self.project.colliders[:] = colliders  # same list object every skeleton points at
        self.project.backdrop = backdrop
        self.project.frame = frame
        self.project.sync_obstacles()
        self._sync_backdrop_action()
        self.selection.clear()
        self._refresh_all()
        if self.mode.name == "Animate":
            self._anim_frame = min(self._anim_frame, self.project.animation.frame_count - 1)
            self._apply_anim_frame(self._anim_frame)
        self._refresh_timeline()
        self._update_undo_action()
        self.statusBar().showMessage("Undo")

    def delete_selected(self) -> None:
        if not self.mode.allows_structure_changes:
            return
        skeleton = self.project.skeleton
        collider = self._selected_collider()
        if collider is not None:
            self.push_undo()
            self.project.colliders.remove(collider)
            self.selection.clear()
            self._refresh_all()
            self.statusBar().showMessage("Deleted floor/wall")
            return
        if self.selection.image_id in skeleton.images:
            self.push_undo()
            skeleton.remove_image(self.selection.image_id)
            self.selection.clear()
            self._refresh_all()
            self.statusBar().showMessage("Deleted image")
            return
        bone_ids = set(self.selection.bone_ids)
        pivot_ids = set(self.selection.pivot_ids)
        if not bone_ids and pivot_ids:
            bone_ids = {b.id for pid in pivot_ids for b in skeleton.bones_for_pivot(pid)}
        free_pivots = {pid for pid in pivot_ids if pid in skeleton.pivots and not skeleton.bones_for_pivot(pid)}
        if not bone_ids and not free_pivots:
            return
        self.push_undo()
        for bone_id in bone_ids:
            skeleton.remove_bone(bone_id)
        for pid in free_pivots:
            skeleton.remove_pivot(pid)
        self.selection.clear()
        self._refresh_all()
        self.statusBar().showMessage("Deleted")

    def new_project(self) -> None:
        if not self._confirm_discard("starting a new project"):
            return
        self.project = Project(skeleton=Skeleton())
        self.selection.clear()
        self._undo_stack.clear()
        self._update_undo_action()
        self._refresh_all()
        self._sync_backdrop_action()
        self._mark_saved()

    def open_project(self) -> None:
        if not self._confirm_discard("opening another project"):
            return
        path = get_open_path(self, "Open Project", "project", RIG_OR_PROJECT_FILTERS, project_dir=self._project_dir())
        if path:
            self.load_path(path)

    def load_path(self, path) -> bool:
        path = Path(path)
        try:
            project = load_project(path)
        except ValueError as exc:
            QMessageBox.warning(self, "Couldn't open file", str(exc))
            return False
        self.project = project
        self.selection.clear()
        self._undo_stack.clear()
        self._update_undo_action()
        self._refresh_all()
        self._sync_backdrop_action()
        self._mark_saved()
        if project.path:
            add_recent(str(path))
            self.statusBar().showMessage(f"Opened {path.name}")
        else:
            self.statusBar().showMessage(f"Opened rig {path.name} as a new project — Save will ask where to keep it")
        return True

    # -- unsaved changes ----------------------------------------------------
    # Compared by content (the exact JSON a save would write) rather than
    # flagged at every edit site: poses, fps, rig visibility etc. change
    # through too many paths for a dirty flag to stay honest.

    def _mark_saved(self) -> None:
        self._saved_snapshot = project_snapshot(self.project)
        self._update_title()

    def _is_dirty(self) -> bool:
        return project_snapshot(self.project) != getattr(self, "_saved_snapshot", None)

    def _update_title(self) -> None:
        dirty = self._is_dirty()
        title = f"{'• ' if dirty else ''}{self.project.name} — Coldbrine"
        if self.windowTitle() != title:
            self.setWindowTitle(title)

    def _confirm_discard(self, doing: str) -> bool:
        """True if it's fine to throw the current project away: it's saved,
        the user saved it now, or chose to discard it."""
        if not self._is_dirty():
            return True
        answer = QMessageBox.question(
            self, "Unsaved changes",
            f"“{self.project.name}” has unsaved changes. Save them before {doing}?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save,
        )
        if answer == QMessageBox.Save:
            self.save_project()
            return not self._is_dirty()
        return answer == QMessageBox.Discard

    def closeEvent(self, event) -> None:
        if self._confirm_discard("closing"):
            event.accept()
        else:
            event.ignore()

    def apply_block_compositing(self, block: bool) -> None:
        """See x11.py — pauses KWin's compositor while this window is open,
        which is what makes the canvas fast on compositing-bound setups."""
        if QApplication.platformName() == "xcb":
            set_block_compositing(int(self.winId()), block)

    def _project_dir(self) -> Path | None:
        return self.project.path.parent if self.project.path else None

    def _default_filename(self, name: str, fallback: str, ext: str) -> str:
        return safe_filename(name, fallback) + ext

    def save_project(self) -> None:
        if not self.project.path:
            self.save_project_as()
            return
        self._write_project(self.project.path)

    def save_project_as(self) -> None:
        path = get_save_path(
            self, "Save Project As" if self.project.path else "Save Project", "project", PROJECT_FILTERS,
            self._default_filename(self.project.name, "character", ".cold"),
            start_dir=self._project_dir(), project_dir=self._project_dir(),
        )
        if path:
            self._write_project(path)

    def _write_project(self, path: Path) -> None:
        try:
            missing = save_project(self.project, path)
        except OSError as exc:
            QMessageBox.warning(self, "Save failed", f"Couldn't save to {path}:\n{exc}")
            return
        self.project.path = path
        add_recent(str(path))
        self._mark_saved()
        msg = f"Saved {path}"
        if missing:
            msg += f" — missing images not embedded: {', '.join(missing)}"
        self.statusBar().showMessage(msg)

    def duplicate_selected(self) -> None:
        if not self.mode.allows_structure_changes:
            return
        skeleton = self.project.skeleton
        bone_ids = list(self.selection.bone_ids)
        free_pivots = [pid for pid in self.selection.pivot_ids
                       if pid in skeleton.pivots and not skeleton.bones_for_pivot(pid)]
        image_ids = [self.selection.image_id] if self.selection.image_id in skeleton.images else []
        if not bone_ids and not free_pivots and not image_ids:
            return
        self.push_undo()
        new_ids = skeleton.duplicate(bone_ids, free_pivots, image_ids)
        if not new_ids and not image_ids and not free_pivots:
            self._undo_stack.pop()
            self._update_undo_action()
            return
        self.canvas.rebuild()
        self._refresh_tree()
        if new_ids:
            self.select_bones(new_ids, new_ids[-1])
        else:
            self._refresh_all()
        self.statusBar().showMessage("Duplicated selection")

    def flip_current(self, axis: str) -> None:
        if self.selection.image_id:
            self.flip_image(axis)
        else:
            self.flip_selected(axis)

    def flip_selected(self, axis: str) -> None:
        if not self.mode.allows_structure_changes:
            return
        skeleton = self.project.skeleton
        bone_ids = list(self.selection.bone_ids)
        free_pivots = [pid for pid in self.selection.pivot_ids
                       if pid in skeleton.pivots and not skeleton.bones_for_pivot(pid)]
        if not bone_ids and not free_pivots:
            self.statusBar().showMessage("Select bones or pivots to flip")
            return
        self.push_undo()
        if not skeleton.flip(bone_ids, free_pivots, axis):
            self._undo_stack.pop()
            self._update_undo_action()
            return
        self.canvas.rebuild()
        self._sync_selection_ui()
        self.statusBar().showMessage(f"Flipped {'horizontally' if axis == 'h' else 'vertically'}")

    def group_selected(self) -> None:
        if not self.mode.allows_structure_changes or not self.selection.bone_ids:
            return
        self.push_undo()
        name = f"Group {len(self.project.skeleton.groups) + 1}"
        group = self.project.skeleton.create_group(name, self.selection.bone_ids)
        self._refresh_tree()
        self._sync_tree_selection()
        self._sync_selection_ui()
        self.statusBar().showMessage(f"Grouped into {group.name}")

    def ungroup_selected(self) -> None:
        if not self.mode.allows_structure_changes or not self.selection.bone_ids:
            return
        skeleton = self.project.skeleton
        touched = {g.id for bid in self.selection.bone_ids if (g := skeleton.group_for_bone(bid))}
        if not touched:
            return
        self.push_undo()
        for bid in self.selection.bone_ids:
            skeleton.remove_from_group(bid)
        for gid in touched:
            group = skeleton.groups.get(gid)
            if group and not group.bone_ids:
                skeleton.remove_group(gid)
        self._refresh_tree()
        self._sync_tree_selection()
        self._sync_selection_ui()
        self.statusBar().showMessage("Ungrouped")

    def _on_theme_changed(self, _theme_id: str) -> None:
        self.setStyleSheet(self._theme_stylesheet())
        # Bone/pivot/handle colors are baked into their QGraphicsItems at
        # construction (see renderer.py) rather than re-read live, so a
        # rebuild is the simplest way to pick up the new palette.
        self.canvas.rebuild()

    def _toggle_handles(self, show: bool) -> None:
        set_show_handles(show)
        self.canvas.set_handles_visible(show)

    def _toggle_frame_border(self) -> None:
        show = self.frame_border_view_action.isChecked()
        set_show_frame_border(show)
        self.canvas.set_frame_border_visible(show)

    def edit_frame_border(self) -> None:
        from .frame_dialog import FrameBorderDialog

        # A first-time border starts centered on what's in view, at a common
        # video size, rather than at the scene origin somewhere off-screen.
        centre = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        default = FrameBorder(1280, 720, round(centre.x() - 640), round(centre.y() - 360))
        dialog = FrameBorderDialog(self.project.frame, default, self)
        if not dialog.exec():
            return
        self.project.frame = dialog.result_frame()
        if self.project.frame is not None and not self.frame_border_view_action.isChecked():
            self.frame_border_view_action.setChecked(True)
            self._toggle_frame_border()
        self.canvas.rebuild()
        f = self.project.frame
        self.statusBar().showMessage(
            f"Frame border {f.width:.0f}×{f.height:.0f} — exports render exactly this area" if f
            else "Frame border removed — exports frame the animation's content automatically"
        )

    def open_settings_dialog(self) -> None:
        from .settings_dialog import SettingsDialog

        dialog = SettingsDialog(self)
        dialog.exec()

    def reload_window(self) -> None:
        """Force every widget to re-pull the active theme's colors.

        Most widgets pick up a theme switch on their own via
        theme_changed (see theme.py); this is the manual fallback for
        anything that doesn't — a floating dialog opened before the
        switch, third-party chrome, etc.
        """
        self.setStyleSheet(self._theme_stylesheet())
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(theme_mod.app_stylesheet())
            for widget in app.allWidgets():
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()

    def save_rig_dialog(self) -> None:
        """Save the whole active rig — skeleton, images and its animation —
        so it can be added back into any project, as many times as wanted."""
        rig = self.project.active_rig
        if not rig.skeleton.bones:
            self.statusBar().showMessage("This rig has no bones to save yet")
            return
        selected = get_save_path(
            self, f"Save Rig “{rig.skeleton.name}”", "rig", RIG_FILTERS,
            self._default_filename(rig.skeleton.name, "rig", ".cold"),
            start_dir=self._project_dir(), project_dir=self._project_dir(),
        )
        if not selected:
            return
        try:
            missing = save_rig_file(rig, selected)
        except OSError as exc:
            QMessageBox.warning(self, "Save failed", f"Couldn't save to {selected}:\n{exc}")
            return
        msg = f"Saved rig '{rig.skeleton.name}' to {selected.name}"
        if missing:
            msg += f" — missing images not embedded: {', '.join(missing)}"
        self.statusBar().showMessage(msg)

    def save_selection_as_rig_dialog(self) -> None:
        bone_ids = list(self.selection.bone_ids)
        if not bone_ids:
            self.statusBar().showMessage("Select one or more bones to save as a rig")
            return
        selected = get_save_path(
            self, "Save Rig", "rig", RIG_FILTERS,
            self._default_filename(self.project.skeleton.name, "rig", ".cold"),
            start_dir=self._project_dir(), project_dir=self._project_dir(),
        )
        if not selected:
            return
        try:
            missing = save_rig(self.project.skeleton, Path(selected), bone_ids)
        except OSError as exc:
            QMessageBox.warning(self, "Save failed", f"Couldn't save to {selected}:\n{exc}")
            return
        msg = f"Saved rig to {Path(selected).name}"
        if missing:
            msg += f" — missing images not embedded: {', '.join(missing)}"
        self.statusBar().showMessage(msg)

    def import_rig_dialog(self) -> None:
        if not self.mode.allows_structure_changes:
            return
        path = get_open_path(self, "Merge Rig File into Active Rig", "rig", RIG_OR_PROJECT_FILTERS,
                             accept_label="Merge", start_dir=self._project_dir(), project_dir=self._project_dir())
        if not path:
            return
        try:
            pivots, bones, images = load_rig(Path(path))
        except ValueError as exc:
            QMessageBox.warning(self, "Couldn't import rig", str(exc))
            return
        if not bones:
            self.statusBar().showMessage("That file has no bones to import")
            return
        self.push_undo()
        new_ids = self.project.skeleton.graft(pivots, bones, images, offset=(24.0, 24.0))
        self.canvas.rebuild()
        self._refresh_tree()
        self.select_bones(new_ids, new_ids[-1])
        self.statusBar().showMessage(f"Imported {len(new_ids)} bone(s) from {Path(path).name}")

    def save_limb_dialog(self) -> None:
        bone_ids = list(self.selection.bone_ids)
        if not bone_ids:
            self.statusBar().showMessage("Select the bones that make up the limb, then Save Limb")
            return
        sk = self.project.skeleton

        # Candidate mount pivots: touched by exactly one of the selected
        # bones — i.e. the limb's own outer boundary, where it would
        # attach to whatever's outside the selection. A pivot touched by
        # two selected bones is an internal joint, not a valid mount.
        seen_pivots = list(dict.fromkeys(
            pid
            for bid in bone_ids if bid in sk.bones
            for pid in (sk.bones[bid].start_pivot_id, sk.bones[bid].end_pivot_id)
        ))
        candidates = []
        for pid in seen_pivots:
            touching = [b for b in sk.bones_for_pivot(pid) if b.id in bone_ids]
            if len(touching) == 1:
                candidates.append((pid, touching[0]))
        if not candidates:
            self.statusBar().showMessage(
                "No valid mount point — the selection has no single-bone boundary pivot"
            )
            return

        labels = [f"Pivot near {b.name} ({'start' if b.start_pivot_id == pid else 'end'})"
                  for pid, b in candidates]
        label, ok = QInputDialog.getItem(
            self, "Save Limb", "Mount pivot — where this limb will attach to a rig later:",
            labels, editable=False,
        )
        if not ok:
            return
        mount_pivot_id, mount_bone = candidates[labels.index(label)]
        first_joint_pivot_id = (
            mount_bone.end_pivot_id if mount_bone.start_pivot_id == mount_pivot_id
            else mount_bone.start_pivot_id
        )

        name, ok = QInputDialog.getText(self, "Save Limb", "Limb name:", text="Limb")
        if not ok or not name.strip():
            return
        selected = get_save_path(
            self, f"Save Limb “{name.strip()}”", "limb", LIMB_FILTERS,
            self._default_filename(name, "limb", ".cold"),
            start_dir=self._project_dir(), project_dir=self._project_dir(),
        )
        if not selected:
            return

        pivots, _bones, _images = sk.extract(bone_ids, pivot_ids=[mount_pivot_id])
        limb = Limb(
            name=name.strip(),
            mount_pivot_id=mount_pivot_id,
            first_joint_pivot_id=first_joint_pivot_id,
            bone_ids=list(bone_ids),
            # Order here must match extract()'s pivot order — see save_limb's
            # docstring on why Motions are positional, not id-keyed.
            pivot_ids=[p.id for p in pivots if p.id != mount_pivot_id],
            mounted=True,  # already structurally part of this rig
        )
        sk.limbs[limb.id] = limb

        try:
            missing = save_limb(sk, Path(selected), limb)
        except OSError as exc:
            del sk.limbs[limb.id]
            QMessageBox.warning(self, "Save failed", f"Couldn't save to {selected}:\n{exc}")
            return
        msg = f"Saved limb '{limb.name}' to {Path(selected).name}"
        if missing:
            msg += f" — missing images not embedded: {', '.join(missing)}"
        self.statusBar().showMessage(msg)

    def import_limb_dialog(self) -> None:
        if not self.mode.allows_structure_changes:
            return
        path = get_open_path(self, "Import Limb", "limb", LIMB_FILTERS, accept_label="Import",
                             start_dir=self._project_dir(), project_dir=self._project_dir())
        if not path:
            return
        try:
            name, mount_id, joint_id, pivots, bones, images, motions = load_limb(Path(path))
        except ValueError as exc:
            QMessageBox.warning(self, "Couldn't import limb", str(exc))
            return
        if not bones or mount_id is None or joint_id is None:
            self.statusBar().showMessage("That file has no usable limb data")
            return
        self.push_undo()
        sk = self.project.skeleton
        new_bone_ids, pid_map, _bid_map = sk.graft_with_map(pivots, bones, images, offset=(24.0, 24.0))
        if mount_id not in pid_map or joint_id not in pid_map:
            self.statusBar().showMessage("Limb file is missing its mount/first-joint pivot")
            return
        limb = Limb(
            name=name,
            mount_pivot_id=pid_map[mount_id],
            first_joint_pivot_id=pid_map[joint_id],
            bone_ids=new_bone_ids,
            # Same order-preservation requirement as save_limb_dialog — see
            # save_limb's docstring.
            pivot_ids=[pid_map[p.id] for p in pivots if p.id != mount_id],
            mounted=False,
        )
        # Motions are positional (matched to pivot_ids order), not id-keyed,
        # so they carry over unchanged — nothing to remap.
        limb.motions = motions
        sk.limbs[limb.id] = limb
        self.canvas.rebuild()
        self._refresh_tree()
        self.select_bones(new_bone_ids, new_bone_ids[-1])
        self.statusBar().showMessage(
            f"Imported limb '{name}' — position it, then right-click its mount pivot to attach it"
        )

    # -- Mount: fuse a detached limb's mount pivot onto a host pivot -------
    #
    # Same two-click, explicit-marking pattern as Solve's start/end frame
    # marking (_on_timeline_right_click) — right-click the limb's own mount
    # pivot to start, right-click the target host pivot to finish. No
    # auto-detection of "nearest" anything, for the same reason Solve
    # doesn't guess: explicit is unambiguous, guessing isn't.

    def _on_canvas_hovered(self, hit) -> None:
        if hit is None:
            self.hover_card.hide()
            return
        kind, object_id = hit
        skeleton = self.project.skeleton
        lines: list[str] = []
        if kind == "bone":
            bone = skeleton.bones.get(object_id)
            if bone is None:
                self.hover_card.hide()
                return
            title = f"Bone · {bone.name}"
            if bone.parent_id and bone.parent_id in skeleton.bones:
                lines.append(f"Parent: {skeleton.bones[bone.parent_id].name}")
            children = [c.name for c in skeleton.children_of(bone.id)]
            if children:
                lines.append(f"Children: {', '.join(children)}")
            limb = skeleton.limb_for_bone(bone.id)
            if limb:
                lines.append(f"Limb: {limb.name}")
        elif kind == "pivot":
            pivot = skeleton.pivots.get(object_id)
            if pivot is None:
                self.hover_card.hide()
                return
            title = "Pivot"
            touching = [b.name for b in skeleton.bones_for_pivot(pivot.id)]
            if touching:
                lines.append(f"Joins: {', '.join(touching)}")
            if pivot.pinned_to:
                lines.append("Pinned to another pivot")
        elif kind == "image":
            image = skeleton.images.get(object_id)
            if image is None:
                self.hover_card.hide()
                return
            title = f"Image · {image.name}"
            lines.append("Attached" if image.bound else "Free-floating")
            if image.bound and image.pivot_ids:
                names = []
                for pid in image.pivot_ids:
                    touching = skeleton.bones_for_pivot(pid)
                    names.append(touching[0].name if touching else pid[:8])
                lines.append(f"Attached to: {', '.join(names)}")
        else:
            self.hover_card.hide()
            return
        self.hover_card.show_for(QCursor.pos(), title, lines)

    def _on_canvas_pivot_right_click(self, pivot_id: str, global_pos) -> None:
        if self.mode.name != "Edit":
            return
        sk = self.project.skeleton
        menu = QMenu(self)
        if self._pending_mount_limb_id is None:
            limb = sk.limb_for_pivot(pivot_id)
            if limb is not None and not limb.mounted and limb.mount_pivot_id == pivot_id:
                act = menu.addAction(f"Mount limb '{limb.name}' from here")
                act.triggered.connect(lambda: self._mark_mount_start(limb.id))
            else:
                return  # nothing mount-related to offer on this pivot
        else:
            limb = sk.limbs.get(self._pending_mount_limb_id)
            if limb is None:
                self._pending_mount_limb_id = None
                return
            if pivot_id == limb.mount_pivot_id:
                act = menu.addAction(f"Cancel mounting '{limb.name}'")
                act.triggered.connect(self._cancel_mount)
            elif pivot_id in limb.pivot_ids:
                act = menu.addAction("Can't mount a limb onto its own pivot")
                act.setEnabled(False)
                menu.addSeparator()
                cancel_act = menu.addAction("Cancel mount")
                cancel_act.triggered.connect(self._cancel_mount)
            else:
                act = menu.addAction(f"Mount limb '{limb.name}' here")
                act.triggered.connect(lambda: self._do_mount(limb.id, pivot_id))
                menu.addSeparator()
                cancel_act = menu.addAction("Cancel mount")
                cancel_act.triggered.connect(self._cancel_mount)
        menu.exec(global_pos)

    def _mark_mount_start(self, limb_id: str) -> None:
        self._pending_mount_limb_id = limb_id
        limb = self.project.skeleton.limbs.get(limb_id)
        name = limb.name if limb else "limb"
        self.statusBar().showMessage(
            f"Mount start: '{name}' — right-click a host pivot to attach it, or Cancel."
        )

    def _do_mount(self, limb_id: str, host_pivot_id: str) -> None:
        self._pending_mount_limb_id = None
        sk = self.project.skeleton
        limb = sk.limbs.get(limb_id)
        if limb is None:
            return
        self.push_undo()
        if sk.mount_limb(limb, host_pivot_id):
            self.canvas.rebuild()
            self._refresh_tree()
            self.statusBar().showMessage(f"Mounted '{limb.name}'")
        else:
            self.statusBar().showMessage(f"Couldn't mount '{limb.name}' there")

    def _cancel_mount(self) -> None:
        self._pending_mount_limb_id = None
        self.statusBar().showMessage("Mount canceled.")

    # -- Motion: capture from existing frames, insert onto the timeline ----

    def _capture_motion_dialog(self) -> None:
        if self.mode.name != "Animate":
            return
        sk = self.project.skeleton
        limb = sk.limb_for_bone(self.selection.bone_id) if self.selection.bone_id else None
        if limb is None or not limb.mounted:
            return
        anim = self.project.animation
        set_frames = anim.set_frames()
        if not set_frames:
            self.statusBar().showMessage("No Set frames to capture a Motion from")
            return
        fps, last = anim.fps, anim.frame_count - 1
        start_s, ok = QInputDialog.getDouble(
            self, "Capture Motion", "Start (seconds):",
            value=set_frames[0] / fps, minValue=0.0, maxValue=last / fps, decimals=2, step=1 / fps,
        )
        if not ok:
            return
        start = min(seconds_to_frame(start_s, fps), last)
        end_s, ok = QInputDialog.getDouble(
            self, "Capture Motion", "End (seconds):",
            value=max(set_frames[-1], start) / fps, minValue=start / fps, maxValue=last / fps,
            decimals=2, step=1 / fps,
        )
        if not ok:
            return
        end = max(start, min(seconds_to_frame(end_s, fps), last))
        name, ok = QInputDialog.getText(self, "Capture Motion", "Motion name:", text="Motion")
        if not ok or not name.strip():
            return
        motion = capture_motion(sk, anim, limb, name.strip(), start, end)
        # capture_motion scrubs the skeleton through [start, end] to record
        # each frame's local offsets — leave it showing the current frame
        # again rather than wherever that scrub landed.
        self._apply_anim_frame(self._anim_frame)
        self.canvas.rebuild()
        self._sync_selection_ui()
        self.statusBar().showMessage(f"Captured motion '{motion.name}' ({self._t(motion.frame_count)})")

    def _insert_motion_dialog(self) -> None:
        if self.mode.name != "Animate":
            return
        sk = self.project.skeleton
        limb = sk.limb_for_bone(self.selection.bone_id) if self.selection.bone_id else None
        if limb is None or not limb.mounted or not limb.motions:
            return
        motion_id = self.motion_combo.currentData()
        motion = limb.motion(motion_id) if motion_id else None
        if motion is None:
            return
        self.push_undo()
        start_frame = self._anim_frame
        insert_motion(sk, self.project.animation, limb, motion, start_frame)
        self.project.sync_timeline()  # the motion may have run past the end
        self._apply_anim_frame(self._anim_frame)
        self._refresh_timeline()
        self.canvas.rebuild()
        self.statusBar().showMessage(f"Inserted '{motion.name}' at {self._t(start_frame)}")

    def import_image(self) -> None:
        paths = get_open_paths(self, "Import PNG", "image", PNG_FILTERS, accept_label="Import",
                               start_dir=self._project_dir(), project_dir=self._project_dir())
        if not paths:
            return
        self.push_undo()
        centre = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        image = None
        for i, path in enumerate(paths):
            # Stagger multi-file imports so they don't land stacked exactly on
            # top of one another and hide each other.
            image = self.project.skeleton.add_image(str(path), centre.x() - 80 + i * 24, centre.y() - 80 + i * 24)
        self._refresh_all()
        self.select_image(image.id)
        if len(paths) == 1:
            self.statusBar().showMessage(f"Imported {Path(paths[0]).name} — position it, select ≥2 joints, then Attach")
        else:
            self.statusBar().showMessage(f"Imported {len(paths)} images — position each, select ≥2 joints, then Attach")

    def _rebuild_attach_point_rows(self, *_args) -> None:
        while self.attach_points_layout.count():
            item = self.attach_points_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._attach_point_combos = []
        skeleton = self.project.skeleton
        count = self.attach_count_combo.currentData() or 2
        for i in range(count):
            combo = QComboBox()
            combo.addItem("— choose pivot —", None)
            for pid in skeleton.pivots:
                combo.addItem(self._pivot_label(pid), pid)
            if i < len(self._attach_preselect):
                idx = combo.findData(self._attach_preselect[i])
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            self.attach_points_layout.addWidget(combo)
            self._attach_point_combos.append(combo)

    def _suggest_attach_pivots(self, image) -> list[str]:
        """Pivots to prefill Attach with for a free image: the joints lying
        under it (on its opaque pixels if any are, else anywhere in its
        bounds). With only one under it, the second guess is whichever of
        that joint's bone neighbours sits nearest the image's centre. Just
        a prefill — nothing attaches until the user clicks Attach."""
        item = self.canvas.items.get(("image", image.id))
        if item is None:
            return []
        sk = self.project.skeleton
        bounds = item.mapToScene(item.boundingRect())
        pixels = item.pixmap().toImage()
        under, opaque = [], []
        for pivot in sk.pivots.values():
            if pivot.on_bone in sk.bones:
                continue
            at = QPointF(pivot.x, pivot.y)
            if not bounds.containsPoint(at, Qt.OddEvenFill):
                continue
            under.append(pivot.id)
            local = item.mapFromScene(at).toPoint()
            if pixels.valid(local) and pixels.pixelColor(local).alpha() > 0:
                opaque.append(pivot.id)
        found = (opaque or under)[:6]
        if len(found) != 1:
            return found
        pid = found[0]
        neighbours = [b.end_pivot_id if b.start_pivot_id == pid else b.start_pivot_id
                      for b in sk.bones_for_pivot(pid)]
        neighbours = [n for n in dict.fromkeys(neighbours) if n in sk.pivots and n != pid]
        if not neighbours:
            return found
        centre = bounds.boundingRect().center()
        guess = min(neighbours, key=lambda n: (sk.pivots[n].x - centre.x()) ** 2 + (sk.pivots[n].y - centre.y()) ** 2)
        return [pid, guess]

    def _rebuild_attached_points_list(self, image) -> None:
        while self.attached_points_layout.count():
            item = self.attached_points_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not image.pivot_ids:
            self.attached_points_layout.addWidget(QLabel("not attached"))
            return
        for pid in image.pivot_ids:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(QLabel(self._pivot_label(pid)), 1)
            edit_btn = QPushButton("✎")
            edit_btn.setFixedWidth(24)
            edit_btn.setToolTip("Select this pivot to edit its position")
            edit_btn.clicked.connect(lambda _checked=False, p=pid: self.select_pivot(p))
            row_layout.addWidget(edit_btn)
            self.attached_points_layout.addWidget(row)

    def attach_image_to_points(self) -> None:
        if not self.mode.allows_structure_changes or not self.selection.image_id:
            return
        pivot_ids = [c.currentData() for c in self._attach_point_combos]
        pivot_ids = [p for p in pivot_ids if p]
        if len(pivot_ids) < 2 or len(set(pivot_ids)) != len(pivot_ids):
            self.statusBar().showMessage("Pick at least 2 distinct pivots to attach to")
            return
        image_id = self.selection.image_id
        self.push_undo()
        if self.project.skeleton.attach_image_layer(image_id, pivot_ids):
            self.canvas.rebuild()
            self._refresh_tree()
            self.select_image(image_id)
            self.statusBar().showMessage("Image attached — it now follows and scales with those joints")
        else:
            self._undo_stack.pop()
            self._update_undo_action()

    def _apply_image_scale(self, *_args) -> None:
        if not self.mode.allows_structure_changes or not self.selection.image_id:
            return
        image = self.project.skeleton.images.get(self.selection.image_id)
        if not image or image.bound:
            return
        self.push_undo(coalesce=f"imgscale:{image.id}")
        image.scale_x = self.scale_x_spin.value()
        image.scale_y = self.scale_y_spin.value()
        self.canvas.rebuild()

    def _apply_image_rotation(self, *_args) -> None:
        if not self.mode.allows_structure_changes or not self.selection.image_id:
            return
        image = self.project.skeleton.images.get(self.selection.image_id)
        if not image or image.bound:
            return
        self.push_undo(coalesce=f"imgrot:{image.id}")
        image.rotation = self.image_rot_spin.value()
        self.canvas.rebuild()

    def flip_image(self, axis: str) -> None:
        if not self.mode.allows_structure_changes or not self.selection.image_id:
            return
        image = self.project.skeleton.images.get(self.selection.image_id)
        if not image or image.bound:
            return
        self.push_undo()
        if axis == "h":
            image.scale_x = -image.scale_x
        else:
            image.scale_y = -image.scale_y
        self.canvas.rebuild()
        self._sync_selection_ui()

    def detach_image(self) -> None:
        if not self.selection.image_id:
            return
        self.push_undo()
        self.project.skeleton.detach_image_layer(self.selection.image_id)
        self.canvas.rebuild()
        self._refresh_tree()
        self._sync_tree_selection()
        self._sync_selection_ui()

    def _restack_image(self, direction: int) -> None:
        image = self.project.skeleton.images.get(self.selection.image_id)
        if not image:
            return
        self.push_undo(coalesce=f"z:{image.id}")
        if self.project.move_image(image.id, direction):
            self.canvas.rebuild()
            self._refresh_tree()
            self._sync_tree_selection()

    def _on_images_reordered(self, front_to_back: list) -> None:
        """A drag in the Layers panel: the Images rows, top (nearest the viewer) first."""
        self.push_undo()
        self.project.restack_images(front_to_back)
        self.canvas.rebuild()
        self._refresh_tree()
        self._sync_tree_selection()
        self.statusBar().showMessage("Layer order changed")

    def _selected_collider(self) -> Collider | None:
        cid = self.selection.collider_id
        return next((c for c in self.project.colliders if c.id == cid), None) if cid else None

    def select_collider(self, collider_id: str) -> None:
        self.selection.clear()
        self.selection.collider_id = collider_id
        self._after_selection_change()

    def add_collider(self, x: float, y: float, width: float, height: float) -> None:
        if not self.mode.allows_structure_changes:
            return
        self.push_undo()
        collider = Collider(x, y, width, height)
        self.project.colliders.append(collider)
        self.push_rigs_out_of_colliders()
        self.canvas.rebuild()
        self.select_collider(collider.id)
        self.statusBar().showMessage(
            "Floor/Wall added — joints can't enter it. Set Magnet in the inspector to keep feet planted.")

    def push_rigs_out_of_colliders(self) -> None:
        """Joints a new or moved floor/wall now overlaps get pushed out, and
        the rig settles around them."""
        for rig in self.project.rigs.values():
            if rig.skeleton.collide():
                rig.skeleton.solve(set(), iterations=24)

    def _set_collider_magnet(self, percent: int) -> None:
        collider = self._selected_collider()
        if collider is None or not self.mode.allows_structure_changes:
            return
        self.push_undo(coalesce=f"magnet:{collider.id}")
        collider.magnet = percent / 100.0
        self.canvas._style_selection()

    # -- backdrop -------------------------------------------------------------

    def set_backdrop_dialog(self) -> None:
        path = get_open_path(self, "Set Backdrop", "image", PNG_FILTERS, accept_label="Set Backdrop",
                             start_dir=self._project_dir(), project_dir=self._project_dir())
        if not path:
            return
        from PySide6.QtGui import QImageReader
        size = QImageReader(str(path)).size()
        if not size.isValid():
            QMessageBox.warning(self, "Set Backdrop", f"Couldn't read {path.name} as an image.")
            return
        self.push_undo()
        self.project.backdrop = Backdrop(str(path), export=self.project.backdrop.export
                                         if self.project.backdrop else True)
        if self.project.frame is not None:
            self.fit_backdrop_to_frame(quiet=True)
        else:
            # Natural size, centred on what's in view.
            centre = self.canvas.mapToScene(self.canvas.viewport().rect().center())
            self.project.backdrop.x = centre.x() - size.width() / 2
            self.project.backdrop.y = centre.y() - size.height() / 2
        self.canvas.rebuild()
        self._sync_backdrop_action()
        self.statusBar().showMessage(f"Backdrop set to {path.name}")

    def fit_backdrop_to_frame(self, quiet: bool = False) -> None:
        """Scale the backdrop to cover the frame border exactly (cropping the
        overflow evenly), so it fills every exported frame."""
        backdrop, frame = self.project.backdrop, self.project.frame
        if backdrop is None or frame is None:
            if not quiet:
                self.statusBar().showMessage("Needs both a backdrop and a frame border (Edit ▸ Frame Border…)")
            return
        from PySide6.QtGui import QImageReader
        size = QImageReader(backdrop.path).size()
        if not size.isValid():
            return
        if not quiet:
            self.push_undo()
        backdrop.scale = max(frame.width / size.width(), frame.height / size.height())
        backdrop.x = frame.x + (frame.width - size.width() * backdrop.scale) / 2
        backdrop.y = frame.y + (frame.height - size.height() * backdrop.scale) / 2
        self.canvas.rebuild()
        if not quiet:
            self.statusBar().showMessage("Backdrop fitted to the frame border")

    def remove_backdrop(self) -> None:
        if self.project.backdrop is None:
            return
        self.push_undo()
        self.project.backdrop = None
        self.canvas.rebuild()
        self._sync_backdrop_action()
        self.statusBar().showMessage("Backdrop removed")

    def _toggle_backdrop_export(self) -> None:
        if self.project.backdrop is None:
            self._sync_backdrop_action()
            self.statusBar().showMessage("Set a backdrop first (Scene ▸ Set Backdrop…)")
            return
        self.project.backdrop.export = self.backdrop_export_action.isChecked()
        self.statusBar().showMessage("Backdrop will be the export background" if self.project.backdrop.export
                                     else "Backdrop is editor-only — exports won't include it")

    def _sync_backdrop_action(self) -> None:
        backdrop = self.project.backdrop
        self.backdrop_export_action.setChecked(bool(backdrop and backdrop.export))

    def _export_frame_and_backdrop(self):
        """(frame bounds, backdrop) for an export. With the backdrop exported
        and no frame border, the backdrop itself becomes the frame, so the
        whole picture is in shot."""
        backdrop = self.project.backdrop if self.project.backdrop and self.project.backdrop.export else None
        if self.project.frame is not None:
            return self.project.frame.bounds(), backdrop
        if backdrop is not None:
            from PySide6.QtGui import QImageReader
            size = QImageReader(backdrop.path).size()
            if size.isValid():
                return (backdrop.x, backdrop.y, backdrop.x + size.width() * backdrop.scale,
                        backdrop.y + size.height() * backdrop.scale), backdrop
        return None, backdrop

    def select_image(self, image_id: str) -> None:
        self.selection.select_image(image_id)
        self._after_selection_change()

    def select_pivots(self, pivot_ids) -> None:
        ids = list(pivot_ids)
        self.selection.pivot_ids = set(ids)
        self.selection.pivot_id = ids[-1] if ids else None
        self.selection.bone_id = self.selection.image_id = None
        self.selection.bone_ids = set()
        self._after_selection_change()

    def toggle_pivot(self, pivot_id: str) -> None:
        self.selection.toggle_pivot(pivot_id)
        self._after_selection_change()

    def _after_selection_change(self) -> None:
        self._undo_tag = None
        self.fuse_partner = None
        self._sync_selection_ui()
        self._sync_tree_selection()
        self.canvas._style_selection()
        self.canvas.update()

    def select_bone(self, bone_id: str) -> None:
        self.selection.select_bone(bone_id)
        self._after_selection_change()

    def select_bones(self, bone_ids, primary: str | None = None) -> None:
        self.selection.set_bones(bone_ids, primary)
        self._after_selection_change()

    def toggle_bone(self, bone_id: str) -> None:
        self.selection.toggle_bone(bone_id)
        self._after_selection_change()

    def select_pivot(self, pivot_id: str) -> None:
        self.selection.select_pivot(pivot_id)
        self._after_selection_change()

    def select_all_bones(self) -> None:
        bone_ids = list(self.project.skeleton.bones)
        if bone_ids:
            self.select_bones(bone_ids)

    def select_none(self) -> None:
        self.selection.clear()
        self._after_selection_change()

    def invert_selection(self) -> None:
        all_ids = set(self.project.skeleton.bones)
        inverted = all_ids - self.selection.bone_ids
        self.select_bones(inverted)

    def _toggle_layers_panel(self) -> None:
        self.layers_panel.setVisible(self.layers_view_action.isChecked())

    def _tree_selected(self) -> None:
        items = self.tree.selectedItems()
        data = [it.data(0, Qt.UserRole) for it in items]
        bone_ids = [oid for kind, oid in data if kind == "bone"]
        pivot_ids = [oid for kind, oid in data if kind == "pivot"]
        image_ids = [oid for kind, oid in data if kind == "image"]
        group_ids = [oid for kind, oid in data if kind == "group"]
        if bone_ids:
            # de-dupe while keeping order (folder + line rows share an id)
            seen = list(dict.fromkeys(bone_ids))
            self.selection.set_bones(seen, seen[-1])
            if pivot_ids:
                self.selection.pivot_ids = set(pivot_ids)
                self.selection.pivot_id = pivot_ids[-1]
            self._after_selection_change()
        elif pivot_ids:
            self.select_pivots(dict.fromkeys(pivot_ids))
        elif image_ids:
            owner = next((r for r in self.project.rigs.values() if image_ids[-1] in r.skeleton.images), None)
            if owner is not None and owner.id != self.project.active_rig_id:
                # The panel lists every visible rig's images; editing one means
                # making its rig the active one (deferred: it rebuilds this tree).
                wanted = image_ids[-1]
                QTimer.singleShot(0, lambda: (self.set_active_rig(owner.id), self.select_image(wanted)))
            else:
                self.select_image(image_ids[-1])
        elif group_ids:
            group = self.project.skeleton.groups.get(group_ids[-1])
            if group and group.bone_ids:
                self.select_bones(group.bone_ids, group.bone_ids[-1])

    def _sync_tree_selection(self) -> None:
        if self.selection.image_id:
            targets = {("image", self.selection.image_id)}
        else:
            targets = ({("pivot", pid) for pid in self.selection.pivot_ids}
                       | {("bone", bid) for bid in self.selection.bone_ids})
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        it = QTreeWidgetItemIterator(self.tree)
        while it.value():
            if it.value().data(0, Qt.UserRole) in targets:
                it.value().setSelected(True)
            it += 1
        self.tree.blockSignals(False)

    def spawn_child_bone(self) -> None:
        if not self.mode.allows_structure_changes or not self.selection.pivot_id:
            return
        self.push_undo()
        bone = self.project.skeleton.spawn_child_bone(self.selection.pivot_id)
        if not bone:
            self._undo_stack.pop()
            self._update_undo_action()
            return
        self.canvas.rebuild()
        self._refresh_tree()
        self.select_bone(bone.id)
        self.statusBar().showMessage(f"Spawned {bone.name}")

    def _pivot_label(self, pivot_id: str) -> str:
        parts = []
        for bone in self.project.skeleton.bones_for_pivot(pivot_id):
            end = "start" if bone.start_pivot_id == pivot_id else "end"
            parts.append(f"{bone.name} {end}")
        pivot = self.project.skeleton.pivots[pivot_id]
        return " / ".join(parts) if parts else f"free ({pivot.x:.0f}, {pivot.y:.0f})"

    def merge_pivot(self) -> None:
        if not self.mode.allows_structure_changes or not self.selection.pivot_id:
            return
        target = self.merge_combo.currentData()
        if not target:
            return
        self.push_undo()
        if not self.project.skeleton.merge_pivots(self.selection.pivot_id, target):
            self._undo_stack.pop()
            self._update_undo_action()
            self.statusBar().showMessage("Cannot combine those pivots")
            return
        self.canvas.rebuild()
        self._refresh_tree()
        self.select_pivot(target)
        self.statusBar().showMessage("Pivots combined")

    def _apply_pivot_inspector(self, *_args) -> None:
        structure = self.mode.allows_structure_changes
        pose_ok = getattr(self.mode, "allows_pose_changes", False)
        if (not structure and not pose_ok) or len(self.selection.pivot_ids) != 1:
            return
        pivot = self.project.skeleton.pivots.get(self.selection.pivot_id)
        if not pivot or pivot.pinned_to:
            return
        self.push_undo(coalesce=f"pivot:{pivot.id}")
        if structure:
            pivot.elasticity = self.elasticity_spin.value()
        self.project.skeleton.drag_pivot(pivot.id, self.px_spin.value(), self.py_spin.value())
        self.canvas.rebuild()
        if pose_ok and not structure:
            self.on_pose_edited()

    def _apply_slide(self, *_args) -> None:
        if not self.mode.allows_structure_changes or len(self.selection.pivot_ids) != 1:
            return
        pivot = self.project.skeleton.pivots.get(self.selection.pivot_id)
        if not pivot or not pivot.pinned_to:
            return
        self.push_undo(coalesce=f"slide:{pivot.id}")
        if self.project.skeleton.set_pin_slide(pivot.id, self.slide_spin.value()):
            self.canvas.rebuild()
        else:
            self._undo_stack.pop()
            self._update_undo_action()

    def _apply_group_lock(self, checked: bool) -> None:
        if not self.mode.allows_structure_changes or not self.selection.bone_id:
            return
        group = self.project.skeleton.group_for_bone(self.selection.bone_id)
        if not group or group.locked == checked:
            return
        self.push_undo()
        self.project.skeleton.set_group_locked(group.id, checked)
        self.canvas.rebuild()
        self._refresh_tree()
        self._sync_tree_selection()
        self._sync_selection_ui()

    def _sync_selection_ui(self) -> None:
        skeleton = self.project.skeleton
        bone = skeleton.bones.get(self.selection.bone_id) if self.selection.bone_id else None
        single_pivot = len(self.selection.pivot_ids) == 1
        # Shift-click can mix bones and pivots; the bone inspector wins then,
        # and the title counts the pivots riding along.
        pivot = skeleton.pivots.get(self.selection.pivot_id) if single_pivot and not bone else None
        multi_pivots = len(self.selection.pivot_ids) >= 2 and not bone
        image = skeleton.images.get(self.selection.image_id) if self.selection.image_id else None
        collider = self._selected_collider()
        extra = len(self.selection.bone_ids) - 1
        if bone:
            n_piv = len(self.selection.pivot_ids)
            self.inspector.setTitle(f"Bone · {bone.name}" + (f"  (+{extra} more)" if extra > 0 else "")
                                    + (f"  + {n_piv} pivot{'s' if n_piv != 1 else ''}" if n_piv else ""))
        elif pivot:
            self.inspector.setTitle("Pivot")
        elif multi_pivots:
            self.inspector.setTitle(f"{len(self.selection.pivot_ids)} pivots")
        elif image:
            self.inspector.setTitle(f"Image · {image.name}" + ("  (attached)" if image.bound else "  (free)"))
        elif collider:
            self.inspector.setTitle(f"Floor/Wall · {collider.width:.0f}×{collider.height:.0f}")
        else:
            self.inspector.setTitle("Nothing selected")
        structural_target = bone is not None or pivot is not None or multi_pivots
        self.actions_box.setVisible(structural_target or image is not None or collider is not None)
        can_edit = self.mode.allows_structure_changes
        self.action_delete_btn.setEnabled(can_edit and (structural_target or image is not None
                                                        or collider is not None))
        self._form.setRowVisible(self.magnet_spin, collider is not None)
        if collider is not None:
            self.magnet_spin.blockSignals(True)
            self.magnet_spin.setValue(round(collider.magnet * 100))
            self.magnet_spin.blockSignals(False)
            self.magnet_spin.setEnabled(can_edit)
        self.action_flip_h_btn.setEnabled(can_edit and structural_target)
        self.action_flip_v_btn.setEnabled(can_edit and structural_target)
        self.action_group_btn.setEnabled(can_edit and bool(self.selection.bone_ids))
        self.action_ungroup_btn.setEnabled(can_edit and bool(self.selection.bone_ids))
        self.action_save_limb_btn.setEnabled(can_edit and bool(self.selection.bone_ids))
        self.action_fuse_btn.setVisible(can_edit and self.fuse_partner is not None)
        for w in self._bone_rows:
            self._form.setRowVisible(w, bone is not None)
        for w in self._group_rows:
            self._form.setRowVisible(w, False)
        for w in self._limb_rows:
            self._form.setRowVisible(w, False)
        for w in self._pivot_rows:
            self._form.setRowVisible(w, pivot is not None)
        for w in self._image_rows:
            self._form.setRowVisible(w, image is not None)
        if image is not None:
            self.detach_btn.setEnabled(image.bound)
            for w in self._free_image_rows:
                self._form.setRowVisible(w, not image.bound)
                w.setEnabled(not image.bound and self.mode.allows_structure_changes)
            for w in (self.image_rot_spin, self.scale_x_spin, self.scale_y_spin):
                w.blockSignals(True)
            self.image_rot_spin.setValue(image.rotation)
            self.scale_x_spin.setValue(image.scale_x)
            self.scale_y_spin.setValue(image.scale_y)
            for w in (self.image_rot_spin, self.scale_x_spin, self.scale_y_spin):
                w.blockSignals(False)
            self._attach_preselect = list(image.pivot_ids) or self._suggest_attach_pivots(image)
            count = max(2, len(self._attach_preselect))
            self.attach_count_combo.blockSignals(True)
            idx = self.attach_count_combo.findData(count)
            self.attach_count_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.attach_count_combo.blockSignals(False)
            self._rebuild_attach_point_rows()
            self._rebuild_attached_points_list(image)
        structure = self.mode.allows_structure_changes
        pose_ok = getattr(self.mode, "allows_pose_changes", False)
        enabled = bone is not None and structure
        for w in self._bone_rows:
            w.setEnabled(enabled)
        # Rotation is poseable in Animate mode.
        self.rot_spin.setEnabled(bone is not None and (structure or pose_ok))
        structure = self.mode.allows_structure_changes
        pose_ok = getattr(self.mode, "allows_pose_changes", False)
        pivot_enabled = pivot is not None and not pivot.pinned_to and (structure or pose_ok)
        self.px_spin.setEnabled(pivot_enabled)
        self.py_spin.setEnabled(pivot_enabled)
        self.elasticity_spin.setEnabled(pivot is not None and self.mode.allows_structure_changes)
        self.spawn_child_btn.setEnabled(pivot is not None and self.mode.allows_structure_changes)
        slide_helper = None
        if pivot and pivot.pinned_to:
            target = skeleton.pivots.get(pivot.pinned_to)
            if target and target.on_bone in skeleton.bones:
                slide_helper = target
        self.slide_spin.setEnabled(slide_helper is not None and self.mode.allows_structure_changes)
        if pivot:
            for w in (self.px_spin, self.py_spin, self.elasticity_spin, self.slide_spin):
                w.blockSignals(True)
            self.px_spin.setValue(pivot.x)
            self.py_spin.setValue(pivot.y)
            self.elasticity_spin.setValue(pivot.elasticity)
            if slide_helper is not None:
                host = skeleton.bones[slide_helper.on_bone]
                self.slide_spin.setValue(slide_helper.on_bone_t)
                self.pin_label.setText(f"sliding on {host.name} @ {slide_helper.on_bone_t:.2f}")
            else:
                self.slide_spin.setValue(0.0)
                self.pin_label.setText(f"pinned → {pivot.pinned_to[:8]}" if pivot.pinned_to else "free")
            for w in (self.px_spin, self.py_spin, self.elasticity_spin, self.slide_spin):
                w.blockSignals(False)
            self.merge_combo.blockSignals(True)
            self.merge_combo.clear()
            others = [pid for pid in skeleton.pivots if pid != pivot.id]
            for pid in others:
                self.merge_combo.addItem(self._pivot_label(pid), pid)
            self.merge_combo.blockSignals(False)
            self.merge_combo.setEnabled(bool(others) and self.mode.allows_structure_changes)
            self.merge_btn.setEnabled(bool(others) and self.mode.allows_structure_changes)
        if bone:
            blocked = (self.name_edit, self.rot_spin, self.length_spin, self.lock_check)
            for w in blocked:
                w.blockSignals(True)
            self.name_edit.setText(bone.name)
            self.rot_spin.setValue(bone.rotation)
            self.length_spin.setValue(bone.length)
            self.lock_check.setChecked(bone.locked)
            for w in blocked:
                w.blockSignals(False)
            self.length_spin.setEnabled(enabled and not skeleton.is_effectively_locked(bone.id))
            group = skeleton.group_for_bone(bone.id)
            for w in self._group_rows:
                self._form.setRowVisible(w, group is not None)
            if group:
                self.group_label.setText(group.name)
                self.group_lock_check.blockSignals(True)
                self.group_lock_check.setChecked(group.locked)
                self.group_lock_check.blockSignals(False)
                self.group_lock_check.setEnabled(enabled)
            # Limb/Motion — only for a bone on a *mounted* limb, in Animate
            # mode (Capture/Insert both operate on animation data, not
            # anything Edit-mode has a use for).
            limb = skeleton.limb_for_bone(bone.id)
            show_limb = limb is not None and limb.mounted and self.mode.name == "Animate"
            for w in self._limb_rows:
                self._form.setRowVisible(w, show_limb)
            if show_limb:
                self.limb_label.setText(limb.name)
                self.motion_combo.blockSignals(True)
                self.motion_combo.clear()
                for m in limb.motions:
                    self.motion_combo.addItem(f"{m.name} ({m.frame_count}f)", m.id)
                self.motion_combo.blockSignals(False)
                self.insert_motion_btn.setEnabled(bool(limb.motions) and not self._posing_locked)
                self.capture_motion_btn.setEnabled(not self._posing_locked)

    def _inspector_changed(self, *_args, changed: str | None = None) -> None:
        self.apply_inspector(changed=changed)

    def apply_inspector(self, changed: str | None = None) -> None:
        """`changed` names the one control the user actually edited ("lock",
        "rotation", "length", "name", or None for the Apply
        button). Only that field is copied onto the rest of a multi-bone
        selection — the primary bone always gets every field applied, same
        as a single-bone edit always did, but e.g. changing Rotation must
        not also stamp the Lock checkbox (which just reflects the
        primary bone's own state) onto every other selected bone."""
        if not self.selection.bone_id:
            return
        structure = self.mode.allows_structure_changes
        pose_ok = getattr(self.mode, "allows_pose_changes", False)
        if not structure and not pose_ok:
            return
        skeleton = self.project.skeleton
        bone = skeleton.bones.get(self.selection.bone_id)
        if not bone:
            return
        self.push_undo(coalesce=f"bone:{sorted(self.selection.bone_ids)}")
        if structure:
            locked = self.lock_check.isChecked()
            for bid in self.selection.bone_ids:
                other = skeleton.bones.get(bid)
                if not other:
                    continue
                if bid == bone.id or changed == "lock":
                    other.locked = locked
            bone.name = self.name_edit.text().strip() or bone.name
        # Rotation is a pose change — allowed in both Edit and Animate.
        new_rotation = self.rot_spin.value()
        if (structure or pose_ok) and round(new_rotation, 6) != round(bone.rotation, 6):
            skeleton.set_bone_rotation(bone.id, new_rotation)
        if structure:
            new_length = self.length_spin.value()
            if not skeleton.is_effectively_locked(bone.id) and round(new_length, 6) != round(bone.length, 6):
                skeleton.set_bone_length(bone.id, new_length)
        self.canvas.rebuild()
        self._refresh_tree()
        self._sync_tree_selection()
        self._sync_selection_ui()
        if pose_ok and not structure:
            self.on_pose_edited()

    def _layer_group(self, label: str) -> QTreeWidgetItem:
        group = QTreeWidgetItem([label])
        group.setFlags(group.flags() & ~Qt.ItemIsSelectable)
        group.setData(0, Qt.UserRole, ("layer-group", label))
        self.tree.addTopLevelItem(group)
        group.setExpanded(True)
        return group

    def _refresh_tree(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        skeleton = self.project.skeleton

        # The Images group leads: it is the stacking order, nearest the viewer
        # first. Every visible rig's images share one stack on the canvas, so
        # they share one list here.
        stack = [(rig, img) for rig, img in reversed(self.project.image_stack()) if rig.active]
        if stack:
            images_group = self._layer_group("Images")
            images_group.setText(0, "Images  (front → back)")
            images_group.setToolTip(0, "Top of the list is closest to the viewer.\nDrag a layer up or down to restack it.")
            images_group.setData(0, Qt.UserRole, ("layer-group", "Images"))
            multi = sum(1 for r in self.project.rigs.values() if r.active) > 1
            for rig, img in stack:
                tag = "attached" if img.bound else "free"
                label = f"{img.name}  ({tag}{', ' + rig.skeleton.name if multi else ''})"
                item = QTreeWidgetItem([label])
                item.setData(0, Qt.UserRole, ("image", img.id))
                item.setFlags((item.flags() | Qt.ItemIsDragEnabled) & ~Qt.ItemIsDropEnabled)
                images_group.addChild(item)

        bones_group = self._layer_group("Bones")

        def add(parent_item, bone):
            folder = QTreeWidgetItem([bone.name])
            folder.setData(0, Qt.UserRole, ("bone", bone.id))
            (parent_item.addChild(folder) if parent_item else bones_group.addChild(folder))
            tags = ("  (rigid)" if skeleton.is_effectively_locked(bone.id) else "")
            line = QTreeWidgetItem(["— bone" + tags])
            line.setData(0, Qt.UserRole, ("bone", bone.id))
            line.setFlags(line.flags() & ~Qt.ItemIsSelectable)
            folder.addChild(line)
            for label, pid in (("● start pivot", bone.start_pivot_id), ("● end pivot", bone.end_pivot_id)):
                pit = QTreeWidgetItem([label])
                pit.setData(0, Qt.UserRole, ("pivot", pid))
                folder.addChild(pit)
            for child in skeleton.children_of(bone.id):
                add(folder, child)
            folder.setExpanded(True)
        for root in skeleton.roots():
            add(None, root)

        if skeleton.groups:
            groups_group = self._layer_group("Bone Groups")
            for group in sorted(skeleton.groups.values(), key=lambda g: g.name.lower()):
                item = QTreeWidgetItem([group.name + (f"  (fused, {len(group.bone_ids)} bones)"
                                                        if group.locked else f"  ({len(group.bone_ids)} bones)")])
                item.setData(0, Qt.UserRole, ("group", group.id))
                groups_group.addChild(item)

        self.tree.blockSignals(False)

    def _refresh_all(self) -> None:
        self._refresh_tree()
        self._sync_tree_selection()
        self.canvas.set_skeleton(self.project.skeleton)
        self._sync_selection_ui()
        self._update_undo_action()
        self._refresh_rig_box()

    # -- Rigs: active rig, Fuse (Edit), Attach (Animate) ---------------------

    def _refresh_rig_box(self) -> None:
        self.rig_list.blockSignals(True)
        self.rig_list.clear()
        for rig in self.project.rigs.values():
            item = QListWidgetItem(rig.skeleton.name + ("" if rig.active else "  (hidden)"))
            item.setData(Qt.UserRole, rig.id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if rig.active else Qt.Unchecked)
            item.setToolTip("Checkbox shows or hides this rig; select it to edit it")
            self.rig_list.addItem(item)
            if rig.id == self.project.active_rig_id:
                self.rig_list.setCurrentItem(item)
        self.rig_list.blockSignals(False)
        self.rig_delete_btn.setEnabled(self.mode.allows_structure_changes and len(self.project.rigs) > 1)
        self.rig_add_btn.setEnabled(self.mode.allows_structure_changes)
        self.rig_duplicate_btn.setEnabled(self.mode.allows_structure_changes)
        att = self.project.active_rig.attached_to
        target = self.project.rigs.get(att.target_rig_id) if att else None
        if att is None or target is None:
            self.rig_attach_label.setText("not attached")
        else:
            span = f"from frame {att.start_frame}" + (f" to {att.end_frame - 1}" if att.end_frame is not None else "")
            self.rig_attach_label.setText(f"{target.skeleton.name} · {span}")
        animating = self.mode.name == "Animate"
        self.rig_detach_btn.setEnabled(animating and att is not None and att.covers(self._anim_frame))

    def _rig_row_changed(self, row: int) -> None:
        item = self.rig_list.item(row)
        if item is not None:
            self.set_active_rig(item.data(Qt.UserRole))

    def _rig_item_changed(self, item: QListWidgetItem) -> None:
        self.set_rig_visible(item.data(Qt.UserRole), item.checkState() == Qt.Checked)

    def set_rig_visible(self, rig_id: str, visible: bool) -> None:
        """Show/hide a rig (Rig.active) — its data is never touched.

        Hiding a rig that another visible rig follows is refused rather than
        auto-releasing the follower: hiding is meant to be free of side
        effects and fully reversible, and releasing would quietly edit a
        *different* rig's attachment that re-showing could not restore. The
        rig being edited can be hidden; editing moves to another visible rig
        first, so the canvas never edits something it isn't drawing.
        """
        rig = self.project.rigs.get(rig_id)
        if rig is None or rig.active == visible:
            return
        if not visible:
            followers = self.project.followers_of(rig_id)
            if followers:
                names = ", ".join(f"'{f.skeleton.name}'" for f in followers)
                self.statusBar().showMessage(
                    f"Can't hide '{rig.skeleton.name}': {names} is attached to it — release or hide that first"
                )
                self._refresh_rig_box()
                return
            others = [r for r in self.project.rigs.values() if r.active and r.id != rig_id]
            if not others:
                self.statusBar().showMessage("At least one rig has to stay visible")
                self._refresh_rig_box()
                return
        self.push_undo()
        rig.active = visible
        if not visible and rig_id == self.project.active_rig_id:
            self.set_active_rig(others[0].id)
        else:
            self._refresh_all()
            if self.mode.name == "Animate":
                self._apply_anim_frame(self._anim_frame)
        self.statusBar().showMessage(f"{'Showing' if visible else 'Hid'} '{rig.skeleton.name}'")

    def delete_rig(self) -> None:
        """Permanently remove the rig selected in the rig panel, after a
        confirmation. Any rig following it is released (Project.remove_rig).
        Edit mode only, like New Rig. Undoable like any structural edit."""
        if not self.mode.allows_structure_changes:
            self.statusBar().showMessage("Rigs can only be deleted in Edit mode")
            return
        rig = self.project.active_rig
        if len(self.project.rigs) == 1:
            self.statusBar().showMessage("A project always keeps at least one rig")
            return
        followers = [r for r in self.project.rigs.values()
                     if r.attached_to and r.attached_to.target_rig_id == rig.id]
        detail = f"This removes its {len(rig.skeleton.bones)} bone(s) and {len(rig.animation.poses)} keyframe(s)."
        if followers:
            detail += f" {len(followers)} rig(s) attached to it will be released."
        reply = QMessageBox.question(
            self, "Delete rig?", f"Delete rig '{rig.skeleton.name}'? {detail}\n\nYou can undo this.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self.push_undo()
        name = rig.skeleton.name
        self.project.remove_rig(rig.id)
        self.selection.clear()
        self.fuse_partner = None
        self.canvas.reset_interaction()
        self._refresh_all()
        self.statusBar().showMessage(f"Deleted rig '{name}'")

    def set_active_rig(self, rig_id: str) -> None:
        """Make another rig the one being edited. The playhead is shared
        across rigs, so it stays put; the timeline switches to showing this
        rig's own keys, frame count and fps."""
        if rig_id == self.project.active_rig_id or rig_id not in self.project.rigs:
            return
        if not self.project.rigs[rig_id].active:
            self.statusBar().showMessage("That rig is hidden — tick its checkbox to show it before editing it")
            self._refresh_rig_box()
            return
        self.project.active_rig_id = rig_id
        self.selection.clear()
        self.fuse_partner = None
        self.canvas.reset_interaction()
        self._refresh_all()
        if self.mode.name == "Animate":
            self._refresh_timeline()
        self.statusBar().showMessage(f"Editing rig '{self.project.skeleton.name}'")

    def new_rig(self) -> None:
        if not self.mode.allows_structure_changes:
            self.statusBar().showMessage("Rigs can only be added in Edit mode")
            return
        self.push_undo()
        rig = self.project.add_rig(Rig(skeleton=Skeleton(name=f"Rig {len(self.project.rigs) + 1}")))
        self.set_active_rig(rig.id)
        self.statusBar().showMessage(f"Added '{rig.skeleton.name}' — draw its bones with the Bone tool")

    def import_rig_as_new_rig_dialog(self) -> None:
        """Add every rig in a rig or project file to this project as new,
        independent rigs — animation included. Each load gets fresh ids
        (see serializer.load_rigs), so the same file can be added again and
        again; a repeat copy is nudged aside so it doesn't hide the last one."""
        if not self.mode.allows_structure_changes:
            self.statusBar().showMessage("Rigs can only be added in Edit mode")
            return
        path = get_open_path(self, "Add Rig from File", "rig", RIG_OR_PROJECT_FILTERS, accept_label="Add",
                             start_dir=self._project_dir(), project_dir=self._project_dir())
        if not path:
            return
        try:
            rigs = load_rigs(path)
        except ValueError as exc:
            QMessageBox.warning(self, "Couldn't add rig", str(exc))
            return
        rigs = [r for r in rigs if r.skeleton.bones or r.skeleton.images]
        if not rigs:
            self.statusBar().showMessage("That file has no bones to add")
            return
        self.push_undo()
        for rig in rigs:
            self._add_rig_copy(rig, rig.skeleton.name or path.stem)
        self.set_active_rig(rigs[-1].id)
        names = ", ".join(f"'{r.skeleton.name}'" for r in rigs)
        self.statusBar().showMessage(f"Added {names} from {path.name}")

    def duplicate_rig(self) -> None:
        if not self.mode.allows_structure_changes:
            self.statusBar().showMessage("Rigs can only be duplicated in Edit mode")
            return
        source = self.project.active_rig
        self.push_undo()
        rig = self._add_rig_copy(clone_rig(source), source.skeleton.name)
        self.set_active_rig(rig.id)
        self.statusBar().showMessage(f"Duplicated '{source.skeleton.name}' as '{rig.skeleton.name}'")

    def _add_rig_copy(self, rig: Rig, base_name: str) -> Rig:
        """Add `rig` under a unique name ("Arm", "Arm 2", …). Each earlier
        copy of the same name shifts it a further step down-right, so
        stacked copies stay individually visible and clickable."""
        base = base_name.rstrip()
        stem = base.rsplit(" ", 1)[0] if base.rsplit(" ", 1)[-1].isdigit() else base
        names = {r.skeleton.name for r in self.project.rigs.values()}
        copies = sum(1 for n in names if n == stem or (n.startswith(stem + " ") and n[len(stem) + 1:].isdigit()))
        if copies:
            rig.translate(40.0 * copies, 40.0 * copies)
        name, n = stem, 1
        while name in names:
            n += 1
            name = f"{stem} {n}"
        rig.skeleton.name = name
        return self.project.add_rig(rig)

    def can_fuse_with(self, pivot_id: str) -> bool:
        """True if Ctrl-clicking `pivot_id` should mark it as the Fuse
        partner: Edit mode, exactly one pivot already selected on the active
        rig (the host side), and `pivot_id` on some other rig."""
        if not self.mode.allows_structure_changes or self.selection.bone_ids:
            return False
        if len(self.selection.pivot_ids) != 1 or self.selection.pivot_id not in self.project.skeleton.pivots:
            return False
        other = self.project.rig_for_pivot(pivot_id)
        return other is not None and other.id != self.project.active_rig_id

    def set_fuse_partner(self, pivot_id: str) -> None:
        self.fuse_partner = pivot_id
        other = self.project.rig_for_pivot(pivot_id)
        self._sync_selection_ui()
        self.canvas._style_selection()
        self.canvas.update()
        self.statusBar().showMessage(
            f"Fuse pair: this rig + '{other.skeleton.name}' — Fuse Rigs to merge them permanently"
        )

    def fuse_rigs(self) -> None:
        if not self.mode.allows_structure_changes or self.fuse_partner is None:
            return
        host = self.project.active_rig
        host_pivot = self.selection.pivot_id
        other = self.project.rig_for_pivot(self.fuse_partner)
        if other is None or other is host or host_pivot not in host.skeleton.pivots:
            return
        if other.animation.poses:
            reply = QMessageBox.question(
                self,
                "Fuse rigs?",
                f"'{other.skeleton.name}' has {len(other.animation.poses)} keyframe(s). Fusing it into "
                f"'{host.skeleton.name}' drops them — only its rest pose is kept. Continue?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
        self.push_undo()
        name = other.skeleton.name
        if not self.project.fuse(host.id, host_pivot, other.id, self.fuse_partner):
            self._undo_stack.pop()
            self._update_undo_action()
            self.statusBar().showMessage("Couldn't fuse those rigs there")
            return
        self.fuse_partner = None
        self._refresh_all()
        self.select_pivot(host_pivot)
        self.statusBar().showMessage(f"Fused '{name}' into '{host.skeleton.name}'")

    def _snap_target(self, pivot_id: str) -> tuple[Rig, str] | None:
        """Closest pivot on another rig within snap distance of the active
        rig's `pivot_id`. Rigs that follow something aren't offered as
        targets — chains are deliberately unsupported (see Attachment)."""
        own = self.project.skeleton.pivots.get(pivot_id)
        if own is None:
            return None
        best, best_d = None, self.canvas._threshold(14)
        for rig in self.project.rigs.values():
            if rig.id == self.project.active_rig_id or rig.attached_to is not None or not rig.active:
                continue
            for pid, p in rig.skeleton.pivots.items():
                if p.on_bone in rig.skeleton.bones:
                    continue
                d = ((p.x - own.x) ** 2 + (p.y - own.y) ** 2) ** 0.5
                if d < best_d:
                    best, best_d = (rig, pid), d
        return best

    def finish_rigid_drag(self, pivot_id: str) -> None:
        """End of a Shift-drag in Animate: snap + attach if the grabbed pivot
        was dropped on another rig's pivot; otherwise, if this rig was
        following something on this frame, dragging it away releases it
        from here on. Either way the new position is Set on this frame, like
        any other pose edit."""
        rig = self.project.active_rig
        frame = self._anim_frame
        followed = any(r.attached_to and r.attached_to.target_rig_id == rig.id
                       for r in self.project.rigs.values())
        target = None if followed else self._snap_target(pivot_id)
        if target is not None:
            target_rig, target_pid = target
            own, tp = rig.skeleton.pivots[pivot_id], target_rig.skeleton.pivots[target_pid]
            dx, dy = tp.x - own.x, tp.y - own.y
            for p in rig.skeleton.pivots.values():
                p.set_position(p.x + dx, p.y + dy)
            rig.attached_to = Attachment(target_rig.id, target_pid, pivot_id, frame)
            msg = f"Attached to '{target_rig.skeleton.name}' from frame {frame}"
        elif rig.attached_to is not None and rig.attached_to.covers(frame):
            rig.release(frame)
            msg = f"Released from frame {frame}"
        elif followed:
            msg = "Moved rig — it can't attach to anything while another rig follows it"
        else:
            msg = "Moved rig"
        self.on_pose_edited()
        self._apply_anim_frame(frame)
        self.statusBar().showMessage(msg)

    def detach_rig(self) -> None:
        """Release the active rig from the current frame on. Its on-screen
        (attached) position is Set on this frame first, so it stays exactly
        where it is here instead of jumping back to its own stored pose."""
        if self.mode.name != "Animate" or self._posing_locked:
            return
        rig = self.project.active_rig
        frame = self._anim_frame
        if rig.attached_to is None or not rig.attached_to.covers(frame):
            self.statusBar().showMessage("This rig isn't following anything on this frame")
            return
        self.push_undo()
        rig.animation.set_pose(frame, capture_pose(rig.skeleton))
        rig.release(frame)
        self._apply_anim_frame(frame)
        self._refresh_timeline()
        self.statusBar().showMessage(f"Detached from frame {frame}")

    # -- Animate mode -------------------------------------------------------

    def _enter_animate(self) -> None:
        for rig in self.project.rigs.values():
            rig.animation.ensure_rest(rig.skeleton)
            if not rig.animation.poses:
                # Seed frame 0 with the current rest pose so the timeline has an anchor.
                rig.animation.set_pose(0, capture_pose(rig.skeleton))
        self._anim_frame = 0
        self._apply_anim_frame(0)
        self._refresh_timeline()

    def _t(self, frame: int) -> str:
        return format_time(frame, self.project.animation.fps)

    def _refresh_timeline(self) -> None:
        anim = self.project.animation
        pending: set[int] = set()
        if self._solve_pending_start is not None:
            pending.add(self._solve_pending_start)
        self.timeline.set_state(
            anim.frame_count,
            self._anim_frame,
            self.project.set_frames(),
            pending=pending,
            ease_markers=dict(self._active_easing_curve().markers),
            ease_mode=self._ease_mode,
            scoped_available=self._posing_locked,
            fps=anim.fps,
            blend_gaps=anim.blend_gaps,
        )

    def _on_timeline_frame(self, frame: int) -> None:
        if self.mode.name != "Animate":
            return
        # Auto-mark the frame we are leaving if the user has been posing it.
        self._anim_frame = frame
        self._apply_anim_frame(frame)
        self._refresh_timeline()

    def _onion_skin_toggled(self, enabled: bool) -> None:
        self.canvas.set_onion_skin(enabled, self.timeline.onion_spin.value(), self.timeline.onion_mode_box.currentData())

    def _onion_range_changed(self, value: int) -> None:
        self.canvas.set_onion_skin(self.timeline.onion_btn.isChecked(), value)

    def _onion_mode_changed(self, mode: str) -> None:
        self.canvas.set_onion_skin(self.timeline.onion_btn.isChecked(), mode=mode)

    def _active_easing_curve(self) -> EaseCurve:
        """Whichever curve the timeline is currently showing/editing."""
        return self._solve_scoped_easing if self._ease_mode == "scoped" else self.project.animation.easing

    def _ease_mode_toggled(self, mode: str) -> None:
        if mode == "scoped" and not self._posing_locked:
            return  # button should already be disabled, but don't allow it anyway
        self._ease_mode = mode
        self._refresh_timeline()

    def _ease_markers_changed(self, markers: dict) -> None:
        self._active_easing_curve().markers = {int(f): float(v) for f, v in markers.items()}

    def _apply_anim_frame(self, frame: int) -> None:
        resolve_frame(self.project.rigs.values(), frame)
        self.canvas.rebuild()
        self._sync_selection_ui()
        self._refresh_rig_box()

    def on_pose_edited(self) -> None:
        """Called by the canvas after a drag settles — commit pose as Set on current frame."""
        if self.mode.name != "Animate" or self._posing_locked:
            return
        self._set_all_rigs(self._anim_frame)
        self._refresh_timeline()
        self.statusBar().showMessage(f"Set frame {self._anim_frame}")

    def _set_all_rigs(self, frame: int) -> None:
        """Set `frame` on the one shared timeline: every visible rig's
        on-screen arrangement is committed there, not just the rig being
        posed — a Set frame is a keyframe for the whole scene."""
        for rig in self.project.timeline_rigs():
            rig.animation.set_pose(frame, capture_pose(rig.skeleton))

    def _mark_pose(self) -> None:
        if self.mode.name != "Animate" or self._posing_locked:
            return
        self.push_undo()
        self._set_all_rigs(self._anim_frame)
        self._refresh_timeline()
        self.statusBar().showMessage(f"Set frame {self._anim_frame}")

    def _clear_pose(self) -> None:
        if self.mode.name != "Animate" or self._posing_locked:
            return
        if not self.project.is_set(self._anim_frame):
            return
        self.push_undo()
        for rig in self.project.rigs.values():
            rig.animation.clear_pose(self._anim_frame)
        self._apply_anim_frame(self._anim_frame)
        self._refresh_timeline()
        self.statusBar().showMessage(f"Cleared set on frame {self._anim_frame}")

    def _clear_frame_range(self, lo: int, hi: int) -> None:
        """The timeline widget already confirmed this via its own dialog —
        this just does the model mutation, since only the editor holds
        `self.project.animation`."""
        if self.mode.name != "Animate" or self._posing_locked:
            return
        self.push_undo()
        for rig in self.project.rigs.values():
            rig.animation.clear_range(lo, hi)
        self._apply_anim_frame(self._anim_frame)
        self._refresh_timeline()
        self.timeline.clear_range_selection()
        self.statusBar().showMessage(f"Cleared frames {lo}-{hi}")

    def _remove_frame_range(self, lo: int, hi: int) -> None:
        if self.mode.name != "Animate" or self._posing_locked:
            return
        self.push_undo()
        for rig in self.project.rigs.values():
            rig.animation.remove_range(lo, hi)
        n = hi - lo + 1
        if self._anim_frame > hi:
            self._anim_frame -= n
        elif self._anim_frame >= lo:
            self._anim_frame = lo
        self._anim_frame = max(0, min(self._anim_frame, self.project.animation.frame_count - 1))
        self._apply_anim_frame(self._anim_frame)
        self._refresh_timeline()
        self.timeline.clear_range_selection()
        self.statusBar().showMessage(f"Removed frames {lo}-{hi} and shifted the rest left")

    def copy_frames(self) -> None:
        """Copy the timeline's selected range (Shift-click a second frame to
        make one), or just the current frame. Unset frames are copied as
        gaps, so a paste reproduces the exact same spacing."""
        if self.mode.name != "Animate":
            self.statusBar().showMessage("Switch to Animate mode to copy frames")
            return
        lo, hi = self.timeline.bar.selected_range() or (self._anim_frame, self._anim_frame)
        # Every visible rig's frames, keyed by rig id — one timeline, so a
        # copy takes the whole scene over that range.
        self._frame_clipboard = {
            rig.id: [dict(rig.animation.poses[f]) if f in rig.animation.poses else None for f in range(lo, hi + 1)]
            for rig in self.project.timeline_rigs()
        }
        self._frame_clipboard_len = hi - lo + 1
        set_count = sum(1 for f in range(lo, hi + 1) if self.project.is_set(f))
        what = f"frame {lo}" if lo == hi else f"frames {lo}–{hi}"
        self.statusBar().showMessage(f"Copied {what} ({set_count} set) · Ctrl+V pastes at the playhead")

    def paste_frames(self) -> None:
        """Paste the copied frames starting at the playhead, overwriting
        what's there and growing the timeline if they run past its end."""
        if self.mode.name != "Animate" or self._posing_locked:
            self.statusBar().showMessage("Switch to Animate mode to paste frames")
            return
        clip = getattr(self, "_frame_clipboard", None)
        targets = [r for r in self.project.rigs.values() if clip and r.id in clip]
        if not targets:
            self.statusBar().showMessage("Nothing to paste — select frames on the timeline and press Ctrl+C")
            return
        length = self._frame_clipboard_len
        start = self._anim_frame
        self.push_undo()
        if start + length > self.project.animation.frame_count:
            self.project.set_frame_count(start + length)
        for rig in targets:
            pivots = rig.skeleton.pivots
            for i, pose in enumerate(clip[rig.id]):
                if pose is None:
                    rig.animation.clear_pose(start + i)
                else:
                    rig.animation.set_pose(start + i, {pid: xy for pid, xy in pose.items() if pid in pivots})
        self._apply_anim_frame(self._anim_frame)
        self._refresh_timeline()
        end = start + length - 1
        self.statusBar().showMessage(f"Pasted {length} frame(s) at {start}" + (f"–{end}" if end > start else ""))

    def _set_blend_gaps(self, enabled: bool) -> None:
        self.project.set_blend_gaps(enabled)
        if self.mode.name == "Animate":
            self._apply_anim_frame(self._anim_frame)
        self.statusBar().showMessage("Empty frames now blend between Set frames" if enabled
                                     else "Empty frames now hold the previous Set frame")

    def _set_fps(self, fps: int) -> None:
        self.project.set_fps(float(fps))
        if self._play_timer is not None and self._play_timer.isActive():
            self._play_timer.start(max(16, int(1000 / fps)))
        self.statusBar().showMessage(f"Playback and export at {fps} fps")

    def _set_frame_count(self, count: int) -> None:
        anim = self.project.animation
        count = max(2, count)
        losing = sorted({f for r in self.project.rigs.values() for f in r.animation.poses if f >= count})
        if losing:
            reply = QMessageBox.question(
                self,
                "Shrink timeline?",
                f"Reducing the timeline to {count} frames will permanently "
                f"delete {len(losing)} set frame(s), from frame {losing[0]} "
                f"to {losing[-1]}. Continue?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                # Revert the spinbox/bar display back to the unchanged state.
                self._refresh_timeline()
                return
        self.project.set_frame_count(count)
        if self._anim_frame >= anim.frame_count:
            self._anim_frame = anim.frame_count - 1
            self._apply_anim_frame(self._anim_frame)
        self._refresh_timeline()

    # -- Solve: explicit start/end marking (right-click on the timeline) ----
    #
    # There is no "nearest posed frame" guessing here on purpose — a prior
    # version tried to infer the segment from playhead proximity, but once
    # any range has been solved every frame in it has data, so "nearest"
    # stops meaning "the frame you actually meant." Requiring an explicit
    # right-click on both ends removes the guess entirely, including for
    # the fix-a-middle-frame case, which is just this gesture done twice.

    def _solve_shortcut(self) -> None:
        """Keyboard equivalent of right-clicking the current playhead frame:
        marks it Solve start, or Solve end / cancel if a start is already
        pending — same rules as _on_timeline_right_click, just aimed at
        wherever the playhead already is instead of requiring a click."""
        if self.mode.name != "Animate":
            return
        frame = self._anim_frame
        is_set = self.project.is_set
        if self._solve_pending_start is None:
            if is_set(frame):
                self._mark_solve_start(frame)
            else:
                self.statusBar().showMessage(f"{self._t(frame)} must be set before it can start a Solve.")
            return
        start = self._solve_pending_start
        if frame == start:
            self._cancel_posing()
            return
        if is_set(frame):
            self._mark_solve_end(frame)
        else:
            self.statusBar().showMessage(f"{self._t(frame)} must be set before it can end a Solve.")

    def _on_timeline_right_click(self, frame: int, global_pos) -> None:
        if self.mode.name != "Animate":
            return
        is_set = self.project.is_set
        menu = QMenu(self)
        if self._solve_pending_start is None:
            if is_set(frame):
                act = menu.addAction(f"Mark {self._t(frame)} as Solve start (posed)")
                act.triggered.connect(lambda: self._mark_solve_start(frame))
            else:
                act = menu.addAction("Frame must be set before it can start a Solve")
                act.setEnabled(False)
        else:
            start = self._solve_pending_start
            if frame == start:
                act = menu.addAction(f"Cancel Solve start ({self._t(start)})")
                act.triggered.connect(self._cancel_posing)
            elif is_set(frame):
                act = menu.addAction(f"Solve to {self._t(frame)} (end, {self._t(abs(frame - start))})")
                act.triggered.connect(lambda: self._mark_solve_end(frame))
            else:
                act = menu.addAction("Frame must be set before it can end a Solve")
                act.setEnabled(False)
            menu.addSeparator()
            cancel_act = menu.addAction("Cancel posing")
            cancel_act.triggered.connect(self._cancel_posing)
        menu.exec(global_pos)

    def _mark_solve_start(self, frame: int) -> None:
        # Frame becomes transiently "Posed" until Solve completes or is canceled.
        self._solve_pending_start = frame
        # Fresh scratch curve for this pending Solve — any markers left over
        # from a previous one are scoped to that call, not this one.
        self._solve_scoped_easing = EaseCurve()
        self._ease_mode = "global"
        self._set_posing_locked(
            True,
            f"Posed: {self._t(frame)} (Solve start) — right-click another Set frame to end, or Cancel Solve.",
        )
        self._refresh_timeline()
        self.statusBar().showMessage(f"Solve start: {self._t(frame)} is posed (pending).")


    def _mark_solve_end(self, frame: int) -> None:
        start = self._solve_pending_start
        if start is None:
            return
        a, b = (start, frame) if start <= frame else (frame, start)
        anim = self.project.animation
        self._solve_pending_start = None
        self._set_posing_locked(False)
        if a == b or not self.project.is_set(a) or not self.project.is_set(b):
            self.statusBar().showMessage("Solve needs two distinct set frames.")
            return
        self.push_undo()
        # A scoped curve (markers set while this Solve was pending) wins over
        # the persistent global one for this call; either needs at least two
        # markers to actually reshape anything — solve_segment/EaseCurve
        # already fall back to plain linear otherwise, but resolving it here
        # keeps that fallback visible rather than silently passing an
        # effectively-empty curve.
        scoped, global_curve = self._solve_scoped_easing, anim.easing
        if len(scoped.markers) >= 2:
            easing = scoped
        elif len(global_curve.markers) >= 2:
            easing = global_curve
        else:
            easing = None
        # Every visible rig is solved over the same span. A rig with no key
        # exactly on an end uses what it shows there (its held pose).
        for rig in self.project.timeline_rigs():
            ra = rig.animation
            pose_a, pose_b = ra.get_pose(a) or ra.pose_for_display(a), ra.get_pose(b) or ra.pose_for_display(b)
            if not pose_a or not pose_b:
                continue
            filled = solve_segment(rig.skeleton, pose_a, pose_b, a, b, easing=easing)
            for f, pose in filled.items():
                # The two ends are the user's own keys; only what Solve
                # generated between them counts as solved.
                ra.set_pose(f, pose, solved=a < f < b)
        self._anim_frame = b
        self._apply_anim_frame(b)
        self._refresh_timeline()
        self.statusBar().showMessage(f"Solved {self._t(a)} → {self._t(b)} ({self._t(b - a)})")

    def _cancel_posing(self) -> None:
        if self._solve_pending_start is None:
            return
        self._solve_pending_start = None
        self._set_posing_locked(False)
        self.statusBar().showMessage("Solve canceled — frames left unchanged.")

    def _set_posing_locked(self, locked: bool, pending_text: str = "") -> None:
        """Lock everything that could modify the rig/canvas or leave Animate
        context while a Solve start/end pair is pending. Pan, zoom, and
        timeline scrubbing stay available — they can't touch frame data."""
        self._posing_locked = locked
        if not locked:
            # "This Solve" stops being meaningful once nothing is pending —
            # drop back to showing the persistent global curve.
            self._ease_mode = "global"
        self.canvas.posing_locked = locked
        for action in self._lockable_actions:
            action.setEnabled(not locked)
        if not locked:
            # undo_action's enabled state depends on stack contents, not just
            # the lock — restore that instead of leaving it force-enabled.
            self._update_undo_action()
        self.tree.setEnabled(not locked)
        self.inspector.setEnabled(not locked)
        self.rig_box.setEnabled(not locked)
        self.timeline.set_locked(locked, pending_text)

    def _play_toggled(self, on: bool) -> None:
        from PySide6.QtCore import QTimer
        if on:
            if self._play_timer is None:
                self._play_timer = QTimer(self)
                self._play_timer.timeout.connect(self._play_tick)
            ms = max(16, int(1000 / max(1.0, self.project.animation.fps)))
            self._play_timer.start(ms)
        else:
            self._stop_playback()

    def _play_tick(self) -> None:
        anim = self.project.animation
        nxt = self._anim_frame + 1
        if nxt >= anim.frame_count:
            nxt = 0
        self._anim_frame = nxt
        self._apply_anim_frame(nxt)
        self._refresh_timeline()

    def _stop_playback(self) -> None:
        if self._play_timer is not None:
            self._play_timer.stop()
        if hasattr(self, "timeline"):
            self.timeline.play_btn.blockSignals(True)
            self.timeline.play_btn.setChecked(False)
            self.timeline.play_btn.setText("Play")
            self.timeline.play_btn.blockSignals(False)

    def export_webp_dialog(self) -> None:
        selected = get_save_path(
            self, "Transparent Export (WebP)", "export", WEBP_FILTERS,
            self._default_filename(self.project.name, "animation", ".webp"),
            accept_label="Export", start_dir=self._project_dir(), project_dir=self._project_dir(),
        )
        if not selected:
            return
        from ..viewport.export import export_transparent_webp
        export_frame, export_backdrop = self._export_frame_and_backdrop()
        progress = self._make_export_progress("Exporting WebP…", self.project.animation.frame_count)
        try:
            n = export_transparent_webp(
                list(self.project.rigs.values()), self.project.animation, Path(selected),
                progress_callback=self._export_progress_callback(progress),
                frame=export_frame, backdrop=export_backdrop,
            )
            progress.close()
            if n:
                self.statusBar().showMessage(f"Exported {n} frame(s) → {Path(selected).name}")
            else:
                self.statusBar().showMessage("Export canceled.")
        except Exception as exc:
            progress.close()
            QMessageBox.warning(self, "Export failed", str(exc))

    def export_mp4_dialog(self) -> None:
        selected = get_save_path(
            self, "Video Export (MP4)", "export", MP4_FILTERS,
            self._default_filename(self.project.name, "animation", ".mp4"),
            accept_label="Export", start_dir=self._project_dir(), project_dir=self._project_dir(),
        )
        if not selected:
            return
        choice = QMessageBox.question(
            self,
            "Video background",
            "Use green screen background?\n\nYes = green, No = black",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
        )
        if choice == QMessageBox.Cancel:
            return
        bg = "green" if choice == QMessageBox.Yes else "black"
        from ..viewport.export import export_video_mp4
        export_frame, export_backdrop = self._export_frame_and_backdrop()
        progress = self._make_export_progress("Exporting MP4…", self.project.animation.frame_count)
        try:
            n = export_video_mp4(
                list(self.project.rigs.values()),
                self.project.animation,
                Path(selected),
                background=bg,
                progress_callback=self._export_progress_callback(progress),
                frame=export_frame, backdrop=export_backdrop,
            )
            progress.close()
            if n:
                self.statusBar().showMessage(f"Exported {n} frame(s) → {Path(selected).name}")
            else:
                self.statusBar().showMessage("Export canceled.")
        except Exception as exc:
            progress.close()
            QMessageBox.warning(self, "Export failed", str(exc))

    def _make_export_progress(self, label: str, total: int) -> "QProgressDialog":
        """A window-modal progress dialog for exports.

        Window-modal (QProgressDialog's default) blocks further interaction
        with this window without a separate lock mechanism, since export
        mutates the same skeleton the canvas would otherwise be showing.
        Rendering + encoding still runs on the main thread (it mutates
        skeleton state that isn't safe to touch from a worker thread without
        a lot more plumbing) — but processing events every frame, via
        _export_progress_callback below, keeps the window painting and
        responsive instead of appearing to freeze for the export's duration.
        """
        dlg = QProgressDialog(label, "Cancel", 0, max(1, total), self)
        dlg.setMinimumDuration(0)
        dlg.setValue(0)
        dlg.show()
        return dlg

    def _export_progress_callback(self, dlg: "QProgressDialog"):
        def _cb(done: int, total: int) -> bool:
            dlg.setMaximum(total)
            dlg.setValue(done)
            QApplication.processEvents()
            return not dlg.wasCanceled()
        return _cb

