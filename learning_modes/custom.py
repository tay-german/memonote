"""Sequenza scritta dall'utente, così un metodo nuovo non tocca il motore.

Sintassi di un token: ``[?]ETICHETTE[×N]``

    A          l'unità A, una volta
    A×3        l'unità A, tre volte
    AB         A e B insieme (collegamento)
    A+B+C      uguale, separatore esplicito: obbligatorio oltre la Z
    FULL       tutte le unità della porzione
    ?ABC       come sopra ma a testo nascosto, richiamo con conferma

Esempio: ``FULL A×3 B×3 AB×2 C×3 BC×2 ?ABC``
"""

import re
from typing import Any

from .base import (
    LearningMode,
    custom_blocks,
    index_for,
    join_blocks,
    label_for,
    nonempty_lines,
)
from .models import LearningStep


_TOKEN = re.compile(r"^(\?)?([A-Za-z+]+)(?:\s*[x×*]\s*(\d+))?$")


def _indexes(labels: str, order: list[int]) -> list[int]:
    if labels.upper() == "FULL":
        return list(order)
    parts = labels.split("+") if "+" in labels else list(labels)
    indexes = []
    for part in parts:
        index = index_for(part)
        if index not in order:
            raise ValueError(f"L'unità «{part.upper()}» non esiste nella porzione scelta")
        indexes.append(index)
    return indexes


class CustomMode(LearningMode):
    key = "custom"
    label = "Personalizzato"
    defaults = {
        "sequence": "",
        "hideTextPause": 8,
    }

    def segment(self, text: str, custom: bool = False) -> list[str]:
        return custom_blocks(text) if custom else nonempty_lines(text)

    def build(self, blocks: list[str], start: int = 0, parameters: dict[str, Any] | None = None) -> list[LearningStep]:
        if not blocks:
            return []
        settings = self.parameters(parameters)
        order = list(range(self._bounded_start(blocks, start), len(blocks)))
        pause = max(0, int(settings.get("hideTextPause", 8) or 0))
        steps: list[LearningStep] = []
        for token in str(settings.get("sequence", "")).replace(",", " ").split():
            match = _TOKEN.match(token)
            if not match:
                raise ValueError(f"Passo non riconosciuto: «{token}»")
            hidden, labels, repeats = match.groups()
            indexes = _indexes(labels, order)
            is_full = labels.upper() == "FULL"
            display = "FULL" if is_full else "+".join(label_for(i) for i in indexes)
            steps.append(LearningStep(
                self._type(len(indexes), bool(hidden), is_full),
                join_blocks(blocks, indexes),
                [label_for(i) for i in indexes],
                indexes,
                repetitions=max(1, int(repeats or 1)),
                hide_text=bool(hidden),
                audio_active=not hidden,
                pause_for_response=bool(hidden),
                pause_seconds=pause if hidden else 0,
                require_user_action=bool(hidden),
                label=("? " if hidden else "") + display,
                phase="custom",
                instruction=(
                    "Richiama a memoria, poi conferma." if hidden
                    else "Passo definito da te."
                ),
            ))
        return steps

    @staticmethod
    def _type(count: int, hidden: bool, is_full: bool) -> str:
        if hidden:
            return "recall"
        if is_full:
            return "read"
        return "repeat" if count == 1 else "link" if count == 2 else "cumulative"
