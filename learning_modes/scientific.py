"""Comprensione concettuale tramite richiamo, spiegazione e applicazione."""

import re
from typing import Any

from .base import LearningMode, custom_blocks, label_for, nonnegative_int, normalize_text
from .models import LearningStep


class ScientificMode(LearningMode):
    key = "scientific"
    label = "Scientifico / Concettuale"
    defaults = {
        "recallPause": 8,
        "askRelationships": True,
        "includeApplication": True,
    }

    def segment(self, text: str, custom: bool = False) -> list[str]:
        if custom:
            return custom_blocks(text)
        source = normalize_text(text)
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", source) if part.strip()]
        if len(paragraphs) > 1:
            return paragraphs
        # Una riga intenzionale equivale a un concetto. Se non esistono confini
        # espliciti, il contenuto resta intero e sarà separabile nel player.
        lines = [line.strip() for line in source.splitlines() if line.strip()]
        return lines or ([source] if source else [])

    def build(self, blocks: list[str], start: int = 0, parameters: dict[str, Any] | None = None) -> list[LearningStep]:
        if not blocks:
            return []
        settings = self.parameters(parameters)
        start = self._bounded_start(blocks, start)
        order = list(range(start, len(blocks)))
        pause = nonnegative_int(settings, "recallPause", 8)
        ask_relationships = bool(settings.get("askRelationships", True))
        steps: list[LearningStep] = []
        for offset, index in enumerate(order):
            label = label_for(index)
            steps.append(LearningStep(
                "read", blocks[index], [label], [index], label=label,
                phase="present", instruction=f"Presenta e comprendi il concetto {label}.",
            ))
            if offset == 0:
                steps.append(LearningStep(
                    "recall", blocks[index], [label], [index], hide_text=True,
                    audio_active=False, pause_for_response=True, pause_seconds=pause,
                    require_user_action=True, label=f"Recall {label}", phase="recall",
                    instruction=f"Nascondi il testo: spiega {label} con parole tue.",
                ))
                continue
            previous = order[offset - 1]
            relation_indexes = [previous, index]
            relation_labels = [label_for(i) for i in relation_indexes]
            if ask_relationships:
                steps.append(LearningStep(
                    "explain", "\n".join(blocks[i] for i in relation_indexes),
                    relation_labels, relation_indexes, hide_text=True, audio_active=False,
                    pause_for_response=True, pause_seconds=pause, require_user_action=True,
                    label=f"Relazione {'+'.join(relation_labels)}", phase="relationship",
                    instruction=f"Qual è il rapporto tra {relation_labels[0]} e {relation_labels[1]}? Spiegalo senza guardare.",
                ))
            cumulative = order[:offset + 1]
            cumulative_labels = [label_for(i) for i in cumulative]
            steps.append(LearningStep(
                "recall", "\n".join(blocks[i] for i in cumulative), cumulative_labels,
                cumulative, hide_text=True, audio_active=False, pause_for_response=True,
                pause_seconds=pause, require_user_action=True,
                label=f"Recall {'+'.join(cumulative_labels)}", phase="reconstruction",
                instruction=f"Ricostruisci e spiega {'+'.join(cumulative_labels)} con parole tue.",
            ))
        if bool(settings.get("includeApplication", True)):
            labels = [label_for(i) for i in order]
            steps.append(LearningStep(
                "solve", "\n".join(blocks[i] for i in order), labels, order,
                hide_text=True, audio_active=False, pause_for_response=True,
                pause_seconds=pause, require_user_action=True,
                label="APPLICA", phase="application",
                instruction="Fai un esempio o descrivi cosa succederebbe se una condizione cambiasse.",
            ))
        return steps
