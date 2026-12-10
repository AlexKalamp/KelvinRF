"""Diagnostics tab displaying topology sanity checks, LNA placement alerts, and errors."""

from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.engine.validator import DiagnosticIssue, Severity, ValidationReport
from src.gui.theme import COLORS


_SEVERITY_ORDER: dict[Severity, int] = {
    Severity.ERROR: 0,
    Severity.WARNING: 1,
    Severity.INFO: 2,
}

def _severity_meta(severity: Severity) -> tuple[str, str, str]:
    """Return (label, foreground hex, background hex) for diagnostic severity in active theme."""
    if severity == Severity.ERROR:
        return ("ERROR", COLORS["error"], COLORS["error_bg"])
    if severity == Severity.WARNING:
        return ("WARNING", COLORS["warning"], COLORS["warning_bg"])
    return ("INFO", COLORS["info"], COLORS["info_bg"])


class DiagnosticsPanel(QWidget):
    """Displays sorted topology & parameter diagnostics with canvas navigation."""

    issueClicked = Signal(str)
    issueLocateRequested = Signal(object)  # Emits DiagnosticIssue

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.issue_cards: list[QFrame] = []
        self._last_report: Optional[ValidationReport] = None
        self._build_ui()
        self.update_report(None)

    def refresh_theme(self) -> None:
        """Rebuild diagnostic cards and status pills using active theme colors."""
        self.update_report(self._last_report)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Severity summary header bar
        summary_bar = QFrame()
        summary_bar.setObjectName("elevatedCard")
        bar_layout = QHBoxLayout(summary_bar)
        bar_layout.setContentsMargins(12, 8, 12, 8)
        bar_layout.setSpacing(10)

        title = QLabel("TOPOLOGY & SANITY DIAGNOSTICS")
        title.setObjectName("sectionHeader")
        bar_layout.addWidget(title)
        bar_layout.addSpacing(8)

        self.errors_count_lbl = QLabel("0 Errors")
        self.warnings_count_lbl = QLabel("0 Warnings")
        self.infos_count_lbl = QLabel("0 Info")
        self.overall_status_lbl = QLabel("Waiting for validation")
        self.overall_status_lbl.setStyleSheet(
            f"font-size: 12px; font-weight: 600; color: {COLORS['text_secondary']};"
        )

        bar_layout.addWidget(self.errors_count_lbl)
        bar_layout.addWidget(self.warnings_count_lbl)
        bar_layout.addWidget(self.infos_count_lbl)
        bar_layout.addStretch()
        bar_layout.addWidget(self.overall_status_lbl)
        root.addWidget(summary_bar)

        # Scrollable cards area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._cards_host = QWidget()
        self._cards_layout = QVBoxLayout(self._cards_host)
        self._cards_layout.setContentsMargins(0, 2, 4, 4)
        self._cards_layout.setSpacing(8)
        self._cards_layout.addStretch()
        scroll.setWidget(self._cards_host)
        root.addWidget(scroll, 1)

    def _style_count_pill(self, label: QLabel, count: int, color: str, bg_tint: str) -> None:
        active = count > 0
        fg = color if active else COLORS["text_muted"]
        bg = bg_tint if active else COLORS["bg_card_alt"]
        border = color if active else COLORS["border"]
        label.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            f"border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
        )

    def _clear_cards(self) -> None:
        self.issue_cards.clear()
        while self._cards_layout.count() > 1:
            item = self._cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def update_report(self, report: Optional[ValidationReport]) -> None:
        """Rebuild the diagnostic card stack from a ValidationReport."""
        self._last_report = report
        self._clear_cards()

        if report is None:
            self._style_count_pill(self.errors_count_lbl, 0, COLORS["error"], COLORS["error_bg"])
            self._style_count_pill(self.warnings_count_lbl, 0, COLORS["warning"], COLORS["warning_bg"])
            self._style_count_pill(self.infos_count_lbl, 0, COLORS["info"], COLORS["info_bg"])
            self.errors_count_lbl.setText("0 Errors")
            self.warnings_count_lbl.setText("0 Warnings")
            self.infos_count_lbl.setText("0 Info")
            self.overall_status_lbl.setText("No topology loaded")
            self.overall_status_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-weight: 600;")
            return

        n_err = len(report.errors)
        n_warn = len(report.warnings)
        n_info = len(report.infos)

        self.errors_count_lbl.setText(f"{n_err} Error{'s' if n_err != 1 else ''}")
        self.warnings_count_lbl.setText(f"{n_warn} Warning{'s' if n_warn != 1 else ''}")
        self.infos_count_lbl.setText(f"{n_info} Info")

        self._style_count_pill(self.errors_count_lbl, n_err, COLORS["error"], COLORS["error_bg"])
        self._style_count_pill(self.warnings_count_lbl, n_warn, COLORS["warning"], COLORS["warning_bg"])
        self._style_count_pill(self.infos_count_lbl, n_info, COLORS["info"], COLORS["info_bg"])

        if not report.can_simulate:
            self.overall_status_lbl.setText("Simulation Blocked (Fix Errors)")
            self.overall_status_lbl.setStyleSheet(f"color: {COLORS['error']}; font-weight: 700;")
        elif n_err > 0:
            self.overall_status_lbl.setText(
                f"{n_err} Critical Design Error{'s' if n_err != 1 else ''}"
            )
            self.overall_status_lbl.setStyleSheet(f"color: {COLORS['error']}; font-weight: 700;")
        elif n_warn > 0:
            self.overall_status_lbl.setText(f"Valid with {n_warn} Warning{'s' if n_warn != 1 else ''}")
            self.overall_status_lbl.setStyleSheet(f"color: {COLORS['warning']}; font-weight: 700;")
        else:
            self.overall_status_lbl.setText("All Sanity Checks Passed")
            self.overall_status_lbl.setStyleSheet(f"color: {COLORS['ok']}; font-weight: 700;")

        if not report.issues:
            ok_card = QFrame()
            ok_card.setObjectName("elevatedCard")
            ok_card.setStyleSheet(
                f"QFrame#elevatedCard {{ "
                f"background-color: {COLORS['ok_bg']}; "
                f"border: 1px solid {COLORS['ok']}; "
                f"border-left: 4px solid {COLORS['ok']}; "
                f"border-radius: 7px; }}"
            )
            ok_layout = QVBoxLayout(ok_card)
            ok_layout.setContentsMargins(12, 10, 12, 10)
            ok_layout.setSpacing(4)
            ok_title = QLabel("No Topology or Parameter Issues Detected")
            ok_title.setStyleSheet(
                f"font-size: 13px; font-weight: 700; color: {COLORS['ok']};"
            )
            ok_body = QLabel(
                "The receiver chain has a valid Rx Antenna → Output signal path, valid LO "
                "connections for all Mixers, proper LNA placement, and physical RF parameters."
            )
            ok_body.setWordWrap(True)
            ok_body.setStyleSheet(f"font-size: 12px; color: {COLORS['text_secondary']};")
            ok_layout.addWidget(ok_title)
            ok_layout.addWidget(ok_body)
            self._cards_layout.insertWidget(0, ok_card)
            self.issue_cards.append(ok_card)
            return

        sorted_issues = sorted(
            report.issues,
            key=lambda iss: _SEVERITY_ORDER.get(iss.severity, 99),
        )
        for idx, issue in enumerate(sorted_issues):
            card = self._create_issue_card(issue)
            self._cards_layout.insertWidget(idx, card)
            self.issue_cards.append(card)

    def _emit_locate(self, issue: DiagnosticIssue) -> None:
        self.issueLocateRequested.emit(issue)
        if issue.block_ids:
            self.issueClicked.emit(issue.block_ids[0])

    def _create_issue_card(self, issue: DiagnosticIssue) -> QFrame:
        sev_label, sev_color, sev_bg = _severity_meta(issue.severity)

        card = QFrame()
        card.setObjectName("elevatedCard")
        card.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: {sev_bg}; "
            f"border: 1px solid {COLORS['border']}; "
            f"border-left: 4px solid {sev_color}; "
            f"border-radius: 7px; }}"
        )

        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(6)

        # Header row: Severity badge + Code + Title + optional Blocked tag
        head_row = QHBoxLayout()
        head_row.setSpacing(8)

        sev_pill = QLabel(sev_label)
        sev_pill.setStyleSheet(
            f"background-color: {COLORS['bg_card']}; color: {sev_color}; "
            f"border: 1px solid {sev_color}; border-radius: 4px; "
            f"padding: 1px 7px; font-size: 10px; font-weight: 700;"
        )
        code_lbl = QLabel(f"[{issue.code}]")
        code_lbl.setObjectName("monoTelemetry")
        code_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")

        title_lbl = QLabel(issue.title)
        title_lbl.setStyleSheet(
            f"font-size: 13px; font-weight: 700; color: {COLORS['text_primary']};"
        )

        head_row.addWidget(sev_pill)
        head_row.addWidget(code_lbl)
        head_row.addWidget(title_lbl, 1)

        if issue.blocks_simulation:
            blocked_lbl = QLabel("BLOCKS SIMULATION")
            blocked_lbl.setStyleSheet(
                f"color: {COLORS['error']}; font-size: 10px; font-weight: 700; "
                f"border: 1px solid {COLORS['error']}; border-radius: 4px; padding: 1px 6px;"
            )
            head_row.addWidget(blocked_lbl)

        layout.addLayout(head_row)

        if issue.location:
            loc_lbl = QLabel(f"Location: {issue.location}")
            loc_lbl.setWordWrap(True)
            loc_lbl.setObjectName("monoTelemetry")
            loc_lbl.setStyleSheet(
                f"font-size: 11px; color: {COLORS['text_secondary']};"
            )
            layout.addWidget(loc_lbl)

        msg_lbl = QLabel(issue.message)
        msg_lbl.setWordWrap(True)
        msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        msg_lbl.setStyleSheet(f"font-size: 12px; color: {COLORS['text_primary']};")
        layout.addWidget(msg_lbl)

        if issue.suggestion:
            sugg_box = QFrame()
            sugg_box.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['info_bg']}; "
                f"border: 1px solid {COLORS['border']}; "
                f"border-left: 3px solid {COLORS['accent']}; "
                f"border-radius: 5px; }}"
            )
            sugg_layout = QVBoxLayout(sugg_box)
            sugg_layout.setContentsMargins(9, 6, 9, 6)
            sugg_lbl = QLabel(
                f"<span style='color:{COLORS['accent']}; font-weight:700;'>Suggested fix:</span> "
                f"{html.escape(issue.suggestion)}"
            )
            sugg_lbl.setTextFormat(Qt.TextFormat.RichText)
            sugg_lbl.setWordWrap(True)
            sugg_lbl.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            sugg_lbl.setStyleSheet(
                f"background: transparent; border: none; font-size: 11.5px; "
                f"color: {COLORS['text_primary']};"
            )
            sugg_layout.addWidget(sugg_lbl)
            layout.addWidget(sugg_box)

        if issue.block_ids or issue.connection_ids:
            foot_row = QHBoxLayout()
            foot_row.setSpacing(8)
            if not issue.location and issue.block_ids:
                affected_lbl = QLabel(f"Affected block(s): {', '.join(issue.block_ids)}")
                affected_lbl.setObjectName("monoTelemetry")
                affected_lbl.setStyleSheet(
                    f"font-size: 11px; color: {COLORS['text_secondary']};"
                )
                foot_row.addWidget(affected_lbl)
            foot_row.addStretch()

            locate_btn = QPushButton("Locate on Canvas →")
            locate_btn.setToolTip(
                "Select and focus all affected blocks and wires on the canvas"
            )
            locate_btn.clicked.connect(
                lambda _checked=False, iss=issue: self._emit_locate(iss)
            )
            foot_row.addWidget(locate_btn)
            layout.addLayout(foot_row)

        return card
