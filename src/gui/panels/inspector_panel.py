"""Right-hand parameter inspector panel for editing receiver block properties."""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.engine.calculator import StageMetrics
from src.engine.constants import (
    DEFAULT_RAIN_TEMP_K,
    MODCOD_PRESETS,
    antenna_temp_with_rain,
    compute_downlink_received_power_dbw,
    dbm_to_dbw,
    dbw_to_dbm,
    dbw_to_watts,
    format_frequency,
    free_space_path_loss_db,
    nf_db_to_factor,
    nf_db_to_temp,
    polarization_mismatch_loss_db,
    temp_to_factor,
    temp_to_nf_db,
    watts_to_dbw,
    xpd_from_axial_ratio_db,
)
from src.engine.models import (
    ActiveStageBlock,
    BandPassFilterBlock,
    BlockType,
    CableBlock,
    ConnectionKind,
    DiplexerOMTBlock,
    LNABlock,
    LNBBlock,
    LocalOscillatorBlock,
    MixerBlock,
    MixerSideband,
    PassiveStageBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
    NoiseInputMode,
)
from src.gui.glossary import (
    bind_glossary,
    make_formula_banner,
    make_glossary_label,
    refresh_glossary_widgets,
)
from src.gui.theme import BLOCK_COLORS, BLOCK_LABELS, COLORS
from src.i18n import L, greek_upper


_FREQ_UNITS: list[tuple[str, float]] = [
    ("GHz", 1e9),
    ("MHz", 1e6),
    ("kHz", 1e3),
    ("Hz", 1.0),
]


def _best_freq_unit_index(freq_hz: float) -> int:
    """Choose the most readable frequency unit index for a given value in Hz."""
    abs_hz = abs(freq_hz)
    if abs_hz >= 1e9:
        return 0  # GHz
    if abs_hz >= 1e6:
        return 1  # MHz
    if abs_hz >= 1e3:
        return 2  # kHz
    return 3  # Hz


def _populate_freq_combo(combo: QComboBox) -> None:
    """Populate a frequency unit combo box with scale factors in Hz."""
    combo.clear()
    for label, scale in _FREQ_UNITS:
        combo.addItem(label, scale)


class _ScientificPowerSpinBox(QDoubleSpinBox):
    """Double spin box supporting scientific notation and ±1 dB stepping in Watts."""

    MIN_WATTS: float = 1e-30
    MAX_WATTS: float = 1e10

    non_positive_rejected = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._scientific: bool = False

    def set_scientific_mode(self, enabled: bool) -> None:
        """Toggle between standard fixed-point (dBW/dBm) and scientific notation (W)."""
        self._scientific = bool(enabled)
        self.updateGeometry()

    def textFromValue(self, val: float) -> str:
        if not self._scientific:
            return super().textFromValue(val)
        return f"{val:.3e}"

    def valueFromText(self, text: str) -> float:
        if not self._scientific:
            return super().valueFromText(text)
        try:
            val = float(text.strip())
        except ValueError:
            return self.value()
        if math.isfinite(val) and val > 0.0:
            return val
        return self.value()

    def validate(self, text: str, pos: int) -> tuple[QValidator.State, str, int]:
        # Sti leitourgia W (scientific notation), epitrepoume Intermediate katastaseis
        # opos "e", "+", "-" i "0" gia na mporei o xristis na pliktrologisei px "1.5e-12"
        # xaraktera-xaraktera, eno aporriptoume arnhtika simia kai '_' (Python literal separator).
        if not self._scientific:
            return super().validate(text, pos)
        s = text.strip()
        if s in ("", "+", ".", "+."):
            return (QValidator.State.Intermediate, text, pos)
        if s.startswith("-") or "_" in s:
            return (QValidator.State.Invalid, text, pos)
        lower = s.lower()
        if "e" in lower:
            mantissa, exponent = lower.split("e", 1)
            if mantissa in ("", "+", ".", "+."):
                return (QValidator.State.Invalid, text, pos)
            try:
                m_val = float(mantissa)
            except ValueError:
                return (QValidator.State.Invalid, text, pos)
            if not math.isfinite(m_val) or m_val < 0.0:
                return (QValidator.State.Invalid, text, pos)
            if exponent in ("", "+", "-"):
                return (QValidator.State.Intermediate, text, pos)
            exp_digits = exponent[1:] if exponent[:1] in ("+", "-") else exponent
            if not exp_digits.isdigit():
                return (QValidator.State.Invalid, text, pos)
        try:
            val = float(s)
        except ValueError:
            return (QValidator.State.Invalid, text, pos)
        if not math.isfinite(val) or val < 0.0:
            return (QValidator.State.Invalid, text, pos)
        if val == 0.0:
            return (QValidator.State.Intermediate, text, pos)
        if val < self.minimum() or val > self.maximum():
            return (QValidator.State.Intermediate, text, pos)
        return (QValidator.State.Acceptable, text, pos)

    def fixup(self, text: str) -> str:
        # An o xristis afisei timi <= 0 W, ekkempoume non_positive_rejected oste
        # na emfanistei proeidopoiisi kai na kratithei i proigoumeni egkuri isxys.
        if not self._scientific:
            return super().fixup(text)
        s = text.strip()
        if "_" in s:
            return self.textFromValue(self.value())
        try:
            val = float(s)
        except ValueError:
            return self.textFromValue(self.value())
        if math.isfinite(val) and val <= 0.0:
            self.non_positive_rejected.emit()
            return self.textFromValue(self.value())
        if math.isfinite(val) and val > 0.0:
            clamped = min(max(val, self.minimum()), self.maximum())
            return self.textFromValue(clamped)
        return self.textFromValue(self.value())

    def setValue(self, val: float) -> None:
        if self._scientific and (not math.isfinite(val) or val <= 0.0):
            self.non_positive_rejected.emit()
            return
        super().setValue(val)

    def stepBy(self, steps: int) -> None:
        # Se Watt i isxys kalyptei 40 taxeis megethous: to +/-1 dB logarithmiko vima
        # (10**(steps * 0.1)) einai poly pio fysiko apo ena grammiko singleStep.
        if not self._scientific:
            super().stepBy(steps)
            return
        if steps == 0:
            return
        next_val = self.value() * (10.0 ** (steps * 0.1))
        next_val = min(max(next_val, self.minimum()), self.maximum())
        self.setValue(next_val)


class InspectorPanel(QFrame):
    """Context-sensitive inspector for editing the currently selected RF block."""

    blockModified = Signal(str)
    reorderRequested = Signal(str, int)
    deleteRequested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("panelSurface")
        self.setMinimumWidth(300)
        self.setMaximumWidth(460)

        self._block: Optional[ReceiverBlock] = None
        self._topology: Optional[ReceiverTopology] = None
        self._stage_metrics: Optional[StageMetrics] = None
        # Guard kata tis anadromis (recursion): oso kanoume sync model->UI i NF<->Te
        # den prepei na pyrodotountai pseudeis signal edits kai eggrafes Undo.
        self._syncing: bool = False
        # Meta apo fixup() gia <= 0 W, i Qt mporei na steilei ena kathysterimeno
        # valueChanged gia tin idia epanaferomeni timi; auta ta flags to agnooun.
        self._ignore_post_fixup_power_change: bool = False
        self._post_fixup_expected_watts: Optional[float] = None
        self._current_power_unit: str = "dBW"
        self._current_rf_scale: float = 1e9
        self._current_bw_scale: float = 1e6
        self._current_lo_scale: float = 1e9
        self._current_lnb_lo_scale: float = 1e9
        self._current_bpf_fc_scale: float = 1e9
        self._current_bpf_bw_scale: float = 1e6

        self._build_ui()
        self._connect_signals()
        self.set_block(None)

    def _reg_tr(self, widget: object, prop: str, en: str, el: str) -> None:
        # Mhtroo metafrasis (live retranslation registry): apothikeuoume (widget, setter, en, el)
        # oste i allagi glossas na enimeronei ta panta xoris rebuild tou UI.
        getattr(widget, prop)(L(en, el))
        self._tr_entries.append((widget, prop, en, el))

    def _add_tr_row(
        self,
        form: QFormLayout,
        en: str,
        el: str,
        field,
        glossary_key: Optional[str] = None,
    ) -> None:
        lbl = (
            make_glossary_label(L(en, el), glossary_key)
            if glossary_key
            else QLabel(L(en, el))
        )
        lbl.setWordWrap(True)
        self._tr_entries.append((lbl, "setText", en, el))
        form.addRow(lbl, field)

    def _reg_combo_items(
        self, combo: QComboBox, items: list[tuple[str, str, object]]
    ) -> None:
        # Antistoixo mhtroo gia QComboBox items oste na allazei mono to keimeno
        # kai na diatireitai to userData kai to currentIndex stin enallagi glossas.
        for idx, (en, el, data) in enumerate(items):
            combo.addItem(L(en, el), data)
            self._tr_combo_items.append((combo, idx, en, el))

    def _build_ui(self) -> None:
        self._tr_entries: list[tuple[object, str, str, str]] = []
        self._tr_combo_items: list[tuple[QComboBox, int, str, str]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(2, 0, 2, 0)
        header_lbl = QLabel()
        header_lbl.setObjectName("sectionHeader")
        self._reg_tr(header_lbl, "setText", "PARAMETER INSPECTOR", "ΕΠΙΘΕΩΡΗΤΗΣ ΠΑΡΑΜΕΤΡΩΝ")
        header_row.addWidget(header_lbl)
        header_row.addStretch()
        root.addLayout(header_row)

        self._main_stack = QStackedWidget()
        root.addWidget(self._main_stack, 1)

        # Page 0: Empty selection + quick NF <-> Te converter
        self._main_stack.addWidget(self._build_empty_page())

        # Page 1: Scrollable block parameter editor
        self._main_stack.addWidget(self._build_editor_page())

        # Enforce consistent C-locale decimal dots and shrink-friendly width policies
        # QLocale.c() epivallei teleia (.) sta dekadika anexartita apo to locale tou OS (px el_GR).
        # Ignored sizePolicy + minimumWidth(0) sto esoteriko QLineEdit tou QDoubleSpinBox
        # apotrepei ta makria noumera apo to na fouskonoun to steno sidebar, xoris na kovontai ta velakia.
        for spin in self.findChildren(QDoubleSpinBox):
            spin.setLocale(QLocale.c())
            spin.setMinimumWidth(75)
            spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for combo in self.findChildren(QComboBox):
            if combo.maximumWidth() > 200:
                combo.setMinimumWidth(85)
                combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for line_edit in self.findChildren(QLineEdit):
            line_edit.setMinimumWidth(
                0 if isinstance(line_edit.parentWidget(), QDoubleSpinBox) else 85
            )
            line_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        # WrapLongRows + AllNonFixedFieldsGrow: otan mikronei o xoros, ta labels
        # peftoun pano apo ta pedia anti na kovetai i forma i na emfanizetai orizontio scroll.
        for form in self.findChildren(QFormLayout):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setFieldGrowthPolicy(
                QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
            )
            form.setHorizontalSpacing(6)

    def _build_empty_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 4, 2, 4)
        layout.setSpacing(12)

        hint_card = QFrame()
        hint_card.setObjectName("elevatedCard")
        hint_layout = QVBoxLayout(hint_card)
        hint_layout.setContentsMargins(12, 12, 12, 12)
        hint_layout.setSpacing(6)

        self._hint_title = QLabel()
        self._reg_tr(self._hint_title, "setText", "No Block Selected", "Καμία Επιλεγμένη Βαθμίδα")
        self._hint_body = QLabel()
        self._reg_tr(
            self._hint_body,
            "setText",
            "Select any block on the canvas to edit its gain, noise figure, "
            "temperature, frequency, or sideband parameters in real time.\n\n"
            "Tip: Double-click an item in the left palette to append it, or drag "
            "from an output port (right dot) to an input port (left/bottom dot).",
            "Επιλέξτε οποιαδήποτε βαθμίδα στον καμβά για επεξεργασία απολαβής, δείκτη θορύβου, "
            "θερμοκρασίας, συχνότητας ή πλευρικής ζώνης σε πραγματικό χρόνο.\n\n"
            "Συμβουλή: Κάντε διπλό κλικ στην αριστερή παλέτα για προσθήκη ή σύρετε από θύρα "
            "εξόδου (δεξιά) σε θύρα εισόδου (αριστερά/κάτω).",
        )
        self._hint_body.setWordWrap(True)
        hint_layout.addWidget(self._hint_title)
        hint_layout.addWidget(self._hint_body)
        layout.addWidget(hint_card)

        # Quick NF <-> Te engineering converter
        conv_group = QGroupBox()
        self._reg_tr(
            conv_group,
            "setTitle",
            "Quick Converter: NF ↔ Noise Temp",
            "Μετατροπέας: NF ↔ Θερμ. Θορύβου",
        )
        conv_form = QFormLayout(conv_group)
        conv_form.setSpacing(8)

        conv_banner = make_formula_banner(
            r"F = 10^{\mathrm{NF}/10} = 1 + \frac{T_e}{T_0}",
            plain_alt="F = 10^(NF/10) = 1 + Te / T0 (T0 = 290 K)",
            fontsize=9.5,
        )
        conv_form.addRow(conv_banner)

        self.quick_nf_spin = QDoubleSpinBox()
        self.quick_nf_spin.setRange(0.0, 60.0)
        self.quick_nf_spin.setDecimals(3)
        self.quick_nf_spin.setSingleStep(0.1)
        self.quick_nf_spin.setSuffix(" dB")
        self.quick_nf_spin.setValue(3.0)
        bind_glossary(self.quick_nf_spin, "stage_nf")

        self.quick_te_spin = QDoubleSpinBox()
        self.quick_te_spin.setRange(0.0, 3.0e8)
        self.quick_te_spin.setDecimals(2)
        self.quick_te_spin.setSingleStep(5.0)
        self.quick_te_spin.setSuffix(" K")
        self.quick_te_spin.setValue(nf_db_to_temp(3.0))
        self.quick_te_spin.setMinimumWidth(90)
        self.quick_te_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.quick_te_spin, "stage_te")

        self.quick_factor_lbl = QLabel(f"F = {nf_db_to_factor(3.0):.4f}")
        self.quick_factor_lbl.setObjectName("monoTelemetry")
        bind_glossary(self.quick_factor_lbl, "stage_f")

        self._add_tr_row(conv_form, "Noise Figure (NF):", "Δείκτης Θορύβου (NF):", self.quick_nf_spin, "stage_nf")
        self._add_tr_row(conv_form, "Noise Temp (T<sub>e</sub>):", "Θερμ. Θορύβου (T<sub>e</sub>):", self.quick_te_spin, "stage_te")
        self._add_tr_row(conv_form, "Noise Factor (F):", "Συντελεστής Θορύβου (F):", self.quick_factor_lbl, "stage_f")

        self._quick_note = QLabel()
        self._reg_tr(
            self._quick_note,
            "setText",
            "Reference temperature T<sub>0</sub> = 290.0 K",
            "Θερμοκρασία αναφοράς T<sub>0</sub> = 290.0 K",
        )
        self._quick_note.setTextFormat(Qt.TextFormat.RichText)
        conv_form.addRow(self._quick_note)
        layout.addWidget(conv_group)

        layout.addStretch()
        self._apply_empty_page_theme()
        return page

    def _apply_empty_page_theme(self) -> None:
        self._hint_title.setStyleSheet(
            f"font-size: 13px; font-weight: 700; color: {COLORS['text_primary']};"
        )
        self._hint_body.setStyleSheet(
            f"font-size: 12px; color: {COLORS['text_secondary']};"
        )
        self.quick_factor_lbl.setStyleSheet(f"color: {COLORS['accent']};")
        self._quick_note.setStyleSheet(f"font-size: 11px; color: {COLORS['text_muted']};")

    def refresh_theme(self) -> None:
        """Refresh inspector cards, formula banners, glossary tooltips, and active readouts."""
        self._apply_empty_page_theme()
        self.block_id_lbl.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 11px;"
        )
        secondary_css = f"color: {COLORS['text_secondary']};"
        self.rain_preview_lbl.setStyleSheet(secondary_css)
        self.lb_preview_lbl.setStyleSheet(secondary_css)
        self.mixer_conv_lbl.setStyleSheet(secondary_css)
        self.dip_xpd_lbl.setStyleSheet(secondary_css)
        if self._block is not None:
            self.set_block(self._block, self._topology, self._stage_metrics)
        else:
            self.type_badge_lbl.setStyleSheet(
                f"background-color: {COLORS['bg_card_alt']}; "
                f"border: 1px solid {COLORS['border_strong']}; "
                f"border-radius: 5px; padding: 3px 8px; font-weight: 700; font-size: 11px;"
            )
        refresh_glossary_widgets(self)

    def retranslate_ui(self) -> None:
        """Refresh all inspector headings, labels, tooltips, and readouts for active language."""
        for widget, prop, en, el in self._tr_entries:
            getattr(widget, prop)(L(en, el))
        for combo, idx, en, el in self._tr_combo_items:
            combo.setItemText(idx, L(en, el))
        try:
            factor = nf_db_to_factor(self.quick_nf_spin.value())
            self.quick_factor_lbl.setText(f"F = {factor:.4f}")
        except ValueError:
            self.quick_factor_lbl.setText(f"F = {L('invalid', 'μη έγκυρο')}")
        self.refresh_theme()

    def _build_editor_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        container = QWidget()
        container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(2, 2, 6, 8)
        layout.setSpacing(10)

        # Selected block badge + action bar
        top_card = QFrame()
        top_card.setObjectName("elevatedCard")
        top_layout = QVBoxLayout(top_card)
        top_layout.setContentsMargins(10, 10, 10, 10)
        top_layout.setSpacing(8)

        title_row = QHBoxLayout()
        self.type_badge_lbl = QLabel("BLOCK")
        self.type_badge_lbl.setStyleSheet(
            f"background-color: {COLORS['bg_card_alt']}; "
            f"border: 1px solid {COLORS['border_strong']}; "
            f"border-radius: 5px; padding: 3px 8px; font-weight: 700; font-size: 11px;"
        )
        self.block_id_lbl = QLabel("")
        self.block_id_lbl.setObjectName("monoTelemetry")
        self.block_id_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
        title_row.addWidget(self.type_badge_lbl)
        title_row.addStretch()
        title_row.addWidget(self.block_id_lbl)
        top_layout.addLayout(title_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(5)
        self.move_up_btn = QPushButton()
        self.move_up_btn.setObjectName("compactButton")
        self.move_up_btn.setMinimumWidth(0)
        self._reg_tr(self.move_up_btn, "setText", "↑ Earlier", "↑ Νωρίτερα")
        self._reg_tr(
            self.move_up_btn,
            "setToolTip",
            "Move this stage one position closer to the antenna",
            "Μετακίνηση βαθμίδας μία θέση πιο κοντά στην κεραία",
        )
        self.move_down_btn = QPushButton()
        self.move_down_btn.setObjectName("compactButton")
        self.move_down_btn.setMinimumWidth(0)
        self._reg_tr(self.move_down_btn, "setText", "↓ Later", "↓ Αργότερα")
        self._reg_tr(
            self.move_down_btn,
            "setToolTip",
            "Move this stage one position closer to the output",
            "Μετακίνηση βαθμίδας μία θέση πιο κοντά στην έξοδο",
        )
        self.delete_btn = QPushButton()
        self.delete_btn.setObjectName("dangerButton")
        self.delete_btn.setMinimumWidth(0)
        self._reg_tr(self.delete_btn, "setText", "Delete", "Διαγραφή")
        self._reg_tr(
            self.delete_btn,
            "setToolTip",
            "Remove this block from the topology",
            "Αφαίρεση αυτής της βαθμίδας από την τοπολογία",
        )
        btn_row.addWidget(self.move_up_btn, 1)
        btn_row.addWidget(self.move_down_btn, 1)
        btn_row.addWidget(self.delete_btn, 0)
        top_layout.addLayout(btn_row)
        layout.addWidget(top_card)

        # Common fields: Name + Enabled
        common_group = QGroupBox()
        self._reg_tr(common_group, "setTitle", "General", "Γενικά")
        common_form = QFormLayout(common_group)
        common_form.setSpacing(8)

        self.name_edit = QLineEdit()
        self._reg_tr(self.name_edit, "setPlaceholderText", "Stage label", "Όνομα βαθμίδας")
        self.enabled_check = QCheckBox()
        self._reg_tr(
            self.enabled_check,
            "setText",
            "Enabled in receiver chain",
            "Ενεργή στην αλυσίδα δέκτη",
        )
        self._add_tr_row(common_form, "Name:", "Όνομα:", self.name_edit)
        common_form.addRow("", self.enabled_check)
        layout.addWidget(common_group)

        # Type-specific editor sub-stack
        self._type_stack = QStackedWidget()
        self._type_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._type_stack.addWidget(self._build_antenna_editor())
        self._type_stack.addWidget(self._build_cable_editor())
        self._type_stack.addWidget(self._build_active_stage_editor())
        self._type_stack.addWidget(self._build_lo_editor())
        self._type_stack.addWidget(self._build_bpf_editor())
        self._type_stack.addWidget(self._build_diplexer_editor())
        layout.addWidget(self._type_stack)

        layout.addStretch()
        scroll.setWidget(container)
        return scroll

    def _build_antenna_editor(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        rf_group = QGroupBox()
        self._reg_tr(rf_group, "setTitle", "Antenna && Input Signal", "Κεραία && Σήμα Εισόδου")
        form = QFormLayout(rf_group)
        form.setSpacing(8)
        self._ant_form = form

        self.ant_temp_spin = QDoubleSpinBox()
        self.ant_temp_spin.setRange(-1_000.0, 100_000.0)
        self.ant_temp_spin.setDecimals(2)
        self.ant_temp_spin.setSingleStep(5.0)
        self.ant_temp_spin.setSuffix(" K")
        bind_glossary(self.ant_temp_spin, "t_ant")

        self.ant_gain_spin = QDoubleSpinBox()
        self.ant_gain_spin.setRange(-50.0, 120.0)
        self.ant_gain_spin.setDecimals(2)
        self.ant_gain_spin.setSingleStep(0.5)
        self.ant_gain_spin.setSuffix(" dBi")
        bind_glossary(self.ant_gain_spin, "ant_gain")

        # Signal power with unit selector
        power_row = QHBoxLayout()
        power_row.setSpacing(6)
        self.ant_power_spin = _ScientificPowerSpinBox()
        self.ant_power_spin.setRange(-300.0, 130.0)
        self.ant_power_spin.setDecimals(2)
        self.ant_power_spin.setSingleStep(1.0)
        bind_glossary(self.ant_power_spin, "signal_power")
        self.ant_power_unit = QComboBox()
        self.ant_power_unit.addItems(["dBW", "dBm", "W"])
        self.ant_power_unit.setFixedWidth(74)
        power_row.addWidget(self.ant_power_spin, 1)
        power_row.addWidget(self.ant_power_unit)

        self.ant_power_warn_lbl = QLabel("")
        self.ant_power_warn_lbl.setWordWrap(True)
        self.ant_power_warn_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ant_power_warn_lbl.setStyleSheet(f"color: {COLORS['error']}; font-size: 11px;")
        self.ant_power_warn_lbl.setVisible(False)

        # RF center frequency with unit selector
        rf_row = QHBoxLayout()
        rf_row.setSpacing(6)
        self.ant_rf_spin = QDoubleSpinBox()
        self.ant_rf_spin.setRange(0.0, 1e12)
        self.ant_rf_spin.setDecimals(4)
        self.ant_rf_spin.setSingleStep(0.1)
        self.ant_rf_spin.setMinimumWidth(90)
        self.ant_rf_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.ant_rf_spin, "rf_freq")
        self.ant_rf_unit = QComboBox()
        _populate_freq_combo(self.ant_rf_unit)
        self.ant_rf_unit.setFixedWidth(74)
        rf_row.addWidget(self.ant_rf_spin, 1)
        rf_row.addWidget(self.ant_rf_unit)

        # Receiver bandwidth with unit selector
        bw_row = QHBoxLayout()
        bw_row.setSpacing(6)
        self.ant_bw_spin = QDoubleSpinBox()
        self.ant_bw_spin.setRange(0.0, 1e12)
        self.ant_bw_spin.setDecimals(4)
        self.ant_bw_spin.setSingleStep(1.0)
        self.ant_bw_spin.setMinimumWidth(90)
        self.ant_bw_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.ant_bw_spin, "bandwidth")
        self.ant_bw_unit = QComboBox()
        _populate_freq_combo(self.ant_bw_unit)
        self.ant_bw_unit.setCurrentIndex(1)  # MHz default
        self.ant_bw_unit.setFixedWidth(74)
        bw_row.addWidget(self.ant_bw_spin, 1)
        bw_row.addWidget(self.ant_bw_unit)

        self.ant_loss_spin = QDoubleSpinBox()
        self.ant_loss_spin.setRange(-10.0, 100.0)
        self.ant_loss_spin.setDecimals(2)
        self.ant_loss_spin.setSingleStep(0.1)
        self.ant_loss_spin.setSuffix(" dB")
        bind_glossary(self.ant_loss_spin, "ant_loss")

        self.ant_phys_temp_spin = QDoubleSpinBox()
        self.ant_phys_temp_spin.setRange(-100.0, 5_000.0)
        self.ant_phys_temp_spin.setDecimals(1)
        self.ant_phys_temp_spin.setSingleStep(5.0)
        self.ant_phys_temp_spin.setSuffix(" K")
        bind_glossary(self.ant_phys_temp_spin, "t_phys")

        self.ant_effective_lbl = QLabel("—")
        self.ant_effective_lbl.setObjectName("monoTelemetry")
        self.ant_effective_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.ant_effective_lbl.setWordWrap(True)
        self.ant_effective_lbl.setStyleSheet(f"color: {COLORS['accent']};")

        self._add_tr_row(form, "Antenna Temp (T<sub>A</sub>):", "Θερμ. Κεραίας (T<sub>A</sub>):", self.ant_temp_spin, "t_ant")
        self._add_tr_row(form, "Antenna Gain (G<sub>rx</sub>):", "Απολαβή Κεραίας (G<sub>rx</sub>):", self.ant_gain_spin, "ant_gain")
        self._add_tr_row(form, "Input Signal Power (S<sub>i</sub>):", "Ισχύς Σήματος Εισόδου (S<sub>i</sub>):", power_row, "signal_power")
        form.addRow(self.ant_power_warn_lbl)
        form.setRowVisible(self.ant_power_warn_lbl, False)
        self._add_tr_row(form, "RF Carrier Frequency:", "Συχνότητα Φέροντος RF:", rf_row, "rf_freq")
        self._add_tr_row(form, "Noise Bandwidth (B):", "Εύρος Ζώνης Θορύβου (B):", bw_row, "bandwidth")
        self._add_tr_row(form, "Feed / Internal Loss (L<sub>A</sub>):", "Απώλειες Τροφοδότη (L<sub>A</sub>):", self.ant_loss_spin, "ant_loss")
        self._add_tr_row(form, "Physical Temp (T<sub>phys</sub>):", "Φυσική Θερμ. (T<sub>phys</sub>):", self.ant_phys_temp_spin, "t_phys")
        self._add_tr_row(form, "Effective Output:", "Ενεργός Έξοδος:", self.ant_effective_lbl)
        layout.addWidget(rf_group)

        # Sky / Ground / Rain TA helper
        # Voithitikos ypologismos T_A me exasthenisi vroxis A (grammiko):
        # i vroxi ektos apo apoleia T_sky/A, prosthetei kai diko tis thermiko thoryvo T_m*(1 - 1/A).
        self.rain_group = QGroupBox()
        self._reg_tr(self.rain_group, "setTitle", "Sky, Ground && Rain Noise Helper", "Θόρυβος Ουρανού, Εδάφους && Βροχής")
        rain_form = QFormLayout(self.rain_group)
        rain_form.setSpacing(7)

        rain_banner = make_formula_banner(
            r"T_A = \frac{T_{\mathrm{sky}}}{A} + T_m\!\left(1 - \frac{1}{A}\right) + T_{\mathrm{ground}}",
            plain_alt="TA = T_sky/A + T_m*(1 - 1/A) + T_ground",
            fontsize=9.2,
        )
        rain_form.addRow(rain_banner)

        self.sky_temp_spin = QDoubleSpinBox()
        self.sky_temp_spin.setRange(0.0, 5_000.0)
        self.sky_temp_spin.setDecimals(1)
        self.sky_temp_spin.setSuffix(" K")
        self.sky_temp_spin.setValue(25.0)
        bind_glossary(self.sky_temp_spin, "t_sky")

        self.ground_temp_spin = QDoubleSpinBox()
        self.ground_temp_spin.setRange(0.0, 5_000.0)
        self.ground_temp_spin.setDecimals(1)
        self.ground_temp_spin.setSuffix(" K")
        self.ground_temp_spin.setValue(25.0)
        bind_glossary(self.ground_temp_spin, "t_ground")

        self.rain_loss_spin = QDoubleSpinBox()
        self.rain_loss_spin.setRange(0.0, 60.0)
        self.rain_loss_spin.setDecimals(2)
        self.rain_loss_spin.setSingleStep(0.5)
        self.rain_loss_spin.setSuffix(" dB")
        self.rain_loss_spin.setValue(0.0)
        bind_glossary(self.rain_loss_spin, "rain_atten")

        self.rain_phys_spin = QDoubleSpinBox()
        self.rain_phys_spin.setRange(1.0, 1_000.0)
        self.rain_phys_spin.setDecimals(1)
        self.rain_phys_spin.setSuffix(" K")
        self.rain_phys_spin.setValue(DEFAULT_RAIN_TEMP_K)
        bind_glossary(self.rain_phys_spin, "rain_temp")

        self.rain_preview_lbl = QLabel("T<sub>A</sub> ≈ 50.00 K")
        self.rain_preview_lbl.setObjectName("monoTelemetry")
        self.rain_preview_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.rain_preview_lbl.setWordWrap(True)
        self.rain_preview_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
        bind_glossary(self.rain_preview_lbl, "t_ant")

        self.rain_apply_btn = QPushButton()
        self._reg_tr(self.rain_apply_btn, "setText", "Apply Computed TA", "Εφαρμογή Υπολογισμένης TA")
        self.rain_apply_btn.setObjectName("primaryButton")

        self._add_tr_row(rain_form, "Sky Temp (T<sub>sky</sub>):", "Θερμ. Ουρανού (T<sub>sky</sub>):", self.sky_temp_spin, "t_sky")
        self._add_tr_row(rain_form, "Ground Spillover (T<sub>ground</sub>):", "Θερμ. Εδάφους (T<sub>ground</sub>):", self.ground_temp_spin, "t_ground")
        self._add_tr_row(rain_form, "Rain Fade (A<sub>rain</sub>):", "Εξασθένηση Βροχής (A<sub>rain</sub>):", self.rain_loss_spin, "rain_atten")
        self._add_tr_row(rain_form, "Rain Medium Temp (T<sub>m</sub>):", "Θερμ. Μέσου Βροχής (T<sub>m</sub>):", self.rain_phys_spin, "rain_temp")
        self._add_tr_row(rain_form, "Preview:", "Προεπισκόπηση:", self.rain_preview_lbl)
        rain_form.addRow(self.rain_apply_btn)
        layout.addWidget(self.rain_group)

        # Optional Downlink Link Budget (FSPL + Rain Fade + Eb/N0)
        # Otan energopoiithei, to Link Budget analamvanei ton elegxo ton S_i kai T_A
        # tis keraias (FSPL + orbit presets GEO/MEO/LEO + MODCOD <-> req. Eb/N0).
        self.link_budget_group = QGroupBox()
        self.link_budget_group.setCheckable(True)
        self.link_budget_group.setChecked(False)
        self._reg_tr(
            self.link_budget_group,
            "setTitle",
            "Downlink Link Budget (FSPL && Eb/N0)",
            "Ισοζύγιο Ζεύξης (FSPL && Eb/N0)",
        )
        lb_form = QFormLayout(self.link_budget_group)
        lb_form.setSpacing(7)

        orbit_row = QHBoxLayout()
        orbit_row.setSpacing(4)
        self.lb_geo_btn = QPushButton("GEO")
        self.lb_geo_btn.setObjectName("compactButton")
        self.lb_meo_btn = QPushButton("MEO")
        self.lb_meo_btn.setObjectName("compactButton")
        self.lb_leo_btn = QPushButton("LEO")
        self.lb_leo_btn.setObjectName("compactButton")
        self._reg_tr(self.lb_geo_btn, "setToolTip", "Geostationary slant range preset (37,500 km)", "Προεπιλογή απόστασης τροχιάς GEO (37.500 km)")
        self._reg_tr(self.lb_meo_btn, "setToolTip", "Medium-Earth Orbit slant range preset (20,200 km)", "Προεπιλογή απόστασης τροχιάς MEO (20.200 km)")
        self._reg_tr(self.lb_leo_btn, "setToolTip", "Low-Earth Orbit slant range preset (1,200 km)", "Προεπιλογή απόστασης τροχιάς LEO (1.200 km)")
        orbit_row.addWidget(self.lb_geo_btn)
        orbit_row.addWidget(self.lb_meo_btn)
        orbit_row.addWidget(self.lb_leo_btn)

        self.lb_eirp_spin = QDoubleSpinBox()
        self.lb_eirp_spin.setRange(-20.0, 120.0)
        self.lb_eirp_spin.setDecimals(2)
        self.lb_eirp_spin.setSingleStep(0.5)
        self.lb_eirp_spin.setSuffix(" dBW")
        self.lb_eirp_spin.setValue(52.0)
        bind_glossary(self.lb_eirp_spin, "eirp")

        self.lb_range_spin = QDoubleSpinBox()
        self.lb_range_spin.setRange(10.0, 500_000.0)
        self.lb_range_spin.setDecimals(1)
        self.lb_range_spin.setSingleStep(100.0)
        self.lb_range_spin.setSuffix(" km")
        self.lb_range_spin.setValue(37_500.0)
        bind_glossary(self.lb_range_spin, "fspl")

        self.lb_atm_spin = QDoubleSpinBox()
        self.lb_atm_spin.setRange(0.0, 50.0)
        self.lb_atm_spin.setDecimals(2)
        self.lb_atm_spin.setSingleStep(0.1)
        self.lb_atm_spin.setSuffix(" dB")
        self.lb_atm_spin.setValue(0.3)

        self.lb_rain_spin = QDoubleSpinBox()
        self.lb_rain_spin.setRange(0.0, 60.0)
        self.lb_rain_spin.setDecimals(2)
        self.lb_rain_spin.setSingleStep(0.5)
        self.lb_rain_spin.setSuffix(" dB")
        self.lb_rain_spin.setValue(0.0)
        bind_glossary(self.lb_rain_spin, "rain_atten")

        self.lb_misc_spin = QDoubleSpinBox()
        self.lb_misc_spin.setRange(0.0, 50.0)
        self.lb_misc_spin.setDecimals(2)
        self.lb_misc_spin.setSingleStep(0.1)
        self.lb_misc_spin.setSuffix(" dB")
        self.lb_misc_spin.setValue(0.5)

        self.lb_sky_spin = QDoubleSpinBox()
        self.lb_sky_spin.setRange(0.0, 5_000.0)
        self.lb_sky_spin.setDecimals(1)
        self.lb_sky_spin.setSuffix(" K")
        self.lb_sky_spin.setValue(25.0)
        bind_glossary(self.lb_sky_spin, "t_sky")

        self.lb_ground_spin = QDoubleSpinBox()
        self.lb_ground_spin.setRange(0.0, 5_000.0)
        self.lb_ground_spin.setDecimals(1)
        self.lb_ground_spin.setSuffix(" K")
        self.lb_ground_spin.setValue(25.0)
        bind_glossary(self.lb_ground_spin, "t_ground")

        self.lb_bitrate_spin = QDoubleSpinBox()
        self.lb_bitrate_spin.setRange(0.001, 10_000.0)
        self.lb_bitrate_spin.setDecimals(3)
        self.lb_bitrate_spin.setSingleStep(1.0)
        self.lb_bitrate_spin.setSuffix(" Mbps")
        self.lb_bitrate_spin.setValue(20.0)
        bind_glossary(self.lb_bitrate_spin, "bit_rate")

        self.lb_modcod_combo = QComboBox()
        for key, (display_label, req_ebn0_db, _spec_eff) in MODCOD_PRESETS.items():
            if key == "custom":
                continue
            self.lb_modcod_combo.addItem(display_label, req_ebn0_db)
        custom_idx = self.lb_modcod_combo.count()
        self.lb_modcod_combo.addItem(L("Custom", "Προσαρμοσμένο"), None)
        self._tr_combo_items.append((self.lb_modcod_combo, custom_idx, "Custom", "Προσαρμοσμένο"))

        self.lb_req_ebn0_spin = QDoubleSpinBox()
        self.lb_req_ebn0_spin.setRange(-5.0, 40.0)
        self.lb_req_ebn0_spin.setDecimals(2)
        self.lb_req_ebn0_spin.setSingleStep(0.25)
        self.lb_req_ebn0_spin.setSuffix(" dB")
        self.lb_req_ebn0_spin.setValue(5.5)
        bind_glossary(self.lb_req_ebn0_spin, "eb_n0")

        self.lb_preview_lbl = QLabel("—")
        self.lb_preview_lbl.setObjectName("monoTelemetry")
        self.lb_preview_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lb_preview_lbl.setWordWrap(True)
        self.lb_preview_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")

        self._add_tr_row(lb_form, "Orbit Preset:", "Προεπιλογή Τροχιάς:", orbit_row)
        self._add_tr_row(lb_form, "Satellite EIRP:", "EIRP Δορυφόρου:", self.lb_eirp_spin, "eirp")
        self._add_tr_row(lb_form, "Slant Range (d):", "Κεκλιμένη Απόσταση (d):", self.lb_range_spin, "fspl")
        self._add_tr_row(lb_form, "Atm. Loss (A<sub>atm</sub>):", "Ατμ. Απώλειες (A<sub>atm</sub>):", self.lb_atm_spin)
        self._add_tr_row(lb_form, "Rain Fade (A<sub>rain</sub>):", "Εξασθένηση Βροχής (A<sub>rain</sub>):", self.lb_rain_spin, "rain_atten")
        self._add_tr_row(lb_form, "Misc / Pointing Loss:", "Λοιπές Απώλειες:", self.lb_misc_spin)
        self._add_tr_row(lb_form, "Clear-Sky Temp (T<sub>sky</sub>):", "Θερμ. Ουρανού (T<sub>sky</sub>):", self.lb_sky_spin, "t_sky")
        self._add_tr_row(lb_form, "Ground Temp (T<sub>ground</sub>):", "Θερμ. Εδάφους (T<sub>ground</sub>):", self.lb_ground_spin, "t_ground")
        self._add_tr_row(lb_form, "Bit Rate (R<sub>b</sub>):", "Ρυθμός Bit (R<sub>b</sub>):", self.lb_bitrate_spin, "bit_rate")
        self._add_tr_row(lb_form, "MODCOD Scheme:", "Σχήμα MODCOD:", self.lb_modcod_combo)
        self._add_tr_row(lb_form, "Req. E<sub>b</sub>/N<sub>0</sub>:", "Απαιτ. E<sub>b</sub>/N<sub>0</sub>:", self.lb_req_ebn0_spin, "eb_n0")
        self._add_tr_row(lb_form, "Link Preview:", "Προεπισκόπηση Ζεύξης:", self.lb_preview_lbl)
        layout.addWidget(self.link_budget_group)

        return page

    def _build_cable_editor(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        group = QGroupBox()
        self._reg_tr(group, "setTitle", "Cable / Lossy Line Parameters", "Παράμετροι Καλωδίου / Γραμμής Απωλειών")
        form = QFormLayout(group)
        form.setSpacing(8)

        cable_banner = make_formula_banner(
            r"L = 10^{L_{\mathrm{dB}}/10},\quad T_e = (L - 1)\,T_{\mathrm{phys}}",
            plain_alt="L = 10^(L_dB/10), Te = (L - 1)*T_phys",
            fontsize=9.5,
        )
        form.addRow(cable_banner)

        self.cable_loss_spin = QDoubleSpinBox()
        self.cable_loss_spin.setRange(-50.0, 200.0)
        self.cable_loss_spin.setDecimals(2)
        self.cable_loss_spin.setSingleStep(0.25)
        self.cable_loss_spin.setSuffix(" dB")
        bind_glossary(self.cable_loss_spin, "cable_loss")

        self.cable_temp_spin = QDoubleSpinBox()
        self.cable_temp_spin.setRange(-100.0, 5_000.0)
        self.cable_temp_spin.setDecimals(2)
        self.cable_temp_spin.setSingleStep(5.0)
        self.cable_temp_spin.setSuffix(" K")
        bind_glossary(self.cable_temp_spin, "t_phys")

        preset_row = QHBoxLayout()
        preset_row.setSpacing(5)
        self.cable_290_btn = QPushButton()
        self.cable_290_btn.setObjectName("compactButton")
        self.cable_290_btn.setMinimumWidth(0)
        self._reg_tr(self.cable_290_btn, "setText", "290 K (Std)", "290 K (Πρότυπο)")
        self.cable_190_btn = QPushButton()
        self.cable_190_btn.setObjectName("compactButton")
        self.cable_190_btn.setMinimumWidth(0)
        self._reg_tr(self.cable_190_btn, "setText", "190 K (Cold)", "190 K (Ψυχρό)")
        preset_row.addWidget(self.cable_290_btn)
        preset_row.addWidget(self.cable_190_btn)

        self.cable_derived_lbl = QLabel("—")
        self.cable_derived_lbl.setObjectName("monoTelemetry")
        self.cable_derived_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.cable_derived_lbl.setWordWrap(True)
        self.cable_derived_lbl.setStyleSheet(f"color: {COLORS['accent']};")

        self._add_tr_row(form, "Insertion Loss (L):", "Απώλειες Εισαγωγής (L):", self.cable_loss_spin, "cable_loss")
        self._add_tr_row(form, "Physical Temp (T<sub>phys</sub>):", "Φυσική Θερμ. (T<sub>phys</sub>):", self.cable_temp_spin, "t_phys")
        self._add_tr_row(form, "Quick Temp:", "Γρήγορη Θερμ.:", preset_row)
        self._add_tr_row(form, "Derived Noise:", "Παραγόμενος Θόρυβος:", self.cable_derived_lbl, "stage_te")
        layout.addWidget(group)
        return page

    def _build_active_stage_editor(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        stage_group = QGroupBox()
        self._reg_tr(stage_group, "setTitle", "Active Stage Gain && Noise", "Απολαβή && Θόρυβος Ενεργής Βαθμίδας")
        form = QFormLayout(stage_group)
        form.setSpacing(8)

        self.stage_gain_spin = QDoubleSpinBox()
        self.stage_gain_spin.setRange(-100.0, 200.0)
        self.stage_gain_spin.setDecimals(2)
        self.stage_gain_spin.setSingleStep(0.5)
        self.stage_gain_spin.setSuffix(" dB")
        bind_glossary(self.stage_gain_spin, "stage_gain")

        # Noise input mode radios + synchronized NF <-> Te fields (stacked for narrow sidebar)
        mode_row = QVBoxLayout()
        mode_row.setSpacing(4)
        self.mode_nf_radio = QRadioButton()
        self._reg_tr(self.mode_nf_radio, "setText", "Noise Figure (dB)", "Δείκτης Θορύβου (dB)")
        self.mode_te_radio = QRadioButton()
        self._reg_tr(self.mode_te_radio, "setText", "Noise Temp (K)", "Θερμ. Θορύβου (K)")
        self._noise_mode_group = QButtonGroup(self)
        self._noise_mode_group.addButton(self.mode_nf_radio)
        self._noise_mode_group.addButton(self.mode_te_radio)
        mode_row.addWidget(self.mode_nf_radio)
        mode_row.addWidget(self.mode_te_radio)

        self.stage_nf_spin = QDoubleSpinBox()
        self.stage_nf_spin.setRange(-20.0, 100.0)
        self.stage_nf_spin.setDecimals(3)
        self.stage_nf_spin.setSingleStep(0.1)
        self.stage_nf_spin.setSuffix(" dB")
        bind_glossary(self.stage_nf_spin, "stage_nf")

        self.stage_te_spin = QDoubleSpinBox()
        self.stage_te_spin.setRange(-300.0, 3.0e12)
        self.stage_te_spin.setDecimals(2)
        self.stage_te_spin.setSingleStep(5.0)
        self.stage_te_spin.setSuffix(" K")
        self.stage_te_spin.setMinimumWidth(90)
        self.stage_te_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.stage_te_spin, "stage_te")

        self.stage_factor_lbl = QLabel("F = —")
        self.stage_factor_lbl.setObjectName("monoTelemetry")
        self.stage_factor_lbl.setStyleSheet(f"color: {COLORS['accent']};")
        bind_glossary(self.stage_factor_lbl, "stage_f")

        self._add_tr_row(form, "Power Gain (G):", "Απολαβή Ισχύος (G):", self.stage_gain_spin, "stage_gain")
        self._add_tr_row(form, "Noise Input Mode:", "Τρόπος Εισαγωγής Θορύβου:", mode_row)
        self._add_tr_row(form, "Noise Figure (NF):", "Δείκτης Θορύβου (NF):", self.stage_nf_spin, "stage_nf")
        self._add_tr_row(form, "Noise Temp (T<sub>e</sub>):", "Θερμ. Θορύβου (T<sub>e</sub>):", self.stage_te_spin, "stage_te")
        self._add_tr_row(form, "Noise Factor (F):", "Συντελεστής Θορύβου (F):", self.stage_factor_lbl, "stage_f")
        layout.addWidget(stage_group)

        # Linearity & Dynamic Range (Optional for all Active Stages)
        self.linearity_group = QGroupBox()
        self._reg_tr(
            self.linearity_group,
            "setTitle",
            "Linearity && Dynamic Range (Optional)",
            "Γραμμικότητα && SFDR (Προαιρετικό)",
        )
        lin_form = QFormLayout(self.linearity_group)
        lin_form.setSpacing(7)

        self.stage_iip3_check = QCheckBox()
        self._reg_tr(self.stage_iip3_check, "setText", "Specify Input IIP3", "Ορισμός IIP3 Εισόδου")
        bind_glossary(self.stage_iip3_check, "iip3")
        self.stage_iip3_spin = QDoubleSpinBox()
        self.stage_iip3_spin.setRange(-100.0, 100.0)
        self.stage_iip3_spin.setDecimals(2)
        self.stage_iip3_spin.setSingleStep(1.0)
        self.stage_iip3_spin.setSuffix(" dBm")
        self.stage_iip3_spin.setValue(0.0)
        bind_glossary(self.stage_iip3_spin, "iip3")

        self.stage_p1db_check = QCheckBox()
        self._reg_tr(self.stage_p1db_check, "setText", "Specify Input P1dB", "Ορισμός P1dB Εισόδου")
        bind_glossary(self.stage_p1db_check, "p1db")
        self.stage_p1db_spin = QDoubleSpinBox()
        self.stage_p1db_spin.setRange(-100.0, 100.0)
        self.stage_p1db_spin.setDecimals(2)
        self.stage_p1db_spin.setSingleStep(1.0)
        self.stage_p1db_spin.setSuffix(" dBm")
        self.stage_p1db_spin.setValue(-10.0)
        bind_glossary(self.stage_p1db_spin, "p1db")

        lin_form.addRow(self.stage_iip3_check)
        self._add_tr_row(lin_form, "Input IIP<sub>3</sub>:", "IIP<sub>3</sub> Εισόδου:", self.stage_iip3_spin, "iip3")
        lin_form.addRow(self.stage_p1db_check)
        self._add_tr_row(lin_form, "Input P<sub>1dB</sub>:", "P<sub>1dB</sub> Εισόδου:", self.stage_p1db_spin, "p1db")
        layout.addWidget(self.linearity_group)

        # LNA-only sub-group
        self.lna_extra_group = QGroupBox()
        self._reg_tr(self.lna_extra_group, "setTitle", "LNA Overload Protection (Optional)", "Όριο Ισχύος LNA (Προαιρετικό)")
        lna_form = QFormLayout(self.lna_extra_group)
        lna_form.setSpacing(8)

        self.lna_max_pin_check = QCheckBox()
        self._reg_tr(
            self.lna_max_pin_check,
            "setText",
            "Max Input Power Limit (Pin,max)",
            "Όριο Μέγ. Ισχύος Εισόδου (Pin,max)",
        )
        bind_glossary(self.lna_max_pin_check, "max_pin")
        self.lna_max_pin_spin = QDoubleSpinBox()
        self.lna_max_pin_spin.setRange(-200.0, 50.0)
        self.lna_max_pin_spin.setDecimals(1)
        self.lna_max_pin_spin.setSuffix(" dBm")
        self.lna_max_pin_spin.setValue(-10.0)
        bind_glossary(self.lna_max_pin_spin, "max_pin")
        lna_form.addRow(self.lna_max_pin_check)
        self._add_tr_row(lna_form, "Max Input Power (P<sub>in,max</sub>):", "Μέγ. Ισχύς Εισόδου (P<sub>in,max</sub>):", self.lna_max_pin_spin, "max_pin")
        layout.addWidget(self.lna_extra_group)

        # Mixer-only sub-group
        self.mixer_extra_group = QGroupBox()
        self._reg_tr(self.mixer_extra_group, "setTitle", "Frequency Conversion && LO", "Μετατροπή Συχνότητας && LO")
        mixer_form = QFormLayout(self.mixer_extra_group)
        mixer_form.setSpacing(8)

        self.mixer_sideband_combo = QComboBox()
        self._reg_combo_items(
            self.mixer_sideband_combo,
            [
                ("Low-Side (f_in − f_LO)", "Χαμηλής Πλευράς (f_in − f_LO)", MixerSideband.LOW_SIDE),
                ("High-Side (f_LO − f_in)", "Υψηλής Πλευράς (f_LO − f_in)", MixerSideband.HIGH_SIDE),
                ("Sum (f_in + f_LO)", "Άθροισμα (f_in + f_LO)", MixerSideband.SUM),
            ],
        )
        bind_glossary(self.mixer_sideband_combo, "sideband")

        self.mixer_lo_lbl = QLabel(L("No LO connected", "Δεν έχει συνδεθεί LO"))
        self.mixer_lo_lbl.setObjectName("monoTelemetry")
        self.mixer_lo_lbl.setWordWrap(True)
        bind_glossary(self.mixer_lo_lbl, "lo_freq")

        self.mixer_conv_lbl = QLabel("—")
        self.mixer_conv_lbl.setObjectName("monoTelemetry")
        self.mixer_conv_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.mixer_conv_lbl.setWordWrap(True)
        self.mixer_conv_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")

        self._add_tr_row(mixer_form, "Injection Sideband:", "Πλευρική Ζώνη Έγχυσης:", self.mixer_sideband_combo, "sideband")
        self._add_tr_row(mixer_form, "Connected LO:", "Συνδεδεμένος LO:", self.mixer_lo_lbl, "lo_freq")
        self._add_tr_row(mixer_form, "Frequency Output:", "Συχνότητα Εξόδου:", self.mixer_conv_lbl, "freq_out")
        layout.addWidget(self.mixer_extra_group)

        # LNB-only sub-group (integrated LO & downconversion)
        self.lnb_extra_group = QGroupBox()
        self._reg_tr(self.lnb_extra_group, "setTitle", "Integrated LNB LO && Downconversion", "Εσωτερικός LO && Υπομετατροπή LNB")
        lnb_form = QFormLayout(self.lnb_extra_group)
        lnb_form.setSpacing(8)

        lnb_lo_row = QHBoxLayout()
        lnb_lo_row.setSpacing(6)
        self.lnb_lo_spin = QDoubleSpinBox()
        self.lnb_lo_spin.setRange(0.0, 1e12)
        self.lnb_lo_spin.setDecimals(4)
        self.lnb_lo_spin.setSingleStep(0.05)
        self.lnb_lo_spin.setMinimumWidth(90)
        self.lnb_lo_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.lnb_lo_spin, "lo_freq")
        self.lnb_lo_unit = QComboBox()
        _populate_freq_combo(self.lnb_lo_unit)
        self.lnb_lo_unit.setFixedWidth(74)
        lnb_lo_row.addWidget(self.lnb_lo_spin, 1)
        lnb_lo_row.addWidget(self.lnb_lo_unit)

        lnb_presets_row = QHBoxLayout()
        lnb_presets_row.setSpacing(4)
        self.lnb_ku_low_btn = QPushButton("9.75 GHz")
        self.lnb_ku_low_btn.setObjectName("compactButton")
        self.lnb_ku_low_btn.setMinimumWidth(0)
        self._reg_tr(
            self.lnb_ku_low_btn,
            "setToolTip",
            "Ku-Band Universal Low-Band LO (9.75 GHz, Low-Side)",
            "Καθολικός LO Χαμηλής Ζώνης Ku-Band (9.75 GHz, Low-Side)",
        )
        self.lnb_ku_high_btn = QPushButton("10.6 GHz")
        self.lnb_ku_high_btn.setObjectName("compactButton")
        self.lnb_ku_high_btn.setMinimumWidth(0)
        self._reg_tr(
            self.lnb_ku_high_btn,
            "setToolTip",
            "Ku-Band High-Band LO (10.6 GHz, Low-Side)",
            "LO Υψηλής Ζώνης Ku-Band (10.6 GHz, Low-Side)",
        )
        self.lnb_c_band_btn = QPushButton("5.15 GHz")
        self.lnb_c_band_btn.setObjectName("compactButton")
        self.lnb_c_band_btn.setMinimumWidth(0)
        self._reg_tr(
            self.lnb_c_band_btn,
            "setToolTip",
            "C-Band Standard LO (5.15 GHz, High-Side)",
            "Πρότυπος LO C-Band (5.15 GHz, High-Side)",
        )
        lnb_presets_row.addWidget(self.lnb_ku_low_btn)
        lnb_presets_row.addWidget(self.lnb_ku_high_btn)
        lnb_presets_row.addWidget(self.lnb_c_band_btn)

        self.lnb_sideband_combo = QComboBox()
        self._reg_combo_items(
            self.lnb_sideband_combo,
            [
                ("Low-Side (f_in − f_LO)", "Χαμηλής Πλευράς (f_in − f_LO)", MixerSideband.LOW_SIDE),
                ("High-Side (f_LO − f_in)", "Υψηλής Πλευράς (f_LO − f_in)", MixerSideband.HIGH_SIDE),
                ("Sum (f_in + f_LO)", "Άθροισμα (f_in + f_LO)", MixerSideband.SUM),
            ],
        )
        bind_glossary(self.lnb_sideband_combo, "sideband")

        self.lnb_conv_lbl = QLabel("—")
        self.lnb_conv_lbl.setObjectName("monoTelemetry")
        self.lnb_conv_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lnb_conv_lbl.setWordWrap(True)
        self.lnb_conv_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")

        self._add_tr_row(lnb_form, "Internal LO Freq (f<sub>LO</sub>):", "Εσωτερική Συχν. LO (f<sub>LO</sub>):", lnb_lo_row, "lo_freq")
        self._add_tr_row(lnb_form, "Quick LO Presets:", "Προεπιλογές LO:", lnb_presets_row)
        self._add_tr_row(lnb_form, "Injection Sideband:", "Πλευρική Ζώνη Έγχυσης:", self.lnb_sideband_combo, "sideband")
        self._add_tr_row(lnb_form, "Frequency Output:", "Συχνότητα Εξόδου:", self.lnb_conv_lbl, "freq_out")
        layout.addWidget(self.lnb_extra_group)

        return page

    def _build_lo_editor(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        group = QGroupBox()
        self._reg_tr(group, "setTitle", "Local Oscillator (LO) Parameters", "Παράμετροι Τοπικού Ταλαντωτή (LO)")
        form = QFormLayout(group)
        form.setSpacing(8)

        freq_row = QHBoxLayout()
        freq_row.setSpacing(6)
        self.lo_freq_spin = QDoubleSpinBox()
        self.lo_freq_spin.setRange(0.0, 1e12)
        self.lo_freq_spin.setDecimals(4)
        self.lo_freq_spin.setSingleStep(0.1)
        self.lo_freq_spin.setMinimumWidth(90)
        self.lo_freq_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.lo_freq_spin, "lo_freq")

        self.lo_freq_unit = QComboBox()
        _populate_freq_combo(self.lo_freq_unit)
        self.lo_freq_unit.setFixedWidth(74)
        freq_row.addWidget(self.lo_freq_spin, 1)
        freq_row.addWidget(self.lo_freq_unit)

        self.lo_targets_lbl = QLabel(L("Not connected to any Mixer", "Δεν έχει συνδεθεί σε κανέναν Μίκτη"))
        self.lo_targets_lbl.setObjectName("monoTelemetry")
        self.lo_targets_lbl.setWordWrap(True)

        self._add_tr_row(form, "LO Frequency (f<sub>LO</sub>):", "Συχνότητα LO (f<sub>LO</sub>):", freq_row, "lo_freq")
        self._add_tr_row(form, "Connected Mixer(s):", "Συνδεδεμένος Μίκτης:", self.lo_targets_lbl, "lo_freq")
        layout.addWidget(group)
        return page

    def _build_bpf_editor(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        group = QGroupBox()
        self._reg_tr(group, "setTitle", "Band-Pass Filter Parameters", "Παράμετροι Ζωνοπερατού Φίλτρου (BPF)")
        form = QFormLayout(group)
        form.setSpacing(8)

        self.bpf_loss_spin = QDoubleSpinBox()
        self.bpf_loss_spin.setRange(-50.0, 200.0)
        self.bpf_loss_spin.setDecimals(2)
        self.bpf_loss_spin.setSingleStep(0.1)
        self.bpf_loss_spin.setSuffix(" dB")
        bind_glossary(self.bpf_loss_spin, "cable_loss")

        self.bpf_temp_spin = QDoubleSpinBox()
        self.bpf_temp_spin.setRange(-100.0, 5_000.0)
        self.bpf_temp_spin.setDecimals(2)
        self.bpf_temp_spin.setSingleStep(5.0)
        self.bpf_temp_spin.setSuffix(" K")
        bind_glossary(self.bpf_temp_spin, "t_phys")

        bpf_temp_row = QHBoxLayout()
        bpf_temp_row.setSpacing(5)
        self.bpf_290_btn = QPushButton()
        self.bpf_290_btn.setObjectName("compactButton")
        self.bpf_290_btn.setMinimumWidth(0)
        self._reg_tr(self.bpf_290_btn, "setText", "290 K (Std)", "290 K (Πρότυπο)")
        self.bpf_190_btn = QPushButton()
        self.bpf_190_btn.setObjectName("compactButton")
        self.bpf_190_btn.setMinimumWidth(0)
        self._reg_tr(self.bpf_190_btn, "setText", "190 K (Cold)", "190 K (Ψυχρό)")
        bpf_temp_row.addWidget(self.bpf_290_btn)
        bpf_temp_row.addWidget(self.bpf_190_btn)

        fc_row = QHBoxLayout()
        fc_row.setSpacing(6)
        self.bpf_fc_spin = QDoubleSpinBox()
        self.bpf_fc_spin.setRange(0.0, 1e12)
        self.bpf_fc_spin.setDecimals(4)
        self.bpf_fc_spin.setSingleStep(0.1)
        self.bpf_fc_spin.setMinimumWidth(90)
        self.bpf_fc_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.bpf_fc_spin, "bpf_fc")
        self.bpf_fc_unit = QComboBox()
        _populate_freq_combo(self.bpf_fc_unit)
        self.bpf_fc_unit.setFixedWidth(74)
        fc_row.addWidget(self.bpf_fc_spin, 1)
        fc_row.addWidget(self.bpf_fc_unit)

        bw_row = QHBoxLayout()
        bw_row.setSpacing(6)
        self.bpf_bw_spin = QDoubleSpinBox()
        self.bpf_bw_spin.setRange(0.0, 1e12)
        self.bpf_bw_spin.setDecimals(4)
        self.bpf_bw_spin.setSingleStep(1.0)
        self.bpf_bw_spin.setMinimumWidth(90)
        self.bpf_bw_spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        bind_glossary(self.bpf_bw_spin, "bandwidth")
        self.bpf_bw_unit = QComboBox()
        _populate_freq_combo(self.bpf_bw_unit)
        self.bpf_bw_unit.setCurrentIndex(1)  # MHz default
        self.bpf_bw_unit.setFixedWidth(74)
        bw_row.addWidget(self.bpf_bw_spin, 1)
        bw_row.addWidget(self.bpf_bw_unit)

        self.bpf_rej_spin = QDoubleSpinBox()
        self.bpf_rej_spin.setRange(-20.0, 150.0)
        self.bpf_rej_spin.setDecimals(1)
        self.bpf_rej_spin.setSingleStep(5.0)
        self.bpf_rej_spin.setSuffix(" dB")
        bind_glossary(self.bpf_rej_spin, "bpf_rej")

        self.bpf_constrain_bw_check = QCheckBox()
        self._reg_tr(
            self.bpf_constrain_bw_check,
            "setText",
            "Limit receiver noise BW (Beff)",
            "Περιορισμός εύρους ζώνης (Beff)",
        )
        bind_glossary(self.bpf_constrain_bw_check, "bandwidth")

        self.bpf_derived_lbl = QLabel("—")
        self.bpf_derived_lbl.setObjectName("monoTelemetry")
        self.bpf_derived_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.bpf_derived_lbl.setWordWrap(True)
        self.bpf_derived_lbl.setStyleSheet(f"color: {COLORS['accent']};")

        self._add_tr_row(form, "Insertion Loss (IL):", "Απώλειες Εισαγωγής (IL):", self.bpf_loss_spin, "cable_loss")
        self._add_tr_row(form, "Physical Temp (T<sub>phys</sub>):", "Φυσική Θερμ. (T<sub>phys</sub>):", self.bpf_temp_spin, "t_phys")
        self._add_tr_row(form, "Quick Temp:", "Γρήγορη Θερμ.:", bpf_temp_row)
        self._add_tr_row(form, "Center Frequency (f<sub>c</sub>):", "Κεντρική Συχνότητα (f<sub>c</sub>):", fc_row, "bpf_fc")
        self._add_tr_row(form, "Passband Width (B):", "Εύρος Ζώνης Διέλευσης (B):", bw_row, "bandwidth")
        self._add_tr_row(form, "Image Rejection:", "Απόρριψη Ειδώλου:", self.bpf_rej_spin, "bpf_rej")
        form.addRow(self.bpf_constrain_bw_check)
        self._add_tr_row(form, "Filter Summary:", "Σύνοψη Φίλτρου:", self.bpf_derived_lbl)
        layout.addWidget(group)
        return page

    def _build_diplexer_editor(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        group = QGroupBox()
        self._reg_tr(group, "setTitle", "Diplexer / OMT Feed Parameters", "Παράμετροι Διπλέκτη / Τροφοδότη OMT")
        form = QFormLayout(group)
        form.setSpacing(8)

        self.dip_loss_spin = QDoubleSpinBox()
        self.dip_loss_spin.setRange(-50.0, 50.0)
        self.dip_loss_spin.setDecimals(2)
        self.dip_loss_spin.setSingleStep(0.05)
        self.dip_loss_spin.setSuffix(" dB")
        bind_glossary(self.dip_loss_spin, "cable_loss")

        self.dip_temp_spin = QDoubleSpinBox()
        self.dip_temp_spin.setRange(-100.0, 5_000.0)
        self.dip_temp_spin.setDecimals(2)
        self.dip_temp_spin.setSingleStep(5.0)
        self.dip_temp_spin.setSuffix(" K")
        bind_glossary(self.dip_temp_spin, "t_phys")

        dip_temp_row = QHBoxLayout()
        dip_temp_row.setSpacing(5)
        self.dip_290_btn = QPushButton()
        self.dip_290_btn.setObjectName("compactButton")
        self.dip_290_btn.setMinimumWidth(0)
        self._reg_tr(self.dip_290_btn, "setText", "290 K (Std)", "290 K (Πρότυπο)")
        self.dip_190_btn = QPushButton()
        self.dip_190_btn.setObjectName("compactButton")
        self.dip_190_btn.setMinimumWidth(0)
        self._reg_tr(self.dip_190_btn, "setText", "190 K (Cold)", "190 K (Ψυχρό)")
        dip_temp_row.addWidget(self.dip_290_btn)
        dip_temp_row.addWidget(self.dip_190_btn)

        self.dip_pol_spin = QDoubleSpinBox()
        self.dip_pol_spin.setRange(-10.0, 89.9)
        self.dip_pol_spin.setDecimals(2)
        self.dip_pol_spin.setSingleStep(1.0)
        self.dip_pol_spin.setSuffix(" °")
        bind_glossary(self.dip_pol_spin, "pol_mismatch")

        self.dip_iso_spin = QDoubleSpinBox()
        self.dip_iso_spin.setRange(-20.0, 150.0)
        self.dip_iso_spin.setDecimals(1)
        self.dip_iso_spin.setSingleStep(5.0)
        self.dip_iso_spin.setSuffix(" dB")
        bind_glossary(self.dip_iso_spin, "tx_rx_iso")

        self.dip_derived_lbl = QLabel("—")
        self.dip_derived_lbl.setObjectName("monoTelemetry")
        self.dip_derived_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.dip_derived_lbl.setWordWrap(True)
        self.dip_derived_lbl.setStyleSheet(f"color: {COLORS['accent']};")

        self._add_tr_row(form, "Rx Insertion Loss (IL):", "Απώλειες Εισαγωγής Rx (IL):", self.dip_loss_spin, "cable_loss")
        self._add_tr_row(form, "Physical Temp (T<sub>phys</sub>):", "Φυσική Θερμ. (T<sub>phys</sub>):", self.dip_temp_spin, "t_phys")
        self._add_tr_row(form, "Quick Temp:", "Γρήγορη Θερμ.:", dip_temp_row)
        self._add_tr_row(form, "Polarization Mismatch (ψ<sub>p</sub>):", "Ασυμφωνία Πόλωσης (ψ<sub>p</sub>):", self.dip_pol_spin, "pol_mismatch")
        self._add_tr_row(form, "Tx/Rx Port Isolation:", "Απομόνωση Θυρών Tx/Rx:", self.dip_iso_spin, "tx_rx_iso")
        self._add_tr_row(form, "Derived Loss/Noise:", "Παραγόμενες Απώλειες/Θόρυβος:", self.dip_derived_lbl)
        layout.addWidget(group)

        # Quick Axial Ratio <-> XPD helper
        # Metatropi Axonikou Logou AR (dB -> grammikos) se XPD: oso AR -> 1 (0 dB),
        # to XPD teinei sto apeiro (idaniki kykliki polosi).
        xpd_group = QGroupBox()
        self._reg_tr(
            xpd_group,
            "setTitle",
            "Polarization Purity Calculator (AR → XPD)",
            "Καθαρότητα Πόλωσης (AR → XPD)",
        )
        xpd_form = QFormLayout(xpd_group)
        xpd_form.setSpacing(7)

        xpd_banner = make_formula_banner(
            r"\mathrm{XPD} = 20\log_{10}\!\left(\frac{\mathrm{AR} + 1}{\mathrm{AR} - 1}\right)",
            plain_alt="XPD = 20*log10((AR + 1) / (AR - 1))",
            fontsize=9.5,
        )
        xpd_form.addRow(xpd_banner)

        self.dip_ar_spin = QDoubleSpinBox()
        self.dip_ar_spin.setRange(0.0, 20.0)
        self.dip_ar_spin.setDecimals(2)
        self.dip_ar_spin.setSingleStep(0.1)
        self.dip_ar_spin.setSuffix(" dB")
        self.dip_ar_spin.setValue(1.0)
        bind_glossary(self.dip_ar_spin, "axial_ratio")

        self.dip_xpd_lbl = QLabel("XPD = 24.80 dB")
        self.dip_xpd_lbl.setObjectName("monoTelemetry")
        self.dip_xpd_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.dip_xpd_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
        bind_glossary(self.dip_xpd_lbl, "axial_ratio")

        self._add_tr_row(xpd_form, "Axial Ratio (AR):", "Αξονικός Λόγος (AR):", self.dip_ar_spin, "axial_ratio")
        self._add_tr_row(xpd_form, "Computed XPD:", "Υπολογισμένο XPD:", self.dip_xpd_lbl, "axial_ratio")
        layout.addWidget(xpd_group)

        return page

    def _connect_signals(self) -> None:
        # Empty-page quick converter
        self.quick_nf_spin.valueChanged.connect(self._on_quick_nf_changed)
        self.quick_te_spin.valueChanged.connect(self._on_quick_te_changed)

        # Header actions
        self.move_up_btn.clicked.connect(self._on_move_up)
        self.move_down_btn.clicked.connect(self._on_move_down)
        self.delete_btn.clicked.connect(self._on_delete)

        # Common
        self.name_edit.textChanged.connect(self._on_name_changed)
        self.enabled_check.toggled.connect(self._on_enabled_toggled)

        # Rx Antenna
        self.ant_temp_spin.valueChanged.connect(self._on_ant_temp_changed)
        self.ant_gain_spin.valueChanged.connect(self._on_ant_gain_changed)
        self.ant_power_spin.valueChanged.connect(self._on_ant_power_changed)
        self.ant_power_spin.non_positive_rejected.connect(self._on_ant_power_rejected)
        self.ant_power_spin.lineEdit().textEdited.connect(self._reset_post_fixup_power_flag)
        self.ant_power_unit.currentIndexChanged.connect(self._on_ant_power_unit_changed)
        self.ant_rf_spin.valueChanged.connect(self._on_ant_rf_changed)
        self.ant_rf_unit.currentIndexChanged.connect(self._on_ant_rf_unit_changed)
        self.ant_bw_spin.valueChanged.connect(self._on_ant_bw_changed)
        self.ant_bw_unit.currentIndexChanged.connect(self._on_ant_bw_unit_changed)
        self.ant_loss_spin.valueChanged.connect(self._on_ant_loss_changed)
        self.ant_phys_temp_spin.valueChanged.connect(self._on_ant_phys_temp_changed)

        for spin in (self.sky_temp_spin, self.ground_temp_spin, self.rain_loss_spin, self.rain_phys_spin):
            spin.valueChanged.connect(self._update_rain_preview)
        self.rain_apply_btn.clicked.connect(self._on_apply_rain_ta)

        # Link Budget
        self.link_budget_group.toggled.connect(self._on_link_budget_toggled)
        self.lb_geo_btn.clicked.connect(lambda: self.lb_range_spin.setValue(37500.0))
        self.lb_meo_btn.clicked.connect(lambda: self.lb_range_spin.setValue(20200.0))
        self.lb_leo_btn.clicked.connect(lambda: self.lb_range_spin.setValue(1200.0))
        for spin in (
            self.lb_eirp_spin,
            self.lb_range_spin,
            self.lb_atm_spin,
            self.lb_rain_spin,
            self.lb_misc_spin,
            self.lb_sky_spin,
            self.lb_ground_spin,
            self.lb_bitrate_spin,
        ):
            spin.valueChanged.connect(self._on_link_budget_param_changed)
        self.lb_modcod_combo.currentIndexChanged.connect(self._on_lb_modcod_changed)
        self.lb_req_ebn0_spin.valueChanged.connect(self._on_lb_req_ebn0_changed)

        # Cable
        self.cable_loss_spin.valueChanged.connect(self._on_cable_loss_changed)
        self.cable_temp_spin.valueChanged.connect(self._on_cable_temp_changed)
        self.cable_290_btn.clicked.connect(lambda: self.cable_temp_spin.setValue(290.0))
        self.cable_190_btn.clicked.connect(lambda: self.cable_temp_spin.setValue(190.0))

        # Active stage
        self.stage_gain_spin.valueChanged.connect(self._on_stage_gain_changed)
        self.mode_nf_radio.toggled.connect(self._on_noise_mode_toggled)
        self.stage_nf_spin.valueChanged.connect(self._on_stage_nf_changed)
        self.stage_te_spin.valueChanged.connect(self._on_stage_te_changed)
        self.lna_max_pin_check.toggled.connect(self._on_lna_max_pin_changed)
        self.lna_max_pin_spin.valueChanged.connect(self._on_lna_max_pin_changed)
        self.stage_iip3_check.toggled.connect(self._on_stage_iip3_changed)
        self.stage_iip3_spin.valueChanged.connect(self._on_stage_iip3_changed)
        self.stage_p1db_check.toggled.connect(self._on_stage_p1db_changed)
        self.stage_p1db_spin.valueChanged.connect(self._on_stage_p1db_changed)
        self.mixer_sideband_combo.currentIndexChanged.connect(self._on_mixer_sideband_changed)
        self.lnb_lo_spin.valueChanged.connect(self._on_lnb_lo_freq_changed)
        self.lnb_lo_unit.currentIndexChanged.connect(self._on_lnb_lo_unit_changed)
        self.lnb_sideband_combo.currentIndexChanged.connect(self._on_lnb_sideband_changed)
        self.lnb_ku_low_btn.clicked.connect(
            lambda: self._on_lnb_lo_preset(9.75e9, MixerSideband.LOW_SIDE)
        )
        self.lnb_ku_high_btn.clicked.connect(
            lambda: self._on_lnb_lo_preset(10.6e9, MixerSideband.LOW_SIDE)
        )
        self.lnb_c_band_btn.clicked.connect(
            lambda: self._on_lnb_lo_preset(5.15e9, MixerSideband.HIGH_SIDE)
        )

        # LO
        self.lo_freq_spin.valueChanged.connect(self._on_lo_freq_changed)
        self.lo_freq_unit.currentIndexChanged.connect(self._on_lo_unit_changed)

        # Band-Pass Filter
        self.bpf_loss_spin.valueChanged.connect(self._on_bpf_loss_changed)
        self.bpf_temp_spin.valueChanged.connect(self._on_bpf_temp_changed)
        self.bpf_290_btn.clicked.connect(lambda: self.bpf_temp_spin.setValue(290.0))
        self.bpf_190_btn.clicked.connect(lambda: self.bpf_temp_spin.setValue(190.0))
        self.bpf_fc_spin.valueChanged.connect(self._on_bpf_fc_changed)
        self.bpf_fc_unit.currentIndexChanged.connect(self._on_bpf_fc_unit_changed)
        self.bpf_bw_spin.valueChanged.connect(self._on_bpf_bw_changed)
        self.bpf_bw_unit.currentIndexChanged.connect(self._on_bpf_bw_unit_changed)
        self.bpf_rej_spin.valueChanged.connect(self._on_bpf_rej_changed)
        self.bpf_constrain_bw_check.toggled.connect(self._on_bpf_constrain_toggled)

        # Diplexer / OMT
        self.dip_loss_spin.valueChanged.connect(self._on_dip_loss_changed)
        self.dip_temp_spin.valueChanged.connect(self._on_dip_temp_changed)
        self.dip_290_btn.clicked.connect(lambda: self.dip_temp_spin.setValue(290.0))
        self.dip_190_btn.clicked.connect(lambda: self.dip_temp_spin.setValue(190.0))
        self.dip_pol_spin.valueChanged.connect(self._on_dip_pol_changed)
        self.dip_iso_spin.valueChanged.connect(self._on_dip_iso_changed)
        self.dip_ar_spin.valueChanged.connect(self._update_dip_xpd_preview)

    def set_block(
        self,
        block: Optional[ReceiverBlock],
        topology: Optional[ReceiverTopology] = None,
        stage_metrics: Optional[StageMetrics] = None,
    ) -> None:
        """Bind a block (or None to show empty state) into the inspector controls."""
        self._block = block
        self._topology = topology
        self._stage_metrics = stage_metrics

        if block is None:
            self._clear_ant_power_warning()
            self._main_stack.setCurrentIndex(0)
            return

        self._main_stack.setCurrentIndex(1)
        # To try/finally exasfalizei oti to _syncing tha epanelthei se False akoma ki an
        # prokypsei exception, oste na min "pagosei" monima o inspector.
        self._syncing = True
        self._clear_ant_power_warning()
        try:
            accent = BLOCK_COLORS.get(block.block_type, COLORS["accent"])
            type_label = BLOCK_LABELS.get(block.block_type, block.block_type.value)
            self.type_badge_lbl.setText(greek_upper(type_label))
            self.type_badge_lbl.setStyleSheet(
                f"background-color: {COLORS['bg_card_alt']}; "
                f"color: {accent}; "
                f"border: 1px solid {accent}; "
                f"border-radius: 5px; padding: 3px 8px; font-weight: 700; font-size: 11px;"
            )
            self.block_id_lbl.setText(f"id: {block.id}")

            is_fixed = block.block_type in (
                BlockType.RX_ANTENNA,
                BlockType.LOCAL_OSCILLATOR,
            )
            self.move_up_btn.setEnabled(not is_fixed)
            self.move_down_btn.setEnabled(not is_fixed)

            self.name_edit.setText(block.name)
            self.enabled_check.setChecked(block.enabled)

            if isinstance(block, RxAntennaBlock):
                self._type_stack.setCurrentIndex(0)
                self.ant_temp_spin.setValue(block.noise_temp_k)
                self.ant_temp_spin.setEnabled(not block.link_budget_enabled)
                self._sync_rain_helper_state(block.link_budget_enabled)
                self.ant_gain_spin.setValue(block.gain_dbi)
                self.ant_power_spin.setEnabled(not block.link_budget_enabled)
                self._sync_ant_power_display(block)

                rf_idx = _best_freq_unit_index(block.rf_freq_hz)
                self.ant_rf_unit.setCurrentIndex(rf_idx)
                self._current_rf_scale = float(self.ant_rf_unit.currentData())
                self.ant_rf_spin.setValue(block.rf_freq_hz / self._current_rf_scale)

                bw_idx = _best_freq_unit_index(block.bandwidth_hz)
                self.ant_bw_unit.setCurrentIndex(bw_idx)
                self._current_bw_scale = float(self.ant_bw_unit.currentData())
                self.ant_bw_spin.setValue(block.bandwidth_hz / self._current_bw_scale)

                self.ant_loss_spin.setValue(block.antenna_loss_db)
                self.ant_phys_temp_spin.setValue(block.antenna_phys_temp_k)

                self.link_budget_group.setChecked(block.link_budget_enabled)
                self.lb_eirp_spin.setValue(block.eirp_dbw)
                self.lb_range_spin.setValue(block.slant_range_km)
                self.lb_atm_spin.setValue(block.atm_loss_db)
                self.lb_rain_spin.setValue(block.rain_fade_db)
                self.lb_misc_spin.setValue(block.misc_loss_db)
                self.lb_sky_spin.setValue(block.sky_temp_k)
                self.lb_ground_spin.setValue(block.ground_temp_k)
                self.lb_bitrate_spin.setValue(block.bit_rate_bps / 1e6)
                self.lb_req_ebn0_spin.setValue(block.required_eb_n0_db)
                mc_idx = self.lb_modcod_combo.findText(block.modcod_name)
                if mc_idx >= 0:
                    self.lb_modcod_combo.setCurrentIndex(mc_idx)
                else:
                    self.lb_modcod_combo.setCurrentIndex(self.lb_modcod_combo.count() - 1)

                self._refresh_antenna_readout()
                self._update_rain_preview()
                self._refresh_link_budget_preview()

            elif isinstance(block, CableBlock):
                self._type_stack.setCurrentIndex(1)
                self.cable_loss_spin.setValue(block.loss_db)
                self.cable_temp_spin.setValue(block.physical_temp_k)
                self._refresh_cable_readout()

            elif isinstance(block, BandPassFilterBlock):
                self._type_stack.setCurrentIndex(4)
                self.bpf_loss_spin.setValue(block.loss_db)
                self.bpf_temp_spin.setValue(block.physical_temp_k)

                fc_idx = _best_freq_unit_index(block.center_freq_hz)
                self.bpf_fc_unit.setCurrentIndex(fc_idx)
                self._current_bpf_fc_scale = float(self.bpf_fc_unit.currentData())
                self.bpf_fc_spin.setValue(block.center_freq_hz / self._current_bpf_fc_scale)

                bw_idx = _best_freq_unit_index(block.bandwidth_hz)
                self.bpf_bw_unit.setCurrentIndex(bw_idx)
                self._current_bpf_bw_scale = float(self.bpf_bw_unit.currentData())
                self.bpf_bw_spin.setValue(block.bandwidth_hz / self._current_bpf_bw_scale)

                self.bpf_rej_spin.setValue(block.image_rejection_db)
                self.bpf_constrain_bw_check.setChecked(block.constrain_noise_bandwidth)
                self._refresh_bpf_readout()

            elif isinstance(block, DiplexerOMTBlock):
                self._type_stack.setCurrentIndex(5)
                self.dip_loss_spin.setValue(block.loss_db)
                self.dip_temp_spin.setValue(block.physical_temp_k)
                self.dip_pol_spin.setValue(block.polarization_mismatch_deg)
                self.dip_iso_spin.setValue(block.tx_rx_isolation_db)
                self._refresh_diplexer_readout()
                self._update_dip_xpd_preview()

            elif isinstance(block, ActiveStageBlock):
                self._type_stack.setCurrentIndex(2)
                self.stage_gain_spin.setValue(block.gain_db)
                if block.noise_input_mode == NoiseInputMode.TEMP_K:
                    self.mode_te_radio.setChecked(True)
                else:
                    self.mode_nf_radio.setChecked(True)
                self._sync_active_noise_widgets(block)

                has_iip3 = block.iip3_dbm is not None
                self.stage_iip3_check.setChecked(has_iip3)
                self.stage_iip3_spin.setEnabled(has_iip3)
                if block.iip3_dbm is not None:
                    self.stage_iip3_spin.setValue(block.iip3_dbm)

                has_p1db = block.p1db_in_dbm is not None
                self.stage_p1db_check.setChecked(has_p1db)
                self.stage_p1db_spin.setEnabled(has_p1db)
                if block.p1db_in_dbm is not None:
                    self.stage_p1db_spin.setValue(block.p1db_in_dbm)

                is_lna_or_lnb = isinstance(block, (LNABlock, LNBBlock))
                is_lnb = isinstance(block, LNBBlock)
                self.lna_extra_group.setVisible(is_lna_or_lnb)
                if is_lna_or_lnb:
                    self.lna_extra_group.setTitle(
                        L(
                            "LNB Overload Protection (Optional)",
                            "Προστασία Υπερφόρτωσης LNB (Προαιρετικό)",
                        )
                        if is_lnb
                        else L(
                            "LNA Overload Protection (Optional)",
                            "Προστασία Υπερφόρτωσης LNA (Προαιρετικό)",
                        )
                    )
                    has_limit = block.max_input_power_dbm is not None
                    self.lna_max_pin_check.setChecked(has_limit)
                    self.lna_max_pin_spin.setEnabled(has_limit)
                    if block.max_input_power_dbm is not None:
                        self.lna_max_pin_spin.setValue(block.max_input_power_dbm)

                is_mixer = isinstance(block, MixerBlock)
                self.mixer_extra_group.setVisible(is_mixer)
                if is_mixer:
                    sb_idx = self.mixer_sideband_combo.findData(block.sideband.value)
                    if sb_idx >= 0:
                        self.mixer_sideband_combo.setCurrentIndex(sb_idx)
                    self._refresh_mixer_readout(block)

                self.lnb_extra_group.setVisible(is_lnb)
                if is_lnb:
                    lo_idx = _best_freq_unit_index(block.lo_freq_hz)
                    self.lnb_lo_unit.setCurrentIndex(lo_idx)
                    self._current_lnb_lo_scale = float(self.lnb_lo_unit.currentData())
                    self.lnb_lo_spin.setValue(block.lo_freq_hz / self._current_lnb_lo_scale)
                    sb_idx = self.lnb_sideband_combo.findData(block.sideband.value)
                    if sb_idx >= 0:
                        self.lnb_sideband_combo.setCurrentIndex(sb_idx)
                    self._refresh_lnb_readout(block)

            elif isinstance(block, LocalOscillatorBlock):
                self._type_stack.setCurrentIndex(3)
                lo_idx = _best_freq_unit_index(block.lo_freq_hz)
                self.lo_freq_unit.setCurrentIndex(lo_idx)
                self._current_lo_scale = float(self.lo_freq_unit.currentData())
                self.lo_freq_spin.setValue(block.lo_freq_hz / self._current_lo_scale)
                self._refresh_lo_readout(block)

        finally:
            self._syncing = False

    def refresh_context(
        self,
        topology: Optional[ReceiverTopology],
        stage_metrics: Optional[StageMetrics] = None,
    ) -> None:
        """Update topology-dependent readouts without clobbering active widget focus."""
        # Enimeronei mono ta paragomena labels (IF/Image/LO/BPF pass) xoris na xana-grafei
        # ta spinboxes, gia na mi xanete o kersoras i ta pshfia tin ora pou pliktrologei o xristis.
        self._topology = topology
        self._stage_metrics = stage_metrics
        if isinstance(self._block, MixerBlock):
            self._refresh_mixer_readout(self._block)
        elif isinstance(self._block, LNBBlock):
            self._refresh_lnb_readout(self._block)
        elif isinstance(self._block, BandPassFilterBlock):
            self._refresh_bpf_readout()
        elif isinstance(self._block, LocalOscillatorBlock):
            self._refresh_lo_readout(self._block)

    # ------------------------------------------------------------------
    # Quick NF <-> Te converter handlers
    # ------------------------------------------------------------------

    def _on_quick_nf_changed(self, nf_db: float) -> None:
        # Amfidromos sygxronismos NF <-> Te: to _syncing kovei to infinite signal loop.
        if self._syncing:
            return
        self._syncing = True
        try:
            te_k = nf_db_to_temp(nf_db)
            factor = nf_db_to_factor(nf_db)
            self.quick_te_spin.setValue(te_k)
            self.quick_factor_lbl.setText(f"F = {factor:.4f}")
        except ValueError:
            self.quick_factor_lbl.setText(f"F = {L('invalid', 'μη έγκυρο')}")
        finally:
            self._syncing = False

    def _on_quick_te_changed(self, te_k: float) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            nf_db = temp_to_nf_db(te_k)
            factor = temp_to_factor(te_k)
            self.quick_nf_spin.setValue(nf_db)
            self.quick_factor_lbl.setText(f"F = {factor:.4f}")
        except ValueError:
            self.quick_factor_lbl.setText(f"F = {L('invalid', 'μη έγκυρο')}")
        finally:
            self._syncing = False

    # ------------------------------------------------------------------
    # Header actions & common fields
    # ------------------------------------------------------------------

    def _emit_modified(self) -> None:
        # To MainWindow lamvanei auto to signal gia live re-analysis kai
        # xrisimopoiei coalescing oste synechomena clicks/drags se spinbox na ginontai 1 Undo entry.
        if self._block is not None:
            self.blockModified.emit(self._block.id)

    def _on_move_up(self) -> None:
        if self._block is not None:
            self.reorderRequested.emit(self._block.id, -1)

    def _on_move_down(self) -> None:
        if self._block is not None:
            self.reorderRequested.emit(self._block.id, 1)

    def _on_delete(self) -> None:
        if self._block is not None:
            self.deleteRequested.emit(self._block.id)

    def _on_name_changed(self, text: str) -> None:
        if self._syncing or self._block is None:
            return
        self._block.name = text.strip() or self._block.id
        self._emit_modified()

    def _on_enabled_toggled(self, checked: bool) -> None:
        if self._syncing or self._block is None:
            return
        self._block.enabled = checked
        self._emit_modified()

    # ------------------------------------------------------------------
    # Rx Antenna handlers
    # ------------------------------------------------------------------

    def _sync_ant_power_display(self, block: RxAntennaBlock) -> None:
        unit = self.ant_power_unit.currentText()
        self._current_power_unit = unit
        try:
            si_dbw = block.effective_signal_power_dbw
        except (ValueError, OverflowError):
            si_dbw = (
                float(block.signal_power_dbw)
                if math.isfinite(block.signal_power_dbw)
                else -120.0
            )
        if unit == "dBW":
            self.ant_power_spin.set_scientific_mode(False)
            self.ant_power_spin.setDecimals(2)
            self.ant_power_spin.setRange(-300.0, 100.0)
            self.ant_power_spin.setSingleStep(1.0)
            self.ant_power_spin.setValue(si_dbw)
        elif unit == "dBm":
            self.ant_power_spin.set_scientific_mode(False)
            self.ant_power_spin.setDecimals(2)
            self.ant_power_spin.setRange(-270.0, 130.0)
            self.ant_power_spin.setSingleStep(1.0)
            self.ant_power_spin.setValue(dbw_to_dbm(si_dbw))
        else:  # W
            # Megisto decimals=323 (IEEE-754 float range) gia na mi stroggylopoiountai
            # mikres doryforikes isxyes (px 1e-13 W) se 0.00 otan eimaste se Watt mode.
            self.ant_power_spin.set_scientific_mode(True)
            self.ant_power_spin.setDecimals(323)
            self.ant_power_spin.setRange(
                _ScientificPowerSpinBox.MIN_WATTS,
                _ScientificPowerSpinBox.MAX_WATTS,
            )
            try:
                watts = min(
                    max(dbw_to_watts(si_dbw), _ScientificPowerSpinBox.MIN_WATTS),
                    _ScientificPowerSpinBox.MAX_WATTS,
                )
            except (ValueError, OverflowError):
                watts = (
                    _ScientificPowerSpinBox.MAX_WATTS
                    if si_dbw > 0.0
                    else _ScientificPowerSpinBox.MIN_WATTS
                )
            self.ant_power_spin.setValue(watts)

    def _reset_post_fixup_power_flag(self) -> None:
        self._ignore_post_fixup_power_change = False
        self._post_fixup_expected_watts = None

    def _clear_ant_power_warning(self) -> None:
        self._ignore_post_fixup_power_change = False
        self._post_fixup_expected_watts = None
        self.ant_power_warn_lbl.setVisible(False)
        self._ant_form.setRowVisible(self.ant_power_warn_lbl, False)
        self.ant_power_warn_lbl.setText("")
        self.ant_power_spin.setStyleSheet("")

    def _on_ant_power_rejected(self) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        try:
            si_dbw = self._block.effective_signal_power_dbw
        except (ValueError, OverflowError):
            si_dbw = (
                float(self._block.signal_power_dbw)
                if math.isfinite(self._block.signal_power_dbw)
                else -120.0
            )
        try:
            watts = dbw_to_watts(si_dbw)
        except (ValueError, OverflowError):
            watts = (
                _ScientificPowerSpinBox.MAX_WATTS
                if si_dbw > 0.0
                else _ScientificPowerSpinBox.MIN_WATTS
            )
        clamped_w = min(
            max(watts, _ScientificPowerSpinBox.MIN_WATTS),
            _ScientificPowerSpinBox.MAX_WATTS,
        )
        self._ignore_post_fixup_power_change = True
        try:
            self._post_fixup_expected_watts = float(
                self.ant_power_spin.textFromValue(clamped_w)
            )
        except ValueError:
            self._post_fixup_expected_watts = clamped_w
        self.ant_power_warn_lbl.setStyleSheet(f"color: {COLORS['error']}; font-size: 11px;")
        self.ant_power_warn_lbl.setText(
            L(
                f"Signal power must be > 0 W (kept {watts:.3e} W / {si_dbw:.2f} dBW).",
                f"Η ισχύς σήματος πρέπει να είναι > 0 W (διατηρήθηκε {watts:.3e} W / {si_dbw:.2f} dBW).",
            )
        )
        self.ant_power_warn_lbl.setVisible(True)
        self._ant_form.setRowVisible(self.ant_power_warn_lbl, True)
        self.ant_power_spin.setStyleSheet(f"QDoubleSpinBox {{ border-color: {COLORS['error']}; }}")

    def _refresh_antenna_readout(self) -> None:
        if not isinstance(self._block, RxAntennaBlock):
            return
        b = self._block
        try:
            eff_ta = b.effective_noise_temp_k
            eff_g = b.effective_gain_dbi
            si_dbw = b.effective_signal_power_dbw
            dbm = dbw_to_dbm(si_dbw)
            watts = dbw_to_watts(si_dbw)
            self.ant_effective_lbl.setStyleSheet(f"color: {COLORS['accent']};")
            self.ant_effective_lbl.setText(
                f"T<sub>A,eff</sub> = {eff_ta:.2f} K &nbsp;|&nbsp; G<sub>rx,eff</sub> = {eff_g:.2f} dBi<br>"
                f"S<sub>i</sub> = {si_dbw:.2f} dBW ({dbm:.2f} dBm, {watts:.3e} W)"
            )
        except (ValueError, OverflowError) as exc:
            self.ant_effective_lbl.setStyleSheet(f"color: {COLORS['warning']};")
            self.ant_effective_lbl.setText(f"{L('Invalid:', 'Μη έγκυρο:')} {exc}")

    def _on_ant_temp_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        if self._block.link_budget_enabled:
            self._syncing = True
            try:
                self.ant_temp_spin.setValue(self._block.noise_temp_k)
            finally:
                self._syncing = False
            return
        self._block.noise_temp_k = value
        self._refresh_antenna_readout()
        self._emit_modified()

    def _on_ant_gain_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._block.gain_dbi = value
        if self._block.link_budget_enabled:
            self._syncing = True
            try:
                self._sync_ant_power_display(self._block)
            finally:
                self._syncing = False
        self._refresh_antenna_readout()
        self._refresh_link_budget_preview()
        self._emit_modified()

    def _on_ant_power_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        if self._block.link_budget_enabled:
            self._syncing = True
            try:
                self._sync_ant_power_display(self._block)
            finally:
                self._syncing = False
            return
        unit = self.ant_power_unit.currentText()
        if unit == "dBW":
            new_dbw = value
        elif unit == "dBm":
            new_dbw = dbm_to_dbw(value)
        else:
            if value <= 0.0:
                self._on_ant_power_rejected()
                return
            new_dbw = watts_to_dbw(value)
        if self._ignore_post_fixup_power_change:
            # Agnooume to akousio valueChanged pou stelnei i Qt meta to fixup() tis
            # akyris eisodou (<= 0 W), oste na min graftei pseudes edit/Undo snapshot.
            expected_w = self._post_fixup_expected_watts
            if (
                unit == "W"
                and expected_w is not None
                and math.isclose(value, expected_w, rel_tol=1e-6, abs_tol=0.0)
            ) or abs(new_dbw - self._block.signal_power_dbw) < 1e-9:
                return
            self._ignore_post_fixup_power_change = False
            self._post_fixup_expected_watts = None
        self._clear_ant_power_warning()
        self._block.signal_power_dbw = new_dbw
        self._refresh_antenna_readout()
        self._emit_modified()

    def _on_ant_power_unit_changed(self) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._clear_ant_power_warning()
        self._syncing = True
        try:
            self._sync_ant_power_display(self._block)
        finally:
            self._syncing = False

    def _on_ant_rf_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        scale = float(self.ant_rf_unit.currentData())
        self._block.rf_freq_hz = value * scale
        if self._block.link_budget_enabled:
            self._syncing = True
            try:
                self._sync_ant_power_display(self._block)
            finally:
                self._syncing = False
        self._refresh_antenna_readout()
        self._refresh_link_budget_preview()
        self._emit_modified()

    def _on_ant_rf_unit_changed(self) -> None:
        # I allagi monadas (GHz/MHz/kHz/Hz) kanei mono rescaling stin othoni apo to
        # kanoniko rf_freq_hz (se Hz) kato apo _syncing, xoris na epeireazei to model.
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._syncing = True
        try:
            self._current_rf_scale = float(self.ant_rf_unit.currentData())
            self.ant_rf_spin.setValue(self._block.rf_freq_hz / self._current_rf_scale)
        finally:
            self._syncing = False

    def _on_ant_bw_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        scale = float(self.ant_bw_unit.currentData())
        self._block.bandwidth_hz = value * scale
        self._emit_modified()

    def _on_ant_bw_unit_changed(self) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._syncing = True
        try:
            self._current_bw_scale = float(self.ant_bw_unit.currentData())
            self.ant_bw_spin.setValue(self._block.bandwidth_hz / self._current_bw_scale)
        finally:
            self._syncing = False

    def _on_ant_loss_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._block.antenna_loss_db = value
        if self._block.link_budget_enabled:
            self._syncing = True
            try:
                self._sync_ant_power_display(self._block)
            finally:
                self._syncing = False
        self._refresh_antenna_readout()
        self._refresh_link_budget_preview()
        self._emit_modified()

    def _on_ant_phys_temp_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._block.antenna_phys_temp_k = value
        self._refresh_antenna_readout()
        self._refresh_link_budget_preview()
        self._emit_modified()

    def _compute_rain_ta(self) -> float:
        return antenna_temp_with_rain(
            t_sky_k=self.sky_temp_spin.value(),
            t_ground_k=self.ground_temp_spin.value(),
            rain_loss_db=self.rain_loss_spin.value(),
            t_rain_k=self.rain_phys_spin.value(),
        )

    def _sync_rain_helper_state(self, link_budget_enabled: bool) -> None:
        # Otan to Link Budget einai energo, auto orizei monadika tis S_i kai T_A tis keraias
        # oste na min yparxei sygkrousi metaxy ton dyo voithitikon ergaleion.
        self.rain_group.setEnabled(not link_budget_enabled)
        if link_budget_enabled:
            self.rain_group.setToolTip(
                L(
                    "Disabled while Downlink Link Budget is enabled — T_A is computed from the Link Budget Sky/Ground/Rain fields below.",
                    "Απενεργοποιημένο όσο είναι ενεργό το Ισοζύγιο Ζεύξης — η T_A υπολογίζεται από τα πεδία Ουρανού/Εδάφους/Βροχής του Ισοζυγίου παρακάτω.",
                )
            )
        else:
            self.rain_group.setToolTip("")

    def _update_rain_preview(self) -> None:
        if isinstance(self._block, RxAntennaBlock) and self._block.link_budget_enabled:
            self.rain_preview_lbl.setText(
                L(
                    "Controlled by Downlink Link Budget below.",
                    "Ελέγχεται από το Ισοζύγιο Ζεύξης παρακάτω.",
                )
            )
            return
        try:
            ta = self._compute_rain_ta()
            self.rain_preview_lbl.setText(f"T<sub>A</sub> = {ta:.2f} K")
        except ValueError as exc:
            self.rain_preview_lbl.setText(f"{L('Error:', 'Σφάλμα:')} {exc}")

    def _on_apply_rain_ta(self) -> None:
        if not isinstance(self._block, RxAntennaBlock) or self._block.link_budget_enabled:
            return
        ta = self._compute_rain_ta()
        self.ant_temp_spin.setValue(ta)

    def _refresh_link_budget_preview(self) -> None:
        if not isinstance(self._block, RxAntennaBlock):
            return
        b = self._block
        if not b.link_budget_enabled:
            self.lb_preview_lbl.setText(
                L("Enable box to compute S<sub>i</sub> &amp; T<sub>A</sub> from orbital path.", "Ενεργοποιήστε για υπολογισμό S<sub>i</sub> &amp; T<sub>A</sub> από τη διαδρομή.")
            )
            return
        try:
            fspl = free_space_path_loss_db(b.rf_freq_hz, b.slant_range_km)
            si_dbw = b.effective_signal_power_dbw
            ta_eff = b.effective_noise_temp_k
            self.lb_preview_lbl.setText(
                f"FSPL = {fspl:.2f} dB &nbsp;|&nbsp; S<sub>i</sub> = {si_dbw:.2f} dBW &nbsp;|&nbsp; T<sub>A,eff</sub> = {ta_eff:.1f} K"
            )
        except (ValueError, OverflowError) as exc:
            self.lb_preview_lbl.setText(f"{L('Invalid:', 'Μη έγκυρο:')} {exc}")

    def _on_link_budget_toggled(self, checked: bool) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._block.link_budget_enabled = checked
        self._clear_ant_power_warning()
        self._syncing = True
        try:
            self.ant_temp_spin.setEnabled(not checked)
            self._sync_rain_helper_state(checked)
            self.ant_power_spin.setEnabled(not checked)
            self._sync_ant_power_display(self._block)
        finally:
            self._syncing = False
        self._refresh_antenna_readout()
        self._update_rain_preview()
        self._refresh_link_budget_preview()
        self._emit_modified()

    def _on_link_budget_param_changed(self) -> None:
        # Me self.sender() enimeronoume mono to pedio pou allaxe, apofeugontas micro-drift
        # sta ypoloipa floats apo ta stroggylopoiimena decimals ton allon spinboxes.
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        b = self._block
        src = self.sender()
        if src is self.lb_eirp_spin:
            b.eirp_dbw = self.lb_eirp_spin.value()
        elif src is self.lb_range_spin:
            b.slant_range_km = self.lb_range_spin.value()
        elif src is self.lb_atm_spin:
            b.atm_loss_db = self.lb_atm_spin.value()
        elif src is self.lb_rain_spin:
            b.rain_fade_db = self.lb_rain_spin.value()
        elif src is self.lb_misc_spin:
            b.misc_loss_db = self.lb_misc_spin.value()
        elif src is self.lb_sky_spin:
            b.sky_temp_k = self.lb_sky_spin.value()
        elif src is self.lb_ground_spin:
            b.ground_temp_k = self.lb_ground_spin.value()
        elif src is self.lb_bitrate_spin:
            b.bit_rate_bps = self.lb_bitrate_spin.value() * 1e6
        else:
            b.eirp_dbw = self.lb_eirp_spin.value()
            b.slant_range_km = self.lb_range_spin.value()
            b.atm_loss_db = self.lb_atm_spin.value()
            b.rain_fade_db = self.lb_rain_spin.value()
            b.misc_loss_db = self.lb_misc_spin.value()
            b.sky_temp_k = self.lb_sky_spin.value()
            b.ground_temp_k = self.lb_ground_spin.value()
            b.bit_rate_bps = self.lb_bitrate_spin.value() * 1e6
        if b.link_budget_enabled:
            self._syncing = True
            try:
                self._sync_ant_power_display(b)
            finally:
                self._syncing = False
        self._refresh_antenna_readout()
        self._refresh_link_budget_preview()
        self._emit_modified()

    def _on_lb_modcod_changed(self) -> None:
        # Epilogi etoimou MODCOD gemizei automata to req. Eb/N0 kato apo _syncing,
        # eno i xeirokiniti allagi tou Eb/N0 (parakato) girnaei to combo se "Custom".
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        req_val = self.lb_modcod_combo.currentData()
        if req_val is None:
            self._block.modcod_name = "Custom"
        else:
            self._block.modcod_name = self.lb_modcod_combo.currentText()
            if isinstance(req_val, (int, float)):
                self._syncing = True
                try:
                    self.lb_req_ebn0_spin.setValue(float(req_val))
                finally:
                    self._syncing = False
                self._block.required_eb_n0_db = float(req_val)
        self._emit_modified()

    def _on_lb_req_ebn0_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, RxAntennaBlock):
            return
        self._block.required_eb_n0_db = value
        self._block.modcod_name = "Custom"
        custom_idx = self.lb_modcod_combo.count() - 1
        if custom_idx >= 0 and self.lb_modcod_combo.currentIndex() != custom_idx:
            self._syncing = True
            try:
                self.lb_modcod_combo.setCurrentIndex(custom_idx)
            finally:
                self._syncing = False
        self._emit_modified()

    # ------------------------------------------------------------------
    # Cable handlers
    # ------------------------------------------------------------------

    def _refresh_cable_readout(self) -> None:
        if not isinstance(self._block, CableBlock):
            return
        c = self._block
        try:
            l_lin = c.get_loss_linear()
            f_lin = c.get_noise_factor()
            nf_db = c.get_noise_figure_db()
            te_k = c.get_noise_temp_k()
            t_out = c.get_output_noise_temp_k()
            self.cable_derived_lbl.setStyleSheet(f"color: {COLORS['accent']};")
            self.cable_derived_lbl.setText(
                f"G = {c.gain_db:.2f} dB &nbsp;|&nbsp; L = {l_lin:.3f} &nbsp;|&nbsp; F = {f_lin:.3f}<br>"
                f"NF = {nf_db:.2f} dB &nbsp;|&nbsp; T<sub>e</sub> = {te_k:.2f} K &nbsp;|&nbsp; T<sub>out</sub> = {t_out:.2f} K"
            )
        except (ValueError, OverflowError) as exc:
            self.cable_derived_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.cable_derived_lbl.setText(f"{L('Invalid parameter:', 'Μη έγκυρη παράμετρος:')} {exc}")

    def _on_cable_loss_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, CableBlock):
            return
        self._block.loss_db = value
        self._refresh_cable_readout()
        self._emit_modified()

    def _on_cable_temp_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, CableBlock):
            return
        self._block.physical_temp_k = value
        self._refresh_cable_readout()
        self._emit_modified()

    # ------------------------------------------------------------------
    # Active stage (LNA / Mixer / IF Amp) handlers
    # ------------------------------------------------------------------

    def _sync_active_noise_widgets(self, block: ActiveStageBlock) -> None:
        try:
            nf_db = block.get_noise_figure_db()
            te_k = block.get_noise_temp_k()
            factor = block.get_noise_factor()
            self.stage_nf_spin.setValue(nf_db)
            self.stage_te_spin.setValue(te_k)
            self.stage_factor_lbl.setStyleSheet(f"color: {COLORS['accent']};")
            self.stage_factor_lbl.setText(f"F = {factor:.4f}")
        except (ValueError, OverflowError) as exc:
            if block.noise_figure_db is not None and math.isfinite(block.noise_figure_db):
                self.stage_nf_spin.setValue(block.noise_figure_db)
            if block.noise_temp_k is not None and math.isfinite(block.noise_temp_k):
                self.stage_te_spin.setValue(block.noise_temp_k)
            self.stage_factor_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.stage_factor_lbl.setText(f"{L('Invalid:', 'Μη έγκυρο:')} {exc}")

    def _on_stage_gain_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, ActiveStageBlock):
            return
        self._block.gain_db = value
        self._emit_modified()

    def _on_noise_mode_toggled(self, nf_checked: bool) -> None:
        # Diatiroume to noise_input_mode (NF_DB vs TEMP_K) os tin kyria pigi aletheias
        # otan kai oi dyo times einai egkyres, gia na mi xanete akriveia sti metatrophi.
        if self._syncing or not isinstance(self._block, ActiveStageBlock):
            return
        b = self._block
        both_valid = (
            b.noise_figure_db is not None
            and math.isfinite(b.noise_figure_db)
            and b.noise_figure_db >= 0.0
            and b.noise_temp_k is not None
            and math.isfinite(b.noise_temp_k)
            and b.noise_temp_k >= 0.0
        )
        if nf_checked:
            if both_valid:
                b.noise_input_mode = NoiseInputMode.NF_DB
            else:
                try:
                    b.set_noise_figure_db(self.stage_nf_spin.value())
                except ValueError:
                    b.noise_input_mode = NoiseInputMode.NF_DB
        else:
            if both_valid:
                b.noise_input_mode = NoiseInputMode.TEMP_K
            else:
                try:
                    b.set_noise_temp_k(self.stage_te_spin.value())
                except ValueError:
                    b.noise_input_mode = NoiseInputMode.TEMP_K
        self._syncing = True
        try:
            self._sync_active_noise_widgets(b)
        finally:
            self._syncing = False
        self._emit_modified()

    def _on_stage_nf_changed(self, nf_db: float) -> None:
        if self._syncing or not isinstance(self._block, ActiveStageBlock):
            return
        self._syncing = True
        try:
            if nf_db < 0.0:
                # Afhnoume tin akyri fysika timi NF < 0 dB na perasei sto model
                # oste o live Validator/Diagnostics panel na tin entopisei kai na proeidopoiisei.
                self._block.noise_input_mode = NoiseInputMode.NF_DB
                self._block.noise_figure_db = nf_db
                self.mode_nf_radio.setChecked(True)
                self.stage_factor_lbl.setStyleSheet(f"color: {COLORS['error']};")
                self.stage_factor_lbl.setText(L("Invalid: NF < 0 dB", "Μη έγκυρο: NF < 0 dB"))
            else:
                self._block.set_noise_figure_db(nf_db)
                self.mode_nf_radio.setChecked(True)
                self.stage_te_spin.setValue(self._block.noise_temp_k)
                self.stage_factor_lbl.setStyleSheet(f"color: {COLORS['accent']};")
                self.stage_factor_lbl.setText(f"F = {self._block.get_noise_factor():.4f}")
        finally:
            self._syncing = False
        self._emit_modified()

    def _on_stage_te_changed(self, te_k: float) -> None:
        if self._syncing or not isinstance(self._block, ActiveStageBlock):
            return
        self._syncing = True
        try:
            if te_k < 0.0:
                self._block.noise_input_mode = NoiseInputMode.TEMP_K
                self._block.noise_temp_k = te_k
                self.mode_te_radio.setChecked(True)
                self.stage_factor_lbl.setStyleSheet(f"color: {COLORS['error']};")
                self.stage_factor_lbl.setText(L("Invalid: Te < 0 K", "Μη έγκυρο: Te < 0 K"))
            else:
                self._block.set_noise_temp_k(te_k)
                self.mode_te_radio.setChecked(True)
                self.stage_nf_spin.setValue(self._block.noise_figure_db)
                self.stage_factor_lbl.setStyleSheet(f"color: {COLORS['accent']};")
                self.stage_factor_lbl.setText(f"F = {self._block.get_noise_factor():.4f}")
        finally:
            self._syncing = False
        self._emit_modified()

    def _on_lna_max_pin_changed(self) -> None:
        if self._syncing or not isinstance(self._block, (LNABlock, LNBBlock)):
            return
        checked = self.lna_max_pin_check.isChecked()
        self.lna_max_pin_spin.setEnabled(checked)
        self._block.max_input_power_dbm = self.lna_max_pin_spin.value() if checked else None
        self._emit_modified()

    def _on_stage_iip3_changed(self) -> None:
        if self._syncing or not isinstance(self._block, ActiveStageBlock):
            return
        has_iip3 = self.stage_iip3_check.isChecked()
        self.stage_iip3_spin.setEnabled(has_iip3)
        self._block.iip3_dbm = self.stage_iip3_spin.value() if has_iip3 else None
        self._emit_modified()

    def _on_stage_p1db_changed(self) -> None:
        if self._syncing or not isinstance(self._block, ActiveStageBlock):
            return
        has_p1db = self.stage_p1db_check.isChecked()
        self.stage_p1db_spin.setEnabled(has_p1db)
        self._block.p1db_in_dbm = self.stage_p1db_spin.value() if has_p1db else None
        self._emit_modified()

    def _on_stage_linearity_changed(self) -> None:
        if self._syncing or not isinstance(self._block, ActiveStageBlock):
            return
        has_iip3 = self.stage_iip3_check.isChecked()
        has_p1db = self.stage_p1db_check.isChecked()
        self.stage_iip3_spin.setEnabled(has_iip3)
        self.stage_p1db_spin.setEnabled(has_p1db)
        self._block.iip3_dbm = self.stage_iip3_spin.value() if has_iip3 else None
        self._block.p1db_in_dbm = self.stage_p1db_spin.value() if has_p1db else None
        self._emit_modified()

    def _on_mixer_sideband_changed(self) -> None:
        if self._syncing or not isinstance(self._block, MixerBlock):
            return
        sb_val = self.mixer_sideband_combo.currentData()
        if isinstance(sb_val, MixerSideband):
            self._block.sideband = sb_val
        elif isinstance(sb_val, str) and sb_val:
            try:
                self._block.sideband = MixerSideband(sb_val)
            except ValueError:
                return
        else:
            return
        self._refresh_mixer_readout(self._block)
        self._emit_modified()

    @staticmethod
    def _format_conversion_readout(
        block: MixerBlock | LNBBlock,
        sm: StageMetrics,
        normal_color: str,
    ) -> tuple[str, str]:
        fin = format_frequency(sm.input_freq_hz) if sm.input_freq_hz is not None else "—"
        fout = format_frequency(sm.output_freq_hz)
        fimg = format_frequency(sm.image_freq_hz) if sm.image_freq_hz is not None else "—"
        text = (
            f"{L('In:', 'Είσ.:')} {fin} → {L('Out:', 'Έξ.:')} {fout}<br>"
            f"{L('Image:', 'Είδωλο:')} {fimg}"
        )
        color = normal_color
        if (
            sm.lo_freq_hz is not None
            and sm.input_freq_hz is not None
            and block.sideband != MixerSideband.SUM
        ):
            # Elegxos synergeias LO/RF me ti dialegmeni plevra (Low-Side vs High-Side):
            # se High-Side injection (f_LO > f_in) ginetai fasmatiki antistrofi tou simatos.
            if block.sideband == MixerSideband.HIGH_SIDE and sm.lo_freq_hz < sm.input_freq_hz:
                color = COLORS["warning"]
                text += "<br>" + L(
                    "⚠ Sideband mismatch: f_LO < f_in (actual: Low-Side)",
                    "⚠ Ασυμφωνία πλευράς: f_LO < f_in (πραγμ.: Κάτω Πλευράς)",
                )
            elif block.sideband == MixerSideband.LOW_SIDE and sm.lo_freq_hz > sm.input_freq_hz:
                color = COLORS["warning"]
                text += "<br>" + L(
                    "⚠ Sideband mismatch: f_LO > f_in (actual: High-Side, inverted)",
                    "⚠ Ασυμφωνία πλευράς: f_LO > f_in (πραγμ.: Άνω Πλευράς, αντιστροφή)",
                )
            elif sm.lo_freq_hz > sm.input_freq_hz:
                text += "<br>" + L(
                    "High-side injection (spectral inversion)",
                    "Έγχυση άνω πλευράς (φασματική αντιστροφή)",
                )
            elif sm.lo_freq_hz < sm.input_freq_hz:
                text += "<br>" + L(
                    "Low-side injection (non-inverted)",
                    "Έγχυση κάτω πλευράς (μη ανεστραμμένο φάσμα)",
                )
        return text, color

    def _refresh_mixer_readout(self, block: MixerBlock) -> None:
        lo = (
            self._topology.get_connected_lo(block.id, include_disabled=True)
            if self._topology is not None
            else None
        )
        if lo is None:
            self.mixer_lo_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.mixer_lo_lbl.setText(
                L("No Local Oscillator connected", "Δεν έχει συνδεθεί Τοπικός Ταλαντωτής")
            )
        elif not lo.enabled:
            self.mixer_lo_lbl.setStyleSheet(f"color: {COLORS['warning']};")
            self.mixer_lo_lbl.setText(
                f"{lo.name} ({format_frequency(lo.lo_freq_hz)}) [{L('DISABLED', 'ΑΝΕΝΕΡΓΟΣ')}]"
            )
        else:
            self.mixer_lo_lbl.setStyleSheet(f"color: {COLORS['ok']};")
            self.mixer_lo_lbl.setText(f"{lo.name} ({format_frequency(lo.lo_freq_hz)})")

        if self._stage_metrics is not None and self._stage_metrics.output_freq_hz is not None:
            text, color = self._format_conversion_readout(
                block, self._stage_metrics, COLORS["text_secondary"]
            )
            self.mixer_conv_lbl.setStyleSheet(f"color: {color};")
            self.mixer_conv_lbl.setText(text)
        else:
            self.mixer_conv_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
            self.mixer_conv_lbl.setText(
                L(
                    "Connect in chain & run analysis to see IF/Image",
                    "Συνδέστε στην αλυσίδα & εκτελέστε ανάλυση για IF/Είδωλο",
                )
            )

    # ------------------------------------------------------------------
    # Local Oscillator handlers
    # ------------------------------------------------------------------

    def _refresh_lo_readout(self, block: LocalOscillatorBlock) -> None:
        if self._topology is None:
            self.lo_targets_lbl.setStyleSheet(f"color: {COLORS['text_muted']};")
            self.lo_targets_lbl.setText("—")
            return
        targets: list[str] = []
        for conn in self._topology.connections:
            if conn.kind == ConnectionKind.LO and conn.source_id == block.id:
                target = self._topology.get_block(conn.target_id)
                targets.append(target.name if target else conn.target_id)
        if targets:
            self.lo_targets_lbl.setStyleSheet(f"color: {COLORS['accent']};")
            self.lo_targets_lbl.setText(", ".join(targets))
        else:
            self.lo_targets_lbl.setStyleSheet(f"color: {COLORS['warning']};")
            self.lo_targets_lbl.setText(
                L("Not connected to any Mixer", "Δεν έχει συνδεθεί σε κανέναν Μίκτη")
            )

    def _on_lo_freq_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, LocalOscillatorBlock):
            return
        scale = float(self.lo_freq_unit.currentData())
        self._block.lo_freq_hz = value * scale
        self._emit_modified()

    def _on_lo_unit_changed(self) -> None:
        if self._syncing or not isinstance(self._block, LocalOscillatorBlock):
            return
        self._syncing = True
        try:
            self._current_lo_scale = float(self.lo_freq_unit.currentData())
            self.lo_freq_spin.setValue(self._block.lo_freq_hz / self._current_lo_scale)
        finally:
            self._syncing = False

    # ------------------------------------------------------------------
    # Integrated LNB handlers
    # ------------------------------------------------------------------

    def _refresh_lnb_readout(self, block: LNBBlock) -> None:
        if self._stage_metrics is not None and self._stage_metrics.output_freq_hz is not None:
            text, color = self._format_conversion_readout(
                block, self._stage_metrics, COLORS["ok"]
            )
            self.lnb_conv_lbl.setStyleSheet(f"color: {color};")
            self.lnb_conv_lbl.setText(text)
        else:
            self.lnb_conv_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
            self.lnb_conv_lbl.setText(
                L(
                    "Connect in chain to compute IF & Image",
                    "Συνδέστε στην αλυσίδα για υπολογισμό IF & Ειδώλου",
                )
            )

    def _on_lnb_lo_freq_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, LNBBlock):
            return
        scale = float(self.lnb_lo_unit.currentData())
        self._block.lo_freq_hz = value * scale
        self._refresh_lnb_readout(self._block)
        self._emit_modified()

    def _on_lnb_lo_unit_changed(self) -> None:
        if self._syncing or not isinstance(self._block, LNBBlock):
            return
        self._syncing = True
        try:
            self._current_lnb_lo_scale = float(self.lnb_lo_unit.currentData())
            self.lnb_lo_spin.setValue(self._block.lo_freq_hz / self._current_lnb_lo_scale)
        finally:
            self._syncing = False

    def _on_lnb_sideband_changed(self) -> None:
        if self._syncing or not isinstance(self._block, LNBBlock):
            return
        sb_val = self.lnb_sideband_combo.currentData()
        if isinstance(sb_val, MixerSideband):
            self._block.sideband = sb_val
        elif isinstance(sb_val, str) and sb_val:
            try:
                self._block.sideband = MixerSideband(sb_val)
            except ValueError:
                return
        else:
            return
        self._refresh_lnb_readout(self._block)
        self._emit_modified()

    def _on_lnb_lo_preset(self, lo_hz: float, sideband: MixerSideband) -> None:
        if self._syncing or not isinstance(self._block, LNBBlock):
            return
        self._syncing = True
        try:
            self._block.lo_freq_hz = lo_hz
            self._block.sideband = sideband
            lo_idx = _best_freq_unit_index(lo_hz)
            self.lnb_lo_unit.setCurrentIndex(lo_idx)
            self._current_lnb_lo_scale = float(self.lnb_lo_unit.currentData())
            self.lnb_lo_spin.setValue(lo_hz / self._current_lnb_lo_scale)
            sb_idx = self.lnb_sideband_combo.findData(sideband.value)
            if sb_idx >= 0:
                self.lnb_sideband_combo.setCurrentIndex(sb_idx)
            self._refresh_lnb_readout(self._block)
        finally:
            self._syncing = False
        self._emit_modified()

    # ------------------------------------------------------------------
    # Band-Pass Filter handlers
    # ------------------------------------------------------------------

    def _refresh_bpf_readout(self) -> None:
        if not isinstance(self._block, BandPassFilterBlock):
            return
        b = self._block
        try:
            te_k = b.get_noise_temp_k()
            nf_db = b.get_noise_figure_db()
            f_lo, f_hi = b.passband_edges_hz()
            frac_pct = 100.0 * b.fractional_bandwidth()
            status_line = ""
            if self._stage_metrics is not None:
                fin = self._stage_metrics.input_freq_hz
                passed = b.contains_frequency(fin)
                tag = (
                    L("PASS", "ΔΙΕΛΕΥΣΗ")
                    if passed
                    else L("OUT OF BAND", "ΕΚΤΟΣ ΖΩΝΗΣ")
                )
                status_line = f"<br>{L('Signal In:', 'Σήμα Εισόδου:')} {format_frequency(fin)} ({tag})"
            self.bpf_derived_lbl.setStyleSheet(f"color: {COLORS['accent']};")
            self.bpf_derived_lbl.setText(
                f"T<sub>e</sub> = {te_k:.2f} K &nbsp;·&nbsp; NF = {nf_db:.2f} dB<br>"
                f"{L('Passband:', 'Ζώνη Διέλευσης:')} [{format_frequency(f_lo)}, {format_frequency(f_hi)}] "
                f"(B/f<sub>c</sub> = {frac_pct:.2f}%){status_line}"
            )
        except (ValueError, OverflowError) as exc:
            self.bpf_derived_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.bpf_derived_lbl.setText(f"{L('Invalid parameter:', 'Μη έγκυρη παράμετρος:')} {exc}")

    def _on_bpf_loss_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        self._block.loss_db = value
        self._refresh_bpf_readout()
        self._emit_modified()

    def _on_bpf_temp_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        self._block.physical_temp_k = value
        self._refresh_bpf_readout()
        self._emit_modified()

    def _on_bpf_fc_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        scale = float(self.bpf_fc_unit.currentData())
        self._block.center_freq_hz = value * scale
        self._refresh_bpf_readout()
        self._emit_modified()

    def _on_bpf_fc_unit_changed(self) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        self._syncing = True
        try:
            self._current_bpf_fc_scale = float(self.bpf_fc_unit.currentData())
            self.bpf_fc_spin.setValue(self._block.center_freq_hz / self._current_bpf_fc_scale)
        finally:
            self._syncing = False

    def _on_bpf_bw_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        scale = float(self.bpf_bw_unit.currentData())
        self._block.bandwidth_hz = value * scale
        self._refresh_bpf_readout()
        self._emit_modified()

    def _on_bpf_bw_unit_changed(self) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        self._syncing = True
        try:
            self._current_bpf_bw_scale = float(self.bpf_bw_unit.currentData())
            self.bpf_bw_spin.setValue(self._block.bandwidth_hz / self._current_bpf_bw_scale)
        finally:
            self._syncing = False

    def _on_bpf_rej_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        self._block.image_rejection_db = value
        self._emit_modified()

    def _on_bpf_constrain_toggled(self, checked: bool) -> None:
        if self._syncing or not isinstance(self._block, BandPassFilterBlock):
            return
        self._block.constrain_noise_bandwidth = checked
        self._emit_modified()

    # ------------------------------------------------------------------
    # Diplexer / OMT handlers
    # ------------------------------------------------------------------

    def _refresh_diplexer_readout(self) -> None:
        if not isinstance(self._block, DiplexerOMTBlock):
            return
        d = self._block
        try:
            te_k = d.get_noise_temp_k()
            nf_db = d.get_noise_figure_db()
            pol_db = d.get_polarization_loss_db()
            tot_db = d.get_total_signal_loss_db()
            self.dip_derived_lbl.setStyleSheet(f"color: {COLORS['accent']};")
            self.dip_derived_lbl.setText(
                f"T<sub>e</sub> = {te_k:.2f} K &nbsp;·&nbsp; NF = {nf_db:.2f} dB<br>"
                f"L<sub>pol</sub> = {pol_db:.3f} dB &nbsp;·&nbsp; {L('Total Loss', 'Συν. Απώλειες')} = {tot_db:.3f} dB"
            )
        except (ValueError, OverflowError) as exc:
            self.dip_derived_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.dip_derived_lbl.setText(f"{L('Invalid parameter:', 'Μη έγκυρη παράμετρος:')} {exc}")

    def _update_dip_xpd_preview(self) -> None:
        ar_db = self.dip_ar_spin.value()
        try:
            xpd = xpd_from_axial_ratio_db(ar_db)
            xpd_str = (
                L("∞ dB (Ideal)", "∞ dB (Ιδανικό)")
                if math.isinf(xpd)
                else f"{xpd:.2f} dB"
            )
            self.dip_xpd_lbl.setText(f"XPD = {xpd_str}")
        except ValueError:
            self.dip_xpd_lbl.setText(f"XPD = {L('invalid', 'μη έγκυρο')}")

    def _on_dip_loss_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, DiplexerOMTBlock):
            return
        self._block.loss_db = value
        self._refresh_diplexer_readout()
        self._emit_modified()

    def _on_dip_temp_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, DiplexerOMTBlock):
            return
        self._block.physical_temp_k = value
        self._refresh_diplexer_readout()
        self._emit_modified()

    def _on_dip_pol_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, DiplexerOMTBlock):
            return
        self._block.polarization_mismatch_deg = value
        self._refresh_diplexer_readout()
        self._emit_modified()

    def _on_dip_iso_changed(self, value: float) -> None:
        if self._syncing or not isinstance(self._block, DiplexerOMTBlock):
            return
        self._block.tx_rx_isolation_db = value
        self._emit_modified()
