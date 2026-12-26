"""The sidebar: a Slack-style list of Claude Code sessions."""
import curses
import os
import shlex
import time
import unicodedata

from deckrail import claude, terminals, tmux
from deckrail.claude import NEEDS_YOU, WORKING

SEP = "|#|"
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
ORDER = ["Sessions", "Shells", "Background", "Other windows"]


def width(s):
    return sum(0 if unicodedata.combining(c) else
               2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def fit(s, n):
    s = "".join(c for c in s if c.isprintable())
    if width(s) <= n:
        return s + " " * (n - width(s))
    while s and width(s) > n - 1:
        s = s[:-1]
    return s + "…" + " " * (n - 1 - width(s))


class Deck:
    def __init__(self, scr):
        self.scr = scr
        self.rows = []          # selectable items, in display order
        self.hit = {}           # screen y -> item
        self.cursor = None      # key of the highlighted item
        self.focused = False
        self.unread = set()
        self.last = {}          # key -> previous status
        self.procs = claude.Processes()
        self.msg, self.msg_until = "", 0
        self.active = None
        self.top = 0

    # ---- data -------------------------------------------------------------
    def refresh(self):
        found = claude.live_sessions(self.procs)
        fmt = SEP.join(["#{window_id}", "#{window_active}", "#{pane_pid}", "#{pane_dead}",
                        "#{@kind}", "#{@job}", "#{@label}"])
        rows, jobs = [], set()
        for line in tmux.sessions("list-windows", "-t", "main", "-F", fmt).stdout.splitlines():
            p = line.split(SEP, 6)
            if len(p) != 7:
                continue
            win, active, pid, dead, kind, job, label = p
            s = found.pop(int(pid), None) if pid.isdigit() else None
            if job:
                jobs.add(job)
                s = next((x for x in found.values() if x.get("sessionId", "").startswith(job)), None)
            default = {"shell": "shell", "resume": "Resume a session"}.get(kind, "New session")
            rows.append(dict(
                key=win, win=win, section="Shells" if kind == "shell" else "Sessions",
                name=label or (s or {}).get("name") or default,
                status="exited" if dead == "1" else (s or {}).get("status", ""), active=active == "1"))
        for s in sorted(found.values(), key=lambda s: s.get("startedAt", 0)):
            job = s.get("sessionId", "")[:8]
            row = dict(key="p%d" % s["pid"], win=None, name=s.get("name") or "Unnamed session",
                       status=s.get("status", ""), active=False)
            if s.get("kind") == "interactive":
                if s.get("entrypoint") == "cli" and s["tty"]:
                    rows.append(dict(row, section="Other windows", tty=s["tty"]))
            elif job not in jobs:
                rows.append(dict(row, section="Background", job=job))
        rows.sort(key=lambda r: ORDER.index(r["section"]))

        self.active = next((r["key"] for r in rows if r["active"]), None)
        for r in rows:
            before = self.last.get(r["key"])
            if before in WORKING and r["status"] not in WORKING and not r["active"]:
                self.unread.add(r["key"])
            if r["active"] or r["status"] in WORKING:
                self.unread.discard(r["key"])
        self.last = {r["key"]: r["status"] for r in rows}
        self.unread &= set(self.last)
        self.rows = rows
        if self.cursor not in self.last:
            self.cursor = self.active or (rows[0]["key"] if rows else None)

    # ---- actions ----------------------------------------------------------
    def say(self, text, secs=4):
        self.msg, self.msg_until = text, time.time() + secs

    def to_main(self):
        tmux.ui("select-pane", "-t", "deck:0.1")

    def cwd(self):
        """Where deckrail was last started from."""
        path = tmux.ui("show", "-v", "-t", "deck", "@cwd").stdout.strip()
        return path if os.path.isdir(path) else os.path.expanduser("~")

    def open_window(self, command, kind="claude", cwd=None, job=""):
        r = tmux.sessions("new-window", "-t", "main:", "-c", cwd or self.cwd(), "-P", "-F", "#{window_id}", command)
        win = r.stdout.strip()
        if r.returncode or not win:
            return self.say("Could not open it")
        tmux.sessions("set", "-w", "-t", win, "@kind", kind)
        if job:
            tmux.sessions("set", "-w", "-t", win, "@job", job)
        self.cursor = win
        self.to_main()

    def new(self, cwd=None):
        self.open_window("exec " + shlex.quote(claude.executable()), cwd=cwd)

    def activate(self, r):
        self.cursor = r["key"]
        self.unread.discard(r["key"])
        if r["win"]:
            tmux.sessions("select-window", "-t", r["win"])
            self.to_main()
        elif r["section"] == "Background":
            self.open_window("exec %s attach %s" % (shlex.quote(claude.executable()), shlex.quote(r["job"])), job=r["job"])
        elif not terminals.focus("/dev/" + r["tty"]):
            self.say("Can't focus that window")

    def ask(self, prompt, text=""):
        """One-line input at the bottom. Returns None when cancelled."""
        self.scr.timeout(-1)
        try:
            while True:
                h, w = self.scr.getmaxyx()
                self.draw()
                self.put(h - 2, 0, fit(" " + prompt, w - 1), curses.A_BOLD)
                shown = text
                while width(shown) > w - 5:
                    shown = shown[1:]
                self.put(h - 1, 0, fit(" › " + shown + "▏", w - 1), curses.A_BOLD)
                self.scr.refresh()
                try:
                    c = self.scr.get_wch()
                except curses.error:
                    continue
                if c in ("\n", "\r", curses.KEY_ENTER):
                    return text.strip()
                if c == "\x1b":
                    return None
                if c in ("\x7f", "\b", curses.KEY_BACKSPACE):
                    text = text[:-1]
                elif isinstance(c, str) and c.isprintable():
                    text += c
        finally:
            self.scr.timeout(250)

    def current(self):
        return next((r for r in self.rows if r["key"] == self.cursor), None)

    def key(self, c):
        i = next((n for n, r in enumerate(self.rows) if r["key"] == self.cursor), 0)
        r = self.current()
        if c in (curses.KEY_DOWN, "j") and self.rows:
            self.cursor = self.rows[min(i + 1, len(self.rows) - 1)]["key"]
        elif c in (curses.KEY_UP, "k") and self.rows:
            self.cursor = self.rows[max(i - 1, 0)]["key"]
        elif c in ("\n", "\r", curses.KEY_ENTER) and r:
            self.activate(r)
        elif isinstance(c, str) and c in "123456789" and int(c) <= len(self.rows):
            self.activate(self.rows[int(c) - 1])
        elif c == "n":
            self.new()
        elif c == "f":
            path = self.ask("Start in which folder?", "~/")
            if path:
                path = os.path.expanduser(path)
                self.new(path) if os.path.isdir(path) else self.say("No such folder")
        elif c == "r":
            self.open_window("exec %s --resume" % shlex.quote(claude.executable()), kind="resume")
        elif c == "s":
            self.open_window("exec %s -l" % shlex.quote(os.environ.get("SHELL") or "/bin/sh"), kind="shell")
        elif c == "e" and r:
            if not r["win"]:
                return self.say("Rename it in its window")
            name = self.ask("New name", r["name"])
            if name is not None:
                tmux.sessions("set", "-w", "-t", r["win"], "@label", name)
        elif c == "x" and r:
            if not r["win"]:
                return self.say("Close it in its window")
            busy = "It's still working. " if r["status"] in WORKING else ""
            if (self.ask(busy + "Close? y/n") or "").lower().startswith("y"):
                tmux.sessions("kill-window", "-t", r["win"])
        elif c == "q":
            tmux.ui("detach-client", "-s", "deck")
        elif c in ("\x1b", "\t", curses.KEY_RIGHT):
            self.to_main()
        elif c == curses.KEY_MOUSE:
            try:
                _, _, y, _, b = curses.getmouse()
            except curses.error:
                return
            if b & (curses.BUTTON1_PRESSED | curses.BUTTON1_CLICKED):
                item = self.hit.get(y)
                if item == "new":
                    self.new()
                elif item:
                    self.activate(item)
            elif b & curses.BUTTON4_PRESSED:
                self.top = max(0, self.top - 2)
            elif b & getattr(curses, "BUTTON5_PRESSED", 0):
                self.top += 2

    # ---- drawing ----------------------------------------------------------
    def put(self, y, x, text, attr=0):
        h, w = self.scr.getmaxyx()
        if 0 <= y < h and x < w:
            try:
                self.scr.addstr(y, x, text, attr)
            except curses.error:
                pass

    def badge(self, r):
        s = r["status"]
        if s in WORKING:
            return SPIN[int(time.time() * 4) % len(SPIN)], self.c(3)
        if s in NEEDS_YOU:
            return "!", self.c(2) | curses.A_BOLD
        if s == "exited":
            return "×", self.c(2)
        if r["key"] in self.unread:
            return "●", self.c(4) | curses.A_BOLD
        if s == "shell":
            return "◌", self.c(3)
        return ("$" if r["section"] == "Shells" else "○"), self.c(1)

    def c(self, n):
        return curses.color_pair(n)

    def draw(self):
        h, w = self.scr.getmaxyx()
        self.scr.erase()
        self.hit = {}
        self.put(0, 0, fit(" deckrail", w - 1), curses.A_BOLD)
        lines, section = [], None
        for n, r in enumerate(self.rows):
            if r["section"] != section:
                section = r["section"]
                lines += [(None, ""), (None, " " + section)]
            lines.append((r, n))
            if section == "Sessions" and (n + 1 == len(self.rows) or self.rows[n + 1]["section"] != section):
                lines.append(("new", " + New session"))
        if not any(r["section"] == "Sessions" for r in self.rows):
            lines.append(("new", " + New session"))
        help_rows = ["⌥1-9 switch  ⌥n new", "⌥s sidebar", "↑↓ ⏎ open   e rename",
                     "n new  f folder  r resume", "s shell  x close  q quit"]
        help_rows = help_rows if h > 20 else []
        room = max(1, h - 2 - len(help_rows) - 1)
        self.top = max(0, min(self.top, len(lines) - room))
        for y, (item, val) in enumerate(lines[self.top:self.top + room], 1):
            if item is None:
                self.put(y, 0, fit(val, w - 1), self.c(1))
                continue
            self.hit[y] = item
            if item == "new":
                self.put(y, 0, fit(val, w - 1), self.c(1))
                continue
            sym, sa = self.badge(item)
            loud = item["active"] or item["key"] in self.unread or item["status"] in NEEDS_YOU
            attr = curses.A_BOLD if loud else self.c(6)
            if item["active"]:
                attr, sa = self.c(5) | curses.A_BOLD, self.c(5) | curses.A_BOLD
            if self.focused and item["key"] == self.cursor:
                attr = sa = curses.A_REVERSE
            num = str(val + 1) if val < 9 else " "
            self.put(y, 0, " " + sym + " ", sa)
            self.put(y, 3, fit(item["name"], w - 7), attr)
            self.put(y, w - 4, " " + num + " ", attr if item["active"] or attr == curses.A_REVERSE else self.c(1))
        base = h - len(help_rows)
        if time.time() < self.msg_until:
            self.put(base - 1, 0, fit(" " + self.msg, w - 1), self.c(3))
        for n, t in enumerate(help_rows):
            self.put(base + n, 0, fit(" " + t, w - 1), self.c(1))
        self.scr.refresh()

    def loop(self):
        curses.curs_set(0)
        curses.use_default_colors()
        many = curses.COLORS >= 256
        for n, fg, bg in [(1, 243 if many else -1, -1), (2, curses.COLOR_RED, -1),
                          (3, curses.COLOR_YELLOW, -1), (4, curses.COLOR_GREEN, -1),
                          (5, 255 if many else -1, 238 if many else -1), (6, 250 if many else -1, -1)]:
            curses.init_pair(n, fg, bg)
        curses.mousemask(curses.ALL_MOUSE_EVENTS)
        curses.mouseinterval(0)
        self.scr.keypad(True)
        self.scr.timeout(250)
        polled = 0
        while True:
            if time.time() - polled > 1:
                self.refresh()
                self.focused = tmux.ui("display", "-p", "-t", "deck:0.0", "#{pane_active}").stdout.strip() == "1"
                if not self.focused:
                    self.cursor = self.active or self.cursor
                polled = time.time()
            self.draw()
            try:
                c = self.scr.get_wch()
            except curses.error:
                continue
            except KeyboardInterrupt:
                continue
            self.key(c)
            polled = 0


def main():
    os.environ.setdefault("ESCDELAY", "25")
    curses.wrapper(lambda scr: Deck(scr).loop())
