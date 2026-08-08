"""Hifz ayah-per-ayah con consolidamento del passaggio (rabt)."""

import re
from typing import Any

from .base import LearningMode, custom_blocks, label_for, nonempty_lines, positive_int
from .models import LearningStep


def _ayah_segments(text: str) -> list[str]:
    return [segment.strip() for segment in text.split("||") if segment.strip()]


def _ayah_text(text: str) -> str:
    return " ".join(_ayah_segments(text))


class QuranMode(LearningMode):
    key = "quran"
    label = "Corano / Hifz"
    defaults = {
        "variant": "3x3",
        "ayahRepeats": 3,
        "linkRepeats": 3,
        "cumulativeRepeats": 3,
        "segmentRepeats": 3,
    }

    def segment(self, text: str, custom: bool = False) -> list[str]:
        if custom:
            return custom_blocks(text)
        lines = nonempty_lines(text)
        if len(lines) > 1:
            return lines
        source = lines[0] if lines else ""
        # Si usa soltanto un marcatore esplicito di fine ayah. Senza un confine
        # verificabile l'intero testo resta una ayah: nessun taglio arbitrario.
        if "۝" in source:
            parts = re.findall(r".*?۝(?:[\u0660-\u0669\d]+)?(?=\s|$)|.+$", source)
            return [part.strip() for part in parts if part.strip()]
        return lines

    def build(self, blocks: list[str], start: int = 0, parameters: dict[str, Any] | None = None) -> list[LearningStep]:
        if not blocks:
            return []
        settings = self.parameters(parameters)
        variant = str(settings.get("variant", "3x3"))
        preset = {"3x3": 3, "5x5": 5, "10x10": 10}.get(variant)
        ayah_repeats = preset or positive_int(settings, "ayahRepeats", 3)
        link_repeats = preset or positive_int(settings, "linkRepeats", 3)
        cumulative_repeats = preset or positive_int(settings, "cumulativeRepeats", 3)
        segment_repeats = preset or positive_int(settings, "segmentRepeats", ayah_repeats)
        start = self._bounded_start(blocks, start)
        order = list(range(start, len(blocks)))
        clean_blocks = [_ayah_text(block) for block in blocks]
        steps: list[LearningStep] = []
        for offset, index in enumerate(order):
            label = label_for(index)
            segments = _ayah_segments(blocks[index])
            if len(segments) > 1:
                learned_segments: list[str] = []
                for segment_index, segment in enumerate(segments):
                    segment_label = f"{label}{segment_index + 1}"
                    learned_segments.append(segment)
                    steps.append(LearningStep(
                        "repeat", segment, [segment_label], [index],
                        repetitions=segment_repeats, label=segment_label,
                        phase="ayah_segment", instruction="Memorizza il segmento naturale dell'ayah.",
                        metadata={"ayah": label, "segment": segment_index + 1},
                    ))
                    if segment_index:
                        joined_label = "+".join(f"{label}{i + 1}" for i in range(segment_index + 1))
                        steps.append(LearningStep(
                            "link", " ".join(learned_segments), [joined_label], [index],
                            repetitions=link_repeats, label=joined_label,
                            phase="intra_ayah_link", instruction="Collega i segmenti e ricomponi l'ayah.",
                            metadata={"ayah": label},
                        ))
            steps.append(LearningStep(
                "repeat", clean_blocks[index], [label], [index], repetitions=ayah_repeats,
                label=label, phase="memorization", instruction=f"Memorizza l'ayah {label}.",
            ))
            if offset:
                previous = order[offset - 1]
                pair = [previous, index]
                pair_labels = [label_for(i) for i in pair]
                steps.append(LearningStep(
                    "link", "\n".join(clean_blocks[i] for i in pair), pair_labels, pair,
                    repetitions=link_repeats, label="+".join(pair_labels), phase="rabt",
                    instruction="Rabt: consolida la fine dell'ayah precedente e l'inizio della successiva.",
                ))
            if offset >= 2:
                cumulative = order[:offset + 1]
                cumulative_labels = [label_for(i) for i in cumulative]
                steps.append(LearningStep(
                    "cumulative", "\n".join(clean_blocks[i] for i in cumulative),
                    cumulative_labels, cumulative, repetitions=cumulative_repeats,
                    label="+".join(cumulative_labels), phase="cumulative_recitation",
                    instruction="Recita cumulativamente tutte le ayah della porzione.",
                ))
        return steps
