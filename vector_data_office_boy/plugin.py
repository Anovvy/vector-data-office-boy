"""Main QGIS plugin controller for Vector Data Office Boy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qgis.core import QgsApplication
from qgis.PyQt.QtGui import QIcon

try:
    from qgis.PyQt.QtWidgets import QAction, QMenu, QToolButton
except ImportError:  # pragma: no cover - PyQt6 moves QAction to QtGui
    from qgis.PyQt.QtGui import QAction  # type: ignore[no-redef]
    from qgis.PyQt.QtWidgets import QMenu, QToolButton

from vector_data_office_boy.processing_provider import VectorDataOfficeBoyProvider
from vector_data_office_boy.ui import (
    LineTopologyDialog,
    OfficeBoyDialog,
    PointTopologyDialog,
)
from vector_data_office_boy.ui.common import restore_and_focus_dialog


class VectorDataOfficeBoyPlugin:
    """Integrates Vector Data Office Boy into QGIS Plugins menu, toolbar, and Processing."""

    MENU_NAME = "Vector Data Office Boy"

    def __init__(self, iface: Any) -> None:
        """Store QGIS interface handle and initialize plugin state."""
        self.iface = iface
        self.plugin_dir = Path(__file__).resolve().parent
        self.menu: QMenu | None = None
        self.action_point: QAction | None = None
        self.action_line: QAction | None = None
        self.action_polygon: QAction | None = None
        self.actions: list[QAction] = []
        self.tool_button: QToolButton | None = None
        self.toolbar_action: QAction | None = None
        self.point_dialog: PointTopologyDialog | None = None
        self.line_dialog: LineTopologyDialog | None = None
        self.dialog: OfficeBoyDialog | None = None
        self.provider: VectorDataOfficeBoyProvider | None = None
        self._main_window: Any = None
        self._main_window_connected = False

    def _build_icon(self, filename: str = "icon.png") -> QIcon:
        """Load a plugin icon from resources/ if present."""
        icon_path = self.plugin_dir / "resources" / filename
        if icon_path.is_file():
            return QIcon(str(icon_path))
        return QIcon()

    def initProcessing(self) -> None:
        """Register the Vector Data Office Boy Processing provider."""
        registry = QgsApplication.processingRegistry()
        if registry is None:
            return
        if self.provider is None:
            self.provider = VectorDataOfficeBoyProvider()
        if registry.providerById(self.provider.id()) is None:
            registry.addProvider(self.provider)

    def _plugin_menu_parent(self) -> QMenu | None:
        """Return iface.pluginMenu() safely even when iface is None or a minimal mock."""
        if self.iface is None or not hasattr(self.iface, "pluginMenu"):
            return None
        return self.iface.pluginMenu()

    def initGui(self) -> None:
        """Register submenu under Plugins, dropdown toolbar button, and Processing provider."""
        plugin_menu = self._plugin_menu_parent()
        main_window = (
            self.iface.mainWindow()
            if (self.iface is not None and hasattr(self.iface, "mainWindow"))
            else None
        )
        menu_parent = plugin_menu if plugin_menu is not None else main_window

        self.menu = QMenu(self.MENU_NAME, menu_parent)
        self.menu.setObjectName("menuVectorDataOfficeBoy")
        self.menu.setIcon(self._build_icon("icon.png"))

        self.action_point = QAction(
            self._build_icon("icon_point.png"),
            "Point Topology",
            self.menu,
        )
        self.action_point.setObjectName("actionVdobPointTopology")
        self.action_point.setStatusTip(
            "Open Point Topology auditing and cleaning tool"
        )
        self.action_point.triggered.connect(self.run_point)

        self.action_line = QAction(
            self._build_icon("icon_line.png"),
            "Line Topology",
            self.menu,
        )
        self.action_line.setObjectName("actionVdobLineTopology")
        self.action_line.setStatusTip(
            "Open Line Topology auditing and cleaning tool"
        )
        self.action_line.triggered.connect(self.run_line)

        self.action_polygon = QAction(
            self._build_icon("icon_polygon.png"),
            "Polygon Topology",
            self.menu,
        )
        self.action_polygon.setObjectName("actionVdobPolygonTopology")
        self.action_polygon.setStatusTip(
            "Open Polygon Topology auditing and cleaning tool"
        )
        self.action_polygon.triggered.connect(self.run_polygon)

        self.actions = [self.action_point, self.action_line, self.action_polygon]
        for action in self.actions:
            self.menu.addAction(action)

        if plugin_menu is not None:
            plugin_menu.addMenu(self.menu)

        self.tool_button = QToolButton()
        self.tool_button.setObjectName("toolButtonVectorDataOfficeBoy")
        self.tool_button.setIcon(self._build_icon("icon.png"))
        self.tool_button.setToolTip("Vector Data Office Boy")
        self.tool_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tool_button.setMenu(self.menu)

        if self.iface is not None and hasattr(self.iface, "addToolBarWidget"):
            self.toolbar_action = self.iface.addToolBarWidget(self.tool_button)

        if (
            main_window is not None
            and hasattr(main_window, "destroyed")
            and hasattr(main_window.destroyed, "connect")
            and not self._main_window_connected
        ):
            main_window.destroyed.connect(self._close_all_dialogs)
            self._main_window = main_window
            self._main_window_connected = True

        self.initProcessing()

    def _close_dialog(self, attr_name: str) -> None:
        """Cleanly disconnect, close, and dispose a managed non-modal dialog."""
        dlg = getattr(self, attr_name, None)
        if dlg is not None:
            dlg.cleanup()
            dlg.close()
            dlg.deleteLater()
            setattr(self, attr_name, None)

    def _close_all_dialogs(self) -> None:
        """Close and dispose all managed top-level topology dialogs."""
        for attr_name in ("point_dialog", "line_dialog", "dialog"):
            self._close_dialog(attr_name)

    def unload(self) -> None:
        """Cleanly remove GUI items, close non-modal dialogs, and unregister Processing."""
        if self._main_window_connected and self._main_window is not None:
            try:
                self._main_window.destroyed.disconnect(self._close_all_dialogs)
            except (TypeError, RuntimeError):
                self._main_window = None
            self._main_window = None
            self._main_window_connected = False

        self._close_all_dialogs()

        if self.toolbar_action is not None:
            if self.iface is not None and hasattr(self.iface, "removeToolBarIcon"):
                self.iface.removeToolBarIcon(self.toolbar_action)
            self.toolbar_action = None

        if self.tool_button is not None:
            self.tool_button.deleteLater()
            self.tool_button = None

        plugin_menu = self._plugin_menu_parent()
        if self.menu is not None:
            if plugin_menu is not None:
                plugin_menu.removeAction(self.menu.menuAction())
            self.menu.deleteLater()
            self.menu = None

        for action in self.actions:
            action.deleteLater()
        self.actions = []
        self.action_point = None
        self.action_line = None
        self.action_polygon = None

        if self.provider is not None:
            registry = QgsApplication.processingRegistry()
            if registry is not None:
                registry.removeProvider(self.provider)
            self.provider = None

    def _show_dialog(
        self,
        attr_name: str,
        dialog_cls: type[Any],
        icon_filename: str = "icon.png",
    ) -> None:
        """Instantiate top-level dialog or restore/focus an existing instance."""
        dlg = getattr(self, attr_name, None)
        if dlg is None:
            dlg = dialog_cls(iface=self.iface, parent=None)
            icon = self._build_icon(icon_filename)
            if not icon.isNull():
                dlg.setWindowIcon(icon)
            setattr(self, attr_name, dlg)
        else:
            dlg.refresh_layers()

        restore_and_focus_dialog(dlg)

    def run_point(self) -> None:
        """Open the non-modal Point Topology dialog."""
        self._show_dialog("point_dialog", PointTopologyDialog, "icon_point.png")

    def run_line(self) -> None:
        """Open the non-modal Line Topology dialog."""
        self._show_dialog("line_dialog", LineTopologyDialog, "icon_line.png")

    def run_polygon(self) -> None:
        """Open the non-modal Polygon Topology dialog."""
        self._show_dialog("dialog", OfficeBoyDialog, "icon_polygon.png")

    def run(self) -> None:
        """Backwards-compatible alias opening the Polygon Topology dialog."""
        self.run_polygon()


__all__ = ["VectorDataOfficeBoyPlugin"]
