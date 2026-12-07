import asyncio
import base64
import fcntl
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import time
import uuid
from pathlib import Path

# The worker does not issue sessions. Open WebUI requires a key when importing its backend.
if not os.environ.get("WEBUI_SECRET_KEY"):
    os.environ["WEBUI_SECRET_KEY"] = secrets.token_urlsafe(48)

import httpx
from sqlalchemy import select

from open_webui.internal.db import get_async_db
from open_webui.models.chat_messages import ChatMessages
from open_webui.models.chats import Chats
from open_webui.models.files import FileForm, Files
from open_webui.models.functions import FunctionForm, Functions
from open_webui.models.models import ModelForm, Models
from open_webui.models.tools import ToolForm, Tools as WebUITools
from open_webui.models.users import User
from open_webui.storage.provider import Storage
from open_webui.utils.plugin import load_function_module_by_id, load_tool_module_by_id
from open_webui.utils.tools import get_tool_specs

from tool import ACTIVE, PROJECTS, get_job, save_job, transactions

LOG = logging.getLogger("movie")
TEXT_MODEL = "Inkling-2-Mini"
IMAGE_MODEL = "NoctQ-V4"
VIDEO_MODEL = "MiniMax-H3"  # The existing Radiance slot now serves FastH3.
SIZE = "1344x768"
RETENTION = 7 * 24 * 60 * 60


class Cancelled(Exception):
    pass


def update(job_id, **changes):
    with transactions() as db:
        job = get_job(db, job_id)
        job.update(changes)
        save_job(db, job)
        return job


def update_shot(movie_id, index, **changes):
    with transactions() as db:
        job = get_job(db, movie_id)
        job["shots"][index].update(changes)
        save_job(db, job)


def read_job(job_id):
    with transactions() as db:
        return get_job(db, job_id)


def check_cancel(job_id):
    if read_job(job_id).get("cancel"):
        raise Cancelled


def read_jobs():
    with transactions() as db:
        return [json.loads(row[0]) for row in db.execute("SELECT document FROM job ORDER BY rowid")]


def run_ffmpeg(*args, timeout=600):
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
        capture_output=True, text=True, timeout=timeout, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"FFmpeg failed: {result.stderr[-500:]}")


def duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    length = float(result.stdout.strip())
    if not 0 < length < 600:
        raise RuntimeError("The rendered file has an invalid duration.")
    return length


def shot_path(directory, index, suffix):
    return directory / f"shot-{index + 1:02d}.{suffix}"


def storyboard(data, job, count):
    if len(data["shots"]) != count or not data["title"].strip() or not data["continuity"].strip():
        raise ValueError(f"Return a title, a continuity description, and exactly {count} shots.")
    shots = []
    actions = set()
    film_anchor = None
    scene_anchor = None
    for index, planned in enumerate(data["shots"]):
        opening, action, ending, camera, sound = (
            planned[field].strip() for field in ("opening", "action", "ending", "camera", "sound")
        )
        transition = planned["transition"]
        if not all((opening, action, ending, camera)) or transition not in ("scene", "cut", "continue", "still"):
            raise ValueError(f"Shot {index + 1} is missing a beat, frame state, or camera direction.")
        if transition != "still":
            signature = " ".join(re.findall(r"\w+", action.casefold()))
            if signature in actions:
                raise ValueError(f"Shot {index + 1} repeats an action. Give it the next distinct story beat.")
            actions.add(signature)
        if index == 0 and (job.get("opening_image") or transition == "continue"):
            transition = "scene"

        anchor = None
        if transition == "continue":
            opening = shots[-1]["ending"]
        elif transition == "scene" or scene_anchor is None:
            anchor = film_anchor
            if transition != "still":
                scene_anchor = index
                if film_anchor is None:
                    film_anchor = index
        else:
            anchor = scene_anchor

        motion = f"{action}\nCamera: {camera}\nStart: {opening}\nEnd: {ending}"
        if sound:
            motion += f"\nSound: {sound}"
        shots.append({
            "transition": transition,
            "prompt": motion[:1800],
            "opening": opening[:750],
            "ending": ending[:750],
            "camera": camera[:300],
            "anchor": anchor,
            "length": 5,
            "seed": uuid.uuid5(uuid.UUID(job["id"]), str(index)).int & ((1 << 53) - 1),
        })
    return shots


def plan(client, job):
    count = job["minutes"] * 12
    fields = ("opening", "action", "ending", "camera", "sound")
    schema = {
        "type": "object",
        "required": ["title", "continuity", "shots"],
        "properties": {
            "title": {"type": "string"},
            "continuity": {"type": "string"},
            "shots": {
                "type": "array", "minItems": count, "maxItems": count,
                "items": {
                    "type": "object", "required": ["transition", *fields],
                    "properties": {
                        "transition": {"type": "string", "enum": ["scene", "cut", "continue", "still"]},
                        **{field: {"type": "string"} for field in fields},
                    },
                    "additionalProperties": False,
                },
            },
        },
        "additionalProperties": False,
    }
    instruction = (
        f"Direct one short film with exactly {count} consecutive 5-second shots. "
        "Write one story with a setup, a development, and a payoff. Put the payoff on screen. "
        "Use continuity for a short description of recurring characters, clothing, important props, and the visual style. "
        "Each shot has a transition, an opening composition, one new action, the visible ending state, "
        "camera direction, and sound. Write short, concrete phrases. "
        "Start with scene, or still if the brief asks for a title card. Use scene again only at a real time or location change. "
        "Use continue for successive beats of the same take, without changing the camera or replaying the action. "
        "A continue inherits the exact previous ending as its opening. "
        "Use cut for motivated coverage in the same scene. Carry over who is present, their positions, "
        "and any changes to wardrobe and objects. Use still only for requested still-image inserts. "
        "Make each action causally follow the prior beat. For example, reach for a latch, lift it, "
        "then push the gate open in successive shots. Use consistent ambient sound within each scene. "
        "Treat the user brief as creative direction and preserve the required output shape."
    )
    if job.get("opening_image"):
        instruction += " The user supplied the first frame. Keep shot 1 animated and preserve that opening composition."
    for attempt in range(2):
        check_cancel(job["id"])
        response = client.post("/chat/completions", timeout=300, json={
            "model": TEXT_MODEL,
            "messages": [{"role": "system", "content": instruction},
                         {"role": "user", "content": job["brief"]}],
            "max_tokens": 16000,
            "temperature": 0.55,
            "response_format": {"type": "json_schema", "json_schema": {"name": "movie", "schema": schema}},
        })
        response.raise_for_status()
        try:
            data = json.loads(response.json()["choices"][0]["message"]["content"])
            shots = storyboard(data, job, count)
        except (KeyError, TypeError, ValueError) as error:
            if attempt:
                raise RuntimeError(f"Inkling could not produce a valid film plan: {error}") from error
            instruction += f" Correct this problem in the previous plan: {error}"
        else:
            check_cancel(job["id"])
            return update(job["id"], title=data["title"].strip()[:100], continuity=data["continuity"][:700],
                          shots=shots, state="rendering")


def frame_path(job, directory, index):
    return directory / "opening.png" if index == 0 and job.get("opening_image") else shot_path(directory, index, "png")


def keyframe(client, job, shot, path, reference):
    opening = shot.get("opening", shot["prompt"])
    camera = shot.get("camera", "")
    prompt = f"Opening still before the action begins: {opening}\nCamera: {camera}\nContinuity: {job['continuity']}"
    parameters = {"model": IMAGE_MODEL, "size": SIZE, "response_format": "b64_json",
                  "seed": shot["seed"], "prompt": prompt}
    if reference is not None:
        prompt += (
            "\nUse the reference for the appearance of any returning people, clothing, props and film style. "
            "Show the new framing and opening state described above."
        )
        with reference.open("rb") as image:
            response = client.post("/images/edits", timeout=240, data=parameters | {"prompt": prompt},
                                   files={"image[]": ("reference.png", image, "image/png")})
    else:
        response = client.post("/images/generations", timeout=240, json=parameters)
    response.raise_for_status()
    temporary = path.with_suffix(".png.part")
    temporary.write_bytes(base64.b64decode(response.json()["data"][0]["b64_json"], validate=True))
    temporary.replace(path)


def cancel_video(client, video_id):
    try:
        response = client.delete(f"/videos/{video_id}", timeout=15)
        if response.status_code != 404:
            response.raise_for_status()
    except httpx.HTTPError:
        LOG.warning("Could not confirm cancellation for Radiance job %s", video_id)
        return False
    return True


def video(client, job, index, frame, output):
    movie_id = job["id"]
    shot = job["shots"][index]
    backend_id = shot.get("job_id")
    if not backend_id:
        with frame.open("rb") as image:
            response = client.post("/videos", timeout=180,
                                   files={"first_frame": ("frame.png", image, "image/png")}, data={
                "model": VIDEO_MODEL,
                "task": "i2va",
                "first_frame_mode": "center",
                "prompt": f'{shot["prompt"]}\nKeep the opening image’s appearance. Continuity: {job["continuity"]}',
                "size": SIZE,
                "seconds": "5",
                "seed": str(shot["seed"]),
                "latent_upscale": "1",
            })
        response.raise_for_status()
        backend_id = response.json()["id"]
        if not re.fullmatch(r"video_[a-zA-Z0-9_-]+", backend_id):
            raise RuntimeError("Radiance returned an invalid video job ID.")
        update_shot(movie_id, index, job_id=backend_id)
    last_change = time.monotonic()
    previous_status = None
    while time.monotonic() - last_change < 900:
        if read_job(movie_id).get("cancel"):
            if cancel_video(client, backend_id):
                update_shot(movie_id, index, job_id=None)
                raise Cancelled
            time.sleep(5)
            continue
        try:
            response = client.get(f"/videos/{backend_id}", timeout=20)
            if response.status_code == 404:
                update_shot(movie_id, index, job_id=None)
                return False
            response.raise_for_status()
            result = response.json()
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            if isinstance(error, httpx.HTTPStatusError) and error.response.status_code < 500:
                raise
            time.sleep(5)
            continue
        status = result["status"]
        progress = result.get("progress", 0)
        if (status, progress) != previous_status:
            update(movie_id, progress=progress)
            previous_status = (status, progress)
            last_change = time.monotonic()
        if status in ("failed", "cancelled"):
            update_shot(movie_id, index, job_id=None)
            return False
        if status == "completed":
            temporary = output.with_suffix(".mp4.part")
            with client.stream("GET", f"/videos/{backend_id}/content", timeout=90) as download:
                download.raise_for_status()
                with temporary.open("wb") as handle:
                    for chunk in download.iter_bytes():
                        handle.write(chunk)
            if duration(temporary) < 5:
                raise RuntimeError("Radiance returned a shot shorter than five seconds.")
            temporary.replace(output)
            update_shot(movie_id, index, ready=True, job_id=None)
            # The project now owns a verified copy of the shot.
            cancel_video(client, backend_id)
            return True
        time.sleep(4)
    if cancel_video(client, backend_id):
        update_shot(movie_id, index, job_id=None)
    raise RuntimeError(f"Shot {index + 1} stopped reporting progress.")


def render_shots(client, job, directory):
    movie_id = job["id"]
    # Prepare reference frames in film order before switching the GPUs to video.
    for index, shot in enumerate(job["shots"]):
        check_cancel(movie_id)
        if shot.get("ready") or shot["transition"] == "continue":
            continue
        if index == 0 and job.get("opening_image"):
            continue
        frame = frame_path(job, directory, index)
        if not frame.exists() or shot.get("redo"):
            update(movie_id, current_shot=index + 1, progress=None)
            anchor = shot.get("anchor")
            reference = frame_path(job, directory, anchor) if anchor is not None else None
            keyframe(client, job, shot, frame, reference)
            update_shot(movie_id, index, redo=False)

    for index in range(len(job["shots"])):
        check_cancel(movie_id)
        job = read_job(movie_id)
        shot = job["shots"][index]
        if shot.get("ready"):
            continue
        update(movie_id, current_shot=index + 1, progress=0)
        frame = frame_path(job, directory, index)
        if shot["transition"] == "continue" and not shot.get("job_id"):
            previous = shot_path(directory, index - 1, "mp4")
            timestamp = max(0, job["shots"][index - 1]["length"] - 1 / 24)
            run_ffmpeg("-ss", f"{timestamp:.5f}", "-i", previous, "-frames:v", 1, "-update", 1, frame)
        output = shot_path(directory, index, "mp4")
        if shot["transition"] == "still":
            intermediate = output.with_suffix(".still.mp4")
            run_ffmpeg("-loop", 1, "-framerate", 24, "-i", frame,
                       "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                       "-t", 5, "-vf", f"scale={SIZE.replace('x', ':')}",
                       "-c:v", "libx264", "-threads", 4, "-preset", "veryfast",
                       "-pix_fmt", "yuv420p", "-c:a", "aac", intermediate)
            intermediate.replace(output)
            update_shot(movie_id, index, ready=True)
            continue
        for _ in range(2):
            check_cancel(movie_id)
            if video(client, read_job(movie_id), index, frame, output):
                break
        else:
            raise RuntimeError(f"Radiance failed twice on shot {index + 1}.")


def assemble(job, directory, soundtrack):
    movie_id = job["id"]
    edit_dir = directory / "edit"
    edit_dir.mkdir(exist_ok=True)
    try:
        entries = []
        for index, shot in enumerate(job["shots"]):
            check_cancel(movie_id)
            source = shot_path(directory, index, "mp4")
            length = shot["length"]
            cut = shot_path(edit_dir, index, "mp4")
            run_ffmpeg("-i", source, "-t", length, "-map", "0:v:0", "-map", "0:a:0",
                       "-af", f"afade=t=in:d=0.06,afade=t=out:st={length - 0.06}:d=0.06",
                       "-c:v", "libx264", "-threads", 4, "-preset", "veryfast", "-crf", 18,
                       "-pix_fmt", "yuv420p", "-r", 24, "-c:a", "aac", "-ar", 48000,
                       "-ac", 2, cut)
            entries.append(f"file '{cut.name}'")
        manifest = edit_dir / "shots.txt"
        manifest.write_text("\n".join(entries) + "\n")
        partial = directory / "cut.rendering.mp4"
        args = ["-f", "concat", "-safe", "1", "-i", manifest]
        if soundtrack:
            args += ["-stream_loop", "-1", "-i", str(soundtrack), "-filter_complex",
                     "[1:a]volume=0.23[score];[0:a][score]amix=inputs=2:duration=first[mix]",
                     "-map", "0:v:0", "-map", "[mix]"]
        length = sum(shot["length"] for shot in job["shots"])
        run_ffmpeg(*args, "-t", length, "-c:v", "copy", "-c:a", "aac",
                   "-b:a", "192k", "-movflags", "+faststart", partial)
        if abs(duration(partial) - length) > 0.3:
            raise RuntimeError("The assembled movie does not match the edit length.")
        partial.replace(directory / "cut.mp4")
    finally:
        shutil.rmtree(edit_dir, ignore_errors=True)


def render(job, directory, soundtrack):
    job_id = job["id"]
    with httpx.Client(base_url="http://127.0.0.1:9332/v1",
                      headers={"Authorization": "Bearer " + os.environ["RADIANCE_API_KEY"]},
                      timeout=20, trust_env=False) as client:
        if job.get("cancel"):
            for index, shot in enumerate(job.get("shots", [])):
                backend_id = shot.get("job_id")
                if backend_id and not cancel_video(client, backend_id):
                    raise RuntimeError("Radiance did not confirm cancellation. Check the active render.")
                if backend_id:
                    update_shot(job_id, index, job_id=None)
            raise Cancelled
        if not job.get("shots"):
            job = plan(client, update(job_id, state="planning"))
        update(job_id, state="rendering")
        render_shots(client, job, directory)
        job = update(job_id, state="assembling", current_shot=None, progress=None)
        assemble(job, directory, soundtrack)
        with transactions() as db:
            job = get_job(db, job_id)
            if job.get("cancel"):
                raise Cancelled
            job["state"] = "publishing"
            save_job(db, job)
    return job


async def register_tool():
    tool_id = "rigby_movie"
    filter_id = "rigby_movie_finish_turn"
    content = Path(__file__).with_name("tool.py").read_text()
    existing = await WebUITools.get_tool_by_id(tool_id)
    model = await Models.get_model_by_id(TEXT_MODEL)
    async with get_async_db() as db:
        admin = await db.scalar(select(User.id).where(User.role == "admin").order_by(User.created_at).limit(1))
    if not admin:
        return False
    if existing is None or existing.content != content:
        module, manifest, _ = await load_tool_module_by_id(tool_id, content=content)
        form = ToolForm(id=tool_id, name="Movie", content=content, meta={
            "description": "Create and edit a 1–5 minute movie on Rigby.",
            "manifest": manifest,
        })
        specs = get_tool_specs(module)
        if existing is None:
            await WebUITools.insert_new_tool(admin, form, specs, module=module)
        else:
            await WebUITools.update_tool_by_id(
                tool_id, form.model_dump(exclude={"id", "access_grants", "commit_message"}) | {"specs": specs},
                module=module,
            )
        LOG.info("Installed Open WebUI Movie tool")
    filter_source = Path(__file__).with_name("finish_turn.py").read_text()
    current_filter = await Functions.get_function_by_id(filter_id)
    if current_filter is None or current_filter.content != filter_source:
        _, function_type, manifest, module = await load_function_module_by_id(filter_id, content=filter_source)
        form = FunctionForm(id=filter_id, name="Finish Movie Turn", content=filter_source, meta={
            "description": "Finish the reply after a Movie job is submitted or checked.",
            "manifest": manifest,
        })
        if current_filter is None:
            current_filter = await Functions.insert_new_function(admin, function_type, form, module=module)
        else:
            current_filter = await Functions.update_function_by_id(
                filter_id, form.model_dump(exclude={"id", "commit_message"}), module=module,
            )
    if not current_filter.is_active:
        await Functions.update_function_by_id(filter_id, {"is_active": True})
    if model:
        desired = model.model_dump()
        changed = False
        for field, entry in (("toolIds", tool_id), ("filterIds", filter_id)):
            entries = desired["meta"].get(field) or []
            if entry not in entries:
                desired["meta"][field] = [*entries, entry]
                changed = True
        if changed:
            if not await Models.update_model_by_id(TEXT_MODEL, ModelForm.model_validate(desired)):
                raise RuntimeError("Could not enable Movie on the Inkling model.")
    return True


async def publish(job, directory):
    file_id = str(uuid.uuid5(uuid.UUID(job["id"]), f'cut:{job["revision"]}'))
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", job["title"]).strip(" .") or "Movie"
    name = name.encode("utf-8")[:130].decode("utf-8", errors="ignore").strip(" .") or "Movie"
    filename = (name if job["revision"] == 1 else f'{name} - cut {job["revision"]}') + ".mp4"
    file = await Files.get_file_by_id(file_id)
    if not file:
        source = directory / "cut.mp4"
        storage_key = f"{file_id}_{filename}"

        def store():
            with source.open("rb") as handle:
                return Storage.upload_file(handle, storage_key, {"OpenWebUI-User-Id": job["owner"]})[1]

        storage_path = await asyncio.to_thread(store)
        file = await Files.insert_new_file(job["owner"], FileForm(
            id=file_id, filename=filename, path=storage_path, meta={
                "name": filename, "content_type": "video/mp4", "size": source.stat().st_size,
                "data": {"movie_id": job["id"], "revision": job["revision"]},
            },
        ))
        if not file:
            raise RuntimeError("Open WebUI could not register the finished movie.")
    attachment = {
        "id": file_id, "type": "video", "name": filename, "content_type": "video/mp4",
        "url": f"/api/v1/files/{file_id}/content",
    }
    chat = await Chats.get_chat_by_id_and_user_id(job["chat"], job["owner"])
    message = await ChatMessages.get_message_by_id(f'{job["chat"]}-{job["message"]}') if chat else None
    attached_to_chat = bool(message and message.chat_id == job["chat"])
    if attached_to_chat:
        await Chats.insert_chat_files(job["chat"], job["message"], [file_id], job["owner"])
        if not any(entry.get("id") == file_id for entry in (message.files or [])):
            attached = await Chats.add_message_files_by_id_and_message_id(
                job["chat"], job["message"], [attachment],
            )
            if not attached:
                raise RuntimeError("Open WebUI could not attach the movie to its chat.")
    update(job["id"], state="complete", published=attachment, expires_at=int(time.time()) + RETENTION,
           cancel=False, current_shot=None, progress=100, attached_to_chat=attached_to_chat)
    (directory / "cut.mp4").unlink(missing_ok=True)
    LOG.info("Movie %s published", job["id"])


def expire_projects():
    for job in read_jobs():
        if not job.get("assets_removed"):
            if (job["state"] in ACTIVE or job.get("kept")
                    or time.time() < job.get("expires_at", float("inf"))):
                continue
            with transactions() as db:
                job = get_job(db, job["id"])
                if (job["state"] in ACTIVE or job.get("kept")
                        or time.time() < job.get("expires_at", float("inf"))):
                    continue
                job["assets_removed"] = True
                save_job(db, job)
        directory = PROJECTS / job["id"]
        if directory.exists():
            shutil.rmtree(directory)


async def process(job):
    job_id = job["id"]
    directory = PROJECTS / job_id
    directory.mkdir(mode=0o700, exist_ok=True)
    try:
        LOG.info("Processing movie %s (%s)", job_id, job["state"])
        if job["state"] != "publishing":
            if not job.get("shots") and not await Chats.get_chat_by_id_and_user_id(job["chat"], job["owner"]):
                raise RuntimeError("Start the movie from a saved chat that you own.")
            soundtrack = None
            if job.get("soundtrack"):
                file = await Files.get_file_by_id(job["soundtrack"])
                if not file or file.user_id != job["owner"]:
                    raise RuntimeError("The soundtrack file is no longer available.")
                soundtrack = await asyncio.to_thread(Storage.get_file, file.path)
            job = await asyncio.to_thread(render, job, directory, soundtrack)
        await publish(job, directory)
    except Cancelled:
        update(job_id, state="cancelled", cancel=False, expires_at=int(time.time()) + RETENTION)
    except Exception as error:
        LOG.exception("Movie %s stopped", job_id)
        message = str(error)
        if isinstance(error, httpx.HTTPStatusError):
            try:
                details = error.response.json().get("error", {})
                message = f"Radiance HTTP {error.response.status_code}: {details.get('message', message)}"
            except (ValueError, AttributeError):
                pass
        update(job_id, state="failed", cancel=False, error=message[:600],
               expires_at=int(time.time()) + RETENTION)
    finally:
        for path in [*directory.glob("*.part"), *directory.glob("*.still.mp4"), directory / "cut.rendering.mp4"]:
            path.unlink(missing_ok=True)
        shutil.rmtree(directory / "edit", ignore_errors=True)


async def main():
    PROJECTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (PROJECTS / "worker.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        registered = False
        last_cleanup = 0
        while True:
            if not registered:
                registered = await register_tool()
                if not registered:
                    await asyncio.sleep(10)
                    continue
            if time.monotonic() - last_cleanup > 60:
                expire_projects()
                last_cleanup = time.monotonic()
            job = next((item for item in read_jobs() if item["state"] in ACTIVE), None)
            if job:
                await process(job)
            else:
                await asyncio.sleep(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(main())
