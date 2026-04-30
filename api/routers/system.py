import logging

from fastapi import APIRouter, Depends, HTTPException

from config_manager import ConfigManager
from dependencies import get_config_manager
from schemas import ModelChangeRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/system")


@router.get("/models")
async def get_system_models(
    config_manager: ConfigManager = Depends(get_config_manager),
):
    """Retrieve available OpenAI-compatible model endpoints and the active model ID."""
    return {
        "active_model_id": config_manager.get_active_model_id(),
        "models": config_manager.get_available_models(),
    }


@router.post("/model")
async def change_model(
    req: ModelChangeRequest,
    config_manager: ConfigManager = Depends(get_config_manager),
):
    """Switch the active OpenAI-compatible LLM endpoint in system_config.json."""
    target_model = next(
        (m for m in config_manager.get_available_models() if m.get("id") == req.model_id),
        None,
    )
    if target_model is None:
        raise HTTPException(status_code=404, detail="Model ID not found")

    config = config_manager.get_config()
    config["active_model_id"] = req.model_id
    config_manager.save_config(config)

    logger.info("Switched active model endpoint to '%s' (%s).", req.model_id, target_model["url"])
    return {"message": f"Switched active model to {req.model_id}."}
