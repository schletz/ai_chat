import asyncio
import contextlib
import logging
import threading
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request, status

from character_agent import CharacterAgent
from character_repository import CharacterRepository
from chat_exception import ChatException
from chat_history import ChatHistory
from chat_repository import ChatRepository
from dependencies import (
    get_character_agent,
    get_character_repository,
    get_chat_history,
    get_chat_repository,
    get_llm_lock,
    get_llm_service,
)
from llm_service import LLMService
from schemas import (
    AssistantMessageInsert,
    ChatMessage,
    ChatMessageUpdate,
    DirectorMessage,
    IdeaGenerateRequest,
    LastSceneMessagePatch,
    PlotMessage,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/characters")


async def _run_cancellable_inference(
    request: Request,
    llm_lock: asyncio.Lock,
    llm_service: LLMService,
    fn: Callable[..., Any],
    *args: Any,
) -> Any:
    """Serialize an inference call and abort the upstream HTTP request on client disconnect.

    Watches ``request.is_disconnected()`` while the worker thread runs; if the
    browser aborts the HTTP request, ``cancel_event`` is set and the active
    ``httpx.Client`` is closed so ``llama-server`` cancels generation immediately.
    """
    cancel_event = threading.Event()
    async with llm_lock:
        if await request.is_disconnected():
            raise HTTPException(status_code=499, detail="Client disconnected.")

        worker_task = asyncio.create_task(asyncio.to_thread(fn, *args, cancel_event))

        async def watch_disconnect() -> None:
            while not worker_task.done():
                if await request.is_disconnected():
                    logger.info("Client disconnected; cancelling active LLM inference.")
                    cancel_event.set()
                    llm_service.abort_active_request()
                    return
                await asyncio.sleep(0.2)

        watcher_task = asyncio.create_task(watch_disconnect())
        try:
            return await worker_task
        except ChatException as e:
            if cancel_event.is_set():
                raise HTTPException(status_code=499, detail="Request cancelled.") from e
            raise HTTPException(status_code=502, detail=str(e)) from e
        finally:
            watcher_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher_task


@router.get("/{name}/chat")
async def get_chat(
    name: str,
    fromTimestamp: int = 0,
    debug: bool = False,
    char_repo: CharacterRepository = Depends(get_character_repository),
    chat_history: ChatHistory = Depends(get_chat_history),
):
    """Retrieves the chat history for a specific character."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    return chat_history.get_history(fromTimestamp=fromTimestamp, debug=debug)


@router.get("/{name}/chat/context")
async def get_chat_context(
    name: str,
    char_repo: CharacterRepository = Depends(get_character_repository),
    chat_history: ChatHistory = Depends(get_chat_history),
):
    """Returns the assembled context of the current chat session for inspection."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    context = await asyncio.to_thread(
        chat_history.get_context,
        include_system_prompt=True,
        include_intro=True,
        include_history=True,
        include_plot=True,
        history_length=None,
    )
    return {"context": context}


@router.post("/{name}/chat", status_code=status.HTTP_201_CREATED)
async def send_chat_message(
    name: str,
    chat_msg: ChatMessage,
    request: Request,
    char_repo: CharacterRepository = Depends(get_character_repository),
    agent: CharacterAgent = Depends(get_character_agent),
    llm_service: LLMService = Depends(get_llm_service),
    llm_lock: asyncio.Lock = Depends(get_llm_lock),
):
    """Sends a user message to a character and gets a generated response."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found")

    bot_response = await _run_cancellable_inference(
        request, llm_lock, llm_service, agent.process_user_message, chat_msg.message
    )

    return {
        "role": "assistant",
        "content": bot_response.content,
        "total_tokens": bot_response.total_tokens,
    }


@router.post("/{name}/chat/director", status_code=status.HTTP_201_CREATED)
async def add_director_chat_message(
    name: str,
    director_msg: DirectorMessage,
    char_repo: CharacterRepository = Depends(get_character_repository),
    chat_repo: ChatRepository = Depends(get_chat_repository),
):
    """Adds a director instruction to the chat history without triggering inference."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    chat_repo.add_director_message(director_msg.message.strip())
    return {"message": "Director message added."}


@router.post("/{name}/chat/plot/insert", status_code=status.HTTP_201_CREATED)
async def insert_plot_chat_message(
    name: str,
    plot_msg: PlotMessage,
    char_repo: CharacterRepository = Depends(get_character_repository),
):
    """Stores a manually authored plot as the character's sticky note."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    char_repo.set_sticky_note(name, plot_msg.message)
    return {"message": "Plot message added."}


@router.post("/{name}/chat/plot/generate", status_code=status.HTTP_201_CREATED)
async def generate_director_plot(
    name: str,
    request: Request,
    char_repo: CharacterRepository = Depends(get_character_repository),
    agent: CharacterAgent = Depends(get_character_agent),
    llm_service: LLMService = Depends(get_llm_service),
    llm_lock: asyncio.Lock = Depends(get_llm_lock),
):
    """Generates a director plot and stores it in the character's plot field."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    await _run_cancellable_inference(
        request, llm_lock, llm_service, agent.generate_plot
    )

    return {"message": "Plot added."}


@router.post("/{name}/chat/summary/generate", status_code=status.HTTP_201_CREATED)
async def generate_summary(
    name: str,
    request: Request,
    char_repo: CharacterRepository = Depends(get_character_repository),
    agent: CharacterAgent = Depends(get_character_agent),
    llm_service: LLMService = Depends(get_llm_service),
    llm_lock: asyncio.Lock = Depends(get_llm_lock),
):
    """Summarizes the current session and appends the summary to the chat history."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    summary = await _run_cancellable_inference(
        request, llm_lock, llm_service, agent.summarize
    )

    return {"message": "Summary added.", "summary": summary}


@router.post("/{name}/chat/idea/generate", status_code=status.HTTP_201_CREATED)
async def generate_idea(
    name: str,
    idea_req: IdeaGenerateRequest,
    request: Request,
    char_repo: CharacterRepository = Depends(get_character_repository),
    agent: CharacterAgent = Depends(get_character_agent),
    llm_service: LLMService = Depends(get_llm_service),
    llm_lock: asyncio.Lock = Depends(get_llm_lock),
):
    """Turns a user idea into a plot instruction and inserts it as a director message."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    result = await _run_cancellable_inference(
        request, llm_lock, llm_service, agent.generate_idea, idea_req.idea
    )

    return {
        "message": "Idea added." if not result.is_error else "LLM error.",
        "idea": result.content,
        "is_error": result.is_error,
    }


@router.post("/{name}/chat/assistant", status_code=status.HTTP_201_CREATED)
async def request_assistant_chat_message(
    name: str,
    request: Request,
    char_repo: CharacterRepository = Depends(get_character_repository),
    agent: CharacterAgent = Depends(get_character_agent),
    llm_service: LLMService = Depends(get_llm_service),
    llm_lock: asyncio.Lock = Depends(get_llm_lock),
):
    """Requests an assistant turn for the chat history."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    bot_response = await _run_cancellable_inference(
        request, llm_lock, llm_service, agent.request_assistant_message
    )

    return {
        "role": "assistant",
        "content": bot_response.content,
        "total_tokens": bot_response.total_tokens,
    }


@router.post("/{name}/chat/assistant/insert", status_code=status.HTTP_201_CREATED)
async def insert_assistant_chat_message(
    name: str,
    assistant_msg: AssistantMessageInsert,
    char_repo: CharacterRepository = Depends(get_character_repository),
    chat_repo: ChatRepository = Depends(get_chat_repository),
):
    """Inserts a manually authored assistant message without triggering inference."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    chat_repo.add_assistant_message(assistant_msg.message.strip())
    return {"message": "Assistant message added."}


@router.post("/{name}/chat/user/insert", status_code=status.HTTP_201_CREATED)
async def insert_user_chat_message(
    name: str,
    chat_msg: ChatMessage,
    char_repo: CharacterRepository = Depends(get_character_repository),
    chat_repo: ChatRepository = Depends(get_chat_repository),
):
    """Inserts a user message without triggering inference."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    chat_repo.add_user_message(chat_msg.message.strip())
    return {"message": "User message added."}


@router.patch("/{name}/chat/{timestamp}")
async def update_chat_message(
    timestamp: int,
    payload: ChatMessageUpdate,
    chat_repo: ChatRepository = Depends(get_chat_repository),
):
    """Updates the textual content of an existing chat message identified by its timestamp."""
    if not chat_repo.update_message_content(timestamp, payload.content):
        raise HTTPException(status_code=404, detail="Message not found.")
    return {"message": "Message updated."}


@router.patch("/{name}/chat/{timestamp}/scene")
async def set_last_scene_message(
    timestamp: int,
    payload: LastSceneMessagePatch,
    chat_repo: ChatRepository = Depends(get_chat_repository),
):
    """Sets or clears the ``last_scene_message`` flag of a chat message."""
    if not chat_repo.set_last_scene_message(timestamp, payload.last_scene_message):
        raise HTTPException(status_code=404, detail="Message not found.")
    return {"message": "Message updated."}


@router.delete("/{name}/chat/messages")
async def delete_all_chat_messages(
    name: str,
    char_repo: CharacterRepository = Depends(get_character_repository),
    chat_repo: ChatRepository = Depends(get_chat_repository),
):
    """Deletes the entire chat history for a specific character."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail="Character not found.")

    deleted = chat_repo.delete_all_messages()
    return {"message": "Chat history cleared.", "deleted": deleted}


@router.delete("/{name}/chat/{timestamp}")
async def delete_chat_message(
    timestamp: int,
    chat_repo: ChatRepository = Depends(get_chat_repository),
):
    """Deletes a specific message from the chat history using its timestamp."""
    if not chat_repo.delete_message(timestamp):
        raise HTTPException(status_code=404, detail="Message not found.")
    return {"message": "Message deleted."}
