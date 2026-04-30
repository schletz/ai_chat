"""FastAPI router for managing character resources."""

from fastapi import APIRouter, Depends, HTTPException, status

from character_repository import CharacterRepository
from dependencies import get_character_repository
from schemas import (
    CharacterAnswerCountPatch,
    CharacterCreate,
    CharacterUpdate,
)

router = APIRouter(prefix="/characters")


@router.get("")
async def get_characters(
    char_repo: CharacterRepository = Depends(get_character_repository),
) -> dict[str, list]:
    """Retrieve all characters for the authenticated user."""
    return {"characters": char_repo.data}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_character(
    char: CharacterCreate,
    char_repo: CharacterRepository = Depends(get_character_repository),
) -> dict[str, str]:
    """Create a new character with the provided configuration."""
    if char_repo.get_character_by_name(char.name) is not None:
        raise HTTPException(status_code=400, detail="Character already exists")

    char_repo.insert_character(
        name=char.name,
        character_name=char.character_name or "",
        user_name=char.user_name or "",
        system_prompt=char.system_prompt,
        intro=char.intro or "",
        send_intro=char.send_intro,
        plot=char.plot or "",
        plot_generation_system_prompt=char.plot_generation_system_prompt or "",
        plot_generation_content=char.plot_generation_content or "",
        sticky_note=char.sticky_note or "",
        sticky_note_pos=char.sticky_note_pos,
        summarize_prompt=char.summarize_prompt or "",
        idea_generation_system_prompt=char.idea_generation_system_prompt or "",
        idea_generation_content=char.idea_generation_content or "",
        reasoning_effort=char.reasoning_effort,
        preserve_thinking=char.preserve_thinking,
        full_history_for_last_n=char.full_history_for_last_n,
        cap_history=char.cap_history,
        answer_count=char.answer_count,
    )
    return {"message": f"Character {char.name} created."}


@router.put("/{name}")
async def update_character(
    name: str,
    update_data: CharacterUpdate,
    char_repo: CharacterRepository = Depends(get_character_repository),
) -> dict[str, str]:
    """Update the configuration of an existing character."""
    try:
        update_dict = update_data.model_dump(exclude_unset=True)
        char_repo.set_character_settings(character=name, **update_dict)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    return {"message": f"Character {name} updated."}


@router.patch("/{name}/answer-count")
async def patch_answer_count(
    name: str,
    payload: CharacterAnswerCountPatch,
    char_repo: CharacterRepository = Depends(get_character_repository),
) -> dict[str, str]:
    """Update only the number of assistant answers generated per request."""
    if char_repo.get_character_by_name(name) is None:
        raise HTTPException(status_code=404, detail=f"Character {name} not found")

    try:
        char_repo.set_character_settings(
            character=name,
            answer_count=payload.answer_count,
        )
        return {"message": f"Character {name} answer_count updated."}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.delete("/{name}")
async def delete_character(
    name: str,
    char_repo: CharacterRepository = Depends(get_character_repository),
) -> dict[str, str]:
    """Permanently remove a character and its associated chat history."""
    if char_repo.delete_character(name):
        return {"message": f"Character {name} successfully deleted."}
    raise HTTPException(status_code=404, detail="Character not found.")
