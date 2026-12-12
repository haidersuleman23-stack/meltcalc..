# MeltCalc

A friendly command-line calculator for **compositional control in melting and casting**.
Tell it your base metal, its purity and the alloy you want. It tells you how many grams of
base metal and master alloys to weigh out. Pure Python 3.8+, standard library only, no install step.

```
python melt_calc.py
```

## What it does

1. Asks for the **base metal** (Al, Cu, Mg, Zn, Fe, Ni, Ti, Sn, Pb) and its **purity** (e.g. 99.99 %),
   plus known impurities (e.g. `Fe 0.15, Si 0.08`) if you have them.
2. Asks for the **target composition** in wt%: `Al-4.5Cu-0.5Mg`, `Cu 4.5, Mg 0.5`, or type `guide` for step-by-step entry.
3. Asks for the **casting weight** (default 1000 g; also accepts `500 g`, `2.5 kg`).
4. Lets you **choose master alloys yourself** (including typing your own, e.g. `Al-30Cu`) or **suggests them** for your composition.
5. Optionally compensates for **burn-off** of volatile elements (Mg, Zn, ...) using editable recovery values.
6. Prints a **charge table** (grams of each material) and a **composition check** (target vs achieved).
7. Can save the report to a text file, recalculate for another casting weight, or start a new alloy.

At any prompt: `?` help, `b` back, `r` restart, `q` quit. Enter accepts the value in `[brackets]`.

## Example (Al-4.5Cu-0.5Mg from 99.99 % Al, 1 kg, with Mg burn-off)

```
  Weigh out:
  Material                Weight (g)  % of charge
  ----------------------  ----------  -----------
  Aluminum (99.99% pure)      905.00        90.45
  Al-50Cu                      90.00         9.00
  Pure Mg                       5.56         0.56
  ----------------------  ----------  -----------
  Total charge to melt      1,000.56       100.00
  Expected burn-off: 0.56 g, leaving a 1,000.0 g casting.

  Composition check (wt%):
  Element           Target  Achieved    Diff
  ----------------  ------  --------  ------
  Cu                   4.5     4.500  +0.000
  Mg                   0.5     0.500  +0.000
  Al (balance)           -    94.991
  Other impurities       -    0.0091
```

Second example: **Cu-30Zn-1Sn brass**, 2 kg melt, 99.95 % Cu, Zn recovery 95 %.
Result: 1380.00 g Cu, 631.58 g pure Zn, 20.00 g pure Sn (total charge 2031.58 g).

## How the calculation works

For each alloying element *e*, the mass required in the melt is `target wt% x melt mass`.
Impurities already in the base metal supply part of it, and a recovery below 100 % raises the
amount that must be charged (`needed / recovery`). Master-alloy masses are found by solving

```
sum over alloys j:  mass_j x (wt fraction of e in alloy j)  =  element mass needed
```

with non-negative least squares (pure Python), so one master alloy can supply several elements
(e.g. Al-5Ti-1B) and no mass is ever negative. The base metal makes up the rest of the melt.
Because the base metal's own impurities depend on how much base is used, the program iterates
until the answer is stable. Every result is then re-checked by a forward calculation of the
final composition, and the program warns if something cannot be hit exactly.

Suggestions pick, per element, the most concentrated master alloy that still gives a weighable
amount (at least 2 g), and fall back to the pure metal where no standard master alloy exists (e.g. Mg in Al).

## Adding or editing master alloys

Edit `master_alloys.json`. Each entry lists only the alloying elements; the balance is the base metal:

```json
{"name": "Al-50Cu", "base": "Al", "alloying": {"Cu": 50}}
```

The values are typical commercial nominals. Use the numbers on your supplier's certificate for real melts.
Burn-off defaults live under `"recovery"` in the same file.

## Project layout

| File | Purpose |
|---|---|
| `melt_calc.py` | Interactive terminal interface |
| `calculator.py` | Calculation engine (no input/print, fully testable) |
| `master_alloys.json` | Editable database: base metals, master alloys, recoveries |
| `tests/test_calculator.py` | Unit tests: `python -m unittest discover -s tests` |

## Limitations

- Assumes complete dissolution and ideal mixing; no thermodynamics or slag/oxide chemistry.
- Burn-off is a single recovery factor per element, not a model of melting practice.
- Impurity amounts from the base metal are taken as given.

## License

MIT, see `LICENSE`.
