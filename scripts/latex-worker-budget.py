#!/usr/bin/env python3
"""Conservative opt-in full-logical-CPU worker budget for Linux."""
import sys
from pathlib import Path

MIB = 1024 * 1024


def budget(cpus, available, reserve=1024*MIB, per_worker=512*MIB):
    if min(cpus, per_worker) < 1 or min(available, reserve) < 0:
        raise ValueError("Invalid worker budget inputs")
    return max(1, min(cpus, (max(0, available-reserve))//per_worker))


def memory_available():
    with Path("/proc/meminfo").open() as stream:
        host = next(int(line.split()[1])*1024 for line in stream if line.startswith("MemAvailable:"))
    # cgroup v2 may impose a tighter limit. Inspect the current hierarchy,
    # including parent limits; unavailable data only reduces to host budget.
    cgroup = Path("/sys/fs/cgroup")
    try:
        relative = next(line.split(":",2)[2] for line in Path("/proc/self/cgroup").read_text().splitlines()
                        if line.startswith("0::"))
        current = (cgroup / relative.lstrip("/")).resolve()
        if not current.is_relative_to(cgroup.resolve()):
            return host
        for directory in (current, *current.parents):
            if not directory.is_relative_to(cgroup.resolve()):
                break
            limit, used = (directory/name for name in ("memory.max","memory.current"))
            if limit.is_file() and used.is_file():
                value = limit.read_text().strip()
                if value != "max":
                    host = min(host, max(0,int(value)-int(used.read_text())))
    except (OSError,ValueError,StopIteration):
        # If the cgroup data cannot be interpreted, avoid aggressive parallelism.
        return min(host, 2*1024*MIB)
    return host


if __name__=="__main__":
    try:
        print(budget(int(sys.argv[1]), memory_available()))
    except (OSError,ValueError,StopIteration,IndexError):
        print(1)
