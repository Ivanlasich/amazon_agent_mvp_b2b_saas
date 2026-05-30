from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional

from .apify_client import _load_env_value


DEFAULT_VK_LLM_BASE_URL = "https://ai-proxy.vk.team/v1"
DEFAULT_VK_LLM_MODEL = "deepseek-chat"


class VKLLMClient:
    """Minimal OpenAI-compatible client for VK ai-proxy chat completions."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        env_path: str = ".env.local",
        timeout_seconds: int = 30,
        bypass_proxy: bool = True,
    ) -> None:
        self.api_key = (
            api_key
            or os.environ.get("LLM_PROXY_API_KEY")
            or os.environ.get("VK_LLM_API_KEY")
            or _load_env_value(env_path, "LLM_PROXY_API_KEY")
            or _load_env_value(env_path, "VK_LLM_API_KEY")
        )
        if not self.api_key:
            raise RuntimeError("LLM_PROXY_API_KEY is required for VK LLM query generation.")
        self.base_url = (
            base_url
            or os.environ.get("LLM_PROXY_BASE_URL")
            or _load_env_value(env_path, "LLM_PROXY_BASE_URL")
            or DEFAULT_VK_LLM_BASE_URL
        ).rstrip("/")
        self.model = (
            model
            or os.environ.get("LLM_PROXY_MODEL")
            or _load_env_value(env_path, "LLM_PROXY_MODEL")
            or DEFAULT_VK_LLM_MODEL
        )
        self.timeout_seconds = timeout_seconds
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if bypass_proxy else urllib.request

    def complete_json(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 500,
        temperature: float = 0.0,
    ) -> Dict:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        response = self._post_json("/chat/completions", payload)
        content = response["choices"][0]["message"]["content"]
        return _parse_json_content(content)

    def _post_json(self, path: str, payload: Dict) -> Dict:
        url = f"{self.base_url}{path}"
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=self.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"VK LLM request failed with HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"VK LLM request failed: {exc.reason}") from exc


def _parse_json_content(content: str) -> Dict:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object from LLM response.")
    return parsed
