#!/usr/bin/env python3
"""Differential comparison: ONYX vs CPython (milestone 0).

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
    # Milestone 3: d[key] is a result that must be handled, so
    # printing it directly is an explicit reject (Python prints 1).
    ("dict_index_is_result", 'd = {"a": 1}\nprint(d["a"])\n'),
    ("dict_insert_and_iterate",
     'd = {"a": 1}\nd["b"] = 2\nd["a"] = 10\n'
     'print(len(d))\nprint("a" in d)\n'
     'for k in d:\n    print(k)\n'),
    # keys()/values() are iteration views only (review 3):
    # len(d.keys()) is an explicit reject, so count in the loop.
    ("dict_keys_values",
     'd = {"a": 1, "b": 2}\nn = 0\n'
     'for k in d.keys():\n    n = n + 1\n'
     'print(n)\ntotal = 0\n'
     'for v in d.values():\n    total = total + v\n'
     'print(total)\n'),
    ("list_index_assign",
     "xs = [1, 2, 3]\nxs[0] = 9\nxs[-1] += 10\n"
     "print(xs[0])\nprint(xs[2])\n"),
    ("list_insert_sort_reverse",
     "xs = [3, 1]\nxs.insert(1, 2)\nxs.sort()\n"
     "print(xs[0])\nprint(xs[2])\nxs.reverse()\nprint(xs[0])\n"),
    ("string_methods_m3",
     's = "a,b,c"\nparts = s.split(",")\nprint(len(parts))\n'
     'print("-".join(parts))\nprint(s.startswith("a"))\n'
     'print(s.replace(",", ";"))\n'),
    ("unsupported_try", "try:\n    print(1)\nexcept:\n    print(2)\n"),
]


CASES += [
    # --- arithmetic and numbers ---
    ("arith_sub_mul_neg", "print(5 - 9)\nprint(-3 * -4)\nprint(2 * 3 + 4 * 5)\n"),
    ("arith_pow", "print(2 ** 10)\nprint(5 ** 0)\nprint((-2) ** 3)\n"),
    ("arith_bitwise", "print(12 & 10)\nprint(12 | 10)\nprint(12 ^ 10)\nprint(~5)\n"),
    ("arith_shifts", "print(1 << 10)\nprint(256 >> 4)\nprint(-16 >> 2)\n"),
    ("arith_unary", "x = 7\nprint(-x)\nprint(+x)\nprint(- -x)\n"),
    ("int_div_signs", "print(7 // -2)\nprint(-7 // -2)\nprint(7 % -2)\nprint(-7 % -2)\n"),
    ("float_arith", "print(1.5 + 2.25)\nprint(5.0 - 8.0)\nprint(2.5 * 4)\n"),
    ("float_floor_mod_signs", "print(-7.0 // 2)\nprint(-7.0 % 2)\nprint(7.0 % -2)\n"),
    ("float_pow", "print(2.0 ** 0.5)\nprint(9.0 ** 2)\n"),
    ("float_formats", "print(2.5)\nprint(100.0)\nprint(0.1 + 0.2)\nprint(123456789.0)\n"),
    ("float_scientific", "print(1e20)\nprint(1.5e-7)\nprint(1234567890123456.0)\n"),
    ("int_float_mix", "print(1 + 0.5)\nprint(3 * 1.5)\nprint(10 / 4)\n"),
    ("aug_assign_numbers", "x = 10\nx += 5\nx -= 3\nx *= 2\nprint(x)\n"),
    ("aug_assign_float", "x = 1.5\nx += 2\nprint(x)\n"),
    # --- bool and comparisons ---
    ("bool_ops", "print(True and False)\nprint(True or False)\nprint(not True)\n"),
    ("bool_short_circuit", "print(False and 1 // 0 == 0)\nprint(True or 1 // 0 == 0)\n"),
    ("comparisons", "print(1 < 2)\nprint(2 <= 2)\nprint(3 > 4)\nprint(3 >= 4)\nprint(3 != 4)\n"),
    ("compare_float_int", "print(1 == 1.0)\nprint(1.5 > 1)\n"),
    ("compare_strings", 'print("abc" < "abd")\nprint("onyx" == "onyx")\n'),
    ("conditional_expr", 'x = 7\nprint("big" if x > 5 else "small")\n'),
    # --- strings ---
    ("string_methods", 'print("Hello".upper())\nprint("Hello".lower())\nprint("  hi  ".strip())\n'),
    ("string_upper_unicode", 'print("straße".upper())\n'),
    ("string_len_emoji", 'print(len("a🦅b"))\nprint(len(""))\n'),
    ("string_in", 'print("ell" in "hello")\nprint("z" in "hello")\nprint("z" not in "hello")\n'),
    ("string_aug", 's = "on"\ns += "yx"\nprint(s)\n'),
    ("fstring_types", 'print(f"{True} {1.0} {42} text")\n'),
    ("fstring_expr", "x = 6\nprint(f\"x*7={x * 7}\")\n"),
    ("print_many_types", 'print("n", 42, 1.0, True)\n'),
    ("print_empty", "print()\nprint(1)\n"),
    # --- conversions and builtins ---
    ("convert_int_float", "print(int(3.99))\nprint(int(-3.99))\nprint(float(3))\n"),
    ("convert_bool_int", "print(int(True))\nprint(int(False))\nprint(bool(0))\nprint(bool(-2))\n"),
    ("convert_str_values", "print(str(42))\nprint(str(True))\nprint(str(2.5))\n"),
    ("parse_numbers", 'print(int("  +12 "))\nprint(int("1_000"))\nprint(float("2.5"))\n'),
    ("abs_min_max", "print(abs(-7))\nprint(abs(-2.5))\nprint(min(3, 9))\nprint(max(3.5, 9))\n"),
    # --- lists ---
    ("list_index_negative", "xs = [10, 20, 30]\nprint(xs[-3])\nprint(xs[-1])\n"),
    ("list_bool_str", 'flags = [True, False]\nprint(flags[0])\nprint(flags[1])\nnames = ["a", "b"]\nprint(names[1])\n'),
    ("list_float", "xs = [1, 2.5]\nprint(xs[0])\nprint(xs[1])\n"),
    ("list_empty_append", "xs: list[int] = []\nxs.append(4)\nxs.append(5)\nprint(len(xs))\nprint(xs[1])\n"),
    ("list_for_sum", "total = 0\nfor v in [3, 4, 5]:\n    total += v\nprint(total)\n"),
    ("list_for_strings", 'for name in ["onyx", "falcon"]:\n    print(name.upper())\n'),
    ("list_in_not_in", "xs = [1, 2, 3]\nprint(2 in xs)\nprint(9 not in xs)\n"),
    ("list_returned", "def make(n: int) -> list[int]:\n    return [n, n + 1]\nxs = make(10)\nprint(xs[0] + xs[1])\n"),
    # --- control flow ---
    ("for_range_variants", "for i in range(3):\n    print(i)\nfor i in range(5, 2):\n    print(99)\nprint(7)\n"),
    ("for_range_step", "for i in range(0, 10, 3):\n    print(i)\n"),
    ("for_range_negative_start", "for i in range(-2, 2):\n    print(i)\n"),
    ("while_break_continue", "i = 0\nwhile i < 10:\n    i += 1\n    if i == 3:\n        continue\n    if i == 6:\n        break\n    print(i)\n"),
    ("nested_loops", "total = 0\nfor i in range(3):\n    for j in range(3):\n        total += i * j\nprint(total)\n"),
    ("if_elif_else", "def sign(n: int) -> str:\n    if n > 0:\n        return \"pos\"\n    elif n < 0:\n        return \"neg\"\n    else:\n        return \"zero\"\nprint(sign(1))\nprint(sign(-1))\nprint(sign(0))\n"),
    ("early_return", "def f(n: int) -> int:\n    if n > 0:\n        return 1\n    return 2\nprint(f(5))\nprint(f(-5))\n"),
    # --- functions and contracts ---
    ("function_calls_function", "def double(n: int) -> int:\n    return n * 2\ndef quad(n: int) -> int:\n    return double(double(n))\nprint(quad(3))\n"),
    ("function_string_return", "def greet(name: str) -> str:\n    return f\"hi {name}\"\nprint(greet(\"falcon\"))\n"),
    ("function_float_return", "def avg(a: int, b: int) -> float:\n    return (a + b) / 2\nprint(avg(3, 4))\n"),
    ("contracts_requires_ensures", "def inc(n: int) -> int:\n    requires n >= 0\n    ensures result == n + 1\n    return n + 1\nprint(inc(41))\n"),
    ("annotated_variables", "x: int = 5\ny: float = 2\nprint(x)\nprint(y)\n"),
    ("reassign_same_type", "x = 1\nx = 2\nprint(x)\n"),
    # --- runtime errors in both (loud, with ONYX line) ---
    ("error_float_div_zero", "print(1.0 / 0.0)\n"),
    ("error_mod_zero", "x = 5\ny = 0\nprint(x % y)\n"),
    ("error_index", "xs = [1, 2]\nprint(xs[9])\n"),
    ("error_negative_index", "xs = [1, 2]\nprint(xs[-3])\n"),
    ("error_parse_int", 'print(int("abc"))\n'),
    ("error_contract_requires", "def f(n: int) -> int:\n    requires n > 0\n    return n\nprint(f(-1))\n"),
    ("error_contract_ensures", "def f(n: int) -> int:\n    ensures result > 100\n    return n\nprint(f(1))\n"),
    ("error_assert", "x = 1\nassert x == 2\nprint(x)\n"),
    ("error_overflow_runtime", "def add(a: int, b: int) -> int:\n    return a + b\nprint(add(9223372036854775807, 1))\n"),
    ("error_shift_negative", "x = 1\ny = -1\nprint(x << y)\n"),
    # --- explicit rejects (unsupported or decision violations) ---
    ("reject_set", "s = {1, 2}\nprint(1)\n"),
    ("reject_tuple", "t = (1, 2)\nprint(1)\n"),
    ("reject_lambda", "f = lambda x: x + 1\nprint(f(1))\n"),
    ("reject_import", "import os\nprint(1)\n"),
    ("reject_class", "class Foo:\n    pass\nprint(1)\n"),
    ("reject_comprehension", "xs = [i * 2 for i in range(3)]\nprint(len(xs))\n"),
    ("reject_slice", "xs = [1, 2, 3]\nprint(xs[0:2])\n"),
    ("reject_string_index", 's = "abc"\nprint(s[0])\n'),
    ("reject_chained_compare", "print(1 < 2 < 3)\n"),
    ("reject_truthiness", "x = 1\nif x:\n    print(x)\n"),
    ("reject_keyword_arg", "def f(n: int) -> int:\n    return n\nprint(f(n=3))\n"),
    ("reject_default_arg", "def f(n: int = 3) -> int:\n    return n\nprint(f())\n"),
    ("reject_type_mismatch", 'x = 1\nx = "hi"\nprint(x)\n'),
    ("reject_undefined", "print(nope)\n"),
    ("reject_bool_arith", "print(True + 1)\n"),
    ("reject_string_repeat", 'print("ab" * 3)\n'),
    ("reject_list_concat", "xs = [1] + [2]\nprint(len(xs))\n"),
    ("reject_constant_overflow", "print(9223372036854775807 + 1)\n"),
    ("reject_big_literal", "print(9223372036854775808)\n"),
    # --- decisions 1-4: mut / copy / mandatory types / ensures ---
    ("list_mut_param", "def add(mut xs: list[int], v: int) -> int:\n    xs.append(v)\n    return len(xs)\nxs = [1, 2]\nprint(add(xs, 3))\nprint(len(xs))\n"),
    ("list_copy_explicit", "xs = [1, 2]\nys = xs.copy()\nys.append(3)\nprint(len(xs))\nprint(len(ys))\n"),
    ("reject_append_readonly_param", "def add(xs: list[int], v: int) -> int:\n    xs.append(v)\n    return len(xs)\nxs = [1]\nprint(add(xs, 2))\n"),
    ("reject_untyped_param", "def f(x) -> int:\n    return x + 1\nprint(f(41))\n"),
    ("reject_ensures_param_change", "def f(n: int) -> int:\n    ensures result == n + 1\n    n = n + 1\n    return n\nprint(f(1))\n"),
    ("reject_mut_with_ensures", "def add(mut xs: list[int], v: int) -> int:\n    ensures result == len(xs) + 1\n    xs.append(v)\n    return len(xs)\nxs = [1]\nprint(add(xs, 2))\n"),
    ("error_recursion_too_deep", "def f(n: int) -> int:\n    if n == 0:\n        return 0\n    return f(n - 1) + 1\nprint(f(100000))\n"),
    ("reject_mut_alias_read_first", "def f(a: list[int], mut b: list[int]) -> int:\n    b.append(1)\n    return len(a)\nxs = [1, 2]\nprint(f(xs, xs))\n"),
    ("reject_mut_param_reassign", "def f(mut xs: list[int]) -> int:\n    xs = [9, 9, 9]\n    return len(xs)\nys = [1]\nprint(f(ys))\n"),
    ("error_float_pow_complex", "print((-1.0) ** 0.5)\n"),
    ("float_inf_floordiv_nan", "print(float('inf') // 2)\nprint(float('-inf') // 2)\n"),
    ("float_min_max_nan", "print(min(float('nan'), 1.0))\nprint(max(float('nan'), 1.0))\nprint(min(1.0, float('nan')))\n"),
    ("print_builtin_words", "print(\"test hello\")\nprint(\"built ok\")\nprint(\"all done\")\n"),
    ("reject_call_before_def", "print(f(1))\ndef f(n: int) -> int:\n    return n + 1\n"),
    ("parse_arabic_digits", "print(int(\"١٢٣\"))\n"),
    ("reject_mut_nested_mut", "def bump(mut xs: list[int]) -> int:\n    xs.append(9)\n    return len(xs)\ndef outer(mut a: list[int], n: int) -> int:\n    return len(a) * 10 + n\nxs = [1, 2]\nprint(outer(xs, bump(xs)))\n"),
    ("float_floordiv_inf_divisor", "print(-2.0 // float('inf'))\nprint(2.0 // float('-inf'))\nprint(-2.0 % float('inf'))\n"),
    ("float_mod_zero_sign", "print(1.0 % -1.0)\nprint(-1.0 % 1.0)\nprint(4.5 % -1.5)\n"),
    ("float_floordiv_precision", "print(1.0 // 1e-10)\nprint(123456789.0 // 0.001)\n"),
    ("reject_loop_shadow", "x = 1\nfor x in [7, 8]:\n    print(x)\nprint(x)\n"),
    ("int_float_compare_exact", "x = 9007199254740993\nprint(x == 9007199254740992.0)\nprint(x > 9007199254740992.0)\ny = 9223372036854775807\nprint(y == 9223372036854775808.0)\nprint(y < 9223372036854775808.0)\n"),
    ("append_mutating_arg", "def bump(mut xs: list[int]) -> int:\n    xs.append(9)\n    return len(xs)\nxs = [1, 2]\nxs.append(bump(xs))\nprint(len(xs))\nprint(xs[3])\n"),
    ("reject_break_outside_loop", "break\n"),
    ("reject_use_before_assign", "x: int\nprint(x)\n"),
    ("assign_if_true_branch", "x: int\nif True:\n    x = 1\nprint(x)\n"),
    ("assign_both_branches", "x: int\nif 1 < 2:\n    x = 1\nelse:\n    x = 2\nprint(x)\n"),
    ("float_pow_nan_inf_exp", "print((-1.0) ** float('nan'))\nprint((-1.0) ** float('inf'))\n"),
    ("int_float_compare_nan", "print(1 != float('nan'))\nprint(float('nan') < 5)\nprint(float('nan') != 1)\nprint(1 == float('nan'))\n"),
    ("reject_augassign_unassigned_str", "s: str\ns += \"a\"\nprint(s)\n"),
    ("reject_augassign_unassigned_int", "x: int\nx += 1\nprint(x)\n"),
    ("reject_nan_in_float_list", "x = float('nan')\nxs = [x]\nprint(x in xs)\n"),
    ("reject_duplicate_param", "def f(n: int, n: int) -> int:\n    return n\nprint(f(1, 2))\n"),
    ("string_strip_python_ws", "print(len('\\x1cx\\x1c'.strip()))\n"),
    ("return_in_while_true", "def f(n: int) -> int:\n    while True:\n        return n\nprint(f(3))\n"),
    ("reject_duplicate_mut_param", "def f(mut xs: list[int], xs: list[int]) -> int:\n    return len(xs)\nprint(1)\n"),
    ("string_loop_vars_compare", "xs = ['a', 'Z']\nfor a in xs:\n    for b in xs:\n        print(a < b)\n"),
    ("reject_parse_underscore", "print(int(\"1__2\"))\n"),
    ("parse_unicode_digits", "print(int(\"१२३\"))\nprint(float(\"١.٥\"))\n"),
    ("multiline_string_untouched", "s = \"\"\"line\nrequires x > 0\n\"\"\"\nprint(len(s))\n"),
    ("reject_loop_var_reassign", "for i in range(3):\n    i = 99\n    print(i)\n"),
    ("reject_rust_keyword_name", "match = 1\nprint(match)\n"),
    ("bidi_literal", "print(len(\"\\u202e x\"))\n"),
    ("int_division_exact", "print(8261657684473197624 / 2784249659845191438)\n"),
    ("unsafe_word_prints", "print(\"unsafe\")\n"),
    ("reject_underscore_name", "_ = 1\nprint(_)\n"),
    ("reject_main_params", "def main(n: int) -> int:\n    return n\n"),
    ("pow_zero_neg_inf", "print(0.0 ** float('-inf'))\n"),
    ("shift_zero_big", "print(0 << 100)\n"),
    ("int_division_exact2", "print(4865782901354085936 / -7048155917072976836)\n"),
    ("range_var_sign_mod", "for i in range(2):\n    print(i % -3)\n    print(i // -3)\n"),
    ("sign_param_before_reassign", "def a(x: int) -> int:\n    y = x % 2\n    x = 5\n    return y\nprint(a(-7))\n"),
    ("lower_sigma_exact_tables", "print((\"A\\u2018\\u03a3\").lower())\nprint((\"A\\u019b\\u03a3\").lower())\n"),
    ("lower_sigma_ignorable_full", "print((\"A.\\u03a3\").lower())\nprint((\"A\\u03a3.B\").lower())\n"),
    ("lower_sigma_context", "print(\"A1\\u03a3\".lower())\nprint(\"A\\u03a3 B\".lower())\n"),
    ("lower_sigma_exception", "print((\"\\u1c89\\u03a3\").lower())\n"),
    ("reject_int_pow_negative", "print(2 ** -1)\n"),
    ("pow_neg_zero_neg_inf", "print((-0.0) ** float(\"-inf\"))\n"),
    ("reject_append_while_iterating_str", "xs = [\"a\"]\nfor s in xs:\n    if len(xs) < 3:\n        xs.append(\"b\")\n    print(s)\n"),
    ("float_format_shortest_ceil", "print(1 / 16777216)\nprint(211.19517244615758)\n"),
    ("float_format_17_digits", "print(1.2345678901234567)\n"),
    ("fstring_constant_braces", "print(f\"a{{b}}c\")\n"),
    ("float_format_tie_even", "print(622306952236839195 / 590)\n"),
    ("unsafe_brace_prints", "print(\"unsafe {\")\n"),
    ("reject_return_list_alias", "def f(xs: list[int]) -> list[int]:\n    return xs\nxs = [1]\nys = f(xs)\nys.append(2)\nprint(len(xs))\n"),
    # --- Python whitespace: split()/strip() use the full
    # str.isspace() set (incl. U+001C-U+001F, U+0085, U+000B,
    # U+000C); int()/float() strip the narrower set without
    # U+001C-U+001F ---
    ("string_split_ws_python_ws",
     "print(len('a\\x1cb'.split()))\n"
     "print(len('a\\x1db'.split()))\n"
     "print(len('a\\x1eb'.split()))\n"
     "print(len('a\\x1fb'.split()))\n"
     "print(len('a\\x85b'.split()))\n"
     "print(len('a\\x0bb'.split()))\n"
     "print(len('a\\x0cb'.split()))\n"
     "print(len('a\\xa0b'.split()))\n"
     "parts = 'a\\x1c\\x85\\x0b\\x0c\\u2003b'.split()\n"
     "print(len(parts))\nprint(parts[0])\nprint(parts[1])\n"),
    ("string_split_ws_edges_runs",
     "parts = ' \\x1c\\x85 a \\x0b\\x0c b \\x1f '.split()\n"
     "print(len(parts))\nprint(parts[0])\nprint(parts[1])\n"
     "print(len(''.split()))\nprint(len(' \\x1c\\x85 '.split()))\n"),
    # Borrowed split (escape analysis): a local source whose
    # parts only feed len/index/for/join lowers to Vec<&str> in
    # ONYX; CPython must print exactly the same values.
    ("string_split_borrowed_pattern",
     "text = 'a,b,c'\nparts = text.split(',')\n"
     "print(len(parts))\nprint(parts[0])\nprint(parts[-1])\n"
     "for p in parts:\n    print(p)\n"
     "print('-'.join(parts))\nprint(text)\n"),
    ("string_split_ws_borrowed_pattern",
     "text = ' a\\x1c\\x85 b '\nparts = text.split()\n"
     "print(len(parts))\nprint(parts[0])\nprint(parts[1])\n"
     "for p in parts:\n    print(len(p))\n"),
    # Separator kinds on the fast split paths (one-byte ASCII
    # char pattern, multi-byte &str pattern, bounded capacity
    # estimate, no matches() pre-scan): borrowed and owned
    # parts must match CPython exactly, including overlapping
    # multi-char separators and Unicode separators/text.
    ("string_split_separator_kinds_borrowed",
     "text = 'a,bb,,c,'\np1 = text.split(',')\n"
     "print(len(p1))\nprint('-'.join(p1))\n"
     "multi = 'a::b::::c'\np2 = multi.split('::')\n"
     "print(len(p2))\nprint(p2[1])\nprint(len(p2[2]))\n"
     "overlap = 'aaaa'\np3 = overlap.split('aa')\n"
     "print(len(p3))\n"
     "uni = 'aébé'\np4 = uni.split('é')\n"
     "print(len(p4))\nprint(p4[1])\n"
     "arabic = 'أ،ب،ج'\np5 = arabic.split('،')\n"
     "print(len(p5))\nprint(p5[1])\n"
     "emoji = '🦅,x'\np6 = emoji.split(',')\n"
     "print(len(p6[0]))\n"),
    ("string_split_separator_kinds_owned",
     "text = 'a,bb,,c,'\np1 = text.split(',')\n"
     "p1.append('z')\nprint(len(p1))\nprint('-'.join(p1))\n"
     "multi = 'aaa'\np2 = multi.split('aa')\n"
     "p2.append('z')\nprint(len(p2))\nprint(p2[1])\n"
     "uni = 'aébé'\np3 = uni.split('é')\n"
     "p3.append('z')\nprint(len(p3))\nprint(p3[1])\n"),
    ("error_split_empty_separator",
     "text = 'a,b'\nsep = ''\nparts = text.split(sep)\n"
     "print(len(parts))\n"),
    # len(str) character count (ASCII fast path in
    # __onyx_char_count): ASCII, Arabic, emoji, late
    # non-ASCII and upper-expansion counts match CPython.
    ("string_len_char_count_kinds",
     "text = 'hello'\nprint(len(text))\nprint(len(''))\n"
     "print(len('مرحبا'))\nprint(len('a🦅b'))\n"
     "late = 'xxxxé'\nprint(len(late))\n"
     "print(len('Hello'.upper()))\n"
     "print(len('straße'.upper()))\n"
     "pair = 'a,bb'\nparts = pair.split(',')\n"
     "print(len(parts[1]))\n"),
    # len(upper/lower/split) fused counting: no materialized
    # string or parts list, CPython counts exactly --
    # expansions, exception chars, sigma context, overlapping
    # and multi-byte separators, whitespace split, and a
    # split result read only through len() (counted split).
    ("string_len_case_fused_counts",
     "print(len('straße'.upper()))\n"
     "print(len('\\ufb00\\u0149\\u01f0\\u0390\\u0587'.upper()))\n"
     "print(len('\\u019bx'.upper()))\n"
     "print(len('\\u0130\\u03a3\\u03a3'.lower()))\n"
     "print(len('\\u039f\\u03a3'.lower()))\n"
     "print(len('Hello'.lower()))\n"),
    ("string_len_split_fused_counts",
     "print(len('a,bb,,c,'.split(',')))\n"
     "print(len(''.split(',')))\n"
     "print(len('aaa'.split('aa')))\n"
     "print(len('aébé'.split('é')))\n"
     "print(len('  a  b\\tc\\n'.split()))\n"
     "print(len(''.split()))\n"
     "text = 'x,y,z'\nparts = text.split(',')\n"
     "print(len(parts))\nprint(len(parts) + 10)\n"),
    ("list_index_shared_update",
     "xs = [0, 1, 2]\n"
     "j = -1\n"
     "xs[j] = xs[j] + 2\n"
     "j = 0\n"
     "while j < 3:\n"
     "    xs[j] += xs[j]\n"
     "    j += 1\n"
     "print(xs[0] + xs[1] + xs[2])\n"),
    ("string_strip_python_ws_all",
     "print(len('\\x1c\\x85\\x0b x \\x0c\\x1f'.strip()))\n"
     "print(len('\\u2003\\u2028x\\u3000'.strip()))\n"),
    ("parse_python_ws",
     "print(int('\\x85 12 \\x0b'))\n"
     "print(float('\\x0c1.5\\xa0'))\n"
     "print(int('\\u20037\\u202f'))\n"),
    ("error_parse_fs_whitespace", "print(int('\\x1c12'))\n"),
    ("reject_bool_dead_binding_case",
     "x = True\nmatch x:\n    case True:\n        print(1)\n"
     "    case False:\n        print(0)\n"
     "    case y:\n        print(2)\n"),
    # Claude fix 1: JavaScript-reserved names are ordinary names
    # outside UI (CPython agrees; UI-only reservation is tested
    # in tests/test_claude_fixes.py).
    ("js_names_ordinary_code",
     "def top(location: int) -> int:\n"
     "    history = location + 1\n"
     "    return history\n"
     "parent = top(41)\nprint(parent)\n"),
    # Claude fix 3: returning a local list/dict moves it; the
    # caller-visible values match CPython exactly.
    ("return_local_list_move",
     "def build() -> list[int]:\n"
     "    xs = [1, 2]\n"
     "    xs.append(3)\n"
     "    return xs\n"
     "ys = build()\nys.append(4)\nprint(len(ys))\n"
     "print(ys[3])\n"),
    ("return_local_dict_move",
     "def build() -> dict[str, int]:\n"
     "    d = {'a': 1}\n"
     "    d['b'] = 2\n"
     "    return d\n"
     "e = build()\nprint(len(e))\n"),
    # Claude fix 4: print/str/f-string of list/dict in CPython
    # repr form, insertion order, recursive.
    ("print_list_repr",
     "print([1, 2, 3])\n"
     "print(['a', \"b'c\", 'd\"e', 'x\\ny', ''])\n"
     "print([True, False])\n"
     "print([1.0, -0.0])\n"
     "print([[1, 2], [3]])\n"),
    ("print_dict_repr",
     "d = {'a': [1], 'b': [2, 3]}\n"
     "d['a'] = [10]\n"
     "d['c'] = [4]\n"
     "print(d)\n"
     "print({1: 'x', 2: 'y'})\n"
     "xs = [1, 2]\n"
     "print(f'xs={xs}')\n"
     "print(str(d))\n"),
    # Claude fix 2 review break: a pending result passed before
    # a ? in the same call must reject at compile time -- the
    # call never runs on the ? err path, so r's err would be
    # dropped silently.  ONYX-only syntax (result/?), so the
    # gate class is explicit_reject; the local/match-head forms
    # are permanent cases in tests/test_claude_fixes.py.
    ("reject_pass_pending_result_before_propagate",
     "def g(r: result[int], x: int) -> result[int]:\n"
     "    return ok(r? + x)\n"
     "def f(r: result[int]) -> result[int]:\n"
     "    return g(r, parse_int('x')?)\n"
     "print(1)\n"),
]


CASES += [
    # --- expansion 2026-12-31: probed edges (141 exploratory
    # programs, zero silent differences); these 50 are kept
    # permanently so the boundaries cannot regress silently ---
    # float edges: signed zero, inf/nan arithmetic, subnormal
    # and max-double printing must match CPython byte for byte.
    ("float_neg_zero",
     "print(-0.0)\nprint(0.0 * -1)\nprint(-0.0 == 0.0)\n"),
    ("float_inf_nan_arith",
     "print(float('inf') - float('inf'))\n"
     "print(float('inf') / float('inf'))\n"
     "print(float('inf') % 2)\nprint(-float('inf'))\n"),
    ("float_subnormal_max",
     "print(5e-324)\nprint(1.7976931348623157e308)\n"
     "print(2.675)\n"),
    ("error_int_inf_nan",
     "print(int(float('inf')))\n"),
    ("error_int_nan", "print(int(float('nan')))\n"),
    ("error_float_pow_overflow", "print(1e308 ** 2)\n"),
    ("error_float_div_neg_zero", "print(1.0 / -0.0)\n"),
    # i64 boundaries are loud runtime diffs, never silent:
    # CPython prints the big value, ONYX errors with a line.
    ("runtime_shift_into_overflow",
     "x = 1\ny = 63\nprint(x << y)\n"),
    ("runtime_abs_i64_min",
     "x = -9223372036854775807 - 1\nprint(abs(x))\n"),
    ("runtime_int_parse_huge",
     "print(int('9223372036854775808'))\n"),
    ("i64_min_mod_floordiv",
     "x = -9223372036854775807 - 1\nprint(x % -1)\n"
     "print(x % 3)\nprint(x // 3)\n"),
    ("pow_zero_cases",
     "print(0 ** 0)\nprint(0 ** 5)\nprint((-1) ** 100)\n"
     "print((-1) ** 101)\n"),
    # strings: empty-pattern replace/affix/in, Unicode
    # comparison and case mapping, explicit-space split keeps
    # empty parts (unlike whitespace split).
    ("string_replace_empty_overlap",
     "print('abc'.replace('', '-'))\n"
     "print('aaa'.replace('aa', 'b'))\n"
     "print('aaa'.replace('a', 'bb'))\n"),
    ("string_empty_affix_in",
     "print('abc'.startswith(''))\nprint('abc'.endswith(''))\n"
     "print('' in 'abc')\nprint('' in '')\n"),
    ("string_compare_unicode",
     "print('é' > 'z')\nprint('🦅' > 'z')\n"
     "print('abc' < 'abcd')\n"),
    ("string_case_mapping_special",
     "print('ﬀ'.upper())\nprint(len('İ'.lower()))\n"
     "print('ǅ'.lower())\nprint('ǆ'.upper())\n"),
    ("string_combining_char_len",
     "print(len('e\\u0301'))\nprint(len('é'))\n"
     "print('e\\u0301' == 'é')\n"),
    ("string_split_explicit_space_empties",
     "parts = 'a  b'.split(' ')\nprint(len(parts))\n"
     "print(len(parts[1]))\n"),
    ("string_join_empty_single",
     "xs: list[str] = []\nprint('-'.join(xs))\n"
     "print(len('-'.join(xs)))\nprint('-'.join(['only']))\n"),
    ("string_adjacent_and_raw",
     "print('a' 'b')\nprint(len(r'a\\nb'))\nprint(r'a\\nb')\n"),
    # borrowed split parts stay correct when the source name
    # is rebound afterwards.
    ("string_split_borrowed_source_reassign",
     "text = 'a,b'\nparts = text.split(',')\n"
     "text = 'x,y,z'\nprint(len(parts))\nprint(parts[0])\n"
     "print(text)\n"),
    # containers: insert clamping, string sort order, int-key
    # insertion order, duplicate variable keys collapse.
    ("list_insert_out_of_range",
     "xs = [1, 2]\nxs.insert(99, 3)\nprint(len(xs))\n"
     "print(xs[2])\nxs.insert(-99, 0)\nprint(xs[0])\n"
     "print(len(xs))\n"),
    ("list_sort_strings",
     "xs = ['b', 'A', 'a', 'B']\nxs.sort()\nprint(xs[0])\n"
     "print(xs[1])\nprint(xs[2])\nprint(xs[3])\n"),
    ("dict_int_keys_order",
     "d = {3: 'c', 1: 'a', 2: 'b'}\nfor k in d:\n"
     "    print(k)\nprint(d)\n"),
    ("dict_duplicate_var_keys",
     "k = 'a'\nd = {k: 1, k: 2}\nprint(len(d))\nprint(d)\n"),
    ("print_repr_unicode_control",
     "print(['مرحبا', '🦅', '\\x01', '\\t', '\\\\'])\n"
     "print({\"a'b\": 'é'})\n"),
    # evaluation order matches CPython, including RHS before
    # the subscript target and short-circuit call order.
    ("eval_order_index_assign",
     "def idx() -> int:\n    print('idx')\n    return 0\n"
     "def val() -> int:\n    print('val')\n    return 9\n"
     "xs = [1, 2]\nxs[idx()] = val()\nprint(xs[0])\n"),
    ("eval_order_and_or_calls",
     "def t() -> bool:\n    print('t')\n    return True\n"
     "def f() -> bool:\n    print('f')\n    return False\n"
     "print(f() and t())\nprint(t() or f())\n"
     "print(t() and f())\n"),
    ("mutual_recursion_forward",
     "def is_even(n: int) -> bool:\n    if n == 0:\n"
     "        return True\n    return is_odd(n - 1)\n"
     "def is_odd(n: int) -> bool:\n    if n == 0:\n"
     "        return False\n    return is_even(n - 1)\n"
     "print(is_even(10))\nprint(is_odd(7))\n"),
    ("match_int_wildcard",
     "x = 2\nmatch x:\n    case 1:\n        print('one')\n"
     "    case 2:\n        print('two')\n    case _:\n"
     "        print('other')\n"),
    ("aug_assign_more_ops",
     "x = 17\nx //= 5\nprint(x)\nx %= 2\nprint(x)\n"
     "y = 2\ny **= 10\nprint(y)\nz = 1\nz <<= 4\n"
     "print(z)\nz &= 12\nprint(z)\n"),
    ("numeric_literals_bases",
     "print(1_000)\nprint(0xFF)\nprint(0b101)\nprint(0o17)\n"
     "print(.5)\nprint(5.)\n"),
    ("parse_float_words",
     "print(float('infinity'))\nprint(float('-Infinity'))\n"
     "print(float('1_0.5'))\nprint(float('.5'))\n"
     "print(float('5.'))\n"),
    ("unicode_identifier",
     "متغير = 5\nprint(متغير + 1)\n"),
    # explicit rejects: Python accepts, ONYX refuses loudly.
    ("reject_list_equality",
     "print([1, 2] == [1, 2])\n"),
    ("reject_dict_equality",
     "print({'a': 1} == {'a': 1})\n"),
    ("reject_range_negative_step",
     "for i in range(5, 0, -1):\n    print(i)\n"),
    ("reject_fstring_format_spec",
     "x = 3.14159\nprint(f'{x:.2f}')\n"),
    ("reject_index_with_bool",
     "xs = [10, 20]\nprint(xs[True])\n"),
    ("reject_bool_and_value",
     "print(True and 5)\nprint(False or 5)\n"),
    ("reject_strip_with_arg",
     "print('xxhixx'.strip('x'))\n"),
    ("reject_split_maxsplit",
     "parts = 'a,b,c'.split(',', 1)\nprint(len(parts))\n"),
    ("reject_chained_assignment",
     "x = y = 3\nprint(x + y)\n"),
    ("reject_print_none", "print(None)\n"),
    ("reject_conditional_mixed_numeric",
     "print(1 if 1 < 2 else 2.5)\n"),
    ("reject_mutate_while_iterating",
     "xs = [1, 2, 3]\nfor v in xs:\n    xs[1] = 99\n"
     "    print(v)\n"),
    ("reject_function_redefined",
     "def f(n: int) -> int:\n    return n + 1\n"
     "def f(n: int) -> int:\n    return n + 2\nprint(f(1))\n"),
    ("reject_loop_var_after_loop",
     "for i in range(3):\n    print(i)\nprint(i)\n"),
    ("reject_dict_duplicate_literal_keys",
     "d = {'a': 1, 'a': 2}\nprint(len(d))\n"),
    ("reject_for_over_string",
     "for c in 'ab':\n    print(c)\n"),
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
            out.append(re.sub(r"([(,]\s*)mut\s+", r"\1", line))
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
    # The tool runs ONYX with --quiet, so stdout is exactly the program's
    # output; nothing is stripped (user output may start with any word).
    return text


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
        # Output printed before the error must still match exactly;
        # otherwise a silent difference could hide behind the error.
        return "both_error" if py_out == onx_out else "silent_diff"
    return "runtime_diff"


def run_case(name, source):
    source = source.strip("\n") + "\n"
    py = subprocess.run([sys.executable, "-c", to_cpython(source)],
                        capture_output=True, text=True, timeout=30)
    with tempfile.TemporaryDirectory(prefix="onyx-diff-") as tmp:
        path = os.path.join(tmp, "case.onx")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        onx = subprocess.run([sys.executable, ONYX_PY, "run", "--quiet", path],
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
