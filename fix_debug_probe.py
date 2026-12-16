#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fix 9 -- DEBUG PROBE ONLY. No driver behaviour change.
Goal: make the next early-boot crash actually persist a full panic/OOPS
stack in pstore instead of being wiped by the hardware watchdog bite.

Changes to defconfig:
  1. CONFIG_QCOM_FORCE_WDOG_BITE_ON_PANIC=y  -> not set
       (panic no longer instantly resets the SoC before pstore notifier runs)
  2. CONFIG_PANIC_TIMEOUT=-1                 -> 30
       (reboot 30s after panic: enough time for pstore to flush, then reboot)
  3. append CONFIG_PSTORE_DMESG=y
       (dump the full dmesg ring buffer to /sys/fs/pstore/dmesg-ramoops-*)
  4. append CONFIG_DEBUG_BUGVERBOSE=y
       (richer OOPS/call-trace lines)

Kernel cmdline (applied locally when building the boot image, not here):
  ignore_loglevel loglevel=8  -> all kernel messages reach console/ramoops
"""
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "device_kernel/arch/arm64/configs/vendor/kona-perf_defconfig"
s = open(path, encoding="utf-8", errors="replace").read()
orig = s

# 1. stop the instant hardware watchdog bite on panic
s = s.replace("CONFIG_QCOM_FORCE_WDOG_BITE_ON_PANIC=y",
              "# CONFIG_QCOM_FORCE_WDOG_BITE_ON_PANIC is not set")

# 2. give pstore time to flush, then reboot
s = s.replace("CONFIG_PANIC_TIMEOUT=-1", "CONFIG_PANIC_TIMEOUT=30")

# 3/4. append missing debug configs (idempotent)
for line in ("CONFIG_PSTORE_DMESG=y", "CONFIG_DEBUG_BUGVERBOSE=y"):
    if line not in s:
        if not s.endswith("\n"):
            s += "\n"
        s += "# --- fix 9 debug probe ---\n" + line + "\n"

open(path, "w", encoding="utf-8", newline="").write(s)

assert "CONFIG_QCOM_FORCE_WDOG_BITE_ON_PANIC=y" not in s
assert "CONFIG_PANIC_TIMEOUT=30" in s
assert "CONFIG_PSTORE_DMESG=y" in s
assert "CONFIG_DEBUG_BUGVERBOSE=y" in s
print("[fix9] defconfig debug probe applied: %d -> %d bytes" % (len(orig), len(s)))
