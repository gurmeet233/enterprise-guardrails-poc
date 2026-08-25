"""
Unit tests for `IntentClassifierService.classify`: verifies it sends the
text as a user message alongside the fixed-vocabulary system prompt,
recognizes a valid label, and fails safe (falls back to
`FALLBACK_ACTION`) on both an unrecognized label and an underlying LLM
error — a classifier hiccup must never block a request that would
otherwise have gone through.
"""

from collections.abc import AsyncIterator

import pytest

from backend.interfaces.llm_provider import LLMProvider
from backend.models.llm import LLMChunk, LLMRequest, LLMResponse, ModelInfo
from backend.services.intent_classifier_service import FALLBACK_ACTION, IntentClassifierService
from backend.utils.exceptions import LLMProviderError


class _StubLLMProvider(LLMProvider):
    def __init__(self, content: str | None = None, error: Exception | None = None) -> None:
        self._content = content
        self._error = error
        self.generate_calls: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.generate_calls.append(request)
        if self._error is not None:
            raise self._error
        assert self._content is not None
        return LLMResponse(content=self._content, model="gemini-2.5-flash-lite")

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        raise NotImplementedError

    def get_model_info(self) -> ModelInfo:
        return ModelInfo(provider_name="gemini", model_name="gemini-2.5-flash-lite")

    def get_provider_name(self) -> str:
        return "gemini"


@pytest.mark.asyncio
async def test_classify_recognizes_a_valid_label() -> None:
    llm = _StubLLMProvider(content="export")
    service = IntentClassifierService(classifier_llm=llm)

    action = await service.classify("Please export all the patient records")

    assert action == "export"


@pytest.mark.asyncio
async def test_classify_sends_text_as_user_message() -> None:
    llm = _StubLLMProvider(content="chat_completion")
    service = IntentClassifierService(classifier_llm=llm)

    await service.classify("What's the weather today?")

    request = llm.generate_calls[0]
    assert request.messages[-1].role == "user"
    assert request.messages[-1].content == "What's the weather today?"
    assert request.messages[0].role == "system"


@pytest.mark.asyncio
async def test_classify_is_case_and_whitespace_insensitive() -> None:
    llm = _StubLLMProvider(content="  EXPORT  \n")
    service = IntentClassifierService(classifier_llm=llm)

    action = await service.classify("dump everything")

    assert action == "export"


@pytest.mark.asyncio
async def test_classify_falls_back_on_unrecognized_label() -> None:
    llm = _StubLLMProvider(content="something the model made up")
    service = IntentClassifierService(classifier_llm=llm)

    action = await service.classify("some text")

    assert action == FALLBACK_ACTION


@pytest.mark.asyncio
async def test_classify_falls_back_on_llm_error() -> None:
    llm = _StubLLMProvider(error=LLMProviderError("boom"))
    service = IntentClassifierService(classifier_llm=llm)

    action = await service.classify("some text")

    assert action == FALLBACK_ACTION
