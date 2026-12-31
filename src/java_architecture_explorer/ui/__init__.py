"""Simplified 4-section PySide6 UI, Light Theme, view-models, dialogs, and background workers."""

from java_architecture_explorer.ui.analysis_views import (
    ArtifactsAndCodeWidget,
    CompatibilityAndWebLogicWidget,
    SnapshotsAndReportsWidget,
)
from java_architecture_explorer.ui.dialogs import (
    AdvancedSettingsDialog,
    DuplicateAndArtifactDetailsDialog,
    EvidenceJsonDialog,
)
from java_architecture_explorer.ui.explorer_views import ProjectExplorerWidget
from java_architecture_explorer.ui.graph_view import (
    GraphExplorerWidget,
    build_offline_cytoscape_html,
    safe_json_for_script,
    verify_bundled_graph_assets,
)
from java_architecture_explorer.ui.main_window import STATIC_ONLY_LABEL, MainWindow
from java_architecture_explorer.ui.overview_view import OverviewWidget
from java_architecture_explorer.ui.theme import LIGHT_STYLESHEET, apply_light_theme
from java_architecture_explorer.ui.view_models import (
    DetailCardSection,
    DuplicateLibraryGroup,
    GraphViewModel,
    GroupedDuplicateSummary,
    MigrationStatusRow,
    OverviewSummaryViewModel,
    build_comparison_detail_card,
    build_dependency_detail_card,
    build_grouped_duplicate_summary,
    build_migration_status_rows,
    build_module_detail_card,
    build_overview_summary,
    build_simplified_graph_view,
    build_snapshot_detail_card,
    humanize_label,
    readable_node_label,
    technical_tooltip,
)
from java_architecture_explorer.ui.workers import (
    BackgroundTaskWorker,
    StaticAnalysisBundle,
    StaticAnalysisWorker,
    execute_static_analysis_pipeline,
)

__all__ = [
    "AdvancedSettingsDialog",
    "ArtifactsAndCodeWidget",
    "BackgroundTaskWorker",
    "CompatibilityAndWebLogicWidget",
    "DetailCardSection",
    "DuplicateAndArtifactDetailsDialog",
    "DuplicateLibraryGroup",
    "EvidenceJsonDialog",
    "GraphExplorerWidget",
    "GraphViewModel",
    "GroupedDuplicateSummary",
    "LIGHT_STYLESHEET",
    "MainWindow",
    "MigrationStatusRow",
    "OverviewSummaryViewModel",
    "OverviewWidget",
    "ProjectExplorerWidget",
    "STATIC_ONLY_LABEL",
    "SnapshotsAndReportsWidget",
    "StaticAnalysisBundle",
    "StaticAnalysisWorker",
    "apply_light_theme",
    "build_comparison_detail_card",
    "build_dependency_detail_card",
    "build_grouped_duplicate_summary",
    "build_migration_status_rows",
    "build_module_detail_card",
    "build_offline_cytoscape_html",
    "build_overview_summary",
    "build_simplified_graph_view",
    "build_snapshot_detail_card",
    "execute_static_analysis_pipeline",
    "humanize_label",
    "readable_node_label",
    "safe_json_for_script",
    "technical_tooltip",
    "verify_bundled_graph_assets",
]
