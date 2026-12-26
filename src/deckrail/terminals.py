"""Bringing a session that lives in another terminal window to the front.

To support another terminal, write a function that takes a tty path such as
/dev/ttys003 and returns True if it focused that window, then add it to
TERMINALS. It must return False, without launching anything, when its terminal
isn't running.
"""
import sys

from deckrail.tmux import run

APPLE_TERMINAL = '''on run argv
if application "Terminal" is not running then return "no"
tell application "Terminal"
repeat with w in windows
repeat with t in tabs of w
if tty of t is (item 1 of argv) then
set selected of t to true
set index of w to 1
activate
return "ok"
end if
end repeat
end repeat
end tell
return "no"
end run'''


def apple_terminal(tty):
    return sys.platform == "darwin" and run("osascript", "-e", APPLE_TERMINAL, tty).stdout.strip() == "ok"


TERMINALS = [apple_terminal]


def focus(tty):
    return any(f(tty) for f in TERMINALS)
