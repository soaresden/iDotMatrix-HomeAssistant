"""Bring the Pi's Bluetooth chip back when it hangs, without unplugging the Pi.

The Raspberry Pi's built-in chip (on a UART, driver ``hci_uart_*``) sometimes
stops answering: Home Assistant then falls back to passive scanning and raises
the repair "the Bluetooth adapter needs a power cycle", and no display can be
reached until the Pi is unplugged. Unbinding the chip's driver and binding it
again powers the chip off and on (its enable pin), which is that power cycle;
reloading Home Assistant's Bluetooth entry then picks the adapter up again.

Done on its own when that repair appears, at most once every
``MIN_INTERVAL`` seconds and ``MAX_PER_DAY`` times a day, after the transfer
in progress if there is one. Each attempt goes to the Pixel Studio log.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant, callback

if TYPE_CHECKING:
    from homeassistant.core import Event

_LOGGER = logging.getLogger(__name__)

BLUETOOTH = "bluetooth"
ISSUE_PREFIX = "bluetooth_adapter_passive_mode_"
DRIVERS = "/sys/bus/serial/drivers"
# Seconds: chip powered off, then given to BlueZ before the reload.
OFF_SECONDS = 3
SETTLE_SECONDS = 8
MIN_INTERVAL = 15 * 60
MAX_PER_DAY = 6
# A transfer under way is left to finish, up to this long.
BUSY_WAIT_SECONDS = 5 * 60
_DRIVER_FILES = {"bind", "unbind", "module", "uevent", "new_id", "remove_id"}


def find_uart_chips(drivers: str = DRIVERS) -> list[tuple[str, str]]:
    """The Bluetooth chips on a UART: ``(driver folder, device name)``."""
    found = []
    try:
        names = sorted(os.listdir(drivers))
    except OSError:
        return found
    for driver in names:
        if not driver.startswith("hci_uart"):
            continue
        folder = os.path.join(drivers, driver)
        try:
            entries = sorted(os.listdir(folder))
        except OSError:
            continue
        found += [(folder, name) for name in entries if name not in _DRIVER_FILES]
    return found


def power_cycle(folder: str, device: str, off_seconds: float = OFF_SECONDS) -> None:
    """Unbind the chip's driver (chip off) and bind it again (chip on). Blocking."""
    with open(os.path.join(folder, "unbind"), "w") as handle:
        handle.write(device)
    time.sleep(off_seconds)
    with open(os.path.join(folder, "bind"), "w") as handle:
        handle.write(device)


class BluetoothRecovery:
    """Watches Home Assistant's repairs and power-cycles a hung chip."""

    def __init__(
        self,
        hass: HomeAssistant,
        log: Callable[..., object],
        busy: Callable[[], bool] = lambda: False,
        *,
        drivers: str = DRIVERS,
        clock: Callable[[], float] = time.monotonic,
        off_seconds: float = OFF_SECONDS,
        settle_seconds: float = SETTLE_SECONDS,
        busy_wait_seconds: float = BUSY_WAIT_SECONDS,
        drop_links: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.hass = hass
        self._log = log
        self._busy = busy
        self._drivers = drivers
        self._clock = clock
        self._off = off_seconds
        self._settle = settle_seconds
        self._busy_wait = busy_wait_seconds
        # Forgets the displays' links, dead once the chip restarts.
        self._drop_links = drop_links
        self._attempts: list[float] = []
        self._running = False
        self._unsub: Callable[[], None] | None = None
        self._held_back_logged = False

    # -- watching -----------------------------------------------------------

    @callback
    def start(self) -> None:
        try:
            from homeassistant.helpers import issue_registry as ir
        except ImportError:  # Pixel Studio for Windows: no Home Assistant repairs, no Pi
            return
        self._unsub = self.hass.bus.async_listen(ir.EVENT_REPAIRS_ISSUE_REGISTRY_UPDATED, self._on_issue)
        # The repair may already be there: raised while Home Assistant started.
        for domain, issue_id in list(ir.async_get(self.hass).issues):
            if domain == BLUETOOTH and issue_id.startswith(ISSUE_PREFIX):
                self._trigger(issue_id[len(ISSUE_PREFIX):])

    @callback
    def stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    @callback
    def _on_issue(self, event: "Event") -> None:
        data = event.data
        if (data.get("domain") == BLUETOOTH and data.get("action") in ("create", "update")
                and str(data.get("issue_id", "")).startswith(ISSUE_PREFIX)):
            self._trigger(data["issue_id"][len(ISSUE_PREFIX):])

    @callback
    def _trigger(self, source: str) -> None:
        if not self._running:
            self.hass.async_create_task(self.async_recover(source, "adaptateur bloqué en mode passif"))

    # -- recovering ---------------------------------------------------------

    def _allowed(self) -> bool:
        now = self._clock()
        self._attempts = [t for t in self._attempts if now - t < 24 * 3600]
        if self._attempts and now - self._attempts[-1] < MIN_INTERVAL:
            return False
        return len(self._attempts) < MAX_PER_DAY

    async def async_recover(self, source: str | None, reason: str, *, manual: bool = False) -> bool:
        """Power-cycle the chip and reload Bluetooth; True when it was done."""
        if self._running:
            return False
        if not manual and not self._allowed():
            if not self._held_back_logged:
                self._held_back_logged = True
                self._log("bluetooth", "Bluetooth toujours bloqué, nouvelle remise à zéro retenue "
                          "(une tous les 15 min, 6 par jour au plus)", adapter=source)
            return False
        chips = await self.hass.async_add_executor_job(find_uart_chips, self._drivers)
        if not chips:
            self._log("bluetooth", f"Bluetooth bloqué ({reason}) : pas de puce sur UART à redémarrer, "
                      "il faut débrancher le Pi", adapter=source)
            return False
        self._running = True
        try:
            waited = 0.0
            while self._busy() and waited < self._busy_wait:
                await asyncio.sleep(5)
                waited += 5
            self._attempts.append(self._clock())
            self._held_back_logged = False
            if self._drop_links is not None:
                await self._drop_links()
            for folder, device in chips:
                await self.hass.async_add_executor_job(power_cycle, folder, device, self._off)
            await asyncio.sleep(self._settle)
            reloaded = await self._reload_bluetooth(source)
            self._log("bluetooth", f"Bluetooth remis à zéro ({reason}) : puce {', '.join(d for _, d in chips)} "
                      f"éteinte puis rallumée, {reloaded} entrée(s) Bluetooth rechargée(s)",
                      adapter=source, manual=manual)
            return True
        except OSError as err:
            _LOGGER.debug("Bluetooth power cycle failed: %s", err)
            self._log("bluetooth", f"Remise à zéro du Bluetooth impossible : {err}", adapter=source)
            return False
        finally:
            self._running = False

    async def _reload_bluetooth(self, source: str | None) -> int:
        entries = self.hass.config_entries
        entry = entries.async_entry_for_domain_unique_id(BLUETOOTH, source) if source else None
        targets = [entry] if entry is not None else entries.async_entries(BLUETOOTH)
        for target in targets:
            await entries.async_reload(target.entry_id)
        return len(targets)
