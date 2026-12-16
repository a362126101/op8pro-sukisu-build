#!/usr/bin/env python3
"""
[a13fix 8] Repair power_supply uevent attribute rendering.

Root cause (r4 900E, pstore: __pi_strlen <- dev_uevent <- power_supply_changed_work):
  include/linux/power_supply.h defines enum power_supply_property with the OPLUS
  private block UNCONDITIONALLY (its "//#ifdef OPLUS_FEATURE_CHG_BASIC" is
  commented out), while drivers/power/supply/power_supply_sysfs.c wraps the same
  block of power_supply_attrs[] in a real "#ifdef OPLUS_FEATURE_CHG_BASIC".
  Our build disables every OPLUS_FEATURE_* macro, so the attribute table loses
  ~50 entries: every power_supply_attrs[psp] lookup is shifted and properties
  with psp >= ARRAY_SIZE() read past the array.  kstruprdup() then calls
  strlen() on a garbage attr->attr.name -> NULL deref -> panic at boot.

Fix:
  1. Make the attribute table unconditional (same condition as the enum).
  2. Harden power_supply_show_property(): bounded text-array lookup, NULL
     strval guard -> return -ENODATA instead of passing NULL to sprintf().
  3. Harden power_supply_uevent(): skip out-of-range/NULL attributes and
     skip any property that fails to render ("cut the bad rendering").
"""
import re
import sys

PATH = sys.argv[1] if len(sys.argv) > 1 else "device_kernel/drivers/power/supply/power_supply_sysfs.c"

with open(PATH, newline="") as f:
    s = f.read()
orig_len = len(s)

# ---------------------------------------------------------------- 1. guards
start = s.index("static struct device_attribute power_supply_attrs[] = {")
end = s.index("\n};", start) + len("\n};")
block = s[start:end]
lines = block.splitlines(keepends=True)

stack = []          # ("strip" | "keep", ...)
out = []
stripped = 0
for line in lines:
    t = line.strip()
    # The build's "Fix broken Kconfig symlinks" step rewrites every
    # "#ifdef OPLUS_FEATURE_*" into "#if 0" before we get here, so accept
    # both the pristine and the rewritten form of the guard.
    if t.startswith("#ifdef OPLUS_FEATURE_CHG_BASIC") or \
       t.startswith("#ifndef OPLUS_FEATURE_CHG_BASIC") or t == "#if 0":
        stack.append("strip")
        stripped += 1
        continue
    if t.startswith("#if"):
        stack.append("keep")
        out.append(line)
        continue
    if t.startswith("#endif"):
        if stack and stack[-1] == "strip":
            stack.pop()
            continue
        if stack:
            stack.pop()
        out.append(line)
        continue
    out.append(line)
if stack:
    raise SystemExit("[a13fix] unbalanced #ifdef in power_supply_attrs[]: %r" % stack)
s = s[:start] + "".join(out) + s[end:]
print("[a13fix] removed %d OPLUS_FEATURE_CHG_BASIC guards from power_supply_attrs[]" % stripped)
assert stripped == 3, "expected 3 OPLUS_FEATURE_CHG_BASIC guard pairs"

# --------------------------------------------------- 2. bounded text helper
HELPER = """
/* [a13fix] Bounded text lookup.  The vendor tables are shorter than some
 * values the charger driver can report; indexing past the end used to hand
 * sprintf() a NULL pointer and crash in strlen() from the uevent worker. */
static ssize_t psy_show_text(char *buf, const char * const *text,
			     size_t n, int v)
{
	if (v < 0 || v >= (int)n || !text[v])
		return -ENODATA;
	return sprintf(buf, "%s\\n", text[v]);
}

"""
assert "psy_show_text" not in s
anchor = "static ssize_t power_supply_show_property(struct device *dev,"
s = s.replace(anchor, HELPER + anchor, 1)

# Replace every "ret = sprintf(buf, \"%s\\n\", <array>[value.intval]);"
pat = re.compile(r'ret = sprintf\(buf, "%s\\n",\s*(power_supply_[a-z_]+_text|power_supply_usbc_pr_text|power_supply_typec_src_rp_text)\[value\.intval\]\);')
def repl(m):
    arr = m.group(1)
    return "ret = psy_show_text(buf, %s, ARRAY_SIZE(%s), value.intval);" % (arr, arr)
s, n_text = pat.subn(repl, s)
print("[a13fix] bounded %d text-array property renderings" % n_text)
assert n_text == 11, "expected 11 text renderings, got %d" % n_text

# strval may be NULL when a driver does not fill string properties
old = '\t\tret = sprintf(buf, "%s\\n", value.strval);'
assert s.count(old) == 1
s = s.replace(old, '\t\tif (!value.strval)\n\t\t\treturn -ENODATA;\n' + old, 1)
print("[a13fix] guarded NULL strval")

# --------------------------------------------------- 3. uevent-side cutting
old = "\t\tattr = &power_supply_attrs[psy->desc->properties[j]];\n"
assert s.count(old) == 1
new = ("\t\t/* [a13fix] cut rendering of properties outside the attribute table */\n"
       "\t\tif (psy->desc->properties[j] >= ARRAY_SIZE(power_supply_attrs))\n"
       "\t\t\tcontinue;\n"
       + old +
       "\t\tif (!attr->attr.name)\n"
       "\t\t\tcontinue;\n")
s = s.replace(old, new, 1)

old = "\t\tif (ret < 0)\n\t\t\tgoto out;\n"
assert s.count(old) == 1
s = s.replace(old, "\t\t/* [a13fix] skip unreadable property instead of aborting uevent */\n\t\tif (ret < 0)\n\t\t\tcontinue;\n", 1)
print("[a13fix] power_supply_uevent: bounds check + skip bad properties")

# kstruprdup() must never be handed a NULL name
old = "\tustr = ret = kmalloc(strlen(str) + 1, gfp);\n"
assert s.count(old) == 1
s = s.replace(old, "\tif (!str)\n\t\treturn NULL;\n\n" + old, 1)
print("[a13fix] kstruprdup(): NULL guard")

with open(PATH, "w", newline="") as f:
    f.write(s)
print("[a13fix] %s: %d -> %d bytes" % (PATH, orig_len, len(s)))
