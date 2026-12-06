"""Compiler diagnostics and the token-range helper for underlining."""

from __future__ import annotations

from dataclasses import dataclass

TOKEN_STOP_CHARS = set("(){}[];,.<>+-*/%&|^!~=?:'\"\\")


@dataclass(frozen=True)
class Diagnostic:
    """One compiler message mapped to a position in the editor."""

    line: int
    column: int
    severity: str  # "error" | "warning"
    message: str

    @property
    def is_error(self) -> bool:
        return self.severity == "error"


def diagnostic_range(text: str, diagnostic: Diagnostic) -> tuple[int, int]:
    """Return (start, length) of the token a diagnostic points at."""
    if not text:
        return 0, 0
    start = max(0, min(diagnostic.column - 1, len(text) - 1))
    end = start
    while (
        end < len(text)
        and not text[end].isspace()
        and text[end] not in TOKEN_STOP_CHARS
    ):
        end += 1
    length = max(1, end - start)
    length = min(length, len(text) - start)
    return start, length
