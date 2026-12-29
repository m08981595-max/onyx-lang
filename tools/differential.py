#!/usr/bin/env python3
"""Differential comparison: ONYX vs CPython (milestone 0, first slice).

Milestone 0 rule: any program ONYX accepts must produce exactly the same
output as CPython, or be rejected explicitly with a message. A program that
runs in both but prints something different is a SILENT DIFFERENCE and fails
this tool (exit 1). Runtime errors are classified separately: they are loud,
not silent, but still listed so they cannot hide.

Contracts: `requires X` becomes `assert X` for CPython; `ensures X` becomes
an assert on the returned value (injected before each `return` in the same
function). This is a test harness transform, not language semantics.

Usage: python3 tools/differential.py [--json]
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ONYX_PY = os.path.join(ROOT, "onyx.py")

# Each case: (name, source). Sources must be valid in the supported subset
# or deliberately probe a known boundary. Expected results are NOT written
# here: CPython is the reference, computed live.
CASES = [
    # --- the plan's table cases ---
    ("plan_append_param_len", """
def add(xs: list[int], v: int) -> int:
    xs.append(v)
    return len(xs)
xs = [1, 2]
print(add(xs, 3))
print(len(xs))
"""),
    ("plan_len_arabic", 'print(len("مرحبا"))\n'),
    ("plan_print_float_1_0", "print(1.0)\n"),
    ("plan_print_true", "print(True)\n"),
    ("plan_neg_mod_floordiv", "print(-7 % 2)\nprint(-7 // 2)\n"),
    ("plan_big_int_2_53", "print(2**53 + 1)\n"),
    # --- additional supported-subset cases ---
    ("arith_precedence", "print(2 + 3 * 4)\nprint((2 + 3) * 4)\nprint(17 // 5)\nprint(17 % 5)\n"),
    ("float_division", "print(7 / 2)\nprint(1 / 4)\n"),
    ("float_repr_third", "print(1 / 3)\n"),
    ("bool_compare_print", "print(1 < 2)\nprint(3 == 3)\n"),
    ("fstring", 'name = "Abdullah"\nscore = 95\nprint(f"{name}: {score}")\n'),
    ("fib_recursion", """
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)
print(fib(15))
"""),
    ("contracts_ok", """
def withdraw(balance: int, amount: int) -> int:
    requires amount > 0
    requires amount <= balance
    ensures result == balance - amount
    return balance - amount
print(withdraw(250, 70))
"""),
    ("list_local_append", """
xs = [1, 2]
xs.append(3)
print(len(xs))
print(xs[0] + xs[2])
"""),
    ("list_alias_assign", """
xs = [1, 2]
ys = xs
ys.append(3)
print(len(xs))
print(len(ys))
"""),
    ("for_range_sum", """
total = 0
for i in range(1, 101):
    total += i
print(total)
"""),
    ("while_loop", """
n = 1
while n < 100:
    n = n * 2
print(n)
"""),
    ("elif_grade", """
def grade(score: int) -> str:
    if score >= 90:
        return "excellent"
    elif score >= 60:
        return "good"
    else:
        return "needs work"
print(grade(95))
print(grade(70))
print(grade(10))
"""),
    ("string_concat", 'print("ONYX" + " " + "falcon")\n'),
    ("len_ascii", 'print(len("hello"))\n'),
    ("in_list_print", "xs = [1, 2, 3]\nprint(2 in xs)\nprint(9 in xs)\n"),
    ("negative_index", "xs = [10, 20, 30]\nprint(xs[-1])\n"),
    ("div_zero", "print(1 // 0)\n"),
    ("int_overflow", "print(9223372036854775807 + 1)\n"),
    ("unsupported_dict", 'd = {"a": 1}\nprint(d["a"])\n'),
    ("unsupported_try", "try:\n    print(1)\nexcept:\n    print(2)\n"),
]


def to_cpython(source):
    """Transform ONYX contracts to CPython asserts.

    requires X  -> assert (X)
    ensures  X  -> assert injected before each return of that function,
                   with `result` bound to the returned value.
    Limitation: ensures injection assumes simple `return expr` lines.
    """
    lines = source.strip("\n").splitlines()
    out = []
    ensures = []          # conditions for the current function
    fn_indent = None      # indent of current def line
    for line in lines:
        stripped = line.strip()
        indent = line[: len(line) - len(line.lstrip())]
        if stripped.startswith("def ") and len(indent) == 0:
            ensures = []
            fn_indent = indent
            out.append(line)
            continue
        m = re.match(r"^requires\s+(.+)$", stripped)
        if m:
            out.append(f"{indent}assert ({m.group(1)})")
            continue
        m = re.match(r"^ensures\s+(.+)$", stripped)
        if m:
            ensures.append(m.group(1))
            continue
        m = re.match(r"^return\s+(.+)$", stripped)
        if m and ensures and fn_indent is not None and len(indent) > len(fn_indent):
            out.append(f"{indent}__onyx_result = ({m.group(1)})")
            for cond in ensures:
                cond_py = re.sub(r"\bresult\b", "__onyx_result", cond)
                out.append(f"{indent}assert ({cond_py})")
            out.append(f"{indent}return __onyx_result")
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def _clean_onyx_stdout(text):
    lines = [l for l in text.splitlines()
             if not l.startswith(("built ", "all ", "test "))]
    return "\n".join(lines) + ("\n" if lines else "")


def classify(py_rc, py_out, onx_rc, onx_out, onx_err):
    """Return one of: match, silent_diff, explicit_reject, runtime_diff,
    both_error."""
    if onx_rc != 0 and "rustc rejected the generated code" in onx_err:
        return "compiler_bug"
    if onx_rc != 0 and re.search(r"error: line \d+:", onx_err):
        return "explicit_reject"
    if py_rc == 0 and onx_rc == 0:
        return "match" if py_out == onx_out else "silent_diff"
    if py_rc != 0 and onx_rc != 0:
        return "both_error"
    return "runtime_diff"


def run_case(name, source):
    source = source.strip("\n") + "\n"
    py = subprocess.run([sys.executable, "-c", to_cpython(source)],
                        capture_output=True, text=True, timeout=30)
    with tempfile.TemporaryDirectory(prefix="onyx-diff-") as tmp:
        path = os.path.join(tmp, "case.onx")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        onx = subprocess.run([sys.executable, ONYX_PY, "run", path],
                             capture_output=True, text=True, timeout=60)
    onx_out = _clean_onyx_stdout(onx.stdout)
    kind = classify(py.returncode, py.stdout, onx.returncode, onx_out,
                    onx.stderr)
    return {
        "name": name,
        "kind": kind,
        "python_rc": py.returncode,
        "python_out": py.stdout,
        "onyx_rc": onx.returncode,
        "onyx_out": onx_out,
        "onyx_err": next((l for l in onx.stderr.splitlines()
                          if l.startswith("error:")), ""),
    }


def main(argv):
    results = [run_case(name, src) for name, src in CASES]
    counts = {}
    for r in results:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    if "--json" in argv:
        print(json.dumps({"counts": counts, "results": results},
                         ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(f"{r['kind']:16} {r['name']}")
            if r["kind"] in ("silent_diff", "runtime_diff", "compiler_bug"):
                print(f"    python: rc={r['python_rc']} out={r['python_out']!r}")
                print(f"    onyx  : rc={r['onyx_rc']} out={r['onyx_out']!r} "
                      f"err={r['onyx_err']!r}")
        print(f"\n{len(results)} cases: " +
              ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
        print("milestone 0 target: 100+ cases, silent_diff=0")
    return 1 if counts.get("silent_diff") or counts.get("compiler_bug") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
