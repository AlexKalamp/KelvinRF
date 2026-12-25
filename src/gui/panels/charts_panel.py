"""Embedded Matplotlib analytics panel for receiver noise, SNR, and LNA sweep charts."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
import copy
import io
import math
from pathlib import Path
from typing import Iterator, Optional, Sequence
import warnings

import matplotlib

matplotlib.use("QtAgg")
matplotlib.rcParams["mathtext.fontset"] = "stix"
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
import numpy as np

from PySide6.QtCore import QLocale, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.engine.calculator import ChainAnalysisResult, analyze_topology
from src.engine.constants import format_frequency
from src.engine.models import (
    BandPassFilterBlock,
    BlockType,
    ConnectionKind,
    LNABlock,
    LNBBlock,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
)
from src.engine.scenarios import (
    sweep_lna_noise_linearity_tradeoff,
    sweep_rain_fade,
)
from src.gui.glossary import bind_glossary, make_glossary_label, refresh_glossary_widgets
from src.gui.theme import BLOCK_COLORS, COLORS, temporary_light_palette
from src.i18n import L


def _truncate_label(text: str, max_len: int = 16) -> str:
    """Shorten block labels cleanly so x/y tick labels remain legible."""
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


@contextmanager
def _quiet_constrained_layout() -> Iterator[None]:
    """Suppress transient constrained_layout warnings while the canvas is collapsed/hidden."""
    # Otan i kartela Charts einai krymmeni i to parathyro mikrenei poli, ta axes mporei
    # na katareusoun se 0 px kai i Matplotlib vgazei akindyna UserWarnings gia to layoutgrid.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=".*constrained_layout.*",
            category=UserWarning,
        )
        warnings.filterwarnings(
            "ignore",
            message=".*gridspecs with layoutgrids.*",
            category=UserWarning,
        )
        yield


class _QuietFigureCanvas(FigureCanvasQTAgg):
    """FigureCanvasQTAgg that suppresses collapsed-axes constrained_layout warnings."""

    # Tyligei to draw() tis Matplotlib oste kai ta exoterika repaints tis Qt
    # (px kata tin enallagi tabs/themes) na min gemizoun to terminal me warnings.
    def draw(self) -> None:
        with _quiet_constrained_layout():
            super().draw()


class ChartsPanel(QWidget):
    """Interactive Matplotlib visualization suite synced with live canvas edits."""

    exportPngRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._topology: Optional[ReceiverTopology] = None
        self._analysis: Optional[ChainAnalysisResult] = None
        self._build_ui()
        self.update_charts(None, None)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(6)

        # Control bar
        bar = QFrame()
        bar.setObjectName("elevatedCard")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(10, 6, 10, 6)
        bar_layout.setSpacing(10)

        title = QLabel(L("ANALYTICS & CHARTS", "ΑΝΑΛΥΤΙΚΑ & ΔΙΑΓΡΑΜΜΑΤΑ"))
        title.setObjectName("sectionHeader")
        self._title_lbl = title
        bar_layout.addWidget(title)

        bar_layout.addSpacing(8)
        self._view_lbl = QLabel(L("Chart View:", "Προβολή Διαγράμματος:"))
        bar_layout.addWidget(self._view_lbl)

        self.chart_combo = QComboBox()
        self.chart_combo.setMinimumWidth(310)
        for txt in self._chart_view_labels():
            self.chart_combo.addItem(txt)
        bar_layout.addWidget(self.chart_combo)

        self.hyp_lna_nf_label = make_glossary_label(
            L("Hypothetical LNA NF:", "Υποθετικό NF LNA:"), "stage_nf"
        )
        self.hyp_lna_nf_spin = QDoubleSpinBox()
        self.hyp_lna_nf_spin.setLocale(QLocale.c())
        self.hyp_lna_nf_spin.setRange(0.0, 20.0)
        self.hyp_lna_nf_spin.setDecimals(2)
        self.hyp_lna_nf_spin.setSingleStep(0.1)
        self.hyp_lna_nf_spin.setSuffix(" dB")
        self.hyp_lna_nf_spin.setValue(1.5)
        bind_glossary(self.hyp_lna_nf_spin, "stage_nf")

        bar_layout.addSpacing(10)
        bar_layout.addWidget(self.hyp_lna_nf_label)
        bar_layout.addWidget(self.hyp_lna_nf_spin)
        bar_layout.addStretch(1)

        self.export_png_btn = QPushButton(L("Export PNG...", "Εξαγωγή PNG..."))
        self.export_png_btn.setToolTip(
            L(
                "Save the active chart view as a high-DPI PNG image",
                "Αποθήκευση του ενεργού διαγράμματος ως εικόνα PNG υψηλής ανάλυσης",
            )
        )
        bar_layout.addWidget(self.export_png_btn)
        root.addWidget(bar)

        # Matplotlib OO FigureCanvas
        self.figure = Figure(
            figsize=(10.0, 3.2),
            dpi=100,
            facecolor=COLORS["bg_canvas"],
            layout="constrained",
        )
        layout_engine = self.figure.get_layout_engine()
        if layout_engine is not None:
            # Mikra w_pad/h_pad (fractions) dinoun eparki anasa gia dual-axis labels
            # kai mathimatiko keimeno STIX mesa sto mikro ypsos tou bottom panel.
            layout_engine.set(w_pad=0.05, h_pad=0.05)
        self.canvas = _QuietFigureCanvas(self.figure)
        self.canvas.setMinimumSize(320, 180)
        root.addWidget(self.canvas, 1)

        self.chart_combo.currentIndexChanged.connect(self._on_controls_changed)
        self.hyp_lna_nf_spin.valueChanged.connect(self._on_controls_changed)
        self.export_png_btn.clicked.connect(self.exportPngRequested.emit)
        self._apply_theme_styles()

    def _apply_theme_styles(self) -> None:
        self._view_lbl.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px;"
        )
        self.hyp_lna_nf_label.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px;"
        )
        self.canvas.setStyleSheet(f"background-color: {COLORS['bg_canvas']};")

    @staticmethod
    def _chart_view_labels() -> list[str]:
        return [
            L(
                "Per-Stage Noise Contribution & System Temp Cascade",
                "Συνεισφορά Θορύβου ανά Βαθμίδα & Διαδοχή Tsys",
            ),
            L(
                "SNR & Signal / Noise Power Progression",
                "Εξέλιξη SNR & Ισχύος Σήματος / Θορύβου",
            ),
            L(
                "LNA / LNB Gain Sweep (System Temp & SNR Gain)",
                "Σάρωση Απολαβής LNA / LNB (Tsys & Κέρδος SNR)",
            ),
            L(
                "With LNA vs. Without LNA Performance Comparison",
                "Σύγκριση Απόδοσης: Με LNA vs. Χωρίς LNA",
            ),
            L(
                "Noise vs. Linearity Trade-off (Tsys vs. IIP3 & SFDR)",
                "Συμβιβασμός Θορύβου vs. Γραμμικότητας (Tsys vs. IIP3 & SFDR)",
            ),
            L(
                "Rain-Fade Link Degradation Sweep (TA, G/T, SNR & Margin)",
                "Σάρωση Υποβάθμισης Βροχής (TA, G/T, SNR & Περιθώριο)",
            ),
            L(
                "RF / Image / LO / IF Frequency Plan & BPF Passband",
                "Πλάνο Συχνοτήτων RF / Ειδώλου / LO / IF & Ζώνη BPF",
            ),
        ]

    def refresh_theme(self) -> None:
        """Refresh chart panel labels, tooltips, and redraw Matplotlib figure in active theme."""
        self._apply_theme_styles()
        refresh_glossary_widgets(self)
        self.redraw()

    def retranslate_ui(self) -> None:
        """Refresh control labels, combo items, tooltips, and redraw chart in active language."""
        self._title_lbl.setText(L("ANALYTICS & CHARTS", "ΑΝΑΛΥΤΙΚΑ & ΔΙΑΓΡΑΜΜΑΤΑ"))
        self._view_lbl.setText(L("Chart View:", "Προβολή Διαγράμματος:"))
        self.hyp_lna_nf_label.setText(L("Hypothetical LNA NF:", "Υποθετικό NF LNA:"))
        self.export_png_btn.setText(L("Export PNG...", "Εξαγωγή PNG..."))
        self.export_png_btn.setToolTip(
            L(
                "Save the active chart view as a high-DPI PNG image",
                "Αποθήκευση του ενεργού διαγράμματος ως εικόνα PNG υψηλής ανάλυσης",
            )
        )
        was_blocked = self.chart_combo.blockSignals(True)
        try:
            for idx, txt in enumerate(self._chart_view_labels()):
                self.chart_combo.setItemText(idx, txt)
        finally:
            self.chart_combo.blockSignals(was_blocked)
        refresh_glossary_widgets(self)
        self.redraw()

    def save_figure_png(self, path: str | Path, dpi: int = 180) -> None:
        """Render the current chart figure to a PNG image file."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not self.figure.axes:
            self.redraw()
        self.figure.savefig(
            str(target),
            dpi=dpi,
            format="png",
            facecolor=self.figure.get_facecolor(),
        )

    def render_views_png_bytes(
        self,
        view_indices: Sequence[int] = (0, 1),
        dpi: int = 150,
        *,
        light_paper: bool = False,
        figsize: Optional[tuple[float, float]] = None,
    ) -> list[tuple[str, bytes]]:
        """Render selected chart views to in-memory PNG bytes without altering UI state."""
        # Eksagogi se PDF/HTML report: kratame to orig_idx kai mplokaroume signals
        # gia na min emfanistei orato "pidima" sto chart_combo tou xristi.
        orig_idx = self.chart_combo.currentIndex()
        orig_size = tuple(float(v) for v in self.figure.get_size_inches())
        captured: list[tuple[str, bytes]] = []
        was_blocked = self.chart_combo.blockSignals(True)
        try:
            palette_ctx = temporary_light_palette() if light_paper else nullcontext()
            with palette_ctx:
                if figsize is not None:
                    self.figure.set_size_inches(figsize[0], figsize[1], forward=False)
                for idx in view_indices:
                    if idx < 0 or idx >= self.chart_combo.count():
                        continue
                    self.chart_combo.setCurrentIndex(idx)
                    self._sync_hypothetical_lna_visibility()
                    self.redraw()
                    buf = io.BytesIO()
                    with _quiet_constrained_layout():
                        self.figure.savefig(
                            buf,
                            format="png",
                            dpi=dpi,
                            facecolor=self.figure.get_facecolor(),
                            bbox_inches="tight",
                            pad_inches=0.12,
                        )
                    captured.append((self.chart_combo.itemText(idx), buf.getvalue()))
        finally:
            self.figure.set_size_inches(orig_size[0], orig_size[1], forward=False)
            self.chart_combo.setCurrentIndex(orig_idx)
            self.chart_combo.blockSignals(was_blocked)
            self._sync_hypothetical_lna_visibility()
            self.redraw()
        return captured

    def _has_active_lna(self) -> bool:
        if self._topology is None:
            return False
        chain = self._topology.ordered_signal_chain(include_disabled=False)
        return any(isinstance(b, (LNABlock, LNBBlock)) for b in chain)

    def _sync_hypothetical_lna_visibility(self) -> None:
        is_sweep = self.chart_combo.currentIndex() == 2
        show_hyp = is_sweep and not self._has_active_lna()
        self.hyp_lna_nf_label.setVisible(show_hyp)
        self.hyp_lna_nf_spin.setVisible(show_hyp)

    def _on_controls_changed(self) -> None:
        self._sync_hypothetical_lna_visibility()
        self.redraw()

    def update_charts(
        self,
        topology: Optional[ReceiverTopology],
        analysis: Optional[ChainAnalysisResult],
    ) -> None:
        """Bind updated topology and analysis results and redraw active chart."""
        self._topology = topology
        self._analysis = analysis
        self._sync_hypothetical_lna_visibility()
        self.redraw()

    def _style_axes(self, ax) -> None:
        """Apply consistent dark workbench palette styling to a Matplotlib Axes."""
        ax.set_facecolor(COLORS["bg_surface"])
        for spine in ax.spines.values():
            spine.set_color(COLORS["border_strong"])
            spine.set_linewidth(0.8)
        ax.tick_params(colors=COLORS["text_secondary"], labelsize=8.5)
        ax.xaxis.label.set_color(COLORS["text_secondary"])
        ax.yaxis.label.set_color(COLORS["text_secondary"])
        ax.title.set_color(COLORS["text_primary"])
        ax.title.set_fontsize(10)
        ax.title.set_fontweight("bold")
        ax.grid(True, linestyle="--", linewidth=0.6, color=COLORS["border"], alpha=0.65)
        ax.set_axisbelow(True)

    def _style_legend(self, ax, loc: str = "best", **kwargs) -> None:
        leg = ax.legend(loc=loc, fontsize=8.0, frameon=True, **kwargs)
        leg.get_frame().set_facecolor(COLORS["bg_card"])
        leg.get_frame().set_edgecolor(COLORS["border_strong"])
        for txt in leg.get_texts():
            txt.set_color(COLORS["text_primary"])

    def _draw_idle_quietly(self) -> None:
        with _quiet_constrained_layout():
            self.canvas.draw_idle()

    def _draw_centered_message(self, message: str, ax=None) -> None:
        """Render a clean placeholder message inside an empty figure or subplot."""
        if ax is None:
            ax = self.figure.add_subplot(111)
        ax.set_facecolor(COLORS["bg_canvas"])
        ax.axis("off")
        ax.text(
            0.5,
            0.5,
            message,
            ha="center",
            va="center",
            color=COLORS["text_secondary"],
            fontsize=10.5,
            transform=ax.transAxes,
        )

    def redraw(self) -> None:
        """Re-render the currently selected chart view using Matplotlib OO API."""
        self.figure.clear()
        self.figure.patch.set_facecolor(COLORS["bg_canvas"])

        if self._analysis is None or not self._analysis.stages:
            self._draw_centered_message(
                L(
                    "No active simulation results — fix blocking errors in Diagnostics.",
                    "Δεν υπάρχουν ενεργά αποτελέσματα προσομοίωσης — επιλύστε τα σφάλματα στα Διαγνωστικά.",
                )
            )
            self._draw_idle_quietly()
            return

        view_idx = self.chart_combo.currentIndex()
        if view_idx == 0:
            self._plot_noise_cascade(self._analysis)
        elif view_idx == 1:
            self._plot_snr_cascade(self._analysis)
        elif view_idx == 2:
            self._plot_lna_sweep(self._topology, self._analysis)
        elif view_idx == 3:
            self._plot_lna_comparison(self._analysis)
        elif view_idx == 4:
            self._plot_noise_linearity_tradeoff(self._topology, self._analysis)
        elif view_idx == 5:
            self._plot_rain_fade_sweep(self._topology, self._analysis)
        else:
            self._plot_frequency_plan(self._topology, self._analysis)

        self._draw_idle_quietly()

    # ------------------------------------------------------------------
    # View 0: Noise Contribution & T_sys Cascade
    # ------------------------------------------------------------------

    def _plot_noise_cascade(self, analysis: ChainAnalysisResult) -> None:
        ax1 = self.figure.add_subplot(1, 2, 1)
        ax2 = self.figure.add_subplot(1, 2, 2)
        self._style_axes(ax1)
        self._style_axes(ax2)

        stages = analysis.stages
        labels = [f"{st.stage_index}. {_truncate_label(st.block_name, 14)}" for st in stages]
        # Non-finite (inf/NaN) contributions map to 0.0 gia na min krasarei to barh se akyra/0 K montela.
        contribs = [
            st.input_referred_temp_contribution_k
            if math.isfinite(st.input_referred_temp_contribution_k)
            else 0.0
            for st in stages
        ]
        bar_colors = [BLOCK_COLORS.get(st.block_type, COLORS["accent"]) for st in stages]
        y_pos = np.arange(len(stages))

        bars = ax1.barh(y_pos, contribs, color=bar_colors, height=0.62, edgecolor="none")
        ax1.set_yticks(y_pos)
        ax1.set_yticklabels(labels)
        ax1.invert_yaxis()
        ax1.set_xlabel(
            L(
                r"Input-Referred Noise Contribution $\Delta T_{\mathrm{in}}$ (K)",
                r"Συνεισφορά Θορύβου στην Είσοδο $\Delta T_{\mathrm{in}}$ (K)",
            )
        )
        ax1.set_title(
            L("Per-Stage Friis Noise Contribution", "Συνεισφορά Θορύβου Friis ανά Βαθμίδα")
        )

        max_c = max(contribs) if contribs else 0.0
        ax1.set_xlim(0.0, max(1.0, max_c * 1.42))

        for bar, st, val in zip(bars, stages, contribs):
            ax1.text(
                val + max(0.02 * ax1.get_xlim()[1], 0.2),
                bar.get_y() + bar.get_height() / 2.0,
                f"{val:.1f} K ({st.noise_contribution_pct:.1f}%)",
                va="center",
                ha="left",
                fontsize=8.0,
                color=COLORS["text_primary"],
            )

        # Cumulative T_comp and T_sys trajectory (stages[0] is already RxAntenna)
        # To stages[0] einai idi i RxAntenna, opote T_sys = T_A,eff + T_comp euthygrammizetai ana vathmida.
        x_labels = [_truncate_label(st.block_name, 10) for st in stages]
        x_idx = np.arange(len(x_labels))
        t_comp_vals = [
            st.cumulative_t_comp_k if math.isfinite(st.cumulative_t_comp_k) else 0.0
            for st in stages
        ]
        ta = analysis.antenna_temp_k if math.isfinite(analysis.antenna_temp_k) else 0.0
        t_sys_vals = [ta + tc for tc in t_comp_vals]

        ax2.plot(
            x_idx,
            t_sys_vals,
            marker="o",
            linewidth=2.0,
            color=COLORS["ok"],
            label=rf"$T_{{\mathrm{{sys}}}}$ ({analysis.t_sys_k:.1f} K)",
        )
        ax2.plot(
            x_idx,
            t_comp_vals,
            marker="s",
            linestyle="--",
            linewidth=1.8,
            color=COLORS["accent"],
            label=rf"$T_{{\mathrm{{comp}}}}$ ({analysis.t_comp_k:.1f} K)",
        )
        ax2.fill_between(x_idx, t_comp_vals, t_sys_vals, alpha=0.12, color=COLORS["ok"])
        ax2.set_xticks(x_idx)
        ax2.set_xticklabels(x_labels, rotation=18, ha="right")
        ax2.set_ylabel(L("Temperature (K)", "Θερμοκρασία (K)"))
        ax2.set_title(
            L(
                r"Cumulative $T_{\mathrm{comp}}$ & System Temp $T_{\mathrm{sys}}$",
                r"Αθροιστική $T_{\mathrm{comp}}$ & Θερμοκρασία Συστήματος $T_{\mathrm{sys}}$",
            )
        )
        self._style_legend(ax2, loc="upper left")

    # ------------------------------------------------------------------
    # View 1: SNR & Signal/Noise Power Cascade
    # ------------------------------------------------------------------

    def _plot_snr_cascade(self, analysis: ChainAnalysisResult) -> None:
        ax1 = self.figure.add_subplot(1, 2, 1)
        ax2 = self.figure.add_subplot(1, 2, 2)
        self._style_axes(ax1)
        self._style_axes(ax2)

        stages = analysis.stages
        x_labels = [_truncate_label(st.block_name, 11) for st in stages]
        x_idx = np.arange(len(stages))

        # Filtraroume mono tis finite times: se idaniko systima 0 K to SNR = +inf dB
        # kai o thoryvos N = -inf dBW, opote den sxediazontai se grammi y-axis.
        snr_vals = [st.snr_db for st in stages]
        finite_snr = [(xi, yi) for xi, yi in zip(x_idx, snr_vals) if math.isfinite(yi)]
        if finite_snr:
            fx = [p[0] for p in finite_snr]
            fy = [p[1] for p in finite_snr]
            ax1.plot(
                fx,
                fy,
                marker="o",
                linewidth=2.1,
                color=COLORS["accent"],
                label=L("Stage Output SNR", "SNR Εξόδου Βαθμίδας"),
            )
            if math.isfinite(analysis.snr_in_db):
                ax1.axhline(
                    analysis.snr_in_db,
                    linestyle=":",
                    linewidth=1.3,
                    color=COLORS["text_secondary"],
                    label=rf"$\mathrm{{SNR}}_{{\mathrm{{in}}}} = {analysis.snr_in_db:.2f}$ dB",
                )
            for xi, yi in finite_snr:
                ax1.annotate(
                    f"{yi:.1f}",
                    (xi, yi),
                    textcoords="offset points",
                    xytext=(0, 6),
                    ha="center",
                    fontsize=7.8,
                    color=COLORS["text_primary"],
                )
            if len(finite_snr) < len(stages):
                inf_indices = [i for i, v in enumerate(snr_vals) if not math.isfinite(v)]
                inf_txt = ", ".join(str(i) for i in inf_indices)
                ax1.text(
                    0.02,
                    0.95,
                    L(
                        f"Stage {inf_txt}: +∞ dB (0 K)",
                        f"Βαθμίδα {inf_txt}: +∞ dB (0 K)",
                    ),
                    ha="left",
                    va="top",
                    fontsize=7.8,
                    color=COLORS["text_secondary"],
                    transform=ax1.transAxes,
                )
            y_pts = list(fy) + (
                [analysis.snr_in_db] if math.isfinite(analysis.snr_in_db) else []
            )
            y_lo, y_hi = min(y_pts), max(y_pts)
            span = max(y_hi - y_lo, 1.0)
            ax1.set_ylim(y_lo - 0.12 * span, y_hi + 0.22 * span)
            ax1.set_xticks(x_idx)
            ax1.set_xticklabels(x_labels, rotation=18, ha="right")
            ax1.set_ylabel("SNR (dB)")
            delta_txt = (
                f"{analysis.delta_snr_chain_db:+.2f} dB"
                if math.isfinite(analysis.delta_snr_chain_db)
                else "—"
            )
            ax1.set_title(rf"{L('SNR Cascade', 'Διαδοχή SNR')} ($\Delta\mathrm{{SNR}} =$ {delta_txt})")
            self._style_legend(ax1, loc="best")
        else:
            ax1.set_title(L("SNR Cascade", "Διαδοχή SNR"))
            ax1.text(
                0.5,
                0.5,
                r"$\mathrm{SNR} = +\infty\ \mathrm{dB}$"
                + "\n"
                + L("(Noiseless 0 K system)", "(Αθόρυβο σύστημα 0 K)"),
                ha="center",
                va="center",
                fontsize=10.0,
                color=COLORS["accent"],
                transform=ax1.transAxes,
            )

        sig_vals = [st.signal_power_dbw for st in stages]
        noise_vals = [st.noise_power_dbw for st in stages]
        finite_sig = [(xi, yi) for xi, yi in zip(x_idx, sig_vals) if math.isfinite(yi)]
        finite_noise = [(xi, yi) for xi, yi in zip(x_idx, noise_vals) if math.isfinite(yi)]
        shared_sn = [
            (xi, ni, si)
            for xi, ni, si in zip(x_idx, noise_vals, sig_vals)
            if math.isfinite(ni) and math.isfinite(si)
        ]

        if finite_sig:
            ax2.plot(
                [p[0] for p in finite_sig],
                [p[1] for p in finite_sig],
                marker="^",
                linewidth=2.0,
                color=COLORS["ok"],
                label=f"{L('Signal', 'Σήμα')} ({analysis.signal_out_dbw:.1f} dBW)",
            )
        if finite_noise:
            ax2.plot(
                [p[0] for p in finite_noise],
                [p[1] for p in finite_noise],
                marker="v",
                linewidth=2.0,
                color=COLORS["warning"],
                label=f"{L('Noise', 'Θόρυβος')} ({analysis.noise_out_dbw:.1f} dBW)",
            )
        if shared_sn:
            ax2.fill_between(
                [p[0] for p in shared_sn],
                [p[1] for p in shared_sn],
                [p[2] for p in shared_sn],
                alpha=0.14,
                color=COLORS["accent"],
            )
        elif finite_sig and not finite_noise:
            ax2.text(
                0.5,
                0.15,
                L(
                    r"Noise Power $N = -\infty\ \mathrm{dBW}\ (T = 0\ \mathrm{K})$",
                    r"Ισχύς Θορύβου $N = -\infty\ \mathrm{dBW}\ (T = 0\ \mathrm{K})$",
                ),
                ha="center",
                va="center",
                fontsize=8.5,
                color=COLORS["warning"],
                transform=ax2.transAxes,
            )

        ax2.set_xticks(x_idx)
        ax2.set_xticklabels(x_labels, rotation=18, ha="right")
        ax2.set_ylabel(L("Power (dBW)", "Ισχύς (dBW)"))
        ax2.set_title(
            L("Signal & Noise Power Progression", "Εξέλιξη Ισχύος Σήματος & Θορύβου")
        )
        if finite_sig or finite_noise:
            self._style_legend(ax2, loc="best")

    # ------------------------------------------------------------------
    # View 2: LNA Gain Sweep (T_sys & ΔSNR vs. G_LNA)
    # ------------------------------------------------------------------

    def _compute_lna_sweep(
        self,
        topology: Optional[ReceiverTopology],
        analysis: ChainAnalysisResult,
    ) -> Optional[dict[str, object]]:
        if topology is None:
            return None

        # Doulevoume se deepcopy tis topologias gia na min peiraxoume pote to live montelo tou xristi.
        clone = copy.deepcopy(topology)
        chain = clone.ordered_signal_chain(include_disabled=False)
        if not chain or not isinstance(chain[0], RxAntennaBlock):
            return None

        ant = chain[0]
        lna_stages = [
            blk for blk in chain[1:] if isinstance(blk, (LNABlock, LNBBlock))
        ]
        active_lna: Optional[LNABlock | LNBBlock] = lna_stages[0] if lna_stages else None
        has_existing_lna = active_lna is not None
        is_lnb = isinstance(active_lna, LNBBlock)

        if active_lna is not None:
            orig_gain_db = active_lna.gain_db
            lna_label = active_lna.name
            try:
                te_lna = active_lna.get_noise_temp_k()
            except ValueError:
                return None

            if len(lna_stages) == 1 and analysis.lna_comparison is not None:
                baseline_tsys = analysis.lna_comparison.without_lna_t_sys_k
                baseline_snr_out = analysis.lna_comparison.without_lna_snr_out_db
            else:
                no_lna_clone = copy.deepcopy(topology)
                disabled_blk = no_lna_clone.get_block(active_lna.id)
                if disabled_blk is not None:
                    disabled_blk.enabled = False
                try:
                    base_res = analyze_topology(no_lna_clone, compute_lna_comparison=False)
                    baseline_tsys = base_res.t_sys_k
                    baseline_snr_out = base_res.snr_out_db
                except ValueError:
                    baseline_tsys = analysis.t_sys_k
                    baseline_snr_out = analysis.snr_out_db
            sweep_lna = active_lna
        else:
            # An den yparxei energos LNA/LNB stin alysida, eisagoume prosorina enan ypothetiko LNA
            # amesos meta tin keraia (me to NF apo to spinbox) gia what-if sarosi apolavis.
            orig_gain_db = None
            hyp_nf = self.hyp_lna_nf_spin.value()
            lna_label = f"{L('Hypothetical LNA', 'Υποθετικός LNA')} ({hyp_nf:.2f} dB NF)"
            sweep_lna = LNABlock(
                id="__sweep_lna__",
                name=L("Hypothetical LNA", "Υποθετικός LNA"),
                gain_db=0.0,
                noise_figure_db=hyp_nf,
                noise_input_mode=NoiseInputMode.NF_DB,
            )
            te_lna = sweep_lna.get_noise_temp_k()

            outgoing = [
                c
                for c in clone.connections
                if c.kind == ConnectionKind.SIGNAL and c.source_id == ant.id
            ]
            clone.add_block(sweep_lna)
            if outgoing:
                orig_conn = outgoing[0]
                downstream_id = orig_conn.target_id
                clone.disconnect(orig_conn.id)
                clone.connect(ant.id, sweep_lna.id, ConnectionKind.SIGNAL)
                clone.connect(sweep_lna.id, downstream_id, ConnectionKind.SIGNAL)
            else:
                clone.connect(ant.id, sweep_lna.id, ConnectionKind.SIGNAL)

            baseline_tsys = analysis.t_sys_k
            baseline_snr_out = analysis.snr_out_db

        max_gain_db = 40.0
        if orig_gain_db is not None and math.isfinite(orig_gain_db) and orig_gain_db > 35.0:
            max_gain_db = min(100.0, math.ceil((orig_gain_db + 10.0) / 5.0) * 5.0)
        gains_db = np.linspace(0.0, max_gain_db, 25)
        tsys_list: list[float] = []
        dsnr_list: list[float] = []
        valid_gains: list[float] = []

        for g_db in gains_db:
            sweep_lna.gain_db = float(g_db)
            try:
                res = analyze_topology(clone, compute_lna_comparison=False)
            except ValueError:
                continue
            valid_gains.append(float(g_db))
            tsys_list.append(res.t_sys_k)
            if math.isfinite(res.snr_out_db) and math.isfinite(baseline_snr_out):
                dsnr_list.append(res.snr_out_db - baseline_snr_out)
            else:
                dsnr_list.append(math.nan)

        try:
            ant_eff_ta = ant.effective_noise_temp_k
        except ValueError:
            return None

        lna_stage_metric = (
            next((s for s in analysis.stages if s.block_id == active_lna.id), None)
            if active_lna is not None
            else None
        )
        if lna_stage_metric is not None and lna_stage_metric.stage_index > 1:
            # An yparxoun apoleies/vathmides PRIN ton LNA, oute apeiri apolavi LNA den svinei
            # ton proigoumeno thoryvo tous (cumulative_t_comp_k), opote to orio T_sys,min einai pio psilo.
            has_pre_stages = True
            t_sys_min = ant_eff_ta + lna_stage_metric.cumulative_t_comp_k
        else:
            has_pre_stages = False
            t_sys_min = ant_eff_ta + te_lna
        max_dsnr = (
            10.0 * math.log10(baseline_tsys / t_sys_min)
            if (t_sys_min > 0.0 and math.isfinite(baseline_tsys) and baseline_tsys > 0.0)
            else math.nan
        )

        return {
            "gains": valid_gains,
            "tsys": tsys_list,
            "dsnr": dsnr_list,
            "t_sys_min": t_sys_min,
            "max_dsnr": max_dsnr,
            "has_pre_stages": has_pre_stages,
            "has_existing_lna": has_existing_lna,
            "orig_gain_db": orig_gain_db,
            "orig_tsys_k": analysis.t_sys_k,
            "orig_dsnr_db": (
                analysis.snr_out_db - baseline_snr_out
                if (math.isfinite(analysis.snr_out_db) and math.isfinite(baseline_snr_out))
                else math.nan
            ),
            "label": lna_label,
            "is_lnb": is_lnb,
        }

    def _plot_lna_sweep(
        self,
        topology: Optional[ReceiverTopology],
        analysis: ChainAnalysisResult,
    ) -> None:
        sweep = self._compute_lna_sweep(topology, analysis)
        if sweep is None or not sweep["gains"]:
            self._draw_centered_message(
                L(
                    "Unable to evaluate LNA gain sweep on the current topology.",
                    "Αδύνατη η σάρωση απολαβής LNA στην τρέχουσα τοπολογία.",
                )
            )
            return

        ax1 = self.figure.add_subplot(1, 2, 1)
        ax2 = self.figure.add_subplot(1, 2, 2)
        self._style_axes(ax1)
        self._style_axes(ax2)

        gains = sweep["gains"]
        tsys = sweep["tsys"]
        dsnr = sweep["dsnr"]
        t_sys_min = float(sweep["t_sys_min"])
        max_dsnr = float(sweep["max_dsnr"])
        label = str(sweep["label"])
        stage_tag = "LNB" if sweep.get("is_lnb") else "LNA"
        asymp_word = L("Asymptote", "Ασύμπτωτη")
        cur_word = L("Current", "Τρέχον")
        gain_word = L("Gain", "Απολαβή")

        ax1.plot(gains, tsys, linewidth=2.2, color=COLORS["accent"], label=r"$T_{\mathrm{sys}}$ (K)")
        asymp_label = (
            rf"{asymp_word} $T_{{\mathrm{{sys,min}}}} = {t_sys_min:.1f}$ K"
            if sweep.get("has_pre_stages")
            else rf"{asymp_word} $T_A + T_{{e,\mathrm{{{stage_tag}}}}} = {t_sys_min:.1f}$ K"
        )
        ax1.axhline(
            t_sys_min,
            linestyle="--",
            linewidth=1.4,
            color=COLORS["ok"],
            label=asymp_label,
        )
        if sweep["has_existing_lna"] and sweep["orig_gain_db"] is not None:
            og = float(sweep["orig_gain_db"])
            ot = float(sweep["orig_tsys_k"])
            if math.isfinite(ot):
                ax1.scatter(
                    [og],
                    [ot],
                    s=55,
                    zorder=5,
                    color=COLORS["warning"],
                    edgecolors=COLORS["marker_edge"],
                    label=f"{cur_word} ({og:.1f} dB, {ot:.1f} K)",
                )
        ax1.set_xlabel(rf"{stage_tag} {gain_word} $G_{{\mathrm{{{stage_tag}}}}}$ (dB)")
        ax1.set_ylabel(r"$T_{\mathrm{sys}}$ (K)")
        ax1.set_title(rf"$T_{{\mathrm{{sys}}}}$ {L('vs. Gain', 'ως προς Απολαβή')} — {label}")
        self._style_legend(ax1, loc="best")

        finite_pairs = [(g, d) for g, d in zip(gains, dsnr) if math.isfinite(d)]
        if finite_pairs:
            fg = [p[0] for p in finite_pairs]
            fd = [p[1] for p in finite_pairs]
            ax2.plot(
                fg,
                fd,
                linewidth=2.2,
                color=COLORS["ok"],
                label=rf"$\Delta\mathrm{{SNR}}$ {L('vs. No-', 'έναντι Χωρίς ')}{stage_tag}",
            )
            if math.isfinite(max_dsnr):
                max_dsnr_disp = 0.0 if max_dsnr == 0.0 else max_dsnr
                ax2.axhline(
                    max_dsnr,
                    linestyle="--",
                    linewidth=1.4,
                    color=COLORS["kpi_purple"],
                    label=f"{L('Ceiling', 'Όριο')} ({max_dsnr_disp:+.2f} dB)",
                )
            if sweep["has_existing_lna"] and sweep["orig_gain_db"] is not None:
                og = float(sweep["orig_gain_db"])
                od = float(sweep["orig_dsnr_db"])
                if math.isfinite(od):
                    ax2.scatter(
                        [og],
                        [od],
                        s=55,
                        zorder=5,
                        color=COLORS["warning"],
                        edgecolors=COLORS["marker_edge"],
                        label=f"{cur_word} ({og:.1f} dB, {od:+.2f} dB)",
                    )
            ax2.set_xlabel(rf"{stage_tag} {gain_word} $G_{{\mathrm{{{stage_tag}}}}}$ (dB)")
            ax2.set_ylabel(
                rf"{L('SNR Gain', 'Κέρδος SNR')} $\Delta\mathrm{{SNR}}$ (dB)"
            )
            ax2.set_title(
                L(
                    f"Output SNR Improvement vs. {stage_tag} Gain",
                    f"Βελτίωση SNR Εξόδου ως προς Απολαβή {stage_tag}",
                )
            )
            self._style_legend(ax2, loc="best")
        else:
            ax2.set_title(
                L(
                    f"Output SNR Improvement vs. {stage_tag} Gain",
                    f"Βελτίωση SNR Εξόδου ως προς Απολαβή {stage_tag}",
                )
            )
            ax2.text(
                0.5,
                0.5,
                L(
                    r"$\Delta\mathrm{SNR}$ undefined (infinite baseline SNR at 0 K).",
                    r"$\Delta\mathrm{SNR}$ μη ορισμένο (άπειρο βασικό SNR στους 0 K).",
                ),
                ha="center",
                va="center",
                fontsize=9.5,
                color=COLORS["text_secondary"],
                transform=ax2.transAxes,
            )

    # ------------------------------------------------------------------
    # View 3: With LNA vs. Without LNA Comparison
    # ------------------------------------------------------------------

    def _plot_lna_comparison(self, analysis: ChainAnalysisResult) -> None:
        comp = analysis.lna_comparison
        if comp is None:
            self._draw_centered_message(
                L(
                    "No active LNA in the current chain.\n"
                    "Add an LNA block (or load a 'With LNA' preset) to compare performance.",
                    "Δεν υπάρχει ενεργός LNA στην τρέχουσα αλυσίδα.\n"
                    "Προσθέστε βαθμίδα LNA (ή φορτώστε προεπιλογή 'Με LNA') για σύγκριση απόδοσης.",
                )
            )
            return

        ax1 = self.figure.add_subplot(1, 2, 1)
        ax2 = self.figure.add_subplot(1, 2, 2)
        self._style_axes(ax1)
        self._style_axes(ax2)

        # Left: Noise Temperatures (T_comp, T_sys)
        labels_t = [r"$T_{\mathrm{comp}}$ (K)", r"$T_{\mathrm{sys}}$ (K)"]
        with_t = [comp.with_lna_t_comp_k, comp.with_lna_t_sys_k]
        without_t = [comp.without_lna_t_comp_k, comp.without_lna_t_sys_k]
        x_t = np.arange(len(labels_t))
        width = 0.34

        with_lbl = L("With LNA", "Με LNA")
        without_lbl = L("Without LNA", "Χωρίς LNA")
        b1 = ax1.bar(x_t - width / 2, with_t, width, label=with_lbl, color=COLORS["ok"])
        b2 = ax1.bar(
            x_t + width / 2, without_t, width, label=without_lbl, color=COLORS["warning"]
        )
        ax1.set_xticks(x_t)
        ax1.set_xticklabels(labels_t)
        ax1.set_ylabel(L("Noise Temperature (K)", "Θερμοκρασία Θορύβου (K)"))
        ax1.set_title(
            L(
                "Noise Temperature Reduction (With vs. Without LNA)",
                "Μείωση Θερμοκρασίας Θορύβου (Με vs. Χωρίς LNA)",
            )
        )
        max_t = max(with_t + without_t + [1.0])
        ax1.set_ylim(0.0, max_t * 1.32)
        for rect in list(b1) + list(b2):
            h = rect.get_height()
            ax1.text(
                rect.get_x() + rect.get_width() / 2.0,
                h + 0.02 * max_t,
                f"{h:.1f} K",
                ha="center",
                va="bottom",
                fontsize=8.0,
                color=COLORS["text_primary"],
            )
        self._style_legend(ax1, loc="upper left", ncol=2)

        # Right: dB Metrics (NF_comp, SNR_out, G/T) guarding inf values cleanly
        # Se 0 K (athoryvo systima) ta NF, SNR, G/T ginontai +/-inf; afairoume tis mi-peperasmenes
        # metrisis oste na sxediastoun kathares oi ypoloipes xoris sfalma y-axis scaling.
        candidates = [
            (r"$\mathrm{NF}_{\mathrm{comp}}$ (dB)", comp.with_lna_nf_comp_db, comp.without_lna_nf_comp_db),
            (r"$\mathrm{SNR}_{\mathrm{out}}$ (dB)", comp.with_lna_snr_out_db, comp.without_lna_snr_out_db),
            (r"$G/T$ (dB/K)", comp.with_lna_g_over_t_db_k, comp.without_lna_g_over_t_db_k),
        ]
        valid = [
            (lbl, wv, wov)
            for lbl, wv, wov in candidates
            if math.isfinite(wv) and math.isfinite(wov)
        ]

        delta_txt = (
            f"{comp.delta_snr_lna_db:+.2f} dB"
            if math.isfinite(comp.delta_snr_lna_db)
            else "—"
        )
        ax2.set_title(
            rf"$\mathrm{{NF}}$, $\mathrm{{SNR}}$ & $G/T$ {L('Impact', 'Επίδραση')} ($\Delta\mathrm{{SNR}} =$ {delta_txt})"
        )

        if not valid:
            ax2.text(
                0.5,
                0.5,
                L(
                    r"Comparison metrics contain non-finite ($\pm\infty$) values at 0 K.",
                    r"Οι μετρικές σύγκρισης περιέχουν μη πεπερασμένες τιμές ($\pm\infty$) στους 0 K.",
                ),
                ha="center",
                va="center",
                fontsize=9.5,
                color=COLORS["text_secondary"],
                transform=ax2.transAxes,
            )
            return

        x_m = np.arange(len(valid))
        with_m = [v[1] for v in valid]
        without_m = [v[2] for v in valid]
        m1 = ax2.bar(x_m - width / 2, with_m, width, label=with_lbl, color=COLORS["accent"])
        m2 = ax2.bar(
            x_m + width / 2, without_m, width, label=without_lbl, color=COLORS["bar_without_lna"]
        )
        ax2.axhline(0.0, linewidth=0.8, color=COLORS["border_strong"])
        ax2.set_xticks(x_m)
        ax2.set_xticklabels([v[0] for v in valid])
        ax2.set_ylabel(L("Metric Value (dB / dB-K)", "Τιμή Μετρικής (dB / dB-K)"))

        y_min = min(with_m + without_m + [0.0])
        y_max = max(with_m + without_m + [1.0])
        span = max(y_max - y_min, 1.0)
        ax2.set_ylim(y_min - 0.20 * span if y_min < 0.0 else 0.0, y_max + 0.30 * span)

        for rect in list(m1) + list(m2):
            h = rect.get_height()
            offset = 0.02 * span if h >= 0.0 else -0.02 * span
            va = "bottom" if h >= 0.0 else "top"
            ax2.text(
                rect.get_x() + rect.get_width() / 2.0,
                h + offset,
                f"{h:.2f}",
                ha="center",
                va=va,
                fontsize=8.0,
                color=COLORS["text_primary"],
            )

        self._style_legend(ax2, loc="upper left", ncol=2)

    # ------------------------------------------------------------------
    # View 4: Noise vs. Linearity Trade-off (T_sys vs. IIP3 & SFDR)
    # ------------------------------------------------------------------

    def _plot_noise_linearity_tradeoff(
        self,
        topology: Optional[ReceiverTopology],
        analysis: ChainAnalysisResult,
    ) -> None:
        if topology is None:
            self._draw_centered_message(L("No active topology.", "Δεν υπάρχει ενεργή τοπολογία."))
            return
        rows = sweep_lna_noise_linearity_tradeoff(topology)
        valid_rows = [
            r for r in rows
            if math.isfinite(r["t_sys_k"]) and math.isfinite(r["iip3_dbm"]) and math.isfinite(r["sfdr_db"])
        ]
        if (
            not valid_rows
            or analysis.linearity is None
            or analysis.linearity.iip3_dbm is None
        ):
            self._draw_centered_message(
                L(
                    "Requires an active LNA/LNB and nonlinear stage ratings (IIP3 defined).",
                    "Απαιτείται ενεργός LNA/LNB και βαθμίδα με ορισμένο IIP3.",
                )
            )
            return

        gains = [r["gain_db"] for r in valid_rows]
        tsys = [r["t_sys_k"] for r in valid_rows]
        iip3 = [r["iip3_dbm"] for r in valid_rows]
        sfdr = [r["sfdr_db"] for r in valid_rows]

        chain = topology.ordered_signal_chain(include_disabled=False)
        cur_lna = next((b for b in chain if isinstance(b, (LNABlock, LNBBlock))), None)
        x_label = (
            L("LNA / LNB Gain (dB)", "Απολαβή LNA / LNB (dB)")
            if cur_lna is not None
            else L("Hypothetical LNA Gain (dB)", "Απολαβή Υποθετικού LNA (dB)")
        )

        ax1 = self.figure.add_subplot(1, 2, 1)
        ax2 = self.figure.add_subplot(1, 2, 2)
        self._style_axes(ax1)
        self._style_axes(ax2)

        l1 = ax1.plot(gains, tsys, color=COLORS["accent"], linewidth=2.2, label=r"$T_{\mathrm{sys}}$ (K)")
        ax1.set_xlabel(x_label)
        ax1.set_ylabel(r"$T_{\mathrm{sys}}$ (K)", color=COLORS["accent"])
        ax1.tick_params(axis="y", labelcolor=COLORS["accent"])

        # Diplos axonas twinx(): to T_sys peftei oso megalonei to G_LNA, eno to IIP3
        # xeirotereuei (symvivasmos thoryvou vs grammikotitas).
        ax1_r = ax1.twinx()
        ax1_r.spines["top"].set_visible(False)
        ax1_r.spines["right"].set_color(COLORS["border_strong"])
        ax1_r.tick_params(colors=COLORS["warning"], labelsize=8.5)
        l2 = ax1_r.plot(gains, iip3, color=COLORS["warning"], linestyle="--", linewidth=2.0, label=r"$\mathrm{IIP}_3$ (dBm)")
        ax1_r.set_ylabel(r"$\mathrm{IIP}_3$ (dBm)", color=COLORS["warning"])

        v_line = None
        if cur_lna is not None:
            v_line = ax1.axvline(
                cur_lna.gain_db,
                color=COLORS["ok"],
                linestyle=":",
                linewidth=1.4,
                label=L("Operating G", "Τρέχον G"),
            )

        # Enonoume xeirokinita tis grammes kai apo ta dyo axes gia eniaio legend pano sto ax1,
        # giati to ax1.legend() agnoei ta curves pou exoun sxediastei sto twinx ax1_r.
        lines = l1 + l2 + ([v_line] if v_line is not None else [])
        labels = [ln.get_label() for ln in lines]
        leg = ax1.legend(lines, labels, loc="best", fontsize=8.0, frameon=True)
        leg.get_frame().set_facecolor(COLORS["bg_card"])
        leg.get_frame().set_edgecolor(COLORS["border_strong"])
        for t in leg.get_texts():
            t.set_color(COLORS["text_primary"])
        ax1.set_title(L("Noise vs. Linearity Trade-off", "Συμβιβασμός Θορύβου vs. Γραμμικότητας"))

        ax2.plot(gains, sfdr, color=COLORS["ok"], linewidth=2.2, label=r"$\mathrm{SFDR}$ (dB)")
        sfdr_min, sfdr_max = min(sfdr), max(sfdr)
        sfdr_span = max(sfdr_max - sfdr_min, 1.0)
        ax2.set_ylim(sfdr_min - 0.10 * sfdr_span, sfdr_max + 0.24 * sfdr_span)
        peak_idx = max(range(len(valid_rows)), key=lambda i: sfdr[i])
        ax2.scatter([gains[peak_idx]], [sfdr[peak_idx]], color=COLORS["accent"], s=45, zorder=5)
        # Topothetisi tou label kato apo to peak (xytext=(0, -16), va="top") gia na mi xtypaei
        # sto pano perigramma i na kovetai apo to constrained_layout.
        ax2.annotate(
            f"{L('Peak', 'Μέγ.')}: {sfdr[peak_idx]:.1f} dB @ {gains[peak_idx]:.0f} dB",
            xy=(gains[peak_idx], sfdr[peak_idx]),
            xytext=(0, -16),
            textcoords="offset points",
            ha="center",
            va="top",
            fontsize=8.0,
            color=COLORS["text_primary"],
        )
        if cur_lna is not None:
            ax2.axvline(cur_lna.gain_db, color=COLORS["warning"], linestyle=":", linewidth=1.4, label=L("Current Gain", "Τρέχουσα Απολαβή"))
        ax2.set_xlabel(x_label)
        ax2.set_ylabel(r"$\mathrm{SFDR}$ (dB)")
        ax2.set_title(L("SFDR vs. LNA Gain", "SFDR συναρτήσει Απολαβής LNA"))
        self._style_legend(ax2, loc="lower left")

    # ------------------------------------------------------------------
    # View 5: Rain-Fade Link Degradation Sweep
    # ------------------------------------------------------------------

    def _plot_rain_fade_sweep(
        self,
        topology: Optional[ReceiverTopology],
        analysis: ChainAnalysisResult,
    ) -> None:
        if topology is None:
            self._draw_centered_message(L("No active topology.", "Δεν υπάρχει ενεργή τοπολογία."))
            return
        rows = sweep_rain_fade(topology)
        if not rows:
            self._draw_centered_message(L("No sweep data available.", "Δεν υπάρχουν δεδομένα σάρωσης."))
            return

        rain_vals = [r["rain_fade_db"] for r in rows]
        ta_vals = [r["t_a_k"] for r in rows]
        gt_vals = [r["g_over_t_db_k"] for r in rows]
        snr_vals = [r["snr_out_db"] for r in rows]
        margin_vals = [r["link_margin_db"] for r in rows]

        ax1 = self.figure.add_subplot(1, 2, 1)
        ax2 = self.figure.add_subplot(1, 2, 2)
        self._style_axes(ax1)
        self._style_axes(ax2)

        l1 = ax1.plot(rain_vals, ta_vals, color=COLORS["warning"], marker="o", markersize=4, linewidth=2.0, label=r"$T_{A,\mathrm{eff}}$ (K)")
        ax1.set_xlabel(L("Rain Attenuation $A_{\\mathrm{rain}}$ (dB)", "Εξασθένηση Βροχής $A_{\\mathrm{rain}}$ (dB)"))
        ax1.set_ylabel(r"$T_{A,\mathrm{eff}}$ (K)", color=COLORS["warning"])
        ax1.tick_params(axis="y", labelcolor=COLORS["warning"])

        # Idio pattern me twinx() gia T_A,eff (auxanei sti vroxi) kai G/T (peftei),
        # kratontas mono peperasmenes times G/T (se 0 K to G/T einai +inf).
        l2: list = []
        finite_gt = [(r, g) for r, g in zip(rain_vals, gt_vals) if math.isfinite(g)]
        if finite_gt:
            ax1_r = ax1.twinx()
            ax1_r.spines["top"].set_visible(False)
            ax1_r.spines["right"].set_color(COLORS["border_strong"])
            ax1_r.tick_params(colors=COLORS["accent"], labelsize=8.5)
            l2 = ax1_r.plot(
                [p[0] for p in finite_gt],
                [p[1] for p in finite_gt],
                color=COLORS["accent"],
                linestyle="--",
                marker="s",
                markersize=4,
                linewidth=2.0,
                label=r"$G/T$ (dB/K)",
            )
            ax1_r.set_ylabel(r"$G/T$ (dB/K)", color=COLORS["accent"])
        all_lines = l1 + l2
        leg = ax1.legend(all_lines, [ln.get_label() for ln in all_lines], loc="best", fontsize=8.0, frameon=True)
        leg.get_frame().set_facecolor(COLORS["bg_card"])
        leg.get_frame().set_edgecolor(COLORS["border_strong"])
        for t in leg.get_texts():
            t.set_color(COLORS["text_primary"])
        ax1.set_title(L("Rain-Fade Noise Temp & G/T Degradation", "Επίδραση Βροχής σε TA,eff & G/T"))

        finite_margin = [(r, m) for r, m in zip(rain_vals, margin_vals) if math.isfinite(m)]
        finite_snr = [(r, s) for r, s in zip(rain_vals, snr_vals) if math.isfinite(s)]
        has_ax2_legend = False
        if analysis.link_budget is not None and finite_margin:
            ax2.plot(
                [p[0] for p in finite_margin],
                [p[1] for p in finite_margin],
                color=COLORS["ok"],
                marker="o",
                markersize=4,
                linewidth=2.2,
                label=L("Link Margin (dB)", "Περιθώριο Ζεύξης (dB)"),
            )
            ax2.axhline(0.0, color=COLORS["error"], linestyle=":", linewidth=1.3, label=L("0 dB Closure Threshold", "Κατώφλι Κλεισίματος 0 dB"))
            ax2.set_ylabel(L("Link Margin (dB)", "Περιθώριο Ζεύξης (dB)"))
            ax2.set_title(L("Downlink Margin vs. Rain Fade", "Περιθώριο Ζεύξης συναρτήσει Βροχής"))
            has_ax2_legend = True
        elif finite_snr:
            ax2.plot(
                [p[0] for p in finite_snr],
                [p[1] for p in finite_snr],
                color=COLORS["info"],
                marker="o",
                markersize=4,
                linewidth=2.2,
                label=r"$\mathrm{SNR}_{\mathrm{out}}$ (dB)",
            )
            ax2.set_ylabel(r"$\mathrm{SNR}_{\mathrm{out}}$ (dB)")
            ax2.set_title(L("Output SNR vs. Rain Fade", "SNR Εξόδου συναρτήσει Βροχής"))
            has_ax2_legend = True
        else:
            ax2.set_ylabel(r"$\mathrm{SNR}_{\mathrm{out}}$ (dB)")
            ax2.set_title(L("Output SNR vs. Rain Fade", "SNR Εξόδου συναρτήσει Βροχής"))
            ax2.text(
                0.5,
                0.5,
                r"$\mathrm{SNR} = +\infty\ \mathrm{dB}$"
                + "\n"
                + L("(0 K noiseless)", "(Αθόρυβο 0 K)"),
                ha="center",
                va="center",
                fontsize=9.5,
                color=COLORS["accent"],
                transform=ax2.transAxes,
            )
        ax2.set_xlabel(L("Rain Attenuation $A_{\\mathrm{rain}}$ (dB)", "Εξασθένηση Βροχής $A_{\\mathrm{rain}}$ (dB)"))
        if has_ax2_legend:
            self._style_legend(ax2, loc="best")

    # ------------------------------------------------------------------
    # View 6: RF / Image / LO / IF Frequency Plan & BPF Passband Mask
    # ------------------------------------------------------------------

    def _plot_frequency_plan(
        self,
        topology: Optional[ReceiverTopology],
        analysis: ChainAnalysisResult,
    ) -> None:
        if topology is None:
            self._draw_centered_message(L("No active topology.", "Δεν υπάρχει ενεργή τοπολογία."))
            return

        chain = topology.ordered_signal_chain(include_disabled=False)
        bpfs = [b for b in chain if isinstance(b, BandPassFilterBlock)]
        freqs_to_scale: list[float] = [analysis.rf_freq_hz, analysis.final_freq_hz]
        lo_freqs: list[tuple[str, float]] = []
        img_freqs: list[tuple[str, float]] = []
        if_freqs: list[tuple[str, float]] = []

        for st in analysis.stages:
            if st.output_freq_hz is not None:
                freqs_to_scale.append(st.output_freq_hz)
                if st.block_type in (BlockType.MIXER, BlockType.LNB):
                    if_freqs.append((st.block_name, st.output_freq_hz))
            if st.lo_freq_hz is not None:
                freqs_to_scale.append(st.lo_freq_hz)
                lo_freqs.append((st.block_name, st.lo_freq_hz))
            if st.image_freq_hz is not None:
                freqs_to_scale.append(st.image_freq_hz)
                img_freqs.append((st.block_name, st.image_freq_hz))
        for bpf in bpfs:
            freqs_to_scale.append(bpf.center_freq_hz + 0.5 * bpf.bandwidth_hz)

        max_f = max((f for f in freqs_to_scale if math.isfinite(f) and f > 0.0), default=1e9)
        if max_f >= 1e9:
            scale, unit_lbl = 1e9, "GHz"
        elif max_f >= 1e6:
            scale, unit_lbl = 1e6, "MHz"
        else:
            scale, unit_lbl = 1e3, "kHz"

        ax = self.figure.add_subplot(111)
        self._style_axes(ax)

        # Shaded BPF passbands
        for idx, bpf in enumerate(bpfs):
            fc = bpf.center_freq_hz / scale
            half_bw = 0.5 * bpf.bandwidth_hz / scale
            ax.axvspan(
                fc - half_bw,
                fc + half_bw,
                color=COLORS["info"],
                alpha=0.16,
                label=f"{bpf.name} ({format_frequency(bpf.center_freq_hz)}, rej={bpf.image_rejection_db:.0f} dB)" if idx < 3 else None,
            )

        # Spectral stems
        rf_u = analysis.rf_freq_hz / scale
        ax.vlines(rf_u, 0.0, 1.0, colors=COLORS["accent"], linewidth=3.0, label=f"RF: {format_frequency(analysis.rf_freq_hz)}")
        ax.scatter([rf_u], [1.0], color=COLORS["accent"], s=45, zorder=5)

        for idx, (name, f_hz) in enumerate(if_freqs):
            f_u = f_hz / scale
            lbl = f"IF ({name}): {format_frequency(f_hz)}" if idx < 3 else None
            ax.vlines(f_u, 0.0, 0.85, colors=COLORS["ok"], linewidth=2.6, label=lbl)
            ax.scatter([f_u], [0.85], color=COLORS["ok"], s=40, zorder=5)

        for idx, (name, f_hz) in enumerate(lo_freqs):
            f_u = f_hz / scale
            lbl = f"LO ({name}): {format_frequency(f_hz)}" if idx < 3 else None
            ax.vlines(f_u, 0.0, 0.92, colors=COLORS["warning"], linestyles="--", linewidth=2.0, label=lbl)

        for idx, (name, f_hz) in enumerate(img_freqs):
            f_u = f_hz / scale
            lbl = f"{L('Image', 'Είδωλο')} ({name}): {format_frequency(f_hz)}" if idx < 3 else None
            ax.vlines(f_u, 0.0, 0.72, colors=COLORS["error"], linestyles=":", linewidth=2.2, label=lbl)
            ax.scatter([f_u], [0.72], color=COLORS["error"], marker="x", s=48, zorder=5)

        ax.set_ylim(0.0, 1.18)
        ax.set_xlim(left=0.0)
        ax.set_xlabel(L(f"Frequency ({unit_lbl})", f"Συχνότητα ({unit_lbl})"))
        ax.set_ylabel(L("Relative Level", "Σχετικό Επίπεδο"))
        ax.set_yticks([])
        ax.set_title(
            L(
                "Receiver RF / Image / LO / IF Frequency Plan & BPF Selectivity",
                "Πλάνο Συχνοτήτων RF / Ειδώλου / LO / IF & Επιλεκτικότητα BPF",
            )
        )
        # Exoteriko dexi legend (bbox_to_anchor) gia na min kryvontai oi kathetes grammes
        # RF/IF/LO/Image kai ta shaded passbands mesa sto diagramma.
        self._style_legend(
            ax,
            loc="upper left",
            bbox_to_anchor=(1.01, 1.0),
            borderaxespad=0.0,
        )
