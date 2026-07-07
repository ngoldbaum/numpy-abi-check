/*
 * Emit the compile-time layout (offsetof/sizeof/_Alignof) of every NumPy
 * public-API struct listed in npy_layout_members.inc as JSON on stdout.
 *
 * The same source is compiled in three modes (see meson.build):
 *
 *   (no extra defines)        "with-head": the layout NumPy itself and every
 *                             regular (non-stable-ABI) extension compiles,
 *                             with the real PyObject_HEAD present.
 *
 *   -DPy_TARGET_ABI3T=...     "abi3t-headerless": the layout an abi3t
 *                             stable-ABI extension compiles.  NumPy's
 *                             headers drop PyObject_HEAD from the *_fields
 *                             structs in this mode and route access through
 *                             the _Py*_GET_ITEM_DATA API-table functions.
 *
 *   -DFAKE_FT32_HEAD          "fake-ft32-head": with-head layout, but with
 *                             the object header replaced by a 20-byte,
 *                             alignment-1 blob.  This reproduces the
 *                             defining property of the 32-bit free-threaded
 *                             CPython object header (sizeof(PyObject) == 20,
 *                             not a multiple of 8) on any host, so 64-bit
 *                             machines can exercise the configuration where
 *                             layout bugs of this class actually manifest.
 *                             The program only evaluates offsetof/sizeof;
 *                             no Python objects are ever created.
 *
 * The invariant under test: for each struct, member offsets relative to the
 * first fields-region member (and the fields-region size and alignment)
 * must be identical between a with-head build and the abi3t headerless
 * build, because both views describe the same object in memory.
 */
#include <Python.h>
#include <numpy/numpyconfig.h>

#ifndef NPY_2_5_API_VERSION
#error "numpy-abi-check requires NumPy >= 2.5 headers (opaque PyObject ABI support)"
#endif

#if defined(Py_TARGET_ABI3T) && defined(FAKE_FT32_HEAD)
#error "Py_TARGET_ABI3T and FAKE_FT32_HEAD are mutually exclusive modes"
#endif

#ifdef FAKE_FT32_HEAD
    #undef PyObject_HEAD
    #define PyObject_HEAD char _npy_fake_head[20];
    /* 32-bit free-threaded PyVarObject: 20-byte head + 4-byte ob_size. */
    #undef PyObject_VAR_HEAD
    #define PyObject_VAR_HEAD char _npy_fake_var_head[24];
#endif

#include <numpy/ndarraytypes.h>
#include <numpy/ufuncobject.h>

#include <stddef.h>
#include <stdio.h>

int main(void)
{
#if defined(Py_TARGET_ABI3T)
    const char *mode = "abi3t-headerless";
#elif defined(FAKE_FT32_HEAD)
    const char *mode = "fake-ft32-head";
#else
    const char *mode = "with-head";
#endif
    printf("{\"mode\": \"%s\", \"py_version_hex\": %lu, "
           "\"npy_feature_version\": %lu, \"pointer_size\": %zu, "
           "\"structs\": {",
           mode, (unsigned long)PY_VERSION_HEX,
           (unsigned long)NPY_FEATURE_VERSION, sizeof(void *));

    int first_struct = 1;
#define STRUCT_BEGIN(S, CMP_SIZE)                                          \
    {                                                                      \
        if (!first_struct) printf(", ");                                   \
        first_struct = 0;                                                  \
        printf("\"%s\": {\"size\": %zu, \"align\": %zu, "                  \
               "\"cmp_size\": %d, \"members\": {",                         \
               #S, sizeof(S), _Alignof(S), CMP_SIZE);                      \
        int first_member = 1;
#define MEMBER(S, M)                                                       \
        if (!first_member) printf(", ");                                   \
        first_member = 0;                                                  \
        printf("\"%s\": %zu", #M, offsetof(S, M));
#define STRUCT_END(S)                                                      \
        printf("}}");                                                      \
    }

#include "npy_layout_members.inc"

#undef STRUCT_BEGIN
#undef MEMBER
#undef STRUCT_END

    printf("}}\n");
    return 0;
}
