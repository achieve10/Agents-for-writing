from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Protocol
from urllib.parse import quote_plus
from xml.etree import ElementTree


class LiteratureProviderError(RuntimeError):
    def __init__(self, provider: str, detail: str) -> None:
        super().__init__(detail)
        self.provider = provider
        self.detail = detail


def _key(author: str, year: str, title: str) -> str:
    family = author.split()[-1] if author else "reference"
    word = next(iter(re.findall(r"[A-Za-z]+", title)), "work")
    return re.sub(r"[^A-Za-z0-9]", "", f"{family.lower()}{year}{word.lower()}")


def _escape(value: str) -> str:
    for old, new in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("_", r"\_")):
        value = value.replace(old, new)
    return value


@dataclass(frozen=True)
class ReferenceRecord:
    key: str
    title: str
    authors: tuple[str, ...]
    year: str
    url: str
    identifier: str
    provider: str
    official_citation: str = ""

    @property
    def verified(self) -> bool:
        return bool(self.title and self.authors and self.year and self.url and self.identifier)

    def bibtex(self) -> str:
        fields = [
            f"  title = {{{_escape(self.title)}}}",
            f"  author = {{{_escape(' and '.join(self.authors))}}}",
            f"  year = {{{self.year}}}",
            f"  url = {{{_escape(self.url)}}}",
        ]
        if self.provider == "arxiv":
            fields.extend([f"  eprint = {{{_escape(self.identifier)}}}", "  archivePrefix = {arXiv}"])
        else:
            fields.append(f"  doi = {{{_escape(self.identifier)}}}")
        if self.official_citation:
            fields.append(f"  official_citation = {{{_escape(self.official_citation)}}}")
        return "@article{" + self.key + ",\n" + ",\n".join(fields) + "\n}"


class LiteratureProvider(Protocol):
    def search(self, query: str) -> list[ReferenceRecord]: ...


class CrossrefProvider:
    def __init__(self, fetch_json: Callable[[str], dict] | None = None) -> None:
        self.fetch_json = fetch_json or self._fetch_json

    @staticmethod
    def _fetch_json(url: str) -> dict:
        import requests

        response = requests.get(url, headers={"User-Agent": "PaperWorkflow/1.0"}, timeout=20)
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise LiteratureProviderError("crossref", str(exc)) from exc
        return response.json()

    def search(self, query: str) -> list[ReferenceRecord]:
        payload = self.fetch_json(
            "https://api.crossref.org/works?rows=5&query.bibliographic=" + quote_plus(query)
        )
        records: list[ReferenceRecord] = []
        for item in payload.get("message", {}).get("items", []):
            title_data = item.get("title", [])
            title = title_data[0] if title_data else ""
            authors = tuple(
                " ".join(part for part in (author.get("given", ""), author.get("family", "")) if part)
                for author in item.get("author", [])
            )
            date = item.get("published-print") or item.get("published-online") or {}
            parts = date.get("date-parts", [[]])
            year = str(parts[0][0]) if parts and parts[0] else ""
            identifier = str(item.get("DOI", ""))
            url = str(item.get("URL", ""))
            record = ReferenceRecord(
                key=_key(authors[0] if authors else "", year, title),
                title=title,
                authors=authors,
                year=year,
                url=url,
                identifier=identifier,
                provider="crossref",
            )
            if record.verified:
                records.append(record)
        return records


class ArxivProvider:
    _last_request_time: float = 0.0

    def __init__(self, fetch_text: Callable[[str], str] | None = None) -> None:
        self.fetch_text = fetch_text or self._fetch_text

    @staticmethod
    def _fetch_text(url: str) -> str:
        import time
        import requests

        # Rate limiting: minimum 3 seconds between requests
        now = time.time()
        elapsed = now - ArxivProvider._last_request_time
        if elapsed < 3.0:
            time.sleep(3.0 - elapsed)
        ArxivProvider._last_request_time = time.time()

        # Retry with exponential backoff on 429/5xx errors
        max_retries = 3
        for attempt in range(max_retries):
            response = requests.get(url, timeout=30)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < max_retries - 1:
                    wait = 2 ** (attempt + 2)  # 4s, 8s, 16s
                    time.sleep(wait)
                    continue
            try:
                response.raise_for_status()
            except requests.HTTPError as exc:
                raise LiteratureProviderError("arxiv", str(exc)) from exc
            return response.text
        # Should not reach here, but just in case
        response = requests.get(url, timeout=30)
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise LiteratureProviderError("arxiv", str(exc)) from exc
        return response.text

    def search(self, query: str) -> list[ReferenceRecord]:
        # Truncate very long queries to avoid URL length issues
        truncated_query = query[:200] if len(query) > 200 else query
        text = self.fetch_text(
            "https://export.arxiv.org/api/query?max_results=5&search_query=all:" + quote_plus(truncated_query)
        )
        namespace = {"atom": "http://www.w3.org/2005/Atom"}
        root = ElementTree.fromstring(text)
        records: list[ReferenceRecord] = []
        for entry in root.findall("atom:entry", namespace):
            url = (entry.findtext("atom:id", "", namespace) or "").strip()
            identifier = url.rsplit("/", 1)[-1]
            title = " ".join((entry.findtext("atom:title", "", namespace) or "").split())
            year = (entry.findtext("atom:published", "", namespace) or "")[:4]
            authors = tuple(
                (author.findtext("atom:name", "", namespace) or "").strip()
                for author in entry.findall("atom:author", namespace)
            )
            record = ReferenceRecord(
                key=_key(authors[0] if authors else "", year, title),
                title=title,
                authors=authors,
                year=year,
                url=url,
                identifier=identifier,
                provider="arxiv",
            )
            if record.verified:
                records.append(record)
        return records


def provider_registry() -> dict[str, type[CrossrefProvider] | type[ArxivProvider]]:
    return {"crossref": CrossrefProvider, "arxiv": ArxivProvider}
