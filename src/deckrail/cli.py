"""The `deckrail` command."""
import argparse
import os
import shlex
import shutil
import subprocess
import sys
import time
import traceback

from deckrail import __version__, claude, tmux
from deckrail.settings import Settings


def pane(name):
    main = os.path.join(tmux.HERE, "__main__.py")
    return "exec %s %s %s" % (shlex.quote(sys.executable), shlex.quote(main), name)


def start():
    if os.environ.get("TMUX"):
        inside = "/%s-" % tmux.SOCKET in os.environ["TMUX"]
        print("Already inside deckrail." if inside else "Run deckrail outside tmux: it starts its own.")
        return 1
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("deckrail needs a terminal.", file=sys.stderr)
        return 1
    if not shutil.which(claude.executable()):
        print("Claude Code not found. Install it, or set DECKRAIL_CLAUDE to its path.", file=sys.stderr)
        return 1
    if tmux.ui("list-clients").stdout.strip():
        print("deckrail is already open in another window.")
        return 1
    for name in claude.IDENTITY_VARS:
        os.environ.pop(name, None)
    cwd = os.getcwd()
    if tmux.ui("has-session", "-t", "deck").returncode:
        size = shutil.get_terminal_size((160, 45))
        for args in (["new-session", "-d", "-s", "deck", "-c", cwd, "-x", str(size.columns),
                      "-y", str(size.lines), pane("_sidebar")],
                     ["set", "-t", "deck", "@cwd", cwd],
                     ["split-window", "-h", "-t", "deck:0.0", "-c", cwd, pane("_main")],
                     ["resize-pane", "-t", "deck:0.0", "-x", str(Settings()["width"])]):
            r = tmux.ui(*args)
            if r.returncode:
                tmux.ui("kill-server")
                print("deckrail could not start: " + r.stderr.strip(), file=sys.stderr)
                return 1
    else:
        tmux.ui("set", "-t", "deck", "@cwd", cwd)  # new sessions start where you ran deckrail
    return subprocess.call(tmux.command("ui") + ["attach", "-t", "deck"])


def main_pane():
    """The right-hand side: a client of the server that owns the sessions."""
    while True:
        if tmux.sessions("has-session", "-t", "main").returncode:
            r = tmux.sessions("new-session", "-d", "-s", "main", "-c", os.getcwd(),
                              claude.command(Settings()))
            if r.returncode:
                print("Could not start a session: " + r.stderr.strip())
                time.sleep(3)
                continue
            tmux.sessions("set", "-s", "copy-command", tmux.copy_command())
        subprocess.call(tmux.command("s") + ["attach", "-t", "main"], env=tmux.clean_env())
        time.sleep(1)


def log_path():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "deckrail", "sidebar.log")


def sidebar_pane():
    """Runs the sidebar, and restarts it if it crashes."""
    from deckrail import sidebar
    try:
        sidebar.main()
    except Exception:
        os.makedirs(os.path.dirname(log_path()), exist_ok=True)
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc())
        print("The sidebar crashed and will restart. Details: " + log_path())
        time.sleep(2)
    os.execv(sys.executable, [sys.executable] + sys.argv)


def reload():
    tmux.ui("kill-server")
    print("Layout stopped, sessions still running. Run deckrail to reopen it.")


def stop(yes):
    count = len(tmux.sessions("list-windows", "-t", "main").stdout.splitlines())
    if count and not yes:
        try:
            answer = input("End %d open session%s? y/n " % (count, "" if count == 1 else "s"))
        except EOFError:
            answer = ""
        if not answer.lower().startswith("y"):
            return 1
    tmux.ui("kill-server")
    tmux.sessions("kill-server")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    internal = {"_sidebar": sidebar_pane, "_main": main_pane}
    if argv and argv[0] in internal:
        return internal[argv[0]]()
    p = argparse.ArgumentParser(prog="deckrail", description="Many Claude Code sessions in one terminal window.")
    p.add_argument("--version", action="version", version="deckrail " + __version__)
    sub = p.add_subparsers(dest="command", metavar="command")
    sub.add_parser("reload", help="restart the layout; sessions keep running")
    s = sub.add_parser("stop", help="end every session and quit")
    s.add_argument("-y", "--yes", action="store_true", help="don't ask")
    args = p.parse_args(argv)
    bad = tmux.problem()
    if bad:
        print(bad, file=sys.stderr)
        return 1
    if args.command == "reload":
        return reload()
    if args.command == "stop":
        return stop(args.yes)
    return start()
