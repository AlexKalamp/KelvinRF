"""Platform-independent 300 DPI vector A4 PDF lab report renderer using QPdfWriter + QPainter."""

from __future__ import annotations

from dataclasses import dataclass
import html
from pathlib import Path
import re
from typing import Optional, Sequence

from PySide6.QtCore import QBuffer, QIODevice, QMarginsF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
)

from src.engine.calculator import ChainAnalysisResult
from src.engine.constants import format_frequency
from src.engine.models import ReceiverTopology
from src.engine.report import _build_kpi_rows, _fmt, _stage_type_label
from src.engine.validator import Severity, ValidationReport
from src.gui.theme import get_mono_font_family, get_ui_font_family
from src.i18n import L, translate_architecture

# ---------------------------------------------------------------------------
# Color palette (clean light-paper print theme)
# ---------------------------------------------------------------------------
_INK = "#0F172A"
_INK_SEC = "#334155"
_MUTED = "#475569"
_FAINT = "#64748B"
_ACCENT = "#0284C7"
_ACCENT_DARK = "#0369A1"
_BORDER = "#CBD5E1"
_RULE_LIGHT = "#E2E8F0"
_SURFACE = "#F8FAFC"
_HEADER_BG = "#E2E8F0"
_ZEBRA_BG = "#F8FAFC"
_WHITE = "#FFFFFF"
_DOM_BG = "#FEF3C7"
_DOM_FG = "#92400E"
_OK_BG = "#ECFDF5"
_OK_BORDER = "#10B981"
_OK_ACCENT = "#059669"
_OK_FG = "#065F46"
_ERR_BG = "#FEE2E2"
_ERR_FG = "#991B1B"
_WARN_BG = "#FEF3C7"
_WARN_FG = "#92400E"
_INFO_BG = "#E0F2FE"
_INFO_FG = "#075985"
_TEAL_FG = "#0F766E"

_SCRIPT_TAG_RE = re.compile(r"(</?(?:sub|sup)>)", re.IGNORECASE)
_WS_SPLIT_RE = re.compile(r"(\s+)")


@dataclass(frozen=True)
class _ScriptRun:
    text: str
    mode: str  # "normal", "sub", "sup"


@dataclass(frozen=True)
class _RichLayout:
    lines: list[list[_ScriptRun]]
    line_height_pt: float
    ascent_pt: float
    total_height_pt: float


def _parse_script_runs(rich_text: str) -> list[_ScriptRun]:
    """Parse lightweight inline HTML with <sub>/<sup> tags and entities into runs."""
    runs: list[_ScriptRun] = []
    mode = "normal"
    for part in _SCRIPT_TAG_RE.split(rich_text):
        if not part:
            continue
        low = part.lower()
        if low == "<sub>":
            mode = "sub"
        elif low == "<sup>":
            mode = "sup"
        elif low in ("</sub>", "</sup>"):
            mode = "normal"
        else:
            unesc = html.unescape(part)
            if unesc:
                runs.append(_ScriptRun(unesc, mode))
    return runs


def _group_atomic_tokens(runs: Sequence[_ScriptRun]) -> list[list[_ScriptRun]]:
    """Group consecutive non-whitespace runs so tokens like T_sys or numbers never split."""
    tokens: list[list[_ScriptRun]] = []
    current: list[_ScriptRun] = []
    for run in runs:
        # Preserve explicit newlines as standalone sentinel tokens
        nl_parts = run.text.split("\n")
        for nl_idx, nl_chunk in enumerate(nl_parts):
            if nl_idx > 0:
                if current:
                    tokens.append(current)
                    current = []
                tokens.append([_ScriptRun("\n", "normal")])
            for piece in _WS_SPLIT_RE.split(nl_chunk):
                if not piece:
                    continue
                if piece.isspace():
                    if current:
                        tokens.append(current)
                        current = []
                    tokens.append([_ScriptRun(" ", "normal")])
                else:
                    current.append(_ScriptRun(piece, run.mode))
    if current:
        tokens.append(current)
    return tokens


def _merge_adjacent_runs(runs: Sequence[_ScriptRun]) -> list[_ScriptRun]:
    merged: list[_ScriptRun] = []
    for r in runs:
        if merged and merged[-1].mode == r.mode:
            merged[-1] = _ScriptRun(merged[-1].text + r.text, r.mode)
        else:
            merged.append(r)
    return merged


def _split_oversized_token(
    token: Sequence[_ScriptRun],
    max_w_pt: float,
    measure_fn,
) -> list[list[_ScriptRun]]:
    """Fallback character-level split only when a single unspaced token exceeds max_w_pt."""
    chunks: list[list[_ScriptRun]] = []
    cur: list[_ScriptRun] = []
    cur_w = 0.0
    for run in token:
        for ch in run.text:
            cw = measure_fn(ch, run.mode)
            if cur and cur_w + cw > max_w_pt:
                chunks.append(_merge_adjacent_runs(cur))
                cur = [_ScriptRun(ch, run.mode)]
                cur_w = cw
            else:
                cur.append(_ScriptRun(ch, run.mode))
                cur_w += cw
    if cur:
        chunks.append(_merge_adjacent_runs(cur))
    return chunks


class _PdfReportCanvas:
    """Two-pass 300 DPI QPdfWriter/QPainter vector report builder."""

    MARGIN_X = 42.0
    HEADER_TOP = 18.0
    CONTENT_TOP_P1 = 34.0
    CONTENT_TOP_NEXT = 46.0
    FOOTER_BOTTOM_OFFSET = 44.0

    def __init__(
        self,
        writer: QPdfWriter,
        painter: QPainter,
        *,
        topology: ReceiverTopology,
        analysis: ChainAnalysisResult,
        report: Optional[ValidationReport],
        schematic_png_bytes: Optional[bytes],
        chart_images: Optional[Sequence[tuple[str, bytes]]],
        equation_images: Optional[Sequence[tuple[str, bytes, int, int]]],
        app_name: str,
        app_version: str,
        timestamp: str,
        total_pages: Optional[int],
    ) -> None:
        self.writer = writer
        self.painter = painter
        self.topology = topology
        self.analysis = analysis
        self.report = report
        self.schematic_img = (
            self._decode_image(schematic_png_bytes) if schematic_png_bytes else None
        )
        self.chart_items: list[tuple[str, QImage]] = []
        if chart_images:
            for c_title, c_bytes in chart_images:
                img = self._decode_image(c_bytes)
                if img is not None:
                    self.chart_items.append((c_title, img))
        self.equation_images = equation_images
        self.app_name = app_name
        self.app_version = app_version
        self.timestamp = timestamp
        self.total_pages = total_pages

        # Exact 300 DPI point -> device-pixel factor (NO painter.scale!)
        self.scale = float(writer.logicalDpiX()) / 72.0
        self.page_w = float(writer.width()) / self.scale
        self.page_h = float(writer.height()) / self.scale
        self.content_w = self.page_w - 2.0 * self.MARGIN_X
        self.content_bottom = self.page_h - self.FOOTER_BOTTOM_OFFSET

        self.ui_font_family = get_ui_font_family()
        self.mono_font_family = get_mono_font_family()

        self.page_num = 1
        self.y = self.CONTENT_TOP_P1

        self.painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self._draw_footer()

    @staticmethod
    def _decode_image(raw: bytes) -> Optional[QImage]:
        img = QImage.fromData(raw, "PNG")
        return None if img.isNull() else img

    def px(self, pt_val: float) -> float:
        return pt_val * self.scale

    def make_font(
        self,
        size_pt: float,
        *,
        bold: bool = False,
        italic: bool = False,
        mono: bool = False,
    ) -> QFont:
        f = QFont(self.mono_font_family if mono else self.ui_font_family)
        f.setPointSizeF(size_pt)
        f.setBold(bold)
        f.setItalic(italic)
        return f

    def fm(self, font: QFont) -> QFontMetricsF:
        return QFontMetricsF(font, self.writer)

    def _font_metrics_pair(
        self, base_font: QFont
    ) -> tuple[QFont, QFontMetricsF, QFont, QFontMetricsF]:
        script_font = QFont(base_font)
        script_font.setPointSizeF(max(4.5, base_font.pointSizeF() * 0.72))
        return base_font, self.fm(base_font), script_font, self.fm(script_font)

    def layout_rich_text(
        self,
        rich_text: str,
        max_w_pt: float,
        base_font: QFont,
        *,
        line_spacing: float = 1.20,
    ) -> _RichLayout:
        _, base_fm, _, script_fm = self._font_metrics_pair(base_font)
        base_h_pt = base_fm.height() / self.scale
        ascent_pt = base_fm.ascent() / self.scale
        line_h_pt = base_h_pt * line_spacing

        def measure_piece(text: str, mode: str) -> float:
            fm_obj = base_fm if mode == "normal" else script_fm
            return fm_obj.horizontalAdvance(text) / self.scale

        def runs_width(runs: Sequence[_ScriptRun]) -> float:
            return sum(measure_piece(r.text, r.mode) for r in runs)

        parsed = _parse_script_runs(rich_text)
        tokens = _group_atomic_tokens(parsed)

        lines: list[list[_ScriptRun]] = []
        cur_line: list[_ScriptRun] = []
        cur_w = 0.0
        eff_max_w = max(8.0, max_w_pt)

        def flush_line() -> None:
            nonlocal cur_line, cur_w
            # Trim trailing whitespace-only run
            while cur_line and cur_line[-1].mode == "normal" and cur_line[-1].text.isspace():
                cur_line.pop()
            lines.append(_merge_adjacent_runs(cur_line))
            cur_line = []
            cur_w = 0.0

        for tok in tokens:
            if len(tok) == 1 and tok[0].text == "\n":
                flush_line()
                continue
            is_space = len(tok) == 1 and tok[0].mode == "normal" and tok[0].text.isspace()
            if is_space and not cur_line:
                continue
            tok_w = runs_width(tok)
            if cur_line and not is_space and cur_w + tok_w > eff_max_w + 0.05:
                flush_line()
            if is_space:
                if cur_line and cur_w + tok_w <= eff_max_w + 0.05:
                    cur_line.extend(tok)
                    cur_w += tok_w
                elif cur_line:
                    flush_line()
                continue
            if not cur_line and tok_w > eff_max_w + 0.05:
                pieces = _split_oversized_token(tok, eff_max_w, measure_piece)
                for p_idx, chunk in enumerate(pieces):
                    if p_idx < len(pieces) - 1:
                        lines.append(chunk)
                    else:
                        cur_line = list(chunk)
                        cur_w = runs_width(cur_line)
            else:
                cur_line.extend(tok)
                cur_w += tok_w

        if cur_line or not lines:
            flush_line()

        total_h = max(base_h_pt, (len(lines) - 1) * line_h_pt + base_h_pt)
        return _RichLayout(lines, line_h_pt, ascent_pt, total_h)

    def draw_rich_layout(
        self,
        layout: _RichLayout,
        x_pt: float,
        y_pt: float,
        w_pt: float,
        base_font: QFont,
        color_hex: str,
        *,
        align: str = "left",
        valign: str = "top",
        box_h_pt: Optional[float] = None,
    ) -> None:
        base_f, base_fm, script_f, script_fm = self._font_metrics_pair(base_font)
        base_h_pt = base_fm.height() / self.scale
        sub_offset_pt = 0.22 * base_h_pt
        sup_offset_pt = -0.26 * base_h_pt

        y_start = y_pt
        if valign == "middle" and box_h_pt is not None:
            y_start = y_pt + max(0.0, (box_h_pt - layout.total_height_pt) / 2.0)

        self.painter.setPen(QColor(color_hex))

        for line_idx, line_runs in enumerate(layout.lines):
            line_w_pt = 0.0
            for r in line_runs:
                fm_obj = base_fm if r.mode == "normal" else script_fm
                line_w_pt += fm_obj.horizontalAdvance(r.text) / self.scale

            if align == "right":
                cursor_x = x_pt + max(0.0, w_pt - line_w_pt)
            elif align == "center":
                cursor_x = x_pt + max(0.0, (w_pt - line_w_pt) / 2.0)
            else:
                cursor_x = x_pt

            baseline_pt = y_start + line_idx * layout.line_height_pt + layout.ascent_pt
            for r in line_runs:
                if r.mode == "sub":
                    self.painter.setFont(script_f)
                    dy = sub_offset_pt
                    adv = script_fm.horizontalAdvance(r.text) / self.scale
                elif r.mode == "sup":
                    self.painter.setFont(script_f)
                    dy = sup_offset_pt
                    adv = script_fm.horizontalAdvance(r.text) / self.scale
                else:
                    self.painter.setFont(base_f)
                    dy = 0.0
                    adv = base_fm.horizontalAdvance(r.text) / self.scale
                self.painter.drawText(QPointF(self.px(cursor_x), self.px(baseline_pt + dy)), r.text)
                cursor_x += adv

    def draw_rich_box(
        self,
        rich_text: str,
        x_pt: float,
        y_pt: float,
        w_pt: float,
        base_font: QFont,
        color_hex: str,
        *,
        align: str = "left",
        valign: str = "top",
        box_h_pt: Optional[float] = None,
        line_spacing: float = 1.20,
    ) -> float:
        layout = self.layout_rich_text(
            rich_text, w_pt, base_font, line_spacing=line_spacing
        )
        self.draw_rich_layout(
            layout,
            x_pt,
            y_pt,
            w_pt,
            base_font,
            color_hex,
            align=align,
            valign=valign,
            box_h_pt=box_h_pt,
        )
        return layout.total_height_pt

    def fill_round_rect(
        self,
        x_pt: float,
        y_pt: float,
        w_pt: float,
        h_pt: float,
        radius_pt: float,
        fill_hex: Optional[str],
        border_hex: Optional[str] = None,
        border_w_pt: float = 0.75,
    ) -> None:
        if fill_hex:
            self.painter.setBrush(QBrush(QColor(fill_hex)))
        else:
            self.painter.setBrush(Qt.BrushStyle.NoBrush)
        if border_hex and border_w_pt > 0.0:
            self.painter.setPen(QPen(QColor(border_hex), self.px(border_w_pt)))
        else:
            self.painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.px(x_pt), self.px(y_pt), self.px(w_pt), self.px(h_pt))
        if radius_pt > 0.0:
            self.painter.drawRoundedRect(rect, self.px(radius_pt), self.px(radius_pt))
        else:
            self.painter.drawRect(rect)

    def draw_hline(
        self,
        x1_pt: float,
        x2_pt: float,
        y_pt: float,
        color_hex: str,
        width_pt: float = 0.75,
    ) -> None:
        self.painter.setPen(QPen(QColor(color_hex), self.px(width_pt)))
        self.painter.drawLine(
            QPointF(self.px(x1_pt), self.px(y_pt)),
            QPointF(self.px(x2_pt), self.px(y_pt)),
        )

    def draw_image_fit(
        self,
        img: QImage,
        box_x: float,
        box_y: float,
        max_w: float,
        max_h: float,
        *,
        native_pt_size: Optional[tuple[float, float]] = None,
        align_x: str = "center",
        align_y: str = "middle",
    ) -> tuple[float, float]:
        if img.isNull() or img.width() <= 0 or img.height() <= 0:
            return 0.0, 0.0
        if native_pt_size is not None:
            src_w, src_h = native_pt_size
        else:
            src_w, src_h = float(img.width()), float(img.height())
        if src_w <= 0.0 or src_h <= 0.0:
            return 0.0, 0.0
        ratio = min(max_w / src_w, max_h / src_h)
        if native_pt_size is not None:
            ratio = min(ratio, 1.0)
        draw_w = src_w * ratio
        draw_h = src_h * ratio
        if align_x == "left":
            dx = box_x
        elif align_x == "right":
            dx = box_x + (max_w - draw_w)
        else:
            dx = box_x + (max_w - draw_w) / 2.0
        if align_y == "top":
            dy = box_y
        elif align_y == "bottom":
            dy = box_y + (max_h - draw_h)
        else:
            dy = box_y + (max_h - draw_h) / 2.0
        self.painter.drawImage(
            QRectF(self.px(dx), self.px(dy), self.px(draw_w), self.px(draw_h)),
            img,
        )
        return draw_w, draw_h

    def _draw_running_header(self) -> None:
        left_txt = f"{self.app_name} v{self.app_version} · {self.analysis.topology_name}"
        right_txt = L("RF Receiver Lab Report", "Εργαστηριακή Αναφορά RF")
        f_hdr = self.make_font(7.5)
        fm_hdr = self.fm(f_hdr)
        right_w_pt = fm_hdr.horizontalAdvance(right_txt) / self.scale
        left_max_px = self.px(max(80.0, self.content_w - right_w_pt - 16.0))
        elided_left = fm_hdr.elidedText(left_txt, Qt.TextElideMode.ElideRight, left_max_px)
        baseline_pt = self.HEADER_TOP + (fm_hdr.ascent() / self.scale)
        self.painter.setFont(f_hdr)
        self.painter.setPen(QColor(_FAINT))
        self.painter.drawText(QPointF(self.px(self.MARGIN_X), self.px(baseline_pt)), elided_left)
        self.painter.drawText(
            QPointF(self.px(self.MARGIN_X + self.content_w - right_w_pt), self.px(baseline_pt)),
            right_txt,
        )
        self.draw_hline(
            self.MARGIN_X,
            self.MARGIN_X + self.content_w,
            self.HEADER_TOP + (fm_hdr.height() / self.scale) + 4.0,
            _RULE_LIGHT,
            width_pt=0.6,
        )

    def _draw_footer(self) -> None:
        rule_y = self.page_h - 32.0
        self.draw_hline(
            self.MARGIN_X, self.MARGIN_X + self.content_w, rule_y, _RULE_LIGHT, width_pt=0.6
        )
        left_txt = (
            f"{self.app_name} v{self.app_version} · "
            f"{L('Generated:', 'Δημιουργία:')} {self.timestamp}"
        )
        total_lbl = str(self.total_pages) if self.total_pages is not None else "99"
        right_txt = f"{L('Page', 'Σελίδα')} {self.page_num} / {total_lbl}"

        f_left = self.make_font(7.0)
        fm_left = self.fm(f_left)
        base_y = rule_y + 6.0 + (fm_left.ascent() / self.scale)
        self.painter.setFont(f_left)
        self.painter.setPen(QColor(_FAINT))
        self.painter.drawText(QPointF(self.px(self.MARGIN_X), self.px(base_y)), left_txt)

        f_right = self.make_font(7.5, bold=True)
        fm_right = self.fm(f_right)
        right_w_pt = fm_right.horizontalAdvance(right_txt) / self.scale
        self.painter.setFont(f_right)
        self.painter.setPen(QColor(_MUTED))
        self.painter.drawText(
            QPointF(self.px(self.MARGIN_X + self.content_w - right_w_pt), self.px(base_y)),
            right_txt,
        )

    def new_page(self) -> None:
        self.writer.newPage()
        self.page_num += 1
        self.y = self.CONTENT_TOP_NEXT
        self._draw_running_header()
        self._draw_footer()

    def ensure_space(self, needed_pt: float) -> None:
        top_y = self.CONTENT_TOP_P1 if self.page_num == 1 else self.CONTENT_TOP_NEXT
        if self.y + needed_pt > self.content_bottom and self.y > top_y + 1.0:
            self.new_page()

    def section_heading_height(self) -> float:
        return 21.0

    def draw_section_heading(self, title_plain: str) -> None:
        # Accent bar + title + hairline rule
        bar_y = self.y + 1.5
        self.fill_round_rect(self.MARGIN_X, bar_y, 3.0, 12.5, 1.0, _ACCENT)
        f = self.make_font(11.0, bold=True)
        fm_f = self.fm(f)
        self.painter.setFont(f)
        self.painter.setPen(QColor(_INK))
        self.painter.drawText(
            QPointF(self.px(self.MARGIN_X + 8.0), self.px(self.y + (fm_f.ascent() / self.scale))),
            title_plain,
        )
        rule_y = self.y + 16.5
        self.draw_hline(
            self.MARGIN_X, self.MARGIN_X + self.content_w, rule_y, _BORDER, width_pt=0.75
        )
        self.y += self.section_heading_height()

    # ------------------------------------------------------------------
    # Generic structured table helper with repeated header & zero row splits
    # ------------------------------------------------------------------
    def _scale_widths(self, weights: Sequence[float], total_w: float) -> list[float]:
        w_sum = sum(weights)
        scaled = [total_w * w / w_sum for w in weights]
        # Absorb rounding drift in the widest column
        if scaled:
            max_i = max(range(len(scaled)), key=lambda i: scaled[i])
            scaled[max_i] += total_w - sum(scaled)
        return scaled

    def _measure_table_row(
        self,
        cells: Sequence[dict],
        col_widths: Sequence[float],
        *,
        pad_x: float,
        pad_y: float,
        min_h: float = 0.0,
    ) -> tuple[float, list[Optional[_RichLayout]]]:
        layouts: list[Optional[_RichLayout]] = []
        max_inner_h = 0.0
        for cell, cw in zip(cells, col_widths):
            inner_w = max(6.0, cw - 2.0 * pad_x)
            if cell.get("kind") == "badge":
                f_b = cell["font"]
                bh = (self.fm(f_b).height() / self.scale) + 5.0
                layouts.append(None)
                max_inner_h = max(max_inner_h, bh)
            else:
                lay = self.layout_rich_text(
                    cell["text"],
                    inner_w,
                    cell["font"],
                    line_spacing=cell.get("line_spacing", 1.18),
                )
                layouts.append(lay)
                max_inner_h = max(max_inner_h, lay.total_height_pt)
        row_h = max(min_h, max_inner_h + 2.0 * pad_y)
        return row_h, layouts

    def _draw_table_row(
        self,
        x_start: float,
        y_top: float,
        row_h: float,
        cells: Sequence[dict],
        layouts: Sequence[Optional[_RichLayout]],
        col_widths: Sequence[float],
        *,
        bg_hex: str,
        border_hex: str = _BORDER,
        pad_x: float,
        pad_y: float,
    ) -> None:
        cur_x = x_start
        for cell, lay, cw in zip(cells, layouts, col_widths):
            self.fill_round_rect(
                cur_x,
                y_top,
                cw,
                row_h,
                0.0,
                cell.get("bg", bg_hex),
                border_hex,
                border_w_pt=0.5,
            )
            inner_w = max(6.0, cw - 2.0 * pad_x)
            inner_h = max(1.0, row_h - 2.0 * pad_y)
            if cell.get("kind") == "badge":
                f_b = cell["font"]
                fm_b = self.fm(f_b)
                txt = cell["text"]
                tw = fm_b.horizontalAdvance(txt) / self.scale
                pill_w = min(inner_w, tw + 10.0)
                pill_h = (fm_b.height() / self.scale) + 4.0
                px_x = cur_x + (cw - pill_w) / 2.0
                px_y = y_top + (row_h - pill_h) / 2.0
                self.fill_round_rect(px_x, px_y, pill_w, pill_h, 3.0, cell["badge_bg"], None)
                self.painter.setFont(f_b)
                self.painter.setPen(QColor(cell["badge_fg"]))
                base_y = px_y + (pill_h - (fm_b.height() / self.scale)) / 2.0 + (fm_b.ascent() / self.scale)
                self.painter.drawText(
                    QPointF(self.px(px_x + (pill_w - tw) / 2.0), self.px(base_y)),
                    txt,
                )
            elif lay is not None:
                self.draw_rich_layout(
                    lay,
                    cur_x + pad_x,
                    y_top + pad_y,
                    inner_w,
                    cell["font"],
                    cell.get("color", _INK),
                    align=cell.get("align", "left"),
                    valign=cell.get("valign", "middle"),
                    box_h_pt=inner_h,
                )
            cur_x += cw

    # ------------------------------------------------------------------
    # Report Sections
    # ------------------------------------------------------------------
    def _draw_title_banner(self) -> None:
        x = self.MARGIN_X
        w = self.content_w
        pad_x = 14.0
        pad_y = 11.0
        inner_w = w - 2.0 * pad_x - 3.0

        f_eye = self.make_font(7.8, bold=True)
        f_title = self.make_font(15.5, bold=True)
        f_desc = self.make_font(8.3)
        f_meta = self.make_font(7.9)

        eyebrow = (
            f"{self.app_name} v{self.app_version} · "
            f"{L('RF Receiver Noise & Link Margin Lab Report', 'Εργαστηριακή Αναφορά Θορύβου & Περιθωρίου Ζεύξης RF')}"
        )
        eye_lay = self.layout_rich_text(html.escape(eyebrow), inner_w, f_eye)
        title_lay = self.layout_rich_text(html.escape(self.analysis.topology_name), inner_w, f_title, line_spacing=1.15)
        desc_txt = self.topology.description.strip()
        desc_lay = (
            self.layout_rich_text(html.escape(desc_txt), inner_w, f_desc, line_spacing=1.22)
            if desc_txt
            else None
        )

        arch_disp = translate_architecture(self.analysis.architecture_type)
        rf_txt = format_frequency(self.analysis.rf_freq_hz)
        out_txt = format_frequency(self.analysis.final_freq_hz)
        bw_txt = format_frequency(self.analysis.bandwidth_hz)

        meta_items = [
            (L("Architecture:", "Αρχιτεκτονική:"), arch_disp),
            (L("Frequency Path:", "Διαδρομή Συχνότητας:"), f"{rf_txt} → {out_txt}"),
            (L("Bandwidth B:", "Εύρος Ζώνης B:"), bw_txt),
            (L("Active Stages:", "Ενεργές Βαθμίδες:"), str(len(self.analysis.stages))),
            (L("Mixers:", "Μίκτες:"), str(self.analysis.mixer_count)),
            (L("Generated:", "Δημιουργία:"), self.timestamp),
        ]
        meta_col_w = inner_w / 3.0
        meta_rows: list[tuple[list[_RichLayout], float]] = []
        for r in range(0, len(meta_items), 3):
            row_lays = []
            max_h = 0.0
            for lbl, val in meta_items[r : r + 3]:
                combined_f = self.make_font(7.9)
                lay = self.layout_rich_text(
                    html.escape(f"{lbl} {val}"), meta_col_w - 8.0, combined_f, line_spacing=1.15
                )
                row_lays.append(lay)
                max_h = max(max_h, lay.total_height_pt)
            meta_rows.append((row_lays, max_h))

        total_h = pad_y + eye_lay.total_height_pt + 4.0 + title_lay.total_height_pt
        if desc_lay is not None:
            total_h += 4.0 + desc_lay.total_height_pt
        total_h += 8.0 + 7.0  # gap + divider + gap
        for _, rh in meta_rows:
            total_h += rh + 3.0
        total_h += pad_y - 3.0

        y0 = self.y
        self.fill_round_rect(x, y0, w, total_h, 6.0, _SURFACE, _BORDER, border_w_pt=0.85)
        # Left accent stripe
        self.fill_round_rect(x, y0, 4.0, total_h, 2.0, _ACCENT, None)

        tx = x + pad_x + 2.0
        cy = y0 + pad_y
        self.draw_rich_layout(eye_lay, tx, cy, inner_w, f_eye, _ACCENT)
        cy += eye_lay.total_height_pt + 4.0
        self.draw_rich_layout(title_lay, tx, cy, inner_w, f_title, _INK)
        cy += title_lay.total_height_pt
        if desc_lay is not None:
            cy += 4.0
            self.draw_rich_layout(desc_lay, tx, cy, inner_w, f_desc, _MUTED)
            cy += desc_lay.total_height_pt
        cy += 8.0
        self.draw_hline(tx, x + w - pad_x, cy, _BORDER, width_pt=0.6)
        cy += 7.0

        f_lbl_bold = self.make_font(7.8, bold=True)
        for r_idx, (_, rh) in enumerate(meta_rows):
            for c_idx, (lbl, val) in enumerate(meta_items[r_idx * 3 : r_idx * 3 + 3]):
                mx = tx + c_idx * meta_col_w
                mw = meta_col_w - 8.0
                lbl_w = (self.fm(f_lbl_bold).horizontalAdvance(lbl + " ") / self.scale)
                # Keep bold label inline with regular value when single line fits
                val_w = self.fm(f_meta).horizontalAdvance(val) / self.scale
                if lbl_w + val_w <= mw + 0.5:
                    base_y = cy + (self.fm(f_lbl_bold).ascent() / self.scale)
                    self.painter.setFont(f_lbl_bold)
                    self.painter.setPen(QColor(_INK_SEC))
                    self.painter.drawText(QPointF(self.px(mx), self.px(base_y)), lbl)
                    self.painter.setFont(f_meta)
                    self.painter.setPen(QColor(_MUTED))
                    self.painter.drawText(QPointF(self.px(mx + lbl_w), self.px(base_y)), val)
                else:
                    self.draw_rich_box(
                        html.escape(f"{lbl} {val}"), mx, cy, mw, f_meta, _INK_SEC, line_spacing=1.15
                    )
            cy += rh + 3.0

        self.y = y0 + total_h + 14.0

    def _draw_schematic_section(self) -> None:
        if self.schematic_img is None:
            return
        heading = L("Receiver Chain Schematic", "Σχηματικό Διάγραμμα Δέκτη")
        chain_caption = (
            f"{L('Active Signal Path:', 'Ενεργή Διαδρομή Σήματος:')} "
            + " → ".join(st.block_name for st in self.analysis.stages)
        )
        pad = 8.0
        max_img_w = self.content_w - 2.0 * pad
        max_img_h = 185.0
        ratio = min(max_img_w / self.schematic_img.width(), max_img_h / self.schematic_img.height())
        draw_h = self.schematic_img.height() * ratio

        f_cap = self.make_font(7.4)
        cap_lay = self.layout_rich_text(html.escape(chain_caption), max_img_w, f_cap, line_spacing=1.18)
        box_h = pad + draw_h + 6.0 + cap_lay.total_height_pt + pad

        self.ensure_space(self.section_heading_height() + box_h)
        self.draw_section_heading(heading)
        self.fill_round_rect(self.MARGIN_X, self.y, self.content_w, box_h, 6.0, _WHITE, _BORDER, border_w_pt=0.75)
        self.draw_image_fit(
            self.schematic_img,
            self.MARGIN_X + pad,
            self.y + pad,
            max_img_w,
            draw_h,
        )
        self.draw_rich_layout(
            cap_lay,
            self.MARGIN_X + pad,
            self.y + pad + draw_h + 6.0,
            max_img_w,
            f_cap,
            _MUTED,
            align="center",
        )
        self.y += box_h + 14.0

    def _draw_kpi_grid(self) -> None:
        kpis = list(_build_kpi_rows(self.analysis))
        # Ensure G/T subtitle explicitly includes polarization loss when present
        if self.analysis.total_pol_loss_db > 1e-6 and len(kpis) >= 4:
            gt_title, gt_val, _, gt_accent = kpis[3]
            gt_sub = (
                f"{L('Antenna', 'Κεραία')} G<sub>rx,eff</sub> = {_fmt(self.analysis.antenna_gain_dbi)} "
                f"− L<sub>pol</sub> {_fmt(self.analysis.total_pol_loss_db)} dB"
            )
            kpis[3] = (gt_title, gt_val, gt_sub, gt_accent)

        gap = 7.0
        card_w = (self.content_w - 3.0 * gap) / 4.0
        pad_x = 8.0
        pad_top = 8.0
        pad_bot = 7.0
        f_title = self.make_font(6.9, bold=True)
        f_val = self.make_font(11.0, bold=True, mono=True)
        f_sub = self.make_font(6.5)

        def measure_row(row_kpis):
            measured = []
            max_h = 54.0
            for t_html, val_str, s_html, accent in row_kpis:
                t_lay = self.layout_rich_text(t_html, card_w - 2.0 * pad_x, f_title, line_spacing=1.15)
                v_lay = self.layout_rich_text(html.escape(val_str), card_w - 2.0 * pad_x, f_val, line_spacing=1.08)
                s_lay = self.layout_rich_text(s_html, card_w - 2.0 * pad_x, f_sub, line_spacing=1.15)
                h = pad_top + t_lay.total_height_pt + 4.0 + v_lay.total_height_pt + 3.0 + s_lay.total_height_pt + pad_bot
                max_h = max(max_h, h)
                measured.append((t_lay, v_lay, s_lay, accent))
            return max_h, measured

        row1_h, row1_m = measure_row(kpis[:4])
        self.ensure_space(self.section_heading_height() + row1_h)
        self.draw_section_heading(L("System Performance Summary", "Σύνοψη Επίδοσης Συστήματος"))

        for r_idx in range(0, len(kpis), 4):
            row_h, row_m = (row1_h, row1_m) if r_idx == 0 else measure_row(kpis[r_idx : r_idx + 4])
            if r_idx > 0:
                self.ensure_space(row_h)
            for c_idx, (t_lay, v_lay, s_lay, accent) in enumerate(row_m):
                cx = self.MARGIN_X + c_idx * (card_w + gap)
                cy = self.y
                self.fill_round_rect(cx, cy, card_w, row_h, 5.0, _SURFACE, _BORDER, border_w_pt=0.75)
                # Top colored accent bar
                self.fill_round_rect(cx + 0.5, cy + 0.5, card_w - 1.0, 3.0, 1.5, accent, None)
                inner_x = cx + pad_x
                inner_w = card_w - 2.0 * pad_x
                ty = cy + pad_top
                self.draw_rich_layout(t_lay, inner_x, ty, inner_w, f_title, _MUTED)
                ty += t_lay.total_height_pt + 4.0
                self.draw_rich_layout(v_lay, inner_x, ty, inner_w, f_val, _INK)
                ty = cy + row_h - pad_bot - s_lay.total_height_pt
                self.draw_rich_layout(s_lay, inner_x, ty, inner_w, f_sub, _FAINT)
            self.y += row_h + gap

        self.y += 7.0

    def _draw_simple_table(
        self,
        x_start: float,
        total_w: float,
        col_weights: Sequence[float],
        header_cells: Sequence[dict],
        body_rows: Sequence[Sequence[dict]],
        *,
        heading: Optional[str] = None,
        pad_x: float = 5.5,
        pad_y: float = 4.0,
        row_bgs: Optional[Sequence[str]] = None,
        keep_together: bool = False,
        footer_caption: Optional[str] = None,
    ) -> None:
        col_w = self._scale_widths(col_weights, total_w)
        hdr_h, hdr_lays = self._measure_table_row(header_cells, col_w, pad_x=pad_x, pad_y=pad_y, min_h=17.0)
        measured_rows = [
            self._measure_table_row(row, col_w, pad_x=pad_x, pad_y=pad_y, min_h=15.0)
            for row in body_rows
        ]
        f_cap = self.make_font(7.0)
        cap_lay = (
            self.layout_rich_text(footer_caption, total_w, f_cap, line_spacing=1.18)
            if footer_caption
            else None
        )
        cap_extra = (3.5 + cap_lay.total_height_pt) if cap_lay is not None else 0.0

        head_h = self.section_heading_height() if heading else 0.0
        total_table_h = hdr_h + sum(rh for rh, _ in measured_rows) + cap_extra
        first_row_h = measured_rows[0][0] if measured_rows else 0.0

        if keep_together and (head_h + total_table_h) <= (self.content_bottom - self.CONTENT_TOP_NEXT):
            self.ensure_space(head_h + total_table_h)
        elif heading:
            self.ensure_space(head_h + hdr_h + first_row_h)

        if heading:
            self.draw_section_heading(heading)

        def draw_hdr() -> None:
            self._draw_table_row(
                x_start, self.y, hdr_h, header_cells, hdr_lays, col_w,
                bg_hex=_HEADER_BG, border_hex=_BORDER, pad_x=pad_x, pad_y=pad_y,
            )
            self.y += hdr_h

        draw_hdr()

        for r_idx, (row, (rh, r_lays)) in enumerate(zip(body_rows, measured_rows)):
            is_last = r_idx == len(body_rows) - 1
            extra = cap_extra if (is_last and cap_lay is not None) else 0.0
            if self.y + rh + extra > self.content_bottom:
                self.new_page()
                draw_hdr()
            bg = row_bgs[r_idx] if (row_bgs is not None and r_idx < len(row_bgs)) else (_ZEBRA_BG if r_idx % 2 == 1 else _WHITE)
            self._draw_table_row(
                x_start, self.y, rh, row, r_lays, col_w,
                bg_hex=bg, border_hex=_BORDER, pad_x=pad_x, pad_y=pad_y,
            )
            self.y += rh

        if cap_lay is not None:
            self.y += 3.5
            self.draw_rich_layout(cap_lay, x_start, self.y, total_w, f_cap, _MUTED)
            self.y += cap_lay.total_height_pt

    def _draw_lna_comparison(self) -> None:
        comp = self.analysis.lna_comparison
        if comp is None:
            return
        f_hdr = self.make_font(7.6, bold=True)
        f_txt = self.make_font(7.8)
        f_num = self.make_font(7.8, mono=True)
        f_num_b = self.make_font(7.8, bold=True, mono=True)

        headers = [
            {"text": html.escape(L("Metric", "Μέγεθος")), "font": f_hdr, "align": "left"},
            {"text": html.escape(L("With LNA", "Με LNA")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Without LNA", "Χωρίς LNA")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Delta (With − Without)", "Διαφορά (Με − Χωρίς)")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Unit", "Μονάδα")), "font": f_hdr, "align": "center"},
        ]
        raw_rows = [
            (L("Composite Noise Temp (T<sub>comp</sub>)", "Σύνθετη Θερμοκρασία Θορύβου (T<sub>comp</sub>)"), _fmt(comp.with_lna_t_comp_k), _fmt(comp.without_lna_t_comp_k), _fmt(comp.with_lna_t_comp_k - comp.without_lna_t_comp_k, signed=True), "K"),
            (L("System Noise Temp (T<sub>sys</sub>)", "Θερμοκρασία Θορύβου Συστήματος (T<sub>sys</sub>)"), _fmt(comp.with_lna_t_sys_k), _fmt(comp.without_lna_t_sys_k), _fmt(comp.delta_tsys_k, signed=True), "K"),
            (L("Composite Noise Figure (NF<sub>comp</sub>)", "Σύνθετος Δείκτης Θορύβου (NF<sub>comp</sub>)"), _fmt(comp.with_lna_nf_comp_db), _fmt(comp.without_lna_nf_comp_db), _fmt(comp.delta_nf_db, signed=True), "dB"),
            (L("Output SNR (SNR<sub>out</sub>)", "SNR Εξόδου (SNR<sub>out</sub>)"), _fmt(comp.with_lna_snr_out_db), _fmt(comp.without_lna_snr_out_db), _fmt(comp.delta_snr_lna_db, signed=True), "dB"),
            (L("Figure of Merit (G/T)", "Δείκτης Αξίας (G/T)"), _fmt(comp.with_lna_g_over_t_db_k), _fmt(comp.without_lna_g_over_t_db_k), _fmt(comp.delta_g_over_t_db, signed=True), "dB/K"),
        ]
        rows = [
            [
                {"text": m, "font": f_txt, "align": "left"},
                {"text": html.escape(w), "font": f_num, "align": "right"},
                {"text": html.escape(wo), "font": f_num, "align": "right"},
                {"text": html.escape(d), "font": f_num_b, "align": "right", "color": _ACCENT_DARK},
                {"text": html.escape(u), "font": f_txt, "align": "center", "color": _MUTED},
            ]
            for m, w, wo, d, u in raw_rows
        ]
        self._draw_simple_table(
            self.MARGIN_X,
            self.content_w,
            (38, 15, 15, 20, 12),
            headers,
            rows,
            heading=L("With-LNA vs. Without-LNA Impact", "Σύγκριση Με LNA vs. Χωρίς LNA"),
            keep_together=True,
        )
        self.y += 13.0

    def _linearity_rows_data(self) -> list[tuple[str, str]]:
        lin = self.analysis.linearity
        assert lin is not None
        return [
            (L("Cascaded IIP<sub>3</sub>", "Αθροιστικό IIP<sub>3</sub>"), f"{_fmt(lin.iip3_dbm, signed=True)} dBm"),
            (L("Cascaded OIP<sub>3</sub>", "Αθροιστικό OIP<sub>3</sub>"), f"{_fmt(lin.oip3_dbm, signed=True)} dBm"),
            (L("Input P<sub>1dB</sub>", "P<sub>1dB</sub> Εισόδου"), f"{_fmt(lin.p1db_in_dbm, signed=True)} dBm"),
            (L("Output P<sub>1dB</sub>", "P<sub>1dB</sub> Εξόδου"), f"{_fmt(lin.p1db_out_dbm, signed=True)} dBm"),
            (L("Min. Detectable Signal (MDS)", "Ελάχιστο Ανιχνεύσιμο Σήμα (MDS)"), f"{_fmt(lin.mds_dbm, signed=True)} dBm"),
            (L("Dynamic Range (SFDR)", "Δυναμική Περιοχή SFDR"), f"{_fmt(lin.sfdr_db)} dB"),
            (L("1-dB Compression Margin", "Περιθώριο Συμπίεσης 1 dB"), f"{_fmt(lin.compression_margin_db, signed=True)} dB"),
            (L("Limiting Nonlinear Stage", "Περιοριστική Βαθμίδα"), lin.limiting_stage_name or "—"),
        ]

    def _link_budget_rows_data(self) -> list[tuple[str, str, bool]]:
        lb = self.analysis.link_budget
        assert lb is not None
        status_txt = (
            L("LINK CLOSED", "ΣΥΝΔΕΣΗ ΕΠΙΤΥΧΗΣ")
            if lb.is_link_closed
            else L("NEGATIVE MARGIN", "ΑΡΝΗΤΙΚΟ ΠΕΡΙΘΩΡΙΟ")
        )
        return [
            ("MODCOD", lb.modcod_name, False),
            ("EIRP", f"{_fmt(lb.eirp_dbw, signed=True)} dBW", False),
            (L("Slant Range", "Κεκλιμένη Απόσταση"), f"{_fmt(lb.slant_range_km, 1)} km", False),
            ("FSPL", f"{_fmt(lb.fspl_db)} dB", False),
            (L("Losses (Atm/Rain/Misc)", "Απώλειες (Ατμ./Βρ./Λοιπ.)"), f"{_fmt(lb.atm_loss_db)} / {_fmt(lb.rain_fade_db)} / {_fmt(lb.misc_loss_db)} dB", False),
            (L("Signal at Ant. Output (S<sub>i</sub>)", "Ισχύς Εισόδου (S<sub>i</sub>)"), f"{_fmt(lb.signal_in_dbw, signed=True)} dBW", False),
            ("C / N<sub>0</sub>", f"{_fmt(lb.c_n0_db_hz)} dB-Hz", False),
            (L("Bit Rate (R<sub>b</sub>)", "Ρυθμός Δεδομένων (R<sub>b</sub>)"), f"{_fmt(lb.bit_rate_bps / 1e6)} Mbps", False),
            ("E<sub>b</sub> / N<sub>0</sub>", f"{_fmt(lb.eb_n0_db)} dB", False),
            (L("Required E<sub>b</sub> / N<sub>0</sub>", "Απαιτούμενο E<sub>b</sub> / N<sub>0</sub>"), f"{_fmt(lb.required_eb_n0_db)} dB", False),
            (L("Link Margin", "Περιθώριο Σύνδεσης"), f"{_fmt(lb.link_margin_db, signed=True)} dB ({status_txt})", True),
        ]

    def _draw_linearity_and_link_budget(self) -> None:
        has_lin = self.analysis.linearity is not None
        has_lb = self.analysis.link_budget is not None
        if not has_lin and not has_lb:
            return

        f_hdr = self.make_font(7.5, bold=True)
        f_txt = self.make_font(7.4)
        f_num_b = self.make_font(7.4, bold=True, mono=True)
        f_badge = self.make_font(6.8, bold=True)
        f_sub_h = self.make_font(9.2, bold=True)

        if has_lin and has_lb:
            lb = self.analysis.link_budget
            assert lb is not None
            gap = self.content_w * 0.03
            col_total_w = (self.content_w - gap) / 2.0
            left_x = self.MARGIN_X
            right_x = self.MARGIN_X + col_total_w + gap
            sub_col_w = self._scale_widths((56, 44), col_total_w)

            lin_hdr = [
                {"text": html.escape(L("Linearity Metric", "Μέγεθος Γραμμικότητας")), "font": f_hdr, "align": "left"},
                {"text": html.escape(L("Value", "Τιμή")), "font": f_hdr, "align": "right"},
            ]
            lin_rows = [
                [
                    {"text": k, "font": f_txt, "align": "left"},
                    {"text": html.escape(v), "font": f_num_b if idx < 7 else f_txt, "align": "right"},
                ]
                for idx, (k, v) in enumerate(self._linearity_rows_data())
            ]

            lb_hdr = [
                {"text": html.escape(L("Link Parameter", "Παράμετρος Ζεύξης")), "font": f_hdr, "align": "left"},
                {"text": html.escape(L("Value", "Τιμή")), "font": f_hdr, "align": "right"},
            ]
            lb_rows = []
            lb_bgs = []
            for r_i, (k, v, is_margin) in enumerate(self._link_budget_rows_data()):
                if is_margin:
                    fg = _OK_FG if lb.is_link_closed else _ERR_FG
                    bg = _OK_BG if lb.is_link_closed else _ERR_BG
                    lb_rows.append([
                        {"text": k, "font": self.make_font(7.4, bold=True), "align": "left", "color": fg},
                        {"text": html.escape(v), "font": f_num_b, "align": "right", "color": fg},
                    ])
                    lb_bgs.append(bg)
                else:
                    lb_rows.append([
                        {"text": k, "font": f_txt, "align": "left"},
                        {"text": html.escape(v), "font": f_num_b if r_i > 0 else f_txt, "align": "right"},
                    ])
                    lb_bgs.append(_ZEBRA_BG if r_i % 2 == 1 else _WHITE)

            def measure_half(hdr, rows):
                hh, _ = self._measure_table_row(hdr, sub_col_w, pad_x=5.0, pad_y=3.5, min_h=16.0)
                total = hh
                for row in rows:
                    rh, _ = self._measure_table_row(row, sub_col_w, pad_x=5.0, pad_y=3.4, min_h=14.0)
                    total += rh
                return total

            lin_h = measure_half(lin_hdr, lin_rows)
            lb_h = measure_half(lb_hdr, lb_rows)
            title_h = 18.0
            block_h = title_h + max(lin_h, lb_h)

            self.ensure_space(block_h + 6.0)
            y_top = self.y

            # Left sub-heading
            self.fill_round_rect(left_x, y_top + 1.0, 2.8, 11.0, 1.0, _ACCENT)
            self.painter.setFont(f_sub_h)
            self.painter.setPen(QColor(_INK))
            self.painter.drawText(
                QPointF(self.px(left_x + 7.0), self.px(y_top + (self.fm(f_sub_h).ascent() / self.scale))),
                L("Cascaded Linearity & SFDR", "Γραμμικότητα & SFDR"),
            )
            self.draw_hline(left_x, left_x + col_total_w, y_top + 14.5, _BORDER, width_pt=0.7)

            # Right sub-heading + status pill
            self.fill_round_rect(right_x, y_top + 1.0, 2.8, 11.0, 1.0, _OK_ACCENT if lb.is_link_closed else "#DC2626")
            self.painter.setFont(f_sub_h)
            self.painter.setPen(QColor(_INK))
            self.painter.drawText(
                QPointF(self.px(right_x + 7.0), self.px(y_top + (self.fm(f_sub_h).ascent() / self.scale))),
                L("Downlink Link Budget", "Ισοζύγιο Ζεύξης Καθόδου"),
            )
            badge_txt = L("CLOSED", "ΕΠΙΤΥΧΗΣ") if lb.is_link_closed else L("NEG. MARGIN", "ΑΡΝΗΤΙΚΟ")
            fm_b = self.fm(f_badge)
            bw = (fm_b.horizontalAdvance(badge_txt) / self.scale) + 10.0
            bh = (fm_b.height() / self.scale) + 3.0
            bx = right_x + col_total_w - bw
            by = y_top + 0.5
            self.fill_round_rect(bx, by, bw, bh, 3.0, _OK_BG if lb.is_link_closed else _ERR_BG, _OK_BORDER if lb.is_link_closed else "#EF4444", border_w_pt=0.6)
            self.painter.setFont(f_badge)
            self.painter.setPen(QColor(_OK_FG if lb.is_link_closed else _ERR_FG))
            self.painter.drawText(
                QPointF(self.px(bx + 5.0), self.px(by + (bh - (fm_b.height() / self.scale)) / 2.0 + (fm_b.ascent() / self.scale))),
                badge_txt,
            )
            self.draw_hline(right_x, right_x + col_total_w, y_top + 14.5, _BORDER, width_pt=0.7)

            self.y = y_top + title_h
            self._draw_simple_table(
                left_x, col_total_w, (56, 44), lin_hdr, lin_rows,
                pad_x=5.0, pad_y=3.4, keep_together=False,
            )
            end_left_y = self.y

            self.y = y_top + title_h
            self._draw_simple_table(
                right_x, col_total_w, (56, 44), lb_hdr, lb_rows,
                pad_x=5.0, pad_y=3.4, row_bgs=lb_bgs, keep_together=False,
            )
            end_right_y = self.y
            self.y = max(end_left_y, end_right_y) + 13.0
            return

        # Single section -> full-width 4-column pair table (Metric | Value | Metric | Value)
        hdr4 = [
            {"text": html.escape(L("Parameter", "Παράμετρος")), "font": f_hdr, "align": "left"},
            {"text": html.escape(L("Value", "Τιμή")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Parameter", "Παράμετρος")), "font": f_hdr, "align": "left"},
            {"text": html.escape(L("Value", "Τιμή")), "font": f_hdr, "align": "right"},
        ]
        if has_lin:
            pairs = [(k, v, False) for k, v in self._linearity_rows_data()]
            heading = L("Cascaded Linearity & Dynamic Range", "Αθροιστική Γραμμικότητα & Δυναμική Περιοχή")
        else:
            pairs = self._link_budget_rows_data()
            heading = L("Downlink Link Budget & Margin", "Ισοζύγιο Σύνδεσης Καθόδου & Περιθώριο")

        lb_ref = self.analysis.link_budget
        rows4 = []
        for idx in range(0, len(pairs), 2):
            left_k, left_v, left_m = pairs[idx]
            left_fg = (_OK_FG if (lb_ref and lb_ref.is_link_closed) else _ERR_FG) if left_m else _INK
            row = [
                {"text": left_k, "font": f_txt, "align": "left", "color": left_fg},
                {"text": html.escape(left_v), "font": f_num_b, "align": "right", "color": left_fg},
            ]
            if idx + 1 < len(pairs):
                rk, rv, rm = pairs[idx + 1]
                rfg = (_OK_FG if (lb_ref and lb_ref.is_link_closed) else _ERR_FG) if rm else _INK
                rbg = (_OK_BG if (lb_ref and lb_ref.is_link_closed) else _ERR_BG) if rm else None
                c1 = {"text": rk, "font": f_txt, "align": "left", "color": rfg}
                c2 = {"text": html.escape(rv), "font": f_num_b, "align": "right", "color": rfg}
                if rbg:
                    c1["bg"] = rbg
                    c2["bg"] = rbg
                row.extend([c1, c2])
            else:
                row.extend([
                    {"text": "", "font": f_txt, "align": "left"},
                    {"text": "", "font": f_txt, "align": "right"},
                ])
            rows4.append(row)

        self._draw_simple_table(
            self.MARGIN_X, self.content_w, (30, 20, 30, 20), hdr4, rows4,
            heading=heading, pad_x=5.5, pad_y=3.8, keep_together=True,
        )
        self.y += 13.0

    def _draw_stage_tables(self) -> None:
        stages = self.analysis.stages
        f_hdr = self.make_font(6.8, bold=True)
        f_txt = self.make_font(7.2)
        f_num = self.make_font(7.4, mono=True)
        f_num_b = self.make_font(7.4, bold=True, mono=True)
        f_sub_h = self.make_font(8.4, bold=True)

        # Table A — Stage RF Parameters & Friis Noise Breakdown (9 cols, sum 511)
        hdr_a = [
            {"text": "#", "font": f_hdr, "align": "center"},
            {"text": html.escape(L("Stage", "Βαθμίδα")), "font": f_hdr, "align": "left"},
            {"text": html.escape(L("Type", "Τύπος")), "font": f_hdr, "align": "left"},
            {"text": html.escape(L("Gain (dB)", "Κέρδος (dB)")), "font": f_hdr, "align": "right"},
            {"text": "T<sub>e</sub> (K)", "font": f_hdr, "align": "right"},
            {"text": "NF (dB)", "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Up. G (dB)", "Προηγ. G (dB)")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Friis ΔT (K)", "Friis ΔT (K)")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Share", "Ποσοστό")), "font": f_hdr, "align": "right"},
        ]
        rows_a = []
        bgs_a = []
        for idx, st in enumerate(stages):
            is_dom = st.noise_contribution_pct > 50.0
            gain_str = _fmt(st.stage_gain_db, signed=True)
            if st.stage_pol_loss_db > 1e-6:
                gain_str = f"{gain_str}\n(−{_fmt(st.stage_pol_loss_db)} pol)"
            share_str = f"★ {st.noise_contribution_pct:.1f}%" if is_dom else f"{st.noise_contribution_pct:.1f}%"
            rows_a.append([
                {"text": str(st.stage_index), "font": f_num, "align": "center"},
                {"text": html.escape(st.block_name), "font": self.make_font(7.2, bold=is_dom), "align": "left"},
                {"text": html.escape(_stage_type_label(st.block_type.value)), "font": f_txt, "align": "left", "color": _MUTED},
                {"text": html.escape(gain_str), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.stage_noise_temp_k)), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.stage_noise_figure_db)), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.cumulative_gain_before_db, signed=True)), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.input_referred_temp_contribution_k)), "font": f_num_b if is_dom else f_num, "align": "right"},
                {"text": html.escape(share_str), "font": f_num_b if is_dom else f_num, "align": "right", "color": _DOM_FG if is_dom else _INK},
            ])
            bgs_a.append(_DOM_BG if is_dom else (_ZEBRA_BG if idx % 2 == 1 else _WHITE))

        caption_txt = html.escape(
            L(
                "★ Highlights the dominant input-referred noise contributor (> 50% of Tsys).",
                "★ Επισημαίνει την κυρίαρχη πηγή θορύβου αναγωγής εισόδου (> 50% της Tsys).",
            )
        )

        # Keep main section heading + Table A subtitle + Table A together if reasonable
        est_a = self.section_heading_height() + 14.0 + (len(stages) + 1) * 18.0 + 18.0
        if est_a <= (self.content_bottom - self.CONTENT_TOP_NEXT):
            self.ensure_space(est_a)
        else:
            self.ensure_space(self.section_heading_height() + 60.0)

        self.draw_section_heading(
            L("Stage-by-Stage Friis Breakdown", "Αναλυτικός Πίνακας Friis ανά Βαθμίδα")
        )
        self.painter.setFont(f_sub_h)
        self.painter.setPen(QColor(_ACCENT_DARK))
        self.painter.drawText(
            QPointF(self.px(self.MARGIN_X), self.px(self.y + (self.fm(f_sub_h).ascent() / self.scale))),
            L(
                "A. Stage RF Parameters & Friis Noise Contributions",
                "Α. Παράμετροι RF Βαθμίδων & Συνεισφορές Θορύβου Friis",
            ),
        )
        self.y += 14.0

        self._draw_simple_table(
            self.MARGIN_X,
            self.content_w,
            (20, 98, 76, 55, 52, 44, 56, 56, 54),
            hdr_a,
            rows_a,
            pad_x=4.0,
            pad_y=3.5,
            row_bgs=bgs_a,
            footer_caption=caption_txt,
        )
        self.y += 11.0

        # Table B — Cumulative Cascade, Signal/Noise & Frequency (8 cols, sum 511)
        hdr_b = [
            {"text": "#", "font": f_hdr, "align": "center"},
            {"text": html.escape(L("Stage", "Βαθμίδα")), "font": f_hdr, "align": "left"},
            {"text": L("Cum. T<sub>comp</sub> (K)", "Αθρ. T<sub>comp</sub> (K)"), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Cum. NF (dB)", "Αθρ. NF (dB)")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Signal Out (dBW)", "Σήμα Έξ. (dBW)")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Noise Out (dBW)", "Θόρυβος Έξ. (dBW)")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("SNR Out (dB)", "SNR Έξ. (dB)")), "font": f_hdr, "align": "right"},
            {"text": html.escape(L("Out Freq", "Συχν. Εξ.")), "font": f_hdr, "align": "right"},
        ]
        rows_b = []
        bgs_b = []
        for idx, st in enumerate(stages):
            is_dom = st.noise_contribution_pct > 50.0
            rows_b.append([
                {"text": str(st.stage_index), "font": f_num, "align": "center"},
                {"text": html.escape(st.block_name), "font": self.make_font(7.2, bold=is_dom), "align": "left"},
                {"text": html.escape(_fmt(st.cumulative_t_comp_k)), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.cumulative_nf_comp_db)), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.signal_power_dbw)), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.noise_power_dbw)), "font": f_num, "align": "right"},
                {"text": html.escape(_fmt(st.snr_db)), "font": f_num_b, "align": "right"},
                {"text": html.escape(format_frequency(st.output_freq_hz)), "font": f_num, "align": "right"},
            ])
            bgs_b.append(_DOM_BG if is_dom else (_ZEBRA_BG if idx % 2 == 1 else _WHITE))

        est_b = 14.0 + (len(stages) + 1) * 18.0
        if est_b <= (self.content_bottom - self.CONTENT_TOP_NEXT):
            self.ensure_space(est_b)
        else:
            self.ensure_space(50.0)

        self.painter.setFont(f_sub_h)
        self.painter.setPen(QColor(_ACCENT_DARK))
        self.painter.drawText(
            QPointF(self.px(self.MARGIN_X), self.px(self.y + (self.fm(f_sub_h).ascent() / self.scale))),
            L(
                "B. Cumulative Noise, Signal/Noise Levels & Frequency Plan",
                "Β. Αθροιστικός Θόρυβος, Στάθμες Σήματος/Θορύβου & Συχνότητες",
            ),
        )
        self.y += 14.0

        self._draw_simple_table(
            self.MARGIN_X,
            self.content_w,
            (20, 113, 65, 55, 68, 68, 58, 64),
            hdr_b,
            rows_b,
            pad_x=4.0,
            pad_y=3.5,
            row_bgs=bgs_b,
        )
        self.y += 14.0

    def _draw_diagnostics(self) -> None:
        if self.report is None:
            return
        heading = L("Topology & Sanity Diagnostics", "Διαγνωστικά Τοπολογίας & Ορθότητας")
        if not self.report.issues:
            f_ok = self.make_font(8.2)
            ok_text = L(
                "All checks passed (0 issues): Topology, connectivity, parameters, LNA placement, and frequency conversion checks are clean.",
                "Όλοι οι έλεγχοι πέρασαν (0 σφάλματα): Η τοπολογία, οι συνδέσεις, οι παράμετροι, η θέση του LNA και η μετατροπή συχνότητας είναι ορθές.",
            )
            inner_w = self.content_w - 24.0
            lay = self.layout_rich_text(html.escape(ok_text), inner_w, f_ok, line_spacing=1.25)
            box_h = lay.total_height_pt + 16.0
            self.ensure_space(self.section_heading_height() + box_h)
            self.draw_section_heading(heading)
            self.fill_round_rect(self.MARGIN_X, self.y, self.content_w, box_h, 5.0, _OK_BG, _OK_BORDER, border_w_pt=0.8)
            self.fill_round_rect(self.MARGIN_X, self.y, 3.5, box_h, 1.5, _OK_ACCENT, None)
            self.draw_rich_layout(lay, self.MARGIN_X + 12.0, self.y + 8.0, inner_w, f_ok, _OK_FG)
            self.y += box_h + 14.0
            return

        f_hdr = self.make_font(7.5, bold=True)
        f_badge = self.make_font(6.8, bold=True)
        f_code = self.make_font(7.0, mono=True)
        f_body = self.make_font(7.4)

        sev_style = {
            Severity.ERROR: (_ERR_BG, _ERR_FG, L("ERROR", "ΣΦΑΛΜΑ")),
            Severity.WARNING: (_WARN_BG, _WARN_FG, L("WARNING", "ΠΡΟΕΙΔΟΠΟΙΗΣΗ")),
            Severity.INFO: (_INFO_BG, _INFO_FG, L("INFO", "ΠΛΗΡΟΦΟΡΙΑ")),
        }

        headers = [
            {"text": html.escape(L("Severity", "Επίπεδο")), "font": f_hdr, "align": "center"},
            {"text": html.escape(L("Code", "Κωδικός")), "font": f_hdr, "align": "left"},
            {"text": html.escape(L("Diagnostic & Details", "Διαγνωστικό & Λεπτομέρειες")), "font": f_hdr, "align": "left"},
        ]
        # Build rich multi-line cell for Diagnostic & Details
        col_w = self._scale_widths((14, 23, 63), self.content_w)
        pad_x = 5.5
        pad_y = 4.5
        detail_inner_w = col_w[2] - 2.0 * pad_x

        f_title_b = self.make_font(7.7, bold=True)
        f_detail = self.make_font(7.2)

        def measure_diag_item(issue):
            blocks = [(issue.title, f_title_b, _INK, 1.5)]
            if issue.location:
                blocks.append((f"{L('Location:', 'Θέση:')} {issue.location}", f_detail, _MUTED, 1.5))
            blocks.append((issue.message, f_detail, _INK_SEC, 2.0))
            if issue.suggestion:
                blocks.append((f"{L('Suggested fix:', 'Προτεινόμενη λύση:')} {issue.suggestion}", f_detail, _TEAL_FG, 0.0))
            laid = []
            tot_h = 0.0
            for txt, fnt, col, gap_after in blocks:
                lay = self.layout_rich_text(html.escape(txt), detail_inner_w, fnt, line_spacing=1.18)
                laid.append((lay, fnt, col, gap_after))
                tot_h += lay.total_height_pt + gap_after
            return laid, max(20.0, tot_h + 2.0 * pad_y)

        hdr_h, hdr_lays = self._measure_table_row(headers, col_w, pad_x=pad_x, pad_y=pad_y, min_h=17.0)
        items_m = [measure_diag_item(iss) for iss in self.report.issues]
        first_h = items_m[0][1] if items_m else 0.0
        self.ensure_space(self.section_heading_height() + hdr_h + first_h)
        self.draw_section_heading(heading)

        def draw_hdr() -> None:
            self._draw_table_row(
                self.MARGIN_X, self.y, hdr_h, headers, hdr_lays, col_w,
                bg_hex=_HEADER_BG, border_hex=_BORDER, pad_x=pad_x, pad_y=pad_y,
            )
            self.y += hdr_h

        draw_hdr()
        for r_idx, (issue, (laid_blocks, row_h)) in enumerate(zip(self.report.issues, items_m)):
            if self.y + row_h > self.content_bottom:
                self.new_page()
                draw_hdr()
            bg = _ZEBRA_BG if r_idx % 2 == 1 else _WHITE
            badge_bg, badge_fg, sev_lbl = sev_style.get(
                issue.severity, ("#F1F5F9", "#334155", issue.severity.value.upper())
            )
            # Severity pill cell
            cx = self.MARGIN_X
            self.fill_round_rect(cx, self.y, col_w[0], row_h, 0.0, bg, _BORDER, border_w_pt=0.5)
            fm_b = self.fm(f_badge)
            tw = fm_b.horizontalAdvance(sev_lbl) / self.scale
            pill_w = min(col_w[0] - 8.0, tw + 10.0)
            pill_h = (fm_b.height() / self.scale) + 4.0
            px_x = cx + (col_w[0] - pill_w) / 2.0
            px_y = self.y + pad_y + 1.0
            self.fill_round_rect(px_x, px_y, pill_w, pill_h, 3.0, badge_bg, None)
            self.painter.setFont(f_badge)
            self.painter.setPen(QColor(badge_fg))
            self.painter.drawText(
                QPointF(self.px(px_x + (pill_w - tw) / 2.0), self.px(px_y + (pill_h - (fm_b.height() / self.scale)) / 2.0 + (fm_b.ascent() / self.scale))),
                sev_lbl,
            )
            # Code cell
            cx += col_w[0]
            self.fill_round_rect(cx, self.y, col_w[1], row_h, 0.0, bg, _BORDER, border_w_pt=0.5)
            code_lay = self.layout_rich_text(html.escape(issue.code), col_w[1] - 2.0 * pad_x, f_code, line_spacing=1.15)
            self.draw_rich_layout(code_lay, cx + pad_x, self.y + pad_y + 1.0, col_w[1] - 2.0 * pad_x, f_code, _INK)
            # Detail cell
            cx += col_w[1]
            self.fill_round_rect(cx, self.y, col_w[2], row_h, 0.0, bg, _BORDER, border_w_pt=0.5)
            dy = self.y + pad_y
            for lay, fnt, col, gap_after in laid_blocks:
                self.draw_rich_layout(lay, cx + pad_x, dy, detail_inner_w, fnt, col)
                dy += lay.total_height_pt + gap_after
            self.y += row_h
        self.y += 14.0

    def _draw_charts(self) -> None:
        if not self.chart_items:
            return
        heading = L("Analytics Charts", "Αναλυτικά Γραφήματα")
        pad = 7.0
        max_img_w = self.content_w - 2.0 * pad
        max_img_h = 205.0
        strip_h = 19.0
        f_ctitle = self.make_font(8.3, bold=True)

        def chart_card_height(img: QImage) -> tuple[float, float]:
            ratio = min(max_img_w / img.width(), max_img_h / img.height())
            dh = img.height() * ratio
            return dh, strip_h + pad + dh + pad

        first_dh, first_card_h = chart_card_height(self.chart_items[0][1])
        # Keep section heading together with Chart 1 (never orphan heading)
        self.ensure_space(self.section_heading_height() + first_card_h)
        self.draw_section_heading(heading)

        fig_word = L("Figure", "Σχήμα")
        for idx, (chart_title, img) in enumerate(self.chart_items, start=1):
            dh, card_h = (first_dh, first_card_h) if idx == 1 else chart_card_height(img)
            if idx > 1:
                self.ensure_space(card_h)
            y0 = self.y
            self.fill_round_rect(self.MARGIN_X, y0, self.content_w, card_h, 6.0, _WHITE, _BORDER, border_w_pt=0.75)
            # Subtle header strip inside card
            self.fill_round_rect(
                self.MARGIN_X + 0.4, y0 + 0.4, self.content_w - 0.8, strip_h, 5.0, _SURFACE, None
            )
            # Square bottom corners of strip by overdrawing divider line
            self.draw_hline(
                self.MARGIN_X, self.MARGIN_X + self.content_w, y0 + strip_h, _RULE_LIGHT, width_pt=0.7
            )
            lbl_txt = f"{fig_word} {idx}: {chart_title}"
            fm_c = self.fm(f_ctitle)
            elided = fm_c.elidedText(lbl_txt, Qt.TextElideMode.ElideRight, self.px(self.content_w - 16.0))
            self.painter.setFont(f_ctitle)
            self.painter.setPen(QColor(_INK))
            self.painter.drawText(
                QPointF(self.px(self.MARGIN_X + 9.0), self.px(y0 + (strip_h - (fm_c.height() / self.scale)) / 2.0 + (fm_c.ascent() / self.scale))),
                elided,
            )
            self.draw_image_fit(img, self.MARGIN_X + pad, y0 + strip_h + pad, max_img_w, dh)
            self.y = y0 + card_h + 10.0

        self.y += 4.0

    def _draw_equations_appendix(self) -> None:
        heading = L(
            "Applied RF Equations & Physical Constants",
            "Εφαρμοζόμενες Εξισώσεις RF & Φυσικές Σταθερές",
        )
        col_w = self._scale_widths((30, 70), self.content_w)
        pad_x = 6.5
        pad_y = 5.5
        f_hdr = self.make_font(7.6, bold=True)
        f_name = self.make_font(7.5, bold=True)
        f_eq = self.make_font(7.6, mono=True)

        headers = [
            {"text": html.escape(L("Quantity", "Μέγεθος")), "font": f_hdr, "align": "left"},
            {"text": html.escape(L("Formula / Value", "Τύπος / Τιμή")), "font": f_hdr, "align": "left"},
        ]
        hdr_h, hdr_lays = self._measure_table_row(headers, col_w, pad_x=pad_x, pad_y=pad_y, min_h=17.0)

        entries: list[tuple[str, Optional[QImage], Optional[tuple[float, float]], Optional[str]]] = []
        if self.equation_images:
            for eq_title, png_bytes, lw, lh in self.equation_images:
                img = self._decode_image(png_bytes)
                native_pt = (float(lw) * 0.75, float(lh) * 0.75) if (lw > 0 and lh > 0) else None
                entries.append((eq_title, img, native_pt, None))
        else:
            fallback_items = [
                (
                    L("Boltzmann & Reference Constants", "Σταθερά Boltzmann & Θερμοκρασία Αναφοράς"),
                    "k<sub>B</sub> = 1.380649 × 10<sup>−23</sup> J/K (−228.60 dBW/Hz/K),  T<sub>0</sub> = 290.0 K",
                ),
                (
                    L("Noise Figure ↔ Equivalent Temp", "Δείκτης Θορύβου NF ↔ Θερμοκρασία Θορύβου Te"),
                    "F = 1 + T<sub>e</sub> / T<sub>0</sub>,  NF [dB] = 10·log<sub>10</sub>(F),  T<sub>e</sub> = T<sub>0</sub>·(10<sup>NF/10</sup> − 1)",
                ),
                (
                    L("Passive Lossy Line (Attenuator)", "Παθητική Γραμμή Απωλειών (Εξασθενητής)"),
                    "L = 10<sup>L<sub>dB</sub>/10</sup>,  G = 1 / L,  T<sub>e</sub> = (L − 1)·T<sub>phys</sub>",
                ),
                (
                    L("Friis Composite Noise Temp", "Σύνθετη Θερμοκρασία Θορύβου Friis"),
                    "T<sub>comp</sub> = T<sub>e1</sub> + T<sub>e2</sub>/G<sub>1</sub> + T<sub>e3</sub>/(G<sub>1</sub>·G<sub>2</sub>) + …,  F<sub>comp</sub> = 1 + T<sub>comp</sub> / T<sub>0</sub>",
                ),
                (
                    L("System Noise Temp & Figure of Merit", "Θερμοκρασία Θορύβου Συστήματος & G/T"),
                    "T<sub>sys</sub> = T<sub>A,eff</sub> + T<sub>comp</sub>,  G/T [dB/K] = G<sub>rx,eff</sub> [dBi] − 10·log<sub>10</sub>(T<sub>sys</sub>)",
                ),
                (
                    L("Noise Power & Output SNR", "Ισχύς Θορύβου & SNR Εξόδου"),
                    "N<sub>0</sub> = k<sub>B</sub>·T<sub>sys</sub>·G<sub>tot</sub>,  N = N<sub>0</sub>·B,  SNR<sub>out</sub> = S<sub>out</sub> / N<sub>out</sub>,  ΔSNR = SNR<sub>out</sub> − SNR<sub>in</sub>",
                ),
                (
                    L("Polarization Mismatch & BPF Selectivity", "Ασυμφωνία Πόλωσης & Επιλεκτικότητα BPF"),
                    "L<sub>pol</sub> [dB] = −20·log<sub>10</sub>(cos ψ<sub>p</sub>),  B<sub>eff</sub> = min(B<sub>ant</sub>, B<sub>BPF</sub>),  f<sub>img</sub> = |2·f<sub>LO</sub> − f<sub>in</sub>|",
                ),
            ]
            for eq_title, eq_html in fallback_items:
                entries.append((eq_title, None, None, eq_html))

        max_eq_w = col_w[1] - 2.0 * pad_x
        measured = []
        for eq_title, img, native_pt, eq_html in entries:
            name_lay = self.layout_rich_text(html.escape(eq_title), col_w[0] - 2.0 * pad_x, f_name, line_spacing=1.18)
            eq_lay = None
            img_size: Optional[tuple[float, float]] = None
            if img is not None:
                src_w, src_h = native_pt if native_pt is not None else (float(img.width()), float(img.height()))
                scale_r = min(1.0, max_eq_w / max(1.0, src_w))
                img_size = (src_w * scale_r, src_h * scale_r)
                right_h = img_size[1]
            else:
                eq_lay = self.layout_rich_text(eq_html or "", max_eq_w, f_eq, line_spacing=1.22)
                right_h = eq_lay.total_height_pt
            row_h = max(24.0, max(name_lay.total_height_pt, right_h) + 2.0 * pad_y)
            measured.append((name_lay, img, img_size, eq_lay, row_h))

        total_est = self.section_heading_height() + hdr_h + sum(m[4] for m in measured)
        first_h = measured[0][4] if measured else 0.0
        if total_est <= (self.content_bottom - self.CONTENT_TOP_NEXT):
            self.ensure_space(total_est)
        else:
            self.ensure_space(self.section_heading_height() + hdr_h + first_h)
        self.draw_section_heading(heading)

        def draw_hdr() -> None:
            self._draw_table_row(
                self.MARGIN_X, self.y, hdr_h, headers, hdr_lays, col_w,
                bg_hex=_HEADER_BG, border_hex=_BORDER, pad_x=pad_x, pad_y=pad_y,
            )
            self.y += hdr_h

        draw_hdr()
        for r_idx, (name_lay, img, img_size, eq_lay, row_h) in enumerate(measured):
            if self.y + row_h > self.content_bottom:
                self.new_page()
                draw_hdr()
            bg = _ZEBRA_BG if r_idx % 2 == 1 else _WHITE
            self.fill_round_rect(self.MARGIN_X, self.y, col_w[0], row_h, 0.0, bg, _BORDER, border_w_pt=0.5)
            self.draw_rich_layout(
                name_lay,
                self.MARGIN_X + pad_x,
                self.y + pad_y,
                col_w[0] - 2.0 * pad_x,
                f_name,
                _INK,
                valign="middle",
                box_h_pt=row_h - 2.0 * pad_y,
            )
            rx = self.MARGIN_X + col_w[0]
            self.fill_round_rect(rx, self.y, col_w[1], row_h, 0.0, bg, _BORDER, border_w_pt=0.5)
            if img is not None and img_size is not None:
                self.draw_image_fit(
                    img,
                    rx + pad_x,
                    self.y + pad_y,
                    max_eq_w,
                    row_h - 2.0 * pad_y,
                    native_pt_size=img_size,
                    align_x="left",
                    align_y="middle",
                )
            elif eq_lay is not None:
                self.draw_rich_layout(
                    eq_lay,
                    rx + pad_x,
                    self.y + pad_y,
                    max_eq_w,
                    f_eq,
                    _INK,
                    valign="middle",
                    box_h_pt=row_h - 2.0 * pad_y,
                )
            self.y += row_h
        self.y += 8.0

    def render_all(self) -> int:
        self._draw_title_banner()
        self._draw_schematic_section()
        self._draw_kpi_grid()
        self._draw_lna_comparison()
        self._draw_linearity_and_link_budget()
        self._draw_stage_tables()
        self._draw_diagnostics()
        self._draw_charts()
        self._draw_equations_appendix()
        return self.page_num


def _configure_pdf_writer(writer: QPdfWriter, title: str, creator: str) -> None:
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(0.0, 0.0, 0.0, 0.0), QPageLayout.Unit.Point)
    writer.setResolution(300)
    writer.setTitle(title)
    writer.setCreator(creator)


def export_lab_report_pdf(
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
    """Export a formatted multi-page 300 DPI vector A4 PDF receiver lab report."""
    from datetime import datetime

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    timestamp = generated_at or datetime.now().strftime("%Y-%m-%d %H:%M")
    title = f"{app_name} Lab Report — {analysis.topology_name}"
    creator = f"{app_name} v{app_version}"

    # Pass 1: exact page-count measurement using an in-memory QPdfWriter at 300 DPI
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    try:
        measure_writer = QPdfWriter(buf)
        _configure_pdf_writer(measure_writer, title, creator)
        measure_painter = QPainter(measure_writer)
        if not measure_painter.isActive():
            raise OSError("Failed to initialize offscreen PDF measurement painter.")
        try:
            pass1 = _PdfReportCanvas(
                measure_writer,
                measure_painter,
                topology=topology,
                analysis=analysis,
                report=report,
                schematic_png_bytes=schematic_png_bytes,
                chart_images=chart_images,
                equation_images=equation_images,
                app_name=app_name,
                app_version=app_version,
                timestamp=timestamp,
                total_pages=None,
            )
            total_pages = pass1.render_all()
        finally:
            measure_painter.end()
    finally:
        buf.close()

    # Pass 2: final vector PDF output with exact "Page X / Y" footers
    final_writer = QPdfWriter(str(target))
    _configure_pdf_writer(final_writer, title, creator)
    final_painter = QPainter(final_writer)
    if not final_painter.isActive():
        raise OSError(f"Failed to initialize PDF writer for '{target}'.")
    try:
        pass2 = _PdfReportCanvas(
            final_writer,
            final_painter,
            topology=topology,
            analysis=analysis,
            report=report,
            schematic_png_bytes=schematic_png_bytes,
            chart_images=chart_images,
            equation_images=equation_images,
            app_name=app_name,
            app_version=app_version,
            timestamp=timestamp,
            total_pages=total_pages,
        )
        pass2.render_all()
    finally:
        final_painter.end()

    if not target.exists() or target.stat().st_size == 0:
        raise OSError(f"Failed to write PDF report to '{target}'.")
    return target
