# deckrail

A Slack-style sidebar for running many [Claude Code](https://claude.com/claude-code) sessions in one terminal window.

![deckrail with several sessions open](docs/screenshot.svg)

Each session is a row. You can see which ones are working, which finished while you were looking elsewhere, and which are waiting for you, then jump to any of them with one key.

| Mark | Meaning |
|---|---|
| `⠹` | working |
| `!` | waiting for you |
| `●` | finished since you last looked |
| `○` | idle |
| `×` | exited with an error |

The sidebar also lists background sessions, and sessions running in other terminal windows.

## Install

You need macOS or Linux, Python 3.9+, tmux 3.4+ and Claude Code.

```sh
uv tool install git+https://github.com/neuropathogens/deckrail
# or
pipx install git+https://github.com/neuropathogens/deckrail
```

Then run `deckrail` in your project folder. New sessions start in the folder you ran it from.

## Keys

From anywhere:

| Key | Action |
|---|---|
| `⌥1`-`⌥9` | switch to a session |
| `⌥n` | new session |
| `⌥s` | move between the sidebar and the session |

In the sidebar:

| Key | Action |
|---|---|
| `↑` `↓` `Enter` | choose and open |
| `n` / `f` | new session here / in another folder |
| `r` | resume an earlier session |
| `s` | open a shell |
| `e` / `x` | rename / close |
| `q` | quit; sessions keep running |

You can also click a row. On macOS, `⌥` has to act as Meta: in Terminal, turn on Settings > Profiles > Keyboard > "Use Option as Meta key". In iTerm2, set the Option key to "Esc+".

## Commands

- `deckrail`: open, or come back to running sessions
- `deckrail reload`: restart the layout without touching sessions
- `deckrail stop`: end every session and quit

Set `DECKRAIL_CLAUDE` if `claude` isn't on your PATH. If the sidebar crashes it restarts itself and logs to `~/.local/state/deckrail/sidebar.log`.

## How it works

deckrail runs two private tmux servers: one owns your sessions, the other draws the layout. It doesn't read or change your tmux config or your own tmux sessions.

Status comes from the files Claude Code keeps in `~/.claude/sessions`. deckrail only reads them, and sends nothing over the network. That format is undocumented, so a Claude Code update could break the status marks. If that happens, please open an issue.

Bringing a session in another window to the front works in macOS Terminal so far. [Adding your terminal](CONTRIBUTING.md#adding-a-terminal) is a good first contribution.

## License

MIT. This is an independent project, not made or endorsed by Anthropic.
