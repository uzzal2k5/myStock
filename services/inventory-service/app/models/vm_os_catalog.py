"""Operating systems offered in the VM "OS name" picker.

Each tenant manages its own list (``vm_os_options`` table, edited from the Settings page).
Until a tenant saves a list, these defaults are offered. They are display choices only:
``os_name`` stays free text so the UI's "Other" option can record anything.
"""

from __future__ import annotations

DEFAULT_VM_OS_OPTIONS: tuple[str, ...] = (
    "Oracle Enterprise Linux 9.x",
    "Oracle Enterprise Linux 8.x",
    "Red Hat Enterprise Linux 9.x",
    "Red Hat Enterprise Linux 8.x",
    "Rocky Linux 9.x",
    "AlmaLinux 9.x",
    "Ubuntu Server 24.04 LTS",
    "Ubuntu Server 22.04 LTS",
    "Debian 12",
    "SUSE Linux Enterprise Server 15",
    "Windows Server 2026",
    "Windows Server 2025",
    "Windows Server 2022",
    "Windows Server 2019",
    "Windows 11 Pro",
    "Windows 10 Pro",
)

MAX_OS_OPTIONS = 200
MAX_OS_NAME_LENGTH = 255


def normalise_os_options(names: list[str]) -> list[str]:
    """Trim, drop blanks and case-insensitive duplicates, keeping the given order."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in names:
        name = " ".join(str(raw).split())
        if not name:
            continue
        if len(name) > MAX_OS_NAME_LENGTH:
            raise ValueError(f"OS name longer than {MAX_OS_NAME_LENGTH} characters: '{name[:40]}…'")
        if name.casefold() in seen:
            continue
        seen.add(name.casefold())
        out.append(name)
    if len(out) > MAX_OS_OPTIONS:
        raise ValueError(f"At most {MAX_OS_OPTIONS} operating systems can be listed")
    return out
