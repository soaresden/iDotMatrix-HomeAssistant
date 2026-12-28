"""The watch's API: its key, its gallery by category, and the panel's commands it reuses."""
import asyncio

import pytest
from PIL import Image

from custom_components.idotmatrix.watch_api import (
    authorized, categories, light_gif, read_hashes, run_ws, still_png, token_hash,
)
from homeassistant.exceptions import HomeAssistantError


def test_only_a_listed_key_gets_in(tmp_path):
    keys = tmp_path / "keys.txt"
    keys.write_text(f"# montre\n{token_hash('secret')}  # Xiaomi Watch 5\nnot-a-hash\n", encoding="utf-8")
    hashes = read_hashes(str(keys))
    assert hashes == [token_hash("secret")]
    assert authorized(hashes, "Bearer secret")
    assert not authorized(hashes, "Bearer other")
    assert not authorized(hashes, "secret")
    assert not authorized(hashes, None)
    # No file: nobody gets in, not even with an empty key.
    assert read_hashes(str(tmp_path / "missing.txt")) == []
    assert not authorized([], "Bearer ")


def test_gallery_by_folder_then_collection():
    items = [
        {"file": "a.gif", "title": "A", "folder": "Chats"},
        {"file": "b.gif", "title": "B", "folder": ""},
        {"file": "c.gif", "title": "C", "folder": "Privé"},
        {"file": "d.gif", "title": "D", "folder": "Chats"},
    ]
    collections = {"x": {"name": "Soirée", "files": ["d.gif", "gone.gif", "b.gif"]},
                   "y": {"name": "Vide", "files": ["gone.gif"]}}
    cats = categories(items, collections, hidden=["Privé"])
    assert [c["name"] for c in cats] == ["Chats", "Privé", "Sans dossier", "★ Soirée"]
    # A folder hidden in the panel is listed, flagged: the watch keeps it behind 👁.
    assert [c["hidden"] for c in cats[:3]] == [False, True, False]
    assert [i["file"] for i in cats[0]["items"]] == ["a.gif", "d.gif"]
    # A collection keeps its own order and drops deleted GIFs; an empty one is left out.
    assert [i["file"] for i in cats[3]["items"]] == ["d.gif", "b.gif"]


def test_still_is_enlarged_without_blur(tmp_path):
    path = tmp_path / "a.gif"
    image = Image.new("RGB", (2, 2), (255, 0, 0))
    image.putpixel((1, 1), (0, 0, 255))
    image.save(path)
    import io
    with Image.open(io.BytesIO(still_png(str(path), 8))) as out:
        assert out.size == (8, 8)
        # Nearest neighbour: no colour in between the two pixels.
        assert {out.getpixel((x, y)) for x in range(8) for y in range(8)} == {(255, 0, 0), (0, 0, 255)}


def test_light_gif_keeps_the_first_frames(tmp_path):
    import io
    path = tmp_path / "long.gif"
    frames = [Image.new("RGB", (4, 4), (i * 20, 0, 0)) for i in range(10)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=50, loop=0)
    with Image.open(io.BytesIO(light_gif(str(path), 4))) as out:
        assert out.n_frames == 4
        assert out.size == (4, 4)
        assert out.info["duration"] == 50


def test_runs_the_panels_commands():
    def ok(hass, connection, msg):
        assert connection.user.is_admin
        connection.send_result(msg["id"], {"got": msg["on"]})

    def fails(hass, connection, msg):
        connection.send_error(msg["id"], "studio_error", "Pas de cadre")

    async def later(hass, connection, msg):
        await asyncio.sleep(0)
        connection.send_result(msg["id"], {"late": True})

    def scheduled(hass, connection, msg):
        asyncio.get_running_loop().create_task(later(hass, connection, msg))

    async def run():
        assert await run_ws(None, ok, {"on": True}) == {"got": True}
        with pytest.raises(HomeAssistantError, match="Pas de cadre"):
            await run_ws(None, fails, {})
        assert await run_ws(None, scheduled, {}) == {"late": True}

    asyncio.run(run())
