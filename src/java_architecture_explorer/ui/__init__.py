"""PySide6 desktop UI shell, Light Theme, views, and embedded Cytoscape.js integration."""

from java_architecture_explorer.ui.analysis_views import (
    ArtifactsAndCodeWidget,
    CompatibilityAndWebLogicWidget,
    SnapshotsAndReportsWidget,
)
from java_architecture_explorer.ui.explorer_views import ProjectExplorerWidget
from java_architecture_explorer.ui.graph_view import (
    GraphExplorerWidget,
    build_offline_cytoscape_html,
    safe_json_for_script,
    verify_bundled_graph_assets,
)
from java_architecture_explorer.ui.main_window import STATIC_ONLY_LABEL, MainWindow
from java_architecture_explorer.ui.theme import LIGHT_STYLESHEET, apply_light_theme

__all__ = [
    "ArtifactsAndCodeWidget",
    "CompatibilityAndWebLogicWidget",
    "GraphExplorerWidget",
    "LIGHT_STYLESHEET",
    "MainWindow",
    "ProjectExplorerWidget",
    "STATIC_ONLY_LABEL",
    "SnapshotsAndReportsWidget",
    "apply_light_theme",
    "build_offline_cytoscape_html",
    "safe_json_for_script",
    "verify_bundled_graph_assets",
]
