#!/usr/bin/env bash
set -uo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"

# shellcheck source=lib/common.sh
. "$DIR/lib/common.sh"

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

test_remote_bash_lc_quote() (
    local tmp quoted
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME/.dotfiles/.git"

    quoted="$(quote_for_bash_lc '[ -d $HOME/.dotfiles/.git ]')"
    eval "bash -lc $quoted" || fail "remote bash -lc quoting lost \$HOME expansion"
)

test_portable_helpers() (
    local tmp file decoded decode_cmd
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    file="$tmp/file.txt"
    printf 'alpha\nremove-me\nbeta\n' > "$file"
    sha256_file "$file" >/dev/null || fail "sha256_file failed"
    decode_cmd="$(base64_decode_cmd)" || fail "base64_decode_cmd did not find a decoder"
    case "$decode_cmd" in
        "base64 -d") decoded="$(printf 'ok' | base64 | base64 -d)" ;;
        "base64 -D") decoded="$(printf 'ok' | base64 | base64 -D)" ;;
        *) fail "base64_decode_cmd returned unexpected command: $decode_cmd" ;;
    esac
    [ "$decoded" = "ok" ] || fail "base64_decode_cmd failed"

    delete_matching_lines "$file" '^remove-me$'
    grep -q remove-me "$file" && fail "delete_matching_lines left matching line"

    ln -s "$file" "$tmp/link"
    [ "$(portable_realpath "$tmp/link")" = "$(portable_realpath "$file")" ] ||
        fail "portable_realpath did not resolve symlink"

    [ "$(to_lower 'ALL')" = "all" ] || fail "to_lower failed"
)

test_backup_helpers_fail_loudly() (
    local tmp src
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    src="$tmp/src"
    printf 'x\n' > "$src"
    mkdir -p "$tmp/readonly"
    chmod 500 "$tmp/readonly"

    if backup_and_copy "$src" "$tmp/readonly/file" >/dev/null 2>&1; then
        fail "backup_and_copy returned success after a copy failure"
    fi
    if backup_and_link "$src" "$tmp/readonly/link" >/dev/null 2>&1; then
        fail "backup_and_link returned success after a link failure"
    fi
)

test_backup_rotation_idempotent_when_identical() (
    # Byte-identical short-circuit branch: existing .bak == dst -> delete
    # in place, no timestamped sibling created.
    local tmp dst
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    dst="$tmp/dst"
    printf 'identical content\n' > "$dst"
    printf 'identical content\n' > "${dst}.bak"

    _rotate_backup "$dst"

    [ -e "${dst}.bak" ] && fail "_rotate_backup left .bak in place when it matched dst"
    local extras
    extras="$(find "$tmp" -maxdepth 1 -name 'dst.bak.*' 2>/dev/null)"
    [ -z "$extras" ] || fail "_rotate_backup created a timestamped backup unnecessarily: $extras"
)

test_remote_capture_strips_banner() (
    local begin='__DEPLOY_CAPTURE_TEST_BEGIN__' end='__DEPLOY_CAPTURE_TEST_END__'
    _extract() {
        awk -v begin="$begin" -v end="$end" '
            $0 == begin { inside = 1; next }
            $0 == end   { found_end = 1; inside = 0; next }
            inside      { print }
            END         { exit (found_end ? 0 : 2) }
        ' <<<"$1"
    }

    local raw extracted rc=0
    raw="$(printf 'Welcome to FakeOS\nLast login: yesterday\n%s\nabc123def\nextra line\n%s\nfooter banner\n' "$begin" "$end")"
    extracted="$(_extract "$raw")" || rc=$?
    [ "$rc" -eq 0 ] || fail "extractor signaled truncation on complete input"
    [ "$extracted" = "abc123def
extra line" ] || fail "extractor returned wrong content: [$extracted]"

    raw="$(printf '%s\nabc\n' "$begin")"
    rc=0
    _extract "$raw" >/dev/null || rc=$?
    [ "$rc" -ne 0 ] || fail "extractor should signal truncation when end marker missing"
)

test_gh_latest_cache_memoizes() (
    local tmp curl_log
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    mkdir -p "$tmp/bin"
    curl_log="$tmp/curl.log"
    cat > "$tmp/bin/curl" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$curl_log"
case "\$*" in
    *-sfL*api.github.com*) printf '{"tag_name":"v9.9.9"}\n' ;;
    *-sfI*github.com*)     printf 'HTTP/2 302\r\nlocation: https://github.com/x/y/releases/tag/v9.9.9\r\n' ;;
esac
EOF
    chmod +x "$tmp/bin/curl"

    # Scope the cache file to $tmp so it gets cleaned up with the test;
    # without this override gh_latest leaks /tmp/.gh-latest-cache.<pid>.
    PATH="$tmp/bin:$PATH" _GH_LATEST_CACHE_FILE="$tmp/gh-cache" bash -c "
        . '$DIR/install.sh'
        v1=\"\$(gh_latest fake/repo)\"
        v2=\"\$(gh_latest fake/repo)\"
        [ \"\$v1\" = '9.9.9' ] || { echo \"v1=\$v1\" >&2; exit 1; }
        [ \"\$v2\" = '9.9.9' ] || { echo \"v2=\$v2\" >&2; exit 1; }
    " || fail "gh_latest did not return the expected version"

    local invocations
    # BSD wc on macOS right-pads its line count with spaces even when
    # reading from stdin -- strip them so the equality check works on
    # both runners.
    invocations="$(wc -l < "$curl_log" 2>/dev/null | tr -d '[:space:]' || echo 0)"
    [ "$invocations" = 1 ] ||
        fail "gh_latest cache miss: expected 1 curl invocation, got $invocations"
)

test_cached_init_handles_empty_output() (
    local tmp run_log
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    mkdir -p "$tmp/bin"
    run_log="$tmp/run.log"
    cat > "$tmp/bin/silentool" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$run_log"
exit 0
EOF
    chmod +x "$tmp/bin/silentool"
    # Age the fake binary so the cache file is unambiguously newer
    # under second-precision `[ -nt ]` (macOS /bin/bash is bash 3.2,
    # which doesn't compare sub-second mtimes). Without this the
    # freshness check fails and the function rewrites the cache every
    # call, breaking the memoization assertion.
    touch -t 197001020000 "$tmp/bin/silentool"

    # Extract just the function definition to a real file: sourcing via
    # `<(sed ...)` is flaky on macOS's bash 3.2 (the FIFO interacts badly
    # with `source`'s seek attempts), so use a temp file instead.
    sed -n '/^_dotfiles_load_cached_init() {$/,/^}$/p' "$DIR/shell/bashrc_exports" > "$tmp/cached_init.bash"

    HOME="$tmp/home" PATH="$tmp/bin:$PATH" bash -c "
        . '$tmp/cached_init.bash'
        _dotfiles_load_cached_init silentool 'silentool init bash'
        _dotfiles_load_cached_init silentool 'silentool init bash'
        _dotfiles_load_cached_init silentool 'silentool init bash'
    " || fail "cached init helper returned non-zero"

    local invocations
    invocations="$(wc -l < "$run_log" 2>/dev/null | tr -d '[:space:]' || echo 0)"
    [ "$invocations" = 1 ] ||
        fail "cached init re-ran on empty output: expected 1 invocation, got $invocations"
)

test_cached_init_evals_output_when_cache_unwritable() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    mkdir -p "$tmp/bin" "$tmp/home/.cache"
    printf 'blocks mkdir -p\n' > "$tmp/home/.cache/dotfiles"
    cat > "$tmp/bin/initool" <<'EOF'
#!/usr/bin/env bash
[ "$*" = "init bash" ] || exit 2
printf '%s\n' 'export INITOOL_READY=1'
EOF
    chmod +x "$tmp/bin/initool"
    touch -t 197001020000 "$tmp/bin/initool"

    sed -n '/^_dotfiles_load_cached_init() {$/,/^}$/p' "$DIR/shell/bashrc_exports" > "$tmp/cached_init.bash"

    HOME="$tmp/home" PATH="$tmp/bin:$PATH" bash -c "
        . '$tmp/cached_init.bash'
        _dotfiles_load_cached_init initool 'initool init bash'
        [ \"\${INITOOL_READY:-}\" = 1 ]
    " || fail "cached init fallback did not eval generated init output"
)

test_backup_rotation_preserves_edited_bak() (
    local tmp src dst rotated
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    src="$tmp/src"
    dst="$tmp/dst"
    printf 'src v1\n' > "$src"
    printf 'original user file\n' > "$dst"

    # Run 1: dst gets backed up to dst.bak (contents: "original user file"),
    # then dst is overwritten by src.
    backup_and_copy "$src" "$dst" >/dev/null 2>&1 || fail "first backup_and_copy failed"
    grep -q '^original user file$' "${dst}.bak" ||
        fail ".bak should contain pre-existing dst content after first run"

    # User edits the .bak (cribbing a snippet from the previous config).
    printf 'user-edited backup\n' > "${dst}.bak"

    # Run 2: src is bumped, so dst is rewritten. The user-edited .bak must
    # be rotated to .bak.<timestamp>, never silently destroyed.
    printf 'src v2\n' > "$src"
    backup_and_copy "$src" "$dst" >/dev/null 2>&1 || fail "second backup_and_copy failed"

    rotated="$(find "$tmp" -maxdepth 1 -name 'dst.bak.*' | head -1)"
    [ -n "$rotated" ] || fail "edited .bak was not rotated to a timestamped name"
    grep -q '^user-edited backup$' "$rotated" ||
        fail "rotated backup did not preserve user-edited content"

    # And the new .bak should hold the previous (run-1) dst content (src v1).
    grep -q '^src v1$' "${dst}.bak" ||
        fail ".bak after run 2 should contain run-1 dst content"
)

test_manifest_controls_uninstall() (
    local tmp stale_skills
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    stale_skills="$tmp/stale-agent-skills"
    mkdir -p "$stale_skills"
    ln -s "$DIR/ai/skills/agent-delegate" "$stale_skills/keep"
    CODEX_AGENT_SKILLS_DIR="$stale_skills"
    export HOME="$tmp/home"
    mkdir -p "$HOME/.dotfiles-generated" "$HOME/.local/bin" "$HOME/.local/opt/nvim/bin" "$HOME/.codex"
    INSTALL_MANIFEST="$HOME/.dotfiles-generated/install-manifest.txt"

    printf '#!/usr/bin/env bash\nexit 0\n' > "$HOME/.local/bin/gh"
    printf '#!/usr/bin/env bash\nexit 0\n' > "$HOME/.local/bin/rg"
    printf '#!/usr/bin/env bash\nexit 0\n' > "$HOME/.local/bin/detect-theme"
    printf '#!/usr/bin/env bash\nexit 0\n' > "$HOME/.local/opt/nvim/bin/nvim"
    ln -s "$HOME/.local/opt/nvim/bin/nvim" "$HOME/.local/bin/nvim"
    : > "$HOME/.dotfiles-generated/tmux-theme.conf"
    ln -s "$HOME/.dotfiles-generated/tmux-theme.conf" "$HOME/.tmux-theme.conf"
    chmod +x "$HOME/.local/bin/gh" "$HOME/.local/bin/rg" "$HOME/.local/bin/detect-theme" "$HOME/.local/opt/nvim/bin/nvim"
    printf 'config = true\n' > "$HOME/.codex/config.toml"

    # shellcheck source=uninstall.sh
    . "$DIR/uninstall.sh"
    # common.sh was loaded before this test changed HOME. Keep every
    # uninstall root inside the fixture so the real skill links survive.
    CLAUDE_SKILLS_DIR="$HOME/.claude/skills"
    CODEX_AGENT_SKILLS_DIR="$HOME/.agents/skills"
    CODEX_HOME_SKILLS_DIR="$HOME/.codex/skills"

    manifest_add_path "$HOME/.local/bin/gh"
    manifest_add_path "$HOME/.local/bin/detect-theme"
    manifest_add_path "$HOME/.codex/config.toml"

    remove_bin gh
    [ ! -e "$HOME/.local/bin/gh" ] || fail "tracked binary was not removed"

    remove_bin rg
    [ -e "$HOME/.local/bin/rg" ] || fail "untracked binary should not be removed"

    remove_tools
    [ ! -e "$HOME/.local/bin/detect-theme" ] || fail "tracked detect-theme was not removed by remove_tools"

    remove_symlinks >/dev/null
    [ ! -e "$HOME/.tmux-theme.conf" ] || fail "tmux-theme symlink was not removed"
    [ -L "$stale_skills/keep" ] || fail "uninstall fixture removed skills outside its HOME"

    remove_tracked_path "$HOME/.codex/config.toml"
    [ ! -e "$HOME/.codex/config.toml" ] || fail "tracked config copy was not removed"

    manifest_add_path "$HOME/.local/bin/nvim"
    manifest_add_path "$HOME/.local/opt/nvim"
    remove_nvim
    [ ! -e "$HOME/.local/bin/nvim" ] || fail "tracked nvim symlink was not removed"
    [ ! -e "$HOME/.local/opt/nvim" ] || fail "tracked nvim opt dir was not removed"
)

test_scripts_source_without_side_effects() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    command -v setup_main >/dev/null || fail "setup_main missing after source"
    [ ! -e "$HOME/.dotfiles-generated" ] || fail "sourcing install.sh created generated state"
)

test_detect_theme_installs_to_local_bin() (
    local tmp target
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME/.dotfiles-generated"
    INSTALL_MANIFEST="$HOME/.dotfiles-generated/install-manifest.txt"
    BIN_DIR="$tmp/not-used"
    # shellcheck disable=SC2034 # consumed by sourced install.sh helpers
    DRY_RUN=false

    # shellcheck source=install.sh
    . "$DIR/install.sh"

    install_detect_theme >/dev/null || fail "install_detect_theme failed"
    [ -L "$HOME/.local/bin/detect-theme" ] || fail "detect-theme was not linked into ~/.local/bin"
    target="$(portable_realpath "$HOME/.local/bin/detect-theme" 2>/dev/null || true)"
    [ "$target" = "$DIR/scripts/detect-theme.sh" ] || fail "detect-theme symlink points at '$target'"
    manifest_contains_path "$HOME/.local/bin/detect-theme" ||
        fail "detect-theme local-bin path was not recorded in manifest"
    [ ! -e "$BIN_DIR/detect-theme" ] || fail "detect-theme should ignore BIN_DIR"
)

test_codex_mcp_bridge_installs_to_local_bin() (
    local tmp target
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME/.dotfiles-generated"
    INSTALL_MANIFEST="$HOME/.dotfiles-generated/install-manifest.txt"
    DRY_RUN=false

    # shellcheck source=install.sh
    . "$DIR/install.sh"

    install_codex_mcp_bridge >/dev/null || fail "install_codex_mcp_bridge failed"
    [ -x "$HOME/.local/bin/codex-mcp-bridge" ] ||
        fail "Codex MCP bridge was not linked into ~/.local/bin"
    target="$(portable_realpath "$HOME/.local/bin/codex-mcp-bridge" 2>/dev/null || true)"
    [ "$target" = "$DIR/scripts/codex-mcp-bridge.mjs" ] ||
        fail "Codex MCP bridge symlink points at '$target'"
    manifest_contains_path "$HOME/.local/bin/codex-mcp-bridge" ||
        fail "Codex MCP bridge was not recorded in the manifest"
)

test_tmux_clipboard_compat_uses_global_scope() (
    local tmp compat
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    mkdir -p "$GENERATED_DIR"
    tmux_default_terminal() { printf 'screen-256color\n'; }
    tmux_version() { printf '%s\n' "${TMUX_TEST_VERSION:-3.2}"; }

    TMUX_TEST_VERSION=3.2
    render_tmux_compat
    compat="$GENERATED_DIR/tmux.compat.conf"
    grep -qx 'set -g set-clipboard on' "$compat" ||
        fail "tmux compat config did not use global set-clipboard scope"
    if grep -q 'set -s set-clipboard' "$compat"; then
        fail "tmux compat config retained the server-scoped clipboard command"
    fi

    TMUX_TEST_VERSION=2.5
    render_tmux_compat
    if grep -q '^set .*set-clipboard' "$compat"; then
        fail "tmux < 2.6 received an unsupported set-clipboard command"
    fi
    grep -q 'clipboard integration unavailable' "$compat" ||
        fail "tmux < 2.6 fallback comment is missing"
)

test_claude_statusline() (
    local tmp repo fixture wide narrow fallback
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    repo="$tmp/repo"
    mkdir -p "$repo"
    git -C "$repo" init -q
    git -C "$repo" config user.email test@example.com
    git -C "$repo" config user.name Test
    printf 'tracked\n' > "$repo/tracked.txt"
    git -C "$repo" add tracked.txt
    git -C "$repo" commit -qm initial
    printf 'dirty\n' >> "$repo/tracked.txt"

    fixture="$(printf '%s' '{"model":{"display_name":"Opus 4.1"},"effort_level":"high","session_name":"fixture-session","workspace":{"current_dir":"REPO"},"pull_request":{"number":17},"context_window":{"used_percentage":42,"current_usage":{"cache_read_input_tokens":800,"input_tokens":200}},"rate_limits":{"five_hour":{"used_percentage":25},"seven_day":{"used_percentage":40}},"cost":{"total_cost_usd":1.234,"total_duration_ms":125000,"total_lines_added":10,"total_lines_removed":3}}' | sed "s|REPO|$repo|")"

    wide="$(printf '%s' "$fixture" | NO_COLOR=1 TERM=dumb COLUMNS=160 "$DIR/ai/claude_statusline.sh")" ||
        fail "Claude status line failed on a valid fixture"
    [ "$(printf '%s\n' "$wide" | wc -l | tr -d ' ')" -eq 2 ] ||
        fail "Claude status line should render exactly two lines"
    printf '%s\n' "$wide" | grep -q 'Opus 4.1.*effort high.*fixture-session' ||
        fail "Claude status line omitted model, effort, or session"
    printf '%s\n' "$wide" | grep -q 'git:.*\*.*PR #17' ||
        fail "Claude status line omitted dirty git or PR state"
    printf '%s\n' "$wide" | grep -q 'ctx .*42%.*5h 75% left.*7d 60% left' ||
        fail "Claude status line omitted context or rate limits"
    printf '%s\n' "$wide" | grep -q 'cache 80%.*\$1.23.*2m05s.*+10/-3' ||
        fail "Claude status line omitted cache, cost, duration, or diff details"
    if printf '%s' "$wide" | grep -q $'\033'; then
        fail "Claude status line ignored NO_COLOR"
    fi

    narrow="$(printf '%s' "$fixture" | NO_COLOR=1 TERM=dumb COLUMNS=90 "$DIR/ai/claude_statusline.sh")"
    if printf '%s\n' "$narrow" | grep -Eq 'fixture-session|PR #17|cache 80%|\$1.23'; then
        fail "Claude status line did not trim low-priority fields in a narrow terminal"
    fi
    printf '%s\n' "$narrow" | grep -q 'Opus 4.1.*git:' ||
        fail "Claude status line trimmed essential narrow-terminal fields"

    fallback="$(printf 'not-json' | "$DIR/ai/claude_statusline.sh")"
    [ "$fallback" = Claude ] || fail "Claude status line invalid-input fallback changed"
)

test_codex_mcp_bridge_protocol() (
    local tmp fake_codex output log
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    fake_codex="$tmp/codex"
    log="$tmp/codex.log"
    mkdir -p "$tmp/work"

    printf '%s\n' \
        '#!/usr/bin/env bash' \
        'printf "%s\n" "$*" >> "$CODEX_TEST_LOG"' \
        'case " $* " in' \
        '  *" force-error "*) printf "simulated failure\n" >&2; exit 7 ;;' \
        '  *" resume "*)' \
        '    printf '\''{"type":"thread.started","thread_id":"thread-resumed"}\n'\''' \
        '    printf '\''{"type":"item.completed","item":{"type":"agent_message","text":"resumed answer"}}\n'\''' \
        '    ;;' \
        '  *)' \
        '    printf '\''{"type":"thread.started","thread_id":"thread-new"}\n'\''' \
        '    printf '\''{"type":"item.completed","item":{"type":"agent_message","text":"new answer"}}\n'\''' \
        '    ;;' \
        'esac' > "$fake_codex"
    chmod +x "$fake_codex"

    output="$(printf '%s\n' \
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}}' \
        '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
        '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
        "{\"jsonrpc\":\"2.0\",\"id\":3,\"method\":\"tools/call\",\"params\":{\"name\":\"codex\",\"arguments\":{\"prompt\":\"review\",\"cwd\":\"$tmp/work\",\"sandbox\":\"read-only\",\"approval-policy\":\"never\",\"model\":\"gpt-test\"}}}" \
        '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"codex-reply","arguments":{"threadId":"thread-new","prompt":"continue"}}}' \
        '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"codex","arguments":{"prompt":"unsafe","sandbox":"danger-full-access"}}}' \
        '{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"codex","arguments":{"prompt":"force-error"}}}' |
        CODEX_BIN="$fake_codex" CODEX_TEST_LOG="$log" node "$DIR/scripts/codex-mcp-bridge.mjs")" ||
        fail "Codex MCP bridge protocol run failed"

    printf '%s\n' "$output" | jq -s -e '
        (map(select(.id == 1))[0].result.serverInfo.name == "dotfiles-codex-bridge") and
        (map(select(.id == 2))[0].result.tools | map(.name) | sort == ["codex", "codex-reply"]) and
        (map(select(.id == 3))[0].result.structuredContent == {threadId:"thread-new", content:"new answer"}) and
        (map(select(.id == 4))[0].result.structuredContent.content == "resumed answer") and
        (map(select(.id == 5))[0].result.isError == true) and
        (map(select(.id == 6))[0].result.isError == true)
    ' >/dev/null || fail "Codex MCP bridge returned incorrect protocol responses"
    if printf '%s\n' "$output" | jq -e '.result.tools[]?.inputSchema.properties.sandbox.enum[]? | select(. == "danger-full-access")' >/dev/null; then
        fail "Codex MCP bridge exposed danger-full-access delegation"
    fi
    grep -q -- '-a never exec --json --color never --skip-git-repo-check -s read-only' "$log" ||
        fail "Codex MCP bridge did not force headless read-only defaults"
    grep -q -- "-C $tmp/work -m gpt-test review" "$log" ||
        fail "Codex MCP bridge did not forward cwd, model, and prompt"
    grep -q -- '-a never exec resume --json --skip-git-repo-check thread-new continue' "$log" ||
        fail "Codex MCP bridge did not invoke codex exec resume"
)

test_deploy_sources_without_prompting() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME"

    # shellcheck source=deploy.sh
    . "$DIR/deploy.sh"
    command -v deploy_main >/dev/null || fail "deploy_main missing after source"
)

test_remote_dotfiles_preflight_snippet() (
    local tmp snippet
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME"

    # shellcheck source=deploy.sh
    . "$DIR/deploy.sh"
    snippet="$(remote_dotfiles_preflight_snippet)"

    mkdir -p "$HOME/.dotfiles"
    DOTFILES_REMOTE_DIR="$HOME/.dotfiles" bash -c "$snippet" >/dev/null ||
        fail "preflight rejected an empty non-git dotfiles directory"
    [ ! -e "$HOME/.dotfiles" ] ||
        fail "preflight did not remove an empty non-git dotfiles directory"

    mkdir -p "$HOME/.dotfiles"
    printf 'keep\n' > "$HOME/.dotfiles/file"
    if DOTFILES_REMOTE_DIR="$HOME/.dotfiles" bash -c "$snippet" >/dev/null 2>&1; then
        fail "preflight accepted a non-empty non-git dotfiles directory"
    fi
    [ -f "$HOME/.dotfiles/file" ] ||
        fail "preflight removed user content from a non-empty dotfiles directory"
)

test_git_clone_command_uses_gh_only_for_credentials() (
    local tmp good_git cmd fallback_cmd
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME" "$tmp/bin"
    good_git="$tmp/bin/git"
    printf '#!/bin/sh\nexit 0\n' > "$good_git"
    chmod +x "$good_git"

    # shellcheck source=deploy.sh
    . "$DIR/deploy.sh"

    cmd="$(remote_git_clone_cmd 'unset GIT_EXEC_PATH GIT_TEMPLATE_DIR;' "$tmp/bin" "$good_git" "https://github.com/jianjianh1/dotfiles.git" '$HOME/.dotfiles' true)"
    printf '%s\n' "$cmd" | grep -Fq "'$good_git'" ||
        fail "gh-authenticated clone command did not use the selected git: $cmd"
    printf '%s\n' "$cmd" | grep -Fq "credential.https://github.com.helper='!gh auth git-credential'" ||
        fail "gh-authenticated clone command did not use gh credential helper: $cmd"
    printf '%s\n' "$cmd" | grep -Fq "clone https://github.com/jianjianh1/dotfiles.git" ||
        fail "gh-authenticated clone command did not clone the repo URL: $cmd"
    printf '%s\n' "$cmd" | grep -Fq '$HOME/.dotfiles' ||
        fail "gh-authenticated clone command did not target remote dotfiles dir: $cmd"
    if printf '%s\n' "$cmd" | grep -q 'gh repo clone'; then
        fail "gh-authenticated clone command still uses gh repo clone"
    fi

    fallback_cmd="$(remote_git_clone_cmd 'unset GIT_EXEC_PATH GIT_TEMPLATE_DIR;' "$tmp/bin" "$good_git" "https://github.com/jianjianh1/dotfiles.git" '$HOME/.dotfiles' false)"
    printf '%s\n' "$fallback_cmd" | grep -Fq "'$good_git' clone https://github.com/jianjianh1/dotfiles.git" ||
        fail "fallback clone command did not use plain git clone: $fallback_cmd"
    printf '%s\n' "$fallback_cmd" | grep -Fq '$HOME/.dotfiles' ||
        fail "fallback clone command did not target remote dotfiles dir: $fallback_cmd"
)

test_remote_git_probe_snippet() (
    local tmp snippet out good_exec good_git bad_exec bad_git
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME" "$tmp/bin"
    # Keep git-core off PATH so `command -v git-remote-https` only sees what we
    # plant here, making the cases deterministic on any host.
    export PATH="$tmp/bin:/usr/bin:/bin"

    # shellcheck source=deploy.sh
    . "$DIR/deploy.sh"
    snippet="$(remote_git_probe_snippet)"

    # Case 1: a git whose --exec-path holds an executable git-remote-https.
    good_exec="$tmp/good-exec"
    mkdir -p "$good_exec"
    printf '#!/bin/sh\ntrue\n' > "$good_exec/git-remote-https"
    chmod +x "$good_exec/git-remote-https"
    good_git="$tmp/good-git"
    printf '#!/bin/sh\n[ "$1" = "--exec-path" ] && echo "%s"\nexit 0\n' "$good_exec" > "$good_git"
    chmod +x "$good_git"
    out="$(DOTFILES_GIT_CANDIDATES="$good_git" bash -c "$snippet")" ||
        fail "probe rejected a healthy git"
    [ "$out" = "$good_git" ] || fail "probe returned '$out', expected '$good_git'"

    # Case 2: a git whose --exec-path lacks git-remote-https, none on PATH.
    bad_exec="$tmp/bad-exec"
    mkdir -p "$bad_exec"
    bad_git="$tmp/bad-git"
    printf '#!/bin/sh\n[ "$1" = "--exec-path" ] && echo "%s"\nexit 0\n' "$bad_exec" > "$bad_git"
    chmod +x "$bad_git"
    if out="$(DOTFILES_GIT_CANDIDATES="$bad_git" bash -c "$snippet")"; then
        fail "probe accepted a git with no git-remote-https (returned '$out')"
    fi
    [ -z "$out" ] || fail "probe emitted '$out' for an unusable git"

    # Case 3: broken --exec-path but git-remote-https present on PATH.
    printf '#!/bin/sh\ntrue\n' > "$tmp/bin/git-remote-https"
    chmod +x "$tmp/bin/git-remote-https"
    out="$(DOTFILES_GIT_CANDIDATES="$bad_git" bash -c "$snippet")" ||
        fail "probe rejected a git whose helper is on PATH"
    [ "$out" = "$bad_git" ] || fail "probe returned '$out', expected '$bad_git'"
)

test_auth_state_helpers() (
    local tmp state quoted quoted_value
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    export PATH="$tmp/bin:/usr/bin:/bin"
    unset GH_CONFIG_DIR XDG_CONFIG_HOME CLAUDE_CONFIG_DIR CODEX_HOME
    unset ANTHROPIC_API_KEY OPENAI_API_KEY GH_STATUS_EXIT GH_TOKEN_VALUE CLAUDE_STATUS_EXIT
    mkdir -p "$HOME" "$tmp/bin"

    # shellcheck source=deploy.sh
    . "$DIR/deploy.sh"

    quoted="$(shell_quote_env_value "alpha'beta")"
    eval "quoted_value=$quoted"
    [ "$quoted_value" = "alpha'beta" ] ||
        fail "shell_quote_env_value did not preserve apostrophes"

    [ "$(local_gh_config_dir)" = "$HOME/.config/gh" ] ||
        fail "local_gh_config_dir did not default to ~/.config/gh"
    export XDG_CONFIG_HOME="$tmp/xdg"
    [ "$(local_gh_config_dir)" = "$tmp/xdg/gh" ] ||
        fail "local_gh_config_dir did not honor XDG_CONFIG_HOME"
    export GH_CONFIG_DIR="$tmp/gh-config"
    [ "$(local_gh_config_dir)" = "$tmp/gh-config" ] ||
        fail "local_gh_config_dir did not honor GH_CONFIG_DIR"

    state="$(auth_state_gh "$tmp/missing-hosts.yml")"
    [ "$(auth_state_status "$state")" = "missing" ] ||
        fail "auth_state_gh should be missing without gh"

    printf '%s\n' \
        '#!/usr/bin/env bash' \
        'case "$1 $2" in' \
        '  "auth status") exit "${GH_STATUS_EXIT:-0}" ;;' \
        '  "auth token") [ -n "${GH_TOKEN_VALUE:-}" ] && printf "%s\n" "$GH_TOKEN_VALUE"; exit 0 ;;' \
        '  *) exit 1 ;;' \
        'esac' > "$tmp/bin/gh"
    chmod +x "$tmp/bin/gh"

    export GH_STATUS_EXIT=1
    state="$(auth_state_gh "$tmp/missing-hosts.yml")"
    [ "$(auth_state_status "$state")" = "missing" ] ||
        fail "auth_state_gh should be missing when gh is unauthenticated"

    export GH_STATUS_EXIT=0 GH_TOKEN_VALUE=secret-token
    state="$(auth_state_gh "$tmp/missing-hosts.yml")"
    [ "$(auth_state_status "$state")" = "deployable" ] &&
        printf '%s\n' "$state" | grep -q 'gh auth token' ||
        fail "auth_state_gh should prefer gh auth token"

    unset GH_TOKEN_VALUE
    mkdir -p "$(dirname "$(local_gh_hosts_file)")"
    printf 'github.com:\n    oauth_token: secret-token\n' > "$(local_gh_hosts_file)"
    state="$(auth_state_gh "$(local_gh_hosts_file)")"
    [ "$(auth_state_status "$state")" = "deployable" ] &&
        printf '%s\n' "$state" | grep -q 'hosts.yml' ||
        fail "auth_state_gh should fall back to plaintext hosts.yml token"

    rm -f "$(local_gh_hosts_file)"
    state="$(auth_state_gh "$(local_gh_hosts_file)")"
    [ "$(auth_state_status "$state")" = "blocked" ] ||
        fail "auth_state_gh should be blocked for keychain-only auth with unreadable token"

    export CLAUDE_CONFIG_DIR="$tmp/claude"
    state="$(auth_state_claude)"
    [ "$(auth_state_status "$state")" = "missing" ] ||
        fail "auth_state_claude should be missing without file or CLI login"

    printf '%s\n' \
        '#!/usr/bin/env bash' \
        'case "$1 $2" in' \
        '  "auth status") exit "${CLAUDE_STATUS_EXIT:-0}" ;;' \
        '  *) exit 1 ;;' \
        'esac' > "$tmp/bin/claude"
    chmod +x "$tmp/bin/claude"

    export CLAUDE_STATUS_EXIT=0
    state="$(auth_state_claude)"
    [ "$(auth_state_status "$state")" = "blocked" ] ||
        fail "auth_state_claude should be blocked for login without credentials file"

    mkdir -p "$CLAUDE_CONFIG_DIR"
    printf '{}\n' > "$CLAUDE_CONFIG_DIR/.credentials.json"
    state="$(auth_state_claude)"
    [ "$(auth_state_status "$state")" = "deployable" ] ||
        fail "auth_state_claude should be deployable when credentials file exists"

    export CODEX_HOME="$tmp/codex"
    state="$(auth_state_codex)"
    [ "$(auth_state_status "$state")" = "missing" ] ||
        fail "auth_state_codex should be missing without auth.json"
    mkdir -p "$CODEX_HOME"
    printf '{}\n' > "$CODEX_HOME/auth.json"
    state="$(auth_state_codex)"
    [ "$(auth_state_status "$state")" = "deployable" ] ||
        fail "auth_state_codex should be deployable with auth.json"

    state="$(auth_state_api_keys)"
    [ "$(auth_state_status "$state")" = "missing" ] ||
        fail "auth_state_api_keys should be missing without env vars"
    export OPENAI_API_KEY=test-key
    state="$(auth_state_api_keys)"
    [ "$(auth_state_status "$state")" = "deployable" ] &&
        printf '%s\n' "$state" | grep -q 'OPENAI_API_KEY' ||
        fail "auth_state_api_keys should list deployable key names"
)

test_rclone_config_helpers() (
    local tmp config section destination state mode before
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    unset RCLONE_CONFIG XDG_CONFIG_HOME
    mkdir -p "$HOME/.config/rclone"
    config="$HOME/.config/rclone/rclone.conf"

    [ "$(rclone_config_file)" = "$config" ] ||
        fail "rclone_config_file did not select the standard config path"
    state="$(rclone_gdrive_auth_state "$config")"
    [ "${state%%|*}" = missing ] || fail "missing rclone config was not reported missing"

    printf '%s\n' \
        '[other]' \
        'type = s3' \
        'access_key_id = keep-me' \
        '' \
        '[gdrive]' \
        'type = drive' \
        'client_id = personal-client.apps.googleusercontent.com' \
        'client_secret = fake-client-secret' \
        'scope = drive' \
        'token = {"access_token":"fake-access-token"}' > "$config"
    chmod 600 "$config"

    state="$(rclone_gdrive_auth_state "$config")"
    [ "${state%%|*}" = deployable ] || fail "valid gdrive config was not deployable: $state"
    case "$state" in
        *fake-client-secret*|*fake-access-token*) fail "auth state exposed rclone secrets" ;;
    esac

    section="$tmp/gdrive.conf"
    rclone_extract_remote_section "$config" gdrive > "$section"
    rclone_gdrive_profile_valid "$section" || fail "extracted gdrive profile was not valid"
    if grep -q '^\[other\]$' "$section"; then
        fail "gdrive extraction included an unrelated remote"
    fi

    destination="$tmp/remote/rclone.conf"
    mkdir -p "$(dirname "$destination")"
    printf '%s\n' \
        '[remote-only]' \
        'type = sftp' \
        'host = preserve.example' \
        '' \
        '[gdrive]' \
        'type = drive' \
        'scope = drive.file' \
        'token = old-token' > "$destination"
    rclone_merge_gdrive_section "$section" "$destination" || fail "gdrive section merge failed"
    grep -q '^\[remote-only\]$' "$destination" || fail "merge removed a remote-only profile"
    grep -q '^host = preserve.example$' "$destination" || fail "merge changed unrelated settings"
    grep -q '^scope = drive$' "$destination" || fail "merge did not install the full-drive profile"
    if grep -q 'old-token' "$destination"; then fail "merge retained the old gdrive token"; fi
    [ "$(grep -c '^\[gdrive\]$' "$destination")" -eq 1 ] || fail "merge created duplicate gdrive sections"
    mode="$(stat -c '%a' "$destination" 2>/dev/null || stat -f '%Lp' "$destination")"
    [ "$mode" = 600 ] || fail "merged rclone config mode is $mode, expected 600"

    before="$(sha256_file "$destination")"
    printf 'RCLONE_ENCRYPT_V0:\nnot-a-real-encrypted-config\n' > "$destination"
    if rclone_merge_gdrive_section "$section" "$destination" >/dev/null 2>&1; then
        fail "merge accepted an encrypted destination"
    fi
    grep -q '^RCLONE_ENCRYPT_V0:' "$destination" || fail "failed merge changed encrypted destination"

    printf '%s\n' \
        '[gdrive]' \
        'type = drive' \
        'scope = drive.file' \
        'token = restricted-token' > "$config"
    state="$(rclone_gdrive_auth_state "$config")"
    [ "${state%%|*}" = blocked ] || fail "restricted/shared-client config was not blocked"
    [ -n "$before" ] || fail "sha256 helper returned an empty digest"
)

test_rclone_deploy_merges_only_gdrive() (
    local tmp local_home remote_home config destination first_sum
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    local_home="$tmp/local-home"
    remote_home="$tmp/remote-home"
    mkdir -p "$local_home/.config/rclone" "$remote_home/.config/rclone"
    export HOME="$local_home"
    config="$HOME/.config/rclone/rclone.conf"
    printf '%s\n' \
        '[local-only]' \
        'type = dropbox' \
        'token = do-not-copy' \
        '' \
        '[gdrive]' \
        'type = drive' \
        'client_id = personal-client.apps.googleusercontent.com' \
        'client_secret = fake-client-secret' \
        'scope = drive' \
        'token = {"access_token":"fake-access-token"}' > "$config"
    chmod 600 "$config"
    destination="$remote_home/.config/rclone/rclone.conf"
    printf '%s\n' \
        '[remote-only]' \
        'type = sftp' \
        'host = preserve.example' > "$destination"

    # shellcheck source=deploy.sh
    . "$DIR/deploy.sh"
    remote_exec() { HOME="$remote_home" bash -c "$1"; }
    remote_capture() { HOME="$remote_home" bash -c "$1"; }
    copy_local_file_to_remote() {
        local source="$1" remote_path="$2" mode="${3:-600}" resolved
        resolved="$(printf '%s' "$remote_path" | sed "s|^\\\$HOME|$remote_home|")"
        mkdir -p "$(dirname "$resolved")" || return 1
        cp "$source" "$resolved" || return 1
        chmod "$mode" "$resolved"
    }

    # shellcheck disable=SC2034  # read by copy_gdrive_auth_to_remote in deploy.sh
    FORCE_COPY=0
    copy_gdrive_auth_to_remote "$config" >/dev/null || fail "gdrive deploy helper failed"
    grep -q '^\[remote-only\]$' "$destination" || fail "deploy removed a remote-only profile"
    grep -q '^\[gdrive\]$' "$destination" || fail "deploy did not add gdrive"
    if grep -q '^\[local-only\]$' "$destination"; then fail "deploy copied an unrelated local profile"; fi
    first_sum="$(sha256_file "$destination")"
    copy_gdrive_auth_to_remote "$config" >/dev/null || fail "idempotent gdrive deploy failed"
    [ "$first_sum" = "$(sha256_file "$destination")" ] || fail "idempotent deploy rewrote the config"
)

test_rclone_install_uses_managed_local_bin() (
    local tmp curl_log
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME/.dotfiles-generated" "$tmp/bin"
    INSTALL_MANIFEST="$HOME/.dotfiles-generated/install-manifest.txt"
    : > "$INSTALL_MANIFEST"
    curl_log="$tmp/curl.log"

    printf '%s\n' \
        '#!/usr/bin/env bash' \
        'out=""; url=""' \
        'while [ $# -gt 0 ]; do' \
        '  case "$1" in -o) out="$2"; shift 2 ;; http*) url="$1"; shift ;; *) shift ;; esac' \
        'done' \
        'printf "%s\n" "$url" >> "$RCLONE_TEST_CURL_LOG"' \
        'printf "fake zip\n" > "$out"' > "$tmp/bin/curl"
    printf '%s\n' \
        '#!/usr/bin/env bash' \
        'dest=""' \
        'while [ $# -gt 0 ]; do' \
        '  case "$1" in -d) dest="$2"; shift 2 ;; *) shift ;; esac' \
        'done' \
        'mkdir -p "$dest/rclone-test"' \
        'printf "#!/usr/bin/env bash\\nprintf '\''rclone v9.9.9\\n'\''\\n" > "$dest/rclone-test/rclone"' \
        'chmod +x "$dest/rclone-test/rclone"' > "$tmp/bin/unzip"
    chmod +x "$tmp/bin/curl" "$tmp/bin/unzip"

    export PATH="$tmp/bin:/usr/bin:/bin"
    export RCLONE_TEST_CURL_LOG="$curl_log"
    FORCE=false
    NO_UPDATE=false
    DRY_RUN=false
    TEST_RCLONE_ARCH=x86_64

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    # The managed ~/.local/bin install is the non-macOS path.
    is_macos() { return 1; }
    rclone_latest() { printf '9.9.9\n'; }
    machine_arch() { printf '%s\n' "$TEST_RCLONE_ARCH"; }
    report_rclone_gdrive_config() { :; }

    install_rclone >/dev/null || fail "managed rclone install failed"
    [ -x "$HOME/.local/bin/rclone" ] || fail "rclone was not installed into ~/.local/bin"
    manifest_contains_path "$HOME/.local/bin/rclone" || fail "rclone was not recorded in the manifest"
    grep -q 'rclone-v9.9.9-linux-amd64.zip' "$curl_log" || fail "rclone selected the wrong amd64 asset"

    TEST_RCLONE_ARCH=aarch64
    FORCE=true
    install_rclone >/dev/null || fail "forced arm64 rclone install failed"
    tail -1 "$curl_log" | grep -q 'rclone-v9.9.9-linux-arm64.zip' ||
        fail "rclone selected the wrong arm64 asset"
)

test_setup_dry_run_is_non_mutating() (
    local tmp output
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    output="$(HOME="$tmp/home" bash "$DIR/install.sh" --dry-run 2>&1)" ||
        fail "install.sh --dry-run failed: $output"
    printf '%s\n' "$output" | grep -q '\[dry-run\]' ||
        fail "install.sh --dry-run did not report dry-run steps"
    [ ! -e "$tmp/home/.dotfiles-generated" ] ||
        fail "install.sh --dry-run created generated state"
)

test_chpc_config_rendering_uses_repo_files() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    export HOSTNAME="login1.chpc.utah.edu"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    mkdir -p "$GENERATED_DIR"
    render_compat_configs

    [ "$CLAUDE_SETTINGS_MODE" = "repo" ] ||
        fail "CHPC Claude settings should use the repo file directly (got mode '$CLAUDE_SETTINGS_MODE')"
    [ "$CLAUDE_SETTINGS_SRC" = "$DIR/ai/claude_settings.json" ] ||
        fail "CHPC Claude settings src should be the repo file (got '$CLAUDE_SETTINGS_SRC')"
    [ "$CODEX_CONFIG_MODE" = "repo" ] ||
        fail "CHPC Codex config should use the repo file directly (got mode '$CODEX_CONFIG_MODE')"
    [ "$CODEX_CONFIG_SRC" = "$DIR/ai/codex_config.toml" ] ||
        fail "CHPC Codex config src should be the repo file (got '$CODEX_CONFIG_SRC')"

    grep -q '"defaultMode": "bypassPermissions"' "$DIR/ai/claude_settings.json" ||
        fail "Repo Claude settings should use bypassPermissions mode per no-restriction defaults"
    python3 -c '
import json
import sys

with open(sys.argv[1], encoding="utf-8") as settings_file:
    denied_tools = set(json.load(settings_file)["permissions"]["deny"])

required = {
    "mcp__openalex__get_my_account",
    "mcp__openalex__claim_author_profile",
    "mcp__openalex__find_candidate_works",
    "mcp__openalex__submit_curations",
    "mcp__openalex__list_my_curations",
}
sys.exit(0 if required.issubset(denied_tools) else 1)
' "$DIR/ai/claude_settings.json" ||
        fail "Repo Claude settings should retain the OpenAlex deny rules in permissions.deny"
    grep -q '"enabled": false' "$DIR/ai/claude_settings.json" ||
        fail "Repo Claude settings should disable sandboxing per no-restriction defaults"

    grep -q 'approval_policy = "never"' "$DIR/ai/codex_config.toml" ||
        fail "Repo Codex config should auto-approve per no-restriction defaults"
    grep -q 'sandbox_mode = "danger-full-access"' "$DIR/ai/codex_config.toml" ||
        fail "Repo Codex config should use danger-full-access per no-restriction defaults"
)

test_chpc_module_loads_initialize_module_command() (
    local tmp bash_compat init_line claude_line codex_line
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    export HOSTNAME="login1.chpc.utah.edu"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    mkdir -p "$GENERATED_DIR"
    # shellcheck disable=SC2034 # render_bash_compat reads module variables indirectly.
    CLAUDE_MODULE="claude-code"
    # shellcheck disable=SC2034 # render_bash_compat reads module variables indirectly.
    CODEX_MODULE="codex"
    render_bash_compat

    bash_compat="$GENERATED_DIR/bashrc_compat"
    init_line="$(grep -n 'for init in /etc/profile.d/modules.sh' "$bash_compat" | cut -d: -f1)"
    claude_line="$(grep -n '_dotfiles_module_load claude-code' "$bash_compat" | cut -d: -f1)"
    codex_line="$(grep -n '_dotfiles_module_load codex' "$bash_compat" | cut -d: -f1)"

    [ -n "$init_line" ] || fail "module initialization block missing"
    [ -n "$claude_line" ] || fail "Claude module load missing"
    [ -n "$codex_line" ] || fail "Codex module load missing"
    [ "$init_line" -lt "$claude_line" ] ||
        fail "Claude module load should come after module initialization"
    [ "$init_line" -lt "$codex_line" ] ||
        fail "Codex module load should come after module initialization"

    # Module loads must be gated on interactive shells so SLURM job-step
    # shells don't unintentionally swap modules at startup.
    grep -q 'case $- in' "$bash_compat" ||
        fail "module section missing interactive-shell guard"
)

test_module_var_reset_clears_stale_values() (
    local tmp bash_compat
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    mkdir -p "$GENERATED_DIR"

    CLAUDE_MODULE="stale-claude"
    CODEX_MODULE="stale-codex"
    reset_module_vars
    [ -z "${CLAUDE_MODULE:-}" ] || fail "reset_module_vars did not clear CLAUDE_MODULE"
    [ -z "${CODEX_MODULE:-}" ] || fail "reset_module_vars did not clear CODEX_MODULE"

    render_bash_compat
    bash_compat="$GENERATED_DIR/bashrc_compat"
    if grep -Eq '(_dotfiles_module_load|module load) stale-' "$bash_compat"; then
        fail "stale module values leaked into bash compat config"
    fi
)

test_nvim_manifest_records_only_owned_layout() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    mkdir -p "$GENERATED_DIR" "$HOME/.local/bin" "$HOME/.local/opt/nvim/bin"
    : > "$INSTALL_MANIFEST"

    record_nvim_manifest
    if [ -s "$INSTALL_MANIFEST" ]; then
        fail "record_nvim_manifest should not track unowned nvim paths"
    fi

    printf '#!/usr/bin/env bash\nexit 0\n' > "$HOME/.local/opt/nvim/bin/nvim"
    chmod +x "$HOME/.local/opt/nvim/bin/nvim"
    ln -s "$HOME/.local/opt/nvim/bin/nvim" "$HOME/.local/bin/nvim"

    record_nvim_manifest
    manifest_contains_path "$HOME/.local/bin/nvim" ||
        fail "record_nvim_manifest did not track owned nvim symlink"
    manifest_contains_path "$HOME/.local/opt/nvim" ||
        fail "record_nvim_manifest did not track owned nvim opt dir"
)

test_nvim_install_selects_legacy_and_arm_assets() (
    local tmp calls
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    # shellcheck disable=SC2034 # consumed by install_nvim/install helpers
    FORCE=true
    # shellcheck disable=SC2034 # consumed by install_nvim/install helpers
    CHPC_USE_MODULES=false

    is_macos() { return 1; }
    is_chpc() { return 1; }

    calls="$tmp/old-glibc-calls"
    machine_arch() { printf 'x86_64'; }
    glibc_version() { printf '2.17'; }
    install_nvim_tarball() {
        printf 'tarball %s %s\n' "$1" "$2" >> "$calls"
        case "$2" in
            *neovim-releases*) return 0 ;;
            *) return 1 ;;
        esac
    }
    install_nvim_appimage() {
        printf 'appimage %s %s\n' "$1" "$2" >> "$calls"
        return 1
    }

    install_nvim >/dev/null 2>&1 ||
        fail "old-glibc nvim install should use legacy tarball"
    grep -q 'neovim-releases' "$calls" ||
        fail "old-glibc nvim install did not use legacy release repo"
    if grep -q 'appimage' "$calls"; then
        fail "old-glibc nvim install should skip AppImage"
    fi

    calls="$tmp/arm-calls"
    machine_arch() { printf 'aarch64'; }
    glibc_version() { :; }
    install_nvim_tarball() {
        printf 'tarball %s %s\n' "$1" "$2" >> "$calls"
        case "$2" in
            *nvim-linux-arm64.tar.gz) return 0 ;;
            *) return 1 ;;
        esac
    }
    install_nvim_appimage() {
        printf 'appimage %s %s\n' "$1" "$2" >> "$calls"
        return 1
    }

    install_nvim >/dev/null 2>&1 ||
        fail "aarch64 nvim install should use arm64 release asset"
    grep -q 'nvim-linux-arm64.tar.gz' "$calls" ||
        fail "aarch64 nvim install did not use arm64 release asset"
)

test_pre_commit_no_staged_files() (
    git -C "$DIR" diff --cached --quiet || return 0
    "$DIR/.githooks/pre-commit" || fail "pre-commit failed with no staged files"
)

test_pre_commit_blocks_secrets() (
    local tmp clone hook
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    clone="$tmp/clone"
    hook="$DIR/.githooks/pre-commit"
    git init -q "$clone"
    cd "$clone" || fail "cd to $clone failed"

    # 1) text blob containing an OpenAI-shaped key must be blocked
    printf 'OPENAI_API_KEY=sk-proj-%s\n' "$(printf 'a%.0s' {1..40})" > leaky.env
    git add leaky.env
    if "$hook" >/dev/null 2>&1; then
        fail "pre-commit should block file containing sk-proj-... token"
    fi
    git reset -q HEAD -- leaky.env
    rm -f leaky.env

    # 2) OpenAI project keys use the URL-safe alphabet, including _ and -
    printf 'OPENAI_API_KEY=%s%s\n' 'sk-proj-' 'abc_DEF-0123456789abc_DEF-0123456789' > leaky.env
    git add leaky.env
    if "$hook" >/dev/null 2>&1; then
        fail "pre-commit should block OpenAI project token with _ and -"
    fi
    git reset -q HEAD -- leaky.env
    rm -f leaky.env

    # 3) key-shaped filename must be blocked even when content looks innocuous
    printf 'not actually a key\n' > server.pem
    git add server.pem
    if "$hook" >/dev/null 2>&1; then
        fail "pre-commit should block file with .pem extension"
    fi
    git reset -q HEAD -- server.pem
    rm -f server.pem

    # 4) benign content with sk- prefix but only 8 chars must NOT be blocked
    printf 'see anchor sk-foo123\n' > notes.md
    git add notes.md
    if ! "$hook" >/dev/null 2>&1; then
        fail "pre-commit should NOT block short sk- string in markdown"
    fi
)

test_theme_detection() (
    # Stage detect-theme.sh at the path the function calls into
    # ($HOME/.local/bin/detect-theme), pointed at a tmp HOME so we don't
    # touch the developer's real $HOME.
    local tmp_home
    tmp_home="$(mktemp -d)"
    trap 'rm -rf "$tmp_home"' EXIT
    mkdir -p "$tmp_home/.local/bin"
    ln -s "$DIR/scripts/detect-theme.sh" "$tmp_home/.local/bin/detect-theme"
    chmod +x "$DIR/scripts/detect-theme.sh"

    local fn
    fn="$(sed -n '/^_dotfiles_detect_theme() {/,/^}/p' "$DIR/shell/bashrc_exports")"
    [ -n "$fn" ] || fail "could not extract _dotfiles_detect_theme from bashrc_exports"

    local out
    # TMUX=fake skips the OSC 11 probe inside detect-theme so the test doesn't
    # write to the suite-runner's controlling tty.

    # Pre-set override wins over every fallback.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" TMUX=fake DOTFILES_THEME=light \
        bash -c "$fn"'; _dotfiles_detect_theme; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "light" ] || fail "pre-set override not honoured: got '$out'"

    # COLORFGBG dark bg → dark.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" TMUX=fake COLORFGBG='15;0' \
        bash -c "$fn"'; _dotfiles_detect_theme; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "dark" ] || fail "COLORFGBG=15;0 should resolve dark: got '$out'"

    # COLORFGBG light bg → light.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" TMUX=fake COLORFGBG='0;15' \
        bash -c "$fn"'; _dotfiles_detect_theme; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "light" ] || fail "COLORFGBG=0;15 should resolve light: got '$out'"

    # No tty, no COLORFGBG, non-darwin → falls through to dark.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" TMUX=fake OSTYPE=linux-gnu \
        bash -c "$fn"'; _dotfiles_detect_theme; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "dark" ] || fail "fallback should be dark: got '$out'"

    # Helper missing → bashrc function still falls back to dark.
    out="$(env -i HOME="$(mktemp -d)" PATH="$PATH" TMUX=fake \
        bash -c "$fn"'; _dotfiles_detect_theme; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "dark" ] || fail "missing helper should still yield dark: got '$out'"

    # VS Code Remote-SSH storage.json → light themeBackground resolves light.
    # Staged at $tmp_home/.vscode-server/... so detect-theme.sh's loop hits it.
    mkdir -p "$tmp_home/.vscode-server/data/User/globalStorage"
    printf '{"themeBackground":"#ffffff"}\n' \
        > "$tmp_home/.vscode-server/data/User/globalStorage/storage.json"
    out="$(env -i HOME="$tmp_home" PATH="$PATH" TMUX=fake TERM_PROGRAM=vscode \
        bash -c "$fn"'; _dotfiles_detect_theme; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "light" ] || fail "Remote-SSH storage.json white bg should resolve light: got '$out'"

    # VS Code Remote-SSH storage.json → dark themeBackground resolves dark.
    printf '{"themeBackground":"#1e1e1e"}\n' \
        > "$tmp_home/.vscode-server/data/User/globalStorage/storage.json"
    out="$(env -i HOME="$tmp_home" PATH="$PATH" TMUX=fake TERM_PROGRAM=vscode \
        bash -c "$fn"'; _dotfiles_detect_theme; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "dark" ] || fail "Remote-SSH storage.json dark bg should resolve dark: got '$out'"

    # Clean up so subsequent assertions don't inherit the staged file.
    rm -rf "$tmp_home/.vscode-server"
)

test_theme_function() (
    # The `theme` function lives in bashrc_aliases and depends on
    # _dotfiles_detect_theme from bashrc_exports. Extract both, source in
    # order, then exercise light/dark/auto. No tmux integration tested here —
    # the function guards `tmux set-environment` on `$TMUX`, and we run with
    # TMUX unset (env -i) so that branch is a no-op.
    local tmp_home
    tmp_home="$(mktemp -d)"
    trap 'rm -rf "$tmp_home"' EXIT
    mkdir -p "$tmp_home/.local/bin"
    ln -s "$DIR/scripts/detect-theme.sh" "$tmp_home/.local/bin/detect-theme"
    chmod +x "$DIR/scripts/detect-theme.sh"

    local detect_fn theme_fn
    detect_fn="$(sed -n '/^_dotfiles_detect_theme() {/,/^}/p' "$DIR/shell/bashrc_exports")"
    theme_fn="$(sed -n '/^theme() {/,/^}/p' "$DIR/shell/bashrc_aliases")"
    [ -n "$detect_fn" ] || fail "could not extract _dotfiles_detect_theme"
    [ -n "$theme_fn" ] || fail "could not extract theme function"

    local out
    # `theme light` forces DOTFILES_THEME=light regardless of detection.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" \
        bash -c "$detect_fn"$'\n'"$theme_fn"';
            theme light >/dev/null 2>&1; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "light" ] || fail "theme light should set DOTFILES_THEME=light: got '$out'"

    # `theme dark` forces DOTFILES_THEME=dark.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" \
        bash -c "$detect_fn"$'\n'"$theme_fn"';
            theme dark >/dev/null 2>&1; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "dark" ] || fail "theme dark should set DOTFILES_THEME=dark: got '$out'"

    # `theme auto` clears any cached value and re-runs detection. With
    # COLORFGBG=0;15 the fallback chain resolves to light — proves the
    # DOTFILES_THEME unset path actually re-enters detection.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" COLORFGBG='0;15' \
        DOTFILES_THEME=dark \
        bash -c "$detect_fn"$'\n'"$theme_fn"';
            theme auto >/dev/null 2>&1; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "light" ] || fail "theme auto should re-detect (COLORFGBG=0;15 → light): got '$out'"

    # Unknown argument exits non-zero without modifying state.
    out="$(env -i HOME="$tmp_home" PATH="$PATH" DOTFILES_THEME=light \
        bash -c "$detect_fn"$'\n'"$theme_fn"';
            theme bogus 2>/dev/null; printf "%s" "$DOTFILES_THEME"')"
    [ "$out" = "light" ] || fail "theme bogus should not modify DOTFILES_THEME: got '$out'"
)

_theme_auto_setup() {
    # Common scaffolding for the two theme-auto tests: tmp HOME with a
    # detect-theme symlink and a tmux stub that logs every invocation and
    # answers `display -p '#{client_theme}'` / `-V` from env vars.
    local tmp_home="$1"
    mkdir -p "$tmp_home/.local/bin"
    ln -s "$DIR/scripts/detect-theme.sh" "$tmp_home/.local/bin/detect-theme"
    chmod +x "$DIR/scripts/detect-theme.sh"
    cat > "$tmp_home/.local/bin/tmux" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$TMUX_STUB_LOG"
if [ "$1" = "display" ] && [ "$2" = "-p" ] && [ "$3" = '#{client_theme}' ]; then
    printf '%s\n' "${TMUX_STUB_CLIENT_THEME:-}"
elif [ "$1" = "-V" ]; then
    printf 'tmux %s\n' "${TMUX_STUB_VERSION:-3.2a}"
fi
exit 0
STUB
    chmod +x "$tmp_home/.local/bin/tmux"
}

test_theme_function_auto_busts_cache_on_modern_tmux() (
    # On tmux 3.6+ (where #{client_theme} returns light/dark), `theme auto`
    # busts the stale DOTFILES_THEME from tmux's global env so the
    # re-probe doesn't immediately return the value cached by an earlier
    # run.
    local tmp_home
    tmp_home="$(mktemp -d)"
    trap 'rm -rf "$tmp_home"' EXIT
    _theme_auto_setup "$tmp_home"

    local detect_fn theme_fn
    detect_fn="$(sed -n '/^_dotfiles_detect_theme() {/,/^}/p' "$DIR/shell/bashrc_exports")"
    theme_fn="$(sed -n '/^theme() {/,/^}/p' "$DIR/shell/bashrc_aliases")"
    [ -n "$detect_fn" ] || fail "could not extract _dotfiles_detect_theme"
    [ -n "$theme_fn" ] || fail "could not extract theme function"

    local log="$tmp_home/tmux.log"
    : > "$log"
    env -i HOME="$tmp_home" PATH="$tmp_home/.local/bin:$PATH" \
        TMUX=fake TMUX_STUB_LOG="$log" \
        TMUX_STUB_CLIENT_THEME=light TMUX_STUB_VERSION=3.6 \
        DOTFILES_THEME=dark \
        bash -c "$detect_fn"$'\n'"$theme_fn"';
            theme auto >/dev/null 2>&1' >/dev/null 2>&1 || true

    grep -E '^set-environment .*-u .*DOTFILES_THEME' "$log" >/dev/null ||
        fail "theme auto did not bust tmux global env cache on tmux 3.6+. log:
$(cat "$log")"
)

test_theme_function_auto_refuses_on_legacy_tmux() (
    # On tmux < 3.6 there's no in-session probe (#{client_theme} is empty,
    # passthrough unavailable). `theme auto` must refuse rather than bust
    # the cache and overwrite it with the dark default that detect-theme
    # would fall through to.
    local tmp_home
    tmp_home="$(mktemp -d)"
    trap 'rm -rf "$tmp_home"' EXIT
    _theme_auto_setup "$tmp_home"

    local detect_fn theme_fn
    detect_fn="$(sed -n '/^_dotfiles_detect_theme() {/,/^}/p' "$DIR/shell/bashrc_exports")"
    theme_fn="$(sed -n '/^theme() {/,/^}/p' "$DIR/shell/bashrc_aliases")"

    local log="$tmp_home/tmux.log"
    local stderr_file="$tmp_home/stderr.txt"
    : > "$log"
    env -i HOME="$tmp_home" PATH="$tmp_home/.local/bin:$PATH" \
        TMUX=fake TMUX_STUB_LOG="$log" \
        TMUX_STUB_CLIENT_THEME='' TMUX_STUB_VERSION=3.2a \
        DOTFILES_THEME=dark \
        bash -c "$detect_fn"$'\n'"$theme_fn"';
            theme auto >/dev/null 2> "'"$stderr_file"'"' || true

    ! grep -E '^set-environment .*-u .*DOTFILES_THEME' "$log" >/dev/null ||
        fail "theme auto wrongly busted cache on legacy tmux. log:
$(cat "$log")"
    grep -q 'not supported' "$stderr_file" ||
        fail "theme auto did not emit unsupported-tmux warning on legacy tmux. stderr:
$(cat "$stderr_file")"
)

test_chpc_allocs_self_test() (
    python3 "$DIR/scripts/chpc-allocs.py" --self-test >/dev/null ||
        fail "chpc-allocs.py --self-test failed"
)

# The paper-style evaluation harness ships an offline self-test: every module
# must parse, the slop lint must reproduce the fixture counts, and
# profile.json must carry its required keys. No network or model calls; -B
# keeps bytecode out of the repo.
test_paper_style_harness_selftest() (
    local harness_dir="$DIR/ai/evals/paper-style"
    if ! command -v python3 >/dev/null 2>&1 ||
        ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)'; then
        printf 'SKIP: test_paper_style_harness_selftest (python3 >= 3.8 not found)\n'
        return 0
    fi
    python3 -I -B - "$harness_dir" <<'PY' || fail "paper-style harness modules do not parse"
import ast, pathlib, sys
for path in sorted(pathlib.Path(sys.argv[1]).rglob("*.py")):
    ast.parse(path.read_text(encoding="utf-8"), str(path))
PY
    python3 -I -B "$harness_dir/pstyle.py" selftest >/dev/null ||
        fail "paper-style harness selftest failed"
)

test_chpc_allocs_python36_compatible() (
    if ! command -v python3.6 >/dev/null 2>&1; then
        printf 'SKIP: test_chpc_allocs_python36_compatible (python3.6 not found)\n'
        return 0
    fi
    python3.6 "$DIR/scripts/chpc-allocs.py" --self-test >/dev/null ||
        fail "chpc-allocs.py --self-test failed under python3.6"
)

test_video_search_script() (
    if ! command -v uv >/dev/null 2>&1; then
        printf 'SKIP: test_video_search_script (uv not found)\n'
        return 0
    fi
    local output
    output="$(uv run --no-project --quiet --python '>=3.11' python -I -B \
        "$DIR/scripts/test_video_search.py" 2>&1)" ||
        fail "video_search.py offline tests failed: $output"
)

test_yt_dlp_install_lifecycle() (
    local tmp tool_dir bin release
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home"
    export PATH="$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    mkdir -p "$HOME/.local/bin" "$HOME/.dotfiles-generated"
    tool_dir="$HOME/.local/share/uv/tools/yt-dlp"
    bin="$HOME/.local/bin/yt-dlp"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    # shellcheck disable=SC2034 # consumed by update_guard
    FORCE=false NO_UPDATE=false
    gh_latest() { echo "$release"; }
    retry() { "$@"; }
    uv() {
        printf '%s|%s|%s\n' "$UV_TOOL_DIR" "$UV_TOOL_BIN_DIR" "$*" >> "$tmp/calls"
        [ ! -e "$tmp/uv-fails" ] || return 1
        mkdir -p "$tool_dir/bin"
        printf '#!/bin/sh\necho %s\n' "$release" > "$tool_dir/bin/yt-dlp"
        chmod +x "$tool_dir/bin/yt-dlp"
        ln -sf "$tool_dir/bin/yt-dlp" "$bin"
    }

    release=2026.10.21
    install_yt_dlp >/dev/null || fail "first yt-dlp install failed"
    grep -qF "$HOME/.local/share/uv/tools|$HOME/.local/bin|tool install" "$tmp/calls" ||
        fail "yt-dlp was not installed under ~/.local"
    install_yt_dlp >/dev/null || fail "second yt-dlp install failed"
    [ "$(wc -l < "$tmp/calls")" -eq 1 ] || fail "a current yt-dlp was reinstalled"
    release=2026.12.12
    install_yt_dlp >/dev/null || fail "yt-dlp update failed"
    [ "$(yt-dlp --version)" = "$release" ] || fail "yt-dlp was not updated"
    manifest_contains_path "$bin" || fail "yt-dlp command was not recorded"
    manifest_contains_path "$tool_dir" || fail "yt-dlp tool directory was not recorded"

    bash -c '. "$1/uninstall.sh" && remove_tools' _ "$DIR" >/dev/null 2>&1
    [ ! -L "$bin" ] || fail "uninstall left the yt-dlp command"
    [ ! -e "$tool_dir" ] || fail "uninstall left the yt-dlp tool directory"

    # A copy that uv does not own stays out of the manifest.
    : > "$INSTALL_MANIFEST"
    printf '#!/bin/sh\necho %s\n' "$release" > "$bin"
    chmod +x "$bin"
    install_yt_dlp >/dev/null || fail "existing yt-dlp was rejected"
    ! manifest_contains_path "$bin" || fail "a foreign yt-dlp was recorded"

    : > "$tmp/uv-fails"
    release=2027.01.01
    ! install_yt_dlp >/dev/null 2>&1 || fail "a failed yt-dlp install was not reported"
)

# Each ai/skills/<name>/SKILL.md must have YAML frontmatter starting on
# line 1, contain a `name:` field matching the directory, and a non-empty
# `description:`. Catches typos and missing fields that would break skill
# discovery once symlinked into ~/.claude/skills/.
test_skill_files_have_valid_frontmatter() (
    local skills_dir="$DIR/ai/skills" skill_dir name skill_file
    local declared_name declared_description closing_line

    [ -d "$skills_dir" ] || fail "ai/skills/ directory is missing"

    local count=0
    for skill_dir in "$skills_dir"/*/; do
        [ -d "$skill_dir" ] || continue
        name="$(basename "$skill_dir")"
        skill_file="${skill_dir}SKILL.md"
        [ -f "$skill_file" ] || fail "$name: SKILL.md is missing"

        if [ "$(sed -n '1p' "$skill_file")" != "---" ]; then
            fail "$name: SKILL.md must start with YAML frontmatter on line 1"
        fi

        closing_line="$(awk 'NR > 1 && /^---$/ { print NR; exit }' "$skill_file")"
        if [ -z "$closing_line" ]; then
            fail "$name: SKILL.md frontmatter is missing closing ---"
        fi

        declared_name="$(awk '/^---$/{f++; next} f==1 && /^name:/ {sub(/^name:[[:space:]]*/, ""); print; exit}' "$skill_file")"
        declared_description="$(awk '/^---$/{f++; next} f==1 && /^description:/ {sub(/^description:[[:space:]]*/, ""); print; exit}' "$skill_file")"

        if [ "$declared_name" != "$name" ]; then
            fail "$name: frontmatter name='$declared_name' does not match directory '$name'"
        fi
        if [ -z "$declared_description" ]; then
            fail "$name: frontmatter description is empty"
        fi
        count=$((count + 1))
    done

    [ "$count" -gt 0 ] || fail "no skills found under $skills_dir"
)

# install_claude_skills.sh must (a) parse cleanly under bash and (b)
# honor --dry-run by NOT touching ~/.local/share/claude-skills or
# ~/.claude/skills (no clones, no symlinks). Catches accidental drift in
# the DRY_RUN contract enforced by lib/common.sh::run_step.
test_install_claude_skills_dry_run() (
    local tmp script
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    script="$DIR/scripts/install_claude_skills.sh"

    bash -n "$script" || fail "install_claude_skills.sh syntax error"

    local output step
    output="$(HOME="$tmp" bash "$script" --dry-run 2>&1)" || \
        fail "install_claude_skills.sh --dry-run returned non-zero"

    # Every curated repo must be planned, including the single-skill repos
    # that go through link_skill_path rather than link_skill.
    for step in "clone anthropic-skills" \
                "clone research-paper-writing-skills" "link research-paper-writing" \
                "clone skill-deslop" "link deslop" \
                "clone academic-humanizer" "link academic-humanizer" \
                "clone mattpocock-skills" "link grilling" \
                "clone structured-analytic-skills" "link premortem-analysis"; do
        printf '%s\n' "$output" | grep -qF "Would run: $step" ||
            fail "install_claude_skills.sh --dry-run did not plan '$step'"
    done

    if printf '%s\n' "$output" | grep -q 'clone superpowers\|link superpowers:'; then
        fail "upstream installer still installs retired workflows"
    fi

    if [ -d "$tmp/.local/share/claude-skills" ]; then
        fail "install_claude_skills.sh --dry-run created cache directory"
    fi
    if [ -d "$tmp/.claude/skills" ]; then
        fail "install_claude_skills.sh --dry-run created skills directory"
    fi
    return 0
)

# sync_agent_skills.sh --dry-run must create nothing under a throwaway HOME
# while still reporting the links it would make in both directions.
test_sync_agent_skills_dry_run() (
    local tmp script output
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    script="$DIR/scripts/sync_agent_skills.sh"
    bash -n "$script" || fail "sync_agent_skills.sh syntax error"

    mkdir -p "$tmp/.claude/skills/foo" "$tmp/.codex/skills/bar"
    : > "$tmp/.claude/skills/foo/SKILL.md"
    : > "$tmp/.codex/skills/bar/SKILL.md"

    output="$(HOME="$tmp" CODEX_HOME="$tmp/.codex" bash "$script" --dry-run 2>&1)" ||
        fail "sync_agent_skills.sh --dry-run returned non-zero: $output"
    printf '%s\n' "$output" | grep -q 'Would run: agents/skills:foo' ||
        fail "dry-run did not report the Claude -> Codex link"
    printf '%s\n' "$output" | grep -q 'Would run: claude/skills:bar' ||
        fail "dry-run did not report the Codex -> Claude link"
    [ ! -e "$tmp/.agents" ] || fail "dry-run created ~/.agents"
    [ ! -e "$tmp/.claude/skills/bar" ] || fail "dry-run created ~/.claude/skills/bar"
)

# Real run under a throwaway HOME: links both ways, skips what it must, is
# idempotent (no .bak), and prunes only its own broken links.
test_sync_agent_skills_links_both_ways() (
    local tmp script out
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    script="$DIR/scripts/sync_agent_skills.sh"
    export HOME="$tmp/home" CODEX_HOME="$tmp/home/.codex"

    mkdir -p "$HOME/.claude/skills/foo" "$HOME/.claude/skills/synced/s" \
             "$HOME/.claude/skills/taken" "$HOME/.agents/skills/taken" \
             "$HOME/.codex/skills/bar" "$HOME/.codex/skills/.system/sys" \
             "$HOME/.codex/skills/nodoc" "$tmp/elsewhere"
    : > "$HOME/.claude/skills/foo/SKILL.md"
    : > "$HOME/.claude/skills/synced/s/SKILL.md"
    : > "$HOME/.claude/skills/taken/SKILL.md"
    : > "$HOME/.codex/skills/bar/SKILL.md"
    : > "$HOME/.codex/skills/.system/sys/SKILL.md"
    ln -s "$tmp/elsewhere/gone" "$HOME/.agents/skills/alien"   # broken, not ours

    bash "$script" >/dev/null || fail "first sync run failed"

    [ -L "$HOME/.agents/skills/foo" ] || fail "foo not mirrored to ~/.agents/skills"
    [ "$(portable_realpath "$HOME/.agents/skills/foo")" = "$(portable_realpath "$HOME/.claude/skills/foo")" ] ||
        fail ".agents/skills/foo points at the wrong target"
    [ -L "$HOME/.claude/skills/bar" ] || fail "bar not mirrored to ~/.claude/skills"
    [ "$(portable_realpath "$HOME/.claude/skills/bar")" = "$(portable_realpath "$HOME/.codex/skills/bar")" ] ||
        fail ".claude/skills/bar points at the wrong target"
    [ ! -e "$HOME/.agents/skills/bar" ] || fail "Codex-native skill was mirrored back into ~/.agents/skills"
    [ ! -e "$HOME/.agents/skills/synced" ] || fail "synced dir was mirrored"
    [ ! -e "$HOME/.claude/skills/.system" ] || fail ".system was mirrored"
    [ ! -e "$HOME/.claude/skills/nodoc" ] || fail "dir without SKILL.md was mirrored"
    if [ ! -d "$HOME/.agents/skills/taken" ] || [ -L "$HOME/.agents/skills/taken" ]; then
        fail "real directory at destination was clobbered"
    fi
    [ -L "$HOME/.agents/skills/alien" ] || fail "broken link outside managed roots was removed"

    out="$(bash "$script" 2>&1)" || fail "second sync run failed"
    if printf '%s\n' "$out" | grep -q 'Backing up'; then
        fail "second run backed something up"
    fi
    [ -z "$(find "$HOME/.agents" "$HOME/.claude/skills" -name '*.bak*' 2>/dev/null)" ] ||
        fail "second run produced .bak files"

    rm -rf "$HOME/.codex/skills/bar" "$HOME/.claude/skills/foo"
    bash "$script" >/dev/null || fail "prune run failed"
    [ ! -L "$HOME/.claude/skills/bar" ] || fail "broken Codex -> Claude link not pruned"
    [ ! -L "$HOME/.agents/skills/foo" ] || fail "broken Claude -> Codex link not pruned"
)

_retired_skill_fixture() {
    export HOME="$1/home" CODEX_HOME="$1/codex-profile"
    CLAUDE_SKILLS_DIR="$HOME/.claude/skills"
    CODEX_AGENT_SKILLS_DIR="$HOME/.agents/skills"
    CODEX_HOME_SKILLS_DIR="$CODEX_HOME/skills"
    EXTERNAL_SKILLS_CACHE="$HOME/.local/share/claude-skills"
    local root cache="$EXTERNAL_SKILLS_CACHE/superpowers/skills"
    mkdir -p "$cache/brainstorming" "$cache/writing-plans" "$1/foreign"
    : > "$cache/brainstorming/SKILL.md"
    : > "$cache/writing-plans/SKILL.md"
    for root in "$CLAUDE_SKILLS_DIR" "$CODEX_AGENT_SKILLS_DIR" "$CODEX_HOME_SKILLS_DIR"; do
        mkdir -p "$root/test-driven-development"
        : > "$root/test-driven-development/SKILL.md"
        ln -s "$cache/brainstorming" "$root/brainstorming"
        ln -s "$DIR/ai/skills/reply-style" "$root/reply-style"
        ln -s "$1/foreign" "$root/systematic-debugging"
    done
    ln -s "$cache/writing-plans" "$CODEX_AGENT_SKILLS_DIR/writing-plans"
    ln -s "$CODEX_AGENT_SKILLS_DIR/writing-plans" "$CLAUDE_SKILLS_DIR/writing-plans"
    ln -s "$CLAUDE_SKILLS_DIR/writing-plans" "$CODEX_HOME_SKILLS_DIR/writing-plans"
    ln -s ../../.local/share/claude-skills/superpowers/skills/gone "$CLAUDE_SKILLS_DIR/relative-gone"
    ln -s "$cache" "$CODEX_AGENT_SKILLS_DIR/superpowers"
    ln -s "$EXTERNAL_SKILLS_CACHE/superpowers" "$CODEX_HOME_SKILLS_DIR/whole-clone"
    ln -s "$cache/brainstorming" "$CODEX_AGENT_SKILLS_DIR/superpowers:brainstorming"
    ln -s "$DIR/ai/skills/research-brief" "$CLAUDE_SKILLS_DIR/research-brief"
    ln -s "$DIR/ai/skills/agent-delegate" "$CLAUDE_SKILLS_DIR/agent-delegate"
    ln -s cycle-b "$CODEX_AGENT_SKILLS_DIR/cycle-a"
    ln -s cycle-a "$CODEX_AGENT_SKILLS_DIR/cycle-b"
}

_assert_retired_skills_removed() {
    local root name
    for root in "$CLAUDE_SKILLS_DIR" "$CODEX_AGENT_SKILLS_DIR" "$CODEX_HOME_SKILLS_DIR"; do
        for name in brainstorming reply-style writing-plans; do
            [ ! -L "$root/$name" ] || fail "retired link survived: $root/$name"
        done
        [ -d "$root/test-driven-development" ] && [ ! -L "$root/test-driven-development" ] ||
            fail "real user skill changed"
        [ -L "$root/systematic-debugging" ] || fail "foreign skill link removed"
    done
    [ ! -L "$CLAUDE_SKILLS_DIR/relative-gone" ] || fail "relative dangling link survived"
    [ ! -L "$CODEX_AGENT_SKILLS_DIR/superpowers" ] || fail "directory-level link survived"
    [ ! -L "$CODEX_HOME_SKILLS_DIR/whole-clone" ] || fail "clone-root link survived"
    [ ! -L "$CODEX_AGENT_SKILLS_DIR/superpowers:brainstorming" ] || fail "namespaced link survived"
    [ -L "$CODEX_AGENT_SKILLS_DIR/cycle-a" ] && [ -L "$CODEX_AGENT_SKILLS_DIR/cycle-b" ] ||
        fail "unresolved cycle removed"
}

test_skill_path_resolution() (
    local tmp index result
    # Physical path: macOS mktemp lives under /var, a symlink the resolver follows.
    tmp="$(cd "$(mktemp -d)" && pwd -P)"
    trap 'rm -rf "$tmp"' EXIT
    mkdir -p "$tmp/space dir/base"
    ln -s 'space dir/base' "$tmp/shortcut"
    [ "$(resolve_skill_path "$tmp/shortcut/../missing")" = "$tmp/space dir/missing" ] ||
        fail "resolver normalized .. before following its symlink"
    for ((index = 0; index < 40; index++)); do
        ln -s "$tmp/hop$((index + 1))" "$tmp/hop$index"
    done
    [ "$(resolve_skill_path "$tmp/hop0")" = "$tmp/hop40" ] || fail "40-hop chain failed"
    ln -s "$tmp/hop0" "$tmp/too-long"
    result=0
    resolve_skill_path "$tmp/too-long" >/dev/null || result=$?
    [ "$result" -eq 2 ] || fail "excessive chain was not rejected"
    is_retired_skill_path "$EXTERNAL_SKILLS_CACHE/superpowers-other" &&
        fail "retirement matched a sibling directory"
    return 0
)

test_retired_skill_cleanup() (
    local tmp order preview
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    for order in normal reverse; do
        _retired_skill_fixture "$tmp/$order"
        DRY_RUN=true
        preview="$(prune_retired_skill_links 2>&1)" || fail "retirement preview failed"
        printf '%s\n' "$preview" | grep -q 'Would remove retired skill' || fail "missing preview"
        [ -L "$CLAUDE_SKILLS_DIR/brainstorming" ] || fail "preview removed a link"
        DRY_RUN=false
        if [ "$order" = normal ]; then
            prune_retired_skill_links >/dev/null 2>&1 || fail "retirement failed"
        else
            prune_retired_skill_links "$CODEX_HOME_SKILLS_DIR" "$CODEX_AGENT_SKILLS_DIR" "$CLAUDE_SKILLS_DIR" \
                >/dev/null 2>&1 || fail "reverse retirement failed"
        fi
        _assert_retired_skills_removed
        prune_retired_skill_links >/dev/null 2>&1 || fail "repeat retirement failed"
        _assert_retired_skills_removed
        [ -L "$CLAUDE_SKILLS_DIR/research-brief" ] || fail "specialist skill removed"
        [ -L "$CLAUDE_SKILLS_DIR/agent-delegate" ] || fail "cross-review skill removed"
    done
)

test_retired_skill_entrypoints() (
    local tmp mode output
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    for mode in install upstream sync sync-install uninstall; do
        (
            _retired_skill_fixture "$tmp/$mode"
            # shellcheck source=install.sh
            if [ "$mode" != uninstall ]; then
                . "$DIR/install.sh"
            fi
            if [ "$mode" = sync ] || [ "$mode" = sync-install ]; then
                bash "$DIR/scripts/sync_agent_skills.sh" --dry-run > "$tmp/preview" 2>&1 || fail "sync preview failed"
                [ -L "$CLAUDE_SKILLS_DIR/brainstorming" ] || fail "sync preview removed a link"
                ! grep -q 'Would run: agents/skills:brainstorming' "$tmp/preview" || fail "preview mirrored a retired skill"
                bash "$DIR/scripts/sync_agent_skills.sh" > "$tmp/output" 2>&1 || fail "sync failed"
                bash "$DIR/scripts/sync_agent_skills.sh" >> "$tmp/output" 2>&1 || fail "repeat sync failed"
            fi
            if [ "$mode" = install ] || [ "$mode" = sync-install ]; then
                DRY_RUN=true
                link_claude_skills > "$tmp/preview" 2>&1 || fail "bundled preview failed"
                ! grep -q 'Would link skill .*reply-style' "$tmp/preview" || fail "preview installed reply-style"
                DRY_RUN=false
                link_claude_skills > "$tmp/output" 2>&1 || fail "bundled install failed"
                link_claude_skills >> "$tmp/output" 2>&1 || fail "repeat bundled install failed"
            elif [ "$mode" = upstream ]; then
                mkdir -p "$tmp/bin"
                printf '#!/usr/bin/env bash\nexit 0\n' > "$tmp/bin/git"
                chmod +x "$tmp/bin/git"
                output="$(PATH="$tmp/bin:$PATH" bash "$DIR/scripts/install_claude_skills.sh" 2>&1)" ||
                    fail "upstream install failed"
                ! printf '%s\n' "$output" | grep -q 'clone superpowers\|link superpowers:' || fail "upstream restored workflows"
            elif [ "$mode" = uninstall ]; then
                mkdir -p "$CLAUDE_SKILLS_DIR/reply-style.bak"
                printf 'user skill\n' > "$CLAUDE_SKILLS_DIR/reply-style.bak/SKILL.md"
                # shellcheck source=uninstall.sh
                . "$DIR/uninstall.sh"
                remove_symlinks > "$tmp/output" 2>&1 || fail "uninstall failed"
                grep -q 'user skill' "$CLAUDE_SKILLS_DIR/reply-style/SKILL.md" ||
                    fail "uninstall lost the original skill backup"
            fi
            _assert_retired_skills_removed
            if [ "$mode" != uninstall ]; then
                [ -L "$CLAUDE_SKILLS_DIR/research-brief" ] || fail "specialist skill missing"
                [ -L "$CLAUDE_SKILLS_DIR/agent-delegate" ] || fail "cross-review skill missing"
            fi
        )
    done
)

test_retired_skill_backup_restore() (
    local tmp root preview
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    _retired_skill_fixture "$tmp"
    for root in "$CLAUDE_SKILLS_DIR" "$CODEX_AGENT_SKILLS_DIR" "$CODEX_HOME_SKILLS_DIR"; do
        mkdir -p "$root/reply-style.bak"
        printf 'original user skill\n' > "$root/reply-style.bak/SKILL.md"
    done
    DRY_RUN=true
    preview="$(prune_retired_skill_links 2>&1)" || fail "backup preview failed"
    printf '%s\n' "$preview" | grep -q 'Would restore .*reply-style.bak' || fail "backup restoration not previewed"
    [ -L "$CLAUDE_SKILLS_DIR/reply-style" ] && [ -d "$CLAUDE_SKILLS_DIR/reply-style.bak" ] ||
        fail "preview changed a backup"
    DRY_RUN=false
    prune_retired_skill_links >/dev/null 2>&1 || fail "backup restore failed"
    _assert_retired_skills_removed
    # shellcheck source=install.sh
    . "$DIR/install.sh"
    link_claude_skills >/dev/null 2>&1 || fail "install after restoration failed"
    for root in "$CLAUDE_SKILLS_DIR" "$CODEX_AGENT_SKILLS_DIR" "$CODEX_HOME_SKILLS_DIR"; do
        grep -q 'original user skill' "$root/reply-style/SKILL.md" || fail "restored skill changed"
        [ ! -e "$root/reply-style.bak" ] || fail "backup was not restored"
    done
    _retired_skill_fixture "$tmp/retired-backup"
    ln -s "$CODEX_AGENT_SKILLS_DIR/reply-style" "$CLAUDE_SKILLS_DIR/reply-style.bak"
    ln -s "$DIR/ai/skills/reply-style" "$CODEX_AGENT_SKILLS_DIR/reply-style.bak"
    ln -s "$DIR/ai/skills/reply-style" "$CODEX_HOME_SKILLS_DIR/reply-style.bak"
    prune_retired_skill_links >/dev/null 2>&1 || fail "retired backup cleanup failed"
    _assert_retired_skills_removed
    for root in "$CLAUDE_SKILLS_DIR" "$CODEX_AGENT_SKILLS_DIR" "$CODEX_HOME_SKILLS_DIR"; do
        [ ! -L "$root/reply-style.bak" ] || fail "retired backup link survived one run"
    done
)

test_optional_skill_guidance() (
    local guidance="$DIR/ai/writing-guidance.md" skill description reference em_dash
    local technical="$DIR/ai/skills/technical-writing/SKILL.md"
    em_dash="$(printf '\342\200\224')"
    grep -q '^# Optional skills' "$guidance" || fail "optional policy missing"
    grep -q '^# Peer review of plans and changes' "$guidance" || fail "cross-review missing"
    grep -q '^# Unslop human-facing writing' "$guidance" || fail "unslop rule missing"
    grep -Fq 'run the `deslop` skill as a final pass' "$guidance" || fail "deslop pass not required"
    grep -Fq 'use the `paper-style` skill while drafting' "$guidance" ||
        fail "paper-style pass not routed"
    grep -Fq 'then run `academic-humanizer`, then `deslop`' "$guidance" ||
        fail "academic-humanizer pass not routed"
    ! grep -Fq "$em_dash" "$guidance" || fail "shared guidance uses an em dash"
    ! grep -Fq 'Em-dash** with no surrounding spaces' "$technical" ||
        fail "technical-writing still allows em dashes"
    ! grep -Fq 'one or two per page' "$technical" || fail "technical-writing still allows em dashes"
    grep -Fq '**No em dashes** in prose' "$technical" || fail "technical-writing lacks the em-dash ban"
    for skill in "$DIR/ai/skills"/*; do
        is_retired_skill_path "$skill" && continue
        description="$(sed -n '3p' "$skill/SKILL.md")"
        [ -n "${description#description: }" ] || fail "empty description"
        ! printf '%s\n' "$description" | grep -Eiq 'MUST|REQUIRED|Enforces|whenever|every reply' ||
            fail "mandatory skill description: $skill"
        while IFS= read -r reference; do
            reference="${reference#'[['}"
            reference="${reference%']]'}"
            if is_retired_skill_name "$reference"; then
                fail "active skill refers to retired workflow: $skill"
            fi
        done < <(grep -oE '\[\[[^]]+\]\]' "$skill/SKILL.md")
    done
)

test_retired_skill_cleanup_continues() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    _retired_skill_fixture "$tmp"
    # shellcheck source=install.sh
    . "$DIR/install.sh"
    rm() {
        [ "${2:-}" != "$CLAUDE_SKILLS_DIR/brainstorming" ] || return 1
        command rm "$@"
    }
    run_step "claude skills" link_claude_skills > "$tmp/output" 2>&1 || fail "cleanup failure aborted bundled linking"
    unset -f rm
    [ "${#FAILURES[@]}" -eq 1 ] || fail "cleanup failure was not recorded"
    [ -L "$CLAUDE_SKILLS_DIR/brainstorming" ] || fail "failed removal was not simulated"
    [ ! -L "$CODEX_AGENT_SKILLS_DIR/brainstorming" ] || fail "failure aborted other removals"
    [ -L "$CLAUDE_SKILLS_DIR/technical-writing" ] || fail "failure aborted optional linking"
    prune_retired_skill_links >/dev/null 2>&1 || fail "cleanup did not recover"
    _assert_retired_skills_removed
)

test_skill_sync_symlinked_home() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    mkdir -p "$tmp/physical"
    ln -s "$tmp/physical" "$tmp/logical"
    export HOME="$tmp/logical" CODEX_HOME="$tmp/logical/.codex"
    mkdir -p "$HOME/.agents/skills" "$HOME/.claude/skills/foo" "$CODEX_HOME/skills/bar"
    : > "$HOME/.claude/skills/foo/SKILL.md"
    : > "$CODEX_HOME/skills/bar/SKILL.md"
    ln -s "$HOME/.local/share/claude-skills/anthropic-skills/gone" "$HOME/.agents/skills/orphan"
    ln -s "$HOME/.local/share/claude-skills-other/gone" "$HOME/.agents/skills/foreign"
    bash "$DIR/scripts/sync_agent_skills.sh" > "$tmp/output" 2>&1 || fail "symlinked-home sync failed"
    [ ! -L "$HOME/.agents/skills/orphan" ] || fail "canonical dangling cache link survived"
    [ -L "$HOME/.agents/skills/foreign" ] || fail "cache sibling was treated as owned"
    [ -L "$HOME/.agents/skills/foo" ] || fail "symlinked-home Claude skill missing"
    [ -L "$HOME/.claude/skills/bar" ] || fail "symlinked-home Codex skill missing"
)

# uninstall.sh must remove sync links while leaving real skill directories alone.
test_uninstall_removes_agent_skill_links() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home" CODEX_HOME="$tmp/home/.codex"
    mkdir -p "$HOME/.claude/skills/foo" "$HOME/.codex/skills/bar" "$HOME/.dotfiles-generated"
    : > "$HOME/.claude/skills/foo/SKILL.md"
    : > "$HOME/.codex/skills/bar/SKILL.md"
    bash "$DIR/scripts/sync_agent_skills.sh" >/dev/null || fail "sync failed"
    [ -L "$HOME/.agents/skills/foo" ] || fail "precondition: ~/.agents/skills/foo missing"
    [ -L "$HOME/.claude/skills/bar" ] || fail "precondition: ~/.claude/skills/bar missing"

    # shellcheck source=uninstall.sh
    . "$DIR/uninstall.sh"
    # lib/common.sh was sourced at the top of this file with the real $HOME
    # and is guarded against re-sourcing, so re-point the roots at the
    # throwaway HOME (uninstall.sh reads them at call time).
    # shellcheck disable=SC2034  # read by remove_symlinks in uninstall.sh
    CLAUDE_SKILLS_DIR="$HOME/.claude/skills"
    # shellcheck disable=SC2034  # read by remove_symlinks in uninstall.sh
    CODEX_AGENT_SKILLS_DIR="$HOME/.agents/skills"
    # shellcheck disable=SC2034  # read by remove_symlinks in uninstall.sh
    CODEX_HOME_SKILLS_DIR="$HOME/.codex/skills"

    remove_symlinks >/dev/null
    [ ! -L "$HOME/.agents/skills/foo" ] || fail ".agents/skills/foo survived uninstall"
    [ ! -L "$HOME/.claude/skills/bar" ] || fail ".claude/skills/bar survived uninstall"
    [ -d "$HOME/.claude/skills/foo" ] || fail "uninstall removed a real Claude skill dir"
    [ -d "$HOME/.codex/skills/bar" ] || fail "uninstall removed a real Codex skill dir"
    [ ! -d "$HOME/.agents" ] || fail "empty ~/.agents was not removed"
)

test_agent_writing_guidance_preserves_global_instructions() (
    local tmp codex_dir
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home" CODEX_HOME="$tmp/codex-profile"
    codex_dir="$CODEX_HOME"
    mkdir -p "$HOME/.claude/rules" "$codex_dir"
    printf '# Local storage rules\nKeep large files off root.\n' > "$HOME/.claude/CLAUDE.md"
    printf '# Existing Claude writing rule\nKeep this style.\n' > "$HOME/.claude/rules/writing.md"
    printf '# Existing Codex guidance\n\nKeep this instruction.\n' > "$codex_dir/AGENTS.md"
    printf '# Temporary override\nKeep this too.\n' > "$codex_dir/AGENTS.override.md"
    cp "$codex_dir/AGENTS.md" "$tmp/original-agents"
    cp "$codex_dir/AGENTS.override.md" "$tmp/original-override"
    cp "$HOME/.claude/CLAUDE.md" "$tmp/original-claude"
    cp "$HOME/.claude/rules/writing.md" "$tmp/original-claude-rule"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    link_agent_writing_guidance >/dev/null || fail "writing guidance install failed"
    link_agent_writing_guidance >/dev/null || fail "writing guidance reinstall failed"

    [ -L "$HOME/.claude/rules/writing.md" ] || fail "Claude writing rule not linked"
    [ "$(portable_realpath "$HOME/.claude/rules/writing.md")" = "$DIR/ai/writing-guidance.md" ] ||
        fail "Claude writing rule points at the wrong source"
    [ "$(grep -Fxc "$WRITING_BLOCK_BEGIN" "$codex_dir/AGENTS.md")" -eq 1 ] ||
        fail "Codex guidance duplicated in AGENTS.md"
    [ "$(grep -Fxc "$WRITING_BLOCK_BEGIN" "$codex_dir/AGENTS.override.md")" -eq 1 ] ||
        fail "Codex guidance duplicated in AGENTS.override.md"
    grep -Fq 'Keep this instruction.' "$codex_dir/AGENTS.md" ||
        fail "Codex install removed existing instructions"

    bash -c '. "$1/uninstall.sh"; remove_agent_writing_guidance' _ "$DIR" >/dev/null ||
        fail "writing guidance uninstall failed"
    cmp -s "$HOME/.claude/rules/writing.md" "$tmp/original-claude-rule" ||
        fail "existing Claude writing rule was not restored"
    cmp -s "$codex_dir/AGENTS.md" "$tmp/original-agents" || fail "Codex instructions changed after uninstall"
    cmp -s "$codex_dir/AGENTS.override.md" "$tmp/original-override" || fail "Codex override changed after uninstall"
    cmp -s "$HOME/.claude/CLAUDE.md" "$tmp/original-claude" || fail "Claude user guidance changed"

    printf '%s\n%s\n' "$WRITING_BLOCK_END" "$WRITING_BLOCK_BEGIN" >> "$codex_dir/AGENTS.md"
    cp "$codex_dir/AGENTS.md" "$tmp/malformed-agents"
    if link_agent_writing_guidance >/dev/null 2>&1; then
        fail "writing guidance accepted misordered markers"
    fi
    cmp -s "$codex_dir/AGENTS.md" "$tmp/malformed-agents" ||
        fail "writing guidance changed a file with misordered markers"
)

test_agent_writing_guidance_restores_global_symlink() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home" CODEX_HOME="$tmp/home/.codex"
    mkdir -p "$CODEX_HOME" "$tmp/external"
    printf '# External guidance\n' > "$tmp/external/AGENTS.md"
    ln -s "$tmp/external/AGENTS.md" "$CODEX_HOME/AGENTS.md"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    link_agent_writing_guidance >/dev/null || fail "writing guidance link install failed"
    [ -L "$CODEX_HOME/AGENTS.md.bak" ] || fail "existing Codex link was not backed up"
    [ -f "$CODEX_HOME/AGENTS.md" ] && [ ! -L "$CODEX_HOME/AGENTS.md" ] ||
        fail "Codex guidance did not become a merged file"
    grep -Fq '# External guidance' "$CODEX_HOME/AGENTS.md" ||
        fail "existing linked instructions were not kept active"
    grep -Fq "$WRITING_BLOCK_BEGIN" "$CODEX_HOME/AGENTS.md" ||
        fail "new writing guidance was not merged"

    bash -c '. "$1/uninstall.sh"; remove_agent_writing_guidance' _ "$DIR" >/dev/null ||
        fail "writing guidance link uninstall failed"
    [ "$(readlink "$CODEX_HOME/AGENTS.md")" = "$tmp/external/AGENTS.md" ] ||
        fail "original Codex link was not restored"
    [ ! -e "$CODEX_HOME/AGENTS.md.bak" ] || fail "Codex backup remained after restore"

    rm "$CODEX_HOME/AGENTS.md"
    link_agent_writing_guidance >/dev/null || fail "writing guidance fresh install failed"
    [ -L "$CODEX_HOME/AGENTS.md" ] || fail "fresh Codex AGENTS.md was not linked"
    bash -c '. "$1/uninstall.sh"; remove_agent_writing_guidance' _ "$DIR" >/dev/null ||
        fail "writing guidance fresh uninstall failed"
    [ ! -e "$CODEX_HOME/AGENTS.md" ] || fail "fresh Codex guidance survived uninstall"
)

test_chpc_codex_guidance_lifecycle() (
    local tmp codex_dir codex_file
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home" CODEX_HOME="$tmp/codex-profile"
    codex_dir="$CODEX_HOME"
    mkdir -p "$codex_dir"
    printf '# User guidance\nKeep this instruction.\n' > "$codex_dir/AGENTS.md"
    printf '# User override\nKeep this override.\n' > "$codex_dir/AGENTS.override.md"
    cp "$codex_dir/AGENTS.md" "$tmp/original-agents"
    cp "$codex_dir/AGENTS.override.md" "$tmp/original-override"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    is_chpc() { return 0; }
    link_agent_writing_guidance >/dev/null || fail "writing guidance install failed"
    link_chpc_codex_guidance >/dev/null || fail "CHPC guidance install failed"
    link_chpc_codex_guidance >/dev/null || fail "CHPC guidance repeat install failed"
    for codex_file in "$codex_dir/AGENTS.md" "$codex_dir/AGENTS.override.md"; do
        [ "$(grep -Fxc "$CHPC_BLOCK_BEGIN" "$codex_file")" -eq 1 ] ||
            fail "CHPC guidance duplicated in $codex_file"
        grep -Fq 'mychpc batch' "$codex_file" || fail "CHPC rule absent from $codex_file"
    done
    sed -i 's/For every CHPC allocation/OLD RULE/' "$codex_dir/AGENTS.md"
    link_chpc_codex_guidance >/dev/null || fail "CHPC guidance update failed"
    if grep -Fq 'OLD RULE' "$codex_dir/AGENTS.md"; then
        fail "CHPC guidance did not refresh its managed block"
    fi

    bash -c '. "$1/uninstall.sh"; remove_agent_writing_guidance' _ "$DIR" >/dev/null ||
        fail "CHPC guidance uninstall failed"
    cmp -s "$codex_dir/AGENTS.md" "$tmp/original-agents" ||
        fail "CHPC uninstall changed user instructions"
    cmp -s "$codex_dir/AGENTS.override.md" "$tmp/original-override" ||
        fail "CHPC uninstall changed user override"

    rm "$codex_dir/AGENTS.md" "$codex_dir/AGENTS.override.md"
    link_agent_writing_guidance >/dev/null || fail "fresh guidance install failed"
    link_chpc_codex_guidance >/dev/null || fail "fresh CHPC guidance install failed"
    bash -c '. "$1/uninstall.sh"; remove_agent_writing_guidance' _ "$DIR" >/dev/null ||
        fail "fresh CHPC guidance uninstall failed"
    [ ! -e "$codex_dir/AGENTS.md" ] || fail "fresh Codex guidance survived uninstall"
)

test_chpc_codex_old_module_falls_back_to_npm() (
    local tmp module_bin local_codex
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home" CODEX_HOME="$tmp/home/.codex"
    module_bin="$tmp/modules/codex/bin"
    mkdir -p "$HOME" "$module_bin"
    export CODEX_TEST_MODULE_BIN="$module_bin"
    printf '#!/bin/sh\necho codex-cli 0.114.0\n' > "$module_bin/codex"
    chmod +x "$module_bin/codex"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    is_chpc() { return 0; }
    module() {
        case "$1" in
            load)
                PATH="$CODEX_TEST_MODULE_BIN:$PATH"
                export PATH
                ;;
            unload)
                case "$PATH" in
                    "$CODEX_TEST_MODULE_BIN:"*) PATH="${PATH#"$CODEX_TEST_MODULE_BIN:"}" ;;
                esac
                export PATH
                ;;
        esac
    }
    npm_global_install() {
        [ "$1" = "@openai/codex" ] && [ "$2" = codex ] || return 1
        mkdir -p "$HOME/.local/bin" || return 1
        printf '#!/bin/sh\necho codex-cli 0.162.1\n' > "$HOME/.local/bin/codex" || return 1
        chmod +x "$HOME/.local/bin/codex" || return 1
    }
    FORCE=false
    NO_UPDATE=false
    CHPC_USE_MODULES=true

    install_codex >/dev/null || fail "old CHPC Codex module did not fall back to npm"
    local_codex="$HOME/.local/bin/codex"
    [ "$CODEX_CONFIG_COMPATIBLE" = true ] || fail "new local Codex was not marked config-compatible"
    [ -z "$CODEX_MODULE" ] || fail "old Codex module remained selected after fallback"
    [ "$(command -v codex)" = "$local_codex" ] || fail "old module binary shadowed the local Codex install"
    [ "$(tool_version codex)" = "0.162.1" ] || fail "local Codex version was not selected"
)

test_chpc_codex_supported_module_is_kept() (
    local tmp module_bin
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home" CODEX_HOME="$tmp/home/.codex"
    module_bin="$tmp/modules/codex/bin"
    mkdir -p "$HOME" "$module_bin"
    export CODEX_TEST_MODULE_BIN="$module_bin"
    printf '#!/bin/sh\necho codex-cli 0.155.0\n' > "$module_bin/codex"
    chmod +x "$module_bin/codex"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    is_chpc() { return 0; }
    module() {
        if [ "$1" = load ]; then
            PATH="$CODEX_TEST_MODULE_BIN:$PATH"
            export PATH
        fi
    }
    npm_global_install() { fail "supported Codex module unexpectedly fell back to npm"; }
    FORCE=false
    NO_UPDATE=false
    CHPC_USE_MODULES=true

    install_codex >/dev/null || fail "supported CHPC Codex module was rejected"
    [ "$CODEX_CONFIG_COMPATIBLE" = true ] || fail "supported Codex module was not marked config-compatible"
    [ "$CODEX_MODULE" = codex ] || fail "supported Codex module was not retained"
    [ "$(command -v codex)" = "$module_bin/codex" ] || fail "supported Codex module binary was not selected"
)

test_chpc_codex_no_update_preserves_config() (
    local tmp module_bin config_path
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home" CODEX_HOME="$tmp/home/.codex"
    module_bin="$tmp/modules/codex/bin"
    mkdir -p "$HOME/.codex" "$module_bin"
    export CODEX_TEST_MODULE_BIN="$module_bin"
    printf '#!/bin/sh\necho codex-cli 0.114.0\n' > "$module_bin/codex"
    chmod +x "$module_bin/codex"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
    config_path="$HOME/.codex/config.toml"
    printf '# User config to preserve\n' > "$config_path"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    is_chpc() { return 0; }
    module() {
        if [ "$1" = load ]; then
            PATH="$CODEX_TEST_MODULE_BIN:$PATH"
            export PATH
        fi
    }
    npm_global_install() { fail "--no-update attempted a Codex install"; }
    FORCE=false
    NO_UPDATE=true
    CHPC_USE_MODULES=true

    if install_codex >/dev/null 2>&1; then
        fail "--no-update accepted an unsupported CHPC Codex module"
    fi
    [ "$CODEX_CONFIG_COMPATIBLE" = false ] || fail "unsupported Codex was marked config-compatible"
    CODEX_CONFIG_SRC="$DIR/ai/codex_config.toml"
    link_codex_config >/dev/null || fail "incompatible Codex config skip failed"
    [ "$(< "$config_path")" = '# User config to preserve' ] || fail "--no-update overwrote the existing Codex config"
    [ ! -e "$INSTALL_MANIFEST" ] || fail "skipped Codex config was added to the install manifest"
)

test_chpc_codex_failed_fallback_preserves_config() (
    local tmp module_bin config_path
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    export HOME="$tmp/home" CODEX_HOME="$tmp/home/.codex"
    module_bin="$tmp/modules/codex/bin"
    mkdir -p "$HOME/.codex" "$module_bin"
    export CODEX_TEST_MODULE_BIN="$module_bin"
    printf '#!/bin/sh\necho codex-cli 0.114.0\n' > "$module_bin/codex"
    chmod +x "$module_bin/codex"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
    config_path="$HOME/.codex/config.toml"
    printf '# User config to preserve after failed upgrade\n' > "$config_path"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    is_chpc() { return 0; }
    module() {
        case "$1" in
            load)
                PATH="$CODEX_TEST_MODULE_BIN:$PATH"
                export PATH
                ;;
            unload)
                case "$PATH" in
                    "$CODEX_TEST_MODULE_BIN:"*) PATH="${PATH#"$CODEX_TEST_MODULE_BIN:"}" ;;
                esac
                export PATH
                ;;
        esac
    }
    npm_global_install() { return 1; }
    FORCE=false
    NO_UPDATE=false
    # shellcheck disable=SC2034 # read by install_codex in install.sh
    CHPC_USE_MODULES=true

    if install_codex >/dev/null 2>&1; then
        fail "Codex install unexpectedly succeeded despite npm failure"
    fi
    [ "$CODEX_CONFIG_COMPATIBLE" = false ] || fail "failed Codex upgrade was marked config-compatible"
    CODEX_CONFIG_SRC="$DIR/ai/codex_config.toml"
    link_codex_config >/dev/null || fail "incompatible Codex config skip failed after npm failure"
    [ "$(< "$config_path")" = '# User config to preserve after failed upgrade' ] || fail "failed Codex upgrade overwrote the existing config"
)

test_update_guard_decisions() (
    local tmp
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home"; mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    # shellcheck disable=SC2034 # consumed by update_guard
    FORCE=false
    # shellcheck disable=SC2034 # consumed by update_guard
    NO_UPDATE=false

    # A present tool reporting version 1.2.3 (a shell function is resolvable by
    # command -v and callable as "$cmd --version", so it stands in for a binary).
    ftool() { echo "ftool 1.2.3"; }

    [ "$(tool_version ftool)" = "1.2.3" ] || fail "tool_version did not extract 1.2.3"

    # Missing command -> (re)install (return 1).
    if update_guard nope nope-missing-cmd 9.9.9 >/dev/null; then
        fail "update_guard skipped a missing tool"
    fi
    # Present and current -> skip (return 0).
    update_guard ftool ftool 1.2.3 >/dev/null || fail "update_guard did not skip a current tool"
    # Installed newer than 'latest' -> skip.
    update_guard ftool ftool 1.0.0 >/dev/null || fail "update_guard did not skip a newer-than-latest tool"
    # Outdated -> install (return 1).
    if update_guard ftool ftool 2.0.0 >/dev/null; then
        fail "update_guard skipped an outdated tool"
    fi
    # Latest unknown (empty) -> keep current (return 0), never churn.
    update_guard ftool ftool "" >/dev/null || fail "update_guard did not keep tool on unknown latest"
    # Non-numeric / v-prefixed tag is normalized ("v2.0.0" -> outdated -> install).
    if update_guard ftool ftool v2.0.0 >/dev/null; then
        fail "update_guard did not normalize a v-prefixed latest"
    fi
    # A jq-style tag ("jq-1.7.1") equal to current -> skip.
    ftool() { echo "ftool 1.7.1"; }
    update_guard ftool ftool jq-1.7.1 >/dev/null || fail "update_guard did not normalize a jq-style tag"

    # --force always (re)installs, even when current.
    ftool() { echo "ftool 1.2.3"; }
    # shellcheck disable=SC2034
    FORCE=true
    if update_guard ftool ftool 1.2.3 >/dev/null; then
        fail "update_guard skipped despite --force"
    fi
    # shellcheck disable=SC2034
    FORCE=false
    # --no-update skips even when outdated.
    # shellcheck disable=SC2034
    NO_UPDATE=true
    update_guard ftool ftool 99.0.0 >/dev/null || fail "update_guard did not honor --no-update"
)

test_macos_install_prefers_macports() (
    local tmp calls
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home"
    export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
    mkdir -p "$HOME"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    # shellcheck disable=SC2034 # consumed by port_install
    FORCE=false
    # shellcheck disable=SC2034 # consumed by port_install
    NO_UPDATE=false

    is_macos() { return 0; }
    calls="$tmp/calls"
    # Shell functions stand in for sudo and both package managers (command -v
    # resolves them). Installing a port makes fakecmd resolvable.
    sudo() { "$@"; }
    brew() {
        printf 'brew %s\n' "$*" >> "$calls"
        [ "$1" != list ]
    }
    port() {
        printf 'port %s\n' "$*" >> "$calls"
        case "$1 $2" in
            "-q installed")
                [ -e "$tmp/active-$3" ] && printf '  %s @1.0_0 (active)\n' "$3" ;;
            "-q outdated")
                [ -e "$tmp/outdated" ] && printf '%s  1.0_0 < 2.0_0\n' "$3"
                [ ! -e "$tmp/outdated-fails" ] || return 1 ;;
            "-b -N")
                [ ! -e "$tmp/upgrade-fails" ] || return 1 ;;
            "-N install")
                shift 2
                touch "${@/#/$tmp/active-}"
                fakecmd() { echo "fakecmd 1.0"; } ;;
        esac
        return 0
    }

    # Missing command: install every listed port, never through Homebrew.
    macos_install fakepkg fakecmd fakeport-a fakeport-b >/dev/null ||
        fail "macos_install did not install a missing tool with MacPorts"
    grep -qx 'port -N install fakeport-a fakeport-b' "$calls" ||
        fail "macos_install did not pass every port name to port install"
    if grep -q '^brew' "$calls"; then
        fail "macos_install called Homebrew while MacPorts is present"
    fi

    # Present and current: selfupdate before the outdated check, no upgrade.
    : > "$calls"
    macos_install fakepkg fakecmd fakeport-a fakeport-b >/dev/null ||
        fail "port_install failed on a current tool"
    grep -qx 'port -q selfupdate' "$calls" ||
        fail "port_install did not selfupdate before checking outdated ports"
    grep -qx 'port -q outdated fakeport-a fakeport-b' "$calls" ||
        fail "port_install did not check the active ports for updates"
    if grep -q 'upgrade' "$calls"; then
        fail "port_install upgraded a current port"
    fi

    # Partial set: the command works but a companion port is missing.
    : > "$calls"
    macos_install fakepkg fakecmd fakeport-a fakeport-c >/dev/null ||
        fail "port_install failed on a partial port set"
    grep -qx 'port -N install fakeport-c' "$calls" ||
        fail "port_install did not install a missing companion port"

    # A failed outdated lookup leaves the ports alone, even with output.
    : > "$calls"
    touch "$tmp/outdated" "$tmp/outdated-fails"
    macos_install fakepkg fakecmd fakeport-a fakeport-b >/dev/null ||
        fail "port_install failed when the outdated lookup failed"
    if grep -q 'upgrade' "$calls"; then
        fail "port_install upgraded after a failed outdated lookup"
    fi
    rm -f "$tmp/outdated-fails"

    # Outdated: upgrade the active ports without a second selfupdate.
    : > "$calls"
    macos_install fakepkg fakecmd fakeport-a fakeport-b >/dev/null ||
        fail "port_install failed on an outdated tool"
    grep -qx 'port -b -N upgrade fakeport-a fakeport-b' "$calls" ||
        fail "port_install did not upgrade outdated ports from prebuilt archives"
    if grep -q 'selfupdate' "$calls"; then
        fail "port_install ran selfupdate twice in one run"
    fi

    # No prebuilt upgrade yet: keep the installed version, never compile.
    : > "$calls"
    touch "$tmp/upgrade-fails"
    macos_install fakepkg fakecmd fakeport-a fakeport-b >/dev/null ||
        fail "port_install failed when no prebuilt upgrade exists"
    grep -qx 'port -b -N upgrade fakeport-a fakeport-b' "$calls" ||
        fail "port_install did not try a binary-only upgrade"
    if grep -E ' (install|upgrade)( |$)' "$calls" |
        grep -vqx 'port -b -N upgrade fakeport-a fakeport-b'; then
        fail "port_install fell back to a source build without a prebuilt upgrade"
    fi
    rm -f "$tmp/upgrade-fails"

    # --no-update: no MacPorts queries at all.
    : > "$calls"
    # shellcheck disable=SC2034
    NO_UPDATE=true
    macos_install fakepkg fakecmd fakeport-a >/dev/null ||
        fail "port_install failed under --no-update"
    [ ! -s "$calls" ] || fail "port_install queried MacPorts despite --no-update"
    # shellcheck disable=SC2034
    NO_UPDATE=false

    # Present from elsewhere: the port name defaults to the formula, and an
    # inactive port is never installed or upgraded over the existing copy.
    : > "$calls"
    othercmd() { echo "othercmd 1.0"; }
    macos_install otherpkg othercmd >/dev/null ||
        fail "port_install failed on a tool MacPorts does not manage"
    grep -qx 'port -q installed otherpkg' "$calls" ||
        fail "macos_install did not default the port name to the formula"
    if grep -q -E 'selfupdate|-N ' "$calls"; then
        fail "port_install touched a tool MacPorts does not manage"
    fi

    # No MacPorts: fall back to Homebrew.
    : > "$calls"
    unset -f port
    macos_install fakepkg2 fakecmd2 >/dev/null 2>&1
    grep -qx 'brew install fakepkg2' "$calls" ||
        fail "macos_install did not fall back to Homebrew without MacPorts"

    # Node maps to MacPorts' versioned node and npm ports.
    macos_install() { printf '%s\n' "$*" > "$tmp/node-args"; }
    install_node >/dev/null
    [ "$(cat "$tmp/node-args")" = "node node nodejs24 npm11" ] ||
        fail "install_node did not request the nodejs24 and npm11 ports"
)

test_install_accepts_no_update_flag() (
    local out
    # --no-update is parsed (sets the flag) before --help short-circuits, so this
    # exits 0 with usage text and must never fall through to "Unknown option".
    out="$(bash "$DIR/install.sh" --no-update --help 2>&1)" ||
        fail "install.sh --no-update --help did not exit 0"
    printf '%s\n' "$out" | grep -q -- '--no-update' ||
        fail "install.sh --help does not document --no-update"
    if printf '%s\n' "$out" | grep -q 'Unknown option'; then
        fail "install.sh treated --no-update as an unknown option"
    fi
)

test_claude_plugins_bootstrap_marketplace() (
    local tmp run_count add_count install_count
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    mkdir -p "$tmp/bin" "$tmp/home"

    cat > "$tmp/bin/claude" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$TEST_CLAUDE_LOG"
case "$*" in
    'mcp --help') exit 1 ;;
    'plugin --help'|'plugin list'|'plugin marketplace remove '*) exit 0 ;;
    'plugin marketplace list')
        if [ -f "$TEST_CLAUDE_MARKET_FILE" ]; then
            printf 'claude-plugins-official\n'
        else
            printf 'No marketplaces configured\n'
        fi
        ;;
    'plugin marketplace add anthropics/claude-plugins-official')
        : > "$TEST_CLAUDE_MARKET_FILE" ;;
    'plugin marketplace update claude-plugins-official'|'plugin install '*|'plugin enable '*)
        [ -f "$TEST_CLAUDE_MARKET_FILE" ] ;;
    *) exit 2 ;;
esac
EOF
    chmod +x "$tmp/bin/claude"

    for run_count in 1 2; do
        HOME="$tmp/home" PATH="$tmp/bin:$PATH" \
            TEST_CLAUDE_LOG="$tmp/claude.log" TEST_CLAUDE_MARKET_FILE="$tmp/market" \
            bash "$DIR/scripts/install_claude_plugins.sh" > "$tmp/output" 2>&1 ||
            fail "Claude plugin installer failed on run $run_count"
        grep -q 'Done! All curated plugins installed.' "$tmp/output" ||
            fail "Claude plugins were not installed on run $run_count"
    done

    add_count="$(grep -c '^plugin marketplace add anthropics/claude-plugins-official$' "$tmp/claude.log" || true)"
    install_count="$(grep -c '^plugin install ' "$tmp/claude.log" || true)"
    [ "$add_count" -eq 1 ] || fail "official marketplace was not added exactly once"
    [ "$install_count" -eq 6 ] || fail "curated plugins were not installed on both runs"
)

test_legacy_peer_review_cleanup() (
    local tmp link state
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home"
    mkdir -p "$HOME/.local/bin" "$HOME/.claude" "$HOME/.codex"
    link="$HOME/.local/bin/peer-review-hook"
    state="$HOME/.local/state/dotfiles-peer-review"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    printf '{"hooks":{}}\n' > "$HOME/.claude/settings.json"
    printf 'model_reasoning_effort = "high"\n' > "$HOME/.codex/config.toml"
    ln -s "$DIR/scripts/peer-review-hook.mjs" "$link"
    mkdir -p "$state"
    printf 'old state\n' > "$state/session"

    DRY_RUN=true
    unwire_peer_review_hook_legacy >/dev/null || fail "dry-run cleanup failed"
    [ -L "$link" ] && [ -e "$state/session" ] || fail "dry-run removed old review state"

    # shellcheck disable=SC2034  # read by unwire_peer_review_hook_legacy in install.sh
    DRY_RUN=false
    printf '[[hooks.Stop]]\ncommand = "~/.local/bin/peer-review-hook codex"\n' >> "$HOME/.codex/config.toml"
    if unwire_peer_review_hook_legacy >/dev/null 2>&1; then
        fail "cleanup accepted an active peer review hook"
    fi
    [ -L "$link" ] && [ -e "$state/session" ] || fail "cleanup removed a still-active hook"

    printf 'model_reasoning_effort = "high"\n' > "$HOME/.codex/config.toml"
    unwire_peer_review_hook_legacy >/dev/null || fail "managed hook cleanup failed"
    [ ! -L "$link" ] && [ ! -e "$state" ] || fail "managed hook or state survived cleanup"

    ln -s "$tmp/user-hook" "$link"
    unwire_peer_review_hook_legacy >/dev/null || fail "unowned hook cleanup failed"
    [ -L "$link" ] || fail "cleanup removed a user-owned hook"
)

test_uninstall_removes_dangling_managed_hook() (
    local tmp link
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home"
    mkdir -p "$HOME/.local/bin" "$HOME/.dotfiles-generated"
    link="$HOME/.local/bin/peer-review-hook"
    ln -s "$tmp/missing-hook" "$link"
    printf '%s\n' "$link" > "$HOME/.dotfiles-generated/install-manifest.txt"

    # shellcheck source=uninstall.sh
    . "$DIR/uninstall.sh"
    remove_bin peer-review-hook >/dev/null
    [ ! -L "$link" ] || fail "uninstall left a dangling managed review hook"
)

test_legacy_codex_loop_cleanup() (
    local tmp helper skill state
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home"
    mkdir -p "$HOME/.local/bin" "$HOME/.agents/skills" "$HOME/.codex"
    helper="$HOME/.local/bin/codex-loop"
    skill="$HOME/.agents/skills/loop"
    state="$HOME/.local/state/dotfiles-codex-loop"

    # shellcheck source=install.sh
    . "$DIR/install.sh"
    printf 'model_reasoning_effort = "high"\n' > "$HOME/.codex/config.toml"
    ln -s "$DIR/scripts/codex-loop.mjs" "$helper"
    ln -s "$DIR/ai/codex-skills/loop" "$skill"
    mkdir -p "$state"
    printf '{}\n' > "$state/thread.json"

    DRY_RUN=true
    unwire_codex_loop_legacy >/dev/null || fail "dry-run cleanup failed"
    [ -L "$helper" ] && [ -L "$skill" ] && [ -e "$state/thread.json" ] ||
        fail "dry-run removed old Codex loop files"

    # shellcheck disable=SC2034  # read by unwire_codex_loop_legacy in install.sh
    DRY_RUN=false
    printf '[[hooks.Stop]]\ncommand = "~/.local/bin/codex-loop hook"\n' >> "$HOME/.codex/config.toml"
    if unwire_codex_loop_legacy >/dev/null 2>&1; then
        fail "cleanup accepted an active Codex loop hook"
    fi
    [ -L "$helper" ] && [ -e "$state/thread.json" ] || fail "cleanup removed a still-active helper"

    printf 'model_reasoning_effort = "high"\n' > "$HOME/.codex/config.toml"
    unwire_codex_loop_legacy >/dev/null || fail "managed Codex loop cleanup failed"
    [ ! -L "$helper" ] && [ ! -L "$skill" ] && [ ! -e "$state" ] ||
        fail "managed Codex loop helper, skill, or state survived cleanup"

    ln -s "$tmp/user-helper" "$helper"
    ln -s "$tmp/user-skill" "$skill"
    unwire_codex_loop_legacy >/dev/null || fail "unowned Codex loop cleanup failed"
    [ -L "$helper" ] && [ -L "$skill" ] || fail "cleanup removed user-owned Codex loop links"
)

# Fake ssh for the chpc tests. $FAKE/master-<host> stands for an open
# connection and $FAKE/dead for one whose network has dropped.
_chpc_fixture() {
    export HOME="$1/home" FAKE="$1/fake"
    mkdir -p "$HOME/.ssh" "$FAKE" "$1/bin"
    : > "$HOME/.ssh/chpc.conf"
    cat > "$1/bin/ssh" <<'FAKE_SSH'
#!/bin/bash
op="" host="" new=false
while [ $# -gt 0 ]; do
    case "$1" in
        -F|-o) shift ;;
        -O) op="$2"; shift ;;
        -fN) new=true ;;
        *) host="$1"; shift; break ;;
    esac
    shift
done
master="$FAKE/master-$host"
echo "op=$op new=$new host=$host" >> "$FAKE/log"
case "$op" in
    check) [ -e "$master" ]; exit ;;
    exit) rm -f "$master" "$FAKE/dead"; exit ;;
esac
if [ "$new" = true ]; then
    [ ! -e "$FAKE/deny" ] || exit 255
    : > "$master"
    exit 0
fi
[ -e "$master" ] || exit 255
[ ! -e "$FAKE/dead" ] || exec sleep 60
exec bash -c "$*"
FAKE_SSH
    chmod +x "$1/bin/ssh"
    PATH="$1/bin:$PATH"
    unset CHPC_HOST CHPC_SSH_CONF
    export CHPC_WAIT_TIMEOUT=3 CHPC_PROBE_TIMEOUT=1
}

# Run under $CHPC_TEST_BASH so main() can also cover macOS Bash 3.2.
_chpc() { "${CHPC_TEST_BASH:-bash}" "$DIR/scripts/chpc.sh" "$@" </dev/null; }

# The same, with a pseudo-terminal as stdin.
_chpc_pty() {
    python3 -c 'import pty, sys; sys.exit(pty.spawn(sys.argv[1:]) >> 8)' \
        "${CHPC_TEST_BASH:-bash}" "$DIR/scripts/chpc.sh" "$@" </dev/null
}

test_chpc_run_and_status() (
    local tmp out status host
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    _chpc_fixture "$tmp"

    _chpc run true 2>/dev/null; status=$?
    [ "$status" -eq 3 ] || fail "chpc run exited $status without a connection"
    grep -q 'op= ' "$FAKE/log" && fail "chpc run contacted the server without a connection"
    _chpc status >/dev/null && fail "chpc status succeeded without a connection"
    for host in redwood notchpeak3 'x;id' redwood.chpc.utah.edu; do
        _chpc login "$host" 2>/dev/null; status=$?
        [ "$status" -eq 2 ] || fail "chpc accepted host '$host'"
    done

    : > "$FAKE/master-notchpeak2.chpc.utah.edu"
    _chpc status notchpeak2.chpc.utah.edu >/dev/null || fail "status missed the connection"
    out="$(_chpc run "printf '%s|' \"a  b\" 'it'\\''s' \"\$HOME\"")" || fail "chpc run failed"
    [ "$out" = "a  b|it's|$HOME|" ] || fail "chpc run changed quoting: $out"
    mkdir -p "$HOME/.local/bin"
    printf '#!/bin/sh\necho helper\n' > "$HOME/.local/bin/chpc-helper"
    chmod +x "$HOME/.local/bin/chpc-helper"
    [ "$(_chpc run chpc-helper)" = helper ] || fail "chpc run does not find ~/.local/bin"
    _chpc run 'exit 7'; status=$?
    [ "$status" -eq 7 ] || fail "chpc run returned $status instead of 7"

    _chpc logout >/dev/null || fail "logout failed"
    [ ! -e "$FAKE/master-notchpeak2.chpc.utah.edu" ] || fail "logout left the connection open"
)

test_chpc_login_and_wait() (
    local tmp out status master
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    _chpc_fixture "$tmp"
    master="$FAKE/master-notchpeak2.chpc.utah.edu"

    # Without a terminal, login says where to run it and starts nothing.
    out="$(TMUX=fixture _chpc login 2>&1)"; status=$?
    [ "$status" -eq 3 ] || fail "login without a terminal exited $status"
    case "$out" in
        *"$(hostname)"*"chpc login notchpeak2"*) ;;
        *) fail "login did not say what to run: $out" ;;
    esac

    _chpc wait >/dev/null 2>&1; status=$?
    [ "$status" -eq 3 ] || fail "wait exited $status at its time limit"
    grep -qv '^op=check ' "$FAKE/log" && fail "login or wait contacted the server"

    (sleep 1; : > "$master") &
    _chpc wait notchpeak2.chpc.utah.edu >/dev/null 2>&1 || fail "wait missed a new connection"
    wait
    _chpc login >/dev/null || fail "login without a terminal ignored a working connection"

    : > "$FAKE/dead"
    _chpc wait >/dev/null 2>&1; status=$?
    [ "$status" -eq 3 ] || fail "wait accepted a dead connection"

    # With a terminal, login replaces the dead connection.
    command -v python3 >/dev/null 2>&1 || { echo "SKIP: login terminal test (python3 not found)"; return 0; }
    _chpc_pty login >/dev/null 2>&1 || fail "login in a terminal failed"
    grep -q '^op=exit ' "$FAKE/log" || fail "dead connection was not closed first"
    grep -q 'new=true' "$FAKE/log" || fail "login did not authenticate"
    _chpc status notchpeak2 >/dev/null || fail "login left no connection"

    _chpc logout >/dev/null
    : > "$FAKE/deny"
    _chpc_pty login >/dev/null 2>&1; status=$?
    [ "$status" -eq 3 ] || fail "rejected login exited $status"
)

test_chpc_system_bash() {
    [ -x /bin/bash ] || return 0
    /bin/bash -n "$DIR/scripts/chpc.sh" || return 1
    CHPC_TEST_BASH=/bin/bash test_chpc_run_and_status &&
        CHPC_TEST_BASH=/bin/bash test_chpc_login_and_wait
}

test_chpc_connect_install_lifecycle() (
    local tmp config original mode a b
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    export HOME="$tmp/home"
    unset CHPC CHPC_USER
    HOSTNAME=laptop.example
    mkdir -p "$HOME/.dotfiles-generated" "$HOME/.ssh"
    config="$HOME/.ssh/config"
    original="$(printf 'Host *\n  ControlMaster auto\n  ControlPath ~/.ssh/sockets/%%C')"
    printf '%s\n' "$original" > "$config"
    chmod 600 "$config"
    INSTALL_MANIFEST="$HOME/.dotfiles-generated/install-manifest.txt"
    # shellcheck source=install.sh
    . "$DIR/install.sh"

    CHPC=1 install_chpc_connect >/dev/null || fail "CHPC skip failed"
    [ ! -e "$HOME/.ssh/chpc.conf" ] || fail "chpc was installed on CHPC"

    echo 'Host mine' > "$HOME/.ssh/chpc.conf"
    CHPC_USER=u0000001 install_chpc_connect >/dev/null || fail "install_chpc_connect failed"
    install_chpc_connect >/dev/null || fail "second install failed"
    [ "$(head -1 "$config")" = "$CHPC_SSH_INCLUDE" ] || fail "Include is not on the first line"
    [ "$(grep -cF "$CHPC_SSH_INCLUDE" "$config")" -eq 1 ] || fail "Include was added twice"
    [ "$(tail -n +2 "$config")" = "$original" ] || fail "install changed the rest of the config"
    for a in "$config" "$HOME/.ssh/chpc.conf"; do
        mode="$(ls -l "$a" | cut -c1-10)"
        [ "$mode" = "-rw-------" ] || fail "$a has mode $mode"
    done
    [ -L "$HOME/.local/bin/chpc" ] || fail "chpc was not linked"

    # ssh finds ~ through the password database, so name the include directly.
    if command -v ssh >/dev/null 2>&1; then
        { echo "Include $HOME/.ssh/chpc.conf"; printf '%s\n' "$original"; } > "$tmp/config"
        a="$(ssh -G -F "$tmp/config" notchpeak2 </dev/null 2>/dev/null)"
        b="$(ssh -G -F "$tmp/config" notchpeak2.chpc.utah.edu </dev/null 2>/dev/null)"
        printf '%s\n' "$a" | grep -qx 'user u0000001' || fail "reinstall lost CHPC_USER"
        printf '%s\n' "$a" | grep -q '^controlpath .*/chpc-' || fail "Host * overrode the CHPC socket"
        [ "$(printf '%s\n' "$a" | grep '^controlpath')" = "$(printf '%s\n' "$b" | grep '^controlpath')" ] ||
            fail "short and full names use different sockets"
        for a in github.com redwood.chpc.utah.edu; do
            ssh -G -F "$tmp/config" "$a" </dev/null 2>/dev/null | grep -q '^controlpath .*/chpc-' &&
                fail "$a uses the CHPC settings"
        done
    fi

    # The sockets directory stays only while the config refers to it.
    unwire_ssh_config_legacy >/dev/null
    [ -d "$HOME/.ssh/sockets" ] || fail "referenced sockets directory was not created"
    unwire_ssh_config_legacy >/dev/null
    [ -d "$HOME/.ssh/sockets" ] || fail "referenced sockets directory was removed"

    # A separate shell, because install.sh makes DIR read-only.
    bash -c '. "$1/uninstall.sh" && remove_chpc_connect' _ "$DIR" >/dev/null 2>&1
    [ "$(cat "$config")" = "$original" ] || fail "uninstall did not restore the config"
    [ "$(cat "$HOME/.ssh/chpc.conf")" = "Host mine" ] || fail "uninstall did not restore chpc.conf"
    [ ! -L "$HOME/.local/bin/chpc" ] || fail "uninstall left the chpc link"

    printf 'Host example\n' > "$config"
    unwire_ssh_config_legacy >/dev/null
    [ ! -d "$HOME/.ssh/sockets" ] || fail "unused sockets directory was kept"

    mv "$config" "$tmp/real-config"
    ln -s "$tmp/real-config" "$config"
    a="$(install_chpc_connect)" || fail "install failed with a symlinked config"
    case "$a" in *"$CHPC_SSH_INCLUDE"*) ;; *) fail "symlinked config got no instructions" ;; esac
    [ "$(cat "$tmp/real-config")" = "Host example" ] || fail "symlinked config was changed"
)

run_test() {
    local name="$1"

    if ! "$name"; then
        fail "$name failed"
    fi
}

main() {
    run_test test_remote_bash_lc_quote
    run_test test_portable_helpers
    run_test test_backup_helpers_fail_loudly
    run_test test_backup_rotation_preserves_edited_bak
    run_test test_backup_rotation_idempotent_when_identical
    run_test test_remote_capture_strips_banner
    run_test test_gh_latest_cache_memoizes
    run_test test_cached_init_handles_empty_output
    run_test test_cached_init_evals_output_when_cache_unwritable
    run_test test_manifest_controls_uninstall
    run_test test_detect_theme_installs_to_local_bin
    run_test test_codex_mcp_bridge_installs_to_local_bin
    run_test test_tmux_clipboard_compat_uses_global_scope
    run_test test_claude_statusline
    run_test test_codex_mcp_bridge_protocol
    run_test test_scripts_source_without_side_effects
    run_test test_deploy_sources_without_prompting
    run_test test_remote_dotfiles_preflight_snippet
    run_test test_git_clone_command_uses_gh_only_for_credentials
    run_test test_remote_git_probe_snippet
    run_test test_auth_state_helpers
    run_test test_rclone_config_helpers
    run_test test_rclone_deploy_merges_only_gdrive
    run_test test_rclone_install_uses_managed_local_bin
    run_test test_setup_dry_run_is_non_mutating
    run_test test_chpc_config_rendering_uses_repo_files
    run_test test_chpc_module_loads_initialize_module_command
    run_test test_module_var_reset_clears_stale_values
    run_test test_nvim_manifest_records_only_owned_layout
    run_test test_nvim_install_selects_legacy_and_arm_assets
    run_test test_pre_commit_no_staged_files
    run_test test_pre_commit_blocks_secrets
    run_test test_theme_detection
    run_test test_theme_function
    run_test test_theme_function_auto_busts_cache_on_modern_tmux
    run_test test_theme_function_auto_refuses_on_legacy_tmux
    run_test test_chpc_run_and_status
    run_test test_chpc_login_and_wait
    run_test test_chpc_system_bash
    run_test test_chpc_connect_install_lifecycle
    run_test test_chpc_allocs_self_test
    run_test test_chpc_allocs_python36_compatible
    run_test test_paper_style_harness_selftest
    run_test test_video_search_script
    run_test test_yt_dlp_install_lifecycle
    run_test test_skill_files_have_valid_frontmatter
    run_test test_install_claude_skills_dry_run
    run_test test_sync_agent_skills_dry_run
    run_test test_sync_agent_skills_links_both_ways
    run_test test_skill_path_resolution
    run_test test_retired_skill_cleanup
    run_test test_retired_skill_entrypoints
    run_test test_retired_skill_backup_restore
    run_test test_retired_skill_cleanup_continues
    run_test test_skill_sync_symlinked_home
    run_test test_optional_skill_guidance
    run_test test_uninstall_removes_agent_skill_links
    run_test test_agent_writing_guidance_preserves_global_instructions
    run_test test_agent_writing_guidance_restores_global_symlink
    run_test test_chpc_codex_guidance_lifecycle
    run_test test_chpc_codex_old_module_falls_back_to_npm
    run_test test_chpc_codex_supported_module_is_kept
    run_test test_chpc_codex_no_update_preserves_config
    run_test test_chpc_codex_failed_fallback_preserves_config
    run_test test_update_guard_decisions
    run_test test_macos_install_prefers_macports
    run_test test_install_accepts_no_update_flag
    run_test test_claude_plugins_bootstrap_marketplace
    run_test test_legacy_peer_review_cleanup
    run_test test_uninstall_removes_dangling_managed_hook
    run_test test_legacy_codex_loop_cleanup
    echo "All regression tests passed."
}

main "$@"
