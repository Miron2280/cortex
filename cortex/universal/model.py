"""Shared, versioned contract for local analyzers. Names are typed, never executable."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Fact:
    source: str
    relation: str
    target: str
    line: int = 1
    status: str = 'INFERRED'
    analyzer: str = ''
    detail: str = ''


@dataclass(slots=True)
class Analysis:
    language: str
    level: int = 0
    facts: list[Fact] = field(default_factory=list)
    definitions: list[tuple[str, int, int]] = field(default_factory=list)
    calls: list[tuple[str, int, int, str]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    local_calls: list[int] = field(default_factory=list)
