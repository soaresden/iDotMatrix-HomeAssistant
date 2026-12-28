"""A hung Bluetooth chip is powered off and on again, without unplugging the Pi."""
import asyncio
from types import SimpleNamespace

from custom_components.idotmatrix import bt_recovery
from custom_components.idotmatrix.bt_recovery import BluetoothRecovery, find_uart_chips

ADAPTER = "00:11:22:33:44:55"


def sysfs(tmp_path):
    drivers = tmp_path / "drivers"
    folder = drivers / "hci_uart_bcm"
    folder.mkdir(parents=True)
    for name in ("bind", "unbind", "uevent"):
        (folder / name).write_text("")
    (folder / "serial0-0").mkdir()
    (drivers / "serdev_ngsm").mkdir()  # another serial driver, not Bluetooth
    return drivers


class FakeEntries:
    def __init__(self):
        self.reloaded = []
        self.entries = [SimpleNamespace(entry_id="bt1", unique_id=ADAPTER), SimpleNamespace(entry_id="bt2", unique_id="other")]

    def async_entry_for_domain_unique_id(self, domain, unique_id):
        return next((e for e in self.entries if domain == "bluetooth" and e.unique_id == unique_id), None)

    def async_entries(self, domain):
        return list(self.entries) if domain == "bluetooth" else []

    async def async_reload(self, entry_id):
        self.reloaded.append(entry_id)


def fake_hass():
    loop = asyncio.get_running_loop()
    tasks = []

    async def executor(func, *args):
        return func(*args)

    def create_task(coro):
        task = loop.create_task(coro)
        tasks.append(task)
        return task

    return SimpleNamespace(config_entries=FakeEntries(), async_add_executor_job=executor,
                           async_create_task=create_task, tasks=tasks)


def recovery(hass, drivers, log, clock=lambda: 1000.0, busy=lambda: False):
    return BluetoothRecovery(hass, lambda kind, msg, **data: log.append((kind, msg, data)), busy,
                             drivers=str(drivers), clock=clock, off_seconds=0, settle_seconds=0)


def test_finds_the_chip_on_the_uart_and_skips_the_driver_files(tmp_path):
    drivers = sysfs(tmp_path)
    assert find_uart_chips(str(drivers)) == [(str(drivers / "hci_uart_bcm"), "serial0-0")]
    assert find_uart_chips(str(tmp_path / "missing")) == []


async def test_the_passive_mode_repair_powers_the_chip_off_and_on_and_reloads_that_adapter(tmp_path):
    drivers = sysfs(tmp_path)
    hass, log = fake_hass(), []
    rec = recovery(hass, drivers, log)
    rec._on_issue(SimpleNamespace(data={"action": "create", "domain": "bluetooth",
                                        "issue_id": f"bluetooth_adapter_passive_mode_{ADAPTER}"}))
    await asyncio.gather(*hass.tasks)
    folder = drivers / "hci_uart_bcm"
    assert (folder / "unbind").read_text() == "serial0-0"
    assert (folder / "bind").read_text() == "serial0-0"
    assert hass.config_entries.reloaded == ["bt1"]
    assert log[0][0] == "bluetooth" and "remis à zéro" in log[0][1] and log[0][2]["adapter"] == ADAPTER


async def test_other_repairs_are_left_alone(tmp_path):
    hass, log = fake_hass(), []
    rec = recovery(hass, sysfs(tmp_path), log)
    for data in ({"action": "remove", "domain": "bluetooth", "issue_id": f"bluetooth_adapter_passive_mode_{ADAPTER}"},
                 {"action": "create", "domain": "zha", "issue_id": "bluetooth_adapter_passive_mode_x"},
                 {"action": "create", "domain": "bluetooth", "issue_id": "haos_bluetooth_kernel_outdated"}):
        rec._on_issue(SimpleNamespace(data=data))
    assert hass.tasks == [] and log == []


async def test_at_most_one_reset_every_15_minutes(tmp_path):
    hass, log = fake_hass(), []
    now = [1000.0]
    rec = recovery(hass, sysfs(tmp_path), log, clock=lambda: now[0])
    assert await rec.async_recover(ADAPTER, "test") is True
    now[0] += 60
    assert await rec.async_recover(ADAPTER, "test") is False
    assert await rec.async_recover(ADAPTER, "test") is False  # said once in the log, not every time
    assert len(log) == 2 and "retenue" in log[1][1]
    assert await rec.async_recover(None, "demandée", manual=True) is True  # the service is not held back
    now[0] += bt_recovery.MIN_INTERVAL
    assert await rec.async_recover(ADAPTER, "test") is True
    assert hass.config_entries.reloaded == ["bt1", "bt1", "bt2", "bt1"]


async def test_waits_for_the_transfer_in_progress(tmp_path, monkeypatch):
    hass, log = fake_hass(), []
    busy = [True, True, False]
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(bt_recovery.asyncio, "sleep", sleep)
    rec = recovery(hass, sysfs(tmp_path), log, busy=lambda: busy.pop(0) if busy else False)
    assert await rec.async_recover(ADAPTER, "test") is True
    assert slept[:2] == [5, 5]


async def test_without_a_uart_chip_it_says_the_pi_must_be_unplugged(tmp_path):
    hass, log = fake_hass(), []
    rec = recovery(hass, tmp_path / "none", log)
    assert await rec.async_recover(ADAPTER, "test") is False
    assert "débrancher" in log[0][1] and hass.config_entries.reloaded == []


async def test_the_links_are_dropped_before_the_chip_goes_off(tmp_path, monkeypatch):
    """A link kept across the restart looked connected and blocked the next send for good."""
    steps = []
    monkeypatch.setattr(bt_recovery, "power_cycle", lambda *args: steps.append("chip off and on"))

    async def drop():
        steps.append("links dropped")
    rec = BluetoothRecovery(fake_hass(), lambda *a, **k: None, drivers=str(sysfs(tmp_path)),
                            off_seconds=0, settle_seconds=0, drop_links=drop)
    assert await rec.async_recover(ADAPTER, "test")
    assert steps == ["links dropped", "chip off and on"]
