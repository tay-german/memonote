"""Primitive condivise, senza logica specifica dei singoli metodi."""

import re
from abc import ABC, abstractmethod
from typing import Any

from .models import LearningStep


def normalize_text(text: str) -> str:
    source = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    source = re.sub(r"[ \t]+\n", "\n", source)
    source = re.sub(r"\n[ \t]+", "\n", source)
    source = re.sub(r"\n{3,}", "\n\n", source)
    return source.strip()


def custom_blocks(text: str) -> list[str]:
    return [part.strip() for part in normalize_text(text).split("*") if part.strip()]


def nonempty_lines(text: str) -> list[str]:
    return [line.strip() for line in normalize_text(text).splitlines() if line.strip()]


def semantic_sentences(text: str) -> list[str]:
    """Divide solo ai confini di frase o paragrafo, mai ogni N parole."""
    result: list[str] = []
    for paragraph in re.split(r"\n+", normalize_text(text)):
        result.extend(
            sentence.strip()
            for sentence in re.findall(
                r"[^.!?。！？]+[.!?。！？]+(?:[\"'»”’)]*)|[^.!?。！？]+$",
                paragraph,
            )
            if sentence.strip()
        )
    return result


def label_for(index: int) -> str:
    """Etichette stile foglio di calcolo: A..Z, AA..AZ..."""
    value = int(index) + 1
    label = ""
    while value:
        value, remainder = divmod(value - 1, 26)
        label = chr(65 + remainder) + label
    return label


def index_for(label: str) -> int:
    """Inverso di label_for: A->0, B->1, AA->26. -1 se l'etichetta non è valida."""
    text = str(label or "").strip().upper()
    if not text or not text.isalpha():
        return -1
    value = 0
    for character in text:
        value = value * 26 + (ord(character) - 64)
    return value - 1


def positive_int(parameters: dict[str, Any], name: str, default: int) -> int:
    try:
        return max(1, int(parameters.get(name, default)))
    except (TypeError, ValueError):
        return default


def nonnegative_int(parameters: dict[str, Any], name: str, default: int) -> int:
    try:
        return max(0, int(parameters.get(name, default)))
    except (TypeError, ValueError):
        return default


def join_blocks(blocks: list[str], indexes: list[int]) -> str:
    return "\n".join(blocks[index] for index in indexes)


class LearningMode(ABC):
    key = ""
    label = ""
    defaults: dict[str, Any] = {}

    def parameters(self, supplied: dict[str, Any] | None = None) -> dict[str, Any]:
        return {**self.defaults, **(supplied or {})}

    @abstractmethod
    def segment(self, text: str, custom: bool = False) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def build(
        self,
        blocks: list[str],
        start: int = 0,
        parameters: dict[str, Any] | None = None,
    ) -> list[LearningStep]:
        raise NotImplementedError

    def _bounded_start(self, blocks: list[str], start: int) -> int:
        if not blocks:
            return 0
        return max(0, min(int(start), len(blocks) - 1))
