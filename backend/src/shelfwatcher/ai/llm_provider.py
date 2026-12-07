import logging
from abc import ABC, abstractmethod
from typing import Dict, List, Optional

from src.shelfwatcher.config import settings

logger = logging.getLogger(__name__)


class BaseLLMProvider(ABC):
    """Provider abstraction so the application is never coupled to a single LLM vendor."""

    @abstractmethod
    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        raise NotImplementedError


class MockLLMProvider(BaseLLMProvider):
    """Deterministic grounded fallback when no external LLM API key is configured."""

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        return user_prompt


class GeminiLLMProvider(BaseLLMProvider):
    """Google Gemini through LangChain's ChatGoogleGenerativeAI."""

    def __init__(self, model: str, api_key: str):
        from langchain_google_genai import ChatGoogleGenerativeAI

        self.model = model
        self._client = ChatGoogleGenerativeAI(model=model, google_api_key=api_key, temperature=0.1)

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

        messages = [SystemMessage(content=system_prompt)]
        if history:
            for msg in history[-6:]:
                if msg.get("role") == "assistant":
                    messages.append(AIMessage(content=msg.get("content", "")))
                else:
                    messages.append(HumanMessage(content=msg.get("content", "")))
        messages.append(HumanMessage(content=user_prompt))
        resp = self._client.invoke(messages)
        return _text_of(resp.content)


def _text_of(content) -> str:
    """Gemini may return a list of content parts instead of a plain string."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type", "text") == "text":
                parts.append(str(part.get("text", "")))
        return "".join(parts)
    return str(content)


def get_llm_provider() -> BaseLLMProvider:
    provider = (settings.llm_provider or "mock").lower()
    if provider == "gemini":
        if not settings.llm_api_key:
            logger.warning("LLM_PROVIDER=gemini but LLM_API_KEY is empty; using the mock provider.")
            return MockLLMProvider()
        try:
            return GeminiLLMProvider(model=settings.llm_model, api_key=settings.llm_api_key)
        except Exception as exc:
            logger.warning("Falling back to MockLLMProvider: %s", exc)
    return MockLLMProvider()
