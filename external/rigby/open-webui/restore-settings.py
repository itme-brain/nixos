import asyncio
import json
import sys

from sqlalchemy import select

from open_webui.internal.db import get_async_db
from open_webui.models.config import Config
from open_webui.models.models import ModelForm, Models
from open_webui.models.users import User
from open_webui.utils.videos.connections import VIDEO_CONNECTIONS_CONFIG_KEY


async def restore(snapshot):
    settings = snapshot["config"]
    if video_model := snapshot.get("video_model"):
        connections = settings.get(VIDEO_CONNECTIONS_CONFIG_KEY)
        if connections is None:
            connections = await Config.get(VIDEO_CONNECTIONS_CONFIG_KEY)
        connection_id = "rigby-radiance-video"
        if not any(row["id"] == connection_id for row in connections or []):
            raise RuntimeError("Rigby's Open WebUI video connection is missing")
        settings[VIDEO_CONNECTIONS_CONFIG_KEY] = [
            row | {"config": row["config"] | {"model_ids": [video_model], "size": "1024x576", "seconds": 5}}
            if row["id"] == connection_id else row
            for row in connections
        ]
        settings["video_generation.default_model"] = f"{connection_id}:{video_model}"

    existing = await Config.get_many(*settings)
    updates = {key: value for key, value in settings.items() if existing.get(key) != value}
    if updates:
        await Config.upsert(updates)

    async with get_async_db() as db:
        admin = await db.scalar(select(User.id).where(User.role == "admin").order_by(User.created_at).limit(1))

    changed = len(updates)
    for saved in snapshot["models"]:
        current = await Models.get_model_by_id(saved["id"])
        if current is None:
            # Base model overrides must also be available before the first OIDC sign-in.
            result = await Models.insert_new_model(ModelForm.model_validate(saved), admin or "system")
        else:
            current_data = current.model_dump()
            desired = current_data | saved
            for section in ("meta", "params"):
                desired[section] = current_data[section] | saved[section]
            if desired == current_data:
                continue
            result = await Models.update_model_by_id(saved["id"], ModelForm.model_validate(desired))
        if result is None:
            raise RuntimeError(f"Could not restore Open WebUI model {saved['id']}")
        changed += 1

    print(f"Open WebUI settings changed: {changed}")


if __name__ == "__main__":
    asyncio.run(restore(json.load(sys.stdin)))
