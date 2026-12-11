#!/usr/bin/env python3
"""Repair OOS12 (instantnoodlep / sm8250) source leftovers after disabling all OPLUS feature macros."""
import os
import re

ROOT = os.environ.get("GITHUB_WORKSPACE", ".")
KD = os.path.join(ROOT, "device_kernel")
os.chdir(KD)


def edit(path, fn):
    if not os.path.exists(path):
        print("!! missing", path)
        return
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        s = f.read()
    s2 = fn(s)
    if s2 != s:
        with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(s2)
        print("++ patched", path)
    else:
        print("-- no change", path)


# 1) printk.c: the OPLUS boot-mode console skip has no guard in this source.
#    With OPLUS macros disabled its symbols vanish; make the condition constant false.
def f_printk(s):
    pat = re.compile(
        r'\(printk_disable_uart \|\|\s*\n'
        r'\s*get_boot_mode\(\) == MSM_BOOT_MODE__FACTORY \|\|\s*\n'
        r'\s*get_boot_mode\(\) == MSM_BOOT_MODE__RF \|\|\s*\n'
        r'\s*get_boot_mode\(\) == MSM_BOOT_MODE__WLAN\)')
    return pat.sub('0', s)


edit("kernel/printk/printk.c", f_printk)


# 2) vmscan.c: direct_vm_swappiness is defined only under OPLUS_FEATURE_ZRAM_OPT,
#    but consumed unconditionally inside CONFIG_HYBRIDSWAP_SWAPD. Always define it,
#    and add the missing proc_fs.h include for proc_create().
def f_vmscan(s):
    if '#include <linux/proc_fs.h>' not in s:
        s = s.replace('#include <linux/mm.h>\n',
                      '#include <linux/mm.h>\n#include <linux/proc_fs.h>\n', 1)
    s = s.replace(
        '#if defined(OPLUS_FEATURE_ZRAM_OPT) && defined(CONFIG_OPLUS_ZRAM_OPT)\n'
        '/*\n * Direct reclaim swappiness',
        '#if 1\n/*\n * Direct reclaim swappiness', 1)
    return s


edit("mm/vmscan.c", f_vmscan)


# 3) pstore/ram.c: the global "#ifdef OPLUS_FEATURE_* -> #if 0" sed cut the
#    closing ")){" of a cross-line if. Restore a valid, self-contained condition.
def f_ram(s):
    pat = re.compile(
        r'#if 0\s*\n'
        r'\s*!pdata->ftrace_size && !pdata->pmsg_size\s*&& !pdata->device_info_size\)\) \{\s*\n'
        r'#endif[^\n]*\n')
    return pat.sub('\t\t\t!pdata->ftrace_size && !pdata->pmsg_size)) {\n', s)


edit("fs/pstore/ram.c", f_ram)


# 4) fs/proc/meminfo.c includes a private OPLUS header unconditionally.
os.makedirs("include/linux/healthinfo", exist_ok=True)
hp = "include/linux/healthinfo/ion.h"
if not os.path.exists(hp) or os.path.getsize(hp) == 0:
    with open(hp, "w") as f:
        f.write("/* auto stub: private OPLUS healthinfo header not published */\n"
                "#ifndef _LINUX_HEALTHINFO_ION_H\n#define _LINUX_HEALTHINFO_ION_H\n"
                "static inline unsigned long ion_total(void) { return 0; }\n#endif\n")
    print("++ created", hp)
