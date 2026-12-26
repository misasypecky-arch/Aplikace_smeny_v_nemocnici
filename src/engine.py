# Autor: [JMÉNO PŘÍJMENÍ] | [TŘÍDA, ŠKOLA] | 2026
"""Paralelní výpočet: pracovní procesy, sběr výsledků, pauza, ukončení, logy."""
import copy
import json
import logging
import multiprocessing as mp
import queue
import signal
import threading
import time
from datetime import datetime
from pathlib import Path

from solver import search, split

RUNS = Path(__file__).resolve().parent.parent / "runs"


def make_logger(path):
    log = logging.getLogger(str(path))
    log.setLevel(logging.INFO)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(processName)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    return log


def worker(wid, cfg, tasks, results, run, stop, nodes, current, done, folder):
    """Tělo pracovního procesu. Každý proces má vlastní log (žádné zamykání)."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C řeší hlavní proces
    log = make_logger(folder / f"worker_{wid}.log")
    count = 0

    def wait():
        while not run.is_set() and not stop.is_set():
            run.wait(0.1)
        return not stop.is_set()

    def tick():
        nonlocal count
        count += 1
        if count % 200:
            return True
        nodes[wid] = count
        return wait()

    def send(solution):
        while wait():
            try:
                results.put(solution, timeout=0.1)
                return True
            except queue.Full:
                pass
        return False

    try:
        while wait():
            item = tasks.get()
            if item is None:
                break
            number, prefix = item
            current[wid] = number
            log.info("start ukol %d %s", number, prefix)
            for solution in search(cfg, list(prefix), tick):
                if not send(solution):
                    break
            if stop.is_set():
                log.info("ukol %d prerusen", number)
            else:
                with done.get_lock():
                    done.value += 1
                log.info("ukol %d hotov", number)
        nodes[wid] = count
        current[wid] = -1
        log.info("konec, prohledano uzlu: %d", count)
    except Exception:
        log.exception("chyba pracovnika")
        raise


class Engine:
    """Řídí jeden běh výpočtu."""

    def __init__(self):
        self.thread = None
        self.state, self.count, self.active = "PŘIPRAVENO", 0, 0.0

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, cfg):
        if self.running:
            raise ValueError("Výpočet už běží (použij restart nebo quit)")
        self.cfg = copy.deepcopy(cfg)
        self.folder = RUNS / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.folder.mkdir(parents=True)
        n = cfg["workers"]
        self.run, self.stop_event = mp.Event(), mp.Event()
        self.run.set()
        tasks, self.results = mp.Queue(), mp.Queue(maxsize=1000)
        tasks.cancel_join_thread()
        self.nodes = mp.Array("q", n, lock=False)
        self.current = mp.Array("i", [-1] * n, lock=False)
        self.done = mp.Value("i", 0)
        prefixes = split(self.cfg, 8 * n)
        self.total = len(prefixes)
        for item in enumerate(prefixes):
            tasks.put(item)
        for _ in range(n):
            tasks.put(None)  # značka konce pro každý proces
        self.procs = [mp.Process(target=worker, name=f"worker-{i}", daemon=True, args=(
            i, self.cfg, tasks, self.results, self.run, self.stop_event,
            self.nodes, self.current, self.done, self.folder)) for i in range(n)]
        self.state, self.count, self.active, self.reason = "BĚŽÍ", 0, 0.0, None
        for p in self.procs:
            p.start()
        self.thread = threading.Thread(target=self._collect, daemon=True)
        self.thread.start()

    def _collect(self):
        """Vlákno hlavního procesu: ukládá řešení a hlídá LIMIT a TIMEOUT."""
        log = make_logger(self.folder / "main.log")
        log.info("start, konfigurace: %s", json.dumps(self.cfg, ensure_ascii=False))
        last = time.monotonic()
        with open(self.folder / "solutions.jsonl", "w", encoding="utf-8", buffering=1) as out:
            while True:
                alive = any(p.is_alive() for p in self.procs)
                try:
                    solution = self.results.get(timeout=0.1)
                except queue.Empty:
                    solution = None
                    if not alive:
                        break
                now = time.monotonic()
                if self.run.is_set():  # pauza se do TIMEOUT nepočítá
                    self.active += now - last
                last = now
                if self.stop_event.is_set():
                    continue  # jen vyprázdnit frontu, ať se procesy neuváznou
                if solution is not None:
                    out.write(json.dumps(solution, ensure_ascii=False) + "\n")
                    self.count += 1
                mode = self.cfg["mode"]
                if mode == "limit" and self.count >= self.cfg["limit"]:
                    self.reason = "dosažen LIMIT"
                    self.stop_event.set()
                elif mode == "timeout" and self.active >= self.cfg["timeout"]:
                    self.reason = "vypršel TIMEOUT"
                    self.stop_event.set()
        for p in self.procs:
            p.join()
        if not self.stop_event.is_set() and any(p.exitcode for p in self.procs):
            self.state = "CHYBA pracovníka, výsledky nejsou úplné (viz logy)"
        else:
            self.state = "UKONČENO: " + (self.reason or "prohledáno vše")
        log.info("%s, reseni: %d, cas: %.2f s", self.state, self.count, self.active)
        for h in log.handlers[:]:
            h.close()
            log.removeHandler(h)

    def pause(self):
        if self.running:
            self.run.clear()
            self.state = "POZASTAVENO"

    def resume(self):
        if self.running:
            self.state = "BĚŽÍ"
            self.run.set()

    def stop(self):
        if not self.running:
            return
        self.reason = "ukončeno uživatelem"
        self.stop_event.set()
        self.run.set()
        self.thread.join(5)
        if self.thread.is_alive():  # pojistka proti zaseknutí
            for p in self.procs:
                p.terminate()
            self.thread.join(2)

    def status(self):
        if self.thread is None:
            return self.state
        busy = [p.is_alive() and self.current[i] >= 0 for i, p in enumerate(self.procs)]
        waiting = self.total - self.done.value - sum(busy)
        lines = [f"Doba hledání: {self.active:.1f} s | nalezeno rozpisů: {self.count}",
                 f"Části hledání: hotovo {self.done.value}, rozpracováno {sum(busy)}, čeká {waiting}"]
        for i, p in enumerate(self.procs):
            if not p.is_alive():
                task = "dokončil práci"
            elif self.current[i] >= 0:
                task = f"pracuje na části {self.current[i]}"
            else:
                task = "čeká na další část"
            lines.append(f"  Pracovník {i + 1}: {task}, prozkoumáno možností: {self.nodes[i]}")
        lines.append(f"Logy a výsledky: {self.folder}")
        return "\n".join(lines)
