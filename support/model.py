"""OpenAI-compatible endpoint. Local llama.cpp does not require credentials."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from openai import AsyncOpenAI
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def build_model() -> OpenAIChatModel:
    url = os.getenv("LLM_BASE_URL", "http://127.0.0.1:18555/v1")
    parsed = urlsplit(url)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if not (parsed.scheme == "https" or (local and parsed.scheme == "http")):
        raise ValueError("Для удалённого сервера нужен HTTPS")
    key = os.getenv("LLM_API_KEY")
    if not local and not key:
        raise ValueError("Задайте LLM_API_KEY для удалённого сервера")
    client = AsyncOpenAI(
        base_url=url, api_key=key or "local", timeout=30, max_retries=0
    )
    return OpenAIChatModel(
        os.getenv("LLM_MODEL", "local-shop"),
        provider=OpenAIProvider(openai_client=client),
    )
