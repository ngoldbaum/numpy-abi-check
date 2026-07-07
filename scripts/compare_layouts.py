#!/usr/bin/env python3
"""Compare two npy_layout_table executables and verify the layout invariant
that NumPy's opaque-PyObject (abi3t) ABI relies on.

The first executable must be a with-head build (mode "with-head" or
"fake-ft32-head" -- NumPy's own view of the structs); the second must be the
abi3t headerless build (an abi3t extension's view).  For every struct the
following must hold:

  * each member's offset relative to the first fields-region member is
    identical in both builds,
  * the fields-region size matches (unless the struct opted out because it
    ends in a flexible array member),
  * the headerless struct requires no more than 8-byte alignment (NumPy's
    padding guarantee), and
  * the fields region starts at a multiple of the headerless alignment.

Exit codes: 0 pass, 1 layout mismatch, 2 usage/internal error,
77 skipped (meson SKIP: compiled against Python < 3.15, where the abi3t
target does not exist and NumPy intentionally applies no padding).
"""
import argparse
import json
import subprocess
import sys

SKIP = 77
ABI3T_MIN_HEX = 0x030F0000


def run_table(exe):
    out = subprocess.run([exe], check=True, capture_output=True, text=True)
    return json.loads(out.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("with_head_exe",
                        help="layout table built with the object head "
                             "(with-head or fake-ft32-head mode)")
    parser.add_argument("headerless_exe",
                        help="layout table built with -DPy_TARGET_ABI3T")
    args = parser.parse_args()

    internal = run_table(args.with_head_exe)
    ext = run_table(args.headerless_exe)

    if internal["mode"] not in ("with-head", "fake-ft32-head"):
        print(f"error: {args.with_head_exe} reports mode "
              f"'{internal['mode']}', expected a with-head build")
        return 2
    if ext["mode"] != "abi3t-headerless":
        print(f"error: {args.headerless_exe} reports mode '{ext['mode']}', "
              f"expected an abi3t-headerless build")
        return 2
    if min(internal["py_version_hex"], ext["py_version_hex"]) < ABI3T_MIN_HEX:
        print("SKIP: compiled against Python < 3.15; the abi3t target does "
              "not exist there and NumPy applies no opaque-ABI padding, so "
              "the invariant is not expected to hold")
        return SKIP

    if internal["structs"].keys() != ext["structs"].keys():
        print("error: the two builds list different structs; "
              "were they built from the same npy_layout_members.inc?")
        return 2

    print(f"# with-head build:  mode={internal['mode']}, "
          f"py=0x{internal['py_version_hex']:08x}, "
          f"pointer_size={internal['pointer_size']}")
    print(f"# headerless build: mode={ext['mode']}, "
          f"py=0x{ext['py_version_hex']:08x}, "
          f"pointer_size={ext['pointer_size']}\n")

    failures = 0
    for name, ext_s in ext["structs"].items():
        ours = internal["structs"][name]
        if ours["members"].keys() != ext_s["members"].keys():
            print(f"error: member lists for {name} differ between builds")
            return 2
        members = list(ext_s["members"])
        first = members[0]
        base = ours["members"][first]

        struct_failed = False

        def fail(msg):
            nonlocal failures, struct_failed
            if not struct_failed:
                print(f"FAIL {name} (fields region at +{base} with head, "
                      f"headerless alignment {ext_s['align']})")
                struct_failed = True
            print(f"     {msg}")
            failures += 1

        for m in members:
            rel_internal = ours["members"][m] - base
            rel_ext = ext_s["members"][m]
            if rel_internal != rel_ext:
                fail(f".{m}: numpy-internal offset {rel_internal} != "
                     f"abi3t-extension offset {rel_ext}")

        if ext_s["cmp_size"]:
            size_internal = ours["size"] - base
            if size_internal != ext_s["size"]:
                fail(f"sizeof: numpy-internal fields region {size_internal} "
                     f"!= abi3t {ext_s['size']}")

        if ext_s["align"] > 8:
            fail(f"headerless alignment {ext_s['align']} > 8 (breaks NumPy's "
                 f"<= 8-byte padding assumption)")

        if base % ext_s["align"] != 0:
            fail(f"fields region starts at {base}, not a multiple of the "
                 f"headerless struct alignment {ext_s['align']}")

        if not struct_failed:
            print(f"ok   {name} ({len(members)} members, fields at +{base}, "
                  f"align {ext_s['align']})")

    print(f"\n{'FAILED' if failures else 'PASSED'}: "
          f"{failures} layout mismatch(es)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
