"""Local hardware detection and conservative setup recommendations."""
import ctypes
import json
import os
import platform
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


GIB = 1024 ** 3


def mac_sysctl(name, value):
    size = ctypes.c_size_t(ctypes.sizeof(value))
    sysctl = ctypes.CDLL(None).sysctlbyname
    if sysctl(name, ctypes.byref(value), ctypes.byref(size), None, 0) == 0:
        return value.value
    return None


def linux_memory(field):
    with Path("/proc/meminfo").open() as stream:
        return next(int(line.split()[1]) * 1024 for line in stream if line.startswith(field + ":"))


class WindowsMemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
        *[(name, ctypes.c_uint64) for name in (
            "total_physical", "available_physical", "total_page_file", "available_page_file",
            "total_virtual", "available_virtual", "available_extended_virtual",
        )],
    ]


def physical_memory(system):
    try:
        if system == "Darwin":
            return mac_sysctl(b"hw.memsize", ctypes.c_uint64())
        if system == "Windows":
            memory_kib = ctypes.c_ulonglong()
            if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(memory_kib)):
                return memory_kib.value * 1024
        if system == "Linux":
            return linux_memory("MemTotal")
    except (AttributeError, OSError, ValueError, StopIteration):
        pass
    return None


@lru_cache(maxsize=1)
def mac_chip():
    try:
        result = subprocess.run(
            ["/usr/sbin/system_profiler", "-json", "SPHardwareDataType", "SPDisplaysDataType"],
            capture_output=True, check=True, timeout=3,
        )
        profile = json.loads(result.stdout)
        cpu = next(iter(profile.get("SPHardwareDataType", [])), {})
        displays = profile.get("SPDisplaysDataType", [])
        gpu = next(iter(displays), {})
        metal_values = {item.get("spdisplays_metal") for item in displays}
        if "spdisplays_supported" in metal_values:
            metal = True
        elif metal_values == {"spdisplays_unsupported"}:
            metal = False
        else:
            metal = None
        return {"cpu_model": cpu.get("chip_type") or cpu.get("cpu_type"),
                "gpu_model": gpu.get("sppci_model") or gpu.get("_name"), "metal_supported": metal}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def detect_hardware():
    system = platform.system()
    return {
        "system": system,
        "architecture": platform.machine(),
        "logical_cpus": os.cpu_count(),
        "memory_bytes": physical_memory(system),
        **(mac_chip() if system == "Darwin" else {"cpu_model": platform.processor() or None}),
    }


def memory_state(system):
    try:
        if system == "Darwin":
            level = mac_sysctl(b"kern.memorystatus_vm_pressure_level", ctypes.c_int())
            return {"memory_pressure": {1: "normal", 2: "warning", 4: "critical"}.get(level)}
        if system == "Linux":
            return {"available_memory_bytes": linux_memory("MemAvailable")}
        if system == "Windows":
            status = WindowsMemoryStatus(length=ctypes.sizeof(WindowsMemoryStatus))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return {"available_memory_bytes": status.available_physical}
    except (AttributeError, OSError, ValueError, StopIteration):
        pass
    return {}


def recommendation_limits(hardware, data_path):
    system = hardware["system"]
    state = memory_state(system)
    if system == "Darwin":
        system_volume = Path("/System/Volumes/Data")
        if not system_volume.is_dir():
            system_volume = Path("/")
    elif system == "Windows":
        system_volume = Path(os.environ.get("SystemDrive", "C:") + os.sep)
    else:
        system_volume = Path("/")
    try:
        return {**state, "system_disk_free_bytes": shutil.disk_usage(system_volume).free,
                "shares_system_disk": data_path.stat().st_dev == system_volume.stat().st_dev}
    except OSError:
        return state
