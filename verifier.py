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

A `requires` counterexample is only `broken` when execution really
reaches the call: the safety (no overflow / division by zero) of
*every* argument -- including arguments the condition does not
mention -- and of every preceding sibling expression in the same
expression is part of the counterexample query, and the candidate
is re-checked by concretely executing the caller context up to the
call.  If any of that cannot be established, the contract degrades
to `unproven`, never to a phantom `broken`.

Safety is three-valued throughout: a formula, or None for "not
known" (a user call, whose failure modes are not modeled -- e.g.
the condition of `1 if f(x) > 0 else 2`).  Every combination of
safety values goes through `_and_safety` / `_conditional_safety`,
which propagate None; unknown safety degrades the affected contract
to declared `unproven` with its runtime check kept.  It is never
passed to the formula combinators (that was a raw `TypeError` crash
on conditional expressions whose condition contained a call) and
never silently dropped (that would be a false proof).

Constant folding is size-capped before any big arithmetic happens
(a nested `2**64` tower degrades to `unproven` / an explicit
constant-overflow rejection, never a hang), and the whole verifier
runs under one total time budget per build: when it is exhausted
the remaining contracts degrade to `unproven` with that reason
instead of accumulating per-query time without bound.

Translation itself never duplicates a subformula exponentially.
Any formula that a construction would mention more than once (the
condition of a conditional expression, both sides of a bool
equality, `and`/`or` operands and their short-circuit reachability
guards, `int(bool)`, branch guards, ...) is first *shared*: above a
small size threshold it is replaced by a fresh bool variable with
one shared equivalence definition, so nesting a conditional inside
its own condition (or reusing a bool local twice per assignment,
or chaining bool equalities) grows the formula linearly, not by
doubling per level.  On top of that, every translation entry point
(`int_expr` / `bool_expr` / `expr_safety` and the formula-building
sites around them) checks a formula-size cap, a total translation
work cap and the build deadline; exceeding any of them degrades
the affected contract to declared `unproven` (size/time reason,
runtime check kept), never a hang and never a false proof.  The
concrete counterexample evaluator likewise evaluates each
subexpression exactly once.
"""

from fractions import Fraction
import math
import time

import diagnostics
import frontend as ir

I64_MIN = -(2 ** 63)
I64_MAX = 2 ** 63 - 1


class Unsupported(Exception):
    """Expression/statement outside the prover's declared scope."""


class BrokenContract(Exception):
    def __init__(self, message, line, col=1, file=None, related=None,
                 message_en=None, message_ar=None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col
        self.file = file
        # Milestone 5.0: a broken contract is one structured
        # Diagnostic (ONX-E3001 ensures / ONX-E3002 requires, with
        # the counterexample and call site in data/related).  The
        # primary span is the contract statement in its own file
        # (an imported module's ensures points into that module,
        # not into the entry file at the same line number), and a
        # requires related span is the actual call site -- its
        # line, column and file -- supplied by the caller, never
        # reconstructed from the message text at column 1 of the
        # contract's file.
        # Both halves are constructed by the caller, so the
        # counterexample (which may carry unquoted Arabic
        # parameter names) survives in message.en and
        # message.ar alike instead of depending on a text split.
        self.diagnostic = diagnostics.make_diagnostic(
            message, line=line, col=col, hint="contract",
            file=file, related=related or [],
            message_en=message_en, message_ar=message_ar)


class _SolverLimit(Exception):
    pass


class _ProverLimit(Exception):
    """Whole-build prover limit (deadline / translation work cap).

    Unlike `Unsupported` (one expression out of scope, other
    contracts may still prove), this aborts the current phase:
    whatever is left degrades to declared unproven with this
    reason.  It is deliberately not an `Unsupported` subclass, so
    the many `except Unsupported` sites that mark a context
    inexact and continue cannot swallow it and keep translating
    past the budget.
    """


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


# f_and/f_or/f_not/f_implies take formulas only, never None.  A
# safety value may be None ("not known": a user call can fail in
# ways the prover does not model); safety values are combined only
# through _and_safety / _conditional_safety below, which propagate
# None as unknown safety.  Unknown safety degrades the affected
# contract to declared *unproven* (runtime check kept) downstream --
# it must never reach f_and (a raw TypeError crash) and never be
# silently dropped (that would be a false proof).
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


def bool_var_formula(var):
    """Formula `var is true` for a bool variable bounded to 0..1
    in its scope: one atom (var >= 1) instead of an equality
    conjunction, so mentioning/negating a bool variable is O(1)
    and the solver branches on single atoms."""
    return ("le", {var: -1}, -1)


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


# Translation size/work caps.  A formula above the share threshold
# is never mentioned twice by a construction: it is replaced by a
# fresh bool variable with one shared definition (Translator._share),
# so nested conditionals / bool equalities / reused bool locals grow
# linearly.  A single translated formula above the node cap, or a
# whole build above the translation work cap, degrades to declared
# unproven instead of hanging the build.
_SHARE_THRESHOLD = 32
_MAX_FORMULA_NODES = 16384
_MAX_TRANSLATION_WORK = 300000
_MAX_LIN_VARS = 4096
_MAX_LIN_BITS = 1024
_MAX_CALL_INLINE_DEPTH = 32

_SIZE_REASON = ("formula too large to prove (prover size limit); "
                "not proven")
_WORK_REASON = ("prover size limit for this build exceeded "
                "(translation work cap); not proven")


def _formula_size(formula, cap=_MAX_FORMULA_NODES, cache=None):
    """Tree-unfolding node count of a formula, capped at cap + 1.

    Shared subformulas (the same object mentioned twice, e.g. a
    bool local's formula reused by name) count once per mention --
    that unfolding is what the solver and `f_not` would traverse --
    but the measurement itself visits each distinct node once
    (memoized by identity; every node stays reachable from the
    root while measuring, so identities are stable), reuses the
    caller's cache of already-measured subformulas (so checking
    every translation result stays linear, not quadratic in the
    nesting depth), and stops early once the cap is exceeded.
    Returns (size, visited).
    """
    memo = {}
    stack = [(formula, False)]
    visited = 0
    while stack:
        node, expanded = stack.pop()
        nid = id(node)
        if nid in memo:
            continue
        if cache is not None:
            cached = cache.get(nid)
            if cached is not None and cached[0] is node:
                memo[nid] = cached[1]
                continue
        visited += 1
        if visited > 2 * (cap + 1):
            # Distinct nodes alone already exceed the cap (each
            # distinct node contributes at least one to the
            # unfolding), so the size is over the cap.
            return cap + 1, visited
        kind = node[0]
        if kind in ("true", "false"):
            memo[nid] = 1
        elif kind == "le":
            memo[nid] = min(1 + len(node[1]), cap + 1)
        elif not expanded:
            stack.append((node, True))
            for part in node[1]:
                if id(part) not in memo:
                    stack.append((part, False))
        else:
            total = 1
            for part in node[1]:
                total += memo[id(part)]
                if total > cap:
                    break
            memo[nid] = min(total, cap + 1)
        if cache is not None and nid in memo:
            cache[nid] = (node, memo[nid])
    return memo[id(formula)], visited


# ---------------------------------------------------------------------------
# Solver: DPLL over disjunctions + Fourier-Motzkin + integer branching.
# Returns ('sat', model) | ('unsat', None) | ('unknown', None).
# ---------------------------------------------------------------------------

_MAX_CONSTRAINTS = 600
_MAX_COEFF_BITS = 256
# Constant folding cap: folded constants stay below this many bits,
# checked before the arithmetic, in **, * and + alike.
_MAX_CONST_BITS = 256


def _fm_rational_model(atoms, bounds, deadline=None):
    """Rational model for a conjunction of atoms, or None if unsat.

    Raises _SolverLimit when the problem grows past the caps; the
    caller turns that into 'unknown' (unproven), never a guess.
    """
    # Constraints stay in plain ints whenever the atoms
    # and bounds are integral (the compiler's formulas
    # always are): Fourier-Motzkin combination is
    # multiplication and addition, so integral
    # coefficients stay integral through every
    # elimination, and only the model-reconstruction
    # bound expressions below divide (as exact
    # Fractions).  Wrapping every coefficient in a
    # Fraction taxed each solver query -- the easy
    # ensures of stdlib/nums.onx alone spent ~90ms of
    # the 0.2s check budget there (run 94).  The
    # arithmetic, caps, elimination order and results
    # are identical; a non-integral coefficient still
    # rides as a Fraction exactly as before.
    def _exact(value):
        if type(value) is int:
            return value
        fraction = Fraction(value)
        return fraction.numerator \
            if fraction.denominator == 1 else fraction

    constraints = []  # (coeffs dict var->int/Fraction, rhs)
    seen_vars = set()
    for _kind, coeffs, rhs in atoms:
        seen_vars.update(coeffs)
        constraints.append(
            ({v: _exact(c) for v, c in coeffs.items() if c},
             _exact(rhs)))
    for var, (lo, hi) in bounds.items():
        if var in seen_vars:
            constraints.append(({var: 1}, _exact(hi)))
            constraints.append(({var: -1}, _exact(-lo)))

    def _bits(value):
        if type(value) is int:
            return value.bit_length()
        return max(value.numerator.bit_length(),
                   value.denominator.bit_length())

    def normalize(cons):
        out = {}
        for coeffs, rhs in cons:
            coeffs = {v: c for v, c in coeffs.items() if c != 0}
            if not coeffs:
                if rhs < 0:
                    return None
                continue
            if _bits(rhs) > _MAX_COEFF_BITS * 4:
                raise _SolverLimit()
            for c in coeffs.values():
                if _bits(c) > _MAX_COEFF_BITS:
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
        if deadline is not None and time.monotonic() > deadline:
            raise _SolverLimit()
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
            c = coeffs.get(var, 0)
            if c == 0:
                rest.append((coeffs, rhs))
                continue
            others = {v: a for v, a in coeffs.items() if v != var}
            # c*var + others <= rhs  ->  var bound (rhs - others) / c
            # Exact division: Fraction(int, int), never float.
            if type(c) is int:
                bound = ({v: Fraction(-a, c) if type(a) is int
                          else -a / c
                          for v, a in others.items()},
                         Fraction(rhs, c)
                         if type(rhs) is int else rhs / c)
            else:
                bound = ({v: -a / c for v, a in others.items()},
                         rhs / c)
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
                        coeffs[v] = coeffs.get(v, 0) + (-cn) * a
                for v, a in n_coeffs.items():
                    if v != var:
                        coeffs[v] = coeffs.get(v, 0) + cp * a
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
        model = _fm_rational_model(atoms, bounds, deadline=budget[1])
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


_QUERY_NODE_BUDGET = 4000
_QUERY_TIME_BUDGET = 2.0
# One total budget for the whole verifier run (one build), not per
# query: many hard contracts must not accumulate time linearly.
_TOTAL_TIME_BUDGET = 10.0


def solve(formula, bounds, budget=None):
    """Decide a formula; bounds maps var -> (lo, hi) inclusive."""
    if budget is None:
        budget = [_QUERY_NODE_BUDGET,
                  time.monotonic() + _QUERY_TIME_BUDGET]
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
        # id(formula) -> (formula, shared atom, shared definition):
        # sharing the same large formula object again (a reused
        # bool local) reuses the one definition instead of copying
        # the formula into a new equivalence every time.  The
        # formula reference is kept so its id cannot be recycled.
        self.shared = {}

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


def _conditional_safety(cond, cond_safety, a_safety, b_safety):
    """Safety of `a if cond else b` from the parts' safeties.

    The condition always evaluates, so its safety is unconditional;
    each branch's safety is conditional on that branch being taken.
    If any part's safety is unknown (None -- e.g. the condition
    contains a user call, `1 if f(x) > 0 else 2`), the whole
    conditional's safety is unknown: None, which callers turn into
    declared unproven, never a crash and never a false proof.

    `cond` is mentioned twice here (once negated), so callers must
    pass it through `Translator._share` first: a large condition
    arrives as a small shared atom, never duplicated.
    """
    if cond_safety is None or a_safety is None or b_safety is None:
        return None
    return f_and([cond_safety,
                  f_implies(cond, a_safety),
                  f_implies(f_not(cond), b_safety)])


class Translator:
    def __init__(self, verifier, scope, allow_calls):
        self.v = verifier
        self.scope = scope
        self.allow_calls = allow_calls
        self.inline_depth = 0

    def _display(self, name):
        """Programmer-written name for a reason string.

        An imported definition's internal ``helper__f`` must
        never leak into an unproven-contract reason (W8002) or
        the human contract report; the stamped display name is
        ``helper.f``.  A name that is not a known function
        (a builtin the prover does not model) stays as written.
        """
        if name in self.v.functions:
            return self.v.display_name(name)
        # A struct/enum definition named in a contract reaches
        # here under its internal name too; the compiler's
        # display map covers every definition kind.
        return self.v.c._display_name(name)

    # -- size / sharing guards ----------------------------------------------
    # Every construction that would mention a subformula more than
    # once goes through _share first, and every translation result
    # is size-checked by the int_expr/bool_expr wrappers.  Together
    # with the verifier's work/deadline accounting at each entry
    # point, translation is linear in the source, never exponential.
    def _size(self, formula):
        return self.v._formula_size(formula)

    def _share(self, formula):
        """(small formula, definition) equivalent to `formula`.

        Small formulas pass through unchanged (small contracts keep
        exactly the formulas they had).  A large formula is replaced
        by a fresh bool variable with one shared equivalence
        definition, so mentioning the result any number of times
        costs O(1) each instead of duplicating -- and negating --
        the whole subformula per mention.  Sharing the same formula
        object again reuses the cached definition.
        """
        if formula[0] in ("true", "false", "le"):
            return formula, F_TRUE
        if self._size(formula) <= _SHARE_THRESHOLD:
            return formula, F_TRUE
        cached = self.scope.shared.get(id(formula))
        if cached is not None and cached[0] is formula:
            return cached[1], cached[2]
        if self._size(formula) > _MAX_FORMULA_NODES:
            raise _ProverLimit(_SIZE_REASON)
        # The equivalence mentions the formula twice, once negated:
        # account that traversal against the work cap.
        self.v._account_work(self._size(formula))
        var = self.scope.fresh("bool")
        atom = bool_var_formula(var)
        defs = f_and([f_implies(atom, formula),
                      f_implies(formula, atom)])
        self.scope.shared[id(formula)] = (formula, atom, defs)
        return atom, defs

    def _neg(self, formula):
        """f_not with its traversal accounted against the work cap."""
        self.v._account_work(min(self._size(formula),
                                 _MAX_FORMULA_NODES))
        return f_not(formula)

    def _check_result(self, result, is_int):
        value, safety, defs = result
        if is_int:
            coeffs, const = value
            if len(coeffs) > _MAX_LIN_VARS or \
                    abs(const).bit_length() > _MAX_LIN_BITS or \
                    any(abs(c).bit_length() > _MAX_LIN_BITS
                        for c in coeffs.values()):
                raise Unsupported("coefficients grew too large to prove")
            self.v._account_work(len(coeffs))
        elif self._size(value) > _MAX_FORMULA_NODES:
            raise Unsupported(_SIZE_REASON)
        for formula in (safety, defs):
            if formula is not None and \
                    self._size(formula) > _MAX_FORMULA_NODES:
                raise Unsupported(_SIZE_REASON)
        # Flattening copies in the constructions above are
        # proportional to the top-level part counts.
        if not is_int:
            self.v._account_join(value)
        self.v._account_join(safety)
        self.v._account_join(defs)
        return result

    # -- kind inference ----------------------------------------------------
    def kind_of(self, node, env):
        self.v._account_work(1)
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
        # Deadline/work accounting at every translation entry, and
        # a size check on every result: no translation path (this
        # one, bool_expr, expr_safety) can run past the build
        # budget or build an unbounded formula.
        self.v._account_work(1)
        return self._check_result(self._int_expr(node, env), True)

    def _int_expr(self, node, env):
        lit = _int_literal(node)
        if lit is not None:
            if abs(lit).bit_length() > _MAX_CONST_BITS:
                raise Unsupported("constant is too large to prove")
            value = lin_const(lit)
            return value, safety_i64(value), F_TRUE
        if isinstance(node, ir.Name):
            entry = env.get(node.id)
            if entry is None or entry[0] != "int":
                raise Unsupported(
                    f'"{self._display(node.id)}" is not a known '
                    f'int here')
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
            # The condition is mentioned in both implications and
            # twice in the safety: share it so a conditional nested
            # in its own condition stays linear.
            cond, share_defs = self._share(cond)
            a, a_safety, a_defs = self.int_expr(node.body, env)
            b, b_safety, b_defs = self.int_expr(node.orelse, env)
            var = self.scope.fresh("int")
            result = lin_var(var)
            defs = f_and([
                cond_defs, share_defs,
                f_implies(cond, f_and([a_defs,
                                       compare_formula(ir.Eq(), result, a)])),
                f_implies(self._neg(cond),
                           f_and([b_defs,
                                  compare_formula(ir.Eq(), result, b)])),
            ])
            safety = _conditional_safety(cond, cond_safety,
                                         a_safety, b_safety)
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
        # Linear-expression dict copies below are proportional to
        # the operand sizes; account them so repeated reuse of a
        # wide linear expression cannot accumulate unbounded work.
        self.v._account_work(len(left[0]) + len(right[0]))
        safety = _and_safety(l_safety, r_safety)
        defs = f_and([l_defs, r_defs])
        if lin_is_const(left) and lin_is_const(right):
            a, b = left[1], right[1]
            # Size cap BEFORE folding: a nested 2**64 tower (or a
            # huge literal product) must degrade to unproven, never
            # compute giant integers and hang the build.
            if abs(a).bit_length() > _MAX_CONST_BITS or \
                    abs(b).bit_length() > _MAX_CONST_BITS:
                raise Unsupported("constant is too large to prove")
            if isinstance(op, (ir.Add, ir.Sub)):
                if max(abs(a).bit_length(),
                       abs(b).bit_length()) + 1 > _MAX_CONST_BITS:
                    raise Unsupported("constant is too large to prove")
                value = a + b if isinstance(op, ir.Add) else a - b
            elif isinstance(op, ir.Mult):
                if a and b and abs(a).bit_length() + \
                        abs(b).bit_length() > _MAX_CONST_BITS:
                    raise Unsupported("constant is too large to prove")
                value = a * b
            elif isinstance(op, (ir.FloorDiv, ir.Mod)):
                if b == 0:
                    return lin_const(0), F_FALSE, defs
                value = a // b if isinstance(op, ir.FloorDiv) else a % b
            elif isinstance(op, ir.Pow):
                if b < 0 or b > 64:
                    raise Unsupported("power is out of proof scope")
                if abs(a) > 1 and b * abs(a).bit_length() > \
                        _MAX_CONST_BITS:
                    raise Unsupported("constant is too large to prove")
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
            const_side = left if lin_is_const(left) else \
                right if lin_is_const(right) else None
            if const_side is not None and \
                    abs(const_side[1]).bit_length() > 72:
                raise Unsupported("coefficients grew too large to prove")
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
        if abs(d).bit_length() > _MAX_CONST_BITS:
            raise Unsupported("constant is too large to prove")
        if d == 0:
            return lin_const(0), F_FALSE, defs
        self.v._account_work(len(left[0]))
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
                # abs/min/max mention each argument's linear
                # expression a constant number of times (the result
                # is a fresh variable, so nesting stays linear);
                # account the dict copies.
                self.v._account_work(len(value[0]))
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
                formula, share_defs = self._share(formula)
                var = self.scope.fresh("bool")
                result = lin_var(var)
                defs = f_and([defs, share_defs,
                              f_implies(formula,
                                        compare_formula(ir.Eq(), result,
                                                        lin_const(1))),
                              f_implies(self._neg(formula),
                                        compare_formula(ir.Eq(), result,
                                                        lin_const(0)))])
                return result, safety, defs
            raise Unsupported("int(...) conversion is out of proof scope")
        if name in self.v.functions:
            if not self.allow_calls:
                raise Unsupported(
                    f'call to "{self._display(name)}" inside a '
                    "verified body is out of proof scope")
            value, defs = self._user_call(node, env, "int")
            return value, None, defs
        raise Unsupported(f'call to "{self._display(name)}" '
                          "is out of proof scope")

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
        # Inlining a callee's ensures per call site can multiply:
        # f_n's ensures mentioning f_{n-1} twice re-translates
        # f_{n-1}'s ensures twice, and so on.  The work cap bounds
        # the total, and this depth cap bounds the recursion; past
        # it the ensures is simply not inlined (weaker definitions,
        # declared unproven downstream), never a hang or a crash.
        if self.inline_depth >= _MAX_CALL_INLINE_DEPTH:
            raise Unsupported("call nesting is too deep to prove")
        self.inline_depth += 1
        try:
            return self._user_call_inner(node, env, want_kind, sig)
        finally:
            self.inline_depth -= 1

    def _user_call_inner(self, node, env, want_kind, sig):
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
                else ("bool", bool_var_formula(var)))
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
        return bool_var_formula(var), f_and(defs)

    # -- bool expressions ---------------------------------------------------
    def bool_expr(self, node, env):
        self.v._account_work(1)
        return self._check_result(self._bool_expr(node, env), False)

    def _bool_expr(self, node, env):
        if isinstance(node, ir.Constant) and isinstance(node.value, bool):
            return (F_TRUE if node.value else F_FALSE), F_TRUE, F_TRUE
        if isinstance(node, ir.Name):
            entry = env.get(node.id)
            if entry is None or entry[0] != "bool":
                raise Unsupported(
                    f'"{self._display(node.id)}" is not a known '
                    f'bool here')
            return entry[1], F_TRUE, F_TRUE
        if isinstance(node, ir.UnaryOp) and isinstance(node.op, ir.Not):
            formula, safety, defs = self.bool_expr(node.operand, env)
            return self._neg(formula), safety, defs
        if isinstance(node, ir.BoolOp):
            formulas, safeties, defs_list = [], [], []
            share_defs_list = []
            for value in node.values:
                formula, safety, defs = self.bool_expr(value, env)
                # Each operand is mentioned in the result and again
                # in the reachability guard of every later operand:
                # share large operands (e.g. a reused bool local,
                # `b and b` chained through assignments) so that
                # stays linear instead of doubling per assignment.
                formula, share_defs = self._share(formula)
                formulas.append(formula)
                safeties.append(safety)
                defs_list.append(defs)
                share_defs_list.append(share_defs)
            is_and = isinstance(node.op, ir.And)
            result = f_and(formulas) if is_and else f_or(formulas)
            # Later operands only evaluate when the earlier ones do
            # not decide the result: their safety/definitions are
            # conditional on being reached.  The shared definitions
            # are pure equivalences for fresh variables, so they
            # hold unconditionally.  The guard itself is shared
            # whenever it grows large, so mentioning it in every
            # later implication stays O(1) per operand.
            safety_parts = []
            def_parts = list(share_defs_list)
            reached = F_TRUE
            safety_unknown = False
            for formula, safety, defs in zip(formulas, safeties, defs_list):
                reached, reached_defs = self._share(reached)
                def_parts.append(reached_defs)
                if safety is None:
                    safety_unknown = True
                else:
                    safety_parts.append(f_implies(reached, safety))
                def_parts.append(f_implies(reached, defs))
                if is_and:
                    reached = f_and([reached, formula])
                else:
                    reached = f_and([reached, self._neg(formula)])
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
                self.v._account_work(len(a[0]) + len(b[0]))
                return (compare_formula(op, a, b),
                        _and_safety(a_safety, b_safety),
                        f_and([a_defs, b_defs]))
            if left_kind == "bool" and right_kind == "bool" \
                    and isinstance(op, (ir.Eq, ir.NotEq)):
                a, a_safety, a_defs = self.bool_expr(node.left, env)
                b, b_safety, b_defs = self.bool_expr(node.comparators[0], env)
                # Equivalence mentions both sides twice (once
                # negated): share large sides so chained bool
                # equalities stay linear.
                a, a_share = self._share(a)
                b, b_share = self._share(b)
                equal = f_and([f_implies(a, b), f_implies(b, a)])
                return (equal if isinstance(op, ir.Eq)
                        else self._neg(equal),
                        _and_safety(a_safety, b_safety),
                        f_and([a_defs, b_defs, a_share, b_share]))
            raise Unsupported("comparison is out of proof scope")
        if isinstance(node, ir.IfExp):
            cond, cond_safety, cond_defs = self.bool_expr(node.test, env)
            # The condition is mentioned in the result, the safety
            # and the definitions, each time once positively and
            # once negated: share it (fresh bool variable + one
            # definition) so a conditional nested in its own
            # condition grows linearly, not by doubling per level.
            cond, share_defs = self._share(cond)
            a, a_safety, a_defs = self.bool_expr(node.body, env)
            b, b_safety, b_defs = self.bool_expr(node.orelse, env)
            result = f_or([f_and([cond, a]), f_and([self._neg(cond), b])])
            safety = _conditional_safety(cond, cond_safety,
                                         a_safety, b_safety)
            defs = f_and([cond_defs, share_defs, f_implies(cond, a_defs),
                          f_implies(self._neg(cond), b_defs)])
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
                    raise Unsupported(
                        f'call to "{self._display(name)}" inside a '
                        "verified body is out of proof scope")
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


def _concrete_typed(node, env):
    """Evaluate an int/bool expression concretely, exactly once.

    Returns an int (never bool) or a bool.  Each subexpression is
    evaluated a single time: the previous try-int-then-bool
    dispatch re-evaluated a conditional's test on the second
    attempt, which doubles per nesting level for a bool conditional
    nested in its own condition -- the same exponential shape as
    the translator duplication, in counterexample validation.
    """
    lit = _int_literal(node)
    if lit is not None:
        return _check_i64(lit)
    if isinstance(node, ir.Constant) and isinstance(node.value, bool):
        return node.value
    if isinstance(node, ir.Name):
        value = env.get(node.id)
        if isinstance(value, bool) or isinstance(value, int):
            return value
        raise _ConcreteFail("not an int/bool")
    if isinstance(node, ir.UnaryOp):
        value = _concrete_typed(node.operand, env)
        if isinstance(node.op, ir.Not):
            if not isinstance(value, bool):
                raise _ConcreteFail("not a bool")
            return not value
        if isinstance(value, bool) or not isinstance(value, int):
            raise _ConcreteFail("not an int")
        if isinstance(node.op, ir.USub):
            return _check_i64(-value)
        if isinstance(node.op, ir.UAdd):
            return value
        if isinstance(node.op, ir.Invert):
            return _check_i64(~value)
        raise _ConcreteFail("unary")
    if isinstance(node, ir.BinOp):
        a = _concrete_typed(node.left, env)
        b = _concrete_typed(node.right, env)
        if isinstance(a, bool) or isinstance(b, bool):
            raise _ConcreteFail("not an int")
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
            if abs(a) > 1 and b * abs(a).bit_length() > _MAX_CONST_BITS:
                raise _ConcreteFail("overflow")
            return _check_i64(a ** b)
        raise _ConcreteFail("binop")
    if isinstance(node, ir.BoolOp):
        is_and = isinstance(node.op, ir.And)
        result = is_and
        for value_node in node.values:
            value = _concrete_typed(value_node, env)
            if not isinstance(value, bool):
                raise _ConcreteFail("not a bool")
            result = value
            if is_and and not value:
                return False
            if not is_and and value:
                return True
        return result
    if isinstance(node, ir.Compare) and len(node.ops) == 1:
        a = _concrete_typed(node.left, env)
        b = _concrete_typed(node.comparators[0], env)
        if isinstance(a, bool) != isinstance(b, bool):
            raise _ConcreteFail("compare types differ")
        op = node.ops[0]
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
        cond = _concrete_typed(node.test, env)
        if not isinstance(cond, bool):
            raise _ConcreteFail("not a bool")
        branch = node.body if cond else node.orelse
        return _concrete_typed(branch, env)
    if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
        name = node.func.id
        if name == "abs" and len(node.args) == 1:
            return _check_i64(abs(concrete_int(node.args[0], env)))
        if name in ("min", "max") and len(node.args) >= 2:
            values = [concrete_int(arg, env) for arg in node.args]
            return min(values) if name == "min" else max(values)
        if name == "int" and len(node.args) == 1:
            value = _concrete_typed(node.args[0], env)
            return (1 if value else 0) if isinstance(value, bool) else value
        if name == "bool" and len(node.args) == 1:
            value = _concrete_typed(node.args[0], env)
            return value if isinstance(value, bool) else value != 0
    raise _ConcreteFail("unsupported")


def concrete_int(node, env):
    value = _concrete_typed(node, env)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ConcreteFail("not an int")
    return value


def concrete_bool(node, env):
    value = _concrete_typed(node, env)
    if not isinstance(value, bool):
        raise _ConcreteFail("not a bool")
    return value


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
                return ("return", _concrete_typed(stmt.value, env))
            if isinstance(stmt, ir.Assign) and len(stmt.targets) == 1 \
                    and isinstance(stmt.targets[0], ir.Name):
                env[stmt.targets[0].id] = _concrete_typed(stmt.value, env)
                continue
            if isinstance(stmt, ir.AnnAssign) \
                    and isinstance(stmt.target, ir.Name) \
                    and stmt.value is not None:
                env[stmt.target.id] = _concrete_typed(stmt.value, env)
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
# Reachability: safety of expressions whose value is out of proof
# scope, and concrete execution of a caller context up to a call.
# A `requires` counterexample is only broken when execution really
# reaches the call, so every argument and every preceding sibling
# must be shown safe in the query and re-checked concretely.
# ---------------------------------------------------------------------------

def expr_safety(translator, node, env):
    """(safety formula or None, definitions) for evaluating `node`.

    The value itself may be out of proof scope (a list, a string,
    `10 // y`); what matters here is only whether evaluating it can
    fail (overflow / division by zero / ...).  None means "not
    known", which makes a later call's context inexact: it can
    still be proven, but never declared broken.

    Like int_expr/bool_expr, every entry is accounted against the
    build deadline/work cap (a _ProverLimit propagates and degrades
    the remaining contracts to declared unproven), and an over-cap
    safety/definition formula degrades to unknown safety here
    rather than raising into callers that do not expect it.
    """
    translator.v._account_work(1)
    safety, defs = _expr_safety(translator, node, env)
    for formula in (safety, defs):
        if formula is not None and \
                translator._size(formula) > _MAX_FORMULA_NODES:
            translator.v._size_limit_hit = True
            return None, F_TRUE
    translator.v._account_join(safety)
    translator.v._account_join(defs)
    return safety, defs


def _expr_safety(translator, node, env):
    kind = translator.kind_of(node, env)
    try:
        if kind == "int":
            _value, safety, defs = translator.int_expr(node, env)
            return safety, defs
        if kind == "bool":
            _formula, safety, defs = translator.bool_expr(node, env)
            return safety, defs
    except Unsupported as e:
        if str(e) == _SIZE_REASON:
            translator.v._size_limit_hit = True
    if isinstance(node, ir.Constant):
        if isinstance(node.value, int) \
                and not isinstance(node.value, bool):
            return safety_i64(lin_const(node.value)), F_TRUE
        return F_TRUE, F_TRUE
    if isinstance(node, ir.Name):
        if node.id in env:
            return F_TRUE, F_TRUE
        if not isinstance(node.ctx, ir.Load):
            return F_TRUE, F_TRUE  # a store target is not evaluated
        if node.id in ("print", "len", "abs", "min", "max", "int",
                       "float", "str", "bool", "range", "list") \
                or node.id in translator.v.functions:
            return F_TRUE, F_TRUE  # a builtin/function reference
        return None, F_TRUE
    if isinstance(node, (ir.List, ir.Tuple)):
        return _combine_safety(translator, node.elts, env)
    if isinstance(node, ir.JoinedStr):
        return _combine_safety(translator, node.values, env)
    if isinstance(node, ir.FormattedValue):
        return expr_safety(translator, node.value, env)
    if isinstance(node, ir.Starred):
        return expr_safety(translator, node.value, env)
    if isinstance(node, ir.keyword):
        return expr_safety(translator, node.value, env)
    if isinstance(node, ir.UnaryOp):
        # -float / not bool / ~int are handled above when typed;
        # here only the operand can fail.
        return expr_safety(translator, node.operand, env)
    if isinstance(node, ir.BinOp):
        return _binop_safety(translator, node, env)
    if isinstance(node, ir.Compare):
        # A chained comparison short-circuits: only the left side
        # and the first comparator always evaluate.  The safety
        # and definitions returned here are *assumed* by a later
        # call's proven query (preceding-sibling safety and the
        # reach definitions in its context), so assuming a later
        # comparator's safety (`x < 0 < 10 // x` assuming x != 0
        # for a following call that x == 0 reaches by
        # short-circuit) would be a false proof, not merely a
        # downgraded broken verdict.
        parts = [node.left] + list(node.comparators[:1])
        return _combine_safety(translator, parts, env)
    if isinstance(node, ir.BoolOp):
        # Translation failed (an operand is out of proof scope),
        # so there is no guard formula for the later operands:
        # only the first operand always evaluates.  Assuming
        # every operand's safety/definitions here was a false
        # proof: `print(x == 0 or 10 // x > 1, k(x))` proved
        # k's `requires z != 0` from the unevaluated division's
        # safety, and an unevaluated user call's inlined ensures
        # definitions likewise leaked into the context.  The
        # first operand's safety/definitions are genuinely
        # preceding, so a proof that needs only those (the
        # division written first) still proves.
        return _combine_safety(translator, node.values[:1], env)
    if isinstance(node, ir.IfExp):
        cond_safety, cond_defs = expr_safety(translator, node.test, env)
        a_safety, a_defs = expr_safety(translator, node.body, env)
        b_safety, b_defs = expr_safety(translator, node.orelse, env)
        if cond_safety is None or a_safety is None or b_safety is None:
            return None, F_TRUE
        try:
            cond, _s, defs = translator.bool_expr(node.test, env)
        except Unsupported as e:
            if str(e) == _SIZE_REASON:
                translator.v._size_limit_hit = True
            return None, F_TRUE
        # The condition is mentioned four times below (safety and
        # definitions, positively and negated): share it first.
        cond, share_defs = translator._share(cond)
        return (_conditional_safety(cond, cond_safety,
                                    a_safety, b_safety),
                f_and([cond_defs, defs, share_defs,
                       f_implies(cond, a_defs),
                       f_implies(translator._neg(cond), b_defs)]))
    if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
        name = node.func.id
        if name in ("print", "len", "str"):
            return _combine_safety(translator, node.args, env)
        if name == "float" and len(node.args) == 1:
            if translator.kind_of(node.args[0], env) in ("int", "bool"):
                return expr_safety(translator, node.args[0], env)
            return None, F_TRUE
        # abs/min/max/int/bool were handled by translation above;
        # a user call (or anything else) has unknown safety here.
        return None, F_TRUE
    # Subscript (index can fail), Attribute, and everything else:
    # safety not known.
    return None, F_TRUE


def _combine_safety(translator, nodes, env):
    safety, defs = F_TRUE, []
    for node in nodes:
        part, part_defs = expr_safety(translator, node, env)
        safety = _and_safety(safety, part)
        defs.append(part_defs)
    return safety, f_and(defs)


def _binop_safety(translator, node, env):
    op = node.op
    left_kind = translator.kind_of(node.left, env)
    right_kind = translator.kind_of(node.right, env)
    if isinstance(op, (ir.FloorDiv, ir.Mod, ir.Div)) \
            and left_kind == "int" and right_kind == "int":
        # The quotient/remainder value is out of scope when the
        # divisor is not constant, but its safety is expressible:
        # divisor non-zero, and no i64::MIN // -1 overflow.
        try:
            left, l_safety, l_defs = translator.int_expr(node.left, env)
            right, r_safety, r_defs = translator.int_expr(node.right, env)
        except Unsupported as e:
            if str(e) == _SIZE_REASON:
                translator.v._size_limit_hit = True
            return None, F_TRUE
        translator.v._account_work(len(left[0]) + len(right[0]))
        nonzero = compare_formula(ir.NotEq(), right, lin_const(0))
        parts = [l_safety, r_safety, nonzero]
        if isinstance(op, ir.FloorDiv):
            parts.append(f_not(f_and([
                compare_formula(ir.Eq(), left, lin_const(I64_MIN)),
                compare_formula(ir.Eq(), right, lin_const(-1))])))
        safety = F_TRUE
        for part in parts:
            safety = _and_safety(safety, part)
        return safety, f_and([l_defs, r_defs])
    if isinstance(op, ir.Pow):
        # Overflow of a general power is not expressible here.
        return None, F_TRUE
    # Float/string/list arithmetic: only the operands can fail
    # (float overflow is inf, string/list concat is safe), except
    # float division by zero, handled by the int case above and
    # unknown here.
    if isinstance(op, (ir.FloorDiv, ir.Mod, ir.Div)):
        return None, F_TRUE
    return _combine_safety(translator, [node.left, node.right], env)


class _ReachedCall(Exception):
    def __init__(self, arg_values):
        self.arg_values = arg_values


def _concrete_value(node, env, target=None):
    """Evaluate an expression concretely, in evaluation order.

    Raises _ReachedCall (with the evaluated argument values) when
    the target call node is reached, _ConcreteFail when evaluation
    fails or is unsupported.  Used to re-check that a `requires`
    counterexample really reaches the call.
    """
    if node is target:
        values = [_concrete_value(arg, env, target)
                  for arg in node.args]
        raise _ReachedCall(values)
    if isinstance(node, ir.Constant):
        if isinstance(node.value, int) \
                and not isinstance(node.value, bool):
            return _check_i64(node.value)
        return node.value
    if isinstance(node, ir.Name):
        if node.id in env:
            return env[node.id]
        raise _ConcreteFail("unknown name")
    if isinstance(node, ir.BoolOp):
        result = None
        for value in node.values:
            result = _concrete_value(value, env, target)
            if not isinstance(result, bool):
                raise _ConcreteFail("bool operand")
            if isinstance(node.op, ir.And) and not result:
                return False
            if isinstance(node.op, ir.Or) and result:
                return True
        return result
    if isinstance(node, ir.IfExp):
        cond = _concrete_value(node.test, env, target)
        branch = node.body if cond else node.orelse
        return _concrete_value(branch, env, target)
    if isinstance(node, ir.Compare):
        left = _concrete_value(node.left, env, target)
        for op, comparator in zip(node.ops, node.comparators):
            right = _concrete_value(comparator, env, target)
            if isinstance(op, ir.Eq):
                ok = left == right
            elif isinstance(op, ir.NotEq):
                ok = left != right
            elif isinstance(op, ir.Lt):
                ok = left < right
            elif isinstance(op, ir.LtE):
                ok = left <= right
            elif isinstance(op, ir.Gt):
                ok = left > right
            elif isinstance(op, ir.GtE):
                ok = left >= right
            else:
                raise _ConcreteFail("compare")
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ir.UnaryOp):
        value = _concrete_value(node.operand, env, target)
        if isinstance(node.op, ir.Not):
            return not value
        if isinstance(node.op, ir.USub):
            if isinstance(value, int) and not isinstance(value, bool):
                return _check_i64(-value)
            return -value
        if isinstance(node.op, ir.UAdd):
            return value
        if isinstance(node.op, ir.Invert):
            return _check_i64(~value)
        raise _ConcreteFail("unary")
    if isinstance(node, ir.BinOp):
        a = _concrete_value(node.left, env, target)
        b = _concrete_value(node.right, env, target)
        return _concrete_binop(node.op, a, b)
    if isinstance(node, (ir.List, ir.Tuple)):
        return [_concrete_value(elt, env, target) for elt in node.elts]
    if isinstance(node, ir.JoinedStr):
        return "".join(str(_concrete_value(v, env, target))
                       for v in node.values)
    if isinstance(node, ir.FormattedValue):
        return _concrete_value(node.value, env, target)
    if isinstance(node, ir.Subscript):
        value = _concrete_value(node.value, env, target)
        index = _concrete_value(node.slice, env, target)
        try:
            return value[index]
        except Exception:
            raise _ConcreteFail("subscript")
    if isinstance(node, ir.Call) and isinstance(node.func, ir.Name):
        name = node.func.id
        values = [_concrete_value(arg, env, target)
                  for arg in node.args]
        if name == "abs" and len(values) == 1:
            return _check_i64(abs(values[0]))
        if name in ("min", "max") and len(values) >= 2:
            return min(values) if name == "min" else max(values)
        if name == "int" and len(values) == 1:
            return _check_i64(int(values[0]))
        if name == "bool" and len(values) == 1:
            return bool(values[0])
        if name == "len" and len(values) == 1:
            return len(values[0])
        if name == "print":
            return None
        if name == "str" and len(values) == 1:
            return str(values[0])
        if name == "float" and len(values) == 1:
            return float(values[0])
        raise _ConcreteFail("call")
    raise _ConcreteFail("unsupported expression")


def _concrete_binop(op, a, b):
    both_int = isinstance(a, int) and isinstance(b, int) \
        and not isinstance(a, bool) and not isinstance(b, bool)
    try:
        if isinstance(op, ir.Add):
            return _check_i64(a + b) if both_int else a + b
        if isinstance(op, ir.Sub):
            return _check_i64(a - b) if both_int else a - b
        if isinstance(op, ir.Mult):
            return _check_i64(a * b) if both_int else a * b
        if isinstance(op, ir.FloorDiv):
            if b == 0:
                raise _ConcreteFail("division by zero")
            return _check_i64(a // b) if both_int else a // b
        if isinstance(op, ir.Mod):
            if b == 0:
                raise _ConcreteFail("division by zero")
            return _check_i64(a % b) if both_int else a % b
        if isinstance(op, ir.Div):
            if b == 0:
                raise _ConcreteFail("division by zero")
            return a / b
        if isinstance(op, ir.Pow):
            if both_int:
                if b < 0 or b > 64:
                    raise _ConcreteFail("power")
                if abs(a) > 1 and b * abs(a).bit_length() > \
                        _MAX_CONST_BITS:
                    raise _ConcreteFail("overflow")
                return _check_i64(a ** b)
            return a ** b
        if isinstance(op, ir.BitAnd):
            return _check_i64(a & b)
        if isinstance(op, ir.BitOr):
            return _check_i64(a | b)
        if isinstance(op, ir.BitXor):
            return _check_i64(a ^ b)
        if isinstance(op, ir.LShift):
            if b < 0 or b > 63:
                raise _ConcreteFail("shift")
            return _check_i64(a << b)
        if isinstance(op, ir.RShift):
            if b < 0:
                raise _ConcreteFail("shift")
            return a >> b
    except _ConcreteFail:
        raise
    except Exception:
        raise _ConcreteFail("binop")
    raise _ConcreteFail("binop")


def concrete_reach_call(body, env, target):
    """Execute caller statements until `target` is reached.

    Returns the target's concrete argument values, or raises
    _ConcreteFail when execution fails, returns, or finishes
    before reaching the call (so the call is never made).
    """
    env = dict(env)

    def run(stmts):
        for stmt in stmts:
            if isinstance(stmt, ir.Pass):
                continue
            if isinstance(stmt, ir.Return):
                if stmt.value is not None:
                    _concrete_value(stmt.value, env, target)
                raise _ConcreteFail("returned before the call")
            if isinstance(stmt, ir.Assign) \
                    and len(stmt.targets) == 1 \
                    and isinstance(stmt.targets[0], ir.Name):
                env[stmt.targets[0].id] = _concrete_value(
                    stmt.value, env, target)
                continue
            if isinstance(stmt, ir.AnnAssign) \
                    and isinstance(stmt.target, ir.Name) \
                    and stmt.value is not None:
                env[stmt.target.id] = _concrete_value(
                    stmt.value, env, target)
                continue
            if isinstance(stmt, ir.AugAssign) \
                    and isinstance(stmt.target, ir.Name):
                fake = ir.BinOp(
                    left=ir.Name(id=stmt.target.id, ctx=ir.Load()),
                    op=stmt.op, right=stmt.value)
                env[stmt.target.id] = _concrete_value(fake, env, target)
                continue
            if isinstance(stmt, ir.If):
                cond = _concrete_value(stmt.test, env, target)
                run(stmt.body if cond else stmt.orelse)
                continue
            if isinstance(stmt, ir.Assert):
                if not _concrete_value(stmt.test, env, target):
                    raise _ConcreteFail("assert failed before the call")
                continue
            if isinstance(stmt, ir.Expr):
                _concrete_value(stmt.value, env, target)
                continue
            raise _ConcreteFail("unsupported statement")

    try:
        run(body)
    except _ReachedCall as reached:
        return reached.arg_values
    raise _ConcreteFail("call not reached")


# ---------------------------------------------------------------------------
# Symbolic execution paths
# ---------------------------------------------------------------------------

_MAX_PATHS = 64


class Path:
    __slots__ = ("env", "assumptions", "safety", "exact",
                 "exact_except_calls", "returned")

    def __init__(self, env, assumptions=F_TRUE, safety=F_TRUE,
                 exact=True, exact_except_calls=None):
        self.env = env
        self.assumptions = assumptions
        self.safety = safety          # formula or None (unknown)
        self.exact = exact
        # Exact apart from preceding user calls: the context
        # values are modeled, only an earlier call might have
        # failed first.  `onx check` collection may still
        # report a later broken requires on such a path (see
        # Verifier.collect_broken); ui state, loops, unknown
        # values and unsupported context clear this too, so a
        # state variable modeled as a fresh int can never
        # produce a phantom broken contract.
        self.exact_except_calls = exact \
            if exact_except_calls is None else exact_except_calls
        self.returned = None          # (kind, value) once returned

    def mark_inexact(self, call_only=False):
        self.exact = False
        if not call_only:
            self.exact_except_calls = False

    def copy(self):
        clone = Path(dict(self.env), self.assumptions, self.safety,
                     self.exact, self.exact_except_calls)
        clone.returned = self.returned
        return clone



def _disp_type(t):
    """Human spelling of an encoded ONYX type (see onyx.py).
    Internal borrowed spellings never leak: str_ref is str and
    list_str_ref is list[str], here as in onyx.disp_type."""
    if t == "str_ref":
        return "str"
    if t == "list_str_ref":
        return "list[str]"
    if isinstance(t, str) and t.startswith("list_"):
        return f"list[{_disp_type(t[5:])}]"
    if isinstance(t, str) and t.startswith("dict<"):
        inner = t[5:-1]
        depth = 0
        for i, ch in enumerate(inner):
            if ch == "<":
                depth += 1
            elif ch == ">":
                depth -= 1
            elif ch == "," and depth == 0:
                return (f"dict[{_disp_type(inner[:i])}, "
                        f"{_disp_type(inner[i + 1:])}]")
        return "dict[" + inner.replace(",", ", ") + "]"
    if isinstance(t, str) and t.startswith("result<"):
        return f"result[{_disp_type(t[7:-1])}]"
    if isinstance(t, str) and (t.startswith("struct:")
                               or t.startswith("enum:")):
        # Display half of the encoding (see onyx.py): the name
        # as written, module.Name for an imported type and
        # x__y for a local one -- never "__" guessed as a dot.
        return t.split(":", 1)[1].split("\x1f", 1)[0]
    return t

class Verifier:
    def __init__(self, compiler, time_budget=None,
                 skip_ensures_names=None, budget_label="build",
                 per_function_budget=None, ensures_order=None,
                 collect_broken=False):
        self.c = compiler
        self.functions = compiler.functions
        # Milestone 5.1 check preparation: names whose ensures
        # are not re-proven in this run (imported stdlib
        # functions during `onx check`; the library is verified
        # when it is built/checked directly).  Their requires
        # are still aggregated at call sites, so a user call
        # that breaks a library requires still fails.  Skipped
        # ensures degrade to declared unproven, never proven.
        self.skip_ensures_names = set(skip_ensures_names or ())
        # Check mode only: one hard function must not eat the
        # whole small check budget and turn every later easy
        # contract unproven.  Each function's ensures get a
        # soft cap; exceeding it degrades that function to
        # unproven (prover limit), never to a guess, and the
        # remaining budget still serves the other contracts
        # and the requires phase.  Build passes neither this
        # nor ensures_order, so build order/budget are exact.
        self.per_function_budget = per_function_budget
        self.ensures_order = ensures_order
        # `onx check` collection mode: every broken contract the
        # verifier can prove is reported in one run.  A broken
        # ensures does not stop the requires phase, and a
        # preceding user call does not hide a later broken
        # requires behind "context is not exact" (the call-site
        # arguments are still concretely re-checked against the
        # contract; known guards/safety formulas still apply).
        # Build never collects: it fails on the first broken
        # contract exactly as before, with the strict
        # execution-really-reaches-the-call rule unchanged.
        self.collect_broken = collect_broken
        self._soft_deadline = None
        self._contracts = {}
        self.statuses = {}   # (fn, contract index) -> (status, reason)
        self.site_results = {}  # id(call node) -> list of per-path results
        self.broken = []     # BrokenContract candidates
        self._path_overflow = False
        # One total deadline for this whole verifier run (one
        # build).  Per-query budgets are capped by what remains,
        # so many hard contracts cannot accumulate time linearly;
        # whatever is left when the budget runs out degrades to
        # unproven with the time-budget reason.
        self.time_budget = _TOTAL_TIME_BUDGET if time_budget is None \
            else time_budget
        self.budget_label = budget_label
        self.deadline = time.monotonic() + self.time_budget
        self._timed_out = False
        # Translation accounting for the whole build: entry points,
        # formula-size traversals, linear-expression copies and
        # path-formula joins all charge here, and the deadline is
        # checked on every charge.  Translation therefore cannot
        # run past the budget the way it could when only solve()
        # checked the clock (a nested bool conditional used to
        # double its formula per level during translation, before
        # any query existed).  Exceeding either cap raises
        # _ProverLimit and degrades the rest to declared unproven.
        self._work = 0
        self._size_limit_hit = False
        self._collection_limit_reason = None
        # id(formula) -> (formula, capped size); formulas are
        # immutable once built, and the reference keeps the id
        # from being recycled.
        self._formula_sizes = {}

    def _timeout_reason(self):
        return (f"prover time budget for this {self.budget_label} "
                f"exceeded ({self.time_budget:g}s total); "
                f"not proven")

    def _deadline_exceeded(self):
        if time.monotonic() > self.deadline:
            self._timed_out = True
        return self._timed_out

    def _account_work(self, units):
        self._work += units
        if self._work > _MAX_TRANSLATION_WORK:
            raise _ProverLimit(_WORK_REASON)
        if self._deadline_exceeded():
            raise _ProverLimit(self._timeout_reason())

    def _account_join(self, formula):
        """Charge an f_and/f_or flattening copy (part-list length)."""
        if formula is not None and formula[0] in ("and", "or"):
            self._account_work(len(formula[1]))

    def _formula_size(self, formula):
        cached = self._formula_sizes.get(id(formula))
        if cached is not None and cached[0] is formula:
            return cached[1]
        size, visited = _formula_size(formula,
                                      cache=self._formula_sizes)
        self._formula_sizes[id(formula)] = (formula, size)
        self._account_work(visited)
        return size

    def _solve(self, formula, bounds):
        if self._deadline_exceeded():
            return ("unknown", None)
        self._account_join(formula)
        if self._formula_size(formula) > _MAX_FORMULA_NODES:
            self._size_limit_hit = True
            return ("unknown", None)
        cap = min(self.deadline,
                  time.monotonic() + _QUERY_TIME_BUDGET)
        if self._soft_deadline is not None:
            cap = min(cap, self._soft_deadline)
        budget = [_QUERY_NODE_BUDGET, cap]
        status, model = solve(formula, bounds, budget)
        if status == "unknown":
            self._deadline_exceeded()
        return status, model

    def display_name(self, name):
        """The name the programmer wrote (helper.f, not the
        internal helper__f an imported definition is renamed to)."""
        return getattr(self.functions[name].node,
                       "_onyx_display_name", name)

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
        order = self.ensures_order or list(self.functions)
        for name in order:
            if self.per_function_budget is not None:
                self._soft_deadline = min(
                    self.deadline,
                    time.monotonic() + self.per_function_budget)
            try:
                self._verify_ensures(name)
            finally:
                self._soft_deadline = None
        if self.broken and not self.collect_broken:
            raise sorted(self.broken, key=lambda b: b.line)[0]
        if any(kind == "requires"
               for name in self.functions
               for kind, *_ in self.contracts_of(name)):
            try:
                self._collect_call_sites()
            except _ProverLimit as e:
                # Deadline/work cap during translation or call-site
                # analysis: sites not yet analyzed must not read as
                # proven; aggregation degrades every requires that
                # is not already broken to unproven with this reason.
                self._collection_limit_reason = str(e)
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
                lines.append(f"  {self.display_name(name)} {kind} "
                             f"{text} "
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
        if name in self.skip_ensures_names:
            for index, _stmt, _cond, _text in ensures:
                self.statuses[(name, index)] = (
                    "unproven",
                    "stdlib ensures not re-proven in check; "
                    "the library is verified when built or "
                    "checked directly")
            return
        if self._deadline_exceeded():
            for index, _stmt, _cond, _text in ensures:
                self.statuses[(name, index)] = (
                    "unproven", self._timeout_reason())
            return
        try:
            paths, scope, reason = self._ensures_paths(name)
        except _ProverLimit as e:
            for index, _stmt, _cond, _text in ensures:
                self.statuses[(name, index)] = ("unproven", str(e))
            return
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
            if self._deadline_exceeded():
                self.statuses[(name, index)] = (
                    "unproven", self._timeout_reason())
                continue
            try:
                status, why = self._check_ensures_one(
                    name, sig, stmt, cond, text, paths, scope)
            except _ProverLimit as e:
                status, why = "unproven", str(e)
            except Exception:
                status, why = "unproven", "prover limit reached"
            self.statuses[(name, index)] = (status, why)

    def _ensures_paths(self, name):
        """Symbolic return paths, or (None, scope, reason) if out of scope."""
        sig = self.functions[name]
        if sig.ret not in ("int", "bool"):
            return None, None, f"return type {_disp_type(sig.ret)} is out of proof scope"
        for pname, ptype, is_mut in sig.params:
            if ptype not in ("int", "bool") or is_mut:
                return None, None, (f'parameter "{pname}" of type '
                                    f'{_disp_type(ptype)} '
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
                env[pname] = ("bool", bool_var_formula(var))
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
            # An ensures speaks about the parameters and `result`
            # only (the runtime check is generated in exactly
            # that scope).  Translating it in the path's full
            # environment let a body local leak in:
            # `ensures result == y` with `y = x + 1` was proven
            # and its check removed, while the same contract
            # unproven is an explicit undefined-variable error.
            env = {pname: path.env[pname]
                   for pname, _ptype, _mut in sig.params
                   if pname in path.env}
            env["result"] = (kind, value)
            try:
                formula, cond_safety, defs = translator.bool_expr(cond, env)
            except Unsupported as e:
                return "unproven", str(e)
            if path.safety is None or cond_safety is None:
                # Unknown safety (a nested call): neither proven nor
                # broken can be established; declared unproven with
                # the runtime check kept, never a crash in f_and.
                return ("unproven",
                        "safety is not known (nested call), so the "
                        "ensures is not proven")
            context = f_and([path.assumptions, defs])
            if self._formula_size(context) > _MAX_FORMULA_NODES or \
                    self._formula_size(path.safety) > _MAX_FORMULA_NODES:
                return "unproven", _SIZE_REASON
            # Broken: a real execution returns and violates the contract.
            neg_formula = translator._neg(formula)
            query = f_and([context, path.safety, cond_safety,
                           neg_formula])
            status, model = self._solve(query, scope.bounds)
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
                    en = (f"contract broken: ensures {text} in "
                          f'function "{self.display_name(name)}" '
                          f"— counterexample: {shown} (verified "
                          f"by running it); fix the function or "
                          f"the contract")
                    ar = f"العقد مكسور؛ المثال المضاد: {shown}"
                    self.broken.append(BrokenContract(
                        f"{en} / {ar}", stmt.lineno,
                        getattr(stmt, "col_offset", 0) + 1,
                        file=getattr(stmt, "_onyx_file_path", None),
                        message_en=en, message_ar=ar))
                    return "broken", "counterexample found"
                solver_unknown = True
            elif status == "unknown":
                solver_unknown = True
            # Proven needs the contract, its own safety, and no
            # overflow anywhere in the body, on every path.
            for obligation in (neg_formula, translator._neg(cond_safety),
                               translator._neg(path.safety)):
                status, _model = self._solve(
                    f_and([context, obligation]), scope.bounds)
                if status == "sat":
                    if obligation is not neg_formula:
                        overflow_possible = True
                    else:
                        # Negation satisfiable but no validated
                        # counterexample above means the satisfying
                        # execution overflows first.
                        overflow_possible = True
                elif status == "unknown":
                    solver_unknown = True
        if solver_unknown:
            if self._deadline_exceeded():
                return "unproven", self._timeout_reason()
            if self._size_limit_hit:
                return "unproven", _SIZE_REASON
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
            if self._deadline_exceeded():
                return
            scope = Scope()
            env = {}
            for pname, ptype, _mut in sig.params:
                if ptype in ("int", "bool"):
                    var = scope.param_var(pname, ptype)
                    env[pname] = ("int", lin_var(var)) if ptype == "int" \
                        else ("bool", bool_var_formula(var))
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
        if self._deadline_exceeded():
            return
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
                               F_TRUE, F_TRUE, (), True)
        # ui actions and element expressions: state values are not
        # exact, so these sites can be proven but never declared broken.
        # Every attempted block in check mode (ui_specs: a
        # broken-header recovery spec beside a valid one, two
        # valid blocks) is collected on its own states, and
        # duplicate (extra) actions too: a requires call in
        # any of them must not read as proven by absence.
        ui_specs = getattr(self.c, "ui_specs", None)
        if not ui_specs:
            ui = getattr(self.c, "ui", None)
            ui_specs = [ui] if ui else []
        for ui in ui_specs:
            actions = list(ui.get("actions", {}).values()) + [
                action for _name, action
                in ui.get("extra_actions", [])]
            for action in actions:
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
                env[state_name] = ("bool", bool_var_formula(var))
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
                call_line, call_col, call_file, shown = info
                en = (f"contract broken: requires {text} in "
                      f'function "{self.display_name(name)}" '
                      f"— call at line {call_line} with "
                      f"counterexample: {shown} (verified); fix "
                      f"the call or strengthen the caller's "
                      f"requires")
                ar = f"العقد مكسور؛ المثال المضاد: {shown}"
                self.broken.append(BrokenContract(
                    f"{en} / {ar}", stmt.lineno,
                    getattr(stmt, "col_offset", 0) + 1,
                    file=getattr(stmt, "_onyx_file_path", None),
                    related=[(call_line, call_col,
                              "call site that breaks the requires "
                              "contract",
                              "موضع الاستدعاء اللي بيكسر عقد "
                              "requires", call_file)],
                    message_en=en, message_ar=ar))
                self.statuses[(name, index)] = ("broken", "counterexample")
            elif self._collection_limit_reason is not None:
                # Collection/analysis stopped at the deadline/work
                # cap: unanalyzed call sites must not read as proven.
                self.statuses[(name, index)] = (
                    "unproven", self._collection_limit_reason)
            elif self._timed_out:
                # Collection/analysis stopped at the total budget:
                # unanalyzed call sites must not read as proven.
                self.statuses[(name, index)] = (
                    "unproven", self._timeout_reason())
            elif all(s[0] == "proven" for s in per_site) \
                    and not self._path_overflow:
                self.statuses[(name, index)] = ("proven", "")
            elif all(s[0] == "proven" for s in per_site):
                self.statuses[(name, index)] = (
                    "unproven", "too many execution paths to prove "
                    "every call site")
            else:
                reason = next(s[1] for s in per_site if s[0] != "proven")
                if self._size_limit_hit and (
                        reason == "prover limit reached"
                        or "context is not exact" in reason):
                    reason = _SIZE_REASON
                self.statuses[(name, index)] = ("unproven", reason)

    # -- symbolic execution ---------------------------------------------------
    def _account_path(self, path):
        """Charge a path-formula join against the work cap.

        f_and flattening copies the accumulated assumptions/safety
        part lists on every assignment/branch, so a long assignment
        chain is quadratic in list copies unless charged: charging
        the part counts makes the work cap (and deadline) stop it
        as declared unproven instead.
        """
        units = 1
        for formula in (path.assumptions, path.safety):
            if formula is not None and formula[0] == "and":
                units += len(formula[1])
        self._account_work(units)

    def _exec_block(self, stmts, paths, translator, mode, caller):
        finished = []
        active = paths
        for stmt in stmts:
            self._account_work(1)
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
                    path.mark_inexact()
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
                self._account_path(path)
                path.returned = (kind, value)
            else:
                path.returned = ("void", None)
            return [path]
        if isinstance(stmt, ir.If):
            if mode == "ensures":
                cond, cond_safety, cond_defs = translator.bool_expr(
                    stmt.test, path.env)
                # Both branches mention the condition, one negated:
                # share a large condition instead of duplicating it.
                cond, share_defs = translator._share(cond)
                branches = []
                for taken, block in ((True, stmt.body),
                                     (False, stmt.orelse)):
                    branch = path.copy()
                    branch.assumptions = f_and([
                        branch.assumptions, cond_defs, share_defs,
                        cond if taken else translator._neg(cond)])
                    branch.safety = _and_safety(branch.safety, cond_safety)
                    self._account_path(branch)
                    branches.extend(self._exec_block(
                        block, [branch], translator, mode, caller))
                    if len(branches) > _MAX_PATHS:
                        if mode == "ensures":
                            raise Unsupported(
                                "too many execution paths to prove")
                        self._path_overflow = True
                        branches = branches[:_MAX_PATHS]
                return branches
            share_defs = F_TRUE
            try:
                cond, cond_safety, cond_defs = translator.bool_expr(
                    stmt.test, path.env)
                cond, share_defs = translator._share(cond)
            except Unsupported:
                cond, cond_safety, cond_defs = None, None, F_TRUE
                path.mark_inexact()
            branches = []
            for taken, block in ((True, stmt.body), (False, stmt.orelse)):
                branch = path.copy()
                if self._contains_user_call(stmt.test):
                    branch.mark_inexact(call_only=True)
                if cond is not None:
                    branch.assumptions = f_and([
                        branch.assumptions, cond_defs, share_defs,
                        cond if taken else translator._neg(cond)])
                    branch.safety = _and_safety(branch.safety, cond_safety)
                    self._account_path(branch)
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
                self._account_path(path)
                if self._contains_user_call(stmt.test):
                    path.mark_inexact(call_only=True)
            except Unsupported:
                path.mark_inexact()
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
            path.mark_inexact()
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
        path.mark_inexact()
        path.safety = None
        return [path]

    def _exec_assign(self, stmt, path, translator, mode):
        if isinstance(stmt, ir.AugAssign):
            target = stmt.target
            if not isinstance(target, ir.Name):
                if mode == "ensures":
                    raise Unsupported("assignment target is out of proof scope")
                path.mark_inexact()
                return path
            fake = ir.BinOp(left=ir.Name(id=target.id, ctx=ir.Load()),
                            op=stmt.op, right=stmt.value)
            return self._assign_value(target.id, fake, path, translator, mode)
        if isinstance(stmt, ir.AnnAssign):
            if not isinstance(stmt.target, ir.Name):
                if mode == "ensures":
                    raise Unsupported("assignment target is out of proof scope")
                path.mark_inexact()
                return path
            if stmt.value is None:
                path.env[stmt.target.id] = ("unknown", None)
                if mode == "caller":
                    path.mark_inexact()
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
            path.mark_inexact()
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
            path.mark_inexact()
            self._note_expr_effects(value_node, path, translator)
            return path
        path.assumptions = f_and([path.assumptions, defs])
        path.safety = _and_safety(path.safety, safety)
        self._account_path(path)
        if self._contains_user_call(value_node):
            path.mark_inexact(call_only=True)
        return path

    def _note_expr_effects(self, node, path, translator):
        if self._contains_user_call(node):
            path.mark_inexact(call_only=True)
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
                    self._account_join(defs)
            else:
                path.mark_inexact()
                return
        except Unsupported:
            path.mark_inexact()
            return
        path.assumptions = f_and([path.assumptions, defs])
        path.safety = _and_safety(path.safety, safety)
        self._account_path(path)

    def _contains_user_call(self, node):
        return any(isinstance(sub, ir.Call)
                   and isinstance(sub.func, ir.Name)
                   and sub.func.id in self.functions
                   for sub in ir.walk(node))

    # -- call-site analysis ---------------------------------------------------
    def _analyze_stmt_calls(self, stmt, path, translator, caller):
        self._account_work(1)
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
        if isinstance(stmt, ir.Assert) and stmt.msg is not None:
            # The message only evaluates when the assert fails, so a
            # call there is guarded by the negated test.
            self._analyze_expr_calls(stmt.test, path, translator, caller)
            try:
                formula, safety, defs = translator.bool_expr(
                    stmt.test, path.env)
                formula, share_defs = translator._share(formula)
                defs = f_and([defs, share_defs])
                guard = translator._neg(formula)
            except Unsupported:
                guard, safety, defs = None, None, F_TRUE
            self._analyze_expr_calls(
                stmt.msg, path, translator, caller, guard=guard,
                reach_safety=safety, reach_defs=defs,
                reach_exprs=(stmt.test,),
                preceded_by_call=self._contains_user_call(stmt.test))
            return
        # Simple statements: analyze calls in their expressions.
        # Children are visited in evaluation order and each earlier
        # child is a preceding sibling of the later ones.
        reach_safety, reach_defs, reach_exprs = F_TRUE, F_TRUE, ()
        preceded = False
        for child in ir.iter_child_nodes(stmt):
            if isinstance(child, ir._Op):
                continue
            self._analyze_expr_calls(
                child, path, translator, caller,
                reach_safety=reach_safety, reach_defs=reach_defs,
                reach_exprs=reach_exprs, preceded_by_call=preceded)
            part, part_defs = expr_safety(translator, child, path.env)
            reach_safety = _and_safety(reach_safety, part)
            reach_defs = f_and([reach_defs, part_defs])
            self._account_join(reach_defs)
            self._account_join(reach_safety)
            reach_exprs = reach_exprs + (child,)
            if self._contains_user_call(child):
                preceded = True

    def _analyze_expr_calls(self, node, path, translator, caller,
                            guard=F_TRUE, reach_safety=F_TRUE,
                            reach_defs=F_TRUE, reach_exprs=(),
                            preceded_by_call=False):
        """Find user calls in an expression, with evaluation guards.

        `reach_*` describes everything evaluated before this node in
        the same statement expression (preceding siblings): its
        safety formula, definitions, and the expressions themselves
        for concrete re-checking.  A call is only declared broken
        when that preceding evaluation is known to succeed.
        """
        self._account_work(1)
        if isinstance(node, ir.Call) and isinstance(node.func, ir.Name) \
                and node.func.id in self.functions:
            # Inner calls in the arguments evaluate first, each with
            # the earlier arguments as preceding siblings.
            inner_preceded = preceded_by_call
            arg_safety, arg_defs, arg_exprs = \
                reach_safety, reach_defs, reach_exprs
            for arg in node.args:
                self._analyze_expr_calls(
                    arg, path, translator, caller, guard,
                    arg_safety, arg_defs, arg_exprs, inner_preceded)
                part, part_defs = expr_safety(translator, arg, path.env)
                arg_safety = _and_safety(arg_safety, part)
                arg_defs = f_and([arg_defs, part_defs])
                self._account_join(arg_defs)
                self._account_join(arg_safety)
                arg_exprs = arg_exprs + (arg,)
                if self._contains_user_call(arg):
                    inner_preceded = True
            for keyword in node.keywords:
                self._analyze_expr_calls(
                    keyword.value, path, translator, caller, guard,
                    arg_safety, arg_defs, arg_exprs, True)
            exact = path.exact and not inner_preceded \
                and not node.keywords and reach_safety is not None
            exact_except_calls = path.exact_except_calls \
                and not node.keywords and (
                    reach_safety is not None or inner_preceded)
            self._analyze_call(node, path, translator, caller, guard,
                               reach_safety, reach_defs, reach_exprs,
                               exact, exact_except_calls)
            return
        if isinstance(node, ir.BoolOp):
            reached = guard
            reached_safety = reach_safety
            reached_defs = reach_defs
            reached_exprs = reach_exprs
            preceded = preceded_by_call
            for value in node.values:
                if reached is not None:
                    # The guard is mentioned for every later operand:
                    # share it when large instead of copying it into
                    # each implication/context.
                    reached, share_defs = translator._share(reached)
                    reached_defs = f_and([reached_defs, share_defs])
                self._analyze_expr_calls(
                    value, path, translator, caller, reached,
                    reached_safety, reached_defs, reached_exprs, preceded)
                if self._contains_user_call(value):
                    preceded = True
                try:
                    formula, safety, defs = translator.bool_expr(
                        value, path.env)
                    formula, share_defs = translator._share(formula)
                    defs = f_and([defs, share_defs])
                except Unsupported:
                    # Guard unknown: later calls get an inexact
                    # context (guard None) and unknown reach safety.
                    reached = None
                    reached_safety = None
                    reached_exprs = reached_exprs + (value,)
                    continue
                if reached is not None:
                    if isinstance(node.op, ir.And):
                        reached = f_and([reached, formula])
                    else:
                        reached = f_and([reached, translator._neg(formula)])
                reached_safety = _and_safety(reached_safety, safety)
                reached_defs = f_and([reached_defs, defs])
                self._account_work(
                    len(reached_defs[1]) if reached_defs[0] == "and" else 1)
                reached_exprs = reached_exprs + (value,)
            return
        if isinstance(node, ir.IfExp):
            self._analyze_expr_calls(
                node.test, path, translator, caller, guard,
                reach_safety, reach_defs, reach_exprs, preceded_by_call)
            share_defs = F_TRUE
            try:
                cond, cond_safety, cond_defs = translator.bool_expr(
                    node.test, path.env)
                # Both branch guards mention the condition (one
                # negated) and the outer guard: share large ones.
                cond, share_defs = translator._share(cond)
                if guard is not None:
                    guard, guard_defs = translator._share(guard)
                    share_defs = f_and([share_defs, guard_defs])
            except Unsupported:
                cond = None
            for branch, taken in ((node.body, True), (node.orelse, False)):
                if cond is None or guard is None:
                    self._analyze_expr_calls(
                        branch, path, translator, caller, None, None,
                        reach_defs, reach_exprs + (node.test,), True)
                else:
                    self._analyze_expr_calls(
                        branch, path, translator, caller,
                        f_and([guard,
                               cond if taken else translator._neg(cond)]),
                        _and_safety(reach_safety, cond_safety),
                        f_and([reach_defs, cond_defs, share_defs]),
                        reach_exprs + (node.test,),
                        preceded_by_call
                        or self._contains_user_call(node.test))
            return
        # Generic expression: children in evaluation order, each
        # earlier child a preceding sibling of the later ones.
        # Constructs whose evaluation order / failure modes are not
        # modeled make nested calls inexact (never broken).
        modeled = isinstance(node, (
            ir.BinOp, ir.UnaryOp, ir.Compare, ir.Call, ir.Name,
            ir.Constant, ir.List, ir.Tuple, ir.JoinedStr,
            ir.FormattedValue, ir.Subscript, ir.Attribute,
            ir.Starred, ir.keyword, ir.Slice))
        preceded = preceded_by_call or not modeled
        child_safety, child_defs, child_exprs = \
            reach_safety, reach_defs, reach_exprs
        if isinstance(node, ir.Dict):
            # A dict literal evaluates key, value, key, value in
            # written order; the AST child order (all keys, then
            # all values) would assume a later key's safety
            # (`{0: k(x), 10 // x: 1}` assuming x != 0) before a
            # call in an earlier value that runs first -- a false
            # proof of that call's requires.
            children = []
            for key, value in zip(node.keys, node.values):
                if key is not None:
                    children.append(key)
                children.append(value)
        else:
            children = ir.iter_child_nodes(node)
        for child in children:
            if isinstance(child, ir._Op):
                continue
            self._analyze_expr_calls(
                child, path, translator, caller, guard,
                child_safety, child_defs, child_exprs, preceded)
            part, part_defs = expr_safety(translator, child, path.env)
            child_safety = _and_safety(child_safety, part)
            child_defs = f_and([child_defs, part_defs])
            self._account_join(child_defs)
            self._account_join(child_safety)
            child_exprs = child_exprs + (child,)
            if self._contains_user_call(child):
                preceded = True

    def _analyze_call(self, node, path, translator, caller, guard,
                      reach_safety, reach_defs, reach_exprs, exact,
                      exact_except_calls=False):
        name = node.func.id
        sig = self.functions[name]
        contracts = self.contracts_of(name)
        requires = [(i, stmt, cond, text)
                    for i, (kind, stmt, cond, text) in enumerate(contracts)
                    if kind == "requires"]
        if not requires:
            return
        results = {}
        if self._deadline_exceeded():
            for index, _stmt, _cond, _text in requires:
                results[index] = ("unproven", self._timeout_reason(), None)
            self.site_results.setdefault(id(node), []).append(
                (name, "site", "", results))
            return
        if len(node.args) != len(sig.params) or node.keywords:
            for index, _stmt, _cond, _text in requires:
                results[index] = ("unproven",
                                  "call shape is out of proof scope", None)
            self.site_results.setdefault(id(node), []).append(
                (name, "unproven", "call shape", results))
            return
        if guard is None:
            exact = False
            exact_except_calls = False
            guard, reach_safety = F_TRUE, None
        context = f_and([path.assumptions, reach_defs, guard])
        preceding_safety = _and_safety(path.safety, reach_safety)
        for index, _stmt, cond, _text in requires:
            try:
                results[index] = self._check_requires_one(
                    name, sig, cond, node, path, translator, caller,
                    context, preceding_safety, reach_exprs, exact,
                    exact_except_calls)
            except _ProverLimit as e:
                results[index] = ("unproven", str(e), None)
            except Exception:
                if self._deadline_exceeded():
                    results[index] = ("unproven",
                                      self._timeout_reason(), None)
                elif self._size_limit_hit:
                    results[index] = ("unproven", _SIZE_REASON, None)
                else:
                    results[index] = ("unproven",
                                      "prover limit reached", None)
        self.site_results.setdefault(id(node), []).append(
            (name, "site", "", results))

    def _check_requires_one(self, name, sig, cond, node, path, translator,
                            caller, context, preceding_safety,
                            reach_exprs, exact,
                            exact_except_calls=False):
        referenced = {sub.id for sub in ir.walk(cond)
                      if isinstance(sub, ir.Name)}
        env = {}
        arg_values = {}   # pname -> (kind, lin-or-formula)
        safety_parts = []       # referenced arguments + contract
        all_safety_parts = []   # every argument, referenced or not
        defs = []
        for (pname, ptype, _mut), arg in zip(sig.params, node.args):
            if self._contains_user_call(arg):
                exact = False
            if pname not in referenced:
                # An unmentioned argument still evaluates before the
                # call: if it can fail (10 // y with y == 0, an
                # overflowing sum), execution may never reach the
                # call, so its safety is part of the broken query
                # and unknown safety makes the context inexact.
                part, part_defs = expr_safety(translator, arg, path.env)
                if part is None:
                    exact = False
                    if not self._contains_user_call(arg):
                        exact_except_calls = False
                all_safety_parts.append(part)
                defs.append(part_defs)
                continue
            if ptype not in ("int", "bool"):
                return ("unproven",
                        f'parameter "{pname}" of type {_disp_type(ptype)} is out of '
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
            all_safety_parts.append(arg_safety)
            defs.append(arg_defs)
        try:
            formula, cond_safety, cond_defs = translator.bool_expr(cond, env)
        except Unsupported as e:
            return ("unproven", str(e), None)
        defs.append(cond_defs)
        safety = cond_safety
        for part in safety_parts:
            safety = _and_safety(safety, part)
        all_safety = cond_safety
        for part in all_safety_parts:
            all_safety = _and_safety(all_safety, part)
        full_context = f_and([context] + defs)
        if self._formula_size(full_context) > _MAX_FORMULA_NODES:
            return ("unproven",
                    f"call at line {node.lineno}: {_SIZE_REASON}", None)
        neg_formula = translator._neg(formula)
        assumed_safety = preceding_safety if preceding_safety is not None \
            else F_TRUE
        # Broken: exact context, preceding siblings and *every*
        # argument evaluate safely (execution really reaches the
        # call), and the requires condition is false.
        if (exact and all_safety is not None
                and preceding_safety is not None) or (
                    self.collect_broken and exact_except_calls):
            # In collect mode an unknown preceding safety (an
            # earlier user call) is not assumed safe for the
            # *proven* verdict -- it only stops hiding a
            # call site whose arguments concretely violate the
            # contract under every known guard/safety formula.
            query = f_and([full_context,
                           preceding_safety
                           if preceding_safety is not None
                           else F_TRUE,
                           all_safety if all_safety is not None
                           else F_TRUE,
                           neg_formula])
            status, model = self._solve(query, translator.scope.bounds)
            if status == "sat":
                validated = self._validate_requires_counterexample(
                    sig, cond, node, path, caller, model, reach_exprs)
                if validated is None and self.collect_broken:
                    validated = self._validate_requires_args_only(
                        sig, cond, node, path, caller, model)
                if validated is not None:
                    caller_name, caller_sig, scope = caller
                    # Caller parameters are context, the
                    # callee's validated argument values are
                    # the counterexample itself: both are
                    # shown, and a name the two share is
                    # labelled with the caller's function
                    # instead of suppressing the callee's
                    # value -- g(n) calling f(0 - 1, n * n)
                    # against requires n >= 0 used to read
                    # "counterexample: n=0, m=0", the
                    # caller's n standing where f's n=-1
                    # belonged, a counterexample that looks
                    # like it satisfies the contract.
                    callee_names = {
                        pname for pname, _t, _m in sig.params}
                    parts = []
                    if caller_sig is not None:
                        for pname, ptype, _mut in caller_sig.params:
                            if ptype in ("int", "bool"):
                                raw = model.get(
                                    scope.param_var(pname, ptype), 0)
                                shown = bool(raw) if ptype == "bool" else raw
                                label = pname
                                if pname in callee_names \
                                        and caller_name is not None:
                                    label = (
                                        f"{self.display_name(caller_name)}"
                                        f".{pname}")
                                parts.append(f"{label}={shown!r}")
                    for (pname, _ptype, _mut), value in zip(
                            sig.params, validated):
                        parts.append(f"{pname}={value!r}")
                    shown = ", ".join(parts) or "no arguments"
                    # The call site is where the callee is
                    # written, not the '(' the Call node points
                    # at: print(helper.f(0)) relates to helper.
                    func = getattr(node, "func", node)
                    return ("broken", "", (
                        node.lineno,
                        getattr(func, "col_offset",
                                getattr(node, "col_offset", 0)) + 1,
                        getattr(node, "_onyx_file_path", None),
                        shown))
                return ("unproven",
                        f"call at line {node.lineno}: a counterexample "
                        "could not be validated by executing the "
                        "context up to the call, so it is not declared "
                        "broken", None)
            if status == "unknown" and self._deadline_exceeded():
                return ("unproven", self._timeout_reason(), None)
            if status == "unknown" and self._size_limit_hit:
                return ("unproven",
                        f"call at line {node.lineno}: {_SIZE_REASON}",
                        None)
        # Unreachable call: no execution satisfying the context
        # gets safely to this call (a preceding sibling or an
        # argument always fails first, e.g. 10 // y with y == 0).
        # That is neither broken nor proven -- it is unproven, with
        # the runtime check kept.
        if preceding_safety is not None and all_safety is not None:
            reach_status, _ = self._solve(
                f_and([full_context, preceding_safety, all_safety]),
                translator.scope.bounds)
            if reach_status == "unsat":
                return ("unproven",
                        f"call at line {node.lineno} is not reachable: "
                        "no execution satisfying the context evaluates "
                        "the preceding expressions and arguments "
                        "safely, so the contract is not proven there",
                        None)
        # Proven: contract and safety hold under the context.
        if safety is None:
            return ("unproven",
                    f"call at line {node.lineno}: argument evaluation "
                    "safety is not known (nested call)", None)
        cond_status, _ = self._solve(
            f_and([full_context, assumed_safety, neg_formula]),
            translator.scope.bounds)
        safety_status, _ = self._solve(
            f_and([full_context, assumed_safety, translator._neg(safety)]),
            translator.scope.bounds)
        if cond_status == "unsat" and safety_status == "unsat":
            return ("proven", "", None)
        if cond_status == "unknown" or safety_status == "unknown":
            if self._deadline_exceeded():
                return ("unproven", self._timeout_reason(), None)
            if self._size_limit_hit:
                return ("unproven",
                        f"call at line {node.lineno}: {_SIZE_REASON}",
                        None)
            return ("unproven", "prover limit reached", None)
        if cond_status == "unsat":
            return ("unproven",
                    f"call at line {node.lineno}: overflow is possible "
                    "in the arguments or the contract, so it is not "
                    "proven on i64", None)
        if not exact:
            return ("unproven",
                    f"call at line {node.lineno}: context is not exact "
                    "(loop, ui state, another call, or a preceding "
                    "expression whose safety is not known), so the "
                    "contract is not proven there", None)
        return ("unproven",
                f"call at line {node.lineno} is not proven", None)

    def _validate_requires_counterexample(self, sig, cond, node, path,
                                          caller, model, reach_exprs):
        """Concretely execute the context up to the call.

        Returns the concrete argument values when execution really
        reaches the call and the contract is violated there, else
        None (the candidate is not trusted as broken).
        """
        caller_name, caller_sig, scope = caller
        env = {}
        if caller_sig is not None:
            for pname, ptype, _mut in caller_sig.params:
                if ptype in ("int", "bool"):
                    raw = model.get(scope.param_var(pname, ptype), 0)
                    env[pname] = bool(raw) if ptype == "bool" else raw
            # The caller's own requires must hold for these values.
            try:
                for kind, _stmt, req_cond, _text in \
                        self.contracts_of(caller_name):
                    if kind == "requires" and not concrete_bool(
                            req_cond, env):
                        return None
            except _ConcreteFail:
                return None
        try:
            if caller_name is not None:
                # Execute the caller body statement by statement
                # until the target call is reached; any failure,
                # return, or unsupported step before it means this
                # execution never makes the call.
                values = concrete_reach_call(
                    self.body_of(caller_name), env, node)
            else:
                # Top level / test / implicit main: locals from the
                # symbolic path, then preceding siblings and every
                # argument evaluated concretely in order.
                for local, (kind, value) in path.env.items():
                    self._account_work(1)
                    if kind == "int":
                        env[local] = lin_eval(value, model)
                    elif kind == "bool":
                        env[local] = formula_eval(value, model)
                for expr in reach_exprs:
                    if isinstance(expr, ir.Name) and (
                            not isinstance(expr.ctx, ir.Load)
                            or expr.id in ("print", "len", "abs", "min",
                                           "max", "int", "float", "str",
                                           "bool", "range", "list")
                            or expr.id in self.functions):
                        continue  # a reference/target, not evaluated
                    _concrete_value(expr, env)
                values = [_concrete_value(arg, env)
                          for arg in node.args]
        except _ConcreteFail:
            return None
        if len(values) != len(sig.params):
            return None
        arg_env = {pname: value for (pname, _t, _m), value
                   in zip(sig.params, values)}
        try:
            if concrete_bool(cond, arg_env):
                return None
        except _ConcreteFail:
            return None
        return values

    def _validate_requires_args_only(self, sig, cond, node, path,
                                     caller, model):
        """Collect-mode concrete re-check of the arguments alone.

        Used only when the strict reach-the-call validation
        failed because an earlier user call (itself possibly a
        broken contract) precedes this site: `onx check`
        reports every broken contract in one run instead of
        making the user fix one to discover the next.  The
        solver query already enforced every known guard and
        safety formula; here the argument values are evaluated
        concretely from the model/path environment and the
        contract must really be false for them.  An argument
        that needs a user call, or a local whose value came
        from one, does not validate.
        """
        caller_name, caller_sig, scope = caller
        env = {}
        if caller_sig is not None:
            for pname, ptype, _mut in caller_sig.params:
                if ptype in ("int", "bool"):
                    raw = model.get(scope.param_var(pname, ptype), 0)
                    env[pname] = bool(raw) if ptype == "bool" else raw
            try:
                for kind, _stmt, req_cond, _text in \
                        self.contracts_of(caller_name):
                    if kind == "requires" and not concrete_bool(
                            req_cond, env):
                        return None
            except _ConcreteFail:
                return None
        for local, (kind, value) in path.env.items():
            if local in env:
                continue
            if kind == "int":
                env[local] = lin_eval(value, model)
            elif kind == "bool":
                env[local] = formula_eval(value, model)
        try:
            values = [_concrete_value(arg, env)
                      for arg in node.args]
        except _ConcreteFail:
            return None
        if len(values) != len(sig.params):
            return None
        arg_env = {pname: value for (pname, _t, _m), value
                   in zip(sig.params, values)}
        try:
            if concrete_bool(cond, arg_env):
                return None
        except _ConcreteFail:
            return None
        return values

def verify_contracts(compiler, time_budget=None,
                     skip_ensures_names=None, budget_label="build",
                     per_function_budget=None, ensures_order=None,
                     collect_broken=False):
    """Run verification; returns (report_lines, verifier).

    Raises BrokenContract when a contract is proven broken with a
    verified counterexample.  ``time_budget`` overrides the
    whole-build total (``onx check`` declares a much smaller
    one; whatever it cannot decide degrades to unproven with
    the budget reason, never to a guess).
    """
    verifier = Verifier(compiler, time_budget=time_budget,
                        skip_ensures_names=skip_ensures_names,
                        budget_label=budget_label,
                        per_function_budget=per_function_budget,
                        ensures_order=ensures_order,
                        collect_broken=collect_broken)
    try:
        lines = verifier.verify()
    except BrokenContract as e:
        e.verifier = verifier
        raise
    return lines, verifier
