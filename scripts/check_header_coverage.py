#!/usr/bin/env python3
"""Exhaustiveness check: every struct in the public NumPy headers whose layout
involves a Python object head must be either

  (a) covered by the abi3t layout check (listed in npy_layout_members.inc), or
  (b) provably not visible to abi3t extensions: defined only under
      `#ifndef Py_TARGET_ABI3T` / `#ifndef Py_LIMITED_API` /
      `NPY_INTERNAL_BUILD`, or in the 1.x-compat branch that abi3t's
      NPY_TARGET_VERSION >= 2.5 requirement rules out.

A struct counts as "object-layout" if its body contains PyObject_HEAD or
PyObject_VAR_HEAD (conditionally or not), or if it embeds another
object-layout struct by value (e.g. PyArray_StringDTypeObject embedding
PyArray_Descr_fields).

A new head-containing struct that is neither checked nor gated fails this
test, forcing the author to add it to the layout check or gate it out of
abi3t.  The parser is a deliberately simple line-based scanner tuned to the
style of NumPy's public headers.

Exit codes: 0 pass, 1 coverage problem(s), 2 usage error.
"""
import argparse
import re
import sys
from pathlib import Path

HEAD_MARKERS = ("PyObject_HEAD", "PyObject_VAR_HEAD")
# CPython object structs that make a struct head-carrying when embedded
CPYTHON_OBJECT_TYPES = {
    "PyObject", "PyVarObject", "PyHeapTypeObject", "PyTypeObject",
    "PyUnicodeObject", "PyBytesObject", "PyLongObject", "PyFloatObject",
}

COND_RE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)")
TYPEDEF_OPEN_RE = re.compile(r"^\s*typedef\s+struct(\s+\w+)?\s*\{")
STRUCT_OPEN_RE = re.compile(r"^\s*struct\s+(\w+)\s*\{")
CLOSE_RE = re.compile(r"^\s*\}\s*(\w+)?\s*;")
MEMBER_RE = re.compile(
    r"^\s*(?:struct\s+)?([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*(\[[^\]]*\])?\s*;")


def parse_checked_list(inc_path):
    checked = set()
    for line in Path(inc_path).read_text().splitlines():
        m = re.match(r"\s*STRUCT_BEGIN\((\w+)\s*,", line)
        if m:
            checked.add(m.group(1))
    return checked


def cond_excludes_abi3t(directive, expr, in_else):
    """Does this conditional (or its #else branch) exclude abi3t builds?"""
    expr = expr.strip()
    if not in_else:
        if directive == "ifndef" and expr in ("Py_TARGET_ABI3T",
                                              "Py_LIMITED_API"):
            return True
        if directive == "if" and re.search(
                r"!\s*defined\s*\(\s*(Py_TARGET_ABI3T|Py_LIMITED_API)\s*\)",
                expr):
            return True
        if directive in ("if", "ifdef") and "NPY_INTERNAL_BUILD" in expr:
            return True
        # Only defined while building numpy itself (e.g. the internal
        # PyBoolScalarObject definition in the generated __multiarray_api.h)
        if directive in ("if", "ifdef") and (
                "_MULTIARRAYMODULE" in expr or "_UMATHMODULE" in expr):
            return True
    else:
        # The #else of a >=2.0 feature check is the 1.x-only branch;
        # abi3t requires NPY_TARGET_VERSION >= 2.5 (numpyconfig.h #error).
        if directive == "if" and "NPY_FEATURE_VERSION" in expr \
                and "NPY_2_0_API_VERSION" in expr:
            return True
        # #else of "#ifdef Py_TARGET_ABI3T" is the non-abi3t branch
        if directive == "ifdef" and expr == "Py_TARGET_ABI3T":
            return True
    return False


def scan_file(path, object_type_names):
    """Yield a dict for each struct definition with object-head layout."""
    results = []
    cond_stack = []  # list of [directive, expr, in_else]
    struct = None

    for lineno, line in enumerate(path.read_text().splitlines(), 1):
        mcond = COND_RE.match(line)
        if mcond:
            directive, rest = mcond.group(1), mcond.group(2)
            if directive in ("if", "ifdef", "ifndef"):
                cond_stack.append([directive, rest, False])
            elif directive in ("else", "elif"):
                if cond_stack:
                    cond_stack[-1][2] = True
                    if directive == "elif":
                        cond_stack[-1][1] += " || " + rest
            elif directive == "endif":
                if cond_stack:
                    cond_stack.pop()
            if struct is not None and directive in ("ifndef", "if") \
                    and "Py_TARGET_ABI3T" in rest:
                struct["saw_abi3t_cond_inside"] = True
            continue

        topen = TYPEDEF_OPEN_RE.match(line) or STRUCT_OPEN_RE.match(line)
        if topen and struct is None:
            struct = {
                "file": path.name, "line": lineno,
                "tag": (topen.group(1) or "").strip(),
                "head": None,          # None | "unconditional" | "conditional"
                "embeds": [],
                "saw_abi3t_cond_inside": False,
                "outer_conds": [tuple(c) for c in cond_stack],
            }
            continue

        if struct is not None:
            mclose = CLOSE_RE.match(line)
            if mclose:
                struct["name"] = mclose.group(1) or struct["tag"]
                if struct["head"] or struct["embeds"]:
                    results.append(struct)
                struct = None
                continue
            if any(marker in line for marker in HEAD_MARKERS) \
                    and not line.strip().startswith(("/*", "*", "//")):
                struct["head"] = ("conditional"
                                  if struct["saw_abi3t_cond_inside"]
                                  else "unconditional")
            mmem = MEMBER_RE.match(line)
            if mmem and mmem.group(1) in object_type_names:
                struct["embeds"].append(mmem.group(1))

    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("members_inc",
                        help="path to npy_layout_members.inc (the checked "
                             "struct list)")
    parser.add_argument("include_dirs", nargs="+",
                        help="NumPy header directories to scan recursively")
    args = parser.parse_args()

    checked = parse_checked_list(args.members_inc)
    if not checked:
        print(f"error: no STRUCT_BEGIN entries found in {args.members_inc}")
        return 2

    headers = []
    for d in args.include_dirs:
        headers.extend(sorted(Path(d).rglob("*.h")))
    if not headers:
        print(f"error: no headers found under {args.include_dirs}")
        return 2

    # Pass 1: collect names of structs that carry an object head themselves,
    # so by-value embedding of them (e.g. PyArray_Descr_fields inside
    # PyArray_StringDTypeObject) is treated as head-carrying too.
    object_type_names = set(CPYTHON_OBJECT_TYPES)
    for header in headers:
        for s in scan_file(header, set()):
            if s["head"]:
                object_type_names.add(s["name"])
                if s["tag"]:
                    object_type_names.add(s["tag"])

    failures, seen_checked = [], set()
    for header in headers:
        for s in scan_file(header, object_type_names):
            name = s["name"]
            where = f"{s['file']}:{s['line']}"
            excluded = any(
                cond_excludes_abi3t(d, e, in_else)
                for (d, e, in_else) in s["outer_conds"])

            if name in checked:
                seen_checked.add(name)
                if s["head"] == "unconditional" and not excluded:
                    failures.append(
                        f"{where}: {name} is layout-checked but its object "
                        f"head is not conditional on Py_TARGET_ABI3T")
                continue

            if excluded:
                continue  # not visible to abi3t builds; nothing to check

            if s["head"] == "conditional":
                failures.append(
                    f"{where}: {name} adapts to Py_TARGET_ABI3T but is not "
                    f"in the layout check list -- add it to "
                    f"npy_layout_members.inc")
            elif s["head"] == "unconditional":
                failures.append(
                    f"{where}: {name} has an unconditional object head and "
                    f"is visible to abi3t builds -- gate it out with "
                    f"#ifndef Py_TARGET_ABI3T or give it the _fields "
                    f"treatment and add it to the layout check")
            elif s["embeds"]:
                failures.append(
                    f"{where}: {name} embeds object-layout struct(s) "
                    f"{s['embeds']} by value and is visible to abi3t builds "
                    f"-- add it to npy_layout_members.inc or gate it out")

    for name in sorted(checked - seen_checked):
        failures.append(
            f"layout check list is stale: {name} not found in any header")

    if failures:
        print(f"FAILED: {len(failures)} coverage problem(s)")
        for f in failures:
            print(f"  {f}")
        return 1
    print(f"PASSED: all object-layout structs in {len(headers)} headers are "
          f"either layout-checked ({len(seen_checked)}) or gated out of "
          f"abi3t")
    return 0


if __name__ == "__main__":
    sys.exit(main())
