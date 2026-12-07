"""
title: Movie
description: Create and edit a 1–5 minute movie on Rigby.
"""
import asyncio
import io
import json
import logging
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from pydantic import Field

from open_webui.env import DATA_DIR

PROJECTS = Path(DATA_DIR) / "movie-projects"
ACTIVE = {"queued", "planning", "rendering", "assembling", "publishing"}
WATCHERS = {}
LOG = logging.getLogger("rigby.movie")


@contextmanager
def transactions():
    PROJECTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(PROJECTS / "jobs.sqlite", timeout=15)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS job (id TEXT PRIMARY KEY, document TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def get_job(db, movie_id, owner=None):
    row = db.execute("SELECT document FROM job WHERE id = ?", (movie_id,)).fetchone()
    job = json.loads(row[0]) if row else None
    if job is None or (owner is not None and job["owner"] != owner):
        raise ValueError("Movie not found.")
    return job


def save_job(db, job):
    db.execute(
        "INSERT INTO job VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET document = excluded.document",
        (job["id"], json.dumps(job, ensure_ascii=False)),
    )


def summary(job):
    shots = job.get("shots", [])
    return {
        "movie_id": job["id"],
        "status": job["state"],
        "title": job.get("title"),
        "duration_minutes": job["minutes"],
        "uses_uploaded_opening": job.get("opening_image", False),
        "shots_finished": sum(bool(shot.get("ready")) for shot in shots),
        "shots_total": len(shots),
        "current_shot": job.get("current_shot"),
        "shot_progress": job.get("progress"),
        "file": job.get("published"),
        "attached_to_chat": job.get("attached_to_chat"),
        "kept": job.get("kept", False),
        "editable_until": job.get("expires_at"),
        "editable_assets_removed": job.get("assets_removed", False),
        "error": job.get("error"),
    }


def reply_for_job(job, request):
    result = summary(job)
    if job["state"] in ACTIVE:
        if request is not None:
            request.state.rigby_movie_reply_only = True
        result["reply_guidance"] = (
            "Tell the user the current status and movie ID, then end this turn. "
            "The background worker will attach the finished video automatically. "
            "Check movie_status only when the user asks for an update in a later turn."
        )
    return result


async def show_movie(job):
    from open_webui.models.chat_messages import ChatMessages
    from open_webui.socket.main import get_event_emitter

    message = await ChatMessages.get_message_by_id(f'{job["chat"]}-{job["message"]}')
    files = message.files if message else None
    if not files or not any(file.get("id") == job["published"]["id"] for file in files):
        return
    # The worker already committed the attachment. Send the same file event as the native video tool.
    emit = await get_event_emitter({
        "user_id": job["owner"], "chat_id": job["chat"], "message_id": job["message"],
    }, update_db=False)
    await emit({"type": "chat:message:files", "data": {"files": files}})


def watch(job):
    if job["state"] not in ACTIVE:
        return
    key = (job["id"], job["revision"])
    if key in WATCHERS:
        return

    def reload_job():
        with transactions() as db:
            return get_job(db, job["id"], job["owner"])

    async def wait_for_cut():
        try:
            while True:
                await asyncio.sleep(4)
                latest = await asyncio.to_thread(reload_job)
                if latest["revision"] != job["revision"]:
                    return
                if latest["state"] not in ACTIVE:
                    if latest["state"] == "complete" and latest.get("attached_to_chat"):
                        await show_movie(latest)
                    return
        except Exception:
            LOG.exception("Could not send the finished movie to the live chat")
        finally:
            WATCHERS.pop(key, None)

    WATCHERS[key] = asyncio.create_task(wait_for_cut(), name=f"movie-notify:{job['id']}")


async def opening_frame(selection, attachments, owner, chat_id, message_id):
    from PIL import Image, ImageOps

    from open_webui.models.chat_messages import ChatMessages
    from open_webui.models.files import Files
    from open_webui.storage.provider import Storage

    if selection == "attached":
        message = await ChatMessages.get_message_by_id(f"{chat_id}-{message_id}")
        parent = None
        if message and message.parent_id:
            parent = await ChatMessages.get_message_by_id(f"{chat_id}-{message.parent_id}")
        entries = (parent.files if parent else None) or attachments or []
        candidates = [entry.get("id") or entry.get("url", "") for entry in entries if isinstance(entry, dict)]
    else:
        candidates = [selection]

    files = {}
    for candidate in candidates:
        try:
            value = candidate.removeprefix("/api/v1/files/").removesuffix("/content")
            file_id = str(uuid.UUID(value))
        except (AttributeError, ValueError):
            continue
        file = await Files.get_file_by_id_and_user_id(file_id, owner)
        if file and file.path and (file.meta or {}).get("content_type") in {
            "image/png", "image/jpeg", "image/webp",
        }:
            files[file_id] = file
    if len(files) > 1:
        raise ValueError("Choose one opening image by file ID: " + ", ".join(
            f"{file.filename} ({file.id})" for file in files.values()
        ))
    if not files:
        raise ValueError("Attach a PNG, JPEG, or WebP image from your Open WebUI account.")

    def read_frame(file):
        source = Path(Storage.get_file(file.path))
        if source.stat().st_size > 20 * 1024 * 1024:
            raise ValueError("Choose an opening image under 20 MiB.")
        with Image.open(source, formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError("Choose an opening image under 40 megapixels.")
            frame = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (1344, 768))
            data = io.BytesIO()
            frame.save(data, format="PNG")
            return data.getvalue()

    try:
        return await asyncio.to_thread(read_frame, next(iter(files.values())))
    except (OSError, Image.DecompressionBombError):
        raise ValueError("Could not read the opening image.") from None


class Tools:
    async def create_movie(
        self,
        brief: str,
        duration_minutes: Annotated[int, Field(ge=1, le=5)],
        opening_image: str | None = None,
        __user__: dict = None,
        __chat_id__: str = None,
        __message_id__: str = None,
        __files__: list[dict] | None = None,
        __request__=None,
    ) -> dict:
        """Queue a complete movie, report its ID, and end the turn. The finished video appears automatically.

        :param brief: The story, look, and sound of the movie.
        :param duration_minutes: Whole minutes, from 1 to 5.
        :param opening_image: When asked to start from an uploaded image, pass "attached" for the current image or its Open WebUI file ID. Omit to generate the opening frame.
        """
        if not __user__ or not __chat_id__ or not __message_id__:
            return {"error": "Start the movie in a saved Open WebUI chat."}
        if type(duration_minutes) is not int or not 1 <= duration_minutes <= 5:
            return {"error": "Choose a duration from 1 to 5 whole minutes."}
        brief = brief.strip()
        if not 1 <= len(brief) <= 8000:
            return {"error": "Give the movie a brief of 1–8000 characters."}
        movie_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'{__user__["id"]}:{__chat_id__}:{__message_id__}:movie'))
        frame = None
        if opening_image:
            try:
                frame = await opening_frame(opening_image, __files__, __user__["id"], __chat_id__, __message_id__)
            except ValueError as error:
                return {"error": str(error)}
        with transactions() as db:
            try:
                job = get_job(db, movie_id, __user__["id"])
            except ValueError:
                job = {
                    "id": movie_id, "owner": __user__["id"], "chat": __chat_id__,
                    "message": __message_id__, "brief": brief, "minutes": duration_minutes,
                    "state": "queued", "created": time.time(), "revision": 1,
                }
                if frame is not None:
                    directory = PROJECTS / movie_id
                    directory.mkdir(mode=0o700, exist_ok=True)
                    temporary = directory / "opening.png.part"
                    temporary.write_bytes(frame)
                    temporary.replace(directory / "opening.png")
                    job["opening_image"] = True
                save_job(db, job)
        watch(job)
        return reply_for_job(job, __request__)

    async def movie_status(self, movie_id: str, __user__: dict = None, __chat_id__: str = None,
                           __request__=None) -> dict:
        """Check a movie once when the user asks for progress. Never poll after submitting a movie."""
        if not __user__:
            return {"error": "Open WebUI sign-in is required."}
        try:
            with transactions() as db:
                job = get_job(db, movie_id, __user__["id"])
            watch(job)
            if __chat_id__ == job["chat"] and job.get("published") and job.get("attached_to_chat"):
                await show_movie(job)
            return reply_for_job(job, __request__)
        except ValueError as error:
            return {"error": str(error)}

    async def cancel_movie(self, movie_id: str, __user__: dict = None) -> dict:
        """Cancel a movie and its current Radiance render when possible. Keep finished shots for retry."""
        if not __user__:
            return {"error": "Open WebUI sign-in is required."}
        try:
            with transactions() as db:
                job = get_job(db, movie_id, __user__["id"])
                if job["state"] == "publishing":
                    return {"error": "The cut is already being attached to the chat."}
                if job["state"] in ACTIVE:
                    job["cancel"] = True
                    save_job(db, job)
                return summary(job) | {"cancellation_requested": bool(job.get("cancel"))}
        except ValueError as error:
            return {"error": str(error)}

    async def keep_movie_project(self, movie_id: str, keep: bool = True, __user__: dict = None) -> dict:
        """Keep an editable movie project past seven days, or restore automatic cleanup."""
        if not __user__:
            return {"error": "Open WebUI sign-in is required."}
        try:
            with transactions() as db:
                job = get_job(db, movie_id, __user__["id"])
                if job.get("assets_removed"):
                    return {"error": "The editable assets have already expired."}
                job["kept"] = keep
                if not keep and job["state"] not in ACTIVE:
                    job["expires_at"] = int(time.time()) + 604800
                save_job(db, job)
                return summary(job)
        except ValueError as error:
            return {"error": str(error)}

    async def edit_movie(
        self,
        movie_id: str,
        shot_number: int | None = None,
        replacement_prompt: str | None = None,
        trim_seconds: float | None = None,
        soundtrack_file_id: str | None = None,
        __user__: dict = None,
        __chat_id__: str = None,
        __message_id__: str = None,
        __request__=None,
    ) -> dict:
        """Retry a stopped movie or edit a shot and rebuild the cut. Supply an uploaded audio file ID to add a soundtrack.

        :param movie_id: Movie ID returned by create_movie.
        :param shot_number: One-based shot number to regenerate or trim.
        :param replacement_prompt: New description of the shot, if changing it.
        :param trim_seconds: Keep this many seconds of the shot, between 1 and 5.
        :param soundtrack_file_id: Optional Open WebUI file ID for a music bed. Use original to remove it.
        """
        if not __user__ or not __chat_id__ or not __message_id__:
            return {"error": "Edit the movie from a saved Open WebUI chat."}
        if replacement_prompt is not None and not 1 <= len(replacement_prompt.strip()) <= 1500:
            return {"error": "Give the replacement shot a prompt of 1–1500 characters."}
        if trim_seconds is not None and not 1 <= trim_seconds <= 5:
            return {"error": "Trim a shot to between 1 and 5 seconds."}
        if (replacement_prompt is not None or trim_seconds is not None) and shot_number is None:
            return {"error": "Specify the shot number to edit."}
        if soundtrack_file_id and soundtrack_file_id != "original":
            from open_webui.models.files import Files

            file = await Files.get_file_by_id(soundtrack_file_id)
            mime = ((file.meta or {}).get("content_type") or "") if file else ""
            if not file or file.user_id != __user__["id"] or not mime.startswith("audio/"):
                return {"error": "Use an audio file uploaded to your own Open WebUI account."}
        try:
            with transactions() as db:
                job = get_job(db, movie_id, __user__["id"])
                if job["state"] in ACTIVE or job.get("assets_removed"):
                    return {"error": "The project is rendering or its editable assets have expired."}
                shots = job.get("shots", [])
                if shot_number is not None:
                    if not 1 <= shot_number <= len(shots):
                        return {"error": f"Choose a shot from 1 to {len(shots)}."}
                    index = shot_number - 1
                    shot = shots[index]
                    dirty_clips = {index}
                    dirty_frames = set()
                    if trim_seconds is not None:
                        shot["length"] = trim_seconds
                    if replacement_prompt is not None:
                        shot["prompt"] = replacement_prompt.strip()
                        shot["opening"] = replacement_prompt.strip()
                        shot.pop("camera", None)
                    if replacement_prompt is not None or trim_seconds is None:
                        shot["ready"] = False
                        shot["redo"] = True
                        shot.pop("job_id", None)
                        if shot["transition"] != "continue" and (index != 0 or not job.get("opening_image")):
                            dirty_frames.add(index)
                    for position, dependent in enumerate(shots[shot_number:], start=shot_number):
                        follows_clip = dependent["transition"] == "continue" and position - 1 in dirty_clips
                        follows_frame = dependent.get("anchor") in dirty_frames
                        if follows_clip or follows_frame:
                            dependent.update(ready=False, redo=True)
                            dependent.pop("job_id", None)
                            dirty_clips.add(position)
                            if follows_frame:
                                dirty_frames.add(position)
                elif not soundtrack_file_id and job["state"] == "complete":
                    return {"error": "Specify a shot or a soundtrack for the edit."}
                if soundtrack_file_id:
                    job["soundtrack"] = None if soundtrack_file_id == "original" else soundtrack_file_id
                job.update(state="queued", cancel=False, error=None, chat=__chat_id__,
                           message=__message_id__, attached_to_chat=False, revision=job["revision"] + 1)
                save_job(db, job)
            watch(job)
            return reply_for_job(job, __request__)
        except ValueError as error:
            return {"error": str(error)}
