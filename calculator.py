"""calculator.py - the calculation engine behind MeltCalc.

Pure Python, standard library only. No input()/print() in here, so every
function can be tested on its own (see tests/test_calculator.py).

The maths in one paragraph
--------------------------
For every alloying element e in the target, the element mass that must end up
in the melt is  target_wt% x melt_mass.  Impurities already present in the
base metal supply part of it, and burn-off (recovery < 100 %) means a little
more must be charged.  The master-alloy masses are found by solving
    sum_j  mass_j x fraction_of_e_in_alloy_j  =  element_mass_needed_e
(non-negative least squares, so no alloy mass can come out negative).  The
base metal is whatever is left to reach the melt mass.
"""

import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field

ELEMENTS = set(
    "H Li Be B C N O Na Mg Al Si P S K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As "
    "Se Sr Y Zr Nb Mo Ag Cd In Sn Sb Te Ba La Ce Nd Gd W Pb Bi".split()
)
MIN_WEIGH_G = 2.0           # below this, suggestions prefer a more dilute master alloy
OTHER = "Other impurities"  # label for the unnamed part of (100 - purity)

_NUM = r"(\d+(?:\.\d+)?|\.\d+)"
_TOKEN = re.compile(rf"^(?:{_NUM}\s*)?([A-Z][a-z]?)(?:\s*{_NUM})?$")


# --------------------------------------------------------------------------
# Data model + database
# --------------------------------------------------------------------------
@dataclass
class Additive:
    """A master alloy or pure metal. composition: element -> wt% (sums to 100)."""
    name: str
    composition: dict
    kind: str = "master"     # 'master', 'pure' or 'custom'
    note: str = ""
    base: str = None         # the balance element

    def alloying(self):
        return {e: w for e, w in self.composition.items() if e != self.base and w > 0}


def load_database(path=None):
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "master_alloys.json")
    with open(path, encoding="utf-8") as fh:
        db = json.load(fh)
    additives = []
    for m in db["master_alloys"]:
        comp = dict(m["alloying"])
        comp[m["base"]] = round(100 - sum(comp.values()), 6)
        additives.append(Additive(m["name"], comp, "master", m.get("note", ""), m["base"]))
    for el in db["pure_additions"]:
        additives.append(Additive("Pure " + el, {el: 100.0}, "pure", "", el))
    db["additives"] = additives
    return db


def additives_for(db, base):
    """Master alloys of this base metal, plus every pure metal except the base itself."""
    return [a for a in db["additives"]
            if (a.kind == "master" and a.base == base) or (a.kind == "pure" and a.base != base)]


# --------------------------------------------------------------------------
# Parsing user input
# --------------------------------------------------------------------------
def parse_alloy_code(text):
    """'Al-4.5Cu-0.5Mg' -> ('Al', {'Cu': 4.5, 'Mg': 0.5}).  Balance may be None."""
    tokens = [t.strip() for t in re.split(r"\s*[-\u2013\u2014]\s*", text.strip()) if t.strip()]
    if not tokens:
        raise ValueError("Nothing to read. Try something like Al-4.5Cu-0.5Mg.")
    balance, amounts = None, {}
    for t in tokens:
        m = _TOKEN.match(t)
        if not m:
            raise ValueError(f"I couldn't read '{t}'. Use element symbols with a capital "
                             "letter, e.g. Al-4.5Cu-0.5Mg.")
        pre, el, post = m.groups()
        if el not in ELEMENTS:
            raise ValueError(f"'{el}' is not a recognised element symbol.")
        if pre and post:
            raise ValueError(f"'{t}' has two numbers - use either 4.5Cu or Cu4.5.")
        if el in amounts or el == balance:
            raise ValueError(f"{el} appears more than once.")
        num = pre or post
        if num is None:
            if balance is not None:
                raise ValueError("Only one element can be the balance (the one without a number).")
            balance = el
        else:
            if float(num) <= 0:
                raise ValueError(f"The amount of {el} must be greater than 0.")
            amounts[el] = float(num)
    return balance, amounts


def parse_pairs(text):
    """'Fe 0.15, Si 0.08' (also 'Fe=0.15 Si=0.08') -> {'Fe': 0.15, 'Si': 0.08}."""
    cleaned = re.sub(r"[=:%,;]", " ", text)
    pattern = rf"([A-Z][a-z]?)\s*{_NUM}"
    pairs = re.findall(pattern, cleaned)
    leftover = re.sub(pattern, "", cleaned).strip()
    if not pairs or leftover:
        raise ValueError("Use element symbol then amount, e.g. Fe 0.15, Si 0.08.")
    out = {}
    for el, num in pairs:
        if el not in ELEMENTS:
            raise ValueError(f"'{el}' is not a recognised element symbol.")
        if el in out:
            raise ValueError(f"{el} appears more than once.")
        if float(num) <= 0:
            raise ValueError(f"The amount of {el} must be greater than 0.")
        out[el] = float(num)
    return out


def parse_composition(text, base):
    """Target composition -> {element: wt%} for the alloying elements only."""
    text = text.strip()
    if "-" in text or "\u2013" in text:
        balance, amounts = parse_alloy_code(text)
        if balance and balance != base:
            raise ValueError(f"That alloy is written as {balance}-based, but your base "
                             f"metal is {base}.")
    else:
        amounts = parse_pairs(text)
    amounts.pop(base, None)   # base given with a number (e.g. 'Al 95.5') = the balance
    if not amounts:
        raise ValueError("No alloying elements found.")
    if sum(amounts.values()) >= 100:
        raise ValueError("The alloying elements add up to 100 wt% or more.")
    return amounts


def parse_additive_code(text, base):
    """Custom master alloy typed by the user, e.g. 'Al-30Cu' or 'Cu-12P'."""
    balance, amounts = parse_alloy_code(text)
    total = sum(amounts.values())
    if total > 100 + 1e-9:
        raise ValueError(f"'{text}' adds up to more than 100 wt%.")
    comp = dict(amounts)
    if balance is None and abs(total - 100) > 1e-9:
        balance = base                      # no balance given: assume the base metal
    if balance:
        comp[balance] = round(100 - total, 6)
    return Additive(text.strip(), comp, "custom", "typed by user", balance or base)


def parse_weight(text):
    """'500', '500 g', '2.5kg' -> grams."""
    m = re.fullmatch(rf"\s*{_NUM}\s*(kg|kilograms?|g|grams?)?\s*", text.lower())
    if not m:
        raise ValueError("Enter a weight like 1000, 500 g or 2.5 kg.")
    grams = float(m.group(1)) * (1000 if (m.group(2) or "").startswith("k") else 1)
    if not 0 < grams <= 1e7:
        raise ValueError("The weight must be greater than 0 and at most 10 000 kg.")
    return grams


# --------------------------------------------------------------------------
# Non-negative least squares (Lawson-Hanson), tiny pure-python version
# --------------------------------------------------------------------------
def _solve(M, v):
    n = len(v)
    a = [row[:] + [v[i]] for i, row in enumerate(M)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-14:
            raise ZeroDivisionError("singular")
        a[c], a[p] = a[p], a[c]
        for r in range(n):
            if r != c:
                k = a[r][c] / a[c][c]
                for cc in range(c, n + 1):
                    a[r][cc] -= k * a[c][cc]
    return [a[i][n] / a[i][i] for i in range(n)]


def _lsq(A, b, cols):
    N = [[sum(row[i] * row[k] for row in A) for k in cols] for i in cols]
    v = [sum(row[i] * bi for row, bi in zip(A, b)) for i in cols]
    return _solve(N, v)


def nnls(A, b, tol=1e-9, maxiter=500):
    """Minimise |A x - b| with x >= 0. A is a list of rows."""
    m = len(A)
    n = len(A[0]) if m else 0
    x = [0.0] * n
    P, banned = [], set()
    for _ in range(maxiter):
        r = [b[i] - sum(A[i][j] * x[j] for j in range(n)) for i in range(m)]
        w = [sum(A[i][j] * r[i] for i in range(m)) for j in range(n)]
        cand = [j for j in range(n) if j not in P and j not in banned and w[j] > tol]
        if not cand:
            break
        P.append(max(cand, key=lambda j: w[j]))
        while P:
            try:
                z = _lsq(A, b, P)
            except ZeroDivisionError:
                banned.add(P.pop())
                break
            if all(zi > 0 for zi in z):
                x = [0.0] * n
                for j, zi in zip(P, z):
                    x[j] = zi
                break
            zfull = [0.0] * n
            for j, zi in zip(P, z):
                zfull[j] = zi
            alpha = min(x[j] / (x[j] - zfull[j]) for j in P
                        if zfull[j] <= 0 and x[j] - zfull[j] > 0)
            x = [xi + alpha * (zi - xi) for xi, zi in zip(x, zfull)]
            P = [j for j in P if x[j] > tol]
            for j in range(n):
                if j not in P:
                    x[j] = 0.0
    return x


# --------------------------------------------------------------------------
# Suggestions
# --------------------------------------------------------------------------
def suggest(db, base, targets, melt_mass):
    """For each target element pick a sensible additive.
    Returns [(element, Additive or None, reason, [alternative names])]."""
    pool = additives_for(db, base)
    out = []
    for el, wt in targets.items():
        need = wt / 100 * melt_mass
        masters = [a for a in pool if a.kind == "master" and set(a.alloying()) == {el}]
        masters.sort(key=lambda a: -a.composition[el])
        pure = [a for a in pool if a.kind == "pure" and a.base == el]
        if masters:
            choice = next((a for a in masters
                           if need / (a.composition[el] / 100) >= MIN_WEIGH_G), None)
            if choice is None:
                choice = masters[-1]
                why = "most dilute option, so the amount is easy to weigh"
            elif choice is masters[0]:
                why = "most concentrated option: smallest addition"
            else:
                why = "more dilute than the richest option, so the amount is easy to weigh"
            alts = [a.name for a in masters if a is not choice] + [a.name for a in pure]
            out.append((el, choice, why, alts))
        elif pure:
            out.append((el, pure[0], f"{el} is normally added as pure metal "
                        f"(no standard {base} master alloy in the database)", []))
        else:
            out.append((el, None, "nothing in the database - type your own, e.g. Al-30Cu", []))
    return out


# --------------------------------------------------------------------------
# The calculation
# --------------------------------------------------------------------------
@dataclass
class Result:
    ok: bool
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    melt_mass: float = 0.0
    base: str = ""
    purity: float = 100.0
    base_mass: float = 0.0
    additive_masses: list = field(default_factory=list)   # [(Additive, grams)]
    total_charge: float = 0.0
    final_mass: float = 0.0
    composition: dict = field(default_factory=dict)       # element -> wt% achieved
    targets: dict = field(default_factory=dict)


def calculate(base, purity, impurities, targets, additives, melt_mass, recovery=None):
    """Return a Result. Masses in grams, compositions in wt%."""
    M = float(melt_mass)
    res = Result(False, melt_mass=M, base=base, purity=purity, targets=dict(targets))
    recovery = {e: r for e, r in (recovery or {}).items() if e != base}
    R = lambda e: recovery.get(e, 1.0)
    elements = list(targets)

    if M <= 0:
        res.errors.append("The casting weight must be greater than zero.")
    if base in targets:
        res.errors.append(f"{base} is the base metal; list only the alloying elements.")
    named = sum(impurities.values())
    spare = 100 - purity
    if named > spare + 1e-9:
        res.errors.append(f"The named impurities ({named:g} wt%) exceed 100 - purity ({spare:g} wt%).")
    missing = [e for e in elements if not any(a.composition.get(e, 0) > 0 for a in additives)]
    if missing:
        res.errors.append("None of the chosen additives supplies: " + ", ".join(missing) + ".")
    if res.errors:
        return res

    frac = {base: purity / 100}
    for e, p in impurities.items():
        frac[e] = frac.get(e, 0) + p / 100
    other = max(0.0, (spare - named) / 100)
    base_factor = sum(f * R(x) for x, f in frac.items()) + other
    alloy_factor = [sum(w / 100 * R(x) for x, w in a.composition.items()) for a in additives]
    A = [[a.composition.get(e, 0) / 100 for a in additives] for e in elements]

    b, masses = M, [0.0] * len(additives)
    for _ in range(200):                      # base metal and impurities depend on each other
        need = [max(0.0, targets[e] / 100 * M - b * frac.get(e, 0) * R(e)) / R(e)
                for e in elements]
        masses = nnls(A, need)
        b_new = (M - sum(m * f for m, f in zip(masses, alloy_factor))) / base_factor
        if b_new < 0 or abs(b_new - b) < 1e-10:
            b = b_new
            break
        b = b_new
    if b < -1e-9:
        res.errors.append(f"The additions alone weigh {sum(masses):,.1f} g, more than the "
                          f"{M:,.0f} g melt. Use more concentrated master alloys.")
        return res
    b = max(b, 0.0)

    totals = defaultdict(float)
    for x, f in frac.items():
        totals[x] += b * f
    totals[OTHER] += b * other
    for a, m in zip(additives, masses):
        for x, w in a.composition.items():
            totals[x] += m * w / 100
    final = {x: t * R(x) for x, t in totals.items() if t > 0}
    final_mass = sum(final.values())
    pct = {x: m / final_mass * 100 for x, m in final.items()}

    for e in elements:
        got = pct.get(e, 0.0)
        if abs(got - targets[e]) > 0.001:
            res.errors.append(f"{e} comes out at {got:.3f} wt% instead of {targets[e]:g} wt%. "
                              "The chosen additives bring other elements in fixed ratios, "
                              "so the target cannot be hit exactly.")
        if b * frac.get(e, 0) * R(e) > targets[e] / 100 * M + 1e-9:
            res.warnings.append(f"The base metal already contains more {e} than the target.")
    for x, v in sorted(pct.items(), key=lambda kv: -kv[1]):
        if x not in targets and x not in (base, OTHER) and v > 0.01:
            res.warnings.append(f"The chosen additives also bring {x} ({v:.3f} wt%), "
                                "which is not in your target.")
    for a, m in zip(additives, masses):
        if m < 1e-6:
            res.warnings.append(f"{a.name} is not needed - another chosen additive already "
                                "supplies that element.")
        elif m < 0.5:
            res.warnings.append(f"Only {m:.3f} g of {a.name} is needed: hard to weigh "
                                "accurately. Consider a more dilute master alloy.")

    res.base_mass = b
    res.additive_masses = list(zip(additives, masses))
    res.total_charge = b + sum(masses)
    res.final_mass = final_mass
    res.composition = pct
    res.ok = not res.errors
    return res
