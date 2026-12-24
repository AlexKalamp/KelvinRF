"""Offline Matplotlib mathtext-to-HiDPI-PNG LaTeX equation renderer for Qt widgets & HTML."""

from __future__ import annotations

import base64
from functools import lru_cache
import html
import io
import math
import struct

from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.mathtext import MathTextParser
from PySide6.QtGui import QPixmap

_BASE_DPI = 96.0


def render_latex_png(
    latex: str,
    *,
    fontsize: float = 11.5,
    color: str | None = None,
    dpi: int = 192,
) -> tuple[bytes, int, int]:
    """Render a LaTeX expression to PNG, defaulting to active theme math ink."""
    # Epilyoyme to trexon math_ink PRIN to cached call gia na mh moirazetai to LRU
    # cache lathos xrwma otan o xristis allazei dark/light theme.
    if color is None:
        from src.gui.theme import COLORS

        color = COLORS["math_ink"]
    return _render_latex_png_cached(latex, fontsize=fontsize, color=color, dpi=dpi)


# LRU cache apofeygei epanalamvanomeno Matplotlib mathtext rendering se tooltips/dialogs.
@lru_cache(maxsize=512)
def _render_latex_png_cached(
    latex: str,
    *,
    fontsize: float = 11.5,
    color: str = "#E0F2FE",
    dpi: int = 192,
) -> tuple[bytes, int, int]:
    """Render a single-line LaTeX math expression to PNG bytes and logical (w, h).

    Uses Matplotlib's built-in STIX mathtext engine (no external LaTeX binary needed)
    at HiDPI resolution and returns the PNG payload plus CSS/Qt logical pixel dimensions.
    """
    expr = latex.strip()
    if expr.startswith("$") and expr.endswith("$") and len(expr) >= 2:
        expr = expr[1:-1].strip()
    if not expr:
        raise ValueError("LaTeX expression must not be empty.")

    prop = FontProperties(size=fontsize, math_fontfamily="stix")
    # Metrame akrivws (width, height, depth) se points (72 dpi) wste to figure na
    # xwraei sfrichta kai to y=depth/height na mhn kovei subscripts h descenders.
    parser = MathTextParser("path")
    width, height, depth, _, _ = parser.parse(f"${expr}$", dpi=72, prop=prop)
    width = max(width, 1.0)
    height = max(height, 1.0)

    fig = Figure(figsize=(width / 72.0, height / 72.0), facecolor="none")
    fig.text(0.0, depth / height, f"${expr}$", fontproperties=prop, color=color)
    buf = io.BytesIO()
    fig.savefig(
        buf,
        dpi=dpi,
        format="png",
        transparent=True,
        facecolor="none",
        edgecolor="none",
    )
    png_bytes = buf.getvalue()

    if len(png_bytes) < 24 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Matplotlib mathtext did not emit a valid PNG payload.")

    # Diavazoyme ta pragmatika pixel dimensions apo to PNG IHDR chunk (bytes 16..24,
    # big-endian uint32) kai diairoyme me dpi/_BASE_DPI gia logical Qt/CSS megethi.
    px_w, px_h = struct.unpack(">II", png_bytes[16:24])
    scale = dpi / _BASE_DPI
    logical_w = max(1, round(px_w / scale))
    logical_h = max(1, round(px_h / scale))
    return png_bytes, logical_w, logical_h


def latex_img_html(
    latex: str,
    *,
    fontsize: float = 11.5,
    color: str | None = None,
    dpi: int = 192,
    alt: str = "",
    block: bool = True,
) -> str:
    """Return an HTML `<img>` tag (optionally wrapped in `<div class='eq-line'>`) for LaTeX."""
    try:
        png_bytes, logical_w, logical_h = render_latex_png(
            latex, fontsize=fontsize, color=color, dpi=dpi
        )
    except (ValueError, RuntimeError):
        # Fallback se escaped plain <code> oste mia asyntakth eksiswsh na mhn rixnei to UI.
        fallback = html.escape(alt or latex, quote=True)
        return f"<div class='eq-line'><code>{fallback}</code></div>" if block else f"<code>{fallback}</code>"

    # Inline base64 data URI gia plhrws offline HTML tooltips/dialogs xwris temp arxeia.
    b64 = base64.b64encode(png_bytes).decode("ascii")
    alt_esc = html.escape(alt or latex, quote=True)
    img = (
        f"<img src=\"data:image/png;base64,{b64}\" "
        f"width=\"{logical_w}\" height=\"{logical_h}\" "
        f"alt=\"{alt_esc}\" style=\"vertical-align:middle;\" />"
    )
    if block:
        return f"<div class=\"eq-line\" style=\"margin:4px 0;\">{img}</div>"
    return img


def render_latex_pixmap(
    latex: str,
    *,
    fontsize: float = 10.5,
    color: str | None = None,
    dpi: int = 192,
) -> QPixmap:
    """Render a LaTeX math expression into a HiDPI-aware QPixmap for QLabel display."""
    png_bytes, _logical_w, _logical_h = render_latex_png(
        latex, fontsize=fontsize, color=color, dpi=dpi
    )
    pm = QPixmap()
    pm.loadFromData(png_bytes, "PNG")
    # Orizoyme DPR (px 192/96 = 2.0) wste to QLabel na emfanizei crisp Retina bitmap
    # sto swsto logical megethos kai oxi diplasio.
    pm.setDevicePixelRatio(dpi / _BASE_DPI)
    return pm


def latex_num(
    val: float,
    decimals: int = 2,
    *,
    signed: bool = False,
    sci_threshold: tuple[float, float] = (1e-3, 1e5),
) -> str:
    """Format a numeric scalar cleanly for insertion inside Matplotlib LaTeX math strings."""
    if math.isnan(val):
        return r"\mathrm{NaN}"
    if math.isinf(val):
        if val < 0.0:
            return r"-\infty"
        return r"+\infty" if signed else r"\infty"

    # Exafanizoyme to arnitiko mhden (-0.0) prin to formatting mesa se eksiswseis LaTeX.
    if val == 0.0:
        val = 0.0
    abs_v = abs(val)
    if abs_v > 0.0 and (abs_v < sci_threshold[0] or abs_v >= sci_threshold[1]):
        sci_dec = max(decimals, 2)
        mantissa_s, exp_s = f"{val:.{sci_dec}e}".split("e")
        exp_int = int(exp_s)
        prefix = "+" if (signed and val > 0.0) else ""
        return rf"{prefix}{mantissa_s} \times 10^{{{exp_int}}}"

    spec = f"+.{decimals}f" if signed else f".{decimals}f"
    return format(val, spec)


_REPORT_EQUATIONS: tuple[tuple[str, str, str], ...] = (
    (
        "Boltzmann & Reference Constants",
        "Σταθερά Boltzmann & Θερμοκρασία Αναφοράς",
        r"k_B = 1.380649 \times 10^{-23}\ \mathrm{J/K}\; (-228.60\ \mathrm{dBW/Hz/K}),\quad T_0 = 290.0\ \mathrm{K}",
    ),
    (
        "Noise Figure ↔ Equivalent Temp",
        "Δείκτης Θορύβου NF ↔ Θερμοκρασία Θορύβου Te",
        r"F = 1 + \frac{T_e}{T_0},\quad \mathrm{NF} = 10\log_{10}(F)\ [\mathrm{dB}],\quad T_e = T_0\!\left(10^{\mathrm{NF}/10} - 1\right)",
    ),
    (
        "Passive Lossy Line (Attenuator)",
        "Παθητική Γραμμή Απωλειών (Εξασθενητής)",
        r"L = 10^{L_{\mathrm{dB}}/10},\quad G = \frac{1}{L},\quad T_e = (L - 1)\,T_{\mathrm{phys}}",
    ),
    (
        "Friis Composite Noise Temp",
        "Σύνθετη Θερμοκρασία Θορύβου Friis",
        r"T_{\mathrm{comp}} = T_{e1} + \frac{T_{e2}}{G_1} + \frac{T_{e3}}{G_1 G_2} + \cdots,\quad F_{\mathrm{comp}} = 1 + \frac{T_{\mathrm{comp}}}{T_0}",
    ),
    (
        "System Noise Temp & Figure of Merit",
        "Θερμοκρασία Θορύβου Συστήματος & G/T",
        r"T_{\mathrm{sys}} = T_{A,\mathrm{eff}} + T_{\mathrm{comp}},\quad \frac{G}{T} = G_{\mathrm{rx,eff}} - 10\log_{10}(T_{\mathrm{sys}})\ [\mathrm{dB/K}]",
    ),
    (
        "Noise Power & Output SNR",
        "Ισχύς Θορύβου & SNR Εξόδου",
        r"N_0 = k_B\,T_{\mathrm{sys}}\,G_{\mathrm{tot}},\quad N = N_0\,B,\quad \mathrm{SNR}_{\mathrm{out}} = \frac{S_{\mathrm{out}}}{N_{\mathrm{out}}},\quad \Delta\mathrm{SNR} = \mathrm{SNR}_{\mathrm{out}} - \mathrm{SNR}_{\mathrm{in}}",
    ),
    (
        "Polarization Mismatch & BPF Selectivity",
        "Ασυμφωνία Πόλωσης & Επιλεκτικότητα BPF",
        r"L_{\mathrm{pol}} = -20\log_{10}(\cos\psi_p)\ [\mathrm{dB}],\quad B_{\mathrm{eff}} = \min(B_{\mathrm{ant}},\, B_{\mathrm{BPF}}),\quad f_{\mathrm{img}} = |2f_{\mathrm{LO}} - f_{\mathrm{in}}|",
    ),
    (
        "Cascaded Linearity (IIP3, P1dB) & SFDR",
        "Αθροιστική Γραμμικότητα (IIP3, P1dB) & SFDR",
        r"\frac{1}{\mathrm{IIP}_{3,\mathrm{cas}}} = \sum_k \frac{G_{\mathrm{prev},k}}{\mathrm{IIP}_{3,k}},\quad \mathrm{MDS} = 10\log_{10}(k_B T_{\mathrm{sys}} B) + 30,\quad \mathrm{SFDR} = \frac{2}{3}\left(\mathrm{IIP}_{3,\mathrm{cas}} - \mathrm{MDS}\right)",
    ),
    (
        "Free-Space Path Loss & Downlink Eb/N0 Margin",
        "Απώλεια FSPL & Περιθώριο Ζεύξης Eb/N0",
        r"\mathrm{FSPL} = 20\log_{10}\!\left(\frac{4\pi d f}{c}\right),\quad \frac{E_b}{N_0} = \frac{C}{N_0} - 10\log_{10}(R_b),\quad M_{\mathrm{link}} = \frac{E_b}{N_0} - \left(\frac{E_b}{N_0}\right)_{\mathrm{req}}",
    ),
)


def render_report_equations_pngs() -> list[tuple[str, bytes, int, int]]:
    """Pre-render the lab report appendix equations in dark ink for light-paper HTML/PDF."""
    from src.i18n import L

    out: list[tuple[str, bytes, int, int]] = []
    for title_en, title_el, latex in _REPORT_EQUATIONS:
        # Panta skouro melani (#0F172A) gia ta HTML/PDF reports epeidh typwnontai se leyko xarti.
        png_bytes, logical_w, logical_h = render_latex_png(
            latex, fontsize=10.0, color="#0F172A", dpi=192
        )
        out.append((L(title_en, title_el), png_bytes, logical_w, logical_h))
    return out
