#!/bin/bash
# watch_route.sh LOG SES TAG [STALL_MIN]
#
# Watches one Freerouting run and prints a line for each thing worth
# acting on, so it can run under Claude Code's Monitor tool (every printed
# line wakes the session). Exits on the first terminal state:
#   DONE     the routes file is written: import it and check it
#   ENDED    the run exited without routes (killed, timed out, crashed)
#   DEAD     no router process and no exit line from its wrapper
#   STALLED  the best unrouted count has not improved for STALL_MIN minutes
# Each terminal line ends with an ACTION naming the section of
# ROUTING_PLAYBOOK.md (beside this file) to follow next.
#
# The run must be started as `... > LOG 2>&1; echo "EXIT $?" >> LOG`, so
# the EXIT line marks its end. The router is found by process name
# (ps -C java), never by a -f pattern, which can match this shell itself.
LOG=$1; SES=$2; TAG=${3:-run}; STALL_MIN=${4:-15}
start=$(date +%s); best=999; best_t=$start; last_report=0; trend=""
while true; do
  now=$(date +%s); mins=$(( (now - start) / 60 ))
  pass=$(grep -oE 'pass #[0-9]+' "$LOG" 2>/dev/null | tail -1)
  # passes that complete everything print no "(N unrouted)": count them as 0
  k=$(grep -oE 'pass #[0-9]+ on board .* score of [0-9.]+( \([0-9]+ unrouted\))?' "$LOG" 2>/dev/null \
      | sed -E 's/.*\(([0-9]+) unrouted\)$/\1/; t; s/.*/0/' | sort -n | head -1)
  if [ -n "$k" ] && [ "$k" -lt "$best" ]; then best=$k; best_t=$now; fi
  if grep -q '^EXIT' "$LOG" 2>/dev/null; then
    if [ -s "$SES" ]; then
      echo "DONE ($TAG): routes written at $pass after $mins min; trend of best unrouted every 5 min: $trend $best. ACTION: playbook 'Done'"
    else
      echo "ENDED ($TAG): $(grep '^EXIT' "$LOG") with no routes, at $pass, best $best unrouted; trend: $trend. ACTION: playbook 'No routes'"
    fi
    exit 0
  fi
  # Freerouting 1.9.0 is a window app at heart, and its README does not say
  # it exits after saving: a routes file unchanged for 2 minutes is done.
  if [ -s "$SES" ] && [ $((now - $(stat -c %Y "$SES"))) -ge 120 ]; then
    echo "DONE ($TAG): routes written at $pass after $mins min, router still running (stop it); trend of best unrouted every 5 min: $trend $best. ACTION: playbook 'Done'"
    exit 0
  fi
  if ! ps -C java -o pid= >/dev/null 2>&1; then
    sleep 10
    grep -q '^EXIT' "$LOG" 2>/dev/null && continue
    echo "DEAD ($TAG): no router process and no exit line, at $pass, best $best unrouted; trend: $trend. ACTION: playbook 'No routes'"
    exit 0
  fi
  if [ $((now - best_t)) -ge $((STALL_MIN * 60)) ]; then
    echo "STALLED ($TAG): best $best unrouted, none better for $STALL_MIN min, now at $pass after $mins min; trend: $trend. ACTION: playbook 'Stalled'"
    exit 0
  fi
  if [ $((now - last_report)) -ge 300 ]; then
    trend="$trend $best"
    echo "progress ($TAG): $pass, best $best unrouted, $mins min"
    last_report=$now
  fi
  sleep 60
done
