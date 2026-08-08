"""Stato dei collegamenti tra unità e rinforzo mirato del punto debole.

Risolve il problema «conosco tutti i versi ma non ricordo quale viene dopo».
Lo stato vive nella sessione: la persistenza tra giorni appartiene al modulo di
ripasso, che qui resta deliberatamente fuori.
"""

from typing import Any

from .base import join_blocks, label_for, positive_int
from .models import LearningStep


# Ordine interno, mai mostrato all'utente.
STATUSES = ("unknown", "weak", "acceptable", "strong")

# Il rinforzo per coppia ha senso dove l'ordine è verbatim.
SUPPORTED_MODES = ("poetry", "quran", "text")

_PROMOTION = {
    "unknown": "acceptable",
    "weak": "acceptable",
    "acceptable": "strong",
    "strong": "strong",
}


def transition_key(previous_index: int, current_index: int) -> str:
    return f"{label_for(previous_index)}->{label_for(current_index)}"


def update_status(current: str, success: bool) -> str:
    """Un fallimento riporta sempre a weak; un successo sale di un gradino."""
    if not success:
        return "weak"
    return _PROMOTION.get(current, "acceptable")


def reinforce(
    blocks: list[str],
    previous_index: int,
    current_index: int,
    parameters: dict[str, Any] | None = None,
) -> list[LearningStep]:
    """Rinforza la sola coppia debole: B, C, B+C. Non riparte mai da A."""
    if previous_index == current_index:
        return []
    for index in (previous_index, current_index):
        if not 0 <= index < len(blocks):
            raise ValueError(f"Unità fuori intervallo per il rinforzo: {index}")
    settings = parameters or {}
    single = positive_int(settings, "reinforceRepeats", 1)
    linked = positive_int(settings, "reinforceLinkRepeats", 2)
    pair = [previous_index, current_index]
    pair_labels = [label_for(index) for index in pair]
    steps = [
        LearningStep(
            "repeat", blocks[index], [label_for(index)], [index], repetitions=single,
            label=label_for(index), phase="reinforce",
            instruction="Rinforzo mirato: ripeti l'unità isolata.",
            metadata={"transition": transition_key(previous_index, current_index)},
        )
        for index in pair
    ]
    steps.append(LearningStep(
        "link", join_blocks(blocks, pair), pair_labels, pair, repetitions=linked,
        label="+".join(pair_labels), phase="reinforce_link",
        instruction="Ripeti il solo passaggio che è saltato, senza tornare all'inizio.",
        metadata={"transition": transition_key(previous_index, current_index)},
    ))
    return steps
