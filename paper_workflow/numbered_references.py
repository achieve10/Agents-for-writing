from __future__ import annotations

import re
from dataclasses import dataclass


_CITATION = re.compile(r"\\cite[a-zA-Z]*\s*\{([^{}]+)\}")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_REFERENCE_HEADINGS = {"参考文献", "references", "bibliography"}


@dataclass(frozen=True)
class NumberedReference:
    number: int
    key: str
    text: str


def prepare_numbered_references(
    markdown: str,
    bibtex: str,
) -> tuple[str, list[NumberedReference]]:
    """Replace citation commands with numbers and collect cited references."""
    entries = _parse_bibtex(bibtex)
    body = _strip_existing_references(markdown)
    citation_order: list[str] = []

    for match in _CITATION.finditer(body):
        for key in _citation_keys(match.group(1)):
            if key not in citation_order:
                citation_order.append(key)

    numbers = {key: index for index, key in enumerate(citation_order, start=1)}

    def replace_citation(match: re.Match[str]) -> str:
        cited_numbers = [
            str(numbers[key])
            for key in _citation_keys(match.group(1))
            if key in numbers
        ]
        return f"[{', '.join(cited_numbers)}]" if cited_numbers else ""

    body = _CITATION.sub(replace_citation, body).rstrip()
    references = [
        NumberedReference(number=numbers[key], key=key, text=_format_reference(entries.get(key), key))
        for key in citation_order
    ]
    return body, references


def append_markdown_references(
    markdown: str,
    references: list[NumberedReference],
) -> str:
    if not references:
        return markdown.rstrip()
    lines = [markdown.rstrip(), "", "## 参考文献", ""]
    lines.extend(f"[{reference.number}] {reference.text}" for reference in references)
    return "\n".join(lines).rstrip() + "\n"


def _citation_keys(value: str) -> list[str]:
    return [key.strip() for key in value.split(",") if key.strip()]


def _strip_existing_references(markdown: str) -> str:
    lines = markdown.splitlines()
    result: list[str] = []
    skipping_level: int | None = None

    for line in lines:
        heading = _HEADING.match(line.strip())
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip().lower().rstrip(":：")
            if title in _REFERENCE_HEADINGS:
                skipping_level = level
                continue
            if skipping_level is not None and level <= skipping_level:
                skipping_level = None
        if skipping_level is None:
            result.append(line)

    return "\n".join(result)


def _format_reference(fields: dict[str, str] | None, key: str) -> str:
    if not fields:
        return key

    official = fields.get("official_citation") or fields.get("formatted_citation")
    if official:
        return official.strip()

    authors = [
        author.strip()
        for author in re.split(r"\s+and\s+", fields.get("author", ""), flags=re.IGNORECASE)
        if author.strip()
    ]
    parts: list[str] = []
    if authors:
        parts.append("; ".join(authors))
    if fields.get("title"):
        parts.append(fields["title"].strip())
    if fields.get("year"):
        parts.append(fields["year"].strip())

    identifier = fields.get("doi") or fields.get("eprint") or fields.get("url")
    if identifier:
        label = "DOI" if fields.get("doi") else "arXiv" if fields.get("eprint") else "URL"
        parts.append(f"{label}: {identifier.strip()}")

    return ". ".join(part.rstrip(".") for part in parts if part).rstrip(".") + "."


def _parse_bibtex(bibtex: str) -> dict[str, dict[str, str]]:
    entries: dict[str, dict[str, str]] = {}
    index = 0
    while index < len(bibtex):
        at = bibtex.find("@", index)
        if at < 0:
            break
        opening = _next_opening_delimiter(bibtex, at + 1)
        if opening < 0:
            break
        closing = "}" if bibtex[opening] == "{" else ")"
        end = _balanced_end(bibtex, opening, bibtex[opening], closing)
        if end < 0:
            break
        payload = bibtex[opening + 1 : end]
        comma = payload.find(",")
        if comma >= 0:
            key = payload[:comma].strip()
            if key:
                entries[key] = _parse_fields(payload[comma + 1 :])
        index = end + 1
    return entries


def _next_opening_delimiter(text: str, start: int) -> int:
    braces = [position for position in (text.find("{", start), text.find("(", start)) if position >= 0]
    return min(braces) if braces else -1


def _balanced_end(text: str, start: int, opening: str, closing: str) -> int:
    depth = 0
    quoted = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == '"':
            quoted = not quoted
            continue
        if quoted:
            continue
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return index
    return -1


def _parse_fields(payload: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    index = 0
    while index < len(payload):
        while index < len(payload) and (payload[index].isspace() or payload[index] == ","):
            index += 1
        name_start = index
        while index < len(payload) and (payload[index].isalnum() or payload[index] in "_-"):
            index += 1
        name = payload[name_start:index].strip().lower()
        while index < len(payload) and payload[index].isspace():
            index += 1
        if not name or index >= len(payload) or payload[index] != "=":
            index += 1
            continue
        index += 1
        while index < len(payload) and payload[index].isspace():
            index += 1
        value, index = _read_field_value(payload, index)
        fields[name] = value.strip()
    return fields


def _read_field_value(payload: str, index: int) -> tuple[str, int]:
    if index >= len(payload):
        return "", index
    if payload[index] == "{":
        end = _balanced_end(payload, index, "{", "}")
        if end >= 0:
            return payload[index + 1 : end], end + 1
    if payload[index] == '"':
        cursor = index + 1
        escaped = False
        while cursor < len(payload):
            char = payload[cursor]
            if char == '"' and not escaped:
                return payload[index + 1 : cursor], cursor + 1
            escaped = char == "\\" and not escaped
            if char != "\\":
                escaped = False
            cursor += 1
    end = payload.find(",", index)
    if end < 0:
        end = len(payload)
    return payload[index:end].strip(), end
