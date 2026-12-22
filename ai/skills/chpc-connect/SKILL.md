---
name: chpc-connect
description: Optional guidance for connecting to CHPC from another machine, running remote commands, and copying files over one shared Duo login.
---

# Connecting to CHPC

Apply when the work needs CHPC and the session is running somewhere else. CHPC
does not accept SSH keys, so each new connection needs the user's password and
a Duo approval. The `chpc` command keeps one authenticated connection open, and
later commands reuse it without prompting.

## 1. Check where you are

```bash
hostname -f                    # *.chpc.utah.edu means you are already on CHPC
```

On CHPC, run commands directly and skip the rest of this skill. `chpc` is not
installed there.

## 2. Connect

```bash
hostname                       # name this machine in the message below
chpc status notchpeak2         # exit 0: connected, go to step 3
```

If there is no connection, the user has to log in from a terminal on this same
machine. Send them this in chat first, since they may not see command output:

> On `<hostname>`, run `chpc login notchpeak2` in another terminal or tmux pane.
> I'll continue once you're connected.

Then wait for the login:

```bash
chpc wait notchpeak2           # exit 0: connected; exit 3: gave up after 10 min
```

Run the wait as a background task if your tool reports its exit status when it
ends. Otherwise run it in the foreground with an 11-minute tool timeout. Start
step 3 only after it exits 0. On exit 3, ask the user how to proceed; do not
start another wait on your own.

The user types the password and approves Duo. Never ask for either in chat, and
never put them in a command, file, or variable.

## 3. Run commands and copy files

```bash
chpc run 'hostname; squeue --me'
chpc run 'cd ~/proj && sbatch run.slurm'
chpc run 'bash -s' < local-script.sh
scp notchpeak2:proj/out.csv .
rsync -av src/ notchpeak2:proj/src/
```

- Single-quote the command so `$HOME`, `$USER`, and globs expand on CHPC.
- `chpc run` uses a login shell, so `module`, `mychpc`, and `chpc-allocs` work.
  It returns the remote exit status, or 3 when there is no connection.
- For `ssh`, `scp`, and `rsync`, add `-o BatchMode=yes` (`rsync -e 'ssh -o
  BatchMode=yes'`) so a dropped connection fails instead of prompting.
- Each host name has its own connection. The default is `notchpeak2`, so use
  that name in `scp` and `rsync` too. For another cluster, repeat step 2 with its
  name, then pass it each time: `chpc run -H granite1 '...'`.

## Rules

- `chpc run` lands on a login node. Submit builds and computation through
  SLURM; see [[chpc-job]].
- Leave the connection open when you finish, since other sessions share it.
  Run `chpc logout` only when the user asks.
- Sleep or a network change ends the connection. Go back to step 2.
