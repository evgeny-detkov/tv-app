import threading
import time
from pathlib import Path

_lock = threading.Lock()
_cpu: tuple[int, int] | None = None
_net: tuple[int, int] | None = None
_live_bytes = 0
_live_mark: tuple[int, float] | None = None
_net_origin: tuple[int, int] | None = None


def note_served(size: int) -> None:
    global _live_bytes
    if size <= 0:
        return
    with _lock:
        _live_bytes += size


def parse_cpu(text: str) -> tuple[int, int] | None:
    for line in text.splitlines():
        if not line.startswith("cpu "):
            continue
        parts = line.split()
        numbers = [int(part) for part in parts[1:]]
        if len(numbers) < 4:
            return None
        idle = numbers[3] + (numbers[4] if len(numbers) > 4 else 0)
        return idle, sum(numbers)
    return None


def parse_memory(text: str) -> tuple[int, int] | None:
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key not in ("MemTotal", "MemAvailable"):
            continue
        values[key] = int(rest.strip().split()[0]) * 1024
    if "MemTotal" not in values or "MemAvailable" not in values or values["MemTotal"] <= 0:
        return None
    used = max(0, values["MemTotal"] - values["MemAvailable"])
    return used, values["MemTotal"]


def parse_network(text: str) -> tuple[int, int]:
    received = 0
    sent = 0
    for line in text.splitlines():
        if ":" not in line:
            continue
        name, _, fields = line.partition(":")
        if name.strip() == "lo":
            continue
        numbers = fields.split()
        if len(numbers) < 9 or not numbers[0].isdigit():
            continue
        received += int(numbers[0])
        sent += int(numbers[8])
    return received, sent


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def snapshot(
    proc: Path = Path("/proc"),
    now: float | None = None,
) -> dict:
    global _cpu, _net, _live_mark, _net_origin
    moment = time.monotonic() if now is None else now
    cpu_text = _read(proc / "stat")
    mem_text = _read(proc / "meminfo")
    net_text = _read(proc / "net" / "dev")
    cpu = parse_cpu(cpu_text) if cpu_text else None
    memory = parse_memory(mem_text) if mem_text else None
    network = parse_network(net_text) if net_text else None
    with _lock:
        cpu_percent = None
        if cpu and _cpu and cpu[1] > _cpu[1]:
            idle_delta = cpu[0] - _cpu[0]
            total_delta = cpu[1] - _cpu[1]
            cpu_percent = round(max(0.0, min(100.0, (1 - idle_delta / total_delta) * 100)), 1)
        if cpu:
            _cpu = cpu
        rx_bps = tx_bps = None
        rx_total = tx_total = None
        if network is not None:
            if _net_origin is None or network[0] < _net_origin[0] or network[1] < _net_origin[1]:
                _net_origin = network
            rx_total = network[0] - _net_origin[0]
            tx_total = network[1] - _net_origin[1]
            if _net is not None:
                elapsed = moment - _net[0]
                if elapsed > 0:
                    rx_bps = max(0.0, (network[0] - _net[1]) / elapsed)
                    tx_bps = max(0.0, (network[1] - _net[2]) / elapsed)
            _net = (moment, network[0], network[1])
        live_bps = None
        if _live_mark is not None:
            elapsed = moment - _live_mark[1]
            if elapsed > 0:
                live_bps = max(0.0, (_live_bytes - _live_mark[0]) / elapsed)
        _live_mark = (_live_bytes, moment)
        live_bytes = _live_bytes
    return {
        "available": cpu is not None and memory is not None and network is not None,
        "cpu_percent": cpu_percent,
        "memory_used_bytes": memory[0] if memory else None,
        "memory_total_bytes": memory[1] if memory else None,
        "net_rx_bps": rx_bps,
        "net_tx_bps": tx_bps,
        "net_rx_bytes": rx_total,
        "net_tx_bytes": tx_total,
        "live_bps": live_bps,
        "live_bytes": live_bytes,
    }
