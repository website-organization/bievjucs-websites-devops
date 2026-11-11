import http.client
import json
import math
import os
import socket
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


def cpu_memory():
    ticks = [int(value) for value in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    memory = {line.split()[0].rstrip(":"): int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()}
    return {
        "cpu": {"cores": os.cpu_count(), "total_ticks": sum(ticks), "idle_ticks": ticks[3], "steal_ticks": ticks[7], "load": list(os.getloadavg())},
        "memory": {
            name: memory[key]
            for name, key in {
                "total_bytes": "MemTotal",
                "available_bytes": "MemAvailable",
                "swap_total_bytes": "SwapTotal",
                "swap_free_bytes": "SwapFree",
            }.items()
        },
    }


def network_health(interfaces):
    totals = dict.fromkeys(["rx_errors", "tx_errors", "rx_dropped", "tx_dropped"], 0)
    speeds = []
    for name in interfaces:
        interface = Path("/sys/class/net") / name
        for field in totals:
            totals[field] += int((interface / "statistics" / field).read_text())
        try:
            speed = int((interface / "speed").read_text())
        except (OSError, ValueError):
            speed = -1
        speeds.append(speed * 1000000 if speed > 0 else None)
    return {**totals, "reported_link_bps": sum(speeds) if all(speed is not None for speed in speeds) else None}


def origin_health(path):
    connection = http.client.HTTPConnection("localhost", timeout=3)
    started = time.monotonic()
    try:
        connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.sock.settimeout(3)
        connection.sock.connect(str(path))
        connection.request("GET", "/__health")
        response = connection.getresponse()
        response.read(1024)
        return {"status": response.status, "seconds": time.monotonic() - started, "error": None}
    except (OSError, http.client.HTTPException) as error:
        return {"status": None, "seconds": None, "error": type(error).__name__}
    finally:
        connection.close()


def request_metrics(path, now=None):
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=5)
    records, complete = [], True
    try:
        with Path(path).open("rb") as source:
            size = os.fstat(source.fileno()).st_size
            source.seek(max(0, size - 8 * 1024 * 1024))
            if source.tell():
                source.readline()
                complete = False
            for line in source:
                if len(line) > 512:
                    raise ValueError("Unerwartete Messprotokollzeile")
                record = json.loads(line)
                at = datetime.fromisoformat(record["at"])
                if at.tzinfo is None or type(record["status"]) is not int or not 100 <= record["status"] <= 599:
                    raise ValueError("Ungültige Anfrage-Messung")
                seconds = record["seconds"]
                if type(seconds) not in {int, float} or not math.isfinite(seconds) or not 0 <= seconds <= 3600:
                    raise ValueError("Ungültige Antwortzeit")
                if at <= cutoff:
                    complete = True
                if cutoff < at <= now + timedelta(seconds=5):
                    records.append(record)
    except (OSError, ValueError, KeyError, TypeError):
        return {"window_seconds": 300, "requests": None, "server_errors": None, "response_p95_seconds": None, "complete": False}
    latencies = sorted(record["seconds"] for record in records)
    return {
        "window_seconds": 300,
        "requests": len(records),
        "server_errors": sum(record["status"] >= 500 for record in records),
        "response_p95_seconds": latencies[max(0, math.ceil(len(latencies) * 0.95) - 1)] if latencies else None,
        "complete": complete,
    }


def collect_resources(interfaces, origin="/run/nginx-hosting-health.sock", access_log="/var/log/nginx/hosting-metrics.log"):
    return {**cpu_memory(), "network": network_health(interfaces), "origin": origin_health(origin), "requests": request_metrics(access_log)}
