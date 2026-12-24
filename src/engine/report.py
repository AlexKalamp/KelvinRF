"""Pure-Python academic HTML lab report generator for receiver simulations."""

from __future__ import annotations

import base64
from datetime import datetime
import html
import math
from pathlib import Path
from typing import Optional, Sequence

from src.i18n import L, block_label, translate_architecture

from .calculator import ChainAnalysisResult
from .constants import format_frequency
from .models import ReceiverTopology
from .validator import Severity, ValidationReport


# Pure-Python report builder: den xreiazetai Qt widgets h live Matplotlib windows.
# Opia grafhmata/exiswseis pairnontai ws pre-rendered PNG bytes kai enswmatwnontai
# inline ws base64 data URIs gia 100% self-contained single-file HTML/PDF export.
def _esc(value: object) -> str:
    """Escape text safely for HTML insertion."""
    # quote=True prostateyei kai ta HTML attributes (p.x. title/alt) apo user-defined onomata blocks.
    return html.escape(str(value), quote=True)


def _fmt(val: Optional[float], decimals: int = 2, signed: bool = False) -> str:
    """Format a scalar metric cleanly with unicode infinity symbols."""
    if val is None:
        return "—"
    if math.isnan(val):
        return "NaN"
    if math.isinf(val):
        if val < 0.0:
            return "-∞"
        return "+∞" if signed else "∞"
    spec = f"+.{decimals}f" if signed else f".{decimals}f"
    return format(val, spec)


def _png_data_uri(png_bytes: bytes) -> str:
    """Encode raw PNG bytes into a standalone data URI."""
    # Epitrepontai exports xwris exwterikous fakelous eikonwn (single portable file).
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _stage_type_label(raw_value: str) -> str:
    return block_label(raw_value)


def _build_kpi_rows(analysis: ChainAnalysisResult) -> list[tuple[str, str, str, str]]:
    """Return 8 (title_html, primary_value, subtitle_html, accent_hex) KPI entries."""
    return [
        (
            L(
                "Composite Noise Temp (T<sub>comp</sub>)",
                "Σύνθετη Θερμοκρασία Θορύβου (T<sub>comp</sub>)",
            ),
            f"{_fmt(analysis.t_comp_k)} K",
            f"F<sub>comp</sub> = {_fmt(analysis.f_comp_linear, 4)}",
            "#0284C7",
        ),
        (
            L(
                "Composite Noise Figure (NF<sub>comp</sub>)",
                "Σύνθετος Δείκτης Θορύβου (NF<sub>comp</sub>)",
            ),
            f"{_fmt(analysis.nf_comp_db)} dB",
            L("Cascaded RF → IF Noise Figure", "Αλυσιδωτός Δείκτης Θορύβου RF → IF"),
            "#0EA5E9",
        ),
        (
            L(
                "System Noise Temp (T<sub>sys</sub>)",
                "Θερμοκρασία Θορύβου Συστήματος (T<sub>sys</sub>)",
            ),
            f"{_fmt(analysis.t_sys_k)} K",
            f"T<sub>A,eff</sub> = {_fmt(analysis.antenna_temp_k)} K + T<sub>comp</sub> = {_fmt(analysis.t_comp_k)} K",
            "#059669",
        ),
        (
            L("Figure of Merit (G/T)", "Δείκτης Αξίας (G/T)"),
            f"{_fmt(analysis.g_over_t_db_k)} dB/K",
            L(
                f"Antenna Gain G<sub>rx,eff</sub> = {_fmt(analysis.antenna_gain_dbi)} dBi",
                f"Κέρδος Κεραίας G<sub>rx,eff</sub> = {_fmt(analysis.antenna_gain_dbi)} dBi",
            ),
            "#7C3AED",
        ),
        (
            L(
                "Noise Spectral Density (N<sub>0</sub>)",
                "Φασματική Πυκνότητα Θορύβου (N<sub>0</sub>)",
            ),
            f"{_fmt(analysis.n0_output_dbw_per_hz)} dBW/Hz",
            L(
                f"Input N<sub>0</sub> = {_fmt(analysis.n0_input_dbw_per_hz)} dBW/Hz",
                f"Είσοδος N<sub>0</sub> = {_fmt(analysis.n0_input_dbw_per_hz)} dBW/Hz",
            ),
            "#D97706",
        ),
        (
            L("Total Noise Power (N<sub>out</sub>)", "Συνολική Ισχύς Θορύβου (N<sub>out</sub>)"),
            f"{_fmt(analysis.noise_out_dbw)} dBW",
            L(
                f"In = {_fmt(analysis.noise_in_dbw)} dBW | Out = {_fmt(analysis.noise_out_dbm)} dBm",
                f"Είσ. = {_fmt(analysis.noise_in_dbw)} dBW | Έξ. = {_fmt(analysis.noise_out_dbm)} dBm",
            ),
            "#D97706",
        ),
        (
            L("Output SNR &amp; Chain ΔSNR", "SNR Εξόδου &amp; ΔSNR Αλυσίδας"),
            f"{_fmt(analysis.snr_out_db)} dB",
            f"SNR<sub>in</sub> = {_fmt(analysis.snr_in_db)} dB | ΔSNR = {_fmt(analysis.delta_snr_chain_db, signed=True)} dB",
            "#059669" if analysis.snr_out_db >= 10.0 else "#D97706",
        ),
        (
            L("Total Chain Gain / Loss", "Συνολική Απολαβή / Απώλεια"),
            f"{_fmt(analysis.total_gain_db, signed=True)} dB",
            (
                f"{L('Ohmic:', 'Ωμ.:')} {_fmt(analysis.total_ohmic_gain_db, signed=True)} − "
                f"L<sub>pol</sub> {_fmt(analysis.total_pol_loss_db)} dB | "
                f"S<sub>out</sub> = {_fmt(analysis.signal_out_dbw)} dBW"
                if analysis.total_pol_loss_db > 1e-6
                else f"S<sub>out</sub> = {_fmt(analysis.signal_out_dbw)} dBW | C/N<sub>0</sub> = {_fmt(analysis.c_n0_out_db_hz)} dB-Hz"
            ),
            "#2563EB",
        ),
    ]


def _build_lna_table_html(analysis: ChainAnalysisResult) -> str:
    comp = analysis.lna_comparison
    if comp is None:
        return ""
    rows = [
        (L("Composite Noise Temp (T<sub>comp</sub>)", "Σύνθετη Θερμοκρασία Θορύβου (T<sub>comp</sub>)"), _fmt(comp.with_lna_t_comp_k), _fmt(comp.without_lna_t_comp_k), _fmt(comp.with_lna_t_comp_k - comp.without_lna_t_comp_k, signed=True), "K"),
        (L("System Noise Temp (T<sub>sys</sub>)", "Θερμοκρασία Θορύβου Συστήματος (T<sub>sys</sub>)"), _fmt(comp.with_lna_t_sys_k), _fmt(comp.without_lna_t_sys_k), _fmt(comp.delta_tsys_k, signed=True), "K"),
        (L("Composite Noise Figure (NF<sub>comp</sub>)", "Σύνθετος Δείκτης Θορύβου (NF<sub>comp</sub>)"), _fmt(comp.with_lna_nf_comp_db), _fmt(comp.without_lna_nf_comp_db), _fmt(comp.delta_nf_db, signed=True), "dB"),
        (L("Output SNR (SNR<sub>out</sub>)", "SNR Εξόδου (SNR<sub>out</sub>)"), _fmt(comp.with_lna_snr_out_db), _fmt(comp.without_lna_snr_out_db), _fmt(comp.delta_snr_lna_db, signed=True), "dB"),
        (L("Figure of Merit (G/T)", "Δείκτης Αξίας (G/T)"), _fmt(comp.with_lna_g_over_t_db_k), _fmt(comp.without_lna_g_over_t_db_k), _fmt(comp.delta_g_over_t_db, signed=True), "dB/K"),
    ]
    row_html = "\n".join(
        f"<tr><td>{metric}</td><td class='num'>{_esc(w)}</td><td class='num'>{_esc(wo)}</td>"
        f"<td class='num'><strong>{_esc(delta)}</strong></td><td>{_esc(unit)}</td></tr>"
        for metric, w, wo, delta, unit in rows
    )
    return f"""
    <h2>{L("With-LNA vs. Without-LNA Impact", "Σύγκριση Με LNA vs. Χωρίς LNA")}</h2>
    <table class="data-table">
      <thead>
        <tr>
          <th>{L("Metric", "Μέγεθος")}</th>
          <th class="num">{L("With LNA", "Με LNA")}</th>
          <th class="num">{L("Without LNA", "Χωρίς LNA")}</th>
          <th class="num">{L("Delta (With - Without)", "Διαφορά (Με - Χωρίς)")}</th>
          <th>{L("Unit", "Μονάδα")}</th>
        </tr>
      </thead>
      <tbody>
        {row_html}
      </tbody>
    </table>
    """


def _build_stage_table_html(analysis: ChainAnalysisResult, compact_pdf: bool = False) -> str:
    headers = [
        "#",
        L("Stage", "Βαθμίδα"),
        L("Block Type", "Τύπος Μπλοκ"),
        L("Gain (dB)", "Κέρδος (dB)"),
        L("Noise Temp (K)", "Θερμ. Θορύβου (K)"),
        L("Noise Fig. (dB)", "Δείκτης NF (dB)"),
        L("Upstream Gain (dB)", "Προηγ. Απολαβή (dB)"),
        L("Friis ΔT (K)", "Friis ΔT (K)"),
        L("Noise Share", "Ποσοστό Θορ."),
        L("Cum. Tcomp (K)", "Αθρ. Tcomp (K)"),
        L("Cum. NF (dB)", "Αθρ. NF (dB)"),
        L("Signal Out (dBW)", "Σήμα Έξ. (dBW)"),
        L("Noise Out (dBW)", "Θόρυβος Έξ. (dBW)"),
        L("SNR Out (dB)", "SNR Έξ. (dB)"),
        L("Output Freq", "Συχνότητα Εξ."),
    ]
    th_cells = "".join(
        f"<th{' class=\"num\"' if (i == 0 or i >= 3) else ''}>{_esc(h)}</th>"
        for i, h in enumerate(headers)
    )

    body_rows: list[str] = []
    for st in analysis.stages:
        is_dom = st.noise_contribution_pct > 50.0
        noise_txt = f"★ {st.noise_contribution_pct:.1f}%" if is_dom else f"{st.noise_contribution_pct:.1f}%"
        freq_txt = format_frequency(st.output_freq_hz)
        gain_cell = _fmt(st.stage_gain_db, signed=True)
        if st.stage_pol_loss_db > 1e-6:
            gain_cell = f"{gain_cell} (−{_fmt(st.stage_pol_loss_db)} pol)"
        vals = [
            str(st.stage_index),
            st.block_name,
            _stage_type_label(st.block_type.value),
            gain_cell,
            _fmt(st.stage_noise_temp_k),
            _fmt(st.stage_noise_figure_db),
            _fmt(st.cumulative_gain_before_db, signed=True),
            _fmt(st.input_referred_temp_contribution_k),
            noise_txt,
            _fmt(st.cumulative_t_comp_k),
            _fmt(st.cumulative_nf_comp_db),
            _fmt(st.signal_power_dbw),
            _fmt(st.noise_power_dbw),
            _fmt(st.snr_db),
            freq_txt,
        ]
        td_cells = "".join(
            f"<td{' class=\"num\"' if (i == 0 or i >= 3) else ''}>{_esc(v)}</td>"
            for i, v in enumerate(vals)
        )
        row_cls = " class='dominant-row'" if is_dom else ""
        body_rows.append(f"<tr{row_cls}>{td_cells}</tr>")

    table_cls = "data-table stage-table-pdf" if compact_pdf else "data-table stage-table"
    stage_heading = L("Stage-by-Stage Friis Breakdown", "Αναλυτικός Πίνακας Friis ανά Βαθμίδα")
    table_html = f"""
    <table class="{table_cls}">
      <thead><tr>{th_cells}</tr></thead>
      <tbody>
        {"".join(body_rows)}
      </tbody>
    </table>
    <p class="caption">{L("★ Highlights the dominant input-referred noise contributor (&gt; 50% of Tsys).", "★ Επισημαίνει την κυρίαρχη πηγή θορύβου αναγωγής εισόδου (&gt; 50% της Tsys).")}</p>
    """
    if compact_pdf:
        return f"<h2>{stage_heading}</h2>\n{table_html}"
    return f"<h2>{stage_heading}</h2>\n<div class='table-wrap'>{table_html}</div>"


def _build_linearity_html(analysis: ChainAnalysisResult) -> str:
    lin = analysis.linearity
    if lin is None:
        return ""
    heading = L(
        "Cascaded Linearity &amp; Dynamic Range",
        "Αθροιστική Γραμμικότητα &amp; Δυναμική Περιοχή",
    )
    rows_data = [
        (L("Cascaded IIP<sub>3</sub>", "Αθροιστικό IIP<sub>3</sub>"), f"{_fmt(lin.iip3_dbm, signed=True)} dBm"),
        (L("Cascaded OIP<sub>3</sub>", "Αθροιστικό OIP<sub>3</sub>"), f"{_fmt(lin.oip3_dbm, signed=True)} dBm"),
        (L("Input P<sub>1dB</sub>", "P<sub>1dB</sub> Εισόδου"), f"{_fmt(lin.p1db_in_dbm, signed=True)} dBm"),
        (L("Output P<sub>1dB</sub>", "P<sub>1dB</sub> Εξόδου"), f"{_fmt(lin.p1db_out_dbm, signed=True)} dBm"),
        (L("Minimum Detectable Signal (MDS)", "Ελάχιστο Ανιχνεύσιμο Σήμα (MDS)"), f"{_fmt(lin.mds_dbm, signed=True)} dBm"),
        (L("Spurious-Free Dynamic Range (SFDR)", "Δυναμική Περιοχή SFDR"), f"{_fmt(lin.sfdr_db)} dB"),
        (L("1-dB Compression Margin", "Περιθώριο Συμπίεσης 1 dB"), f"{_fmt(lin.compression_margin_db, signed=True)} dB"),
        (L("Limiting Nonlinear Stage", "Περιοριστική Βαθμίδα"), lin.limiting_stage_name or "—"),
    ]
    rows_html = "".join(
        f"<tr><td>{k_html}</td><td class='num'><strong>{_esc(v)}</strong></td></tr>"
        for k_html, v in rows_data
    )
    return f"""
    <h2>{heading}</h2>
    <table class="data-table">
      <thead><tr><th>{L("Linearity Metric", "Μέγεθος Γραμμικότητας")}</th><th class="num">{L("Value", "Τιμή")}</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
    """


def _build_link_budget_html(analysis: ChainAnalysisResult) -> str:
    lb = analysis.link_budget
    if lb is None:
        return ""
    heading = L("Downlink Link Budget &amp; Margin", "Ισοζύγιο Σύνδεσης Καθόδου &amp; Περιθώριο")
    status_txt = (
        L("LINK CLOSED", "ΣΥΝΔΕΣΗ ΕΠΙΤΥΧΗΣ")
        if lb.is_link_closed
        else L("NEGATIVE MARGIN", "ΑΡΝΗΤΙΚΟ ΠΕΡΙΘΩΡΙΟ")
    )
    rows_data = [
        ("MODCOD", lb.modcod_name),
        ("EIRP", f"{_fmt(lb.eirp_dbw, signed=True)} dBW"),
        (L("Slant Range", "Κεκλιμένη Απόσταση"), f"{_fmt(lb.slant_range_km, 1)} km"),
        ("FSPL", f"{_fmt(lb.fspl_db)} dB"),
        (L("Losses (Atm / Rain / Misc)", "Απώλειες (Ατμ. / Βροχής / Λοιπές)"), f"{_fmt(lb.atm_loss_db)} / {_fmt(lb.rain_fade_db)} / {_fmt(lb.misc_loss_db)} dB"),
        (L("Signal at Antenna Output (S<sub>i</sub>)", "Ισχύς Σήματος Εισόδου (S<sub>i</sub>)"), f"{_fmt(lb.signal_in_dbw, signed=True)} dBW"),
        ("C / N<sub>0</sub>", f"{_fmt(lb.c_n0_db_hz)} dB-Hz"),
        (L("Bit Rate (R<sub>b</sub>)", "Ρυθμός Δεδομένων (R<sub>b</sub>)"), f"{_fmt(lb.bit_rate_bps / 1e6)} Mbps"),
        ("E<sub>b</sub> / N<sub>0</sub>", f"{_fmt(lb.eb_n0_db)} dB"),
        (L("Required E<sub>b</sub> / N<sub>0</sub>", "Απαιτούμενο E<sub>b</sub> / N<sub>0</sub>"), f"{_fmt(lb.required_eb_n0_db)} dB"),
        (L("Link Margin", "Περιθώριο Σύνδεσης"), f"{_fmt(lb.link_margin_db, signed=True)} dB ({status_txt})"),
    ]
    rows_html = "".join(
        f"<tr><td>{k_html}</td><td class='num'><strong>{_esc(v)}</strong></td></tr>"
        for k_html, v in rows_data
    )
    return f"""
    <h2>{heading}</h2>
    <table class="data-table">
      <thead><tr><th>{L("Link Parameter", "Παράμετρος Ζεύξης")}</th><th class="num">{L("Value", "Τιμή")}</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
    """


def _build_diagnostics_html(report: Optional[ValidationReport]) -> str:
    if report is None:
        return ""
    diag_heading = L("Topology &amp; Sanity Diagnostics", "Διαγνωστικά Τοπολογίας &amp; Ορθότητας")
    if not report.issues:
        return f"""
        <h2>{diag_heading}</h2>
        <div class="status-ok">
          {L(
              "<strong>All checks passed (0 issues):</strong> Topology, connectivity, parameters, LNA placement, and frequency conversion checks are clean.",
              "<strong>Όλοι οι έλεγχοι πέρασαν (0 σφάλματα):</strong> Η τοπολογία, οι συνδέσεις, οι παράμετροι, η θέση του LNA και η μετατροπή συχνότητας είναι ορθές.",
          )}
        </div>
        """

    badge_colors = {
        Severity.ERROR: ("#FEE2E2", "#991B1B"),
        Severity.WARNING: ("#FEF3C7", "#92400E"),
        Severity.INFO: ("#E0F2FE", "#075985"),
    }
    sev_names = {
        Severity.ERROR: L("ERROR", "ΣΦΑΛΜΑ"),
        Severity.WARNING: L("WARNING", "ΠΡΟΕΙΔΟΠΟΙΗΣΗ"),
        Severity.INFO: L("INFO", "ΠΛΗΡΟΦΟΡΙΑ"),
    }
    rows: list[str] = []
    for issue in report.issues:
        bg, fg = badge_colors.get(issue.severity, ("#F1F5F9", "#334155"))
        sev_txt = sev_names.get(issue.severity, issue.severity.value.upper())
        detail_parts: list[str] = []
        if issue.location:
            detail_parts.append(
                f"<div style='margin-bottom:2px;color:#475569;'>"
                f"<strong>{L('Location:', 'Θέση:')}</strong> {_esc(issue.location)}</div>"
            )
        detail_parts.append(f"<div>{_esc(issue.message)}</div>")
        if issue.suggestion:
            detail_parts.append(
                f"<div style='margin-top:3px;color:#0F766E;'>"
                f"<strong>{L('Suggested fix:', 'Προτεινόμενη λύση:')}</strong> {_esc(issue.suggestion)}</div>"
            )
        rows.append(
            f"<tr>"
            f"<td><span style='background:{bg};color:{fg};padding:2px 6px;border-radius:4px;font-weight:bold;font-size:10px;'>{_esc(sev_txt)}</span></td>"
            f"<td><code>{_esc(issue.code)}</code></td>"
            f"<td><strong>{_esc(issue.title)}</strong></td>"
            f"<td>{''.join(detail_parts)}</td>"
            f"</tr>"
        )
    return f"""
    <h2>{diag_heading}</h2>
    <table class="data-table">
      <thead>
        <tr>
          <th>{L("Severity", "Επίπεδο")}</th>
          <th>{L("Code", "Κωδικός")}</th>
          <th>{L("Diagnostic", "Διαγνωστικό")}</th>
          <th>{L("Details", "Λεπτομέρειες")}</th>
        </tr>
      </thead>
      <tbody>
        {"".join(rows)}
      </tbody>
    </table>
    """


def _build_equations_appendix_html(
    equation_images: Optional[Sequence[tuple[str, bytes, int, int]]] = None,
    compact_pdf: bool = False,
) -> str:
    if equation_images:
        row_parts: list[str] = []
        # Steno max_w sto compact_pdf gia na mhn kovei tis eikones eksiswsewn h selida A4 tou QPdfWriter.
        max_w = 430 if compact_pdf else 640
        for eq_title, png_bytes, lw, lh in equation_images:
            if lw > max_w and lw > 0:
                draw_w = max_w
                draw_h = max(1, round(lh * max_w / lw))
            else:
                draw_w, draw_h = lw, lh
            img_tag = (
                f"<img src='{_png_data_uri(png_bytes)}' width='{draw_w}' height='{draw_h}' "
                f"alt='{_esc(eq_title)}' style='vertical-align:middle;' />"
            )
            row_parts.append(
                f"<tr><td><strong>{_esc(eq_title)}</strong></td><td>{img_tag}</td></tr>"
            )
        rows = "".join(row_parts)
    else:
        # Headless fallback: an den dothoun Matplotlib PNGs, deixnoume kathares HTML eksiswseis.
        items = [
            (
                L("Boltzmann & Reference Constants", "Σταθερά Boltzmann & Θερμοκρασία Αναφοράς"),
                "k<sub>B</sub> = 1.380649 × 10<sup>−23</sup> J/K (−228.60 dBW/Hz/K), &nbsp; T<sub>0</sub> = 290.0 K",
                "k_B = 1.380649e-23 J/K (-228.60 dBW/Hz/K), T0 = 290.0 K",
            ),
            (
                L("Noise Figure ↔ Equivalent Temp", "Δείκτης Θορύβου NF ↔ Θερμοκρασία Θορύβου Te"),
                "F = 1 + T<sub>e</sub> / T<sub>0</sub>, &nbsp; NF [dB] = 10·log<sub>10</sub>(F), &nbsp; T<sub>e</sub> = T<sub>0</sub>·(10<sup>NF/10</sup> − 1)",
                "F = 1 + T_e / T0, NF [dB] = 10*log10(F), T_e = T0*(10^(NF/10) - 1)",
            ),
            (
                L("Passive Lossy Line (Attenuator)", "Παθητική Γραμμή Απωλειών (Εξασθενητής)"),
                "L = 10<sup>L<sub>dB</sub>/10</sup>, &nbsp; G = 1 / L, &nbsp; T<sub>e</sub> = (L − 1)·T<sub>phys</sub>",
                "L = 10^(L_dB/10), G = 1/L, T_e = (L - 1)*T_phys",
            ),
            (
                L("Friis Composite Noise Temp", "Σύνθετη Θερμοκρασία Θορύβου Friis"),
                "T<sub>comp</sub> = T<sub>e1</sub> + T<sub>e2</sub>/G<sub>1</sub> + T<sub>e3</sub>/(G<sub>1</sub>·G<sub>2</sub>) + …, &nbsp; F<sub>comp</sub> = 1 + T<sub>comp</sub> / T<sub>0</sub>",
                "T_comp = T_e1 + T_e2/G_1 + T_e3/(G_1*G_2) + ..., F_comp = 1 + T_comp/T0",
            ),
            (
                L("System Noise Temp & Figure of Merit", "Θερμοκρασία Θορύβου Συστήματος & G/T"),
                "T<sub>sys</sub> = T<sub>A,eff</sub> + T<sub>comp</sub>, &nbsp; G/T [dB/K] = G<sub>rx,eff</sub> [dBi] − 10·log<sub>10</sub>(T<sub>sys</sub>)",
                "T_sys = T_A,eff + T_comp, G/T [dB/K] = G_rx,eff [dBi] - 10*log10(T_sys)",
            ),
            (
                L("Noise Power & Output SNR", "Ισχύς Θορύβου & SNR Εξόδου"),
                "N<sub>0</sub> = k<sub>B</sub>·T<sub>sys</sub>·G<sub>tot</sub>, &nbsp; N = N<sub>0</sub>·B, &nbsp; SNR<sub>out</sub> = S<sub>out</sub> / N<sub>out</sub>, &nbsp; ΔSNR = SNR<sub>out</sub> − SNR<sub>in</sub>",
                "N0 = k_B*T_sys*G_tot, N = N0*B, SNR_out = S_out/N_out, dSNR = SNR_out - SNR_in",
            ),
            (
                L("Polarization Mismatch & BPF Selectivity", "Ασυμφωνία Πόλωσης & Επιλεκτικότητα BPF"),
                "L<sub>pol</sub> [dB] = −20·log<sub>10</sub>(cos ψ<sub>p</sub>), &nbsp; B<sub>eff</sub> = min(B<sub>ant</sub>, B<sub>BPF</sub>), &nbsp; f<sub>img</sub> = |2·f<sub>LO</sub> − f<sub>in</sub>|",
                "L_pol [dB] = -20*log10(cos psi_p), B_eff = min(B_ant, B_BPF), f_img = |2*f_LO - f_in|",
            ),
        ]
        rows = "".join(
            f"<tr><td><strong>{_esc(name)}</strong></td><td><code title='{_esc(plain)}'>{eq}</code></td></tr>"
            for name, eq, plain in items
        )
    return f"""
    <h2>{L("Applied RF Equations &amp; Physical Constants", "Εφαρμοζόμενες Εξισώσεις RF &amp; Φυσικές Σταθερές")}</h2>
    <table class="data-table">
      <thead><tr><th>{L("Quantity", "Μέγεθος")}</th><th>{L("Formula / Value", "Τύπος / Τιμή")}</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
    """


def build_lab_report_html(
    topology: ReceiverTopology,
    analysis: ChainAnalysisResult,
    report: Optional[ValidationReport] = None,
    *,
    schematic_png_bytes: Optional[bytes] = None,
    chart_images: Optional[Sequence[tuple[str, bytes]]] = None,
    equation_images: Optional[Sequence[tuple[str, bytes, int, int]]] = None,
    app_name: str = "KelvinRF",
    app_version: str = "1.1.5",
    generated_at: Optional[str] = None,
    qt_pdf_mode: bool = False,
) -> str:
    """Generate a self-contained publication-grade HTML receiver lab report.

    When ``qt_pdf_mode=True``, emits CSS2/HTML4-friendly tables and explicit
    image widths tuned for ``QTextDocument.print_(QPdfWriter)``.
    """
    timestamp = generated_at or datetime.now().strftime("%Y-%m-%d %H:%M")
    title_str = L(
        f"{app_name} v{app_version} — Receiver Lab Report: {analysis.topology_name}",
        f"{app_name} v{app_version} — Εργαστηριακή Αναφορά Δέκτη: {analysis.topology_name}",
    )
    arch_disp = translate_architecture(analysis.architecture_type)
    rf_txt = format_frequency(analysis.rf_freq_hz)
    out_txt = format_frequency(analysis.final_freq_hz)
    bw_txt = format_frequency(analysis.bandwidth_hz)
    chain_caption = " → ".join(st.block_name for st in analysis.stages)

    desc_html = (
        f"<p class='subtitle'>{_esc(topology.description)}</p>"
        if topology.description.strip()
        else ""
    )

    kpis = _build_kpi_rows(analysis)

    # Schematic block
    schematic_html = ""
    if schematic_png_bytes:
        img_tag = (
            f"<img src='{_png_data_uri(schematic_png_bytes)}' width='630' />"
            if qt_pdf_mode
            else f"<img class='figure-img' src='{_png_data_uri(schematic_png_bytes)}' alt='{_esc(L('Receiver Schematic', 'Σχηματικό Δέκτη'))}' />"
        )
        schematic_html = f"""
        <h2>{L("Receiver Chain Schematic", "Σχηματικό Διάγραμμα Δέκτη")}</h2>
        <div class="figure-box">
          {img_tag}
          <p class="caption">{L("Active Signal Path:", "Ενεργή Διαδρομή Σήματος:")} {_esc(chain_caption)}</p>
        </div>
        """

    # Charts block
    charts_html = ""
    if chart_images:
        blocks: list[str] = []
        for chart_title, png_bytes in chart_images:
            c_img = (
                f"<img src='{_png_data_uri(png_bytes)}' width='620' />"
                if qt_pdf_mode
                else f"<img class='figure-img' src='{_png_data_uri(png_bytes)}' alt='{_esc(chart_title)}' />"
            )
            blocks.append(
                f"<div class='figure-box'><h3>{_esc(chart_title)}</h3>{c_img}</div>"
            )
        charts_html = f"<h2>{L('Analytics Charts', 'Αναλυτικά Γραφήματα')}</h2>\n{''.join(blocks)}"

    lna_html = _build_lna_table_html(analysis)
    linearity_html = _build_linearity_html(analysis)
    link_budget_html = _build_link_budget_html(analysis)
    stage_html = _build_stage_table_html(analysis, compact_pdf=qt_pdf_mode)
    diag_html = _build_diagnostics_html(report)
    eq_html = _build_equations_appendix_html(
        equation_images=equation_images, compact_pdf=qt_pdf_mode
    )

    if qt_pdf_mode:
        # HTML4 / CSS2 table layout tailored for QTextDocument + QPdfWriter A4 pages
        # O renderer tou Qt QTextDocument agnoei CSS Grid/Flexbox kai media queries,
        # opote xrhsimopoioume klassika HTML tables kai fixed widths gia problhpsimo A4 PDF.
        kpi_rows_html: list[str] = []
        for r in range(0, len(kpis), 4):
            cells = []
            for name_html, val, sub_html, accent in kpis[r : r + 4]:
                cells.append(
                    f"<td width='25%' style='border:1px solid #CBD5E1;border-top:3px solid {accent};"
                    f"background:#F8FAFC;padding:7px;vertical-align:top;'>"
                    f"<div style='font-size:8px;font-weight:bold;color:#475569;'>{name_html}</div>"
                    f"<div style='font-size:13px;font-weight:bold;color:#0F172A;margin:3px 0;'>{_esc(val)}</div>"
                    f"<div style='font-size:8px;color:#64748B;'>{sub_html}</div>"
                    f"</td>"
                )
            kpi_rows_html.append(f"<tr>{''.join(cells)}</tr>")

        return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<title>{_esc(title_str)}</title>
<style>
  body {{ font-family: Helvetica, Arial, sans-serif; color: #0F172A; font-size: 9.5pt; margin: 0; }}
  h1 {{ font-size: 16pt; color: #0F172A; margin: 0 0 4px 0; }}
  h2 {{ font-size: 12pt; color: #0369A1; border-bottom: 1.5px solid #CBD5E1; padding-bottom: 3px; margin-top: 14px; margin-bottom: 8px; }}
  h3 {{ font-size: 10pt; color: #1E293B; margin: 4px 0 6px 0; }}
  .banner {{ background: #F1F5F9; border: 1px solid #CBD5E1; border-left: 4px solid #0284C7; padding: 10px 12px; margin-bottom: 10px; }}
  .subtitle {{ color: #475569; margin: 4px 0 0 0; font-size: 9pt; }}
  .meta-table {{ width: 100%; border-collapse: collapse; margin-top: 6px; font-size: 8.5pt; color: #334155; }}
  .meta-table td {{ padding: 2px 6px 2px 0; }}
  .kpi-table {{ width: 100%; border-collapse: separate; border-spacing: 5px; margin-bottom: 6px; }}
  .data-table {{ width: 100%; border-collapse: collapse; margin-bottom: 8px; font-size: 8pt; }}
  .data-table th {{ background: #E2E8F0; color: #0F172A; border: 1px solid #CBD5E1; padding: 4px 5px; text-align: left; font-weight: bold; }}
  .data-table td {{ border: 1px solid #CBD5E1; padding: 4px 5px; }}
  .stage-table-pdf {{ font-size: 6.5pt; }}
  .stage-table-pdf th, .stage-table-pdf td {{ padding: 3px 3px; }}
  .num {{ text-align: right; font-family: monospace; }}
  .dominant-row {{ background: #FEF3C7; }}
  .figure-box {{ border: 1px solid #CBD5E1; background: #F8FAFC; padding: 8px; margin-bottom: 8px; text-align: center; }}
  .caption {{ font-size: 8pt; color: #475569; margin: 4px 0 0 0; }}
  .status-ok {{ background: #ECFDF5; border: 1px solid #10B981; color: #065F46; padding: 7px 10px; font-size: 9pt; }}
  code {{ font-family: monospace; font-size: 8pt; }}
</style>
</head>
<body>
  <div class="banner">
    <div style="font-size:8.5pt;font-weight:bold;color:#0284C7;">{_esc(app_name)} v{_esc(app_version)} · {L("RF Receiver Noise &amp; Link Margin Lab Report", "Εργαστηριακή Αναφορά Θορύβου &amp; Περιθωρίου Ζεύξης RF")}</div>
    <h1>{_esc(analysis.topology_name)}</h1>
    {desc_html}
    <table class="meta-table">
      <tr>
        <td><strong>{L("Architecture:", "Αρχιτεκτονική:")}</strong> {_esc(arch_disp)}</td>
        <td><strong>{L("Frequency Path:", "Διαδρομή Συχνότητας:")}</strong> {_esc(rf_txt)} → {_esc(out_txt)}</td>
        <td><strong>{L("Bandwidth B:", "Εύρος Ζώνης B:")}</strong> {_esc(bw_txt)}</td>
      </tr>
      <tr>
        <td><strong>{L("Active Stages:", "Ενεργές Βαθμίδες:")}</strong> {len(analysis.stages)}</td>
        <td><strong>{L("Mixers:", "Μίκτες:")}</strong> {analysis.mixer_count}</td>
        <td><strong>{L("Generated:", "Δημιουργία:")}</strong> {_esc(timestamp)}</td>
      </tr>
    </table>
  </div>

  {schematic_html}

  <h2>{L("System Performance Summary", "Σύνοψη Επίδοσης Συστήματος")}</h2>
  <table class="kpi-table">
    {"".join(kpi_rows_html)}
  </table>

  {lna_html}
  {linearity_html}
  {link_budget_html}
  {stage_html}
  {diag_html}
  {charts_html}
  {eq_html}
</body>
</html>
"""

    # Standalone responsive HTML5/CSS3 report for browsers & printing
    # Gia browsers kratame CSS Grid/Flexbox kai @media print (break-inside: avoid) gia katharo print layout.
    kpi_cards_html = "\n".join(
        f"<div class='kpi-card' style='border-top-color:{accent};'>"
        f"<div class='kpi-label'>{name_html}</div>"
        f"<div class='kpi-value'>{_esc(val)}</div>"
        f"<div class='kpi-sub'>{sub_html}</div>"
        f"</div>"
        for name_html, val, sub_html, accent in kpis
    )

    return f"""<!DOCTYPE html>
<html lang="{L('en', 'el')}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{_esc(title_str)}</title>
<style>
  :root {{
    --bg: #ffffff;
    --surface: #f8fafc;
    --border: #cbd5e1;
    --text: #0f172a;
    --muted: #475569;
    --accent: #0284c7;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: #f1f5f9;
    color: var(--text);
    margin: 0;
    padding: 24px 16px;
    line-height: 1.45;
  }}
  .page {{
    max-width: 1120px;
    margin: 0 auto;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 28px 32px;
    box-shadow: 0 4px 18px rgba(15, 23, 42, 0.06);
  }}
  .banner {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 5px solid var(--accent);
    border-radius: 8px;
    padding: 16px 20px;
    margin-bottom: 20px;
  }}
  .brand-tag {{
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.4px;
    color: var(--accent);
    text-transform: uppercase;
    margin-bottom: 4px;
  }}
  h1 {{ margin: 0 0 6px 0; font-size: 22px; }}
  .subtitle {{ margin: 0 0 10px 0; color: var(--muted); font-size: 13px; }}
  .meta-grid {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px 24px;
    font-size: 13px;
    color: #334155;
    margin-top: 8px;
  }}
  h2 {{
    font-size: 15px;
    color: #0369a1;
    border-bottom: 2px solid #e2e8f0;
    padding-bottom: 5px;
    margin: 24px 0 12px 0;
  }}
  h3 {{ font-size: 13.5px; color: #1e293b; margin: 0 0 10px 0; text-align: left; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 10px;
  }}
  @media (max-width: 860px) {{
    .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  .kpi-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 3px solid var(--accent);
    border-radius: 7px;
    padding: 10px 12px;
  }}
  .kpi-label {{ font-size: 10.5px; font-weight: 700; color: var(--muted); }}
  .kpi-value {{ font-size: 17px; font-weight: 700; margin: 4px 0; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
  .kpi-sub {{ font-size: 11px; color: #64748b; }}
  .table-wrap {{ overflow-x: auto; }}
  .data-table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 8px; }}
  .stage-table {{ font-size: 11px; }}
  .data-table th {{
    background: #e2e8f0;
    color: var(--text);
    border: 1px solid var(--border);
    padding: 6px 8px;
    text-align: left;
    font-weight: 700;
    white-space: nowrap;
  }}
  .data-table td {{ border: 1px solid var(--border); padding: 6px 8px; }}
  .data-table th.num, .data-table td.num {{
    text-align: right;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    white-space: nowrap;
  }}
  .dominant-row {{ background: #fef3c7; font-weight: 600; }}
  .figure-box {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
    margin-bottom: 14px;
    text-align: center;
  }}
  .figure-img {{ max-width: 100%; height: auto; border-radius: 6px; }}
  .caption {{ font-size: 11.5px; color: var(--muted); margin: 6px 0 0 0; }}
  .status-ok {{
    background: #ecfdf5;
    border: 1px solid #10b981;
    color: #065f46;
    border-radius: 6px;
    padding: 10px 14px;
    font-size: 13px;
  }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11.5px; }}
  @media print {{
    body {{ background: #ffffff; padding: 0; }}
    .page {{ border: none; box-shadow: none; padding: 0; max-width: 100%; }}
    .figure-box, .kpi-card {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
  <div class="page">
    <div class="banner">
      <div class="brand-tag">{_esc(app_name)} v{_esc(app_version)} · {L("RF Receiver Noise &amp; Link Margin Lab Report", "Εργαστηριακή Αναφορά Θορύβου &amp; Περιθωρίου Ζεύξης RF")}</div>
      <h1>{_esc(analysis.topology_name)}</h1>
      {desc_html}
      <div class="meta-grid">
        <span><strong>{L("Architecture:", "Αρχιτεκτονική:")}</strong> {_esc(arch_disp)}</span>
        <span><strong>{L("Frequency Path:", "Διαδρομή Συχνότητας:")}</strong> {_esc(rf_txt)} → {_esc(out_txt)}</span>
        <span><strong>{L("Bandwidth B:", "Εύρος Ζώνης B:")}</strong> {_esc(bw_txt)}</span>
        <span><strong>{L("Active Stages:", "Ενεργές Βαθμίδες:")}</strong> {len(analysis.stages)}</span>
        <span><strong>{L("Mixers:", "Μίκτες:")}</strong> {analysis.mixer_count}</span>
        <span><strong>{L("Generated:", "Δημιουργία:")}</strong> {_esc(timestamp)}</span>
      </div>
    </div>

    {schematic_html}

    <h2>{L("System Performance Summary", "Σύνοψη Επίδοσης Συστήματος")}</h2>
    <div class="kpi-grid">
      {kpi_cards_html}
    </div>

    {lna_html}
    {linearity_html}
    {link_budget_html}
    {stage_html}
    {diag_html}
    {charts_html}
    {eq_html}
  </div>
</body>
</html>
"""


def export_lab_report_html(
    path: str | Path,
    topology: ReceiverTopology,
    analysis: ChainAnalysisResult,
    report: Optional[ValidationReport] = None,
    *,
    schematic_png_bytes: Optional[bytes] = None,
    chart_images: Optional[Sequence[tuple[str, bytes]]] = None,
    equation_images: Optional[Sequence[tuple[str, bytes, int, int]]] = None,
    app_name: str = "KelvinRF",
    app_version: str = "1.1.5",
    generated_at: Optional[str] = None,
) -> Path:
    """Render and save a standalone HTML lab report to disk."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    html_text = build_lab_report_html(
        topology,
        analysis,
        report,
        schematic_png_bytes=schematic_png_bytes,
        chart_images=chart_images,
        equation_images=equation_images,
        app_name=app_name,
        app_version=app_version,
        generated_at=generated_at,
        qt_pdf_mode=False,
    )
    target.write_text(html_text, encoding="utf-8")
    return target
