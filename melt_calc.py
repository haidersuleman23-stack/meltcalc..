#!/usr/bin/env python3
"""MeltCalc - charge calculator for compositional control in melting and casting.

Run:  python melt_calc.py
Tell it the base metal, its purity, the alloy you want and which master alloys
to use (or let it suggest them). It prints how many grams of each to weigh out.

At any prompt:  ? = help   b = back   r = restart   q = quit
"""

import datetime
import os
import re
import sys

import calculator as calc

_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
if _COLOR and os.name == "nt":
    os.system("")  # switches on ANSI colours in Windows 10+ terminals
_CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}

DB = None
HELP = """
  Commands you can type at any prompt:
    ?   show this help          b   go back one step
    r   start over              q   quit
  Press Enter to accept the value shown in [brackets].
  Compositions are weight percent (wt%). Examples:  Al-4.5Cu-0.5Mg   or   Cu 4.5, Mg 0.5
"""


def paint(text, style):
    return f"\033[{_CODES[style]}m{text}\033[0m" if _COLOR else text


class Back(Exception): pass
class Restart(Exception): pass
class Quit(Exception): pass


class Goto(Exception):
    def __init__(self, index):
        self.index = index


# --------------------------------------------------------------------------
# Small UI helpers
# --------------------------------------------------------------------------
def ask(prompt, default=None, allow_empty=False):
    while True:
        shown = f" [{default}]" if default not in (None, "") else ""
        raw = input(paint(f"  {prompt}{shown}: ", "cyan")).strip()
        low = raw.lower()
        if low in ("q", "quit", "exit"):
            raise Quit
        if low in ("b", "back"):
            raise Back
        if low in ("r", "restart"):
            raise Restart
        if low in ("?", "h", "help"):
            print(HELP)
            continue
        if raw == "":
            if default not in (None, ""):
                return str(default)
            if allow_empty:
                return ""
            print(paint("  Please type an answer (or ? for help).", "yellow"))
            continue
        return raw


def yes_no(prompt, default=True):
    while True:
        raw = ask(f"{prompt} (y/n)", "y" if default else "n").lower()
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no"):
            return False
        print(paint("  Please answer y or n.", "yellow"))


def choose(prompt, options, default=1):
    for i, text in enumerate(options, 1):
        print(f"    {paint(str(i) + ')', 'bold')} {text}")
    while True:
        raw = ask(prompt, str(default))
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
        print(paint(f"  Enter a number from 1 to {len(options)}.", "yellow"))


def warn(msg):
    print(paint("  [!] " + msg, "yellow"))


def section(n, title):
    print("\n" + paint(f"Step {n} of 7  -  {title}", "bold"))
    print(paint("  " + "-" * (len(title) + 14), "dim"))


def table(headers, rows, align=None, indent=2, total_last=False):
    align = align or ["l"] * len(headers)
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *rows)]

    def fmt(cells, style=None):
        parts = [str(c).rjust(w) if al == "r" else str(c).ljust(w)
                 for c, w, al in zip(cells, widths, align)]
        line = " " * indent + "  ".join(parts)
        return paint(line, style) if style else line

    lines = [fmt(headers, "bold"), " " * indent + "  ".join("-" * w for w in widths)]
    for k, row in enumerate(rows):
        last = total_last and k == len(rows) - 1
        if last:
            lines.append(" " * indent + "  ".join("-" * w for w in widths))
        lines.append(fmt(row, "bold" if last else None))
    return lines


def alloy_label(base, targets):
    return base + "".join(f"-{v:g}{e}" for e, v in targets.items())


def fmt_mass(g):
    return f"{g:,.0f} g ({g / 1000:g} kg)" if g >= 1000 else f"{g:g} g"


def fmt_pct(x):
    return f"{x:.3f}" if x >= 0.1 else f"{x:.4f}"


def describe(ad):
    if ad.kind == "pure":
        return "pure metal"
    parts = ", ".join(f"{e} {w:g}%" for e, w in ad.alloying().items())
    return parts + (f"  ({ad.note})" if ad.note and ad.kind == "master" else "")


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------
def step_base(S):
    section(1, "Base metal")
    keys = list(DB["base_metals"])
    for i, k in enumerate(keys, 1):
        print(f"    {paint(str(i) + ')', 'bold')} {DB['base_metals'][k]['name']} ({k})")
    default = keys.index(S["base"]) + 1 if S.get("base") in keys else 1
    while True:
        raw = ask("Choose a number or type the symbol", default)
        if raw.isdigit() and 1 <= int(raw) <= len(keys):
            base = keys[int(raw) - 1]
        elif raw.capitalize() in keys:
            base = raw.capitalize()
        else:
            warn("Not in the list - pick a number or a symbol such as Al.")
            continue
        break
    if S.get("base") != base:                       # dependent answers no longer apply
        for key in ("additives", "purity", "impurities", "targets", "target_text", "recovery"):
            S.pop(key, None)
    S["base"] = base
    print(f"  Base metal: {DB['base_metals'][base]['name']}")


def step_purity(S):
    base = S["base"]
    name = DB["base_metals"][base]["name"]
    section(2, f"Purity of the {name.lower()}")
    print("  Purity of the metal you start with, e.g. 99.99 for 4N aluminum.")
    default = S.get("purity", DB["base_metals"][base]["default_purity"])
    while True:
        raw = ask(f"Purity of {name} (wt%)", f"{default:g}").replace("%", "")
        try:
            purity = float(raw)
        except ValueError:
            warn("Enter a number such as 99.7")
            continue
        if not 50 < purity <= 100:
            warn("Purity should be between 50 and 100 wt%.")
            continue
        break
    S["purity"] = purity
    S["impurities"] = S.get("impurities", {}) if purity < 100 else {}
    if purity < 100:
        spare = 100 - purity
        print(f"  The remaining {spare:.4g} wt% is impurity.")
        if yes_no("Do you know the main impurities (e.g. Fe, Si)?", bool(S["impurities"])):
            old = ", ".join(f"{e} {v:g}" for e, v in S["impurities"].items())
            while True:
                raw = ask("Impurities in wt%, e.g. Fe 0.15, Si 0.08", old or None)
                try:
                    imp = calc.parse_pairs(raw)
                    if base in imp:
                        raise ValueError(f"{base} is the base metal - leave it out.")
                    if sum(imp.values()) > spare + 1e-9:
                        raise ValueError(f"They add up to more than the {spare:.4g} wt% available.")
                except ValueError as exc:
                    warn(str(exc))
                    continue
                S["impurities"] = imp
                break
        else:
            S["impurities"] = {}


def guided_target(base):
    pairs = []
    print("  Enter each alloying element, then its wt%. Press Enter on the symbol when finished.")
    while True:
        el = ask("Element symbol (Enter when done)", allow_empty=True)
        if not el:
            if pairs:
                return ", ".join(pairs)
            warn("Add at least one element.")
            continue
        el = el.capitalize()
        if el not in calc.ELEMENTS or el == base:
            warn(f"'{el}' is not a valid alloying element here.")
            continue
        val = ask(f"  wt% of {el}")
        try:
            if float(val) <= 0:
                raise ValueError
        except ValueError:
            warn("Enter a positive number.")
            continue
        pairs.append(f"{el} {float(val):g}")


def step_target(S):
    base = S["base"]
    section(3, "Target alloy composition")
    print(f"  What should the final {base} alloy contain? The balance is {base}.")
    print("  Type it like  Al-4.5Cu-0.5Mg  or  Cu 4.5, Mg 0.5   (or 'guide' for step-by-step).")
    default = S.get("target_text")
    while True:
        raw = ask("Target composition", default)
        if raw.lower() == "guide":
            raw = guided_target(base)
        try:
            targets = calc.parse_composition(raw, base)
        except ValueError as exc:
            warn(str(exc))
            continue
        break
    S["targets"], S["target_text"] = targets, raw
    rows = [[e, f"{v:g}"] for e, v in targets.items()]
    rows.append([f"{base} (balance)", f"{100 - sum(targets.values()):.4g}"])
    print("\n  Understood:  " + paint(alloy_label(base, targets), "bold"))
    print("\n".join(table(["Element", "wt%"], rows, ["l", "r"])))


def step_weight(S):
    section(4, "Casting weight")
    print("  Results are given for a 1 kg (1000 g) melt unless you enter another weight.")
    default = S.get("mass", 1000.0)
    while True:
        raw = ask("Casting weight", f"{default:g} g")
        try:
            S["mass"] = calc.parse_weight(raw)
            break
        except ValueError as exc:
            warn(str(exc))
    if S["mass"] != 1000:
        print(f"  Using {fmt_mass(S['mass'])} (all quantities are scaled to this).")


def _show_options(options, targets, base):
    for i, ad in enumerate(options, 1):
        print(f"    {paint(str(i).rjust(2) + ')', 'bold')} {ad.name.ljust(11)} {describe(ad)}")


def _manual_pick(S):
    base, targets = S["base"], S["targets"]
    everything = calc.additives_for(DB, base)
    relevant = [a for a in everything if set(a.alloying()) & set(targets)]
    options = relevant
    print("\n  Master alloys and pure metals that contain your target elements:")
    _show_options(options, targets, base)
    print("  Type numbers separated by commas (e.g. 1,4,9). You can also type your own master")
    print("  alloy, e.g. Al-30Cu. Type 'all' to list every option in the database.")
    kept = S.get("additives")
    while True:
        raw = ask("Your choice" + (" (Enter keeps the previous choice)" if kept else ""),
                  allow_empty=bool(kept))
        if not raw:
            return kept
        if raw.lower() == "all":
            options = everything
            _show_options(options, targets, base)
            continue
        chosen, problem = [], None
        for tok in filter(None, re.split(r"[,\s]+", raw)):
            if tok.isdigit():
                if 1 <= int(tok) <= len(options):
                    chosen.append(options[int(tok) - 1])
                else:
                    problem = f"{tok} is not in the list (1-{len(options)})."
            else:
                try:
                    chosen.append(calc.parse_additive_code(tok, base))
                except ValueError as exc:
                    problem = str(exc)
        if problem:
            warn(problem)
            continue
        unique = list({a.name: a for a in chosen}.values())
        missing = [e for e in targets
                   if not any(a.composition.get(e, 0) > 0 for a in unique)]
        if missing:
            for e in missing:
                hints = [a.name for a in everything if a.composition.get(e, 0) > 0
                         and a.kind != "custom"]
                warn(f"Nothing you chose supplies {e}. Options: " + ", ".join(hints[:6]))
            continue
        return unique


def step_alloys(S):
    base, targets, mass = S["base"], S["targets"], S["mass"]
    section(5, "Master alloys")
    print("  Which master alloys (or pure metals) will you add during melting?")
    mode = choose("How do you want to choose?",
                  ["Suggest them for me (recommended)", "I will choose them myself"], 1)
    if mode == 0:
        sug = calc.suggest(DB, base, targets, mass)
        rows = [[e, f"{targets[e] / 100 * mass:.2f}", ad.name if ad else "-", why]
                for e, ad, why, _ in sug]
        print("\n" + "\n".join(table(["Element", "Needed (g)", "Suggested", "Why"], rows,
                                     ["l", "r", "l", "l"])))
        for e, ad, _, alts in sug:
            if alts:
                print(paint(f"  Other options for {e}: {', '.join(alts)}", "dim"))
        if all(ad for _, ad, _, _ in sug):
            if yes_no("\n  Use these?", True):
                S["additives"] = [ad for _, ad, _, _ in sug]
                return
        else:
            warn("Some elements have no ready-made option - please choose manually.")
    S["additives"] = _manual_pick(S)
    print("  Chosen: " + ", ".join(a.name for a in S["additives"]))


def step_losses(S):
    base, targets = S["base"], S["targets"]
    section(6, "Melt losses (burn-off)")
    affected = {e: DB["recovery"][e] for e in targets if e in DB["recovery"] and e != base}
    if not affected:
        print("  None of your target elements normally burns off much, so no losses are applied.")
        S["recovery"] = {}
        return
    print("  Volatile elements such as Mg or Zn lose some metal as vapor or oxide. The program")
    print("  can charge a little extra so the casting still hits the target.")
    if not yes_no("Compensate for typical burn-off losses?", bool(S.get("recovery"))):
        S["recovery"] = {}
        return
    prev = S.get("recovery") or {}
    rec = {e: prev.get(e, r) for e, r in affected.items()}
    while True:
        print("\n" + "\n".join(table(["Element", "Recovery (%)"],
                                     [[e, f"{r * 100:g}"] for e, r in rec.items()], ["l", "r"])))
        raw = ask("Press Enter to accept, or change e.g. Mg=85, Zn=92", allow_empty=True)
        if not raw:
            break
        changes = re.findall(r"([A-Z][a-z]?)\s*=\s*(\d+(?:\.\d+)?)", raw)
        bad = [e for e, v in changes if e not in rec or not 50 <= float(v) <= 100]
        if not changes or bad:
            warn("Use element=percent for elements in the table (50-100), e.g. Mg=85.")
            continue
        for e, v in changes:
            rec[e] = float(v) / 100
    S["recovery"] = rec


STEP_NAMES = ["Base metal", "Purity", "Target composition", "Casting weight",
              "Master alloys", "Melt losses"]


def step_confirm(S):
    section(7, "Check and calculate")
    base = S["base"]
    imp = ", ".join(f"{e} {v:g}" for e, v in S["impurities"].items()) or "not specified"
    print(f"    Base metal      : {DB['base_metals'][base]['name']} {S['purity']:g}% pure  (impurities: {imp})")
    print(f"    Target alloy    : {alloy_label(base, S['targets'])}")
    print(f"    Casting weight  : {fmt_mass(S['mass'])}")
    print(f"    Additives       : {', '.join(a.name for a in S['additives'])}")
    rec = ", ".join(f"{e} {r * 100:g}%" for e, r in S["recovery"].items()) or "none"
    print(f"    Burn-off        : {rec}\n")
    if choose("What next?", ["Calculate", "Change one of my answers"], 1) == 1:
        idx = choose("Which one?", STEP_NAMES, 1)
        raise Goto(idx)


STEPS = [step_base, step_purity, step_target, step_weight, step_alloys, step_losses, step_confirm]


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------
def render_report(S, res):
    base, targets = S["base"], S["targets"]
    name = DB["base_metals"][base]["name"]
    L = [""]
    L.append(paint(f"RESULT: charge for a {fmt_mass(res.melt_mass)} melt of "
                   f"{alloy_label(base, targets)}", "bold"))
    L.append("")
    if not res.ok:
        for e in res.errors:
            L.append(paint("  [x] " + e, "red"))
        return "\n".join(L)

    total = res.total_charge
    rows = [[f"{name} ({res.purity:g}% pure)", f"{res.base_mass:,.2f}",
             f"{res.base_mass / total * 100:.2f}"]]
    for ad, g in res.additive_masses:
        label = ad.name + ("  (not needed)" if g < 1e-6 else "")
        rows.append([label, f"{g:,.2f}", f"{g / total * 100:.2f}"])
    rows.append(["Total charge to melt", f"{total:,.2f}", "100.00"])
    L.append(paint("  Weigh out:", "green"))
    L += table(["Material", "Weight (g)", "% of charge"], rows, ["l", "r", "r"], total_last=True)
    loss = total - res.final_mass
    if loss > 0.005:
        L.append(f"  Expected burn-off: {loss:.2f} g, leaving a {res.final_mass:,.1f} g casting.")

    comp = res.composition
    rows = []
    for e, t in targets.items():
        g = comp.get(e, 0.0)
        rows.append([e, f"{t:g}", fmt_pct(g), f"{g - t:+.3f}"])
    rows.append([f"{base} (balance)", "-", fmt_pct(comp.get(base, 0.0)), ""])
    for x, v in sorted(comp.items(), key=lambda kv: -kv[1]):
        if x != base and x not in targets:
            rows.append([x, "-", fmt_pct(v), ""])
    L.append("")
    L.append(paint("  Composition check (wt%):", "green"))
    L += table(["Element", "Target", "Achieved", "Diff"], rows, ["l", "r", "r", "r"])

    if res.warnings:
        L.append("")
        L += [paint("  [!] " + w, "yellow") for w in res.warnings]
    L.append("")
    L.append(paint("  Tip: charge the base metal and high-melting master alloys first; add volatile",
                   "dim"))
    L.append(paint("  metals (Mg, Zn) last and as close to pouring as practical.", "dim"))
    return "\n".join(L)


def plain(fn, *args):
    global _COLOR
    old, _COLOR = _COLOR, False
    try:
        return fn(*args)
    finally:
        _COLOR = old


def save_report(S, res):
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.abspath(f"meltcalc_report_{stamp}.txt")
    base = S["base"]
    imp = ", ".join(f"{e} {v:g}" for e, v in S["impurities"].items()) or "not specified"
    header = [f"MeltCalc report - {datetime.datetime.now():%Y-%m-%d %H:%M}",
              f"Base metal: {DB['base_metals'][base]['name']} {S['purity']:g}% (impurities: {imp})",
              "Burn-off: " + (", ".join(f"{e} {r * 100:g}%" for e, r in S["recovery"].items()) or "none")]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(header) + "\n" + plain(render_report, S, res) + "\n")
    return path


def results_loop(S):
    while True:
        res = calc.calculate(S["base"], S["purity"], S["impurities"], S["targets"],
                             S["additives"], S["mass"], S["recovery"])
        print(render_report(S, res))
        if not res.ok:
            print()
            if yes_no("Go back and adjust your answers?", True):
                raise Goto(len(STEPS) - 1)
            return "quit"
        print()
        pick = choose("What next?", ["Save this report to a text file",
                                     "Recalculate for a different casting weight",
                                     "Change one of my answers",
                                     "Start a new calculation",
                                     "Quit"], 4)
        if pick == 0:
            print(paint(f"  Saved: {save_report(S, res)}", "green"))
        elif pick == 1:
            step_weight(S)
        elif pick == 2:
            raise Goto(len(STEPS) - 1)
        elif pick == 3:
            return "new"
        else:
            return "quit"


def main():
    global DB
    DB = calc.load_database()
    print(paint("\n  MeltCalc - melting & casting charge calculator", "bold"))
    print("  Tells you how many grams of base metal and master alloys to melt for your alloy.")
    print(HELP)
    S, i = {}, 0
    while True:
        try:
            while i < len(STEPS):
                STEPS[i](S)
                i += 1
            if results_loop(S) == "quit":
                break
            S.clear()
            i = 0
            print("\n" + "=" * 60)
        except Back:
            i = max(0, i - 1)
        except Goto as g:
            i = g.index
        except Restart:
            S.clear()
            i = 0
            print(paint("\n  Starting over.", "yellow"))
        except Quit:
            break
        except (EOFError, KeyboardInterrupt):
            break
    print("\n  Thanks for using MeltCalc. Good melting!\n")


if __name__ == "__main__":
    main()
