# Autor: [JMÉNO PŘÍJMENÍ] | [TŘÍDA, ŠKOLA] | 2026
"""Okno aplikace (tkinter). Spuštění: python src/gui.py [konfigurace.json]"""
import copy
import csv
import json
import sys
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from engine import Engine
from model import load, validate
from solver import diagnose

DEFAULT = Path(__file__).resolve().parent.parent / "config" / "config.json"
MAX_LIST = 500  # kolik rozpisů se zobrazí v seznamu (všechny jsou uložené v souboru)

# klíč v konfiguraci: (popisek pro uživatele, minimum, maximum)
FIELDS = {"days": ("Na kolik dní plánovat", 1, 62),
          "workers": ("Rychlost: počet procesů", 1, 32),
          "limit": ("Počet rozpisů", 1, 1000000),
          "timeout": ("Počet sekund", 1, 86400)}
# hodnota režimu, text, vysvětlení, pole k režimu
MODES = [("all", "Najít všechny možné rozpisy",
          "Může trvat velmi dlouho, u delšího období téměř nekonečně.", None),
         ("limit", "Najít zadaný počet rozpisů",
          "Hledání skončí, jakmile se najde tolik rozpisů, kolik zadáte.", "limit"),
         ("timeout", "Hledat zadaný čas",
          "Hledání skončí po uplynutí času. Dosud nalezené rozpisy zůstanou.", "timeout")]

HELP = """K čemu program slouží:
Sestaví rozpisy 12hodinových služeb lékařů (denní a noční) tak, aby se dodržela pravidla ze souboru s lékaři: dovolené, atestace, nejvyšší počet služeb, zákaz dvou služeb po sobě a další.

Jak na to:
1. Nastavte, na kolik dní plánovat.
2. Vyberte, jak dlouho hledat (všechny rozpisy / zadaný počet / zadaný čas).
3. Klikněte na „Spustit hledání“.
4. Nalezené rozpisy se objevují v seznamu. Klikněte na rozpis a uvidíte, kdo kdy slouží.
5. Vybraný rozpis můžete uložit do Excelu (CSV).

Dobré vědět:
• Hledání můžete pozastavit, nechat pokračovat nebo začít znovu.
• Program nehledá „nejlepší“ rozpis, ale takové, které splňují všechna pravidla.
• Lékaře a pravidla upravíte v souboru config/config.json a načtete tlačítkem „Načíst jiný soubor“."""


class App:
    def __init__(self, root, cfg):
        self.root, self.cfg, self.engine, self.shown = root, cfg, Engine(), 0
        root.title("Plánování směn v nemocnici")
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(1, weight=1)
        ttk.Label(root, wraplength=900, text=(
            "Program najde rozpisy denních a nočních služeb lékařů, které dodrží všechna pravidla. "
            "Nastavte hledání vlevo, klikněte na „Spustit hledání“ a vyberte rozpis ze seznamu."
        )).grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=6)

        # --- levý panel: nastavení a tlačítka ---
        left = ttk.LabelFrame(root, text="Nastavení hledání")
        left.grid(row=1, column=0, sticky="ns", padx=6, pady=6)
        self.vars = {k: tk.StringVar() for k in FIELDS}
        self.mode, self.info = tk.StringVar(), tk.StringVar()
        self.entries, self.inputs, self.btn = {}, [], {}
        ttk.Label(left, textvariable=self.info).pack(anchor="w", padx=6, pady=(4, 0))
        self.field(left, "days", "Každý den má denní i noční službu.")
        self.field(left, "workers", "Víc procesů hledá rychleji. Vhodné je tolik, kolik má počítač jader.")
        ttk.Label(left, text="Jak dlouho hledat:").pack(anchor="w", padx=6, pady=(10, 0))
        for value, text, hint, key in MODES:
            radio = ttk.Radiobutton(left, text=text, value=value, variable=self.mode,
                                    command=self.update_widgets)
            radio.pack(anchor="w", padx=6, pady=(4, 0))
            self.inputs.append(radio)
            self.hint(left, hint)
            if key:
                self.field(left, key)

        buttons = [("start", "Spustit hledání", self.start),
                   ("pause", "Pozastavit", self.toggle_pause),
                   ("restart", "Začít znovu", self.restart),
                   ("rules", "Zobrazit lékaře a pravidla", self.show_rules),
                   ("config", "Načíst jiný soubor s lékaři…", self.load_config),
                   ("diag", "Zkontrolovat pravidla", self.diag),
                   ("export", "Uložit vybraný rozpis do Excelu", self.export),
                   ("help", "Jak program funguje?", lambda: messagebox.showinfo("Nápověda", HELP)),
                   ("quit", "Ukončit aplikaci", self.quit)]
        for key, text, fn in buttons:
            self.btn[key] = ttk.Button(left, text=text, command=lambda f=fn: self.safe(f))
            self.btn[key].pack(fill="x", padx=6, pady=(10 if key == "start" else 2, 0))
        self.inputs.append(self.btn["config"])

        # --- pravý panel: zpráva, seznam rozpisů, detail, podrobnosti ---
        right = ttk.Frame(root)
        right.grid(row=1, column=1, sticky="nsew", padx=6, pady=6)
        right.columnconfigure(1, weight=1)
        right.rowconfigure(2, weight=1)
        self.message, self.details = tk.StringVar(), tk.StringVar()
        ttk.Label(right, textvariable=self.message, wraplength=620,
                  font=("TkDefaultFont", 11, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(right, text="Nalezené rozpisy (klikněte):").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Label(right, text="Vybraný rozpis:").grid(row=1, column=1, sticky="w", padx=8, pady=(8, 0))
        self.listbox = tk.Listbox(right, width=16, exportselection=False)
        self.listbox.grid(row=2, column=0, sticky="ns")
        self.listbox.bind("<<ListboxSelect>>", lambda e: self.safe(self.show_plan))
        self.text = tk.Text(right, width=60, height=18, font=("Courier", 10))
        self.text.grid(row=2, column=1, sticky="nsew", padx=8)
        more = ttk.LabelFrame(right, text="Podrobnosti o výpočtu (pro zájemce)")
        more.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Label(more, textvariable=self.details, font=("Courier", 9), justify="left").pack(anchor="w")

        self.fill_form()
        self.set_text("Zde se zobrazí rozpis, který vyberete v seznamu.")
        self.tick()

    # --- pomocné funkce pro stavbu okna ---
    def hint(self, parent, text):
        ttk.Label(parent, text=text, wraplength=270, foreground="gray40").pack(anchor="w", padx=6)

    def field(self, parent, key, hint=None):
        row = ttk.Frame(parent)
        row.pack(fill="x", padx=6, pady=(6, 0))
        ttk.Label(row, text=FIELDS[key][0]).pack(side="left")
        self.entries[key] = ttk.Entry(row, textvariable=self.vars[key], width=8)
        self.entries[key].pack(side="right")
        if hint:
            self.hint(parent, hint)

    def set_text(self, text):
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)

    def safe(self, fn):
        """Spustí akci a chybu ukáže v okně místo pádu."""
        try:
            fn()
        except (ValueError, OSError) as e:
            messagebox.showerror("Něco se nepovedlo", str(e))

    def fill_form(self):
        for key, var in self.vars.items():
            var.set(self.cfg[key])
        self.mode.set(self.cfg["mode"])
        self.info.set(f"Načteno lékařů: {len(self.cfg['doctors'])}")

    def read_form(self):
        new = copy.deepcopy(self.cfg)
        for key, (label, low, high) in FIELDS.items():
            text = self.vars[key].get().strip()
            if not text.isdigit() or not low <= int(text) <= high:
                raise ValueError(f"Pole „{label}“ musí obsahovat celé číslo od {low} do {high}.")
            new[key] = int(text)
        new["mode"] = self.mode.get()
        return validate(new)

    # --- akce tlačítek ---
    def start(self):
        self.cfg = self.read_form()
        self.engine.start(self.cfg)
        self.listbox.delete(0, "end")
        self.set_text("Zde se zobrazí rozpis, který vyberete v seznamu.")
        self.shown = 0

    def restart(self):
        self.engine.stop()
        self.start()

    def toggle_pause(self):
        if self.engine.state == "POZASTAVENO":
            self.engine.resume()
        else:
            self.engine.pause()

    def load_config(self):
        path = filedialog.askopenfilename(filetypes=[("Soubor s lékaři (JSON)", "*.json")])
        if path:
            self.cfg = load(path)
            self.fill_form()

    def show_rules(self):
        c, lines = self.cfg, ["LÉKAŘI"]
        for d in c["doctors"]:
            line = f"{d['name']}: {'atestovaný' if d.get('attested') else 'bez atestace'}, nejvýš {d['max_shifts']} služeb"
            if d.get("vacation"):
                line += f", dovolená ve dnech {d['vacation']}"
            if d.get("unavailable"):
                line += f", nemůže sloužit {', '.join(d['unavailable'])}"
            lines.append(line)
        per = c["doctors_per_shift"]
        lines += ["", "PRAVIDLA",
                  f"V denní službě slouží {per['D']} lékař(i), v noční {per['N']}.",
                  "V každé službě je atestovaný lékař: " + ("ano" if c["require_attested"] else "ne"),
                  f"Nejvíc {c['max_consecutive_days']} dní služby po sobě.",
                  "Nikdo neslouží dvě služby těsně po sobě (24 hodin v kuse).",
                  "Nesmí spolu sloužit: " + (", ".join("+".join(p) for p in c.get("forbidden_together", [])) or "nikdo"),
                  "Nesmí si předávat službu: " + (", ".join("+".join(p) for p in c.get("forbidden_successive", [])) or "nikdo"),
                  "", "Změny provedete v souboru config/config.json."]
        messagebox.showinfo("Lékaři a pravidla", "\n".join(lines))

    def diag(self):
        problems = diagnose(self.read_form())
        messagebox.showinfo("Kontrola pravidel", "Našel jsem tyto problémy:\n" + "\n".join(problems)
                            if problems else "Nenašel jsem žádný zjevný problém.\n"
                            "(Jistotu, že rozpis existuje, dá až samotné hledání.)")

    def selected_plan(self):
        selection = self.listbox.curselection()
        if not selection:
            raise ValueError("Nejdřív v seznamu klikněte na rozpis.")
        with open(self.engine.folder / "solutions.jsonl", encoding="utf-8") as f:
            for i, line in enumerate(f):
                if i == selection[0]:
                    return json.loads(line)

    def show_plan(self):
        plan = self.selected_plan()
        lines = [f"{'Den':<5}{'Denní služba':<28}Noční služba"]
        for d in range(len(plan) // 2):
            lines.append(f"{d + 1:<5}{', '.join(plan[2 * d]):<28}{', '.join(plan[2 * d + 1])}")
        counts = Counter(name for team in plan for name in team)
        lines += ["", "Počet služeb: " + ", ".join(f"{n} {c}" for n, c in sorted(counts.items()))]
        self.set_text("\n".join(lines))

    def export(self):
        plan = self.selected_plan()
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="rozpis.csv",
                                            filetypes=[("Tabulka pro Excel (CSV)", "*.csv")])
        if path:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f, delimiter=";")
                writer.writerow(["Den", "Denní služba", "Noční služba"])
                for d in range(len(plan) // 2):
                    writer.writerow([d + 1, ", ".join(plan[2 * d]), ", ".join(plan[2 * d + 1])])
            messagebox.showinfo("Uloženo", "Rozpis je uložen:\n" + path)

    def quit(self):
        self.engine.stop()  # ukončí i všechny pracovní procesy
        self.root.destroy()

    # --- pravidelná obnova okna ---
    def friendly(self):
        """Stav výpočtu lidskou řečí."""
        e, n = self.engine, self.engine.count
        if e.thread is None:
            return "Připraveno. Nastavte hledání vlevo a klikněte na „Spustit hledání“."
        if e.state == "BĚŽÍ":
            return f"Hledám rozpisy… zatím nalezeno: {n}"
        if e.state == "POZASTAVENO":
            return f"Hledání je pozastavené (nalezeno: {n}). Pokračujte tlačítkem „Pokračovat“."
        if e.state.startswith("CHYBA"):
            return "Při hledání nastala chyba, výsledky nemusí být úplné. Podrobnosti jsou v logu ve složce runs."
        why = {"dosažen LIMIT": "nalezen požadovaný počet rozpisů", "vypršel TIMEOUT": "vypršel čas hledání",
               "ukončeno uživatelem": "hledání bylo zastaveno"}.get(e.reason, "prohledány všechny možnosti")
        text = f"Hotovo – {why}. Nalezeno rozpisů: {n}."
        if n > MAX_LIST:
            text += f" V seznamu je prvních {MAX_LIST}."
        if n == 0 and e.reason is None:
            text += " Žádný rozpis nevyhovuje pravidlům – zkuste „Zkontrolovat pravidla“."
        return text

    def update_widgets(self):
        running = self.engine.running
        for w in self.inputs:
            w.config(state="disabled" if running else "normal")
        for key, entry in self.entries.items():  # pole limitu a času jen u svého režimu
            usable = not running and (key in ("days", "workers") or key == self.mode.get())
            entry.config(state="normal" if usable else "disabled")
        self.btn["start"].config(state="disabled" if running else "normal")
        self.btn["pause"].config(state="normal" if running else "disabled",
                                 text="Pokračovat" if self.engine.state == "POZASTAVENO" else "Pozastavit")
        self.btn["restart"].config(state="normal" if self.engine.thread else "disabled")

    def tick(self):
        e = self.engine
        self.message.set(self.friendly())
        self.details.set(e.status() if e.thread else "Hledání ještě nebylo spuštěno.")
        self.update_widgets()
        while self.shown < min(e.count, MAX_LIST):
            self.shown += 1
            self.listbox.insert("end", f"Rozpis {self.shown}")
        self.root.after(300, self.tick)


def main():
    try:
        cfg = load(sys.argv[1] if len(sys.argv) > 1 else DEFAULT)
    except ValueError as e:
        sys.exit(str(e))
    root = tk.Tk()
    App(root, cfg)
    root.mainloop()


if __name__ == "__main__":
    main()
