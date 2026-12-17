#!/usr/bin/env python3
"""
A13 fix 10 (ROOT CAUSE of late-init 900E):
The OnePlusOSS open tree ships fs/erofs as a dangling symlink. The build's
symlink-fix step turns it into an EMPTY dir, so despite CONFIG_EROFS_FS=y the
erofs driver is NOT compiled into the kernel. OxygenOS 13.1 mounts /system,
/vendor, /product (dynamic partitions) as EROFS, so the kernel cannot mount
userspace -> init never starts -> watchdog bite -> 900E, with no panic stack.

Additionally, fs/Makefile gates erofs behind CONFIG_OPLUS_FEATURE_EROFS, which
the earlier bulk "CONFIG_*OPLUS* y->n" sed wrongly turns off.

This script:
  1. extracts the complete, matching 4.19 sm8250 erofs driver from erofs_src.tar.gz
     into device_kernel/fs/erofs/ (overwriting the empty stub dir), and
  2. restores CONFIG_OPLUS_FEATURE_EROFS=y in defconfig so fs/Makefile links it.
No other driver/config is touched.
"""
import os, sys, tarfile

ROOT = os.getcwd()
KDIR = os.path.join(ROOT, "device_kernel")
EROFSDIR = os.path.join(KDIR, "fs", "erofs")
TAR = os.path.join(ROOT, "erofs_src.tar.gz")
DEFCONFIG = os.path.join(KDIR, "arch", "arm64", "configs", "vendor", "kona-perf_defconfig")

if not os.path.isfile(TAR):
    raise SystemExit("[fix10] FATAL: erofs_src.tar.gz not found at " + TAR)

# 1. (re)create fs/erofs from the bundled source. The symlink-fix step may have
#    replaced the symlink with an empty dir containing a stub Kconfig/Makefile;
#    extract over it so the real files win.
if os.path.islink(EROFSDIR):
    os.unlink(EROFSDIR)
os.makedirs(EROFSDIR, exist_ok=True)
with tarfile.open(TAR, "r:gz") as tf:
    tf.extractall(EROFSDIR)
files = []
for dp, dn, fn in os.walk(EROFSDIR):
    for f in fn:
        files.append(os.path.relpath(os.path.join(dp, f), EROFSDIR))
assert "Makefile" in files and "super.c" in files and "Kconfig" in files, files
print("[fix10] restored fs/erofs: %d files" % len(files))

# 2. Restore CONFIG_OPLUS_FEATURE_EROFS=y (fs/Makefile gate). The bulk OPLUS sed
#    earlier set it to =n; upstream config has it =y.
if os.path.isfile(DEFCONFIG):
    s = open(DEFCONFIG).read()
    before = s
    # cover both "=n" and "# CONFIG_... is not set" forms produced by various seds
    s = s.replace("CONFIG_OPLUS_FEATURE_EROFS=n", "CONFIG_OPLUS_FEATURE_EROFS=y")
    s = s.replace("# CONFIG_OPLUS_FEATURE_EROFS is not set", "CONFIG_OPLUS_FEATURE_EROFS=y")
    if "CONFIG_OPLUS_FEATURE_EROFS" not in s:
        s += "\nCONFIG_OPLUS_FEATURE_EROFS=y\n"
    open(DEFCONFIG, "w").write(s)
    changed = (s != before)
    print("[fix10] defconfig OPLUS_FEATURE_EROFS: %s" % ("restored to =y" if changed else "already =y"))
else:
    print("[fix10] WARN: defconfig not found at " + DEFCONFIG)

print("[fix10] erofs driver will now be built into the kernel")
