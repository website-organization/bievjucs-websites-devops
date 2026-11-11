import ipaddress
import json
import os
import re
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from hosting_resources import collect_resources


def hosted_websites(storage):
    sites = {}
    for site in sorted(storage.iterdir()):
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", site.name) or len(site.name) > 80:
            continue
        if site.is_symlink() or not site.is_dir():
            continue
        releases = site / "releases"
        if releases.is_symlink() or not releases.is_dir():
            continue
        versions = []
        for release in sorted(releases.iterdir()):
            if not re.fullmatch(r"[0-9]{12}-[a-f0-9]{40}", release.name) or release.is_symlink() or not release.is_dir():
                continue
            index = release / "index.html"
            if not index.is_symlink() and index.is_file():
                versions.append(release.name)
        if versions:
            sites[site.name] = {"releases": versions}
        if len(sites) > 10000:
            raise ValueError("Website-Inventar überschreitet die Messgrenze")
    return sites


def network_counters():
    routes = Path("/proc/net/route").read_text().splitlines()[1:]
    interfaces = sorted({line.split()[0] for line in routes if line.split()[1] == "00000000" and int(line.split()[3], 16) & 1})
    if not interfaces:
        raise ValueError("Keine aktive externe Netzwerkschnittstelle")
    rx, tx = 0, 0
    for name in interfaces:
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,15}", name) or name == "lo":
            raise ValueError("Ungültige externe Netzwerkschnittstelle")
        root = Path("/sys/class/net") / name / "statistics"
        rx += int((root / "rx_bytes").read_text())
        tx += int((root / "tx_bytes").read_text())
    return {"interfaces": interfaces, "rx_bytes": rx, "tx_bytes": tx}


def collect_metrics(server_id, ipv4, storage):
    if not re.fullmatch(r"(?:server[1-9][0-9]*|dashboard)", server_id) or len(server_id) > 32:
        raise ValueError("Stabile Hosting-Server-ID fehlt")
    address = ipaddress.IPv4Address(ipv4)
    if not address.is_global or str(address) != ipv4:
        raise ValueError("Öffentliche IPv4-Adresse des Servers erforderlich")
    root = Path(storage)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Website-Speicher fehlt oder ist eine Verknüpfung")
    filesystem = os.statvfs(root)
    total = filesystem.f_blocks * filesystem.f_frsize
    free = filesystem.f_bavail * filesystem.f_frsize
    used = (filesystem.f_blocks - filesystem.f_bfree) * filesystem.f_frsize
    websites = hosted_websites(root)
    network = network_counters()
    return {
        "version": 2,
        "server_id": server_id,
        "ipv4": ipv4,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "uptime_seconds": time.monotonic(),
        "total_bytes": total,
        "used_bytes": used,
        "free_bytes": free,
        "website_count": len(websites),
        "websites": websites,
        "network": network,
        "resources": collect_resources(network["interfaces"]),
    }


def write_metrics(destination, value):
    path = Path(destination)
    metadata = path.parent.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022 or path.is_symlink():
        raise ValueError("Messnachweis benötigt ein geschütztes eigenes Verzeichnis")
    encoded = json.dumps(value, sort_keys=True) + "\n"
    if len(encoded.encode()) > 4 * 1024 * 1024:
        raise ValueError("Messnachweis überschreitet die Größe")
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, prefix=".hosting-metrics-", delete=False) as output:
            temporary = Path(output.name)
            output.write(encoded)
            output.flush()
            os.fsync(output.fileno())
            os.fchmod(output.fileno(), 0o644)
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


if __name__ == "__main__":
    try:
        result = collect_metrics(os.environ["HOSTING_SERVER_ID"], os.environ["HOSTING_IPV4"], os.environ["HOSTING_STORAGE"])
        write_metrics(os.environ["HOSTING_METRICS_FILE"], result)
        print(json.dumps({"measured": True, "websites": result["website_count"]}))
    except Exception as error:
        raise SystemExit("Hosting-Messung fehlgeschlagen: " + type(error).__name__) from None
