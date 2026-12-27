# Autor: Michal Sypecký | C4b | 2026
"""Datový model: načtení a kontrola konfigurace."""
import json

MODES = ("all", "limit", "timeout")


def validate(cfg):
    """Vrátí cfg, nebo vyhodí ValueError se srozumitelným popisem."""
    def need_int(value, name, low, high):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"'{name}' musí být celé číslo {low}..{high}")

    for name, low, high in (("days", 1, 62), ("workers", 1, 32), ("limit", 1, 10**6),
                            ("timeout", 1, 86400), ("max_consecutive_days", 1, 62)):
        need_int(cfg.get(name), name, low, high)
    if cfg.get("mode") not in MODES:
        raise ValueError(f"'mode' musí být jedno z {MODES}")
    if type(cfg.get("require_attested")) is not bool:
        raise ValueError("'require_attested' musí být true/false")
    for kind in "DN":
        need_int(cfg.get("doctors_per_shift", {}).get(kind), "doctors_per_shift." + kind, 1, 10)

    doctors = cfg.get("doctors")
    if not doctors:
        raise ValueError("Seznam lékařů je prázdný")
    names = [d.get("name") for d in doctors]
    if not all(names) or len(set(names)) != len(names):
        raise ValueError("Každý lékař musí mít neprázdné a jedinečné jméno")
    for d in doctors:
        need_int(d.get("max_shifts"), d["name"] + ".max_shifts", 0, 124)
        for day in d.get("vacation", []):
            need_int(day, d["name"] + ".vacation", 1, 62)
        for slot in d.get("unavailable", []) + d.get("prefer_off", []):
            if not (slot[:-1].isdigit() and slot[-1] in "DN"):
                raise ValueError(f"{d['name']}: neplatná služba '{slot}' (příklad: 3N)")
    for key in ("forbidden_together", "forbidden_successive"):
        for pair in cfg.get(key, []):
            if len(pair) != 2 or pair[0] == pair[1] or not set(pair) <= set(names):
                raise ValueError(f"'{key}': neplatná dvojice {pair}")
    return cfg


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return validate(json.load(f))
    except (OSError, json.JSONDecodeError, TypeError, AttributeError) as e:
        raise ValueError(f"Konfiguraci '{path}' nelze načíst: {e}")
