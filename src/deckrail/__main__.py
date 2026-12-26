import os
import sys

if not __package__:  # run by file path, which is how the tmux panes start it
    sys.path[0] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from deckrail.cli import main

if __name__ == "__main__":
    sys.exit(main())
