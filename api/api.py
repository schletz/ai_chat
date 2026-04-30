"""FastAPI entry point for the AI Chat API."""

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config_manager import ConfigManager
from routers import auth, characters, chat, system
from win_asyncio_patch import silence_proactor_connection_reset

# Mute the benign WinError 10054 spam from the Proactor loop on Windows.
silence_proactor_connection_reset()

load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise ValueError("SECRET_KEY was not found in the .env file!")

DATA_DIR = os.getenv("DATA_DIR", "data")
TOOLS_DIR = os.getenv("TOOLS_DIR", "tools")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))
SSL_KEYFILE = os.getenv("SSL_KEYFILE", "key.pem")
SSL_CERTFILE = os.getenv("SSL_CERTFILE", "cert.pem")

CORS_ORIGINS_STR = os.getenv("CORS_ORIGINS", "")
CORS_ORIGINS = [origin.strip() for origin in CORS_ORIGINS_STR.split(",") if origin.strip()]

ALGORITHM = "HS256"


logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="(%(asctime)s) %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Single app-wide lock to serialize inference against single-slot backends (e.g. llama-server -np 1).
llm_lock = asyncio.Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown lifecycle.

    Registers immutable configuration values and the inference lock on
    ``app.state`` and ensures ``system_config.json`` exists on disk.
    Per-request services (ConfigManager, LLMService, LLMToolCollection) are
    resolved as scoped FastAPI dependencies.
    """
    app.state.llm_lock = llm_lock
    app.state.data_dir = DATA_DIR
    app.state.tools_dir = TOOLS_DIR
    app.state.secret_key = SECRET_KEY
    app.state.algorithm = ALGORITHM

    active_model = ConfigManager(DATA_DIR).get_active_model_data()
    if active_model:
        logger.info(
            "Active model '%s' configured for OpenAI-compatible endpoint %s.",
            active_model["id"],
            active_model["url"],
        )
    else:
        logger.warning("No active OpenAI-compatible model endpoint found in system_config.json.")

    yield
    logger.info("Shutting down server...")


app = FastAPI(
    title="AI Chat API",
    description="REST API for OpenAI-compatible LLM interaction with character routing and JWT auth.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    # Required for public HTTPS origins (e.g. GitHub Pages) calling localhost under Chromium PNA.
    allow_private_network=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(auth.router)
app.include_router(characters.router)
app.include_router(chat.router)
app.include_router(system.router)


if __name__ == "__main__":
    uvicorn.run(
        "api:app",
        host=HOST,
        port=PORT,
        ssl_keyfile=SSL_KEYFILE,
        ssl_certfile=SSL_CERTFILE,
        timeout_graceful_shutdown=5,
        log_level="warning",
    )
