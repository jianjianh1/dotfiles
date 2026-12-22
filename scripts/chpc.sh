#!/usr/bin/env bash
# chpc: log in to CHPC once (password + Duo), then share that connection.
# Installed as ~/.local/bin/chpc by install.sh. Works on Bash 3.2.
# See docs/chpc-connect.md.
set -uo pipefail

CHPC_CLUSTERS="notchpeak granite kingspeak lonepeak"
CHPC_DOMAIN="chpc.utah.edu"
DEFAULT_HOST="${CHPC_HOST:-notchpeak2}"
SSH_CONF="${CHPC_SSH_CONF:-$HOME/.ssh/chpc.conf}"
WAIT_TIMEOUT="${CHPC_WAIT_TIMEOUT:-600}"
PROBE_TIMEOUT="${CHPC_PROBE_TIMEOUT:-10}"
EXIT_NOT_CONNECTED=3

usage() {
    cat <<'USAGE'
Usage: chpc [command]

  shell [host]              log in if needed, then open a shell (default)
  login [host]              reuse a working connection, or authenticate here
  wait [host]               wait until someone logs in from another terminal
  status [host]             show open connections; exit 1 if there are none
  run [-H host] 'command'   run a command remotely; never prompts
  logout [host | --all]     close a connection

Hosts: notchpeak, granite, kingspeak, lonepeak, or a login node such as
granite1. The default is notchpeak2; set CHPC_HOST to change it.
Exit status 3 means there is no working connection.
USAGE
}

say() { printf 'chpc: %s\n' "$*" >&2; }
die() { say "$*"; exit 2; }

all_hosts() {
    local cluster
    for cluster in $CHPC_CLUSTERS; do
        printf "%s.$CHPC_DOMAIN\n" "$cluster" "${cluster}1" "${cluster}2"
    done
}

# Print the full hostname. Short and full names must share one socket.
canonical_host() {
    local want="${1%."$CHPC_DOMAIN"}.$CHPC_DOMAIN" host
    for host in $(all_hosts); do
        if [ "$host" = "$want" ]; then
            printf '%s\n' "$host"
            return 0
        fi
    done
    say "unknown host '$1' (see chpc --help)"
    return 1
}

# Reading only our own file keeps this command working when ~/.ssh/config
# does not include it. The socket name is the same either way.
chpc_ssh() { ssh -F "$SSH_CONF" "$@"; }

has_master() { chpc_ssh -O check "$1" </dev/null >/dev/null 2>&1; }
close_master() { chpc_ssh -O exit "$1" </dev/null >/dev/null 2>&1; }

# A master can look alive after the network has dropped, so run a command
# through it. Check for the socket first: without one, ssh would open a new
# connection and count as a failed login on the server.
is_connected() {
    local host="$1" pid ticks=0
    has_master "$host" || return 1
    chpc_ssh -o BatchMode=yes -o ControlMaster=no "$host" true </dev/null >/dev/null 2>&1 &
    pid=$!
    while kill -0 "$pid" 2>/dev/null; do
        if [ "$ticks" -ge $((PROBE_TIMEOUT * 5)) ]; then
            kill "$pid" 2>/dev/null
            wait "$pid" 2>/dev/null
            return 1
        fi
        sleep 0.2
        ticks=$((ticks + 1))
    done
    wait "$pid" 2>/dev/null
}

# --- Login ---

report_not_connected() {
    say "not connected to $1"
    say "in a terminal on $(hostname), run: chpc login ${1%%.*}"
}

login() {
    local host="$1"
    if is_connected "$host"; then
        echo "Already connected to $host"
        return 0
    fi
    # The password and Duo prompts need a person at a terminal.
    if [ ! -t 0 ]; then
        report_not_connected "$host"
        return "$EXIT_NOT_CONNECTED"
    fi
    has_master "$host" && close_master "$host"
    echo "Connecting to $host. Enter your CHPC password, then approve Duo."
    if chpc_ssh -fN "$host" && is_connected "$host"; then
        echo "Connected to $host. It stays open until: chpc logout ${host%%.*}"
        return 0
    fi
    say "login to $host failed"
    return "$EXIT_NOT_CONNECTED"
}

# Wait for a login made in another terminal. is_connected checks for the local
# socket first, so this never makes a login attempt of its own.
wait_until_connected() {
    local host="$1" deadline=$((SECONDS + WAIT_TIMEOUT))
    until is_connected "$host"; do
        if [ "$SECONDS" -ge "$deadline" ]; then
            say "gave up after ${WAIT_TIMEOUT}s"
            report_not_connected "$host"
            return "$EXIT_NOT_CONNECTED"
        fi
        sleep 2
    done
    echo "Connected to $host"
}

# --- Commands ---

show_status() {
    local host found=1 hosts
    hosts="${1:-$(all_hosts)}"
    for host in $hosts; do
        if is_connected "$host"; then
            echo "$host: connected"
            found=0
        elif has_master "$host"; then
            echo "$host: not responding (chpc login ${host%%.*} reconnects)"
        elif [ -n "${1:-}" ]; then
            echo "$host: not connected"
        fi
    done
    [ -n "${1:-}" ] || [ "$found" -eq 0 ] || echo "No open CHPC connections"
    return "$found"
}

run_remote() {
    local host="$DEFAULT_HOST" quoted
    if [ "${1:-}" = -H ]; then
        [ $# -ge 2 ] || die "-H needs a host"
        host="$2"
        shift 2
    fi
    [ "${1:-}" = -- ] && shift
    [ $# -gt 0 ] || die "run needs a command"
    host="$(canonical_host "$host")" || exit 2
    if ! is_connected "$host"; then
        report_not_connected "$host"
        return "$EXIT_NOT_CONNECTED"
    fi
    # A login shell provides module and mychpc. The rc files return early in
    # non-interactive shells, so add ~/.local/bin (chpc-allocs) here.
    quoted="$(printf '%s' "$*" | sed "s/'/'\\\\''/g")"
    chpc_ssh -o BatchMode=yes -o ControlMaster=no "$host" \
        "bash -lc 'export PATH=\"\$HOME/.local/bin:\$PATH\"; $quoted'"
}

logout() {
    local host
    if [ "${1:-}" = --all ]; then
        for host in $(all_hosts); do
            has_master "$host" && close_master "$host" && echo "Closed $host"
        done
        return 0
    fi
    host="$(canonical_host "${1:-$DEFAULT_HOST}")" || exit 2
    if ! has_master "$host"; then
        echo "No open connection to $host"
    elif close_master "$host"; then
        echo "Closed $host"
    else
        say "could not close $host"
        return 1
    fi
}

main() {
    local command="${1:-shell}" host
    [ $# -gt 0 ] && shift
    case "$command" in
        -h|--help|help) usage; return 0 ;;
    esac
    [ -r "$SSH_CONF" ] || die "missing $SSH_CONF; run install.sh from the dotfiles repo"

    case "$command" in
        login)
            host="$(canonical_host "${1:-$DEFAULT_HOST}")" || exit 2
            login "$host"
            ;;
        wait)
            host="$(canonical_host "${1:-$DEFAULT_HOST}")" || exit 2
            wait_until_connected "$host"
            ;;
        shell)
            host="$(canonical_host "${1:-$DEFAULT_HOST}")" || exit 2
            [ -t 0 ] || die "shell needs a terminal; use: chpc run 'command'"
            login "$host" || return
            exec ssh -F "$SSH_CONF" "$host"
            ;;
        status)
            host=""
            [ $# -eq 0 ] || host="$(canonical_host "$1")" || exit 2
            show_status "$host"
            ;;
        run) run_remote "$@" ;;
        logout) logout "$@" ;;
        *) usage >&2; return 2 ;;
    esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
