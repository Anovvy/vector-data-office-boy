"""Qt UI package for Vector Data Office Boy."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .line_dialog import LineTopologyDialog
    from .office_boy_dialog import OfficeBoyDialog
    from .point_dialog import PointTopologyDialog

__all__ = ["LineTopologyDialog", "OfficeBoyDialog", "PointTopologyDialog"]


def __getattr__(name: str) -> Any:
    """Lazily expose dialog classes without failing outside QGIS."""
    if name == "OfficeBoyDialog":
        from .office_boy_dialog import OfficeBoyDialog

        return OfficeBoyDialog
    if name == "PointTopologyDialog":
        from .point_dialog import PointTopologyDialog

        return PointTopologyDialog
    if name == "LineTopologyDialog":
        from .line_dialog import LineTopologyDialog

        return LineTopologyDialog
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
