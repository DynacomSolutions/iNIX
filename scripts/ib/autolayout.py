#!/usr/bin/env python3
"""Auto Layout's solver (mo-hmukin): linear constraints with priorities, exact in rational numbers.

A required constraint (priority 1000) always holds. The others keep their errors as small as possible, priority by priority: a higher one always wins over all lower ones, and
errors of one priority add up. That is the Cassowary method (Badros, Borning, Stuckey 2001) with a goal that is compared priority by priority. loose() finds what the constraints
leave open, because several solutions can be equally good.
"""
from fractions import Fraction


def exact(x):
    """A number as an integer or a fraction: floats are exact in binary."""
    if isinstance(x, int): return x
    q = Fraction(x)
    return q.numerator if q.denominator == 1 else q


def ratio(a, b):
    if a.__class__ is int and b.__class__ is int:
        if b in (1, -1): return a * b
        q = Fraction(a, b)
    else: q = Fraction(a) / b
    return q.numerator if q.denominator == 1 else q


def whole(q):
    """A fraction without a denominator as an integer: integers are many times faster, and nearly all numbers of a layout are whole."""
    return q.numerator if q.__class__ is Fraction and q.denominator == 1 else q


class Unsatisfiable(ValueError): pass


class Expr(dict):
    """A linear expression: {variable: factor}, the constant under None."""

    def __add__(self, o):
        r = Expr(self)
        for k, v in (o.items() if isinstance(o, dict) else ((None, exact(o)),)):
            v += r.get(k, 0)
            if v or k is None: r[k] = v
            else: del r[k]
        return r

    def __mul__(self, m):
        m = exact(m)
        return Expr({k: v * m for k, v in self.items()}) if m else Expr()

    def __sub__(self, o): return self + (o * -1 if isinstance(o, Expr) else -exact(o))

    __radd__ = __add__
    __rmul__ = __mul__


class Engine:
    """rows: {basic variable: [constant, {other variable: factor}]}. Variables above 0 are free, those below 0 (slacks and errors) are never negative. goal: {priority: [constant, {variable: factor}]}."""

    def __init__(self): self.rows, self.goal, self.uses, self.top, self.low = {}, {}, {}, 0, 0

    def var(self):
        self.top += 1
        return Expr({self.top: 1})

    def slack(self):
        self.low -= 1
        return self.low

    # ---- rows ---------------------------------------------------------------------------------------------------------------------------
    def put(self, v, row):
        self.rows[v] = row
        for k in row[1]: self.uses.setdefault(k, set()).add(v)

    def swap(self, row, v, by, owner=None):
        """row, with the variable v replaced by the expression by."""
        m = row[1].pop(v); row[0] = whole(row[0] + m * by[0]); t = row[1]
        for k, x in by[1].items():
            y = t.get(k, 0) + m * x
            if y:
                t[k] = y if y.__class__ is int else whole(y)
                if owner is not None: self.uses.setdefault(k, set()).add(owner)
            else:
                del t[k]
                if owner is not None: self.uses[k].discard(owner)

    def replace(self, v, by):
        for r in self.uses.pop(v, ()):
            if r in self.rows and v in self.rows[r][1]: self.swap(self.rows[r], v, by, r)
        for g in self.goal.values():
            if v in g[1]: self.swap(g, v, by)

    def solve_for(self, row, v):
        """v as an expression, from 0 = row."""
        t = dict(row[1]); m = t.pop(v)
        return [ratio(-row[0], m), {k: ratio(-x, m) for k, x in t.items()}]

    def pivot(self, leave, enter):
        row = self.rows.pop(leave)
        for k in row[1]: self.uses[k].discard(leave)
        by = self.solve_for([row[0], {**row[1], leave: -1}], enter); self.replace(enter, by); self.put(enter, by)

    # ---- constraints --------------------------------------------------------------------------------------------------------------------
    def add(self, left, relation, right=0, priority=1000):
        """left relation right, with relation one of "=", ">=" and "<="."""
        e = left - right if isinstance(right, Expr) else left + -exact(right)
        if relation == "<=": e, relation = e * -1, ">="
        row = [e.get(None, 0), {k: v for k, v in e.items() if k is not None}]
        for v in [v for v in row[1] if v in self.rows]: self.swap(row, v, self.rows[v])
        p = float(priority); soft = p < 1000; new = []
        if relation == ">=": s = self.slack(); row[1][s] = -1; new.append(s)
        if soft:
            g = self.goal.setdefault(p, [0, {}])
            for sign in ((1, -1) if relation == "=" else (1,)): s = self.slack(); row[1][s] = sign; new.append(s); g[1][s] = 1
        free = next((v for v in row[1] if v > 0), None)
        if free is not None: self.enter(row, free); return
        if not row[1]:
            if row[0]: raise Unsatisfiable("the required constraints contradict each other")
            return
        for s in new:
            if (row[0] >= 0) == (row[1][s] < 0) or not row[0]: self.enter(row, s); return
        # a required constraint that does not hold at the present point: move there first
        a = self.slack(); row = row if row[0] >= 0 else [-row[0], {k: -v for k, v in row[1].items()}]; self.put(a, row); keep, self.goal = self.goal, {"start": [row[0], dict(row[1])], **{("keep", k): v for k, v in self.goal.items()}}
        self.optimise(only="start"); left_over = self.goal.pop("start")[0]; self.goal = {k[1]: v for k, v in self.goal.items()}
        if left_over:  # only the row of a knows this constraint: without it all is as before
            for k in self.rows.pop(a)[1]: self.uses[k].discard(a)
            raise Unsatisfiable("the required constraints contradict each other")
        if a in self.rows:
            row = self.rows[a]; k = next(iter(row[1]), None)
            if k is None: del self.rows[a]
            else: self.pivot(a, k)
        for r in self.uses.pop(a, ()): self.rows[r][1].pop(a, None)
        for g in self.goal.values(): g[1].pop(a, None)

    def attempt(self, left, relation, right=0):
        """Adds a required constraint, unless it contradicts the others: -> whether it holds."""
        try: self.add(left, relation, right); return True
        except Unsatisfiable: return False

    def enter(self, row, v): by = self.solve_for(row, v); self.replace(v, by); self.put(v, by)

    def optimise(self, only=None):
        order = [only] if only is not None else sorted(self.goal, reverse=True)
        while True:
            enter = None; settled = set()
            for p in order:  # the first priority that still can fall, without a loss in a higher one
                t = self.goal[p][1]; c = [v for v, x in t.items() if x < 0 and v not in settled]
                if c: enter = max(c); break
                settled |= {v for v, x in t.items() if x > 0}
            if enter is None: return
            best = None
            for r in self.uses.get(enter, ()):
                x = self.rows[r][1][enter]
                if r < 0 and x < 0:
                    q = (ratio(self.rows[r][0], -x), -r)
                    if best is None or q < best[0]: best = (q, r)
            if best is None: raise ValueError("the goal has no lower limit")
            self.pivot(best[1], enter)

    def value(self, e): return sum((v * (self.rows[k][0] if k in self.rows else 0) if k is not None else v) for k, v in e.items())

    def loose(self, es):
        """The positions in es of the expressions that another solution of the same quality would change. Call it after optimise(); nothing can be added afterwards."""
        dead = {v for g in self.goal.values() for v, x in g[1].items() if x}; self.goal = {}  # a variable that costs something is 0 in every best solution
        for v in dead:
            for r in self.uses.pop(v, ()): self.rows[r][1].pop(v, None)
        return [n for n, e in enumerate(es) if any(self.grows(e * m) for m in (1, -1))]

    def grows(self, e):
        """Whether the expression can become greater. Only pivots that change no value are made, by the smallest index first (Bland's rule), so that the search ends."""
        while True:
            t = {}
            for k, v in e.items():
                if k is None: continue
                for q, x in (self.rows[k][1].items() if k in self.rows else ((k, 1),)): t[q] = t.get(q, 0) + v * x
            if any(x and q > 0 for q, x in t.items()): return True  # a variable without a limit
            q = max((q for q, x in t.items() if x > 0), default=None)
            if q is None: return False
            limit = [(ratio(self.rows[r][0], -self.rows[r][1][q]), -r) for r in self.uses.get(q, ()) if r < 0 and self.rows[r][1][q] < 0]
            if not limit or min(limit)[0] > 0: return True
            self.pivot(-min(limit)[1], q)
