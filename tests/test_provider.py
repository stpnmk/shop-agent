import os

import pytest
from pydantic_ai import Agent

from support.model import build_model


def test_reject_insecure_remote(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://example.org/v1")
    with pytest.raises(ValueError):
        build_model()


@pytest.mark.live
@pytest.mark.skipif(
    not os.getenv("SHOP_LIVE"), reason="Set SHOP_LIVE=1 to probe provider"
)
def test_tool_roundtrip():
    calls = []
    agent = Agent(
        build_model(),
        instructions="Всегда вызывай инструмент для проверки, затем кратко ответь на русском.",
    )

    @agent.tool_plain
    def order_status(order_id: str) -> str:
        """Проверить статус заказа по номеру."""
        calls.append(order_id)
        return "Статус заказа: оплачен. Сумма 7920 руб."

    result = agent.run_sync(
        "Проверь статус A-107. Какая сумма?",
        model_settings={"temperature": 0, "max_tokens": 150},
    )
    print(calls, result.output, result.usage)
    assert calls == ["A-107"] and "7920" in result.output.replace(" ", "")
    assert result.usage.input_tokens > 0 and result.usage.output_tokens > 0
