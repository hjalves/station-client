"""text/gemini parser."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Text:
    text: str


@dataclass
class Link:
    url: str
    label: str

    @property
    def text(self) -> str:
        return self.label or self.url


@dataclass
class Heading:
    level: int
    text: str


@dataclass
class ListItem:
    text: str


@dataclass
class Quote:
    text: str


@dataclass
class Preformatted:
    alt: str
    lines: list[str] = field(default_factory=list)


Line = Text | Link | Heading | ListItem | Quote | Preformatted


def parse(source: str) -> list[Line]:
    out: list[Line] = []
    pre: Preformatted | None = None
    for raw in source.splitlines():
        if raw.startswith("```"):
            if pre is None:
                pre = Preformatted(raw[3:].strip())
            else:
                out.append(pre)
                pre = None
            continue
        if pre is not None:
            pre.lines.append(raw)
        elif raw.startswith("=>"):
            parts = raw[2:].strip().split(maxsplit=1)  # space or tab separates
            if parts:
                out.append(Link(parts[0], parts[1].strip() if len(parts) > 1 else ""))
        elif raw.startswith("#"):
            level = len(raw) - len(raw.lstrip("#"))
            if level <= 3:
                out.append(Heading(level, raw[level:].strip()))
            else:
                out.append(Text(raw))
        elif raw.startswith("* "):
            out.append(ListItem(raw[2:]))
        elif raw.startswith(">"):
            out.append(Quote(raw[1:].lstrip()))
        else:
            out.append(Text(raw))
    if pre is not None:  # unterminated block
        out.append(pre)
    return out


def links(lines: list[Line]) -> list[Link]:
    return [line for line in lines if isinstance(line, Link)]
