"""Apprendimento matematico tramite esempi svolti e fading per passaggi."""

import re
from typing import Any

from .base import LearningMode, custom_blocks, label_for, nonnegative_int, normalize_text
from .models import LearningStep


class MathematicsMode(LearningMode):
    key = "mathematics"
    label = "Matematica"
    defaults = {
        "predictNextStep": True,
        "showStepByStep": True,
        "responsePause": 8,
        "includeMixedProblem": True,
    }

    def segment(self, text: str, custom: bool = False) -> list[str]:
        if custom:
            return custom_blocks(text)
        source = normalize_text(text)
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", source) if part.strip()]
        if len(paragraphs) > 1:
            return paragraphs
        lines = [line.strip() for line in source.splitlines() if line.strip()]
        return lines or ([source] if source else [])

    def build(self, blocks: list[str], start: int = 0, parameters: dict[str, Any] | None = None) -> list[LearningStep]:
        if not blocks:
            return []
        settings = self.parameters(parameters)
        start = self._bounded_start(blocks, start)
        order = list(range(start, len(blocks)))
        pause = nonnegative_int(settings, "responsePause", 8)
        steps: list[LearningStep] = []
        first = order[0]
        first_label = label_for(first)
        show_steps = bool(settings.get("showStepByStep", True))
        steps.append(LearningStep(
            "read", blocks[first], [first_label], [first], label="ESEMPIO SVOLTO",
            phase="worked_example",
            instruction=(
                "Studia il problema e tutti i passaggi della soluzione."
                if show_steps else "Studia il problema e la soluzione completa."
            ),
            metadata={"guidance": "worked_example", "showStepByStep": show_steps},
        ))
        if len(order) == 1:
            return steps

        second = order[1]
        second_label = label_for(second)
        if bool(settings.get("predictNextStep", True)):
            steps.append(LearningStep(
                "predict", blocks[second], [second_label], [second], hide_text=False,
                audio_active=False, pause_for_response=True, pause_seconds=pause,
                require_user_action=True, label="PREVEDI", phase="step_prediction",
                instruction="Problema simile: osserva il primo passaggio e prevedi quello successivo.",
                metadata={"guidance": "first_steps_shown"},
            ))
        steps.append(LearningStep(
            "solve", blocks[second], [second_label], [second], hide_text=False,
            audio_active=False, pause_for_response=True, pause_seconds=pause,
            require_user_action=True, label="PRATICA GUIDATA", phase="guided_practice",
            instruction="Completa i passaggi mancanti usando l'esempio come guida.",
            metadata={"guidance": "high"},
        ))
        if len(order) >= 3:
            third = order[2]
            third_label = label_for(third)
            steps.append(LearningStep(
                "solve", blocks[third], [third_label], [third], audio_active=False,
                pause_for_response=True, pause_seconds=pause, require_user_action=True,
                label="AIUTO RIDOTTO", phase="reduced_guidance",
                instruction="Risolvi il nuovo problema: è mostrata solo una parte iniziale dell'aiuto.",
                metadata={"guidance": "reduced"},
            ))
        if len(order) >= 4:
            fourth = order[3]
            fourth_label = label_for(fourth)
            steps.append(LearningStep(
                "solve", blocks[fourth], [fourth_label], [fourth], hide_text=False,
                audio_active=False, pause_for_response=True, pause_seconds=pause,
                require_user_action=True, label="PROBLEMA AUTONOMO", phase="independent_practice",
                instruction="Risolvi il problema senza passaggi mostrati.",
                metadata={"guidance": "none"},
            ))
        if bool(settings.get("includeMixedProblem", True)) and len(order) >= 5:
            for mixed in order[4:]:
                mixed_label = label_for(mixed)
                steps.append(LearningStep(
                    "solve", blocks[mixed], [mixed_label], [mixed], hide_text=False,
                    audio_active=False, pause_for_response=True, pause_seconds=pause,
                    require_user_action=True, label="PROBLEMA MISTO", phase="mixed_problem",
                    instruction="Scegli prima la strategia adatta, poi risolvi il problema differente.",
                    metadata={"guidance": "strategy_selection"},
                ))
        return steps
