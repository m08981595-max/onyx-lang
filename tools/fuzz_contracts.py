#!/usr/bin/env python3
"""Fuzz the ONYX contract verifier with generated programs.

Gate: generated programs with contracts, user-function calls and
conditional expressions must never crash the compiler.  A crash is
any exception that is not an OnyxError (explicit rejection, which
includes a contract proven broken with a counterexample).  In
particular the milestone-2 second-review family -- a conditional
expression whose condition contains a user call, e.g.
``x = 1 if f(-1) > 0 else 2`` with a ``requires`` anywhere in the
file, whose unknown safety used to reach ``f_and`` as None and
raise a raw TypeError -- must degrade to proven / unproven /
broken, never a traceback.

Programs are generated (not mutated) so they stay mostly well-typed
and the verifier's paths are actually exercised: int/bool
functions with requires/ensures, calls in bodies, conditions,
arguments, contract conditions, print/test/ui contexts, nested
conditionals, ``and``/``or``/``not``, ``abs``/``min``/``max``,
``//``/``%`` by constants and by variables, nonlinear and bitwise
shapes (out of proof scope), and assignments before later calls.

Usage: python3 tools/fuzz_contracts.py [count] [seed]
Exit 1 if any crash is found; the first crashing inputs are printed.
"""
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import onyx  # noqa: E402


class _Gen:
    def __init__(self, rng):
        self.rng = rng
        # (name, return type, [parameter types]) of functions that
        # may be called from the code being generated right now.
        self.funcs = []

    # -- expressions ---------------------------------------------------
    def int_expr(self, depth, int_vars, bool_vars):
        rng = self.rng
        choices = ["lit", "lit"]
        if int_vars:
            choices += ["var", "var"]
        if depth > 0:
            choices += ["add", "sub", "mul_const", "neg", "abs",
                        "minmax", "ifexp", "ifexp", "divmod_const",
                        "divmod_var", "int_bool", "nonlinear",
                        "bitwise"]
            if any(ret == "int" for _n, ret, _p in self.funcs):
                choices += ["call", "call", "call"]
        kind = rng.choice(choices)
        if kind == "lit":
            return str(rng.randint(-3, 6))
        if kind == "var":
            return rng.choice(int_vars)
        if kind == "add":
            return (f"({self.int_expr(depth - 1, int_vars, bool_vars)}"
                    f" + {self.int_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "sub":
            return (f"({self.int_expr(depth - 1, int_vars, bool_vars)}"
                    f" - {self.int_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "mul_const":
            return (f"({rng.randint(-3, 3)}"
                    f" * {self.int_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "neg":
            return f"(-{self.int_expr(depth - 1, int_vars, bool_vars)})"
        if kind == "abs":
            return f"abs({self.int_expr(depth - 1, int_vars, bool_vars)})"
        if kind == "minmax":
            fn = rng.choice(["min", "max"])
            return (f"{fn}({self.int_expr(depth - 1, int_vars, bool_vars)},"
                    f" {self.int_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "ifexp":
            # The crash family: the condition itself may contain a
            # user call, so its safety is unknown (None).
            return (f"({self.int_expr(depth - 1, int_vars, bool_vars)}"
                    f" if {self.bool_expr(depth - 1, int_vars, bool_vars)}"
                    f" else {self.int_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "divmod_const":
            op = rng.choice(["//", "%"])
            return (f"({self.int_expr(depth - 1, int_vars, bool_vars)}"
                    f" {op} {rng.choice([1, 2, 3, -2])})")
        if kind == "divmod_var":
            op = rng.choice(["//", "%"])
            return (f"({self.int_expr(depth - 1, int_vars, bool_vars)}"
                    f" {op} {self.int_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "int_bool":
            return f"int({self.bool_expr(depth - 1, int_vars, bool_vars)})"
        if kind == "nonlinear":
            return (f"({self.int_expr(depth - 1, int_vars, bool_vars)}"
                    f" * {self.int_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "bitwise":
            op = rng.choice(["&", "|", "^"])
            return (f"({self.int_expr(depth - 1, int_vars, bool_vars)}"
                    f" {op} {self.int_expr(depth - 1, int_vars, bool_vars)})")
        # call
        return self._call("int", depth, int_vars, bool_vars)

    def bool_expr(self, depth, int_vars, bool_vars):
        rng = self.rng
        choices = ["lit", "compare", "compare"]
        if bool_vars:
            choices += ["var"]
        if depth > 0:
            choices += ["and", "or", "not", "ifexp", "bool_int",
                        "bool_compare"]
            if any(ret == "bool" for _n, ret, _p in self.funcs):
                choices += ["call", "call"]
        kind = rng.choice(choices)
        if kind == "lit":
            return rng.choice(["True", "False"])
        if kind == "var":
            return rng.choice(bool_vars)
        if kind == "compare":
            op = rng.choice(["<", "<=", ">", ">=", "==", "!="])
            sub = depth - 1 if depth else 0
            left = self.int_expr(sub, int_vars, bool_vars)
            right = self.int_expr(sub, int_vars, bool_vars)
            return f"({left} {op} {right})"
        if kind == "and":
            return (f"({self.bool_expr(depth - 1, int_vars, bool_vars)}"
                    f" and {self.bool_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "or":
            return (f"({self.bool_expr(depth - 1, int_vars, bool_vars)}"
                    f" or {self.bool_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "not":
            return f"(not {self.bool_expr(depth - 1, int_vars, bool_vars)})"
        if kind == "ifexp":
            return (f"({self.bool_expr(depth - 1, int_vars, bool_vars)}"
                    f" if {self.bool_expr(depth - 1, int_vars, bool_vars)}"
                    f" else {self.bool_expr(depth - 1, int_vars, bool_vars)})")
        if kind == "bool_int":
            return f"bool({self.int_expr(depth - 1, int_vars, bool_vars)})"
        if kind == "bool_compare":
            op = rng.choice(["==", "!="])
            left = self.bool_expr(depth - 1, int_vars, bool_vars)
            right = self.bool_expr(depth - 1, int_vars, bool_vars)
            return f"({left} {op} {right})"
        return self._call("bool", depth, int_vars, bool_vars)

    def _call(self, want_ret, depth, int_vars, bool_vars):
        candidates = [(name, params) for name, ret, params in self.funcs
                      if ret == want_ret]
        name, params = self.rng.choice(candidates)
        args = []
        for ptype in params:
            if ptype == "int":
                args.append(self.int_expr(depth - 1, int_vars, bool_vars))
            else:
                args.append(self.bool_expr(depth - 1, int_vars, bool_vars))
        return f"{name}({', '.join(args)})"

    # -- contracts -------------------------------------------------------
    def _contract_cond(self, int_vars, bool_vars, allow_result):
        rng = self.rng
        choices = ["compare", "compare", "bool_expr"]
        if self.funcs:
            # A call inside the contract condition itself.
            choices += ["ifexp_call", "call_compare"]
        kind = rng.choice(choices)
        names = list(int_vars) + (["result"] if allow_result else [])
        if kind == "compare" and names:
            op = rng.choice(["<", "<=", ">", ">=", "==", "!="])
            return f"{rng.choice(names)} {op} {rng.randint(-2, 5)}"
        if kind == "ifexp_call":
            return (f"({self.int_expr(1, names, bool_vars)}"
                    f" if {self.bool_expr(2, names, bool_vars)}"
                    f" else {rng.randint(-2, 5)}) >= {rng.randint(-2, 5)}")
        if kind == "call_compare":
            return (f"{self.int_expr(2, names, bool_vars)}"
                    f" {rng.choice(['<', '<=', '>', '>=', '==', '!='])}"
                    f" {rng.randint(-2, 5)}")
        return self.bool_expr(2, names, bool_vars)

    # -- statements / program ---------------------------------------------
    def _function(self, name, ret, params):
        rng = self.rng
        int_vars = [p for p, t in params if t == "int"]
        bool_vars = [p for p, t in params if t == "bool"]
        lines = [f"def {name}({', '.join(f'{p}: {t}' for p, t in params)})"
                 f" -> {ret}:"]
        # Contracts first (the language requires it).  At least one
        # requires in the file is what armed the original crash.
        for _ in range(rng.randint(0, 2)):
            lines.append("    requires "
                         + self._contract_cond(int_vars, bool_vars, False))
        if ret in ("int", "bool"):
            for _ in range(rng.randint(0, 2)):
                if ret == "int":
                    lines.append("    ensures "
                                 + self._contract_cond(int_vars, bool_vars,
                                                       True))
                else:
                    lines.append("    ensures result == "
                                 + self.bool_expr(1, int_vars, bool_vars))
        local_ints, local_bools = list(int_vars), list(bool_vars)
        for i in range(rng.randint(0, 2)):
            if rng.random() < 0.7:
                lines.append(f"    x{i} = "
                             + self.int_expr(2, local_ints, local_bools))
                local_ints.append(f"x{i}")
            else:
                lines.append(f"    b{i} = "
                             + self.bool_expr(2, local_ints, local_bools))
                local_bools.append(f"b{i}")
        if rng.random() < 0.35:
            lines.append("    if "
                         + self.bool_expr(2, local_ints, local_bools) + ":")
            lines.append("        return "
                         + self._return_expr(ret, local_ints, local_bools))
            lines.append("    else:")
            lines.append("        return "
                         + self._return_expr(ret, local_ints, local_bools))
        else:
            lines.append("    return "
                         + self._return_expr(ret, local_ints, local_bools))
        return "\n".join(lines) + "\n"

    def _return_expr(self, ret, int_vars, bool_vars):
        if ret == "bool":
            return self.bool_expr(2, int_vars, bool_vars)
        return self.int_expr(2, int_vars, bool_vars)

    def program(self):
        rng = self.rng
        parts = []
        # f always exists with a requires: the armed precondition.
        parts.append(self._function("f", "int", [("n", "int")]))
        self.funcs.append(("f", "int", ["int"]))
        if rng.random() < 0.85:
            ret, params = rng.choice([
                ("int", [("n", "int")]),
                ("int", [("a", "int"), ("b", "int")]),
                ("bool", [("n", "int")]),
                ("bool", [("flag", "bool")]),
                ("int", [("flag", "bool")]),
            ])
            parts.append(self._function("g", ret, params))
            self.funcs.append(("g", ret, [t for _p, t in params]))
        if rng.random() < 0.4:
            ret, params = rng.choice([
                ("int", [("n", "int")]),
                ("bool", [("n", "int")]),
            ])
            parts.append(self._function("h", ret, params))
            self.funcs.append(("h", ret, [t for _p, t in params]))
        roll = rng.random()
        if roll < 0.05:
            parts.append(self._ui_block())
        elif roll < 0.20:
            parts.append(self._test_block())
            parts.append(self._top_level())
        else:
            parts.append(self._top_level())
        return "".join(parts)

    def _top_level(self):
        rng = self.rng
        lines = []
        int_vars, bool_vars = [], []
        for i in range(rng.randint(1, 3)):
            roll = rng.random()
            if roll < 0.45:
                lines.append(f"v{i} = "
                             + self.int_expr(2, int_vars, bool_vars))
                int_vars.append(f"v{i}")
            elif roll < 0.60:
                lines.append(f"w{i} = "
                             + self.bool_expr(2, int_vars, bool_vars))
                bool_vars.append(f"w{i}")
            elif roll < 0.80:
                lines.append("print("
                             + self.int_expr(2, int_vars, bool_vars) + ")")
            elif roll < 0.90:
                lines.append("if "
                             + self.bool_expr(2, int_vars, bool_vars) + ":")
                lines.append("    print("
                             + self.int_expr(2, int_vars, bool_vars) + ")")
                lines.append("else:")
                lines.append("    print("
                             + self.bool_expr(2, int_vars, bool_vars) + ")")
            else:
                # Out-of-scope shapes around calls: list/subscript.
                lines.append(f"xs{i} = ["
                             + self.int_expr(2, int_vars, bool_vars)
                             + ", 1]")
                lines.append(f"print(xs{i}[0])")
        lines.append("print(" + self.int_expr(2, int_vars, bool_vars) + ")")
        return "\n".join(lines) + "\n"

    def _test_block(self):
        rng = self.rng
        lines = ['test "generated":']
        for i in range(rng.randint(1, 2)):
            lines.append(f"    t{i} = " + self.int_expr(2, [], []))
            lines.append(f"    assert t{i} == t{i}")
        return "\n".join(lines) + "\n"

    def _ui_block(self):
        # A ui action/element context: inexact, can prove but never
        # declare broken; conditional-with-call shapes included.
        action_expr = self.int_expr(2, ["count"], [])
        return ("ui App:\n"
                "    window title=\"t\"\n"
                "    state count = 0\n"
                "    column:\n"
                "        text f\"{count}\"\n"
                "        button \"go\" on_click=go\n"
                "    action go:\n"
                f"        count = {action_expr}\n")


def generate(rng):
    return _Gen(rng).program()


def run(count=20000, seed=20261229):
    rng = random.Random(seed)
    accepted = rejected = 0
    crashes = []
    for i in range(count):
        source = generate(rng)
        try:
            compiler = onyx.Compiler(source)
            compiler.generate()
            if compiler.ui is not None:
                onyx.generate_ui_html(compiler)
            accepted += 1
        except onyx.OnyxError:
            rejected += 1
        except Exception as e:  # noqa: BLE001 - a crash is the finding
            crashes.append((i, type(e).__name__, str(e), source))
            if len(crashes) >= 5:
                break
    return {"count": accepted + rejected + len(crashes),
            "accepted": accepted, "rejected": rejected,
            "crashes": crashes}


def main(argv):
    count = int(argv[1]) if len(argv) > 1 else 20000
    seed = int(argv[2]) if len(argv) > 2 else 20261229
    result = run(count, seed)
    print(f"contract fuzz: {result['count']} programs, "
          f"accepted={result['accepted']}, "
          f"explicitly rejected={result['rejected']}, "
          f"crashes={len(result['crashes'])}")
    for i, kind, message, source in result["crashes"]:
        print(f"\nCRASH program #{i}: {kind}: {message}\n---\n{source}\n---")
    return 1 if result["crashes"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
