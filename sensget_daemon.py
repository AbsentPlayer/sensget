#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sensget – Hardware-Monitor-Daemon für Kubuntu/Plasma
====================================================
Liest kontinuierlich Auslastungsdaten der Hardware und stellt sie dem
Plasma-Widget "SensGet" über eine lokale HTTP-Schnittstelle bereit.

Datenquellen (nur Linux-Dateisysteme, keine Zusatzpakete nötig):
  CPU     : /proc/stat (Auslastung), /sys/class/hwmon (Temperatur, z.B. k10temp),
            /sys/devices/system/cpu/*/cpufreq/scaling_cur_freq (Takt)
  GPU(AMD): /sys/class/drm/card*/device (gpu_busy_percent, pp_dpm_sclk,
            mem_info_vram_*) + hwmon "amdgpu" (Temperatur)
  RAM     : /proc/meminfo
  Disk    : /proc/diskstats (Auslastung), hwmon "nvme" (Temperatur)
  Netz    : /proc/net/route (Standard-Interface), /sys/class/net/*/statistics
  FPS     : MangoHud-Logging-CSV (optional; siehe Anleitung)

HTTP-API:
  GET http://127.0.0.1:47654/stats.json  -> JSON-Snapshot (alles, was das Widget braucht)

Start:
  python3 sensget_daemon.py        (oder über das systemd-Benutzer-Service "sensget")
"""

import collections
import glob
import json
import os
import re
import subprocess
import shutil
import threading
import urllib.parse
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 47654
NET_HISTORY = 120   # Netz-Verlauf für das Diagramm (Sekunden)
POLL_INTERVAL = 1.0          # Sekunden zwischen zwei Messdurchgängen
FPS_MAX_AGE = 10.0           # FPS-Werte älter als das gelten als "kein Spiel aktiv"

HOME = os.path.expanduser("~")
CACHE_DIR = os.path.join(HOME, ".cache", "sensget")
CACHE_FILE = os.path.join(CACHE_DIR, "stats.json")

_snapshot_lock = threading.Lock()
_snapshot = {"status": "starting", "ts": 0}


# ------------------------------------------------------------------ Helfer

def _read(path):
    """Dateiinhalt als String, oder None."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def _read_int(path):
    txt = _read(path)
    if txt is None:
        return None
    try:
        return int(txt.strip())
    except ValueError:
        return None


def _read_float(path):
    txt = _read(path)
    if txt is None:
        return None
    try:
        return float(txt.strip())
    except ValueError:
        return None


def _hwmons():
    """Alle (pfad, name)-Paare unter /sys/class/hwmon."""
    for d in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        name = _read(os.path.join(d, "name"))
        if name:
            yield d, name.strip()


# ------------------------------------------------------------------ CPU

def _cpu_times():
    """(idle, total) aus /proc/stat für die Gesamtauslastung."""
    txt = _read("/proc/stat")
    if not txt:
        return None
    for line in txt.splitlines():
        if line.startswith("cpu "):
            parts = [int(x) for x in line.split()[1:]]
            # user nice system idle iowait irq softirq steal ...
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            total = sum(parts)
            return idle, total
    return None


def cpu_load(prev):
    """CPU-Auslastung in % seit dem letzten Messpunkt (oder None)."""
    cur = _cpu_times()
    if cur is None:
        return None, cur
    if prev is None:
        return None, cur
    d_idle = cur[0] - prev[0]
    d_total = cur[1] - prev[1]
    if d_total <= 0:
        return None, cur
    return round(100.0 * (1.0 - d_idle / d_total), 1), cur


def cpu_temp():
    """CPU-Temperatur in °C (AMD: k10temp/zenpower, sonst coretemp/thermal zones)."""
    # 1) hwmon-Chips bevorworten
    preferred = ("k10temp", "zenpower", "coretemp", "k8temp", "cpu_thermal", "amd-pmc")
    hwmons = list(_hwmons())
    for pname in preferred:
        for d, name in hwmons:
            if name == pname:
                t = _read_int(os.path.join(d, "temp1_input"))
                if t is not None:
                    return round(t / 1000.0, 1)
    # 2) thermal zones als Fallback
    for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        ztype = _read(os.path.join(tz, "type")) or ""
        if any(k in ztype.lower() for k in ("k10", "tctl", "cpu", "zen")):
            t = _read_int(os.path.join(tz, "temp"))
            if t is not None:
                return round(t / 1000.0, 1)
    return None


def cpu_mhz():
    """Durchschnittlicher CPU-Takt in MHz (cpufreq, sonst /proc/cpuinfo)."""
    vals = []
    for f in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq"):
        v = _read_int(f)
        if v is not None and v > 0:
            vals.append(v / 1000.0)  # kHz -> MHz
    if vals:
        return round(sum(vals) / len(vals))
    # Fallback: /proc/cpuinfo "cpu MHz"
    txt = _read("/proc/cpuinfo")
    if txt:
        vals = [float(m) for m in re.findall(r"cpu MHz\s*:\s*([\d.]+)", txt)]
        if vals:
            return round(sum(vals) / len(vals))
    return None


# ------------------------------------------------------------------ GPU

def _gpu_hwmon(card):
    """hwmon-Pfad, der zu dieser Karte gehört (oder erster amdgpu-hwmon)."""
    # card1 zeigt auf .../0000:03:00.0/drm/card1 – der hwmon gehört zum
    # übergeordneten PCI-Gerät, deshalb dessen Pfad vergleichen.
    card_real = os.path.realpath(card)
    if "/drm/" in card_real:
        card_real = card_real.rsplit("/drm/", 1)[0]
    fallback = None
    for d, name in _hwmons():
        if name != "amdgpu":
            continue
        if os.path.realpath(os.path.join(d, "device")) == card_real:
            return d
        if fallback is None:
            fallback = d
    return fallback


def _gpu_choice():
    """Gewünschte GPU („auto“ oder Karten-id) aus ~/.config/sensget/config.json."""
    path = os.path.join(HOME, ".config", "sensget", "config.json")
    txt = _read(path)
    if txt:
        try:
            return (json.loads(txt).get("gpu") or "auto")
        except ValueError:
            pass
    return "auto"


def _gpu_choice_set(choice):
    """Auswahl speichern (Widget-Umschalter / HTTP /gpu?select=…)."""
    cfg_dir = os.path.join(HOME, ".config", "sensget")
    os.makedirs(cfg_dir, exist_ok=True)
    data = {}
    txt = _read(os.path.join(cfg_dir, "config.json"))
    if txt:
        try:
            data = json.loads(txt)
        except ValueError:
            data = {}
    data["gpu"] = choice
    with open(os.path.join(cfg_dir, "config.json"), "w") as fh:
        json.dump(data, fh, indent=2)
    return True


_LSPCI_CACHE = {}


def _lspci_name(slot):
    """Lesbarer Name aus lspci (wird gecacht), sonst None."""
    if not slot:
        return None
    if slot in _LSPCI_CACHE:
        return _LSPCI_CACHE[slot]
    name = None
    if shutil.which("lspci"):
        try:
            run = subprocess.run(["lspci", "-s", slot], capture_output=True,
                                 text=True, timeout=2.0)
            if run.returncode == 0 and run.stdout.strip():
                line = run.stdout.strip().splitlines()[0]
                name = line.split(":", 2)[-1].strip() or None
        except Exception:
            name = None
    _LSPCI_CACHE[slot] = name
    return name


def _label_from_uevent(dev, vendor):
    """Anzeigename: lieber der lspci-Name, sonst PCI-Kennung der Karte."""
    uevent = _read(os.path.join(dev, "uevent")) or ""
    pci_id = None
    for line in uevent.splitlines():
        if line.startswith("PCI_ID="):
            pci_id = line.split("=", 1)[1].strip()
            break
    slot = None
    for line in uevent.splitlines():
        if line.startswith("PCI_SLOT_NAME="):
            slot = line.split("=", 1)[1].strip()
            break
    pretty = _lspci_name(slot)
    if pretty:
        return pretty
    bits = [vendor]
    if pci_id:
        bits.append(pci_id)
    if slot:
        bits.append(slot)
    return " ".join(bits)


def _sysfs_gpu_cards():
    """Alle Grafikkarten unter /sys/class/drm, unabhängig vom Treiber."""
    cards = []
    for dev in sorted(glob.glob("/sys/class/drm/card[0-9]*/device")):
        uevent = _read(os.path.join(dev, "uevent")) or ""
        driver = None
        for line in uevent.splitlines():
            if line.startswith("DRIVER="):
                driver = line.split("=", 1)[1].strip()
                break
        if driver not in ("amdgpu", "i915", "xe", "nouveau"):
            continue
        card_dir = os.path.dirname(dev)
        card_id = os.path.basename(card_dir)            # z. B. „card1“
        vram_total = _read_int(os.path.join(dev, "mem_info_vram_total")) or 0
        cards.append({
            "id": card_id,
            "path": dev,
            "vendor": {"amdgpu": "AMD", "i915": "Intel", "xe": "Intel",
                       "nouveau": "NVIDIA (nouveau)"}.get(driver, driver),
            "driver": driver,
            "name": _label_from_uevent(dev, driver),
            "vram_total_bytes": vram_total,
            "pci_slot": _pci_slot(dev),
        })
    return cards


def _pci_slot(dev):
    """PCI-Slot (z. B. 0000:00:02.0) aus dem uevent der Karte."""
    uevent = _read(os.path.join(dev, "uevent")) or ""
    for line in uevent.splitlines():
        if line.startswith("PCI_SLOT_NAME="):
            return line.split("=", 1)[1].strip()
    return None


_INTEL_FDINFO_PREV = {}   # card_id -> (monotonic, {client: {"eng", "mem"}})


def _intel_fdinfo_clients(pdev):
    """GPU-Zeiten und Shared-Speicher aller lesbaren DRM-Clients.

    Quelle sind die fdinfo-Dateien unter /proc/<pid>/fdinfo.  Das funktioniert
    ohne Root für alle Prozesse des angemeldeten Benutzers (Plasma, Browser,
    Spiele).  Erfasst werden die kumulierten Engine-Zeiten (ns) und der
    belegte Systemspeicher (KiB) je DRM-Client.
    """
    clients = {}
    for procdir in glob.glob("/proc/[0-9]*"):
        pid = os.path.basename(procdir)
        try:
            fds = os.listdir(os.path.join(procdir, "fd"))
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(os.path.join(procdir, "fd", fd))
            except OSError:
                continue
            if not target.startswith("/dev/dri/"):
                continue
            txt = _read(os.path.join(procdir, "fdinfo", fd))
            if not txt or "drm-pdev:" not in txt:
                continue
            fields = {}
            for line in txt.splitlines():
                key, _, val = line.partition(":")
                fields[key.strip()] = val.strip()
            if fields.get("drm-pdev") != pdev:
                continue
            cid = fields.get("drm-client-id")
            if not cid:
                continue
            entry = clients.setdefault(
                (pid, cid), {"eng": {}, "system_kib": 0, "vram_kib": 0})
            for key, val in fields.items():
                if key.startswith("drm-engine-") and val.endswith(" ns"):
                    try:
                        n = int(val.split()[0])
                    except ValueError:
                        continue
                    eng = key[len("drm-engine-"):]
                    entry["eng"][eng] = max(entry["eng"].get(eng, 0), n)
                elif key in ("drm-total-system0", "drm-total-vram0") \
                        and val.endswith(" KiB"):
                    try:
                        n = int(val.split()[0])
                    except ValueError:
                        continue
                    field = ("system_kib" if key.endswith("system0")
                             else "vram_kib")
                    entry[field] = max(entry[field], n)
    return clients


def _intel_load_mem(card):
    """(Last %, Speicher-GiB, Art) einer Intel-GPU aus /proc/*/fdinfo.

    Die Engine-Zeiten werden über alle Clients summiert und auf die
    vergangene Zeit bezogen.  Mehrere Engines können parallel laufen,
    deshalb wird die Summe bei 100 % gedeckelt.  Bevorzugt wird echter
    VRAM (Xe/Arc), sonst der von DRM belegte Systemspeicher (iGPU).
    """
    pdev = card.get("pci_slot")
    if not pdev:
        return None, None, None
    now = time.monotonic()
    cur = _intel_fdinfo_clients(pdev)
    prev = _INTEL_FDINFO_PREV.get(card["id"])
    _INTEL_FDINFO_PREV[card["id"]] = (now, cur)

    system_kib = sum(c["system_kib"] for c in cur.values())
    vram_kib = sum(c["vram_kib"] for c in cur.values())
    if vram_kib:
        mem_gib, mem_kind = round(vram_kib / 1048576.0, 2), "vram"
    else:
        mem_gib, mem_kind = round(system_kib / 1048576.0, 2), "system"
    load = None
    if prev is not None:
        prev_t, prev_clients = prev
        dt = now - prev_t
        if dt > 0.2:
            engines = set()
            for clients in (prev_clients, cur):
                for c in clients.values():
                    engines.update(c["eng"])
            busy = 0.0
            for eng in engines:
                delta_ns = 0
                for key, c in cur.items():
                    old = prev_clients.get(key)
                    v = c["eng"].get(eng, 0)
                    if old is None:
                        # Neuer Client: Zähler nur übernehmen, wenn er
                        # nicht älter als das Messintervall ist.
                        if v <= dt * 1e9:
                            delta_ns += v
                    else:
                        delta = v - old["eng"].get(eng, 0)
                        # Ein Client kann eine Engine nie länger als die
                        # Wanduhr-Zeit belegen; größere Sprünge sind
                        # Zähler-Artefakte (z. B. wiederverwendete Client-IDs).
                        if 0 <= delta <= dt * 1.2e9:
                            delta_ns += delta
                pct = 100.0 * delta_ns / (dt * 1e9)
                busy += min(100.0, max(0.0, pct))
            load = round(min(100.0, busy), 1)
    return load, mem_gib, mem_kind


def _mem_total_gib():
    """Gesamter Arbeitsspeicher in GiB (für die iGPU-„VRAM“-Anzeige)."""
    txt = _read("/proc/meminfo") or ""
    for line in txt.splitlines():
        if line.startswith("MemTotal:"):
            try:
                return round(int(line.split()[1]) / 1048576.0, 2)
            except (IndexError, ValueError):
                break
    return None


def _intel_gpu_temp():
    """iGPU-Temperatur: i915/xe-hwmon, sonst CPU-Package (gleiches Die)."""
    for d, name in _hwmons():
        if name in ("i915", "xe"):
            t = _read_int(os.path.join(d, "temp1_input"))
            if t is not None:
                return round(t / 1000.0, 1)
    for d, name in _hwmons():
        if name in ("coretemp", "cpu_thermal", "k10temp", "zenpower"):
            t = _read_int(os.path.join(d, "temp1_input"))
            if t is not None:
                return round(t / 1000.0, 1)
    for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        ztype = (_read(os.path.join(tz, "type")) or "").lower()
        if "pkg" in ztype or "x86" in ztype:
            t = _read_int(os.path.join(tz, "temp"))
            if t is not None:
                return round(t / 1000.0, 1)
    return None


def _sysfs_gpu_stats(card):
    """Werte einer einzelnen sysfs-Karte (AMD vollständig, Intel teilweise)."""
    dev, driver = card["path"], card["driver"]
    out = {"temp": None, "mhz": None, "mem_mhz": None, "load": None,
           "vram_used": None, "vram_total": None}

    if driver == "amdgpu":
        hw = _gpu_hwmon(os.path.dirname(dev))
        if hw is not None:
            temps = []
            for i in range(1, 4):
                t = _read_int(os.path.join(hw, "temp%d_input") % i)
                if t is not None:
                    temps.append(t / 1000.0)
            if temps:
                out["temp"] = round(max(temps), 1)

        def active_mhz(fname):
            txt = _read(os.path.join(dev, fname))
            if not txt:
                return None
            for line in txt.splitlines():
                if "*" in line:
                    m = re.search(r"(\d+)\s*Mhz", line, re.IGNORECASE)
                    if m:
                        return int(m.group(1))
            return None

        out["mhz"] = active_mhz("pp_dpm_sclk")
        out["mem_mhz"] = active_mhz("pp_dpm_mclk")
        out["load"] = _read_int(os.path.join(dev, "gpu_busy_percent"))
        used = _read_int(os.path.join(dev, "mem_info_vram_used"))
        total = _read_int(os.path.join(dev, "mem_info_vram_total"))
        if used is not None and total:
            out["vram_used"] = round(used / 1073741824.0, 2)
            out["vram_total"] = round(total / 1073741824.0, 2)

    else:
        # Intel (i915/xe): Takt aus sysfs, Last/Shared-Speicher aus fdinfo,
        # Temperatur vom i915-hwmon oder vom CPU-Package (gleiches Die).
        card_dir = os.path.dirname(dev)
        for cand in (os.path.join(card_dir, "gt_act_freq_mhz"),
                     os.path.join(card_dir, "gt_max_freq_mhz")):
            v = _read_int(cand)
            if v:
                out["mhz"] = v
                break
        if out["mhz"] is None:
            for f in sorted(glob.glob(os.path.join(dev, "tile*/gt*/freq*_act_mhz"))):
                v = _read_int(f)
                if v:
                    out["mhz"] = v
                    break
        if driver in ("i915", "xe"):
            out["temp"] = _intel_gpu_temp()
            load, mem_gib, mem_kind = _intel_load_mem(card)
            out["load"] = load
            if mem_gib is not None:
                out["vram_used"] = mem_gib
                if mem_kind == "vram":
                    total = card.get("vram_total_bytes") or 0
                    out["vram_total"] = (round(total / 1073741824.0, 2)
                                         if total else None)
                else:
                    out["vram_total"] = _mem_total_gib()
        else:
            for d, name in _hwmons():
                if name in ("i915", "xe"):
                    t = _read_int(os.path.join(d, "temp1_input"))
                    if t is not None:
                        out["temp"] = round(t / 1000.0, 1)
                        break
    return out


def _nvidia_smi_stats():
    """[Eintrag pro Karte] über nvidia-smi, oder [] wenn nicht vorhanden."""
    if shutil.which("nvidia-smi") is None:
        return []
    try:
        run = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=index,name,utilization.gpu,temperature.gpu,"
             "memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3.0)
    except Exception:
        return []
    if run.returncode != 0:
        return []

    def num(x):
        try:
            return float(x)
        except ValueError:
            return None

    entries = []
    for line in (run.stdout or "").strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            continue
        used, total = num(parts[4]), num(parts[5])
        entries.append({
            "id": "nv" + parts[0],
            "vendor": "NVIDIA",
            "driver": "nvidia",
            "name": parts[1],
            "stats": {
                "temp": num(parts[3]),
                "mhz": None,
                "mem_mhz": None,
                "load": num(parts[2]),
                "vram_used": round(used / 1024.0, 2) if used is not None else None,
                "vram_total": round(total / 1024.0, 2) if total else None,
            },
        })
    return entries


def gpu_stats():
    """Alle Grafikkarten sammeln und die ausgewählte als „gpu“ melden.

    Auswahl: „auto“ = AMD mit dem größten VRAM, sonst NVIDIA, sonst Intel.
    Umschalten: GET /gpu?select=card1 (id aus „gpus“) oder /gpu?select=auto.
    """
    cards = _sysfs_gpu_cards()
    gpus = []
    for card in cards:
        entry = {"id": card["id"], "vendor": card["vendor"],
                 "driver": card["driver"], "name": card["name"],
                 "stats": _sysfs_gpu_stats(card)}
        gpus.append(entry)
    gpus.extend(_nvidia_smi_stats())

    def has_data(entry):
        return any(entry["stats"].get(k) is not None
                   for k in ("temp", "mhz", "load", "vram_used", "vram_total"))

    choice = _gpu_choice()
    chosen = None
    for entry in gpus:
        if entry["id"] == choice:
            chosen = entry
            break
    if chosen is None:
        amd = [g for g in gpus if g["driver"] == "amdgpu"]
        if amd:
            chosen = max(amd, key=lambda g: g["stats"].get("vram_total") or 0)
        else:
            for pref in ("nvidia", "amdgpu", "i915", "xe", "nouveau"):
                for g in gpus:
                    if g["driver"] == pref and has_data(g):
                        chosen = g
                        break
                if chosen:
                    break
            chosen = chosen or (gpus[0] if gpus else None)

    stats = chosen["stats"] if chosen else {
        "temp": None, "mhz": None, "mem_mhz": None, "load": None,
        "vram_used": None, "vram_total": None}
    stats = dict(stats)
    stats["vendor"] = chosen["driver"] if chosen else None
    stats["id"] = chosen["id"] if chosen else None
    stats["name"] = chosen["name"] if chosen else None
    stats["choice"] = choice

    summary = [{"id": g["id"], "name": g["name"], "vendor": g["vendor"],
                "driver": g["driver"],
                "has_data": has_data(g),
                "vram_total": g["stats"].get("vram_total")} for g in gpus]
    return stats, summary


# ------------------------------------------------------------------ RAM

def ram_stats():
    txt = _read("/proc/meminfo")
    if not txt:
        return {"used_gb": None, "total_gb": None, "pct": None}
    info = {}
    for line in txt.splitlines():
        k, _, v = line.partition(":")
        info[k.strip()] = v.strip()
    try:
        total_kb = int(info["MemTotal"].split()[0])
        avail_kb = int(info.get("MemAvailable", "0").split()[0])
    except (KeyError, ValueError, IndexError):
        return {"used_gb": None, "total_gb": None, "pct": None}
    total_gb = total_kb / 1e6
    used_gb = (total_kb - avail_kb) / 1e6
    return {
        "used_gb": round(used_gb, 1),
        "total_gb": round(total_gb, 1),
        "pct": round(100.0 * (total_kb - avail_kb) / total_kb, 1) if total_kb else None,
    }


# ------------------------------------------------------------------ Disk

def _diskstats():
    """{blockdev: ms_doing_io} aus /proc/diskstats."""
    txt = _read("/proc/diskstats")
    if not txt:
        return {}
    out = {}
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) < 14:
            continue
        name = parts[2]
        try:
            out[name] = int(parts[11])  # ms "doing I/O"
        except ValueError:
            continue
    return out


def _nvme_temps():
    """{controller: temp_c} für NVMe-Laufwerke (hwmon name == 'nvme')."""
    out = {}
    for d, name in _hwmons():
        if name.startswith("nvme"):
            t = _read_int(os.path.join(d, "temp1_input"))
            if t is None:
                continue
            # hwmon-Gerät -> NVMe-Controller zuordnen
            try:
                dev = os.path.realpath(os.path.join(d, "device"))
                ctrl = os.path.basename(dev)          # z.B. "nvme0"
                out[ctrl] = round(t / 1000.0, 1)
            except OSError:
                pass
    return out


def _root_disk_usage():
    """Belegter Speicher des Dateisystems auf dem das System läuft (Wurzel)."""
    try:
        st = os.statvfs("/")
    except OSError:
        return None, None, None
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = total - st.f_bfree * st.f_frsize
    if total <= 0:
        return None, None, None
    return (round(used / 1073741824.0, 1), round(total / 1073741824.0, 1),
            round(100.0 * used / total, 1))


def disk_stats(prev_stats, prev_time):
    """Auslastung des beschäftigtesten Laufs + ggf. NVMe-Temperatur."""
    cur = _diskstats()
    result = {"name": None, "busy": None, "temp": None,
              "used_gb": None, "total_gb": None, "pct": None}
    now = time.monotonic()

    if prev_stats and prev_time and now > prev_time:
        dt_ms = (now - prev_time) * 1000.0
        busiest, busy_pct = None, -1.0
        for dev, ms in cur.items():
            if dev not in prev_stats:
                continue
            # Nur reale Laufwerke (nvme*n1, sd*, mmcblk0 ...)
            if not re.match(r"^(nvme\d+n\d+|sd[a-z]+|mmcblk\d+)$", dev):
                continue
            d_ms = ms - prev_stats[dev]
            if d_ms < 0:
                continue
            pct = min(100.0, 100.0 * d_ms / dt_ms)
            if pct > busy_pct:
                busiest, busy_pct = dev, pct
        if busiest:
            result["name"] = busiest
            result["busy"] = round(busy_pct, 1)

    # NVMe-Temperatur für das gemeldete Laufwerk (bzw. erstes NVMe)
    temps = _nvme_temps()
    if temps:
        name = result["name"] or ""
        ctrl = name.split("n")[0] if name.startswith("nvme") else None
        if ctrl and ctrl in temps:
            result["temp"] = temps[ctrl]
        else:
            # Fallback: Controller über /sys/block zuordnen
            for b in sorted(glob.glob("/sys/block/nvme*n1")):
                try:
                    ctrl = os.path.basename(
                        os.path.realpath(os.path.join(b, "device", "device")))
                except OSError:
                    continue
                if ctrl in temps:
                    result["temp"] = temps[ctrl]
                    if not name:
                        result["name"] = os.path.basename(b)
                    break
            else:
                result["temp"] = next(iter(temps.values()))
                if not result["name"]:
                    result["name"] = "nvme"
    used_gb, total_gb, pct = _root_disk_usage()
    result["used_gb"], result["total_gb"], result["pct"] = used_gb, total_gb, pct
    return result, cur, now


# ------------------------------------------------------------------ Netzwerk

def _default_iface():
    """Interface mit Standardroute (aus /proc/net/route)."""
    txt = _read("/proc/net/route")
    if not txt:
        return None
    lines = txt.splitlines()[1:]
    for line in lines:
        parts = line.split()
        if len(parts) >= 8 and parts[1] == "00000000":  # Ziel 0.0.0.0
            iface = parts[0]
            if iface != "lo":
                return iface
    return None


def _net_bytes(iface):
    rx = _read_int("/sys/class/net/%s/statistics/rx_bytes" % iface)
    tx = _read_int("/sys/class/net/%s/statistics/tx_bytes" % iface)
    if rx is None or tx is None:
        return None
    return rx, tx


def net_stats(prev, prev_iface):
    """(down_kbps, up_kbps, iface) seit letztem Messpunkt."""
    iface = prev_iface or _default_iface()
    if iface is None:
        return None, None, None
    cur = _net_bytes(iface)
    result = (None, None, iface)
    if cur and prev:
        now = time.monotonic()
        # Zeitspanne über Aufrufer mitteilen – hier vereinfacht mit POLL_INTERVAL
        dt = POLL_INTERVAL
        d_rx = max(0, cur[0] - prev[0]) / dt / 1024.0
        d_tx = max(0, cur[1] - prev[1]) / dt / 1024.0
        result = (round(d_rx, 1), round(d_tx, 1), iface)
    return result[0], result[1], iface


# ------------------------------------------------------------------ FPS (MangoHud)

_FPS_FILE_RE = re.compile(r".*_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.csv$")


def _latest_mangohud_csv():
    """Neuestes aktives MangoHud-Log-CSV (ohne Summary-Dateien)."""
    dirs = [
        os.path.join(HOME, ".config", "MangoHud", "logs"),
        os.path.join(HOME, ".config", "MangoHud"),
        HOME,
    ]
    candidates = []
    for d in dirs:
        try:
            for f in glob.glob(os.path.join(d, "*.csv")):
                base = os.path.basename(f)
                if base.endswith("_summary.csv"):
                    continue
                if _FPS_FILE_RE.match(base):
                    candidates.append(f)
        except OSError:
            continue
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)


def fps_stats():
    """Aktuelle FPS aus dem MangoHud-Log, oder None wenn kein Spiel läuft."""
    path = _latest_mangohud_csv()
    if path is None:
        return None
    try:
        age = time.time() - os.path.getmtime(path)
    except OSError:
        return None
    if age > FPS_MAX_AGE:
        return None

    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            if size > 8 * 1024 * 1024:  # zu groß: nur Ende lesen
                fh.seek(size - 1024 * 1024)
            data = fh.read().decode("utf-8", "replace")
    except OSError:
        return None

    lines = data.splitlines()
    hdr = None
    for i, line in enumerate(lines):
        if line.startswith("fps,"):
            hdr = i
            break
    if hdr is None:
        return None

    for line in reversed(lines[hdr + 1:]):
        line = line.strip()
        if not line or line.startswith("-"):
            continue
        parts = line.split(",")
        try:
            fps = float(parts[0])
            frametime = float(parts[1]) if len(parts) > 1 else None
        except ValueError:
            continue
        app = os.path.basename(path).split("_")[0]
        return {"fps": round(fps, 1), "frametime": frametime, "app": app}
    return None


# ------------------------------------------------------------------ Hauptschleife

def collect():
    global _snapshot
    prev_cpu, prev_disk, prev_disk_t = None, None, None
    prev_net, prev_net_iface = None, None
    net_hist = collections.deque(maxlen=NET_HISTORY)

    while True:
        now = time.time()
        snap = {"status": "ok", "ts": now}

        try:
            load, prev_cpu = cpu_load(prev_cpu)
            snap["cpu"] = {"temp": cpu_temp(), "mhz": cpu_mhz(), "load": load}
        except Exception:
            snap["cpu"] = {"temp": None, "mhz": None, "load": None}

        try:
            snap["gpu"], snap["gpus"] = gpu_stats()
        except Exception:
            snap["gpu"] = {"temp": None, "mhz": None, "load": None,
                          "vram_used": None, "vram_total": None}
            snap["gpus"] = []

        try:
            snap["ram"] = ram_stats()
        except Exception:
            snap["ram"] = {"used_gb": None, "total_gb": None, "pct": None}

        try:
            d, prev_disk, prev_disk_t = disk_stats(prev_disk, prev_disk_t)
            snap["disk"] = d
        except Exception:
            snap["disk"] = {"name": None, "busy": None, "temp": None,
                            "used_gb": None, "total_gb": None, "pct": None}

        try:
            down, up, prev_net_iface = net_stats(prev_net, prev_net_iface)
            prev_net = _net_bytes(prev_net_iface) if prev_net_iface else None
            net_hist.append([down, up])
            snap["net"] = {"iface": prev_net_iface, "down_kbps": down, "up_kbps": up,
                           "history": list(net_hist)}
        except Exception:
            net_hist.append([None, None])
            snap["net"] = {"iface": None, "down_kbps": None, "up_kbps": None,
                           "history": list(net_hist)}

        try:
            snap["fps"] = fps_stats()
        except Exception:
            snap["fps"] = None

        with _snapshot_lock:
            _snapshot = snap

        # Kopie für Fehlersuche: ~/.cache/sensget/stats.json
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            tmp = CACHE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(snap, fh)
            os.replace(tmp, CACHE_FILE)
        except OSError:
            pass

        time.sleep(POLL_INTERVAL)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/stats.json", "/stats", "/"):
            with _snapshot_lock:
                body = json.dumps(_snapshot).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                pass
        else:
            self.send_error(404)

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def do_POST(self):
        """GPU-Auswahl umschalten: POST /gpu?select=card1 (oder select=auto)."""
        path = self.path.split("?")[0]
        if path != "/gpu":
            self.send_error(404)
            return
        query = urllib.parse.urlparse(self.path).query
        choice = (urllib.parse.parse_qs(query).get("select") or ["auto"])[0]
        known = [c["id"] for c in _sysfs_gpu_cards()]
        known += [e["id"] for e in _nvidia_smi_stats()]
        if choice != "auto" and choice not in known:
            self._json({"status": "unknown", "available": known}, 400)
            return
        _gpu_choice_set(choice)
        self._json({"status": "ok", "choice": choice, "available": known})

    def log_message(self, *args):
        pass  # nichts protokollieren


def main():
    t = threading.Thread(target=collect, daemon=True)
    t.start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("sensget-Daemon läuft auf http://%s:%d/stats.json" % (HOST, PORT))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()