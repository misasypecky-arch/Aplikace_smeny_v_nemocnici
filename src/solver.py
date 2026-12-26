# Autor: [JMÉNO PŘÍJMENÍ] | [TŘÍDA, ŠKOLA] | 2026
"""Pravidla plánování a prohledávání do hloubky (backtracking).

Rozpis = seznam slotů; slot 0 = 1D, slot 1 = 1N, slot 2 = 2D, ...
Každý slot je n-tice jmen lékařů.
"""
from itertools import combinations


def slot_name(slot):
    return f"{slot // 2 + 1}{'DN'[slot % 2]}"


def available(doctor, slot):
    return (slot // 2 + 1 not in doctor.get("vacation", [])
            and slot_name(slot) not in doctor.get("unavailable", []))


def options(cfg, plan):
    """Všechna přípustná obsazení následující služby po částečném rozpisu."""
    slot, day = len(plan), len(plan) // 2
    size = cfg["doctors_per_shift"]["DN"[slot % 2]]
    used = {d["name"]: sum(d["name"] in s for s in plan) for d in cfg["doctors"]}

    # Ořezání: zbývá lékařům dost služeb na dokončení rozpisu?
    remaining = sum(cfg["doctors_per_shift"]["DN"[s % 2]] for s in range(slot, 2 * cfg["days"]))
    if sum(max(0, d["max_shifts"] - used[d["name"]]) for d in cfg["doctors"]) < remaining:
        return []

    previous = set(plan[-1]) if plan else set()

    def worked(name, past_day):
        return name in plan[2 * past_day] or name in plan[2 * past_day + 1]

    candidates = []
    k = cfg["max_consecutive_days"]
    for d in cfg["doctors"]:
        name = d["name"]
        if (not available(d, slot)
                or used[name] >= d["max_shifts"]
                or name in previous  # žádných 24 h v kuse (D->N ani N->D)
                or (day >= k and all(worked(name, i) for i in range(day - k, day)))):
            continue
        candidates.append(d)

    # Preference: nejdřív ti, kdo nechtějí volno a mají nejméně služeb
    candidates.sort(key=lambda d: (slot_name(slot) in d.get("prefer_off", []), used[d["name"]]))

    together = [set(p) for p in cfg.get("forbidden_together", [])]
    successive = [set(p) for p in cfg.get("forbidden_successive", [])]
    result = []
    for team in combinations(candidates, size):
        names = tuple(sorted(d["name"] for d in team))
        if cfg["require_attested"] and not any(d.get("attested") for d in team):
            continue
        if any(pair <= set(names) for pair in together):
            continue
        if any({a, b} in successive for a in names for b in previous):
            continue
        result.append(names)
    return result


def search(cfg, plan, tick=lambda: True):
    """Generuje všechna dokončení rozpisu. tick() vrací False = skonči."""
    if not tick():
        return
    if len(plan) == 2 * cfg["days"]:
        yield list(plan)
        return
    for team in options(cfg, plan):
        plan.append(team)
        yield from search(cfg, plan, tick)
        plan.pop()


def split(cfg, wanted):
    """Rozdělí prostor řešení na disjunktní začátky rozpisů (úkoly pro procesy)."""
    prefixes, depth = [[]], 0
    while prefixes and depth < 2 * cfg["days"] and len(prefixes) < wanted:
        prefixes = [p + [team] for p in prefixes for team in options(cfg, p)]
        depth += 1
    return prefixes


def diagnose(cfg):
    """Rychlá kontrola, proč by rozpis nemusel existovat."""
    problems, total = [], 0
    for slot in range(2 * cfg["days"]):
        size = cfg["doctors_per_shift"]["DN"[slot % 2]]
        total += size
        free = [d for d in cfg["doctors"] if available(d, slot) and d["max_shifts"] > 0]
        if len(free) < size:
            problems.append(f"{slot_name(slot)}: dostupných {len(free)}, potřeba {size}")
        elif cfg["require_attested"] and not any(d.get("attested") for d in free):
            problems.append(f"{slot_name(slot)}: žádný dostupný atestovaný lékař")
    capacity = sum(d["max_shifts"] for d in cfg["doctors"])
    if capacity < total:
        problems.append(f"Celková kapacita {capacity} služeb < potřeba {total}")
    return problems
