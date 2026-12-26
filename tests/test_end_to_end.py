"""Drives the real program in a pseudo-terminal, with a stand-in for Claude Code."""
import fcntl
import os
import pty
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
MAIN = os.path.join(TESTS, "..", "src", "deckrail", "__main__.py")
SOCKET = "deckrail-test"


class Driver:
    def __init__(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="dr"))
        self.project = os.path.join(self.home, "api")
        os.mkdir(self.project)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("TMUX", "CLAUDE", "DECK"))}
        self.env.update(HOME=self.home, TMUX_TMPDIR=self.home, DECKRAIL_SOCKET=SOCKET, TERM="xterm-256color",
                        DECKRAIL_CLAUDE=os.path.join(TESTS, "fake-claude"), SHELL="/bin/sh", LANG="en_US.UTF-8",
                        CLAUDE_CODE_MESSAGING_TOKEN="secret")
        self.open()

    def open(self):
        self.output = b""
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 110, 0, 0))
        self.proc = subprocess.Popen([sys.executable, MAIN], stdin=slave, stdout=slave, stderr=slave,
                                     env=self.env, cwd=self.project, start_new_session=True)
        os.close(slave)
        threading.Thread(target=self.drain, args=(self.master,), daemon=True).start()

    def drain(self, fd):
        try:
            while True:
                self.output = os.read(fd, 65536)
                if b"\x1b[c" in self.output:
                    os.write(fd, b"\x1b[?1;2c")  # answer tmux's "what terminal are you?"
        except OSError:
            pass

    def type(self, text):
        os.write(self.master, text.encode())

    def tmux(self, layer, *args):
        return subprocess.run(["tmux", "-u", "-L", SOCKET + "-" + layer, *args], env=self.env,
                              capture_output=True, text=True).stdout

    def sidebar(self, *flags):
        return self.tmux("ui", "capture-pane", "-p", *flags, "-t", "deck:0.0")

    def cli(self, *args):
        return subprocess.run([sys.executable, MAIN, *args], env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=20)

    def wait(self, check, what):
        end = time.time() + 40  # generous, for busy machines
        while time.time() < end:
            if check():
                return
            time.sleep(0.1)
        log = os.path.join(self.home, ".local/state/deckrail/sidebar.log")
        extra = open(log).read() if os.path.exists(log) else ""
        raise AssertionError("timed out waiting for %s\nexit code: %s\nlast output: %r\n%s\n%s" % (
            what, self.proc.poll(), self.output[-300:], self.sidebar(), extra))

    def close(self):
        self.tmux("ui", "kill-server")
        self.tmux("s", "kill-server")
        self.proc.wait(10)
        shutil.rmtree(self.home, ignore_errors=True)


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.d = Driver()
        self.addCleanup(self.d.close)

    def test_a_working_day(self):
        d = self.d
        d.wait(lambda: "○ api" in d.sidebar(), "the first session")
        self.assertIn("token=[]", d.tmux("s", "capture-pane", "-p", "-t", "main"))

        d.type("\x1bn")
        d.wait(lambda: d.sidebar().count("○ api") == 2, "a second session")

        first = d.tmux("s", "list-windows", "-t", "main", "-F", "#{window_id}").split()[0]
        d.tmux("s", "send-keys", "-t", first, "busy", "Enter")
        d.wait(lambda: any(c in d.sidebar() for c in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"), "the spinner")
        time.sleep(1.5)  # let the sidebar poll while it is busy
        d.tmux("s", "send-keys", "-t", first, "idle", "Enter")
        d.wait(lambda: "●" in d.sidebar(), "the unread dot")
        d.tmux("s", "send-keys", "-t", first, "waiting", "Enter")
        d.wait(lambda: " ! api" in d.sidebar(), "the needs-you mark")

        d.type("\x1bs")
        d.wait(lambda: d.tmux("ui", "display", "-p", "-t", "deck:0.0", "#{pane_active}").strip() == "1", "focus")
        d.type("s")
        d.wait(lambda: "Shells" in d.sidebar(), "a shell")

        d.type("\x1bs")
        d.wait(lambda: d.tmux("ui", "display", "-p", "-t", "deck:0.0", "#{pane_active}").strip() == "1", "focus")
        d.type("q")
        self.assertEqual(d.proc.wait(10), 0)
        self.assertEqual(len(d.tmux("s", "list-windows", "-t", "main").splitlines()), 3)

        self.assertEqual(d.cli("reload").returncode, 0)
        d.open()
        d.wait(lambda: " ! api" in d.sidebar() and "Shells" in d.sidebar(), "everything after a reload")
        kinds = d.tmux("s", "list-windows", "-t", "main", "-F", "#{@kind}").split()
        self.assertEqual(kinds.count("shell"), 1)

        self.assertEqual(d.cli("stop").returncode, 1)  # no answer: nothing is ended
        self.assertEqual(len(d.tmux("s", "list-windows", "-t", "main").splitlines()), 3)
        self.assertEqual(d.cli("stop", "--yes").returncode, 0)
        self.assertEqual(d.tmux("s", "list-windows", "-t", "main"), "")

    def focus_sidebar(self):
        self.d.type("\x1bs")
        self.d.wait(lambda: self.d.tmux("ui", "display", "-p", "-t", "deck:0.0", "#{pane_active}").strip() == "1", "focus")

    def test_making_it_yours(self):
        d = self.d
        d.wait(lambda: "○ api" in d.sidebar(), "the first session")
        self.assertIn("args=[]", d.tmux("s", "capture-pane", "-p", "-t", "main"))

        self.focus_sidebar()
        d.type(",")
        d.wait(lambda: "Settings" in d.sidebar(), "the settings screen")
        d.type("jll")                        # theme: default -> aubergine -> midnight
        d.wait(lambda: "Midnight" in d.sidebar(), "a new theme")
        d.type("jll")                        # permissions: default -> edits -> auto
        d.wait(lambda: "‹ Auto ›" in d.sidebar(), "auto permissions")
        d.type("jl")                         # width: 30 -> 32
        d.wait(lambda: d.tmux("ui", "display", "-p", "-t", "deck:0.0", "#{pane_width}").strip() == "32", "the width")
        d.type(",")
        d.wait(lambda: "+ New session (auto)" in d.sidebar(), "the session list")
        self.assertIn("48;5;17", d.sidebar("-e"))

        d.type("n")
        d.wait(lambda: d.sidebar().count("○ api") == 2, "a second session")
        self.assertIn("args=[--permission-mode auto]", d.tmux("s", "capture-pane", "-p", "-t", "main"))

        def windows():
            return d.tmux("s", "list-windows", "-t", "main", "-F", "#{window_id}#{?window_active,*,}").split()

        first, second = windows()
        self.focus_sidebar()
        d.type("K")
        d.wait(lambda: windows() == [second, first], "the new order")   # and the same one stays open

        d.type("mWork\n")
        d.wait(lambda: "▾ Work" in d.sidebar(), "a custom section")
        d.type("*")
        d.wait(lambda: "▾ Starred" in d.sidebar() and "Work" not in d.sidebar(), "a star")
        d.type("*")
        d.wait(lambda: "▾ Work" in d.sidebar() and "Starred" not in d.sidebar(), "no star")
        d.type("k\n")
        d.wait(lambda: "▸ Work" in d.sidebar(), "a collapsed section")
        d.type("eHome\x7f\x7f\x7f\x7f\x7f\x7f\x7f\x7fPlay\n")
        d.wait(lambda: "▸ Play" in d.sidebar(), "a renamed section")


if __name__ == "__main__":
    unittest.main()
