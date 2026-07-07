project(
  'numpy-abi-check',
  'c',
  version: '0.1.0',
  license: 'BSD-3-Clause',
  meson_version: '>=1.2.0',
  default_options: ['c_std=c11'],
)

fs = import('fs')
py = import('python').find_installation(get_option('python'))

py_include = py.get_path('include')

numpy_probe = run_command(
  py,
  ['-c', 'import numpy; print(numpy.get_include()); print(numpy.__version__)'],
  check: false,
)
if numpy_probe.returncode() != 0
  error(
    'Could not import numpy under "@0@". Install numpy into that '
    .format(py.full_path()) +
    'environment first (e.g. `pip install numpy`).\n' + numpy_probe.stderr()
  )
endif
numpy_include_dir = numpy_probe.stdout().split('\n')[0].strip()
numpy_version = numpy_probe.stdout().split('\n')[1].strip()

# The generated headers (__multiarray_api.h etc.) only exist in a real
# installation; numpy must be installed via e.g. `pip install`.
if not fs.exists(numpy_include_dir / 'numpy' / '__multiarray_api.h')
  error(
    'NumPy headers at "@0@" are incomplete '.format(numpy_include_dir) +
    '(missing the generated numpy/__multiarray_api.h). numpy-abi-check ' +
    'needs numpy installed via e.g. `pip install numpy` (or, for a ' +
    'checkout, `pip install /path/to/numpy`).'
  )
endif

message('Python headers: ' + py_include)
message('NumPy @0@ headers: @1@'.format(numpy_version, numpy_include_dir))

inc_args = ['-I' + py_include, '-I' + numpy_include_dir]

common_c_args = inc_args + [
  '-DNPY_NO_DEPRECATED_API=NPY_1_21_API_VERSION',
  '-DNPY_TARGET_VERSION=' + get_option('npy_target_version'),
]

table_src = files('src/npy_layout_table.c')

# NumPy's own view of the structs (object head present), the view an abi3t
# stable-ABI extension gets (headerless *_fields structs), and the with-head
# view under a simulated 32-bit free-threaded object header (20 bytes).
exe_with_head = executable(
  'npy_layout_table_with_head',
  table_src,
  c_args: common_c_args,
)
exe_abi3t = executable(
  'npy_layout_table_abi3t',
  table_src,
  c_args: common_c_args + ['-DPy_TARGET_ABI3T=0x030F0000'],
)
exe_ft32sim = executable(
  'npy_layout_table_ft32sim',
  table_src,
  c_args: common_c_args + ['-DFAKE_FT32_HEAD'],
)

compare_script = files('scripts/compare_layouts.py')
coverage_script = files('scripts/check_header_coverage.py')
members_inc = files('src/npy_layout_members.inc')

# Real object head vs abi3t view. On 64-bit builds this passes trivially
# (sizeof(PyObject) is a multiple of 8); on a real 32-bit free-threaded
# interpreter it is the true end-to-end check. Skips on Python < 3.15.
test(
  'layout-real-head-vs-abi3t',
  py,
  args: [compare_script, exe_with_head, exe_abi3t],
  suite: 'layout',
)

# Simulated 32-bit free-threaded head vs abi3t view: exercises the only
# configuration whose object header size is not a multiple of 8, without
# needing 32-bit free-threaded hardware or CI runners.
test(
  'layout-ft32-simulated-head-vs-abi3t',
  py,
  args: [compare_script, exe_ft32sim, exe_abi3t],
  suite: 'layout',
)

# Header exhaustiveness: no object-layout struct may be visible to abi3t
# builds without being in the layout-check list.
test(
  'header-coverage',
  py,
  args: [coverage_script, members_inc, numpy_include_dir],
  suite: 'coverage',
)
