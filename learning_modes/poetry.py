"""Memorizzazione verbatim di poesia: whole/part/link/cumulative/whole."""

from typing import Any

from .base import (
    LearningMode,
    custom_blocks,
    join_blocks,
    label_for,
    nonempty_lines,
    nonnegative_int,
    positive_int,
)
from .models import LearningStep


class PoetryMode(LearningMode):
    key = "poetry"
    label = "Poesia"
    defaults = {
        "newBlockRepeats": 2,
        "linkRepeats": 2,
        "cumulativeRepeats": 1,
        "fullTextRepeats": 1,
    }

    def segment(self, text: str, custom: bool = False) -> list[str]:
        return custom_blocks(text) if custom else nonempty_lines(text)

    def build(self, blocks: list[str], start: int = 0, parameters: dict[str, Any] | None = None) -> list[LearningStep]:
        if not blocks:
            return []
        settings = self.parameters(parameters)
        start = self._bounded_start(blocks, start)
        order = list(range(start, len(blocks)))
        new_repeats = positive_int(settings, "newBlockRepeats", 2)
        link_repeats = positive_int(settings, "linkRepeats", 2)
        cumulative_repeats = positive_int(settings, "cumulativeRepeats", 1)
        full_repeats = nonnegative_int(settings, "fullTextRepeats", 1)
        steps: list[LearningStep] = []
        if full_repeats:
            steps.append(LearningStep(
                "read", join_blocks(blocks, order), [label_for(i) for i in order], order,
                repetitions=full_repeats, label="FULL", phase="whole",
                instruction="Ascolta o leggi il testo completo, mantenendo ritmo e continuità.",
            ))
        for offset, index in enumerate(order):
            label = label_for(index)
            steps.append(LearningStep(
                "repeat", blocks[index], [label], [index], repetitions=new_repeats,
                label=label, phase="part", instruction=f"Ripeti il verso {label}.",
            ))
            if offset:
                previous = order[offset - 1]
                pair = [previous, index]
                pair_labels = [label_for(i) for i in pair]
                steps.append(LearningStep(
                    "link", join_blocks(blocks, pair), pair_labels, pair,
                    repetitions=link_repeats, label="+".join(pair_labels), phase="linking",
                    instruction="Collega il verso precedente al nuovo verso.",
                ))
            # AB è già il collegamento; dalla terza unità aggiungiamo ABC, ABCD...
            if offset >= 2:
                cumulative = order[:offset + 1]
                cumulative_labels = [label_for(i) for i in cumulative]
                steps.append(LearningStep(
                    "cumulative", join_blocks(blocks, cumulative), cumulative_labels, cumulative,
                    repetitions=cumulative_repeats, label="+".join(cumulative_labels), phase="cumulative",
                    instruction="Recita dall'inizio della porzione fino al nuovo verso.",
                ))
        if full_repeats:
            steps.append(LearningStep(
                "recall", join_blocks(blocks, order), [label_for(i) for i in order], order,
                repetitions=full_repeats, hide_text=True, audio_active=False,
                pause_for_response=True, require_user_action=True,
                pause_seconds=nonnegative_int(settings, "recallPause", 0),
                label="FULL", phase="whole_recall",
                instruction="Recita il testo completo senza guardare, poi continua.",
            ))
        return steps
