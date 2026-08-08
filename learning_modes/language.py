"""Lingue: input, comprensione, imitazione, retrieval, output e transfer."""

from typing import Any

from .base import LearningMode, custom_blocks, label_for, nonempty_lines, nonnegative_int, positive_int
from .models import LearningStep


def _parts(block: str) -> tuple[str, str, str]:
    parts = [part.strip() for part in block.split("||", 2)]
    parts += [""] * (3 - len(parts))
    return parts[0], parts[1], parts[2]


class LanguageMode(LearningMode):
    key = "language"
    label = "Lingua straniera"
    defaults = {
        "variant": "sentence",
        "audioRepeats": 1,
        "showTranslation": True,
        "recallWithoutText": True,
        "includeProduction": True,
        "includeTransfer": True,
        "responsePause": 5,
        "nativeLanguage": "Italiano",
        "targetLanguage": "Lingua da imparare",
    }

    def segment(self, text: str, custom: bool = False) -> list[str]:
        return custom_blocks(text) if custom else nonempty_lines(text)

    def build(self, blocks: list[str], start: int = 0, parameters: dict[str, Any] | None = None) -> list[LearningStep]:
        if not blocks:
            return []
        settings = self.parameters(parameters)
        start = self._bounded_start(blocks, start)
        pause = nonnegative_int(settings, "responsePause", 5)
        audio_repeats = positive_int(settings, "audioRepeats", 1)
        variant = str(settings.get("variant", "sentence"))
        steps: list[LearningStep] = []
        for index in range(start, len(blocks)):
            target, native, transfer = _parts(blocks[index])
            label = label_for(index)
            steps.append(LearningStep(
                "listen", target, [label], [index], repetitions=audio_repeats,
                hide_text=True, label=f"{label} · ASCOLTA", phase="input",
                instruction="Ascolta senza leggere.", audio_text=target,
            ))
            steps.append(LearningStep(
                "read", target, [label], [index], label=f"{label} · ASCOLTA + LEGGI",
                phase="input_with_text", instruction="Ascolta di nuovo seguendo il testo.",
                audio_text=target,
            ))
            if bool(settings.get("showTranslation", True)):
                meaning = native or "Aggiungi la traduzione dopo || per mostrarla qui."
                steps.append(LearningStep(
                    "read", meaning, [label], [index], audio_active=False,
                    label=f"{label} · SIGNIFICATO", phase="comprehension",
                    instruction="Comprendi il significato prima di imitare.",
                    metadata={"missingTranslation": not bool(native)},
                ))
            steps.append(LearningStep(
                "repeat", target, [label], [index], hide_text=False,
                audio_active=True, pause_for_response=True, pause_seconds=pause,
                require_user_action=True, label=f"{label} · IMITA", phase="imitation",
                instruction="Ascolta, imita ritmo e pronuncia, poi continua.", audio_text=target,
            ))
            if bool(settings.get("recallWithoutText", True)):
                steps.append(LearningStep(
                    "recall", target, [label], [index], hide_text=True,
                    audio_active=False, pause_for_response=True, pause_seconds=pause,
                    require_user_action=True, label=f"{label} · RICHIAMO", phase="retrieval",
                    instruction="Audio e testo spenti: pronuncia la frase da memoria.",
                ))
            if bool(settings.get("includeProduction", True)):
                prompt = native or "Richiama il significato e produci la forma nella lingua da imparare."
                steps.append(LearningStep(
                    "produce", prompt, [label], [index], hide_text=False,
                    audio_active=False, pause_for_response=True, pause_seconds=pause,
                    require_user_action=True, label=f"{label} · PRODUCI", phase="output",
                    instruction="Parti dal significato e produci la frase straniera.",
                    metadata={"target": target},
                ))
            if bool(settings.get("includeTransfer", True)):
                prompt = transfer or (
                    "Usa la parola in una frase nuova." if variant == "vocabulary"
                    else "Cambia soggetto, tempo o complemento e produci una frase nuova."
                )
                steps.append(LearningStep(
                    "transfer", prompt, [label], [index], hide_text=False,
                    audio_active=False, pause_for_response=True, pause_seconds=pause,
                    require_user_action=True, label=f"{label} · TRANSFER", phase="transfer",
                    instruction="Non ripetere soltanto: riutilizza la struttura in un contesto nuovo.",
                    metadata={"target": target, "providedVariation": bool(transfer)},
                ))
        return steps
