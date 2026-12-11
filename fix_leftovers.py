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
    # (a) the "must be non-zero" if condition
    pat1 = re.compile(
        r'#if 0\s*\n'
        r'\s*!pdata->ftrace_size && !pdata->pmsg_size\s*&& !pdata->device_info_size\)\) \{\s*\n'
        r'#endif[^\n]*\n')
    s = pat1.sub('\t\t\t!pdata->ftrace_size && !pdata->pmsg_size)) {\n', s)
    # (b) dump_mem_sz expression: sed cut the trailing "- ...device_info_size;"
    pat2 = re.compile(
        r'dump_mem_sz = cxt->size - cxt->console_size - cxt->ftrace_size\s*\n'
        r'#if 0\s*\n'
        r'\s*- cxt->pmsg_size\s*- cxt->device_info_size;\s*\n'
        r'#endif[^\n]*\n')
    s = pat2.sub('\tdump_mem_sz = cxt->size - cxt->console_size - cxt->ftrace_size\n'
                 '\t\t\t- cxt->pmsg_size;\n', s)
    return s


edit("fs/pstore/ram.c", f_ram)


# 3b) kernel/exit.c: OOS12 leaves is_critial_process() call inside a guard that
#     was commented out with "//". With OPLUS macros disabled the symbol is gone.
#     Remove the whole debug block (it only prints on "critical svc" exit).
def f_exit(s):
    pat = re.compile(
        r'\s*//#ifdef OPLUS_BUG_STABILITY\s*\n'
        r'\s*if \(is_critial_process\(tsk\)\) \{\s*\n'
        r'\s*printk\("critical svc[^;]*;\s*\n'
        r'\s*\}\s*\n'
        r'\s*//#endif[^\n]*\n')
    return pat.sub('\n', s)


edit("kernel/exit.c", f_exit)


# 4) fs/proc/meminfo.c includes a private OPLUS header unconditionally.
os.makedirs("include/linux/healthinfo", exist_ok=True)
hp = "include/linux/healthinfo/ion.h"
if not os.path.exists(hp) or os.path.getsize(hp) == 0:
    with open(hp, "w") as f:
        f.write("/* auto stub: private OPLUS healthinfo header not published */\n"
                "#ifndef _LINUX_HEALTHINFO_ION_H\n#define _LINUX_HEALTHINFO_ION_H\n"
                "static inline unsigned long ion_total(void) { return 0; }\n#endif\n")
    print("++ created", hp)


# 5) Broken .c symlinks were turned into DIRECTORIES by the earlier symlink-fix
#    step (compiler: "error reading '<file>.c'"). Replace any such directory with
#    an empty C stub file. Then drop the Makefile object entries that reference
#    these private OPLUS implementations, so no unresolved symbols appear.
BROKEN_C = [
    "drivers/misc/oem_qmi_client.c",
    "drivers/misc/oplus_rf_cable_monitor.c",
    "drivers/misc/sim_detect.c",
    "drivers/staging/android/ion/oplus_ion_boost_pool.c",
    "fs/proc/task_cpustats.c",
    "lib/memleak_debug_stackdepot.c",
    "mm/multi_freearea.c",
    "mm/process_mm_reclaim.c",
    "mm/process_mm_reclaim_weak.c",
    "mm/reserve_area.c",
    "mm/vm_anti_fragment.c",
]
for c in BROKEN_C:
    if os.path.isdir(c):
        # remove the auto-created Makefile inside, then the dir itself
        mk = os.path.join(c, "Makefile")
        if os.path.exists(mk):
            os.remove(mk)
        try:
            os.rmdir(c)
        except OSError:
            continue
    if not os.path.exists(c):
        with open(c, "w") as f:
            f.write("/* auto stub: private OPLUS source not published */\n")
        print("++ created empty C stub", c)

# 5b) Remove Makefile object lines that pull in the private OPLUS sources above.
def strip_objs(s, needles):
    out = []
    for line in s.splitlines(True):
        if any(n in line for n in needles) and (
                'obj-' in line or '-y ' in line or '-y\t' in line):
            continue
        out.append(line)
    return ''.join(out)

edit("fs/proc/Makefile", lambda s: strip_objs(s, ["task_cpustats.o"]))
edit("mm/Makefile", lambda s: strip_objs(
    s, ["process_mm_reclaim.o", "process_mm_reclaim_weak.o",
        "multi_freearea.o", "reserve_area.o", "vm_anti_fragment.o"]))


# 6) kernel/sched/fair.c: OOS12 leaves an OPLUS tracepoint call unguarded.
#    With SCHED_ASSIST macros disabled its symbols vanish; no-op the call.
def f_fair(s):
    pat = re.compile(
        r'\ttrace_sched_cpu_sel\(p,\s*\n'
        r'.*?\n'  # non-greedy across the argument lines
        r'\t\t\tstart_cpu\);',
        re.S)
    s2 = pat.sub('\t/* trace_sched_cpu_sel disabled: OPLUS private tracepoint */', s, count=1)
    return s2


edit("kernel/sched/fair.c", f_fair)
