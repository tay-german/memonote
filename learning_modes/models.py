"""Contratto comune prodotto da tutti i motori di apprendimento."""

from dataclasses import asdict, dataclass, field
from typing import Any


STEP_TYPES = {
    "listen", "read", "repeat", "recall", "link", "cumulative",
    "explain", "predict", "solve", "produce", "transfer",
}


@dataclass(frozen=True)
class LearningStep:
    """Una singola azione eseguibile dal player comune.

    ``blocks`` contiene le etichette leggibili (A, B, C...), mentre
    ``block_indexes`` conserva gli indici reali usati dal player.
    """

    type: str
    content: str
    blocks: list[str]
    block_indexes: list[int]
    repetitions: int = 1
    hide_text: bool = False
    audio_active: bool = True
    pause_for_response: bool = False
    pause_seconds: int = 0
    require_user_action: bool = False
    instruction: str = ""
    label: str = ""
    audio_text: str = ""
    phase: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.type not in STEP_TYPES:
            raise ValueError(f"Tipo LearningStep non supportato: {self.type}")
        if not self.content.strip() and not self.instruction.strip():
            raise ValueError("LearningStep richiede contenuto o istruzione")
        if self.repetitions < 1:
            raise ValueError("Le ripetizioni devono essere almeno 1")

    def to_dict(self) -> dict[str, Any]:
        dati = asdict(self)
        # API in camelCase per restare naturale nel frontend JavaScript.
        return {
            "type": dati["type"],
            "content": dati["content"],
            "blocks": dati["blocks"],
            "blockIndexes": dati["block_indexes"],
            "repetitions": dati["repetitions"],
            "hideText": dati["hide_text"],
            "audioActive": dati["audio_active"],
            "pauseForResponse": dati["pause_for_response"],
            "pauseSeconds": dati["pause_seconds"],
            "requireUserAction": dati["require_user_action"],
            "instruction": dati["instruction"],
            "label": dati["label"],
            "audioText": dati["audio_text"] or dati["content"],
            "phase": dati["phase"],
            "metadata": dati["metadata"],
        }
