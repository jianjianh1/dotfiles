# CHPC connections (`chpc`)

Sources: [`scripts/chpc.sh`](../scripts/chpc.sh) and [`ssh/chpc.conf`](../ssh/chpc.conf), installed by [`install.sh`](../install.sh) on every host outside CHPC.

CHPC does not accept SSH keys, so each new connection needs a password and a Duo approval. `chpc login` authenticates once and keeps the connection open. Your shell, `ssh`, `scp`, `rsync`, and AI agents then reuse it.

```bash
chpc                      # log in if needed, then open a shell on notchpeak2
chpc login                # log in only
chpc run 'squeue --me'    # run one command
scp notchpeak2:out.csv .  # reuses the same connection
chpc logout               # close it
```

## Commands

| Command | Behavior |
|---|---|
| `chpc`, `chpc shell [host]` | Log in if needed, then open a shell |
| `chpc login [host]` | Reuse a working connection, or authenticate in this terminal |
| `chpc wait [host]` | Wait until someone logs in from another terminal; exit 3 after 10 minutes (`CHPC_WAIT_TIMEOUT`, in seconds) |
| `chpc status [host]` | Show open connections; exit 1 if there are none |
| `chpc run [-H host] 'command'` | Run through a remote login shell; never prompts; exit 3 if not connected |
| `chpc logout [host \| --all]` | Close one connection, or all of them |

Hosts are `notchpeak`, `granite`, `kingspeak`, and `lonepeak`, plus login nodes such as `granite1`. The default is `notchpeak2`; set `CHPC_HOST` to change it. Each name has its own connection, so `notchpeak` and `notchpeak2` need separate logins. `redwood` is left out because it holds protected data.

## Logging in for an agent

Agents have no terminal to prompt in, so you log in for them. The agent tells you which machine it is on and runs `chpc wait`. Run `chpc login` in any terminal on that machine, such as another SSH session or tmux pane, and the agent continues once you are connected. This works the same on a laptop and a remote host. Without a terminal, `chpc login` exits 3 and prints the command to run. The [`chpc-connect`](../ai/skills/chpc-connect/SKILL.md) skill teaches agents this flow.

## How long it lasts

The connection stays open until `chpc logout`, a network change, sleep, or a reboot. While it is open, any process running as you can use it without Duo, and so can root on that machine. Log out when you finish on a shared machine, such as a CloudLab node.

`chpc` never reads or stores your password; `ssh` prompts for it.

## SSH config

`install.sh` writes `~/.ssh/chpc.conf` and puts `Include ~/.ssh/chpc.conf` on the first line of `~/.ssh/config`. It has to come first because `ssh` keeps the first value it finds, and a `Host *` block would otherwise win. The original is saved once as `~/.ssh/config.pre-chpc.bak`. If `~/.ssh/config` is a symlink, the installer prints the line for you to add.

The user name comes from [`chpc/CLAUDE.md`](../chpc/CLAUDE.md). To use another, run `CHPC_USER=<uNID> ./install.sh`; later runs keep it.
