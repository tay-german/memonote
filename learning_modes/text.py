"""Testi verbatim, discorsi e parti recitate basati su unità semantiche."""

from typing import Any

from .base import (
    LearningMode,
    custom_blocks,
    join_blocks,
    label_for,
    nonnegative_int,
    positive_int,
    semantic_sentences,
)
from .models import LearningStep


class TextMode(LearningMode):
    key = "text"
    label = "Testo / Discorso"
    defaults = {
        "newBlockRepeats": 1,
        "linkRepeats": 1,
        "cumulativeRepeats": 1,
        "fullTextRepeats": 1,
    }

    def segment(self, text: str, custom: bool = False) -> list[str]:
        return custom_blocks(text) if custom else semantic_sentences(text)

    def build(self, blocks: list[str], start: int = 0, parameters: dict[str, Any] | None = None) -> list[LearningStep]:
        if not blocks:
            return []
        settings = self.parameters(parameters)
        start = self._bounded_start(blocks, start)
        order = list(range(start, len(blocks)))
        full_repeats = nonnegative_int(settings, "fullTextRepeats", 1)
        steps: list[LearningStep] = []
        if full_repeats:
            steps.append(LearningStep(
                "read", join_blocks(blocks, order), [label_for(i) for i in order], order,
                repetitions=full_repeats, label="FULL", phase="whole",
                instruction="Ascolta il testo completo prima di lavorare sulle parti.",
            ))
        for offset, index in enumerate(order):
            label = label_for(index)
            steps.append(LearningStep(
                "repeat", blocks[index], [label], [index],
                repetitions=positive_int(settings, "newBlockRepeats", 1),
                label=label, phase="part", instruction="Ripeti l'unità semantica completa.",
            ))
            if offset:
                pair = order[offset - 1:offset + 1]
                labels = [label_for(i) for i in pair]
                steps.append(LearningStep(
                    "link", join_blocks(blocks, pair), labels, pair,
                    repetitions=positive_int(settings, "linkRepeats", 1),
                    label="+".join(labels), phase="linking",
                    instruction="Collega le due unità senza interrompere il significato.",
                ))
            if offset >= 2:
                cumulative = order[:offset + 1]
                labels = [label_for(i) for i in cumulative]
                steps.append(LearningStep(
                    "cumulative", join_blocks(blocks, cumulative), labels, cumulative,
                    repetitions=positive_int(settings, "cumulativeRepeats", 1),
                    label="+".join(labels), phase="cumulative",
                    instruction="Ripeti la porzione dall'inizio fino all'unità nuova.",
                ))
        if full_repeats:
            steps.append(LearningStep(
                "recall", join_blocks(blocks, order), [label_for(i) for i in order], order,
                repetitions=full_repeats, hide_text=True, audio_active=False,
                pause_for_response=True, require_user_action=True,
                pause_seconds=nonnegative_int(settings, "recallPause", 0),
                label="FULL", phase="whole_recall",
                instruction="Ricostruisci il testo completo senza guardare, poi continua.",
            ))
        return steps
