from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Callable, Any

import requests


class LLMConfigurationError(ValueError):
    pass


class LLMRuntimeError(RuntimeError):
    pass


def _load_env(path: Path | None) -> dict[str, str]:
    values: dict[str, str] = {}
    if path and path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
    values.update(os.environ)
    return values


class AnthropicCompatibleLLM:
    def __init__(self, env_file: Path | None = None, post: Callable[..., Any] = requests.post) -> None:
        values = _load_env(env_file)
        self.base_url = values.get("LLM_BASE_URL", "").rstrip("/")
        self.api_key = values.get("LLM_API_KEY", "")
        self.messages_path = values.get("LLM_MESSAGES_PATH", "/v1/messages")
        self.timeout_seconds = int(values.get("LLM_TIMEOUT_SECONDS", "300"))
        self.max_tokens = int(values.get("LLM_MAX_TOKENS", "16000"))
        self._post = post
        self.models = {
            key[len("LLM_MODEL_") :].lower(): value
            for key, value in values.items()
            if key.startswith("LLM_MODEL_") and value
        }
        aliases = {
            "source_reader": "reader",
            "reference_pdf_reader": "reader",
            "scene_analyst": "reader",
            "literature_agent": "literature",
            "literature_search_tool": "literature",
            "citation_bank_builder": "literature",
            "outline_agent": "outline",
            "blueprint_agent": "outline",
            "chapter_writer": "writer",
            "proof_writer": "writer",
            "proof_verifier": "reviewer",
            "transition_writer": "writer",
            "experiment_summarizer": "writer",
            "evidence_bank_builder": "writer",
            "integrity_audit": "reviewer",
            "thesis_reviewer": "reviewer",
            "thesis_reviser": "reviser",
            "logic_transfer_checker": "reviewer",
        }
        for new_name, old_name in aliases.items():
            if new_name not in self.models and old_name in self.models:
                self.models[new_name] = self.models[old_name]
        # Vision model for image analysis (separate from text models)
        self.vision_model = values.get("LLM_VISION_MODEL", "")
        self.vision_base_url = values.get("LLM_VISION_BASE_URL", "").rstrip("/") or self.base_url
        self.vision_api_key = values.get("LLM_VISION_API_KEY", "") or self.api_key
        if not self.base_url or not self.api_key:
            raise LLMConfigurationError("LLM_BASE_URL and LLM_API_KEY are required for Phase 2")

    def enforce_distinct_writer_reviewer(self) -> None:
        writer = self.models.get("chapter_writer") or self.models.get("writer")
        reviewer = self.models.get("thesis_reviewer") or self.models.get("reviewer")
        if not writer or not reviewer:
            raise LLMConfigurationError("Writer and reviewer model assignments are required for Phase 2")
        if writer == reviewer:
            raise LLMConfigurationError("Writer and reviewer models must be distinct")

    _SAFETY_REJECTION_PATTERNS = (
        "request was rejected",
        "considered high risk",
        "safety filter",
        "content policy",
        "harmful content",
        "cannot assist with",
        "unable to process",
    )

    def generate(self, agent: str, system: str, user: str) -> str:
        import time as _time

        model = self.models.get(agent.lower())
        if not model:
            raise LLMConfigurationError(f"No model configured for agent: {agent}")

        max_retries = 5
        last_exc = None
        for attempt in range(max_retries):
            try:
                response = self._post(
                    self.base_url + self.messages_path,
                    headers={
                        "x-api-key": self.api_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": model,
                        "max_tokens": self.max_tokens,
                        "system": system,
                        "messages": [{"role": "user", "content": user}],
                    },
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
                text = "".join(item.get("text", "") for item in payload.get("content", []))
                # Detect safety filter rejections and retry
                text_lower = text.lower()
                if any(pat in text_lower for pat in self._SAFETY_REJECTION_PATTERNS):
                    last_exc = LLMRuntimeError(f"Safety filter rejection for agent `{agent}`: {text[:200]}")
                    if attempt < max_retries - 1:
                        _time.sleep(2 ** (attempt + 1))
                        continue
                    raise last_exc
                return text
            except requests.Timeout as exc:
                last_exc = exc
                if attempt < max_retries - 1:
                    _time.sleep(2 ** (attempt + 1))
                    continue
                raise LLMRuntimeError(
                    f"LLM request timed out for agent `{agent}` after {self.timeout_seconds}s ({max_retries} attempts). "
                    "Increase LLM_TIMEOUT_SECONDS in .env.local, then rerun the workflow."
                ) from exc
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < max_retries - 1:
                    _time.sleep(2 ** (attempt + 1))
                    continue
                raise LLMRuntimeError(f"LLM request failed for agent `{agent}` after {max_retries} attempts: {exc}") from exc
        # Should not reach here
        raise LLMRuntimeError(f"LLM request failed for agent `{agent}`: {last_exc}")

    def generate_json(self, agent: str, system: str, user: str) -> dict:
        raw = self.generate(agent, system + "\nReturn valid JSON only.", user)
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1].rsplit("```", 1)[0]

        def _fix_and_parse(text: str) -> dict:
            """Try to parse JSON with progressively more aggressive fixes."""
            # Attempt 1: direct parse
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                pass
            # Attempt 2: escape unescaped backslashes
            import re
            fixed = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', text)
            try:
                return json.loads(fixed)
            except json.JSONDecodeError:
                pass
            # Attempt 3: replace LaTeX commands (e.g. \cite{...}) with placeholder
            no_latex = re.sub(r'\\[a-zA-Z]+\{[^}]*\}', '[REF]', text)
            try:
                return json.loads(no_latex)
            except json.JSONDecodeError:
                pass
            # Attempt 4: extract JSON object and retry
            json_match = re.search(r'\{.*\}', text, re.DOTALL)
            if json_match:
                extracted = json_match.group()
                try:
                    return json.loads(extracted)
                except json.JSONDecodeError:
                    fixed_extracted = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', extracted)
                    try:
                        return json.loads(fixed_extracted)
                    except json.JSONDecodeError:
                        no_latex_extracted = re.sub(r'\\[a-zA-Z]+\{[^}]*\}', '[REF]', extracted)
                        try:
                            return json.loads(no_latex_extracted)
                        except json.JSONDecodeError:
                            pass
            # Attempt 5: try to repair truncated JSON by closing open structures
            repaired = text.rstrip()
            if repaired and not repaired.endswith('}'):
                # Close any open string
                if repaired.count('"') % 2 != 0:
                    repaired += '"'
                # Remove trailing incomplete key-value (e.g., trailing comma or colon)
                repaired = re.sub(r'[,:]\s*$', '', repaired)
                # Track bracket nesting order and close in reverse (innermost first)
                stack = []
                in_string = False
                escape_next = False
                for ch in repaired:
                    if escape_next:
                        escape_next = False
                        continue
                    if ch == '\\' and in_string:
                        escape_next = True
                        continue
                    if ch == '"' and not escape_next:
                        in_string = not in_string
                        continue
                    if in_string:
                        continue
                    if ch == '{':
                        stack.append('}')
                    elif ch == '[':
                        stack.append(']')
                    elif ch in ('}', ']'):
                        if stack and stack[-1] == ch:
                            stack.pop()
                # Close in reverse order (innermost first)
                for closing in reversed(stack):
                    repaired += closing
                try:
                    return json.loads(repaired)
                except json.JSONDecodeError:
                    # Try with LaTeX commands replaced
                    no_latex = re.sub(r'\\[a-zA-Z]+\{[^}]*\}', '[REF]', repaired)
                    no_latex = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', no_latex)
                    try:
                        return json.loads(no_latex)
                    except json.JSONDecodeError:
                        pass
            # Attempt 6: extract key fields from truncated/malformed JSON using regex
            import re as _re
            passed_match = _re.search(r'"passed"\s*:\s*(true|false)', text, _re.IGNORECASE)
            if passed_match:
                passed_val = passed_match.group(1).lower() == "true"
                return {
                    "passed": passed_val,
                    "mode": "content_review",
                    "critical_issues": [],
                    "repairable_issues": [],
                    "_truncated_recovery": True,
                }
            raise LLMRuntimeError(
                f"Invalid JSON response for agent `{agent}`. Raw response excerpt: {text[:300]}"
            )

        return _fix_and_parse(raw)

    def generate_with_images(self, agent: str, system: str, text: str, images: list[dict[str, str]]) -> str:
        """Send text + images to a vision-capable model.

        Args:
            agent: agent name for model lookup
            system: system prompt
            text: text content
            images: list of dicts with 'data' (base64 bytes), 'media_type' (e.g. 'image/png'), 'name' (filename)
        """
        model = self.vision_model or self.models.get(agent.lower())
        if not model:
            raise LLMConfigurationError(f"No vision model configured for agent: {agent}")

        # Build multimodal content blocks
        content_blocks = []
        for img in images:
            media_type = img.get("media_type", "image/png")
            data_b64 = base64.b64encode(img["data"]).decode("ascii")
            content_blocks.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": data_b64,
                },
            })
        content_blocks.append({"type": "text", "text": text})

        base_url = self.vision_base_url or self.base_url
        api_key = self.vision_api_key or self.api_key

        try:
            response = self._post(
                base_url + self.messages_path,
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": self.max_tokens,
                    "system": system,
                    "messages": [{"role": "user", "content": content_blocks}],
                },
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
        except requests.Timeout as exc:
            raise LLMRuntimeError(
                f"Vision LLM request timed out for agent `{agent}` after {self.timeout_seconds}s."
            ) from exc
        except requests.RequestException as exc:
            raise LLMRuntimeError(f"Vision LLM request failed for agent `{agent}`: {exc}") from exc
        payload = response.json()
        return "".join(item.get("text", "") for item in payload.get("content", []))
