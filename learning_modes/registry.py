"""Registro esplicito dei motori: aggiungere un modo non modifica gli altri."""

from typing import Any

from .base import LearningMode
from .custom import CustomMode
from .language import LanguageMode
from .mathematics import MathematicsMode
from .poetry import PoetryMode
from .quran import QuranMode
from .scientific import ScientificMode
from .text import TextMode
from .transitions import SUPPORTED_MODES, reinforce


_MODES: dict[str, LearningMode] = {
    mode.key: mode
    for mode in (
        PoetryMode(),
        QuranMode(),
        TextMode(),
        ScientificMode(),
        MathematicsMode(),
        LanguageMode(),
        CustomMode(),
    )
}


ALIASES = {
    "poesia": "poetry",
    "corano": "quran",
    "hifz": "quran",
    "testo": "text",
    "scientifico": "scientific",
    "matematica": "mathematics",
    "lingua": "language",
    "personalizzato": "custom",
    "personalizzata": "custom",
}


def _mode(key: str) -> LearningMode:
    normalized = ALIASES.get(str(key or "").lower(), str(key or "").lower())
    if normalized not in _MODES:
        raise ValueError(f"Modalità di apprendimento non supportata: {key}")
    return _MODES[normalized]


def available_modes() -> list[dict[str, Any]]:
    return [
        {"key": mode.key, "label": mode.label, "defaults": dict(mode.defaults)}
        for mode in _MODES.values()
    ]


def default_parameters(key: str) -> dict[str, Any]:
    return dict(_mode(key).defaults)


def segment_content(key: str, text: str, custom: bool = False) -> list[str]:
    return _mode(key).segment(text, custom=custom)


def build_learning_plan(
    key: str,
    blocks: list[str],
    start: int = 0,
    parameters: dict[str, Any] | None = None,
    end: int | None = None,
) -> list[dict[str, Any]]:
    """Costruisce la sequenza sulla porzione ``start..end``, estremi inclusi.

    Troncare in coda basta per tutte le strategie: ognuna parte da ``start`` e
    arriva all'ultimo blocco che riceve, ed è così che anche i passi «tutto il
    testo» restano dentro la porzione scelta invece di correre fino in fondo.
    """
    cleaned = [str(block).strip() for block in blocks if str(block).strip()]
    if end is not None:
        limite = max(int(start), int(end))
        cleaned = cleaned[:limite + 1]
    return [
        step.to_dict()
        for step in _mode(key).build(cleaned, start=start, parameters=parameters)
    ]


def build_reinforcement(
    key: str,
    blocks: list[str],
    previous_index: int,
    current_index: int,
    parameters: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Passi che rinforzano la sola transizione fallita, senza ripartire da A."""
    normalized = ALIASES.get(str(key or "").lower(), str(key or "").lower())
    if normalized not in SUPPORTED_MODES:
        return []
    cleaned = [str(block).strip() for block in blocks if str(block).strip()]
    steps = reinforce(cleaned, int(previous_index), int(current_index), parameters)
    return [step.to_dict() for step in steps]
