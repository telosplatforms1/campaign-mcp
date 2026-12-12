"""Images and videos made by Telos, saved beside the user's own files for the creative board."""

import asyncio
import time
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import httpx
from pydantic import Field

from . import boards, telos
from .drafts import DraftError

POLL_SECONDS = 5


class MediaError(DraftError):
    """Telos could not make or return the media."""


class MediaUnavailable(MediaError):
    """Telos did not answer. Asking again is safe."""


def _client() -> httpx.AsyncClient:
    origin, headers = telos.account(MediaError, (
        "images and video. The key needs the inference:write permission. Without Telos, make images with your own "
        "image tool, and ask the user for video clips"))
    return httpx.AsyncClient(base_url=origin, headers=headers, timeout=60, follow_redirects=False)


def _check(response: httpx.Response) -> None:
    if response.is_success:
        return
    if response.status_code == 429 or response.status_code >= 500 and response.headers.get("X-Error-Code") is None:
        raise MediaUnavailable("Telos is busy. Try again shortly.")
    if response.status_code == 401:
        raise MediaError("Telos rejected the account key.")
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    raise MediaError(f"Telos refused the request: {detail if isinstance(detail, str) else f'HTTP {response.status_code}'}")


async def _ask(client: httpx.AsyncClient, method: str, path: str, **options) -> dict[str, Any]:
    try:
        response = await client.request(method, path, **options)
        _check(response)
        return response.json()
    except httpx.RequestError:
        raise MediaUnavailable("Could not reach Telos.") from None
    except ValueError as error:
        if isinstance(error, DraftError):
            raise
        raise MediaError("Telos returned an unreadable answer.") from None


async def list_media_models(media_type: Literal["image", "video"], model: str | None = None) -> dict[str, Any]:
    """List the Telos models that can make images or videos, with prices, or read one model's options.

    Make images with your own image tool when you have one. Use Telos for images only when you have
    none, and for every generated video. Call this first without a model and take the default unless
    the placement needs another shape, length or feature. Call it again with the model to get the
    JSON schema for its parameters, the input pointers that accept images or videos, and its prices.
    """
    async with _client() as client:
        if model is None:
            found = await _ask(client, "GET", "/v1/jobs/models")
            return {"models": [item for item in found["data"] if item["media_type"] == media_type]}
        operations, catalog = await asyncio.gather(
            _ask(client, "GET", "/v1/jobs/operations", params={"model": model}),
            _ask(client, "GET", f"/v1/catalog/{model}"))
        return {**operations, "pricing": [endpoint["pricing"] for endpoint in catalog["data"]["endpoints"]]}


async def create_media(
    model: str, operation: str, parameters: dict[str, Any], inputs: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Make one image or video with the user's Telos account. Each call spends their Telos balance.

    Make images with your own image tool when you have one. Use this for images only when you have
    none, and for every generated video. Before the first call for a set of graphics, tell the user
    what you will make and the estimated total from list_media_models, and wait for their yes. Ask
    again only when a later round would cost more than they agreed to.

    Follow the schema from list_media_models for parameters, with the shape and length from
    list_placements. Ask for PNG or JPEG images. inputs starts from saved media: map an input pointer,
    such as /image or /reference_images/0, to a media ID from import-ad-image or the board. Use the
    brand's own product pictures, and leave readable text and logos for the placement's copy.
    Crop a video's starting image to the video's exact shape first, because models fill any
    difference with black bars. If you cannot crop it, start the video from the prompt alone.

    Several jobs can run at once. Then call wait_for_media with the job IDs.
    """
    async with _client() as client:
        handles = {}
        for pointer, media_id in (inputs or {}).items():
            content_type, data = await asyncio.to_thread(boards.read_media, media_id)
            if isinstance(data, Path):
                data = await asyncio.to_thread(data.read_bytes)
            uploaded = await _ask(client, "POST", "/v1/uploads", files={"file": (f"input.{content_type.split('/')[1]}", data, content_type)})
            handles[pointer] = uploaded["handle"]
        # Telos runs a key once, so repeating an unanswered request cannot charge twice.
        once = {"Idempotency-Key": str(uuid4())}
        for attempt in range(3):
            try:
                job = await _ask(client, "POST", "/v1/jobs", headers=once, json={
                    "model": model, "operation": operation, "parameters": parameters, "inputs": handles})
                return {"job_id": job["id"], "status": job["status"]}
            except MediaUnavailable:
                await asyncio.sleep(attempt)
    raise MediaUnavailable("Telos did not confirm the job, so it may have started. Ask the user before trying again.")


async def _collect(client: httpx.AsyncClient, job_id: UUID) -> dict[str, Any]:
    """Return a job's state, saving its files once it has finished."""
    job = await _ask(client, "GET", f"/v1/jobs/{job_id}")
    result = {"job_id": str(job_id), "status": job["status"]}
    if job["status"] in {"queued", "running"}:
        return result
    if job.get("usage"):
        result["charged_usd"] = job["usage"]["charged_usd"]
    if job["status"] != "succeeded":
        return {**result, "error": (job.get("error") or {}).get("code", "unknown")}
    result["media"] = []
    for artifact in job["artifacts"]:
        try:
            with boards.incoming_media() as (file, incoming):
                async with client.stream("GET", artifact["content_url"]) as response:
                    if not response.is_success:
                        await response.aread()
                    _check(response)
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > boards.MAX_VIDEO_BYTES:
                            raise MediaError("The finished file is larger than 200 MiB.")
                        file.write(chunk)
                file.flush()
                result["media"].append(await asyncio.to_thread(boards.keep_media, incoming))
        except httpx.RequestError:
            raise MediaUnavailable("Could not reach Telos.") from None
    return result


async def wait_for_media(job_ids: list[UUID] = Field(min_length=1, max_length=8)) -> dict[str, Any]:
    """Wait for images and videos from create_media and save the finished ones.

    Each finished job returns media IDs for save_creative_board; images also work in prepare_ad.
    One call waits under a minute and videos can take several: while finished is false, call again
    with the same job IDs without writing to the user. If a job failed, tell the user and ask before
    paying for another try.
    """
    until = time.monotonic() + boards.REVIEW_WAIT_SECONDS
    done: dict[UUID, dict[str, Any]] = {}
    async with _client() as client:
        while True:
            waiting = [job_id for job_id in dict.fromkeys(job_ids) if job_id not in done]
            answers = await asyncio.gather(*(_collect(client, job_id) for job_id in waiting), return_exceptions=True)
            for job_id, answer in zip(waiting, answers):
                if isinstance(answer, DraftError) and not isinstance(answer, MediaUnavailable):
                    done[job_id] = {"job_id": str(job_id), "status": "failed", "error": str(answer)}
                elif isinstance(answer, BaseException) and not isinstance(answer, MediaUnavailable):
                    raise answer
                elif isinstance(answer, dict) and answer["status"] not in {"queued", "running"}:
                    done[job_id] = answer
            left = [str(job_id) for job_id in waiting if job_id not in done]
            if not left or time.monotonic() + POLL_SECONDS >= until:
                return {"finished": not left, "jobs": list(done.values()), "still_running": left}
            await asyncio.sleep(POLL_SECONDS)
