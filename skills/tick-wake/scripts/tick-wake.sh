#!/usr/bin/env bash
# Runs a tick script on a systemd user timer and wakes its T3 thread only when the script printed
# something, so idle ticks never reach the thread. The thread is reached through a webhook scheduled
# task bound to it (--task) or directly with `t3 thread send` (--thread).
#
#   setup <name> (--task <scheduledTaskId> | --thread <threadId> --prompt <text>) --script <path> --every <10min>
#         [--match <regex>] [--timeout <seconds>]
#   run <name>                            one tick; the timer runs this
#   done <name> [--snooze <30m|2h> [<prefix>]]...
#                                         the agent handled the lines it was woken with; --snooze keeps those exact
#                                         lines (only the ones starting with <prefix>, if given) from waking it again;
#                                         repeat it for several prefixes, all in this one call
#   last <name>                           stdout and stderr of the last run
#   status [<name>]                       timer, queued and delivered lines, snoozed lines, per thread
#   remove <name>                         stop the timer, delete its units and config
#
# A line "@<threadId> <text>" goes to that thread (its own inbox, sent and snoozes, so each thread's `done`
# only clears its lines); every other line goes to the job's thread. A routed line whose thread T3 deleted
# or archived goes to the job's thread instead. When the job's own task or thread is gone (webhook 404),
# lines are held, `status` says so and the run fails: re-create it from the thread that owns the job.
# When nothing has gone out for an hour (T3 down, or the `t3` command itself broken), `status` shows STUCK
# with the last send error and the run fails too, instead of waiting in silence.
#
# Lines move inbox -> sent (delivered, waiting for `done`) -> gone. A line already queued, delivered or
# snoozed is not queued again, so a state the script keeps printing wakes the thread once per `done`.
set -euo pipefail

die() { echo "error: $*" >&2; exit 1; }

CONF=${TICK_WAKE_CONFIG:-$HOME/.config/tick-wake}
STATE=${TICK_WAKE_STATE:-$HOME/.local/state/tick-wake}
UNITS=$HOME/.config/systemd/user
T3=${TICK_WAKE_T3:-$HOME/.t3/bin/t3}
T3_RUNTIME=$HOME/.t3/userdata/server-runtime.json
T3_DB=$HOME/.t3/userdata/statev2.sqlite

conf_of() { local f=$CONF/$1.json; [[ -f $f ]] || die "no tick named $1 (run setup first)"; echo "$f"; }
cfg() { jq -r "$2 // empty" "$(conf_of "$1")"; }
dir_of() { # dir_of <name> [<thread>]: the state of the job's own thread, or of a thread its lines are routed to
  local d=$STATE/$1 f
  [[ -n ${2:-} && $2 != "$(cfg "$1" .thread)" ]] && d=$d/to/$2
  mkdir -p "$d"
  for f in inbox sent quiet; do [[ -e $d/$f ]] || : > "$d/$f"; done  # never touches them: sent's mtime is the delivery time
  echo "$d"
}
lock() { mkdir -p "$STATE/$1"; exec 8>"$STATE/$1/lock"; flock 8; }

# Read-only lookups in T3's DB. token <task>: the task's webhook token (the MCP only shows the webhook URL
# with T3 Connect). alive <thread>: exit 0 unless T3 deleted or archived it. root <thread>: the top-level
# thread a delegated one belongs to.
t3db() {
  python3 -I - "$T3_DB" "$@" <<'PY'
import json, sqlite3, sys
db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
cmd, arg = sys.argv[2], sys.argv[3]
if cmd == "token":
    row = db.execute("select schedule_json, webhook_token from scheduled_tasks where task_id = ?", (arg,)).fetchone()
    if row is None:
        sys.exit(f"no scheduled task {arg}")
    if json.loads(row[0]).get("type") != "webhook" or not row[1]:
        sys.exit("not a webhook task yet: update_scheduled_task with schedule {type: 'webhook'} first")
    print(row[1])
    sys.exit()
row = db.execute("""select archived_at, deleted_at, json_extract(payload_json, '$.lineage.rootThreadId'), title
                    from orchestration_v2_projection_threads where thread_id = ?""", (arg,)).fetchone()
if cmd == "alive":
    sys.exit(0 if row and not row[0] and not row[1] else 1)
if cmd == "title":
    print(row[3] if row else "(no such thread)")
else:
    print(row[2] if row and row[2] else arg)
PY
}

setup() {
  local name=${1:?usage: setup <name> (--task <id> | --thread <id> --prompt <text>) --script <path> --every <10min>}; shift
  local task="" thread="" prompt="" script="" every="" match="" timeout=900 hook=""
  while (($#)); do
    case $1 in
      --task) task=$2 ;;
      --thread) thread=$2 ;;
      --prompt) prompt=$2 ;;
      --script) script=$2 ;;
      --every) every=$2 ;;
      --match) match=$2 ;;
      --timeout) timeout=$2 ;;
      *) die "unknown option $1" ;;
    esac
    shift 2
  done
  [[ $name =~ ^[a-z0-9-]+$ ]] || die "name: lowercase letters, digits and dashes"
  [[ -n $script && -n $every ]] || die "--script and --every are required"
  [[ -n $task || -n $thread ]] && [[ -z $task || -z $thread ]] || die "one of --task or --thread"
  [[ -z $thread || -n $prompt ]] || die "--thread needs --prompt (the command the lines follow, e.g. '/<skill> tick')"
  [[ -x $script ]] || die "$script is not executable"
  [[ -z $task ]] || hook="/api/hooks/$(jq -rn --arg t "$task" '$t | @uri')/$(t3db token "$task")"
  [[ -z $thread ]] || t3db alive "$thread" || die "thread $thread is deleted, archived or unknown"

  mkdir -p "$CONF" "$STATE/$name" "$UNITS"
  rm -f "$STATE/$name/dead"
  (umask 077; jq -n --arg task "$task" --arg thread "$thread" --arg prompt "$prompt" --arg script "$script" \
    --arg match "$match" --argjson timeout "$timeout" --arg hook "$hook" \
    '{script: $script, match: $match, timeout: $timeout}
     + if $task != "" then {task: $task, hook: $hook} else {thread: $thread, prompt: $prompt} end' > "$CONF/$name.json")

  cat > "$UNITS/tick-wake-$name.service" <<EOF
[Unit]
Description=tick-wake $name: run $script, wake its T3 thread only when it prints something

[Service]
Type=oneshot
Environment=PATH=%h/.local/bin:%h/.fly/bin:%h/.local/share/fnm/aliases/default/bin:%h/.cargo/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=%h/.agents/skills/tick-wake/scripts/tick-wake.sh run $name
TimeoutStartSec=$((timeout + 120))
EOF
  cat > "$UNITS/tick-wake-$name.timer" <<EOF
[Unit]
Description=tick-wake $name every $every

[Timer]
OnActiveSec=1min
OnUnitInactiveSec=$every
AccuracySec=30s

[Install]
WantedBy=timers.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now "tick-wake-$name.timer"
  echo "tick-wake $name: $script every $every, first run in a minute"
}

run() {
  local name=${1:?usage: run <name>} dir=$STATE/$1 script match timeout code=0
  script=$(cfg "$name" .script); match=$(cfg "$name" .match); timeout=$(cfg "$name" .timeout)
  mkdir -p "$dir"
  timeout "${timeout:-900}" "$script" > "$dir/last.out" 2> "$dir/last.err" || code=$?
  local lines line to d
  lines=$(
    if [[ -n $match ]]; then grep -E -- "$match" "$dir/last.out" || true
    else grep -v '^[[:space:]]*$' "$dir/last.out" || true; fi
    # A broken tick would otherwise fail in silence.
    (( code == 0 )) || echo "TICK_FAILED exit=$code: $(tail -n 1 "$dir/last.err" | cut -c1-300)"
  )
  lock "$name"
  while IFS= read -r line; do
    to=""; [[ $line =~ ^@([^[:space:]]+)[[:space:]]+(.*)$ ]] && { to=${BASH_REMATCH[1]}; line=${BASH_REMATCH[2]}; }
    queue "$(dir_of "$name" "$to")" <<< "$line"
  done <<< "$lines"
  for d in "$dir"/to/*/; do [[ -d $d ]] && deliver "$name" "${d%/}"; done
  deliver "$name" "$(dir_of "$name")"
  # The timer unit fails, so a dead or stuck destination shows up in systemctl --user --failed.
  [[ ! -e $dir/dead && -z $(cat "$dir/stuck" "$dir"/to/*/stuck 2>/dev/null) ]] || exit 1
}

queue() { # queue <dir> < lines: append the lines not already queued, delivered or snoozed
  local dir=$1 line
  awk -F'\t' -v now="$(date +%s)" '$1 > now' "$dir/quiet" > "$dir/quiet.tmp" && mv "$dir/quiet.tmp" "$dir/quiet"
  while IFS= read -r line; do
    [[ -n $line ]] || continue
    grep -qxF -- "$line" "$dir/inbox" "$dir/sent" && continue
    cut -f2- "$dir/quiet" | grep -xF -- "$line" > /dev/null && continue
    printf '%s\n' "$line" >> "$dir/inbox"
  done
}

# send <name> <thread or empty> <file>: 0 delivered, 1 T3 unreachable (try again next run, why in send.err),
# 2 the thread or task is gone.
send() {
  local name=$1 to=${2:-$(cfg "$1" .thread)} file=$3 err=$STATE/$1/send.err origin code
  if [[ -n $to ]]; then
    t3db alive "$to" || return 2
    { printf '%s\n\n' "$(cfg "$name" .prompt)"; cat "$file"; } | "$T3" thread send "$to" - > /dev/null 2> "$err" && return 0
    [[ -s $err ]] || echo "$T3 thread send failed" > "$err"
    return 1
  fi
  origin=$(jq -r '.origin // empty' "$T3_RUNTIME" 2>/dev/null || true)
  [[ -n $origin ]] || { echo "no origin in $T3_RUNTIME" > "$err"; return 1; }
  code=$(curl -sS -m 20 -o /dev/null -w '%{http_code}' -H 'content-type: text/plain' \
    --data-binary @"$file" "$origin$(cfg "$name" .hook)" 2> "$err" || true)
  case $code in
    2??) return 0 ;;
    404|410) return 2 ;;
    *) [[ -s $err ]] || echo "webhook answered $code" > "$err"; return 1 ;;
  esac
}

deliver() { # deliver <name> <dir>: wake the dir's thread with its queued lines, unless it hasn't finished the previous ones
  local name=$1 dir=$2 to="" who="its thread" home rc=0
  home=$(dir_of "$name"); [[ $dir == "$home" ]] || { to=${dir##*/}; who=$to; }
  if [[ -s $dir/sent ]]; then
    # No `done` for an hour: the turn failed or the agent forgot. Deliver those lines again.
    (( $(date +%s) - $(stat -c %Y "$dir/sent") >= $(cfg "$name" '.stale_minutes // 60') * 60 )) || return 0
    cat "$dir/sent" "$dir/inbox" > "$dir/inbox.tmp" && mv "$dir/inbox.tmp" "$dir/inbox"
    : > "$dir/sent"
  fi
  [[ -s $dir/inbox ]] || return 0
  send "$name" "$to" "$dir/inbox" || rc=$?
  case $rc in
    0)
      mv "$dir/inbox" "$dir/sent"; touch "$dir/sent" "$dir/inbox"
      rm -f "$dir/failing" "$dir/stuck"
      [[ -n $to ]] || rm -f "$STATE/$name/dead"
      echo "woke $who with $(wc -l < "$dir/sent") line(s)" ;;
    1)
      # failing's mtime is the first failed send since the last delivery.
      [[ -e $dir/failing ]] || : > "$dir/failing"
      local since why
      since=$(stat -c %Y "$dir/failing"); why=$(tail -n 1 "$STATE/$name/send.err" | cut -c1-300)
      echo "T3 unreachable; $(wc -l < "$dir/inbox") line(s) for $who wait for the next tick: $why"
      if (( $(date +%s) - since >= 3600 )); then
        echo "nothing has reached $who since $(date -d "@$since" '+%F %T'). Check that T3 is up and" \
          "\`$T3 thread send\` works (last error: $why); the lines go out on the first run after that." > "$dir/stuck"
      fi ;;
    2)
      if [[ -n $to ]]; then
        # The thread these lines were routed to is gone: the job's own thread gets them, saying whose they were.
        sed "s/^/(thread $to is gone) /" "$dir/inbox" | queue "$home"
        rm -rf "$dir"
        deliver "$name" "$home"
      else
        echo "tick-wake $name: its $( [[ -n $(cfg "$name" .task) ]] && echo "task $(cfg "$name" .task) answers 404" || echo "thread $(cfg "$name" .thread) is deleted or archived");" \
          "$(wc -l < "$dir/inbox") line(s) are held. Re-create it from the thread that owns this job and run setup again;" \
          "never bind a shared tick to whichever thread you are in." > "$STATE/$name/dead"
        cat "$STATE/$name/dead" >&2
      fi ;;
  esac
}

done_() {
  local name=${1:?usage: done <name> [--snooze <30m|2h> [<prefix>]]...}; shift
  conf_of "$name" > /dev/null
  lock "$name"
  # The lines this thread was woken with: its own routed inbox, else the job's thread.
  local dir me=""
  [[ -n ${T3CODE_THREAD_ID:-} ]] && me=$(t3db root "$T3CODE_THREAD_ID")
  [[ -n $me && -d $STATE/$name/to/$me ]] || me=""
  dir=$(dir_of "$name" "$me")
  # Every --snooze goes in this one call: it empties sent, so a second `done` has nothing left to snooze.
  local -a secs=() prefixes=()
  while [[ ${1:-} == --snooze ]]; do
    [[ ${2:-} =~ ^([0-9]+)([mh])$ ]] || die "--snooze takes <n>m or <n>h"
    secs+=( $(( 10#${BASH_REMATCH[1]} * $([[ ${BASH_REMATCH[2]} == h ]] && echo 3600 || echo 60) )) )
    shift 2
    if [[ $# -gt 0 && $1 != --snooze ]]; then prefixes+=("$1"); shift; else prefixes+=(""); fi
  done
  [[ $# -eq 0 ]] || die "done: unexpected argument '$1' (usage: done <name> [--snooze <dur> [<prefix>]]...)"
  local i line n
  for i in "${!secs[@]}"; do
    n=0
    while IFS= read -r line; do
      [[ $line == "${prefixes[i]}"* ]] || continue
      printf '%s\t%s\n' "$(( $(date +%s) + secs[i] ))" "$line" >> "$dir/quiet"; n=$(( n + 1 ))
    done < "$dir/sent"
    (( n )) || echo "tick-wake: --snooze${prefixes[i]:+ '${prefixes[i]}'} snoozed nothing: no line this turn was woken with matches (after a first \`done\` there are none; repeat --snooze in one \`done\` instead)" >&2
  done
  : > "$dir/sent"
  # Lines that came in during this turn wake the thread again right after it.
  deliver "$name" "$dir"
}

last() {
  local dir=$STATE/${1:?usage: last <name>}
  cat "$dir/last.out"
  [[ -s $dir/last.err ]] && { echo "--- stderr"; cat "$dir/last.err"; }
  return 0
}

status() {
  local name dir at line d
  for name in ${1:-$(ls "$CONF" 2>/dev/null | sed -n 's/\.json$//p')}; do
    dir=$STATE/$name
    echo "== $name: $(cfg "$name" .script) -> $( [[ -n $(cfg "$name" .task) ]] && echo "task $(cfg "$name" .task)" || echo "thread $(cfg "$name" .thread)")"
    [[ -s $dir/dead ]] && sed 's/^/   DEAD: /' "$dir/dead"
    systemctl --user list-timers "tick-wake-$name.timer" --no-pager --no-legend | sed 's/^/   timer: /'
    [[ -f $dir/last.out ]] && echo "   last run: $(date -d "@$(stat -c %Y "$dir/last.out")" '+%F %T')"
    for d in "$dir" "$dir"/to/*; do
      [[ -f $d/inbox ]] || continue
      [[ $d == "$dir" ]] || echo "   -- routed to $(basename "$d") ($(t3db title "$(basename "$d")"))"
      [[ -s $d/stuck ]] && sed 's/^/   STUCK: /' "$d/stuck"
      [[ -s $d/inbox ]] && sed 's/^/   queued: /' "$d/inbox"
      [[ -s $d/sent ]] && sed "s/^/   delivered $(date -d "@$(stat -c %Y "$d/sent")" +%T), waiting for done: /" "$d/sent"
      while IFS=$'\t' read -r at line; do
        (( at > $(date +%s) )) && echo "   snoozed until $(date -d "@$at" '+%F %T'): $line"
      done < "$d/quiet"
    done
  done
  return 0
}

remove() {
  local name=${1:?usage: remove <name>}
  systemctl --user disable --now "tick-wake-$name.timer" 2>/dev/null || true
  rm -f "$UNITS/tick-wake-$name.service" "$UNITS/tick-wake-$name.timer" "$CONF/$name.json"
  systemctl --user daemon-reload
  echo "removed tick-wake $name (state kept in $STATE/$name)"
}

cmd=${1:-}; shift || true
case $cmd in
  setup|run|last|status|remove) "$cmd" "$@" ;;
  done) done_ "$@" ;;
  *) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
