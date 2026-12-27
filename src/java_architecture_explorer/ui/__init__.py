"""PySide6 desktop UI shell, views, and embedded Cytoscape.js integration."""

from java_architecture_explorer.ui.explorer_views import ProjectExplorerWidget
from java_architecture_explorer.ui.graph_view import (
    GraphExplorerWidget,
    build_offline_cytoscape_html,
    safe_json_for_script,
    verify_bundled_graph_assets,
)
from java_architecture_explorer.ui.main_window import STATIC_ONLY_LABEL, MainWindow

__all__ = [
    "GraphExplorerWidget",
    "MainWindow",
    "ProjectExplorerWidget",
    "STATIC_ONLY_LABEL",
    "build_offline_cytoscape_html",
    "safe_json_for_script",
    "verify_bundled_graph_assets",
]
