"""Pixel Studio on a watch: a small HTTP API with its own key.

The watch does not hold a Home Assistant token: it sends a key of its own,
whose SHA-256 is one line of ``/config/idotmatrix_watch_keys.txt`` (one hash
per line; delete a line to cut that watch off, no restart needed). The key only
reaches what the panel's status bar, Cadre screen and gallery do: screen on
and off, Planning or Manuel, an ensemble started or stopped, the gallery by
folder and collection, a GIF sent to the display.

Every action goes through the panel's own websocket commands, so the watch
and the panel always behave the same.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import os
from types import SimpleNamespace

from aiohttp import web
from PIL import Image

from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.exceptions import HomeAssistantError

WATCH_URL = "/api/idotmatrix/watch"
KEYS_FILE = "idotmatrix_watch_keys.txt"
NO_FOLDER = "Sans dossier"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def read_hashes(path: str) -> list[str]:
    """The keys' hashes, one per line; ``#`` starts a comment."""
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []
    return [line.split("#")[0].strip().lower() for line in lines if len(line.split("#")[0].strip()) == 64]


def authorized(hashes: list[str], header: str | None) -> bool:
    """Whether the request carries one of the watch keys."""
    if not header or not header.startswith("Bearer ") or not hashes:
        return False
    given = token_hash(header[7:].strip())
    return any(hmac.compare_digest(given, known) for known in hashes)


async def run_ws(hass, handler, msg: dict, timeout: float = 60):
    """Run one of the panel's websocket commands and return its result."""
    loop = asyncio.get_running_loop()
    done = loop.create_future()

    def finish(result=None, error: Exception | None = None) -> None:
        if done.done():
            return
        if error is not None:
            done.set_exception(error)
        else:
            done.set_result(result)

    connection = SimpleNamespace(
        user=SimpleNamespace(is_admin=True, id="idotmatrix_watch", name="Montre"),
        send_result=lambda _id, result=None: finish(result),
        send_error=lambda _id, code, message, *a, **k: finish(error=HomeAssistantError(message)),
        async_handle_exception=lambda _msg, err: finish(error=err),
        send_message=lambda *a, **k: None,
    )
    handler(hass, connection, {"id": 1, **msg})
    return await asyncio.wait_for(done, timeout)


def categories(items: list[dict], collections: dict, hidden: list[str]) -> list[dict]:
    """The gallery as the watch browses it: each folder, then each collection.

    Folders hidden in the panel come too, flagged: the watch keeps them behind 👁 as the panel does.
    """
    by_file = {item["file"]: item for item in items}
    folders: dict[str, list[dict]] = {}
    for item in items:
        folder = item.get("folder") or ""
        folders.setdefault(folder, []).append({"file": item["file"], "title": item["title"]})
    out = [{"id": f"f:{name}", "name": name or NO_FOLDER, "items": files, "hidden": bool(name) and name in hidden}
           for name, files in sorted(folders.items(), key=lambda kv: (kv[0] == "", kv[0].lower()))]
    for cid, collection in sorted(collections.items(), key=lambda kv: kv[1].get("name", "").lower()):
        files = [{"file": f, "title": by_file[f]["title"]} for f in collection.get("files", []) if f in by_file]
        if files:
            out.append({"id": f"c:{cid}", "name": f"★ {collection.get('name') or cid}", "items": files})
    return out


def still_png(path: str, size: int) -> bytes:
    """The GIF's first image, enlarged without blur (pixel art), as PNG."""
    with Image.open(path) as image:
        frame = image.convert("RGB")
    frame = frame.resize((size, size), Image.Resampling.NEAREST)
    out = io.BytesIO()
    frame.save(out, format="PNG")
    return out.getvalue()


def light_gif(path: str, max_frames: int) -> bytes:
    """The GIF's first frames at its own size: a light animation for the watch's slow Wi-Fi.

    A long GIF (2 Mo, hundreds of frames) would take a minute to reach the watch.
    """
    frames, durations = [], []
    with Image.open(path) as image:
        for index in range(min(getattr(image, "n_frames", 1), max_frames)):
            image.seek(index)
            frames.append(image.convert("RGBA"))
            durations.append(max(int(image.info.get("duration") or 100), 20))
    out = io.BytesIO()
    frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:], duration=durations,
                   loop=0, disposal=2, optimize=False)
    return out.getvalue()


_LIGHT: dict[tuple, bytes] = {}


class WatchView(HomeAssistantView):
    """GET state, gallery, gif, anim, still; POST action. Key: Authorization: Bearer <watch key>."""

    url = WATCH_URL + "/{what}"
    name = "api:idotmatrix:watch"
    requires_auth = False

    async def _studio(self, request):
        from .studio import _studio

        hass = request.app[KEY_HASS]
        hashes = await hass.async_add_executor_job(read_hashes, hass.config.path(KEYS_FILE))
        if not authorized(hashes, request.headers.get("Authorization")):
            raise web.HTTPUnauthorized(text="Clé de montre inconnue")
        return hass, _studio(hass)

    async def get(self, request: web.Request, what: str) -> web.StreamResponse:
        from . import studio as st

        hass, studio = await self._studio(request)
        try:
            if what == "state":
                status = await run_ws(hass, st.ws_status, {"type": "idotmatrix/studio/status"})
                routines = await run_ws(hass, st.ws_routines, {"type": "idotmatrix/studio/routines"})
                routine = status.get("routine") or {}
                return self.json({
                    "display": status.get("display"),
                    "screen_on": status.get("screen_on"),
                    "brightness": status.get("brightness"),
                    "ble": status.get("ble"),
                    "plug": status.get("plug"),
                    "planning": bool((status.get("schedule") or {}).get("enabled")),
                    "active": routine.get("active"),
                    "active_name": status.get("routine_name"),
                    "current": routine.get("current"),
                    "routines": [{"id": r["id"], "name": r.get("name") or r["id"], "mode": r.get("mode")}
                                 for r in routines.get("routines", [])],
                })
            if what == "gallery":
                items = await hass.async_add_executor_job(st.list_gallery, studio.folder, studio.meta)
                return self.json({"categories": categories(items, studio.collections, studio.hidden_folders)})
            if what in ("gif", "still", "anim"):
                path = studio.gallery_path(request.query.get("file", ""))
                if what == "gif":
                    return web.FileResponse(path, headers={"Cache-Control": "max-age=86400"})
                if what == "anim":
                    frames = max(1, min(int(request.query.get("frames", 60)), 300))
                    key = (path, os.path.getmtime(path), frames)
                    if key not in _LIGHT:
                        if len(_LIGHT) > 300:
                            _LIGHT.clear()
                        _LIGHT[key] = await hass.async_add_executor_job(light_gif, path, frames)
                    return web.Response(body=_LIGHT[key], content_type="image/gif",
                                        headers={"Cache-Control": "max-age=86400"})
                size = max(16, min(int(request.query.get("size", 96)), 480))
                data = await hass.async_add_executor_job(still_png, path, size)
                return web.Response(body=data, content_type="image/png", headers={"Cache-Control": "max-age=86400"})
        except (HomeAssistantError, OSError, ValueError) as err:
            return self.json_message(str(err), 400)
        return self.json_message("Inconnu", 404)

    async def post(self, request: web.Request, what: str) -> web.Response:
        from . import studio as st

        hass, _studio = await self._studio(request)
        if what != "action":
            return self.json_message("Inconnu", 404)
        try:
            body = await request.json()
        except (json.JSONDecodeError, ValueError):
            return self.json_message("JSON attendu", 400)
        do = body.get("do")
        try:
            if do in ("on", "off"):
                result = await run_ws(hass, st.ws_screen, {"type": "idotmatrix/studio/screen", "on": do == "on"})
            elif do == "planning":
                status = await run_ws(hass, st.ws_status, {"type": "idotmatrix/studio/status"})
                schedule = dict(status.get("schedule") or {"blocks": []})
                schedule["enabled"] = bool(body.get("enabled"))
                result = await run_ws(hass, st.ws_schedule_save, {"type": "idotmatrix/studio/schedule_save", "schedule": schedule})
            elif do == "start":
                result = await run_ws(hass, st.ws_routine_start, {"type": "idotmatrix/studio/routine_start",
                                                                  "routine_id": str(body.get("routine_id", ""))})
            elif do == "stop":
                result = await run_ws(hass, st.ws_routine_stop, {"type": "idotmatrix/studio/routine_stop"})
            elif do == "next":
                result = await run_ws(hass, st.ws_routine_next, {"type": "idotmatrix/studio/routine_next"})
            elif do == "show":
                result = await run_ws(hass, st.ws_display, {"type": "idotmatrix/studio/display", "file": str(body.get("file", ""))})
            elif do == "brightness":
                result = await run_ws(hass, st.ws_brightness, {"type": "idotmatrix/studio/brightness",
                                                               "percent": int(body.get("percent", 50))})
            elif do == "reset":
                result = await run_ws(hass, st.ws_reset, {"type": "idotmatrix/studio/reset"}, timeout=120)
            else:
                return self.json_message(f"Action inconnue : {do}", 400)
        except (HomeAssistantError, ValueError, TimeoutError) as err:
            return self.json_message(str(err) or "Échec", 400)
        return self.json({"ok": True, "result": result})
