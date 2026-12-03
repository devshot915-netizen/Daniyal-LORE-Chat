from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from . import database
from .admin_api import require_admin
from .services.local_ai_service import (
    create_provider_record,
    discover_all_models,
    get_provider,
    list_providers,
    safe_provider,
    test_provider,
)

router = APIRouter(prefix="/api/local-ai", tags=["local-ai-providers"])


def _provider_payload(payload: dict, provider_id: str | None = None) -> dict:
    try:
        return create_provider_record(payload, provider_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/providers")
def get_local_ai_providers():
    return [safe_provider(item) for item in list_providers()]


@router.post("/providers", status_code=201)
def add_local_ai_provider(payload: dict = Body(...), admin: dict = Depends(require_admin)):
    item = _provider_payload(payload)
    database.execute(
        """INSERT INTO local_ai_providers
        (id, name, provider_type, base_url, api_key, enabled, is_default)
        VALUES (?, ?, ?, ?, ?, ?, 0)""",
        (item["id"], item["name"], item["provider_type"], item["base_url"], item["api_key"], item["enabled"]),
    )
    return safe_provider(get_provider(item["id"]))


@router.put("/providers/{provider_id}")
def edit_local_ai_provider(provider_id: str, payload: dict = Body(...), admin: dict = Depends(require_admin)):
    current = get_provider(provider_id)
    merged = {
        "name": payload.get("name", current["name"]),
        "provider_type": payload.get("provider_type", current["provider_type"]),
        "base_url": payload.get("base_url", current["base_url"]),
        "api_key": payload.get("api_key") or current["api_key"],
        "enabled": payload.get("enabled", current["enabled"]),
    }
    item = _provider_payload(merged, provider_id)
    database.execute(
        """UPDATE local_ai_providers
        SET name=?, provider_type=?, base_url=?, api_key=?, enabled=?, updated_at=CURRENT_TIMESTAMP
        WHERE id=?""",
        (item["name"], item["provider_type"], item["base_url"], item["api_key"], item["enabled"], provider_id),
    )
    return safe_provider(get_provider(provider_id))


@router.delete("/providers/{provider_id}", status_code=204)
def remove_local_ai_provider(provider_id: str, admin: dict = Depends(require_admin)):
    provider = get_provider(provider_id)
    if provider["is_default"]:
        raise HTTPException(status_code=409, detail="The built-in Ollama provider cannot be deleted. You can disable it.")
    database.execute("DELETE FROM local_ai_providers WHERE id=?", (provider_id,))
    for key in ("primary_model", "utility_model"):
        row = database.fetch_one("SELECT value FROM app_settings WHERE key=?", (key,))
        if row and row["value"].startswith(provider_id + "::"):
            database.execute("UPDATE app_settings SET value='' WHERE key=?", (key,))
    return None


@router.post("/providers/{provider_id}/test")
async def verify_local_ai_provider(provider_id: str, admin: dict = Depends(require_admin)):
    try:
        result = await test_provider(get_provider(provider_id))
        return result
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except Exception as error:
        return {"success": False, "model_count": 0, "models": [], "error": str(error)}


@router.get("/models")
async def get_all_local_ai_models():
    return await discover_all_models()
