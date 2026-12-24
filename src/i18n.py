"""Pure-Python bilingual localization core (English / Greek) for KelvinRF.

This module intentionally has zero GUI or Matplotlib imports so ``src/engine/``
remains 100% pure Python and headless-safe.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
import unicodedata

if TYPE_CHECKING:
    from src.engine.models import BlockType


LANGUAGE_SETTINGS_KEY = "ui/language"
DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGES: tuple[str, ...] = ("en", "el")

# Global active language code; xwris QSettings/Qt deps edw wste to engine
# na leitourgei headless se CLI, tests kai report generation xwris GUI.
_CURRENT_LANGUAGE: str = DEFAULT_LANGUAGE

_BLOCK_LABEL_TRANSLATIONS: dict[str, tuple[str, str]] = {
    "rx_antenna": ("Rx Antenna", "Κεραία Λήψης"),
    "diplexer_omt": ("Diplexer / OMT", "Diplexer / OMT"),
    "lna": ("LNA", "LNA"),
    "lnb": ("LNB", "LNB"),
    "bandpass_filter": ("Band-Pass Filter", "Φίλτρο Ζώνης (BPF)"),
    "cable": ("Cable / Lossy Line", "Καλώδιο / Γραμμή Μετάδοσης"),
    "mixer": ("Mixer", "Μίκτης (Mixer)"),
    "local_oscillator": ("Local Oscillator", "Τοπικός Ταλαντωτής (LO)"),
    "if_amplifier": ("IF Amplifier", "Ενισχυτής IF"),
}

_ARCH_TRANSLATIONS_EL: dict[str, str] = {
    "Direct / No Downconversion": "Απευθείας / Χωρίς Υποβιβασμό",
    "Single Downconversion": "Απλός Υποβιβασμός Συχνότητας",
    "Dual Downconversion": "Διπλός Υποβιβασμός Συχνότητας",
    "Single Downconversion (LNB)": "Απλός Υποβιβασμός (LNB)",
    "Dual Downconversion (LNB + Mixer)": "Διπλός Υποβιβασμός (LNB + Mixer)",
    "No Simulation": "Χωρίς Προσομοίωση",
}

_MULTI_MIXERS_RE = re.compile(r"^Multi-Stage Downconversion \((\d+) mixers\)$")
_MULTI_STAGES_RE = re.compile(r"^Multi-Stage Downconversion \((\d+) stages\)$")


def normalize_language(lang: object) -> str:
    """Normalize an arbitrary language identifier to ``'en'`` or ``'el'``."""
    # Dexomaste diafores synafeis morfes (el-GR, gr, k.lp.) kai peftoume asfalws
    # se 'en' gia opoiadhpote agnwsth h katestrammenh rythmish.
    if isinstance(lang, str):
        low = lang.strip().lower()
        if low in ("el", "gr", "greek", "el-gr", "el_gr", "ελληνικά", "ελληνικα"):
            return "el"
    return "en"


def get_language() -> str:
    """Return the active application language code (``'en'`` or ``'el'``)."""
    return _CURRENT_LANGUAGE


def is_greek(lang: str | None = None) -> bool:
    """Return True when the active (or explicit) language is Greek."""
    target = _CURRENT_LANGUAGE if lang is None else normalize_language(lang)
    return target == "el"


def set_language(lang: str) -> str:
    """Set the active pure-Python language mode (``'en'`` or ``'el'``)."""
    global _CURRENT_LANGUAGE
    normalized = normalize_language(lang)
    _CURRENT_LANGUAGE = normalized
    return normalized


def L(en: str, el: str, lang: str | None = None) -> str:
    """Select between English ``en`` and Greek ``el`` strings for the active language."""
    # Aplos pure-Python selector anti gia Qt tr()/.qm files: epitrepei live enallagh
    # glwssas kai epishs bilingual mhnymata mesa sto validation/report engine.
    return el if is_greek(lang) else en


def greek_upper(text: str) -> str:
    """Uppercase text while removing monotonic Greek accents (preserving diaereses)."""
    # Sto Unicode NFD o tonos spaei se xwristo char (\u0301) apo ta dialytika (\u0308),
    # opote afaireitai mono o tonos sta kefalaia (p.x. "ΕΪ" anti gia "ΕΊ") gia swsth typografia.
    decomposed = unicodedata.normalize("NFD", text.upper())
    stripped = "".join(ch for ch in decomposed if ch != "\u0301")
    return unicodedata.normalize("NFC", stripped)


def block_label(block_type_or_value: object, lang: str | None = None) -> str:
    """Return the localized display label for a BlockType or its string value."""
    raw = (
        block_type_or_value.value
        if hasattr(block_type_or_value, "value")
        else str(block_type_or_value)
    )
    pair = _BLOCK_LABEL_TRANSLATIONS.get(raw)
    if pair is None:
        return raw
    return pair[1] if is_greek(lang) else pair[0]


def get_block_labels(lang: str | None = None) -> dict["BlockType", str]:
    """Return a fresh ``{BlockType: label}`` dictionary for ``lang``."""
    from src.engine.models import BlockType

    return {bt: block_label(bt.value, lang) for bt in BlockType}


def translate_architecture(arch: str, lang: str | None = None) -> str:
    """Return a localized architecture label while keeping engine values canonical."""
    # O engine krataei panta ta canonical agglika onomata (gia JSON/CSV/tests),
    # kai h metafrash (symperilambanomenwn dynamikwn regexes) ginetai mono sto UI/report layer.
    if not is_greek(lang):
        return arch
    direct = _ARCH_TRANSLATIONS_EL.get(arch)
    if direct is not None:
        return direct
    m_mix = _MULTI_MIXERS_RE.match(arch)
    if m_mix:
        return f"Πολυβάθμιος Υποβιβασμός ({m_mix.group(1)} μίκτες)"
    m_stg = _MULTI_STAGES_RE.match(arch)
    if m_stg:
        return f"Πολυβάθμιος Υποβιβασμός ({m_stg.group(1)} βαθμίδες)"
    return arch
