import asyncio

import jwt
from fastapi import Depends, HTTPException, Request, status

from character_agent import CharacterAgent
from character_repository import CharacterRepository
from chat_history import ChatHistory
from chat_repository import ChatRepository
from config_manager import ConfigManager
from llm_service import LLMService
from tool_collection import LLMToolCollection
from user_repository import UserRepository


def get_llm_lock(request: Request) -> asyncio.Lock:
    """Retrieve the app-wide asynchronous lock serializing LLM inference calls."""
    return request.app.state.llm_lock


def get_data_dir(request: Request) -> str:
    """Retrieve the application data directory path."""
    return request.app.state.data_dir


def get_tools_dir(request: Request) -> str:
    """Retrieve the application tools directory path."""
    return request.app.state.tools_dir


def get_secret_key(request: Request) -> str:
    """Retrieve the secret key used for JWT signing and verification."""
    return request.app.state.secret_key


def get_algorithm(request: Request) -> str:
    """Retrieve the algorithm used for JWT encoding and decoding."""
    return request.app.state.algorithm


def get_config_manager(data_dir: str = Depends(get_data_dir)) -> ConfigManager:
    """Initialize a scoped configuration manager for the current request."""
    return ConfigManager(data_dir)


def get_llm_service(
    config_manager: ConfigManager = Depends(get_config_manager),
) -> LLMService:
    """Initialize a scoped LLMService bound to the currently active endpoint."""
    active_model = config_manager.get_active_model_data()
    if not active_model:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No active OpenAI-compatible model endpoint configured.",
        )
    return LLMService(
        url=active_model["url"],
        api_key=active_model.get("api_key"),
        model=active_model.get("model"),
    )


def get_tool_collection(
    tools_dir: str = Depends(get_tools_dir),
    data_dir: str = Depends(get_data_dir),
    config_manager: ConfigManager = Depends(get_config_manager),
    llm_service: LLMService = Depends(get_llm_service),
) -> LLMToolCollection:
    """Initialize a scoped tool collection bound to the request's LLMService."""
    return LLMToolCollection(tools_dir, data_dir, config_manager, llm_service)


def get_user_repository(data_dir: str = Depends(get_data_dir)) -> UserRepository:
    """Initialize and retrieve a user repository instance."""
    return UserRepository(data_dir)


async def get_current_user(
    request: Request,
    secret_key: str = Depends(get_secret_key),
    algorithm: str = Depends(get_algorithm),
) -> str:
    """Extract and validate the current user from the JWT cookie."""
    token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )

    try:
        payload = jwt.decode(token, secret_key, algorithms=[algorithm])
        username: str = payload.get("sub")
        if not username:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
        return username
    except jwt.PyJWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalid or expired"
        ) from e


def get_character_repository(
    data_dir: str = Depends(get_data_dir),
    username: str = Depends(get_current_user),
) -> CharacterRepository:
    """Initialize and retrieve a character repository instance."""
    return CharacterRepository(data_dir, username)


def get_chat_repository(
    name: str,
    data_dir: str = Depends(get_data_dir),
    username: str = Depends(get_current_user),
) -> ChatRepository:
    """Initialize and retrieve a chat repository instance."""
    return ChatRepository(data_dir, username, name)


def get_chat_history(
    char_repo: CharacterRepository = Depends(get_character_repository),
    chat_repo: ChatRepository = Depends(get_chat_repository),
) -> ChatHistory:
    """Initialize and retrieve a chat history assembler instance."""
    return ChatHistory(char_repo, chat_repo)


def get_character_agent(
    chat_history: ChatHistory = Depends(get_chat_history),
    llm_service: LLMService = Depends(get_llm_service),
    tool_coll: LLMToolCollection = Depends(get_tool_collection),
) -> CharacterAgent:
    """Initialize and retrieve a character agent instance."""
    return CharacterAgent(chat_history, llm_service, tool_coll)
