from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-v4-flash"


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    api_key: str
    base_url: str
    model: str
    temperature: float = 0.4

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "LLMConfig":
        file_values = _read_env_file(env_file or _default_env_file())
        provider = _setting(file_values, "LLM_PROVIDER", "deepseek").strip().lower() or "deepseek"
        api_key = _setting(file_values, "LLM_API_KEY", "") or _setting(file_values, "DEEPSEEK_API_KEY", "")
        base_url = _setting(file_values, "LLM_BASE_URL", DEFAULT_DEEPSEEK_BASE_URL).strip().rstrip("/")
        model = _setting(file_values, "LLM_MODEL", DEFAULT_DEEPSEEK_MODEL).strip() or DEFAULT_DEEPSEEK_MODEL
        temperature_raw = _setting(file_values, "LLM_TEMPERATURE", "0.4").strip()
        try:
            temperature = float(temperature_raw)
        except ValueError:
            temperature = 0.4
        return cls(
            provider=provider,
            api_key=api_key.strip(),
            base_url=base_url,
            model=model,
            temperature=temperature,
        )


def is_llm_enabled(config: LLMConfig | None = None) -> bool:
    config = config or LLMConfig.from_env()
    if os.getenv("LLM_DISABLED", "").strip().lower() in {"1", "true", "yes", "on"}:
        return False
    return config.provider == "deepseek" and bool(config.api_key)


def generate_text(
    system_prompt: str,
    user_prompt: str,
    config: LLMConfig | None = None,
    timeout_seconds: int = 20,
) -> str:
    config = config or LLMConfig.from_env()
    if not is_llm_enabled(config):
        raise RuntimeError("LLM is not enabled. Set DEEPSEEK_API_KEY or LLM_API_KEY.")

    payload = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": config.temperature,
        "stream": False,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{config.base_url}/chat/completions",
        data=data,
        headers={
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM request failed: HTTP {exc.code} {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"LLM request failed: {exc.reason}") from exc

    parsed = json.loads(raw)
    content = _extract_message_content(parsed)
    if not content:
        raise RuntimeError("LLM response did not include message content.")
    return content.strip()


def _extract_message_content(response: dict[str, Any]) -> str:
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    message = first.get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    return content if isinstance(content, str) else ""


def _default_env_file() -> Path:
    return Path(__file__).resolve().parents[1] / ".env"


def _setting(file_values: dict[str, str], name: str, default: str) -> str:
    return os.getenv(name) or file_values.get(name, default)


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values
