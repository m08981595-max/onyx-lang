#!/usr/bin/env python3
"""Compile-time contract verification for ONYX (milestone 2).

Z3 is not available in this environment (no `z3` Python package and no
`z3`/`cvc5` binary; checked 2026-12-29) and nothing is installed from
the network for this.  Instead this module is a small, sound prover of
our own for the milestone-2 scope:

* functions whose parameters / return value are `int` (i64) or `bool`,
* no loops, no calls to user functions inside the verified body,
* linear integer arithmetic: `+`, `-`, multiplication by a constant,
  unary `-`/`~`, comparisons, `and`/`or`/`not`, conditional
  expressions, `abs`/`min`/`max`, `int(bool)` / `bool(int)`, and
  `//` / `%` by a non-zero constant with ONYX (Python floor)
  semantics.

Everything outside that scope (lists, strings, floats, loops,
nonlinear multiplication, division by a variable, bitwise operators,
...) is declared *unproven* and keeps its runtime check.  It is never
silently dropped and never claimed proven.

The solver decides quantifier-free linear integer arithmetic formulas
by DPLL over disjunctions plus Fourier-Motzkin elimination over the
rationals with branch-and-bound on fractional variables.  It is
sound: `proven` is only reported when the negated obligation is
unsatisfiable, and `broken` only with a concrete counterexample that
is re-checked by actually executing the function / evaluating the
contract.  Solver limits (formula size, coefficient growth, node
budget) degrade to `unproven`, never to a guess.

i64 overflow is part of the obligation: a contract is only `proven`
when every arithmetic operation in the body and in the contract
itself is also proven not to overflow (and not to divide by zero)
for every input satisfying `requires`.  Possible overflow therefore
prevents a false proof -- e.g. `ensures result > x` with
`return x + 1` is *unproven* (at x = i64::MAX the addition overflows
and fails loudly at runtime), not proven on unbounded integers and
not broken either, because no execution returns a violating value.
`broken` means an execution really returns / really calls with
values that violate the contract.

Semantics are modular, like Dafny/Verus: an `ensures` must hold for
every input satisfying `requires`, and a `requires` must hold at
every call site given the caller's own `requires`, branch conditions
and preceding assignments.  A call site whose context is not exact
(inside a loop, ui state, result of another call, ...) can still be
proven, but a counterexample there is not trusted as `broken`.
"""

from fractions import Fraction
import math
import time

import frontend as ir

I64_MIN = -(2 ** 63)
I64_MAX = 2 ** 63 - 1


class Unsupported(Exception):
    """Expression/statement outside the prover's declared scope."""


class BrokenContract(Exception):
    def __init__(self, message, line, col=1):
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col


class _SolverLimit(Exception):
    pass


# ---------------------------------------------------------------------------
# Linear expressions: (coeffs dict var->int, const int)
# ---------------------------------------------------------------------------

def lin_const(value):
    return ({}, int(value))


def lin_var(name):
    return ({name: 1}, 0)


def _lin_clean(coeffs, const):
    return ({v: c for v, c in coeffs.items() if c != 0}, const)


def lin_add(a, b):
    coeffs = dict(a[0])
    for v, c in b[0].items():
        coeffs[v] = coeffs.get(v, 0) + c
    return _lin_clean(coeffs, a[1] + b[1])


def lin_scale(a, k):
    return _lin_clean({v: c * k for v, c in a[0].items()}, a[1] * k)


def lin_sub(a, b):
    return lin_add(a, lin_scale(b, -1))


def lin_is_const(a):
    return not a[0]


def lin_eval(a, model):
    return a[1] + sum(c * model.get(v, 0) for v, c in a[0].items())


# ---------------------------------------------------------------------------
# Formulas: ('true',) ('false',) ('le', coeffs, rhs) meaning sum <= rhs,
# ('and', [...]) ('or', [...]).  Negation is pushed to atoms.
# ---------------------------------------------------------------------------

F_TRUE = ("true",)
F_FALSE = ("false",)


def f_and(parts):
    flat = []
    for part in parts:
        if part == F_FALSE:
            return F_FALSE
        if part == F_TRUE:
            continue
        if part[0] == "and":
            flat.extend(part[1])
        else:
            flat.append(part)
    if not flat:
        return F_TRUE
    if len(flat) == 1:
        return flat[0]
    return ("and", flat)


def f_or(parts):
    flat = []
    for part in parts:
        if part == F_TRUE:
            return F_TRUE
        if part == F_FALSE:
            continue
        if part[0] == "or":
            flat.extend(part[1])
        else:
            flat.append(part)
    if not flat:
        return F_FALSE
    if len(flat) == 1:
        return flat[0]
    return ("or", flat)


def f_not(formula):
    kind = formula[0]
    if kind == "true":
        return F_FALSE
    if kind == "false":
        return F_TRUE
    if kind == "le":
        # not (sum <= rhs)  <=>  -sum <= -rhs - 1   (integers)
        return ("le", {v: -c for v, c in formula[1].items() if c != 0},
                -formula[2] - 1)
    if kind == "and":
        return f_or([f_not(p) for p in formula[1]])
    if kind == "or":
        return f_and([f_not(p) for p in formula[1]])
    raise AssertionError(kind)


def f_implies(a, b):
    return f_or([f_not(a), b])


def atom_le(lin, rhs):
    coeffs, const = lin
    coeffs = {v: c for v, c in coeffs.items() if c != 0}
    if not coeffs:
        return F_TRUE if const <= rhs else F_FALSE
    return ("le", coeffs, rhs - const)


def compare_formula(op, a, b):
    diff = lin_sub(a, b)
    if isinstance(op, ir.Lt):
        return atom_le(diff, -1)
    if isinstance(op, ir.LtE):
        return atom_le(diff, 0)
    if isinstance(op, ir.Gt):
        return atom_le(lin_scale(diff, -1), -1)
    if isinstance(op, ir.GtE):
        return atom_le(lin_scale(diff, -1), 0)
    if isinstance(op, ir.Eq):
        return f_and([atom_le(diff, 0), atom_le(lin_scale(diff, -1), 0)])
    if isinstance(op, ir.NotEq):
        return f_or([atom_le(diff, -1), atom_le(lin_scale(diff, -1), -1)])
    raise Unsupported("comparison operator is out of proof scope")


def safety_i64(lin):
    """Formula: the mathematical value fits in i64 (no overflow)."""
    if lin_is_const(lin):
        return F_TRUE if I64_MIN <= lin[1] <= I64_MAX else F_FALSE
    return f_and([atom_le(lin, I64_MAX),
                  atom_le(lin_scale(lin, -1), -I64_MIN)])


def formula_eval(formula, model):
    kind = formula[0]
    if kind == "true":
        return True
    if kind == "false":
        return False
    if kind == "le":
        return sum(c * model.get(v, 0)
                   for v, c in formula[1].items()) <= formula[2]
    if kind == "and":
        return all(formula_eval(p, model) for p in formula[1])
    if kind == "or":
        return any(formula_eval(p, model) for p in formula[1])
    raise AssertionError(kind)


# ---------------------------------------------------------------------------
# Solver: DPLL over disjunctions + Fourier-Motzkin + integer branching.
# Returns ('sat', model) | ('unsat', None) | ('unknown', None).
# ---------------------------------------------------------------------------

_MAX_CONSTRAINTS = 600
_MAX_COEFF_BITS = 256


def _fm_rational_model(atoms, bounds):
    """Rational model for a conjunction of atoms, or None if unsat.

    Raises _SolverLimit when the problem grows past the caps; the
    caller turns that into 'unknown' (unproven), never a guess.
    """
    constraints = []  # (coeffs dict var->Fraction, rhs Fraction)
    seen_vars = set()
    for _kind, coeffs, rhs in atoms:
        seen_vars.update(coeffs)
        constraints.append(({v: Fraction(c) for v, c in coeffs.items() if c},
                            Fraction(rhs)))
    for var, (lo, hi) in bounds.items():
        if var in seen_vars:
            constraints.append(({var: Fraction(1)}, Fraction(hi)))
            constraints.append(({var: Fraction(-1)}, Fraction(-lo)))

    def normalize(cons):
        out = {}
        for coeffs, rhs in cons:
            coeffs = {v: c for v, c in coeffs.items() if c != 0}
            if not coeffs:
                if rhs < 0:
                    return None
                continue
            for c in coeffs.values():
                if c.numerator.bit_length() > _MAX_COEFF_BITS or \
                        c.denominator.bit_length() > _MAX_COEFF_BITS:
                    raise _SolverLimit()
            key = frozenset(coeffs.items())
            if key not in out or rhs < out[key][1]:
                out[key] = (coeffs, rhs)
        result = list(out.values())
        if len(result) > _MAX_CONSTRAINTS:
            raise _SolverLimit()
        return result

    constraints = normalize(constraints)
    if constraints is None:
        return None
    eliminations = []  # (var, lower bound exprs, upper bound exprs)
    remaining = set()
    for coeffs, _rhs in constraints:
        remaining.update(coeffs)
    while remaining:
        # Eliminate the variable whose combination grows least.
        best, best_cost = None, None
        for var in remaining:
            pos = sum(1 for coeffs, _ in constraints
                      if coeffs.get(var, 0) > 0)
            neg = sum(1 for coeffs, _ in constraints
                      if coeffs.get(var, 0) < 0)
            cost = (pos * neg, pos + neg)
            if best_cost is None or cost < best_cost:
                best, best_cost = var, cost
        var = best
        remaining.discard(var)
        lowers, uppers, rest = [], [], []
        pos_cons, neg_cons = [], []
        for coeffs, rhs in constraints:
            c = coeffs.get(var, Fraction(0))
            if c == 0:
                rest.append((coeffs, rhs))
                continue
            others = {v: a for v, a in coeffs.items() if v != var}
            # c*var + others <= rhs  ->  var bound (rhs - others) / c
            bound = ({v: -a / c for v, a in others.items()}, rhs / c)
            if c > 0:
                uppers.append(bound)
                pos_cons.append((coeffs, rhs))
            else:
                lowers.append(bound)
                neg_cons.append((coeffs, rhs))
        eliminations.append((var, lowers, uppers))
        combined = list(rest)
        for p_coeffs, p_rhs in pos_cons:
            cp = p_coeffs[var]
            for n_coeffs, n_rhs in neg_cons:
                cn = n_coeffs[var]
                coeffs = {}
                for v, a in p_coeffs.items():
                    if v != var:
                        coeffs[v] = coeffs.get(v, Fraction(0)) + (-cn) * a
                for v, a in n_coeffs.items():
                    if v != var:
                        coeffs[v] = coeffs.get(v, Fraction(0)) + cp * a
                combined.append((coeffs, (-cn) * p_rhs + cp * n_rhs))
                if len(combined) > _MAX_CONSTRAINTS * 2:
                    raise _SolverLimit()
        constraints = normalize(combined)
        if constraints is None:
            return None
    model = {}
    for var, lowers, uppers in reversed(eliminations):
        lo = None
        hi = None
        for coeffs, const in lowers:
            value = const + sum(c * model[v] for v, c in coeffs.items())
            lo = value if lo is None or value > lo else lo
        for coeffs, const in uppers:
            value = const + sum(c * model[v] for v, c in coeffs.items())
            hi = value if hi is None or value < hi else hi
        if lo is not None and hi is not None and lo > hi:
            return None
        if lo is not None and hi is not None:
            lo_i, hi_i = math.ceil(lo), math.floor(hi)
            if lo_i <= hi_i:
                model[var] = Fraction(min(max(0, lo_i), hi_i))
            else:
                model[var] = min(max(Fraction(0), lo), hi)
        elif lo is not None:
            model[var] = Fraction(max(0, math.ceil(lo)))
        elif hi is not None:
            model[var] = Fraction(min(0, math.floor(hi)))
        else:
            model[var] = Fraction(0)
    return model


def _solve_atoms(atoms, bounds, budget):
    budget[0] -= 1
    if budget[0] < 0 or time.monotonic() > budget[1]:
        return ("unknown", None)
    try:
        model = _fm_rational_model(atoms, bounds)
    except _SolverLimit:
        return ("unknown", None)
    if model is None:
        return ("unsat", None)
    fractional = [v for v, value in model.items() if value.denominator != 1]
    if not fractional:
        int_model = {}
        for var, (lo, hi) in bounds.items():
            value = int(model.get(var, Fraction(0)))
            int_model[var] = min(max(value, lo), hi)
        for var, value in model.items():
            int_model[var] = int(value)
        # Soundness guard: the model must really satisfy every atom.
        if not all(formula_eval(atom, int_model) for atom in atoms):
            return ("unknown", None)
        return ("sat", int_model)
    var = fractional[0]
    value = model[var]
    results = []
    for extra in (("le", {var: 1}, math.floor(value)),
                  ("le", {var: -1}, -math.ceil(value))):
        status, branch_model = _solve_atoms(atoms + [extra], bounds, budget)
        if status == "sat":
            return ("sat", branch_model)
        results.append(status)
    if "unknown" in results:
        return ("unknown", None)
    return ("unsat", None)


def solve(formula, bounds, budget=None):
    """Decide a formula; bounds maps var -> (lo, hi) inclusive."""
    if budget is None:
        budget = [4000, time.monotonic() + 2.0]
    budget[0] -= 1
    if budget[0] < 0 or time.monotonic() > budget[1]:
        return ("unknown", None)
    if formula == F_TRUE:
        model = {v: min(max(0, lo), hi) for v, (lo, hi) in bounds.items()}
        return ("sat", model)
    if formula == F_FALSE:
        return ("unsat", None)
    if formula[0] == "or":
        results = []
        for part in formula[1]:
            status, model = solve(part, bounds, budget)
            if status == "sat":
                return ("sat", model)
            results.append(status)
        return ("unknown", None) if "unknown" in results else ("unsat", None)
    if formula[0] == "and":
        atoms, others = [], []
        for part in formula[1]:
            if part[0] == "le":
                atoms.append(part)
            elif part == F_FALSE:
                return ("unsat", None)
            elif part != F_TRUE:
                others.append(part)
        if not others:
            return _solve_atoms(atoms, bounds, budget)
        # Branch on the first non-atom conjunct (a disjunction).
        first, rest = others[0], others[1:]
        if first[0] != "or":
            return ("unknown", None)
        results = []
        for part in first[1]:
            combined = f_and(atoms + rest + [part])
            status, model = solve(combined, bounds, budget)
            if status == "sat":
                return ("sat", model)
            results.append(status)
        return ("unknown", None) if "unknown" in results else ("unsat", None)
    if formula[0] == "le":
        return _solve_atoms([formula], bounds, budget)
    return ("unknown", None)


# ---------------------------------------------------------------------------
# Translation of ONYX expressions to linear arithmetic.
# env: name -> ('int', lin) | ('bool', formula) | ('unknown', None)
# Each translation returns (value, safety, definitions):
#   safety is a formula that must hold for the evaluation not to
#   overflow / divide by zero, or None when it is not known (a call
#   to a user function).  definitions constrain fresh variables.
# ---------------------------------------------------------------------------

class Scope:
    def __init__(self):
        self.bounds = {}
        self.counter = 0

    def fresh(self, kind="int"):
        self.counter += 1
        var = f"\x00v{self.counter}"
        if kind == "bool":
            self.bounds[var] = (0, 1)
        elif kind == "result":
            # A user call that returns at all returns an i64.
            self.bounds[var] = (I64_MIN, I64_MAX)
        # Other fresh variables (conditional/abs/min/max/divmod
        # values, quotients) are deliberately unbounded: their
        # defining equations must stay satisfiable on overflow
        # inputs so the separate safety obligation can see them.
        return var

    def param_var(self, name, kind):
        var = f"\x00p:{name}"
        self.bounds[var] = (0, 1) if kind == "bool" else (I64_MIN, I64_MAX)
        return var


def _int_literal(node):
    if isinstance(node, ir.Constant) and isinstance(node.value, int) \
            and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ir.UnaryOp) and isinstance(node.op, (ir.USub, ir.UAdd)):
        inner = _int_literal(node.operand)
        if inner is not None:
            return -inner if isinstance(node.op, ir.USub) else inner
    return None


def _and_safety(a, b):
    if a is None or b is None:
        return None
    return f_and([a, b])


class Translator:
    def __init__(self, verifier, scope, allow_calls):
        self.v = verifier
        self.scope = scope
        self.allow_calls = allow_calls

    # -- kind inference ----------------------------------------------------
    def kind_of(self, node, env):
        if isinstance(node, ir.Constant):
            if isinstance(node.value, bool):
                return "bool"
            if isinstance(node.value, int):
                return "int"
            return "unknown"
        if isinstance(node, ir.Name):
            entry = env.get(node.id)
            return entry[0] if entry else "unknown"
        if isinstance(node, (ir.Compare, ir.BoolOp)):
            return "bool"
        if isinstance(node, ir.UnaryOp):
            if isinstance(node.op, ir.Not):
                return "bool"
            return self.kind_of(node.operand, env)
        if isinstance(node, ir.BinOp):
            return "int"
        if isinstance(node, ir.IfExp):
            a = self.kind_of(node.body, env)
            b = self.kind_of(node.orelse, env)
            return a if a == b else "unknown"
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
            name = node.func.id
            if name in ("abs", "min", "max", "int", "len"):
                return "int"
            if name == "bool":
                return "bool"
            sig = self.v.functions.get(name)
            if sig is not None:
                return sig.ret if sig.ret in ("int", "bool") else "unknown"
            return "unknown"
        return "unknown"

    # -- int expressions ----------------------------------------------------
    def int_expr(self, node, env):
        lit = _int_literal(node)
        if lit is not None:
            value = lin_const(lit)
            return value, safety_i64(value), F_TRUE
        if isinstance(node, ir.Name):
            entry = env.get(node.id)
            if entry is None or entry[0] != "int":
                raise Unsupported(f'"{node.id}" is not a known int here')
            return entry[1], F_TRUE, F_TRUE
        if isinstance(node, ir.UnaryOp):
            if isinstance(node.op, (ir.USub, ir.UAdd, ir.Invert)):
                value, safety, defs = self.int_expr(node.operand, env)
                if isinstance(node.op, ir.USub):
                    result = lin_scale(value, -1)
                elif isinstance(node.op, ir.Invert):
                    result = lin_add(lin_scale(value, -1), lin_const(-1))
                else:
                    result = value
                return result, _and_safety(safety, safety_i64(result)), defs
            raise Unsupported("unary operator is out of proof scope")
        if isinstance(node, ir.BinOp):
            return self._binop(node, env)
        if isinstance(node, ir.IfExp):
            cond, cond_safety, cond_defs = self.bool_expr(node.test, env)
            a, a_safety, a_defs = self.int_expr(node.body, env)
            b, b_safety, b_defs = self.int_expr(node.orelse, env)
            var = self.scope.fresh("int")
            result = lin_var(var)
            defs = f_and([
                cond_defs,
                f_implies(cond, f_and([a_defs,
                                       compare_formula(ir.Eq(), result, a)])),
                f_implies(f_not(cond),
                           f_and([b_defs,
                                  compare_formula(ir.Eq(), result, b)])),
            ])
            safety = cond_safety
            if a_safety is None or b_safety is None:
                safety = None
            else:
                safety = f_and([cond_safety,
                                f_implies(cond, a_safety),
                                f_implies(f_not(cond), b_safety)])
            return result, safety, defs
        if isinstance(node, ir.Call):
            return self._call_int(node, env)
        raise Unsupported("expression is out of proof scope "
                          f"({type(node).__name__})")

    def _binop(self, node, env):
        op = node.op
        if isinstance(op, (ir.BitAnd, ir.BitOr, ir.BitXor,
                           ir.LShift, ir.RShift, ir.Div, ir.MatMult)):
            raise Unsupported("bitwise/shift/float-division operators are "
                              "out of proof scope")
        left, l_safety, l_defs = self.int_expr(node.left, env)
        right, r_safety, r_defs = self.int_expr(node.right, env)
        safety = _and_safety(l_safety, r_safety)
        defs = f_and([l_defs, r_defs])
        if lin_is_const(left) and lin_is_const(right):
            a, b = left[1], right[1]
            if isinstance(op, ir.Add):
                value = a + b
            elif isinstance(op, ir.Sub):
                value = a - b
            elif isinstance(op, ir.Mult):
                value = a * b
            elif isinstance(op, (ir.FloorDiv, ir.Mod)):
                if b == 0:
                    return lin_const(0), F_FALSE, defs
                value = a // b if isinstance(op, ir.FloorDiv) else a % b
            elif isinstance(op, ir.Pow):
                if b < 0 or b > 64:
                    raise Unsupported("power is out of proof scope")
                value = a ** b
            else:
                raise Unsupported("operator is out of proof scope")
            result = lin_const(value)
            return result, _and_safety(safety, safety_i64(result)), defs
        if isinstance(op, ir.Add):
            result = lin_add(left, right)
        elif isinstance(op, ir.Sub):
            result = lin_sub(left, right)
        elif isinstance(op, ir.Mult):
            if lin_is_const(left):
                result = lin_scale(right, left[1])
            elif lin_is_const(right):
                result = lin_scale(left, right[1])
            else:
                raise Unsupported("nonlinear multiplication is out of "
                                  "proof scope")
            if any(abs(c) > 2 ** 70 for c in result[0].values()):
                raise Unsupported("coefficients grew too large to prove")
        elif isinstance(op, (ir.FloorDiv, ir.Mod)):
            return self._divmod(op, left, right, safety, defs)
        elif isinstance(op, ir.Pow):
            if lin_is_const(right) and right[1] == 0:
                return lin_const(1), safety, defs
            if lin_is_const(right) and right[1] == 1:
                return left, safety, defs
            raise Unsupported("power is out of proof scope")
        else:
            raise Unsupported("operator is out of proof scope")
        return result, _and_safety(safety, safety_i64(result)), defs

    def _divmod(self, op, left, right, safety, defs):
        if not lin_is_const(right):
            raise Unsupported("// and % by a non-constant are out of "
                              "proof scope")
        d = right[1]
        if d == 0:
            return lin_const(0), F_FALSE, defs
        q_var = self.scope.fresh("aux")
        r_var = self.scope.fresh("int")
        q, r = lin_var(q_var), lin_var(r_var)
        # ONYX floor semantics: left == d*q + r, r has the divisor's sign.
        if d > 0:
            r_range = f_and([atom_le(lin_scale(r, -1), 0),
                             atom_le(r, d - 1)])
        else:
            r_range = f_and([atom_le(r, 0),
                             atom_le(lin_scale(r, -1), -d - 1)])
        defs = f_and([defs,
                      compare_formula(ir.Eq(), left,
                                      lin_add(lin_scale(q, d), r)),
                      r_range])
        if isinstance(op, ir.FloorDiv):
            # i64::MIN // -1 overflows; the quotient must fit.
            return q, _and_safety(safety, safety_i64(q)), defs
        # i64::MIN % -1 == 0 in ONYX; the remainder always fits.
        return r, safety, defs

    def _call_int(self, node, env):
        if not isinstance(node.func, ir.Name) or node.keywords:
            raise Unsupported("call is out of proof scope")
        name = node.func.id
        if name in ("abs", "min", "max"):
            if name == "abs" and len(node.args) != 1:
                raise Unsupported("abs() takes one argument")
            if name in ("min", "max") and len(node.args) < 2:
                raise Unsupported("min/max take at least two arguments")
            values, safety, defs = [], F_TRUE, []
            for arg in node.args:
                value, arg_safety, arg_defs = self.int_expr(arg, env)
                values.append(value)
                safety = _and_safety(safety, arg_safety)
                defs.append(arg_defs)
            result = values[0]
            if name == "abs":
                var = self.scope.fresh("int")
                result = lin_var(var)
                defs.append(f_or([
                    f_and([atom_le(lin_scale(values[0], -1), 0),
                           compare_formula(ir.Eq(), result, values[0])]),
                    f_and([atom_le(values[0], -1),
                           compare_formula(ir.Eq(), result,
                                           lin_scale(values[0], -1))]),
                ]))
                # abs(i64::MIN) overflows.
                safety = _and_safety(safety, atom_le(
                    lin_scale(values[0], -1), -I64_MIN - 1))
                return result, safety, f_and(defs)
            for other in values[1:]:
                var = self.scope.fresh("int")
                merged = lin_var(var)
                if name == "min":
                    defs.append(f_or([
                        f_and([compare_formula(ir.LtE(), result, other),
                               compare_formula(ir.Eq(), merged, result)]),
                        f_and([compare_formula(ir.Lt(), other, result),
                               compare_formula(ir.Eq(), merged, other)]),
                    ]))
                else:
                    defs.append(f_or([
                        f_and([compare_formula(ir.GtE(), result, other),
                               compare_formula(ir.Eq(), merged, result)]),
                        f_and([compare_formula(ir.Gt(), other, result),
                               compare_formula(ir.Eq(), merged, other)]),
                    ]))
                result = merged
            return result, safety, f_and(defs)
        if name == "int" and len(node.args) == 1:
            kind = self.kind_of(node.args[0], env)
            if kind == "int":
                return self.int_expr(node.args[0], env)
            if kind == "bool":
                formula, safety, defs = self.bool_expr(node.args[0], env)
                var = self.scope.fresh("bool")
                result = lin_var(var)
                defs = f_and([defs,
                              f_implies(formula,
                                        compare_formula(ir.Eq(), result,
                                                        lin_const(1))),
                              f_implies(f_not(formula),
                                        compare_formula(ir.Eq(), result,
                                                        lin_const(0)))])
                return result, safety, defs
            raise Unsupported("int(...) conversion is out of proof scope")
        if name in self.v.functions:
            if not self.allow_calls:
                raise Unsupported(f'call to "{name}" inside a verified '
                                  "body is out of proof scope")
            value, defs = self._user_call(node, env, "int")
            return value, None, defs
        raise Unsupported(f'call to "{name}" is out of proof scope')

    def _user_call(self, node, env, want_kind):
        """Fresh result var constrained by the callee's ensures.

        Sound for proving later obligations: if the call returns at
        all, its ensures held (runtime-checked or proven).  The
        caller marks the context inexact, so no `broken` verdict is
        ever based on this over-approximation.
        """
        sig = self.v.functions[node.func.id]
        if sig.ret != want_kind or len(node.args) != len(sig.params):
            raise Unsupported("call result is out of proof scope")
        var = self.scope.fresh("bool" if want_kind == "bool" else "result")
        result_lin = lin_var(var)
        defs = []
        callee_env = {}
        ok = True
        for (pname, ptype, _mut), arg in zip(sig.params, node.args):
            if ptype not in ("int", "bool"):
                ok = False
                break
            try:
                if ptype == "int":
                    value, _s, arg_defs = self.int_expr(arg, env)
                    callee_env[pname] = ("int", value)
                else:
                    formula, _s, arg_defs = self.bool_expr(arg, env)
                    callee_env[pname] = ("bool", formula)
                defs.append(arg_defs)
            except Unsupported:
                ok = False
                break
        if ok:
            callee_env["result"] = (
                ("int", result_lin) if want_kind == "int"
                else ("bool", compare_formula(ir.Eq(), result_lin,
                                              lin_const(1))))
            for kind, _stmt, cond, _text in self.v.contracts_of(sig.name):
                if kind != "ensures":
                    continue
                try:
                    formula, _s, cond_defs = self.bool_expr(cond, callee_env)
                    defs.append(cond_defs)
                    defs.append(formula)
                except Unsupported:
                    pass
        if want_kind == "int":
            return result_lin, f_and(defs)
        return compare_formula(ir.Eq(), result_lin, lin_const(1)), f_and(defs)

    # -- bool expressions ---------------------------------------------------
    def bool_expr(self, node, env):
        if isinstance(node, ir.Constant) and isinstance(node.value, bool):
            return (F_TRUE if node.value else F_FALSE), F_TRUE, F_TRUE
        if isinstance(node, ir.Name):
            entry = env.get(node.id)
            if entry is None or entry[0] != "bool":
                raise Unsupported(f'"{node.id}" is not a known bool here')
            return entry[1], F_TRUE, F_TRUE
        if isinstance(node, ir.UnaryOp) and isinstance(node.op, ir.Not):
            formula, safety, defs = self.bool_expr(node.operand, env)
            return f_not(formula), safety, defs
        if isinstance(node, ir.BoolOp):
            formulas, safeties, defs_list = [], [], []
            for value in node.values:
                formula, safety, defs = self.bool_expr(value, env)
                formulas.append(formula)
                safeties.append(safety)
                defs_list.append(defs)
            is_and = isinstance(node.op, ir.And)
            result = f_and(formulas) if is_and else f_or(formulas)
            # Later operands only evaluate when the earlier ones do
            # not decide the result: their safety/definitions are
            # conditional on being reached.
            safety_parts = []
            def_parts = []
            reached = F_TRUE
            safety_unknown = False
            for formula, safety, defs in zip(formulas, safeties, defs_list):
                if safety is None:
                    safety_unknown = True
                else:
                    safety_parts.append(f_implies(reached, safety))
                def_parts.append(f_implies(reached, defs))
                if is_and:
                    reached = f_and([reached, formula])
                else:
                    reached = f_and([reached, f_not(formula)])
            return (result,
                    None if safety_unknown else f_and(safety_parts),
                    f_and(def_parts))
        if isinstance(node, ir.Compare):
            if len(node.ops) != 1:
                raise Unsupported("chained comparison is out of proof scope")
            op = node.ops[0]
            left_kind = self.kind_of(node.left, env)
            right_kind = self.kind_of(node.comparators[0], env)
            if left_kind == "int" and right_kind == "int":
                a, a_safety, a_defs = self.int_expr(node.left, env)
                b, b_safety, b_defs = self.int_expr(node.comparators[0], env)
                return (compare_formula(op, a, b),
                        _and_safety(a_safety, b_safety),
                        f_and([a_defs, b_defs]))
            if left_kind == "bool" and right_kind == "bool" \
                    and isinstance(op, (ir.Eq, ir.NotEq)):
                a, a_safety, a_defs = self.bool_expr(node.left, env)
                b, b_safety, b_defs = self.bool_expr(node.comparators[0], env)
                equal = f_and([f_implies(a, b), f_implies(b, a)])
                return (equal if isinstance(op, ir.Eq) else f_not(equal),
                        _and_safety(a_safety, b_safety),
                        f_and([a_defs, b_defs]))
            raise Unsupported("comparison is out of proof scope")
        if isinstance(node, ir.IfExp):
            cond, cond_safety, cond_defs = self.bool_expr(node.test, env)
            a, a_safety, a_defs = self.bool_expr(node.body, env)
            b, b_safety, b_defs = self.bool_expr(node.orelse, env)
            result = f_or([f_and([cond, a]), f_and([f_not(cond), b])])
            if a_safety is None or b_safety is None:
                safety = None
            else:
                safety = f_and([cond_safety, f_implies(cond, a_safety),
                                f_implies(f_not(cond), b_safety)])
            defs = f_and([cond_defs, f_implies(cond, a_defs),
                          f_implies(f_not(cond), b_defs)])
            return result, safety, defs
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
            name = node.func.id
            if name == "bool" and len(node.args) == 1 and not node.keywords:
                kind = self.kind_of(node.args[0], env)
                if kind == "bool":
                    return self.bool_expr(node.args[0], env)
                if kind == "int":
                    value, safety, defs = self.int_expr(node.args[0], env)
                    return (compare_formula(ir.NotEq(), value, lin_const(0)),
                            safety, defs)
                raise Unsupported("bool(...) conversion is out of proof scope")
            if name in self.v.functions:
                if not self.allow_calls:
                    raise Unsupported(f'call to "{name}" inside a verified '
                                      "body is out of proof scope")
                formula, defs = self._user_call(node, env, "bool")
                return formula, None, defs
        raise Unsupported("expression is out of proof scope "
                          f"({type(node).__name__})")


# ---------------------------------------------------------------------------
# Concrete evaluation, used to re-check counterexamples by running them.
# ---------------------------------------------------------------------------

class _ConcreteFail(Exception):
    pass


def _check_i64(value):
    if not (I64_MIN <= value <= I64_MAX):
        raise _ConcreteFail("overflow")
    return value


def concrete_int(node, env):
    lit = _int_literal(node)
    if lit is not None:
        return _check_i64(lit)
    if isinstance(node, ir.Name):
        value = env.get(node.id)
        if not isinstance(value, int) or isinstance(value, bool):
            raise _ConcreteFail("not an int")
        return value
    if isinstance(node, ir.UnaryOp):
        value = concrete_int(node.operand, env)
        if isinstance(node.op, ir.USub):
            return _check_i64(-value)
        if isinstance(node.op, ir.UAdd):
            return value
        if isinstance(node.op, ir.Invert):
            return _check_i64(~value)
        raise _ConcreteFail("unary")
    if isinstance(node, ir.BinOp):
        a = concrete_int(node.left, env)
        b = concrete_int(node.right, env)
        op = node.op
        if isinstance(op, ir.Add):
            return _check_i64(a + b)
        if isinstance(op, ir.Sub):
            return _check_i64(a - b)
        if isinstance(op, ir.Mult):
            return _check_i64(a * b)
        if isinstance(op, (ir.FloorDiv, ir.Mod)):
            if b == 0:
                raise _ConcreteFail("division by zero")
            return _check_i64(a // b if isinstance(op, ir.FloorDiv)
                              else a % b)
        if isinstance(op, ir.Pow):
            if b < 0 or b > 64:
                raise _ConcreteFail("power")
            return _check_i64(a ** b)
        raise _ConcreteFail("binop")
    if isinstance(node, ir.IfExp):
        branch = node.body if concrete_bool(node.test, env) else node.orelse
        return concrete_int(branch, env)
    if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
        name = node.func.id
        if name == "abs" and len(node.args) == 1:
            return _check_i64(abs(concrete_int(node.args[0], env)))
        if name in ("min", "max") and len(node.args) >= 2:
            values = [concrete_int(arg, env) for arg in node.args]
            return min(values) if name == "min" else max(values)
        if name == "int" and len(node.args) == 1:
            arg = node.args[0]
            try:
                return concrete_int(arg, env)
            except _ConcreteFail:
                return 1 if concrete_bool(arg, env) else 0
    raise _ConcreteFail("unsupported")


def concrete_bool(node, env):
    if isinstance(node, ir.Constant) and isinstance(node.value, bool):
        return node.value
    if isinstance(node, ir.Name):
        value = env.get(node.id)
        if not isinstance(value, bool):
            raise _ConcreteFail("not a bool")
        return value
    if isinstance(node, ir.UnaryOp) and isinstance(node.op, ir.Not):
        return not concrete_bool(node.operand, env)
    if isinstance(node, ir.BoolOp):
        if isinstance(node.op, ir.And):
            return all(concrete_bool(v, env) for v in node.values)
        return any(concrete_bool(v, env) for v in node.values)
    if isinstance(node, ir.Compare) and len(node.ops) == 1:
        op = node.ops[0]
        try:
            a = concrete_int(node.left, env)
            b = concrete_int(node.comparators[0], env)
        except _ConcreteFail:
            a = concrete_bool(node.left, env)
            b = concrete_bool(node.comparators[0], env)
        if isinstance(op, ir.Eq):
            return a == b
        if isinstance(op, ir.NotEq):
            return a != b
        if isinstance(op, ir.Lt):
            return a < b
        if isinstance(op, ir.LtE):
            return a <= b
        if isinstance(op, ir.Gt):
            return a > b
        if isinstance(op, ir.GtE):
            return a >= b
        raise _ConcreteFail("compare")
    if isinstance(node, ir.IfExp):
        branch = node.body if concrete_bool(node.test, env) else node.orelse
        return concrete_bool(branch, env)
    if isinstance(node, ir.Call) and isinstance(node.func, ir.Name) \
            and node.func.id == "bool" and len(node.args) == 1:
        try:
            return concrete_bool(node.args[0], env)
        except _ConcreteFail:
            return concrete_int(node.args[0], env) != 0
    raise _ConcreteFail("unsupported")


def concrete_run_function(sig, body, values):
    """Run an in-scope function body; return its result value."""
    env = dict(values)

    def run(stmts):
        for stmt in stmts:
            if isinstance(stmt, ir.Pass):
                continue
            if isinstance(stmt, ir.Return):
                if stmt.value is None:
                    return ("return", None)
                try:
                    return ("return", concrete_int(stmt.value, env))
                except _ConcreteFail:
                    return ("return", concrete_bool(stmt.value, env))
            if isinstance(stmt, ir.Assign) and len(stmt.targets) == 1 \
                    and isinstance(stmt.targets[0], ir.Name):
                try:
                    env[stmt.targets[0].id] = concrete_int(stmt.value, env)
                except _ConcreteFail:
                    env[stmt.targets[0].id] = concrete_bool(stmt.value, env)
                continue
            if isinstance(stmt, ir.AnnAssign) \
                    and isinstance(stmt.target, ir.Name) \
                    and stmt.value is not None:
                try:
                    env[stmt.target.id] = concrete_int(stmt.value, env)
                except _ConcreteFail:
                    env[stmt.target.id] = concrete_bool(stmt.value, env)
                continue
            if isinstance(stmt, ir.AugAssign) \
                    and isinstance(stmt.target, ir.Name):
                fake = ir.BinOp(
                    left=ir.Name(id=stmt.target.id, ctx=ir.Load()),
                    op=stmt.op, right=stmt.value)
                env[stmt.target.id] = concrete_int(fake, env)
                continue
            if isinstance(stmt, ir.If):
                branch = stmt.body if concrete_bool(stmt.test, env) \
                    else stmt.orelse
                outcome = run(branch)
                if outcome is not None:
                    return outcome
                continue
            raise _ConcreteFail("unsupported statement")
        return None

    outcome = run(body)
    if outcome is None:
        raise _ConcreteFail("no return")
    return outcome[1]


# ---------------------------------------------------------------------------
# Symbolic execution paths
# ---------------------------------------------------------------------------

_MAX_PATHS = 64


class Path:
    __slots__ = ("env", "assumptions", "safety", "exact", "returned")

    def __init__(self, env, assumptions=F_TRUE, safety=F_TRUE, exact=True):
        self.env = env
        self.assumptions = assumptions
        self.safety = safety          # formula or None (unknown)
        self.exact = exact
        self.returned = None          # (kind, value) once returned

    def copy(self):
        clone = Path(dict(self.env), self.assumptions, self.safety,
                     self.exact)
        clone.returned = self.returned
        return clone


class Verifier:
    def __init__(self, compiler):
        self.c = compiler
        self.functions = compiler.functions
        self._contracts = {}
        self.statuses = {}   # (fn, contract index) -> (status, reason)
        self.site_results = {}  # id(call node) -> list of per-path results
        self.broken = []     # BrokenContract candidates
        self._path_overflow = False

    def contracts_of(self, name):
        if name not in self._contracts:
            sig = self.functions[name]
            contracts, _body = self.c._split_contracts(sig.node.body, name)
            parsed = []
            for kind, stmt in contracts:
                cond, text = self.c._contract_parts(stmt)
                parsed.append((kind, stmt, cond, text))
            self._contracts[name] = parsed
        return self._contracts[name]

    def body_of(self, name):
        sig = self.functions[name]
        _contracts, body = self.c._split_contracts(sig.node.body, name)
        return body

    def has_contracts(self):
        return any(self.contracts_of(name) for name in self.functions)

    # -- entry point ---------------------------------------------------------
    def verify(self):
        if not self.has_contracts():
            return ["contract report: no contracts in this file"]
        # Ensures first: a broken ensures is a fact about the function
        # itself, independent of any call site.
        for name in self.functions:
            self._verify_ensures(name)
        if self.broken:
            raise sorted(self.broken, key=lambda b: b.line)[0]
        if any(kind == "requires"
               for name in self.functions
               for kind, *_ in self.contracts_of(name)):
            self._collect_call_sites()
        for name in self.functions:
            self._aggregate_requires(name)
        if self.broken:
            raise sorted(self.broken, key=lambda b: b.line)[0]
        return self._report_lines()

    def _report_lines(self):
        lines = ["contract report:"]
        for name in self.functions:
            for index, (kind, stmt, _cond, text) in enumerate(
                    self.contracts_of(name)):
                status, reason = self.statuses.get(
                    (name, index), ("unproven", "not analyzed"))
                if status == "proven":
                    detail = "proven — runtime check removed / مثبت"
                    if not self.c.overflow_checks:
                        detail = ("proven under safe overflow semantics — "
                                  "runtime check kept in "
                                  "--unchecked-overflow mode / مثبت")
                else:
                    detail = (f"unproven ({reason}) — runtime check kept "
                              "/ غير مثبت")
                lines.append(f"  {name} {kind} {text} "
                             f"(line {stmt.lineno}): {detail}")
        return lines

    def is_proven(self, name, index):
        return self.statuses.get((name, index), ("unproven", ""))[0] \
            == "proven"

    # -- ensures -------------------------------------------------------------
    def _verify_ensures(self, name):
        sig = self.functions[name]
        contracts = self.contracts_of(name)
        ensures = [(i, stmt, cond, text)
                   for i, (kind, stmt, cond, text) in enumerate(contracts)
                   if kind == "ensures"]
        if not ensures:
            return
        try:
            paths, scope, reason = self._ensures_paths(name)
        except Unsupported as e:
            for index, _stmt, _cond, _text in ensures:
                self.statuses[(name, index)] = ("unproven", str(e))
            return
        except Exception:
            for index, _stmt, _cond, _text in ensures:
                self.statuses[(name, index)] = (
                    "unproven", "prover limit reached")
            return
        if paths is None:
            for index, _stmt, _cond, _text in ensures:
                self.statuses[(name, index)] = ("unproven", reason)
            return
        for index, stmt, cond, text in ensures:
            try:
                status, why = self._check_ensures_one(
                    name, sig, stmt, cond, text, paths, scope)
            except Exception:
                status, why = "unproven", "prover limit reached"
            self.statuses[(name, index)] = (status, why)

    def _ensures_paths(self, name):
        """Symbolic return paths, or (None, scope, reason) if out of scope."""
        sig = self.functions[name]
        if sig.ret not in ("int", "bool"):
            return None, None, f"return type {sig.ret} is out of proof scope"
        for pname, ptype, is_mut in sig.params:
            if ptype not in ("int", "bool") or is_mut:
                return None, None, (f'parameter "{pname}" of type {ptype} '
                                    "is out of proof scope")
        body = self.body_of(name)
        param_names = {pname for pname, _t, _m in sig.params}
        for stmt in body:
            for sub in ir.walk(stmt):
                target = None
                if isinstance(sub, ir.Assign) and sub.targets and \
                        isinstance(sub.targets[0], ir.Name):
                    target = sub.targets[0].id
                elif isinstance(sub, (ir.AnnAssign, ir.AugAssign, ir.For)) \
                        and isinstance(sub.target, ir.Name):
                    target = sub.target.id
                if target in param_names:
                    return None, None, ("parameter changes inside the "
                                        "function (rejected by the "
                                        "compiler for ensures)")
        scope = Scope()
        env = {}
        for pname, ptype, _mut in sig.params:
            var = scope.param_var(pname, ptype)
            if ptype == "int":
                env[pname] = ("int", lin_var(var))
            else:
                env[pname] = ("bool", compare_formula(
                    ir.Eq(), lin_var(var), lin_const(1)))
        translator = Translator(self, scope, allow_calls=False)
        assumptions = []
        for kind, _stmt, cond, _text in self.contracts_of(name):
            if kind != "requires":
                continue
            try:
                formula, _safety, defs = translator.bool_expr(cond, env)
            except Unsupported as e:
                return None, None, f"requires is out of proof scope: {e}"
            assumptions.append(defs)
            assumptions.append(formula)
        path = Path(env, f_and(assumptions), F_TRUE, exact=True)
        try:
            finished = self._exec_block(body, [path], translator,
                                        mode="ensures", caller=None)
        except Unsupported as e:
            return None, None, str(e)
        if any(p.returned is None for p in finished):
            return None, None, "a path does not return a value"
        if not finished:
            return None, None, "no return path"
        return finished, scope, None

    def _check_ensures_one(self, name, sig, stmt, cond, text, paths, scope):
        translator = Translator(self, scope, allow_calls=False)
        overflow_possible = False
        solver_unknown = False
        for path in paths:
            kind, value = path.returned
            if kind != sig.ret:
                return "unproven", "return type does not match ensures"
            env = dict(path.env)
            env["result"] = (kind, value)
            try:
                formula, cond_safety, defs = translator.bool_expr(cond, env)
            except Unsupported as e:
                return "unproven", str(e)
            context = f_and([path.assumptions, defs])
            # Broken: a real execution returns and violates the contract.
            query = f_and([context, path.safety, cond_safety,
                           f_not(formula)])
            status, model = solve(query, scope.bounds)
            if status == "sat":
                values = {}
                for pname, ptype, _mut in sig.params:
                    raw = model.get(scope.param_var(pname, ptype), 0)
                    values[pname] = bool(raw) if ptype == "bool" else raw
                if self._validate_ensures_counterexample(
                        name, sig, cond, values):
                    shown = ", ".join(
                        f"{pname}={values[pname]!r}"
                        for pname, _t, _m in sig.params) or "no arguments"
                    self.broken.append(BrokenContract(
                        f'contract broken: ensures {text} in function '
                        f'"{name}" — counterexample: {shown} '
                        f"(verified by running it); fix the function or "
                        f"the contract / العقد مكسور؛ المثال المضاد: "
                        f"{shown}", stmt.lineno,
                        getattr(stmt, "col_offset", 0) + 1))
                    return "broken", "counterexample found"
                solver_unknown = True
            elif status == "unknown":
                solver_unknown = True
            # Proven needs the contract, its own safety, and no
            # overflow anywhere in the body, on every path.
            for obligation in (f_not(formula), f_not(cond_safety),
                               f_not(path.safety)):
                status, _model = solve(f_and([context, obligation]),
                                       scope.bounds)
                if status == "sat":
                    if obligation is not f_not(formula):
                        overflow_possible = True
                    else:
                        # Negation satisfiable but no validated
                        # counterexample above means the satisfying
                        # execution overflows first.
                        overflow_possible = True
                elif status == "unknown":
                    solver_unknown = True
        if solver_unknown:
            return "unproven", "prover limit reached"
        if overflow_possible:
            return "unproven", ("overflow is possible for some input "
                                "satisfying requires, so the contract "
                                "is not proven on i64")
        return "proven", ""

    def _validate_ensures_counterexample(self, name, sig, cond, values):
        try:
            for kind, _stmt, req_cond, _text in self.contracts_of(name):
                if kind == "requires" and not concrete_bool(req_cond, values):
                    return False
            result = concrete_run_function(sig, self.body_of(name), values)
            env = dict(values)
            env["result"] = result
            return not concrete_bool(cond, env)
        except _ConcreteFail:
            return False

    # -- call sites / requires ----------------------------------------------
    def _collect_call_sites(self):
        # Function bodies (modular context: own requires assumed).
        for name, sig in self.functions.items():
            scope = Scope()
            env = {}
            for pname, ptype, _mut in sig.params:
                if ptype in ("int", "bool"):
                    var = scope.param_var(pname, ptype)
                    env[pname] = ("int", lin_var(var)) if ptype == "int" \
                        else ("bool", compare_formula(
                            ir.Eq(), lin_var(var), lin_const(1)))
                else:
                    env[pname] = ("unknown", None)
            translator = Translator(self, scope, allow_calls=True)
            assumptions, exact = [], True
            safety = F_TRUE
            for kind, _stmt, cond, _text in self.contracts_of(name):
                if kind != "requires":
                    continue
                try:
                    formula, cond_safety, defs = translator.bool_expr(
                        cond, env)
                    assumptions.extend([defs, formula])
                    safety = _and_safety(safety, cond_safety)
                except Unsupported:
                    exact = False
            # Calls inside contract conditions themselves: not analyzed.
            for _kind, _stmt, cond, _text in self.contracts_of(name):
                self._mark_unanalyzed_calls(cond, "call inside a contract "
                                           "condition")
            path = Path(env, f_and(assumptions), safety, exact=exact)
            self._exec_block(self.body_of(name), [path], translator,
                             mode="caller",
                             caller=(name, sig, scope))
        # Top-level code and embedded tests.
        for stmts in [self.c.top_stmts] + [
                self.c.test_nodes[key].body
                for key in sorted(self.c.test_nodes)]:
            scope = Scope()
            translator = Translator(self, scope, allow_calls=True)
            self._exec_block(stmts, [Path({}, F_TRUE, F_TRUE, exact=True)],
                             translator, mode="caller",
                             caller=(None, None, scope))
        # Implicit main() call.
        if "main" in self.functions and self.contracts_of("main"):
            scope = Scope()
            translator = Translator(self, scope, allow_calls=True)
            fake = ir.Call(func=ir.Name(id="main", ctx=ir.Load()),
                           args=[], keywords=[],
                           lineno=self.functions["main"].node.lineno)
            self._analyze_call(fake, Path({}, F_TRUE, F_TRUE, exact=True),
                               translator, (None, None, scope), F_TRUE,
                               F_TRUE, True)
        # ui actions and element expressions: state values are not
        # exact, so these sites can be proven but never declared broken.
        ui = getattr(self.c, "ui", None)
        if ui:
            for action in ui.get("actions", {}).values():
                scope = Scope()
                env = self._ui_state_env(ui, scope)
                translator = Translator(self, scope, allow_calls=True)
                self._exec_block(action["stmts"],
                                 [Path(env, F_TRUE, F_TRUE, exact=False)],
                                 translator, mode="caller",
                                 caller=(None, None, scope))
            for expr in self._ui_element_exprs(ui.get("elements", [])):
                scope = Scope()
                env = self._ui_state_env(ui, scope)
                translator = Translator(self, scope, allow_calls=True)
                path = Path(env, F_TRUE, F_TRUE, exact=False)
                self._analyze_expr_calls(expr, path, translator,
                                         (None, None, scope))

    def _ui_state_env(self, ui, scope):
        env = {}
        for state_name, value in ui.get("states", {}).items():
            if isinstance(value, bool):
                var = scope.fresh("bool")
                env[state_name] = ("bool", compare_formula(
                    ir.Eq(), lin_var(var), lin_const(1)))
            elif isinstance(value, int):
                env[state_name] = ("int", lin_var(scope.fresh("int")))
            else:
                env[state_name] = ("unknown", None)
        return env

    def _ui_element_exprs(self, elements):
        exprs = []
        for element in elements:
            if "expr" in element:
                exprs.append(element["expr"])
            exprs.extend(self._ui_element_exprs(element.get("children", [])))
        return exprs

    def _mark_unanalyzed_calls(self, node, reason):
        for sub in ir.walk(node):
            if isinstance(sub, ir.Call) and isinstance(sub.func, ir.Name) \
                    and sub.func.id in self.functions \
                    and any(kind == "requires"
                            for kind, *_ in self.contracts_of(sub.func.id)):
                self.site_results.setdefault(id(sub), []).append(
                    (sub.func.id, "unproven", reason, None))

    def _aggregate_requires(self, name):
        contracts = self.contracts_of(name)
        requires = [(i, stmt, cond, text)
                    for i, (kind, stmt, cond, text) in enumerate(contracts)
                    if kind == "requires"]
        if not requires:
            return
        # Per-contract results were stored per call site; a site result
        # carries a dict contract-index -> (status, reason, broken info).
        site_lists = [results for results in self.site_results.values()
                      if results and results[0][0] == name]
        for index, stmt, _cond, text in requires:
            per_site = []
            for results in site_lists:
                site_statuses = [r[3].get(index) for r in results
                                 if isinstance(r[3], dict)]
                if not site_statuses:
                    # Site was marked unanalyzed as a whole.
                    per_site.append(("unproven", results[0][2], None))
                    continue
                broken = [s for s in site_statuses if s[0] == "broken"]
                if broken:
                    per_site.append(broken[0])
                elif all(s[0] == "proven" for s in site_statuses):
                    per_site.append(("proven", "", None))
                else:
                    reason = next(s[1] for s in site_statuses
                                  if s[0] != "proven")
                    per_site.append(("unproven", reason, None))
            broken = [s for s in per_site if s[0] == "broken"]
            if broken:
                _status, _reason, info = broken[0]
                call_line, shown = info
                self.broken.append(BrokenContract(
                    f'contract broken: requires {text} in function '
                    f'"{name}" — call at line {call_line} with '
                    f"counterexample: {shown} (verified); fix the call "
                    f"or strengthen the caller's requires / العقد مكسور؛ "
                    f"المثال المضاد: {shown}", stmt.lineno,
                    getattr(stmt, "col_offset", 0) + 1))
                self.statuses[(name, index)] = ("broken", "counterexample")
            elif all(s[0] == "proven" for s in per_site) \
                    and not self._path_overflow:
                self.statuses[(name, index)] = ("proven", "")
            elif all(s[0] == "proven" for s in per_site):
                self.statuses[(name, index)] = (
                    "unproven", "too many execution paths to prove "
                    "every call site")
            else:
                reason = next(s[1] for s in per_site if s[0] != "proven")
                self.statuses[(name, index)] = ("unproven", reason)

    # -- symbolic execution ---------------------------------------------------
    def _exec_block(self, stmts, paths, translator, mode, caller):
        finished = []
        active = paths
        for stmt in stmts:
            next_active = []
            for path in active:
                if path.returned is not None:
                    finished.append(path)
                    continue
                produced = self._exec_stmt(stmt, path, translator, mode,
                                           caller)
                for produced_path in produced:
                    if produced_path.returned is not None:
                        finished.append(produced_path)
                    else:
                        next_active.append(produced_path)
            if len(next_active) + len(finished) > _MAX_PATHS:
                if mode == "ensures":
                    raise Unsupported("too many execution paths to prove")
                self._path_overflow = True
                next_active = next_active[:_MAX_PATHS]
                finished = finished[:_MAX_PATHS]
                for path in next_active:
                    path.exact = False
            active = next_active
            if not active:
                break
        return finished + active

    def _exec_stmt(self, stmt, path, translator, mode, caller):
        if mode == "caller":
            self._analyze_stmt_calls(stmt, path, translator, caller)
        if isinstance(stmt, ir.Pass):
            return [path]
        if isinstance(stmt, ir.Return):
            if stmt.value is None:
                path.returned = ("void", None)
                return [path]
            if mode == "ensures":
                kind = translator.kind_of(stmt.value, path.env)
                if kind == "int":
                    value, safety, defs = translator.int_expr(
                        stmt.value, path.env)
                elif kind == "bool":
                    value, safety, defs = translator.bool_expr(
                        stmt.value, path.env)
                else:
                    raise Unsupported("return value is out of proof scope")
                path.assumptions = f_and([path.assumptions, defs])
                path.safety = _and_safety(path.safety, safety)
                path.returned = (kind, value)
            else:
                path.returned = ("void", None)
            return [path]
        if isinstance(stmt, ir.If):
            if mode == "ensures":
                cond, cond_safety, cond_defs = translator.bool_expr(
                    stmt.test, path.env)
                branches = []
                for taken, block in ((True, stmt.body),
                                     (False, stmt.orelse)):
                    branch = path.copy()
                    branch.assumptions = f_and([
                        branch.assumptions, cond_defs,
                        cond if taken else f_not(cond)])
                    branch.safety = _and_safety(branch.safety, cond_safety)
                    branches.extend(self._exec_block(
                        block, [branch], translator, mode, caller))
                    if len(branches) > _MAX_PATHS:
                        if mode == "ensures":
                            raise Unsupported(
                                "too many execution paths to prove")
                        self._path_overflow = True
                        branches = branches[:_MAX_PATHS]
                return branches
            try:
                cond, cond_safety, cond_defs = translator.bool_expr(
                    stmt.test, path.env)
            except Unsupported:
                cond, cond_safety, cond_defs = None, None, F_TRUE
                path.exact = False
            branches = []
            for taken, block in ((True, stmt.body), (False, stmt.orelse)):
                branch = path.copy()
                if self._contains_user_call(stmt.test):
                    branch.exact = False
                if cond is not None:
                    branch.assumptions = f_and([
                        branch.assumptions, cond_defs,
                        cond if taken else f_not(cond)])
                    branch.safety = _and_safety(branch.safety, cond_safety)
                else:
                    branch.safety = None
                branches.extend(self._exec_block(
                    block, [branch], translator, mode, caller))
                if len(branches) > _MAX_PATHS:
                    self._path_overflow = True
                    branches = branches[:_MAX_PATHS]
            return branches
        if isinstance(stmt, (ir.Assign, ir.AnnAssign, ir.AugAssign)):
            return [self._exec_assign(stmt, path, translator, mode)]
        if isinstance(stmt, ir.Assert):
            if mode == "ensures":
                raise Unsupported("assert inside a verified body is out "
                                  "of proof scope")
            try:
                cond, cond_safety, cond_defs = translator.bool_expr(
                    stmt.test, path.env)
                path.assumptions = f_and([path.assumptions, cond_defs, cond])
                path.safety = _and_safety(path.safety, cond_safety)
                if self._contains_user_call(stmt.test):
                    path.exact = False
            except Unsupported:
                path.exact = False
            return [path]
        if isinstance(stmt, ir.Expr):
            if mode == "ensures":
                raise Unsupported("expression statement inside a verified "
                                  "body is out of proof scope")
            self._note_expr_effects(stmt.value, path, translator)
            return [path]
        if isinstance(stmt, (ir.While, ir.For)):
            if mode == "ensures":
                raise Unsupported("loops are out of proof scope")
            for sub in ir.walk(stmt):
                if isinstance(sub, ir.Assign) and sub.targets and \
                        isinstance(sub.targets[0], ir.Name):
                    path.env[sub.targets[0].id] = ("unknown", None)
                elif isinstance(sub, (ir.AnnAssign, ir.AugAssign, ir.For)) \
                        and isinstance(sub.target, ir.Name):
                    path.env[sub.target.id] = ("unknown", None)
            path.exact = False
            path.safety = None
            return [path]
        if mode == "ensures":
            raise Unsupported(f"{type(stmt).__name__} inside a verified "
                              "body is out of proof scope")
        # Unknown statement in a caller: context becomes inexact.
        for sub in ir.walk(stmt):
            if isinstance(sub, ir.Assign) and sub.targets and \
                    isinstance(sub.targets[0], ir.Name):
                path.env[sub.targets[0].id] = ("unknown", None)
        path.exact = False
        path.safety = None
        return [path]

    def _exec_assign(self, stmt, path, translator, mode):
        if isinstance(stmt, ir.AugAssign):
            target = stmt.target
            if not isinstance(target, ir.Name):
                if mode == "ensures":
                    raise Unsupported("assignment target is out of proof scope")
                path.exact = False
                return path
            fake = ir.BinOp(left=ir.Name(id=target.id, ctx=ir.Load()),
                            op=stmt.op, right=stmt.value)
            return self._assign_value(target.id, fake, path, translator, mode)
        if isinstance(stmt, ir.AnnAssign):
            if not isinstance(stmt.target, ir.Name):
                if mode == "ensures":
                    raise Unsupported("assignment target is out of proof scope")
                path.exact = False
                return path
            if stmt.value is None:
                path.env[stmt.target.id] = ("unknown", None)
                if mode == "caller":
                    path.exact = False
                return path
            return self._assign_value(stmt.target.id, stmt.value, path,
                                      translator, mode)
        # Assign
        if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ir.Name):
            if mode == "ensures":
                raise Unsupported("assignment target is out of proof scope")
            for target in stmt.targets:
                for sub in ir.walk(target):
                    if isinstance(sub, ir.Name):
                        path.env[sub.id] = ("unknown", None)
            path.exact = False
            self._note_expr_effects(stmt.value, path, translator)
            return path
        return self._assign_value(stmt.targets[0].id, stmt.value, path,
                                  translator, mode)

    def _assign_value(self, target, value_node, path, translator, mode):
        kind = translator.kind_of(value_node, path.env)
        try:
            if kind == "int":
                value, safety, defs = translator.int_expr(value_node, path.env)
                path.env[target] = ("int", value)
            elif kind == "bool":
                formula, safety, defs = translator.bool_expr(
                    value_node, path.env)
                path.env[target] = ("bool", formula)
            else:
                raise Unsupported("assigned value is out of proof scope")
        except Unsupported:
            if mode == "ensures":
                raise
            path.env[target] = ("unknown", None)
            path.exact = False
            self._note_expr_effects(value_node, path, translator)
            return path
        path.assumptions = f_and([path.assumptions, defs])
        path.safety = _and_safety(path.safety, safety)
        if self._contains_user_call(value_node):
            path.exact = False
        return path

    def _note_expr_effects(self, node, path, translator):
        if self._contains_user_call(node):
            path.exact = False
            path.safety = None
            return
        # Pure expression: record its safety when translatable.
        kind = translator.kind_of(node, path.env)
        try:
            if kind == "int":
                _v, safety, defs = translator.int_expr(node, path.env)
            elif kind == "bool":
                _v, safety, defs = translator.bool_expr(node, path.env)
            elif isinstance(node, ir.Call) and isinstance(node.func, ir.Name) \
                    and node.func.id == "print":
                safety, defs = F_TRUE, F_TRUE
                for arg in node.args:
                    arg_kind = translator.kind_of(arg, path.env)
                    if arg_kind == "int":
                        _v, arg_safety, arg_defs = translator.int_expr(
                            arg, path.env)
                    elif arg_kind == "bool":
                        _v, arg_safety, arg_defs = translator.bool_expr(
                            arg, path.env)
                    else:
                        continue
                    safety = _and_safety(safety, arg_safety)
                    defs = f_and([defs, arg_defs])
            else:
                path.exact = False
                return
        except Unsupported:
            path.exact = False
            return
        path.assumptions = f_and([path.assumptions, defs])
        path.safety = _and_safety(path.safety, safety)

    def _contains_user_call(self, node):
        return any(isinstance(sub, ir.Call)
                   and isinstance(sub.func, ir.Name)
                   and sub.func.id in self.functions
                   for sub in ir.walk(node))

    # -- call-site analysis ---------------------------------------------------
    def _analyze_stmt_calls(self, stmt, path, translator, caller):
        if isinstance(stmt, (ir.While,)):
            self._mark_unanalyzed_calls(stmt, "call inside a loop")
            return
        if isinstance(stmt, ir.For):
            self._analyze_expr_calls(stmt.iter, path, translator, caller)
            for sub in stmt.body + stmt.orelse:
                self._mark_unanalyzed_calls(sub, "call inside a loop")
            return
        if isinstance(stmt, ir.If):
            self._analyze_expr_calls(stmt.test, path, translator, caller)
            return  # branch statements are analyzed as they execute
        if isinstance(stmt, ir.FunctionDef):
            self._mark_unanalyzed_calls(stmt, "call inside a nested function")
            return
        if not isinstance(stmt, (ir.Assign, ir.AnnAssign, ir.AugAssign,
                                 ir.Assert, ir.Expr, ir.Return, ir.Pass,
                                 ir.Break, ir.Continue)):
            self._mark_unanalyzed_calls(stmt, "call inside an unsupported "
                                        "statement")
            return
        # Simple statements: analyze calls in their expressions.
        for child in ir.iter_child_nodes(stmt):
            if isinstance(child, ir._Op):
                continue
            self._analyze_expr_calls(child, path, translator, caller)

    def _analyze_expr_calls(self, node, path, translator, caller,
                            guard=F_TRUE, guard_safety=F_TRUE,
                            guard_defs=F_TRUE, preceded_by_call=False):
        """Find user calls in an expression, with evaluation guards."""
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Name) \
                and node.func.id in self.functions:
            # Inner calls in the arguments evaluate first.
            inner_preceded = preceded_by_call
            for arg in node.args:
                self._analyze_expr_calls(arg, path, translator, caller,
                                         guard, guard_safety, guard_defs,
                                         inner_preceded)
                if self._contains_user_call(arg):
                    inner_preceded = True
            for keyword in node.keywords:
                self._analyze_expr_calls(keyword.value, path, translator,
                                         caller, guard, guard_safety,
                                         guard_defs, True)
            exact = path.exact and not inner_preceded \
                and not node.keywords
            self._analyze_call(node, path, translator, caller, guard,
                               guard_safety, guard_defs, exact)
            return
        if isinstance(node, ir.BoolOp):
            reached = guard
            reached_safety = guard_safety
            reached_defs = guard_defs
            preceded = preceded_by_call
            for value in node.values:
                self._analyze_expr_calls(value, path, translator, caller,
                                         reached, reached_safety,
                                         reached_defs, preceded)
                if self._contains_user_call(value):
                    preceded = True
                try:
                    formula, safety, defs = translator.bool_expr(
                        value, path.env)
                except Unsupported:
                    # Guard unknown: later calls get an inexact context
                    # via a false guard marker handled by exact flag.
                    reached = None
                    continue
                if reached is not None:
                    if isinstance(node.op, ir.And):
                        reached = f_and([reached, formula])
                    else:
                        reached = f_and([reached, f_not(formula)])
                    reached_safety = _and_safety(reached_safety, safety)
                    reached_defs = f_and([reached_defs, defs])
            return
        if isinstance(node, ir.IfExp):
            self._analyze_expr_calls(node.test, path, translator, caller,
                                     guard, guard_safety, guard_defs,
                                     preceded_by_call)
            try:
                cond, cond_safety, cond_defs = translator.bool_expr(
                    node.test, path.env)
            except Unsupported:
                cond = None
            for branch, taken in ((node.body, True), (node.orelse, False)):
                if cond is None or guard is None:
                    self._analyze_expr_calls(
                        branch, path, translator, caller, None, None,
                        guard_defs, True)
                else:
                    self._analyze_expr_calls(
                        branch, path, translator, caller,
                        f_and([guard, cond if taken else f_not(cond)]),
                        _and_safety(guard_safety, cond_safety),
                        f_and([guard_defs, cond_defs]),
                        preceded_by_call
                        or self._contains_user_call(node.test))
            return
        preceded = preceded_by_call
        for child in ir.iter_child_nodes(node):
            if isinstance(child, ir._Op):
                continue
            self._analyze_expr_calls(child, path, translator, caller,
                                     guard, guard_safety, guard_defs,
                                     preceded)
            if self._contains_user_call(child):
                preceded = True

    def _analyze_call(self, node, path, translator, caller, guard,
                      guard_safety, guard_defs, exact):
        name = node.func.id
        sig = self.functions[name]
        contracts = self.contracts_of(name)
        requires = [(i, stmt, cond, text)
                    for i, (kind, stmt, cond, text) in enumerate(contracts)
                    if kind == "requires"]
        if not requires:
            return
        results = {}
        scope = translator.scope
        if len(node.args) != len(sig.params) or node.keywords:
            for index, _stmt, _cond, _text in requires:
                results[index] = ("unproven",
                                  "call shape is out of proof scope", None)
            self.site_results.setdefault(id(node), []).append(
                (name, "unproven", "call shape", results))
            return
        if guard is None:
            exact = False
            guard, guard_safety = F_TRUE, None
        context = f_and([path.assumptions, guard_defs, guard])
        preceding_safety = _and_safety(path.safety, guard_safety)
        for index, _stmt, cond, _text in requires:
            try:
                results[index] = self._check_requires_one(
                    name, sig, cond, node, path, translator, caller,
                    context, preceding_safety, exact)
            except Exception:
                results[index] = ("unproven", "prover limit reached", None)
        self.site_results.setdefault(id(node), []).append(
            (name, "site", "", results))

    def _check_requires_one(self, name, sig, cond, node, path, translator,
                            caller, context, preceding_safety, exact):
        referenced = {sub.id for sub in ir.walk(cond)
                      if isinstance(sub, ir.Name)}
        env = {}
        arg_values = {}   # pname -> (kind, lin-or-formula)
        safety_parts = []
        defs = []
        for (pname, ptype, _mut), arg in zip(sig.params, node.args):
            if pname not in referenced:
                if self._contains_user_call(arg):
                    exact = False
                continue
            if ptype not in ("int", "bool"):
                return ("unproven",
                        f'parameter "{pname}" of type {ptype} is out of '
                        "proof scope", None)
            try:
                if ptype == "int":
                    value, arg_safety, arg_defs = translator.int_expr(
                        arg, path.env)
                    env[pname] = ("int", value)
                    arg_values[pname] = ("int", value)
                else:
                    formula, arg_safety, arg_defs = translator.bool_expr(
                        arg, path.env)
                    env[pname] = ("bool", formula)
                    arg_values[pname] = ("bool", formula)
            except Unsupported as e:
                return ("unproven", f"call at line {node.lineno}: {e}", None)
            safety_parts.append(arg_safety)
            defs.append(arg_defs)
            if self._contains_user_call(arg):
                exact = False
        try:
            formula, cond_safety, cond_defs = translator.bool_expr(cond, env)
        except Unsupported as e:
            return ("unproven", str(e), None)
        defs.append(cond_defs)
        safety = cond_safety
        for part in safety_parts:
            safety = _and_safety(safety, part)
        full_context = f_and([context] + defs)
        assumed_safety = preceding_safety if preceding_safety is not None \
            else F_TRUE
        # Broken: exact context, everything evaluates safely, and the
        # requires condition is false.
        if exact and safety is not None and preceding_safety is not None:
            query = f_and([full_context, preceding_safety, safety,
                           f_not(formula)])
            status, model = solve(query, translator.scope.bounds)
            if status == "sat":
                shown_values = {}
                for pname, (kind, value) in arg_values.items():
                    if kind == "int":
                        shown_values[pname] = lin_eval(value, model)
                    else:
                        shown_values[pname] = formula_eval(value, model)
                # Re-check by evaluating the contract on those values.
                try:
                    violated = not concrete_bool(cond, shown_values)
                except _ConcreteFail:
                    violated = False
                if violated:
                    caller_name, caller_sig, scope = caller
                    parts = []
                    if caller_sig is not None:
                        for pname, ptype, _mut in caller_sig.params:
                            if ptype in ("int", "bool"):
                                raw = model.get(
                                    scope.param_var(pname, ptype), 0)
                                shown = bool(raw) if ptype == "bool" else raw
                                parts.append(f"{pname}={shown!r}")
                    for pname, _ptype, _mut in sig.params:
                        if pname in shown_values and \
                                f"{pname}=" not in " ".join(parts):
                            parts.append(
                                f"{pname}={shown_values[pname]!r}")
                    return ("broken", "", (node.lineno, ", ".join(parts)))
        # Proven: contract and safety hold under the context.
        if safety is None:
            return ("unproven",
                    f"call at line {node.lineno}: argument evaluation "
                    "safety is not known (nested call)", None)
        cond_status, _ = solve(
            f_and([full_context, assumed_safety, f_not(formula)]),
            translator.scope.bounds)
        safety_status, _ = solve(
            f_and([full_context, assumed_safety, f_not(safety)]),
            translator.scope.bounds)
        if cond_status == "unsat" and safety_status == "unsat":
            return ("proven", "", None)
        if cond_status == "unknown" or safety_status == "unknown":
            return ("unproven", "prover limit reached", None)
        if cond_status == "unsat":
            return ("unproven",
                    f"call at line {node.lineno}: overflow is possible "
                    "in the arguments or the contract, so it is not "
                    "proven on i64", None)
        if not exact:
            return ("unproven",
                    f"call at line {node.lineno}: context is not exact "
                    "(loop, ui state or another call), so the contract "
                    "is not proven there", None)
        return ("unproven",
                f"call at line {node.lineno} is not proven", None)


def verify_contracts(compiler):
    """Run verification; returns (report_lines, verifier).

    Raises BrokenContract when a contract is proven broken with a
    verified counterexample.
    """
    verifier = Verifier(compiler)
    lines = verifier.verify()
    return lines, verifier
