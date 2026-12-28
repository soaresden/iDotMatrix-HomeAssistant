"""A hung display is switched off and on with its smart plug."""
import asyncio
from types import SimpleNamespace

from custom_components.idotmatrix import power_cycle
from custom_components.idotmatrix.power_cycle import PowerWatchdog

PLUG = "switch.prise_cadre"


def fake_hass(plug_state="on"):
    loop = asyncio.get_running_loop()
    calls, tasks = [], []

    async def async_call(domain, service, data, blocking=False):
        calls.append((service, data["entity_id"]))

    def create_task(coro):
        task = loop.create_task(coro)
        tasks.append(task)
        return task

    states = {PLUG: SimpleNamespace(state=plug_state)} if plug_state else {}
    return SimpleNamespace(services=SimpleNamespace(async_call=async_call), states=SimpleNamespace(get=states.get),
                           async_create_task=create_task, calls=calls, tasks=tasks)


def display(**over):
    return {"entry_id": "e1", "name": "Cadre", "address": "aa:bb:cc:dd:ee:01", "switch": PLUG,
            "reachable": False, "wanted": True, **over}


def watchdog(hass, displays, now):
    log = []
    dog = PowerWatchdog(hass, lambda kind, msg, **data: log.append((kind, msg)), lambda: displays,
                        clock=lambda: now[0], off_seconds=0)
    return dog, log


async def test_a_display_lost_for_10_minutes_has_its_plug_cut_then_switched_on():
    hass, now = fake_hass(), [0.0]
    shown = [display()]
    dog, log = watchdog(hass, shown, now)
    dog.check()
    now[0] = power_cycle.LOST_AFTER - 60
    dog.check()
    assert hass.tasks == []  # 9 minutes: not yet
    now[0] = power_cycle.LOST_AFTER + 1
    dog.check()
    await asyncio.gather(*hass.tasks)
    assert hass.calls == [("turn_off", PLUG), ("turn_on", PLUG)]
    assert "relancé" in log[0][1] and "coupée" in log[0][1]


async def test_heard_again_or_nothing_to_show_leaves_the_plug_alone():
    hass, now = fake_hass(), [0.0]
    shown = [display()]
    dog, _ = watchdog(hass, shown, now)
    dog.check()
    shown[0] = display(reachable=True)  # back before the 10 minutes
    now[0] = 300
    dog.check()
    shown[0] = display()
    now[0] = 400
    dog.check()
    now[0] = 400 + power_cycle.LOST_AFTER - 1
    dog.check()
    assert hass.tasks == []
    # Lost for long, but no routine running or the screen meant to be off: nothing needs it.
    shown[0] = display(wanted=False)
    now[0] = 5000
    dog.check()
    assert hass.tasks == []


async def test_a_half_hung_display_that_advertises_but_drops_every_connection_counts_as_lost():
    hass, now = fake_hass(), [0.0]
    shown = [display(reachable=True)]
    dog, _ = watchdog(hass, shown, now)
    for _ in range(power_cycle.FAILS):
        dog.connection_result("AA:BB:CC:DD:EE:01", False)
    dog.check()
    now[0] = power_cycle.LOST_AFTER + 1
    dog.check()
    await asyncio.gather(*hass.tasks)
    assert hass.calls == [("turn_off", PLUG), ("turn_on", PLUG)]
    # A connection that works clears it.
    dog.connection_result("AA:BB:CC:DD:EE:01", True)
    assert dog.track("AA:BB:CC:DD:EE:01").fails == 0


async def test_at_most_one_cut_every_30_minutes_the_button_excepted():
    hass, now = fake_hass(), [0.0]
    dog, log = watchdog(hass, [], now)
    assert await dog.async_cycle(display(), "test") is True
    now[0] = 600
    assert await dog.async_cycle(display(), "test") is False
    assert await dog.async_cycle(display(), "test") is False
    assert sum("retenue" in msg for _, msg in log) == 1  # said once
    assert await dog.async_cycle(display(), "bouton", manual=True) is True
    now[0] = 600 + power_cycle.MIN_INTERVAL
    assert await dog.async_cycle(display(), "test") is True
    assert len(hass.calls) == 6


async def test_a_plug_that_is_unavailable_is_reported_not_switched():
    hass, now = fake_hass(plug_state="unavailable"), [0.0]
    dog, log = watchdog(hass, [], now)
    assert await dog.async_cycle(display(), "test") is False
    assert hass.calls == [] and "ne répond pas" in log[0][1]
    assert await dog.async_cycle(display(switch=None), "test") is False


async def test_a_plug_found_off_is_switched_on_at_once_without_a_cut():
    hass, now = fake_hass("off"), [0.0]
    dog, log = watchdog(hass, [display()], now)
    dog.check()  # no 10 minutes' wait: the display just has no power
    await asyncio.gather(*hass.tasks)
    assert hass.calls == [("turn_on", PLUG)]
    assert "était éteinte" in log[0][1]


async def test_a_plug_switched_off_on_purpose_is_not_fought_over():
    hass, now = fake_hass("off"), [0.0]
    shown = [display()]
    dog, _ = watchdog(hass, shown, now)
    dog.check()
    await asyncio.gather(*hass.tasks)
    now[0] = power_cycle.ON_INTERVAL - 1  # switched off again by hand
    dog.check()
    await asyncio.gather(*hass.tasks)
    assert hass.calls == [("turn_on", PLUG)]
    # Nothing to show: an off plug stays off.
    shown[0] = display(wanted=False)
    now[0] = 10 * power_cycle.ON_INTERVAL
    dog.check()
    await asyncio.gather(*hass.tasks)
    assert hass.calls == [("turn_on", PLUG)]


async def test_the_reset_button_on_an_off_plug_only_switches_it_on():
    hass, now = fake_hass("off"), [0.0]
    dog, log = watchdog(hass, [], now)
    assert await dog.async_cycle(display(), "bouton 🔄", manual=True)
    assert hass.calls == [("turn_on", PLUG)]


async def test_the_display_is_resumed_once_its_plug_is_back_on():
    resumed = []

    async def resume(entry_id, powered_at):
        resumed.append(entry_id)

    for state, expected in (("off", [("turn_on", PLUG)]), ("on", [("turn_off", PLUG), ("turn_on", PLUG)])):
        hass, resumed[:] = fake_hass(state), []
        dog = PowerWatchdog(hass, lambda *a, **k: None, lambda: [], clock=lambda: 0.0, off_seconds=0, resume=resume)
        assert await dog.async_cycle(display(), "bouton 🔄", manual=True)
        await asyncio.gather(*hass.tasks)
        assert hass.calls == expected
        assert resumed == ["e1"]


async def test_a_display_heard_again_gets_what_it_missed():
    resumed = []

    async def resume(entry_id, powered_at):
        resumed.append(entry_id)

    hass, now = fake_hass(), [0.0]
    shown = [display()]
    dog = PowerWatchdog(hass, lambda *a, **k: None, lambda: shown, clock=lambda: now[0], off_seconds=0, resume=resume)
    dog.check()
    shown[0] = display(reachable=True)
    now[0] = 120
    dog.check()
    dog.check()  # once, not at every check
    await asyncio.gather(*hass.tasks)
    assert resumed == ["e1"] and hass.calls == []
