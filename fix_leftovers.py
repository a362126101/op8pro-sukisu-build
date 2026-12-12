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
import shutil as _shutil
for c in BROKEN_C:
    # Force this path to be a regular empty C file. [fix2] may have turned the
    # broken symlink into a (possibly non-empty) directory; rmdir() would fail
    # on such a dir, so use rmtree. Also handle any leftover symlink.
    if os.path.islink(c):
        os.unlink(c)
    if os.path.isdir(c):
        _shutil.rmtree(c, ignore_errors=True)
    if not os.path.isfile(c):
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


# 7) kernel/sysctl.c: two_hundred (and direct_vm_swappiness) are defined only
#    under OPLUS_FEATURE_ZRAM_OPT, but referenced unconditionally in the
#    vm_swappiness_threshold sysctl table. Force that definition block active.
def f_sysctl(s):
    s = s.replace(
        '#if defined(OPLUS_FEATURE_ZRAM_OPT) && defined(CONFIG_OPLUS_ZRAM_OPT)\n'
        'extern int direct_vm_swappiness;',
        '#if 1\n/* forced active: OPLUS_FEATURE_ZRAM_OPT disabled */\n'
        'extern int direct_vm_swappiness;', 1)
    return s


edit("kernel/sysctl.c", f_sysctl)


# 8) Generic private-header stub generator. The OOS12 tree has many source files
#    that #include private OPLUS headers which were never published. Disabling the
#    macros does not remove these includes, so the compiler dies with
#    "fatal error: <...oplus...>.h: file not found". For every such include that
#    has no matching header anywhere in the tree, drop in an empty stub. Empty
#    stubs are safe here: any real use of their symbols is behind OPLUS macros
#    that we have already disabled.
def stub_missing_private_headers():
    inc_re = re.compile(r'^\s*#include\s+[<"]([^>"]+)[>"]')
    # collect every header path that physically exists in the tree
    existing = set()
    for dirpath, _, files in os.walk("."):
        for fn in files:
            if fn.endswith(".h"):
                rel = os.path.relpath(os.path.join(dirpath, fn), ".")
                existing.add(rel.replace(os.sep, "/"))
                existing.add(fn)
    # scan C/H sources for includes that look private and are missing
    missing = set()
    priv_markers = ("oplus", "oem", "soc/oplus", "healthinfo")
    for dirpath, _, files in os.walk("."):
        # skip our own generated stubs and build artifacts
        for fn in files:
            if not fn.endswith((".c", ".h")):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                with open(fp, encoding="utf-8", errors="surrogateescape") as f:
                    for line in f:
                        m = inc_re.match(line)
                        if not m:
                            continue
                        h = m.group(1)
                        low = h.lower()
                        if not any(k in low for k in priv_markers):
                            continue
                        # only treat as present if the full path matches a real
                        # header under include/ (basename match is too loose:
                        # qcom/boot_mode.h would shadow soc/oplus/system/boot_mode.h)
                        if ("include/" + h) in existing or h in existing:
                            continue
                        missing.add(h)
            except OSError:
                pass
    made = 0
    for h in sorted(missing):
        target = os.path.join("include", h)
        d = os.path.dirname(target)
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            continue
        if os.path.exists(target):
            continue
        guard = "STUB_" + re.sub(r'[^A-Za-z0-9]', '_', h).upper()
        try:
            with open(target, "w") as f:
                f.write("/* auto stub: private OPLUS header not published */\n"
                        f"#ifndef {guard}\n#define {guard}\n#endif\n")
            made += 1
            print("++ stub header", h)
        except OSError:
            pass
    print(f"++ private header stubs created: {made}")


stub_missing_private_headers()


# 9) SukiSU's kernel_includes.h unconditionally includes <linux/static_call.h>,
#    but this 4.19.157 source tree has no such header. It is only included (no
#    static_call symbols are used), so an empty stub is sufficient.
sc = "include/linux/static_call.h"
if not os.path.exists(sc):
    with open(sc, "w") as f:
        f.write("/* auto stub: 4.19 source has no static_call.h; SukiSU only includes it */\n"
                "#ifndef _LINUX_STATIC_CALL_H\n#define _LINUX_STATIC_CALL_H\n#endif\n")
    print("++ created", sc)


# 10) net/Makefile pulls in the private OPLUS netfilter hook module via a
#     Makefile variable (OPLUS_FEATURE_WIFI_LUCKYMONEY=1) that is always set.
#     That module depends on OPLUS-private nf_conn.oplus_app_uid fields which
#     no longer exist once macros are disabled. Drop the obj-y entry entirely.
edit("net/Makefile", lambda s: ''.join(
    line for line in s.splitlines(True)
    if not ('oplus_nf_hooks' in line and 'obj-' in line)))


# 11) SukiSU builtin branch has two 4.19 compatibility bugs in files cloned into
#     KernelSU/kernel/ (cloned by setup.sh before this script runs):
#     (a) kpm.c uses the new 2-arg access_ok(), but 4.19 arm64 has a 3-arg macro.
#     (b) sulog/event.c line ~143 uses bare strncpy_from_user_nofault() which does
#         not exist on 4.19; siblings already use SukiSU's ksu_strncpy_from_user_nofault.
def f_kpm(s):
    return s.replace('access_ok(u64_to_user_ptr(cmd.result_code), sizeof(result))',
                     'access_ok(VERIFY_WRITE, u64_to_user_ptr(cmd.result_code), sizeof(result))')


def f_event(s):
    # Only patch the bare call (line ~143); leave the already-prefixed
    # ksu_strncpy_from_user_nofault calls (lines ~81, ~258) untouched.
    return re.sub(r'(?<!ksu_)(?<!__)\bstrncpy_from_user_nofault\(arg,',
                  'ksu_strncpy_from_user_nofault(arg,', s)


edit("KernelSU/kernel/extension/kpm/kpm.c", f_kpm)
edit("KernelSU/kernel/sulog/event.c", f_event)


# 12) The generic stub generator made soc/oplus/system/oplus_project.h empty,
#     but drivers/nfc/oplus_nfc/oplus_nfc.c calls get_project() from it.
#     Provide inline definitions for the common OPLUS project helpers so both
#     compile and link succeed (all real users are behind disabled macros).
proj_h = "include/soc/oplus/system/oplus_project.h"
os.makedirs(os.path.dirname(proj_h), exist_ok=True)
with open(proj_h, "w") as f:
    f.write("/* auto stub: private OPLUS project header not published */\n"
            "#ifndef SOC_OPLUS_SYSTEM_OPLUS_PROJECT_H\n"
            "#define SOC_OPLUS_SYSTEM_OPLUS_PROJECT_H\n"
            "#include <linux/types.h>\n"
            "static inline int get_project(void) { return 0; }\n"
            "static inline int get_platform(void) { return 0; }\n"
            "static inline bool is_project(const char *p) { (void)p; return false; }\n"
            "static inline int get_eng_version(void) { return 0; }\n"
            "static inline bool oplus_daily_build(void) { return false; }\n"
            "#define AGING 0x7F\n"
            "#define HIGH_TEMP_AGING 0x7E\n"
            "#define PREVERSION 0x7D\n"
            "#endif\n")
print("++ enriched", proj_h)


# 12b) soc/oplus/system/oplus_mm_kevent_fb.h was stubbed empty by the generic
#      generator, but subsys-pil-tz.c calls oplus_kevent_fb_str(). Provide inline
#      no-op definitions and the FB_* sensor constants it passes.
kevent_h = "include/soc/oplus/system/oplus_mm_kevent_fb.h"
os.makedirs(os.path.dirname(kevent_h), exist_ok=True)
with open(kevent_h, "w") as f:
    f.write("/* auto stub: private OPLUS kevent header not published */\n"
            "#ifndef SOC_OPLUS_SYSTEM_OPLUS_MM_KEVENT_FB_H\n"
            "#define SOC_OPLUS_SYSTEM_OPLUS_MM_KEVENT_FB_H\n"
            "#define FB_SENSOR 0\n"
            "#define FB_SENSOR_ID_CRASH 0\n"
            "static inline void oplus_kevent_fb_str(int a, int b, const char *c)\n"
            "{ (void)a; (void)b; (void)c; }\n"
            "#endif\n")
print("++ enriched", kevent_h)


# 13) kernel/irq/cpuhotplug.c: an OPLUS debug log condition references private
#     get_eng_version()/oplus_daily_build()/AGING. It only guards a ratelimited
#     pr_info, so make it constant false.
def f_cpuhotplug(s):
    return s.replace(
        'if (affinity_broken && (get_eng_version() == AGING || oplus_daily_build())) {',
        'if (affinity_broken && 0) { /* OPLUS debug disabled */')


edit("kernel/irq/cpuhotplug.c", f_cpuhotplug)


# 14) include/linux/input/qpnp-power-on.h defines PON_RESTART_REASON_NORMAL and
#     friends inside #ifdef OPLUS_BUG_STABILITY, but msm-poweroff.c uses them
#     unconditionally. These are plain enum constants (no private symbols), so
#     force the guard active to restore them.
def f_pon(s):
    return s.replace('#ifdef OPLUS_BUG_STABILITY\n/* Add for oplus boot mode*/',
                     '#if 1 /* OPLUS_BUG_STABILITY forced */\n/* Add for oplus boot mode*/', 1)


edit("include/linux/input/qpnp-power-on.h", f_pon)


# 15) include/linux/mmzone.h: NR_IONCACHE_PAGES is inside
#     #ifdef OPLUS_FEATURE_HEALTHINFO (globally sed'd to "#if 0" on cloud),
#     but ion_system_heap.c uses it in global_zone_page_state(). The enum item
#     is harmless (just a counter slot), so force that block active. Handle
#     both the original and the already-sed'd form.
def f_mmzone(s):
    s = re.sub(
        r'(#if 0|#ifdef OPLUS_FEATURE_HEALTHINFO)(\s*\n\s*NR_IONCACHE_PAGES,)',
        r'#if 1 /* NR_IONCACHE_PAGES forced */\2', s)
    return s


edit("include/linux/mmzone.h", f_mmzone)


# 16) drivers/usb/pd/policy_engine.c: pd_lobal is defined inside
#     #ifdef OPLUS_FEATURE_CHG_BASIC (sed'd to "#if 0") but used unconditionally
#     by typec_is_otg_mode() and friends. Force that guard active.
def f_pd(s):
    return re.sub(
        r'#if 0(\s*\n\s*struct usbpd \*pd_lobal;)',
        r'#if 1 /* pd_lobal forced */\1', s)


edit("drivers/usb/pd/policy_engine.c", f_pd)


# 17) drivers/soc/qcom/subsys-pil-tz.c: oplus_kevent_fb_str() call sits inside a
#     //-commented-out #ifdef block (OOS12 source bug), so it is a bare call to
#     a private symbol. Stub include paths did not resolve for this file; no-op
#     the call directly.
def f_pil(s):
    return s.replace(
        'oplus_kevent_fb_str(FB_SENSOR, FB_SENSOR_ID_CRASH, reason);',
        '/* oplus_kevent_fb_str disabled: OPLUS private */')


edit("drivers/soc/qcom/subsys-pil-tz.c", f_pil)


# 18) drivers/soc/qcom/subsystem_restart.c: private variables (delay_panic,
#     direct_panic), oem_is_fulldump extern, op_restart_modem() definition and a
#     get_eng_version() check all sit inside #ifdef OPLUS_BUG_STABILITY, but are
#     used/built unconditionally. These blocks are benign; force them active.
def f_subsys(s):
    return s.replace('#ifdef OPLUS_BUG_STABILITY', '#if 1 /* OPLUS_BUG_STABILITY */')


edit("drivers/soc/qcom/subsystem_restart.c", f_subsys)


# 19) drivers/soc/qcom/socinfo.c: OPLUS_ARCH_EXTENDS (sed'd to "#if 0") wraps a
#     big if/else-if/else{ chain whose closing brace sits AFTER #endif. When the
#     block is disabled, that stray '}' closes the function early and err_path
#     label ends up at top level -> syntax errors. Drop the whole disabled block
#     so only the generic strlcat + closing brace remain.
def f_socinfo(s):
    # Anchor on the block that does "ret = strlcat(msm_soc_str, cpu_of_id_19125"
    # (the msm_read_hardware_id one), not the earlier return-only block.
    # Anchor on the unique "goto err_path;" just before this block so we don't
    # swallow the earlier return-only OPLUS_ARCH_EXTENDS block / function header.
    pat = re.compile(
        r'(goto err_path;\s*\n)'
        r'(#if 0|#ifdef OPLUS_ARCH_EXTENDS)\s*\n'
        r'\s*if\(\(get_project\(\) == 19125\).*?'
        r'#endif[^\n]*\n'
        r'\s*ret = strlcat\(msm_soc_str, cpu_of_id\[socinfo->v0_1.id\]\.soc_id_string,\s*\n'
        r'\s*sizeof\(msm_soc_str\)\);\s*\n'
        r'\s*\}\s*\n',
        re.S)
    # Keep the generic strlcat but drop the now-orphan closing brace of else{.
    return pat.sub(
        lambda m: m.group(1) +
        '\t\tret = strlcat(msm_soc_str, cpu_of_id[socinfo->v0_1.id].soc_id_string,\n'
        '\t\t\t\t\tsizeof(msm_soc_str));\n', s, count=1)


edit("drivers/soc/qcom/socinfo.c", f_socinfo)


# 20) drivers/soc/qcom/fsa4480-i2c.c: unconditional #include "dsi/dsi_display.h"
#     (an OPLUS-coupled private header) plus get_main_display() usage. The DP
#     detection only toggles a private "oplus,dp-support-customized" branch;
#     disable it by dropping the include and forcing oplus_dp_support false.
def f_fsa(s):
    s = s.replace('#include "dsi/dsi_display.h"\n', '')
    s = s.replace(
        '\tstruct dsi_display *display = get_main_display();\n'
        '\tstruct dsi_parser_utils *utils = &display->panel->utils;\n'
        '\tbool oplus_dp_support = utils->read_bool(utils->data, "oplus,dp-support-customized");',
        '\tbool oplus_dp_support = false; /* OPLUS DP detect disabled */')
    return s


edit("drivers/soc/qcom/fsa4480-i2c.c", f_fsa)


# 21) Link stage: many OPLUS private symbols are referenced but their defining
#     translation units were dropped (macros disabled / broken symlinks). Provide
#     global no-op definitions in one stub file and build it into drivers/.
#     AArch64 C calling convention passes integer args in x0-x7, so "long"
#     parameters accept any of these calls; C linking matches by symbol name.
stub_c = "drivers/oplus_link_stub.c"
with open(stub_c, "w") as f:
    f.write("""/* auto stub: OPLUS private symbols whose providers are not published. */
#include <linux/types.h>
/* variables (array size only needs to be large enough; extern users use []) */
int cpu_idle_pc_state[256];
int kswapd_threads = 0;
/* no-op functions (return 0 / false) */
long oplus_invoke_syscall(long a, long b, long c, long d) { return 0; }
bool is_fulldump_enable(void) { return false; }
long oplus_exec_block(long a) { return 0; }
long oplus_mount_block(long a, long b) { return 0; }
long msm_drm_register_client(long a) { return 0; }
long msm_drm_unregister_client(long a) { return 0; }
long kevent_send_to_user(long a) { return 0; }
long oplus_wpc_set_wrx_en_value(long a) { return 0; }
long smblib_write(long a, long b, long c) { return 0; }
long smblib_read(long a, long b, long c) { return 0; }
long smblib_masked_write(long a, long b, long c, long d) { return 0; }
""")
print("++ created", stub_c)

# add obj-y to drivers/Makefile (once)
edit("drivers/Makefile", lambda s: s if 'oplus_link_stub.o' in s
     else s + '\n# auto: OPLUS private symbol link stubs\nobj-y += oplus_link_stub.o\n')


# 22) vmlinux link stage: SukiSU marks global flags with __read_mostly, but the
#     sucompat hook injected into fs/open.c, fs/stat.c and fs/exec.c only sees a
#     plain "extern bool" declaration. On this 4.19 arm64 OOS tree ld then fails:
#       relocation truncated to fit: R_AARCH64_LDST32_ABS_LO12_NC against
#       symbol `ksu_su_compat_enabled' defined in .data..read_mostly
#     __read_mostly is only a cache-layout hint. Drop it from every KernelSU
#     source so definitions match the plain extern declarations, and no other
#     private flag can trigger the same failure in a later link.
def strip_kernelsu_read_mostly():
    total = 0
    for dirpath, _, files in os.walk(".", followlinks=False):
        low = dirpath.lower()
        if "kernelsu" not in low and "sukisu" not in low:
            continue
        for fn in files:
            if not fn.endswith((".c", ".h")):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                with open(fp, encoding="utf-8", errors="surrogateescape") as f:
                    s = f.read()
                if "__read_mostly" not in s:
                    continue
                s2 = re.sub(r"[ \t]+__read_mostly\b", "", s)
                if s2 != s:
                    with open(fp, "w", encoding="utf-8", errors="surrogateescape") as f:
                        f.write(s2)
                    total += 1
                    print("++ stripped __read_mostly", fp)
            except OSError:
                pass
    # Also cover the (usual) case where KernelSU/kernel is reached through a
    # differently named folder; the walk above already covers it by name, but
    # make the primary definition explicit so a regression is obvious.
    primary = "KernelSU/kernel/feature/sucompat.c"
    if os.path.isfile(primary):
        with open(primary, encoding="utf-8", errors="surrogateescape") as f:
            body = f.read()
        if "__read_mostly" in body:
            with open(primary, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(re.sub(r"[ \t]+__read_mostly\b", "", body))
            print("++ stripped __read_mostly (primary)", primary)
    print(f"++ KernelSU __read_mostly files stripped: {total}")


strip_kernelsu_read_mostly()

