"""Chat endpoint — the primary gateway entrypoint that runs a prompt through the guardrail pipeline."""

from fastapi import APIRouter, Depends

from backend.config.dependencies import get_chat_service
from backend.schemas.chat import ChatRequest, ChatResponse
from backend.services.chat_service import ChatService

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def post_chat(
    request: ChatRequest,
    chat_service: ChatService = Depends(get_chat_service),
) -> ChatResponse:
    return await chat_service.handle_chat(request)
