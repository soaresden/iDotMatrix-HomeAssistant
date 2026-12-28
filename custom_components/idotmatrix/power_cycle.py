"""Switch a hung display off and on with its smart plug, without touching it.

A display that crashed stops answering over Bluetooth: it no longer
advertises, or it drops every connection as it is made. When the display has
its own plug in Home Assistant (chosen in the Studio, ⚙ Réglages), the plug is
cut for ``OFF_SECONDS`` then switched on again, and the routine carries on.

Done on its own once nothing could reach the display for ``LOST_AFTER``
seconds while something should show (a routine running, the screen on), at
most every ``MIN_INTERVAL`` seconds and ``MAX_PER_DAY`` times a day. The 🔄
button of the status bar does it at once when the display does not answer.

A plug found switched off is simply switched on: at once (no 10 minutes) when
something should show, at most every ``ON_INTERVAL`` seconds so a plug
switched off on purpose is not fought over.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta

from homeassistant.core import HomeAssistant, callback

_LOGGER = logging.getLogger(__name__)

OFF_SECONDS = 10
LOST_AFTER = 10 * 60
MIN_INTERVAL = 30 * 60
MAX_PER_DAY = 6
CHECK_EVERY = 60
ON_INTERVAL = 10 * 60
# Connections that fail in a row before the display counts as lost even
# though it still advertises now and then (half hung).
FAILS = 3


@dataclass
class _Track:
    """What is known of one display's Bluetooth link."""
    lost_since: float | None = None   # first check that found it unreachable
    fails: int = 0                    # connections failed in a row
    last_ok: float | None = None      # last connection that worked
    cycles: list[float] = field(default_factory=list)
    held_back_logged: bool = False
    unavailable_logged: bool = False
    switched_on: float | None = None  # last time an off plug was switched on


class PowerWatchdog:
    """Checks each display every minute; cuts its plug when it is lost."""

    def __init__(
        self,
        hass: HomeAssistant,
        log: Callable[..., object],
        displays: Callable[[], list[dict]],
        *,
        clock: Callable[[], float] = time.monotonic,
        off_seconds: float = OFF_SECONDS,
        resume: Callable[[str, float], Awaitable[object]] | None = None,
    ) -> None:
        """``displays()`` gives, for each display with a plug: entry_id, name,
        address, switch (entity id), reachable (bool or None) and wanted (bool:
        something should show)."""
        self.hass = hass
        self._log = log
        self._displays = displays
        self._clock = clock
        self._off = off_seconds
        # Called with (entry_id, time.time() the power came back): the display
        # gets what it should show as soon as it is up, not at the next change.
        self._resume = resume
        self._tracks: dict[str, _Track] = {}
        self._running: set[str] = set()
        self._unsub: Callable[[], None] | None = None

    def track(self, address: str) -> _Track:
        return self._tracks.setdefault(address.upper(), _Track())

    # -- watching -----------------------------------------------------------

    @callback
    def start(self) -> None:
        from homeassistant.helpers.event import async_track_time_interval

        self._unsub = async_track_time_interval(
            self.hass, lambda _now: self.check(), timedelta(seconds=CHECK_EVERY),
            name="iDotMatrix plug watchdog",
        )

    @callback
    def stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    @callback
    def connection_result(self, address: str | None, ok: bool) -> None:
        """Every Bluetooth connection to a display, done or failed."""
        if not address:
            return
        track = self.track(address)
        if ok:
            track.fails = 0
            track.last_ok = self._clock()
            track.lost_since = None
        else:
            track.fails += 1

    def plug_state(self, display: dict) -> str | None:
        """"on", "off", "unavailable"..., or None without a plug."""
        state = self.hass.states.get(display["switch"]) if display.get("switch") else None
        return state.state if state is not None else None

    @callback
    def check(self) -> None:
        now = self._clock()
        for display in self._displays():
            track = self.track(display["address"])
            if (self.plug_state(display) == "off" and display.get("wanted")
                    and display["entry_id"] not in self._running
                    and (track.switched_on is None or now - track.switched_on >= ON_INTERVAL)):
                self.hass.async_create_task(self.async_power_on(display, "une routine attend le cadre"))
                continue
            # Not heard, or heard but every connection fails (half hung).
            if display.get("reachable") is False or track.fails >= FAILS:
                if track.lost_since is None:
                    track.lost_since = now
            else:
                if track.lost_since is not None and display.get("reachable"):
                    # Heard again: what it missed meanwhile (a routine's GIF,
                    # the planning switching the screen off) is applied now.
                    self._resumed(display["entry_id"])
                track.lost_since = None
            if (track.lost_since is not None and now - track.lost_since >= LOST_AFTER
                    and display.get("wanted") and display["entry_id"] not in self._running):
                self.hass.async_create_task(self.async_cycle(display, "introuvable depuis 10 min"))

    # -- cycling ------------------------------------------------------------

    def _resumed(self, entry_id: str) -> None:
        if self._resume is not None:
            self.hass.async_create_task(self._resume(entry_id, time.time()))

    async def async_power_on(self, display: dict, reason: str) -> bool:
        """Switch on a display whose plug is off; True when done."""
        entry_id, switch, name = display["entry_id"], display["switch"], display.get("name") or "cadre"
        if entry_id in self._running:
            return False
        track = self.track(display["address"])
        self._running.add(entry_id)
        try:
            track.switched_on = self._clock()
            await self.hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
            track.lost_since = None
            track.fails = 0
            self._log("power", f"La prise de {name} était éteinte : rallumée ({reason})",
                      display=name, switch=switch)
            self._resumed(entry_id)
            return True
        except Exception as err:  # noqa: BLE001 - a plug that fails must not stop the watchdog
            _LOGGER.debug("Plug switch on failed: %s", err)
            self._log("power", f"Impossible de rallumer la prise {switch} : {err}", display=name)
            return False
        finally:
            self._running.discard(entry_id)

    def _allowed(self, track: _Track) -> bool:
        now = self._clock()
        track.cycles = [t for t in track.cycles if now - t < 24 * 3600]
        if track.cycles and now - track.cycles[-1] < MIN_INTERVAL:
            return False
        return len(track.cycles) < MAX_PER_DAY

    async def async_cycle(self, display: dict, reason: str, *, manual: bool = False) -> bool:
        """Cut the display's plug, wait, switch it on again; True when done."""
        entry_id, switch, name = display["entry_id"], display.get("switch"), display.get("name") or "cadre"
        if not switch or entry_id in self._running:
            return False
        if self.plug_state(display) == "off":
            # Not hung: just without power. Nothing to cut.
            return await self.async_power_on(display, reason)
        track = self.track(display["address"])
        if not manual and not self._allowed(track):
            if not track.held_back_logged:
                track.held_back_logged = True
                self._log("power", f"{name} toujours injoignable : nouvelle coupure de la prise retenue "
                          "(une toutes les 30 min, 6 par jour au plus)", display=name)
            return False
        state = self.hass.states.get(switch)
        if state is None or state.state == "unavailable":
            if manual or not track.unavailable_logged:
                track.unavailable_logged = True
                self._log("power", f"{name} injoignable, mais sa prise {switch} ne répond pas non plus", display=name)
            return False
        self._running.add(entry_id)
        try:
            track.cycles.append(self._clock())
            track.held_back_logged = track.unavailable_logged = False
            await self.hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
            await asyncio.sleep(self._off)
            await self.hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
            # Give it its time to boot before counting it lost again.
            track.lost_since = None
            track.fails = 0
            self._log("power", f"{name} relancé ({reason}) : prise {switch} coupée {int(self._off)} s puis rallumée",
                      display=name, switch=switch, manual=manual)
            self._resumed(entry_id)
            return True
        except Exception as err:  # noqa: BLE001 - a plug that fails must not stop the watchdog
            _LOGGER.debug("Plug power cycle failed: %s", err)
            self._log("power", f"Coupure de la prise {switch} impossible : {err}", display=name)
            return False
        finally:
            self._running.discard(entry_id)
