#!/usr/bin/env bash
#
# Move this repo off github.gatech.edu to another GitHub (docs/github-move.md).
#
#     scripts/github_move.sh copy   NEW_URL   # gatech's branches and tags into NEW_URL, then compare
#     scripts/github_move.sh switch NEW_URL   # this clone's origin becomes NEW_URL
#
# NEW_URL is the new repo's SSH address, git@github.com:OWNER/REPO.git. Make
# that repo EMPTY first: no README, no licence, no .gitignore.
#
# copy reads gatech into a temporary bare clone and pushes its branches and
# tags from there, never with --force. It runs from any computer that can read
# gatech and write the new repo, and it can be run again: a re-run copies only
# what gatech gained since, and leaves a branch the new repo has moved past
# alone. Before pushing anything it refuses if any branch or tag differs in a
# way a plain push cannot settle (a new repo made with a README is one). It
# ends COPIED only once every branch and tag of gatech is in the new repo, at
# the same commit or behind a later one. The gatech address is origin's, or the
# remote 'gatech' once switch has run, or OLD_URL=... if given.
#
# switch changes no commit and no file. It keeps the old address as the remote
# 'gatech', points origin at NEW_URL, fetches, and lists every local branch
# with commits the new origin does not have. It needs no access to gatech.
# The worktrees under ~/arm_ws_branches share this clone's remotes, so they
# move with it. It pushes nothing: `git push` afterwards, as usual.

set -uo pipefail

usage() { sed -n '5,6p' "$0" | sed 's/^# *//' >&2; exit 2; }
die() { printf '\n%s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }
is_gatech() { [[ $1 == *github.gatech.edu* ]]; }

[ $# -eq 2 ] || usage
mode=$1
new=$2
case $mode in copy|switch) ;; *) usage ;; esac

here=$(cd "$(dirname "$0")/.." && pwd)
g() { git -C "$here" "$@"; }
g rev-parse --git-dir >/dev/null 2>&1 || die "$here is not a git clone."
is_gatech "$new" && die "$new is gatech's own address: give the NEW repo's."

origin=$(g remote get-url origin 2>/dev/null || true)
old=${OLD_URL:-$(g remote get-url gatech 2>/dev/null || true)}
if [ -z "$old" ] && is_gatech "$origin"; then old=$origin; fi
no_new="Could not read $new. Does the repo exist, and does this computer's key reach it? (ssh -T git@github.com)"

copy() {
  [ -n "$old" ] || die "No gatech address: origin is '$origin' and there is no remote 'gatech'. Give it as OLD_URL=... $0 copy $new"
  [ "$old" != "$new" ] || die "The old and new addresses are the same: $new"
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  local b="$tmp/old.git"
  say "Reading gatech: $old"
  git clone --bare --quiet "$old" "$b" || die "Could not read gatech ($old)."
  say "Reading the new repo: $new"
  declare -A G N
  local sha ref
  while read -r sha ref; do G[$ref]=$sha; done \
    < <(git -C "$b" for-each-ref --format='%(objectname) %(refname)' refs/heads refs/tags)
  [ ${#G[@]} -gt 0 ] || die "gatech has no branches: nothing to copy."

  read_new() {
    git -C "$b" for-each-ref --format='delete %(refname)' refs/new | git -C "$b" update-ref --stdin
    git -C "$b" fetch --quiet --no-tags "$new" '+refs/heads/*:refs/new/heads/*' '+refs/tags/*:refs/new/tags/*' \
      || die "$no_new"
    N=()
    while read -r sha ref; do N[refs/${ref#refs/new/}]=$sha; done \
      < <(git -C "$b" for-each-ref --format='%(objectname) %(refname)' refs/new)
  }
  state() {  # how the new repo's $1 stands to gatech's
    local o=${G[$1]} n=${N[$1]:-}
    if [ -z "$n" ]; then echo missing
    elif [ "$o" = "$n" ]; then echo same
    elif [[ $1 == refs/tags/* ]]; then echo retagged
    elif git -C "$b" merge-base --is-ancestor "$o" "$n"; then echo ahead
    elif git -C "$b" merge-base --is-ancestor "$n" "$o"; then echo behind
    elif git -C "$b" merge-base "$o" "$n" >/dev/null; then echo diverged
    else echo unrelated; fi
  }
  words() {
    case $1 in
      missing) echo "not there yet: will copy" ;;
      behind) echo "behind gatech: will copy (a fast-forward)" ;;
      same) echo "already there" ;;
      ahead) echo "already there, and the new repo has more on it since" ;;
      diverged) echo "DIFFERS: each side has commits the other lacks" ;;
      retagged) echo "DIFFERS: the new repo has a tag of this name on another commit" ;;
      unrelated) echo "UNRELATED HISTORY: was the new repo made with a README? Delete it and make it again, empty" ;;
    esac
  }
  local refs
  refs=$(printf '%s\n' "${!G[@]}" | sort)

  read_new
  local bad=0 todo=() s
  say ""
  for ref in $refs; do
    s=$(state "$ref")
    say "  ${ref#refs/}: $(words "$s")"
    case $s in
      missing|behind) todo+=("$ref") ;;
      diverged|retagged|unrelated) bad=1 ;;
    esac
  done
  [ $bad -eq 0 ] || die "NOT COPIED: nothing was pushed. Sort out the branches above first."

  if [ ${#todo[@]} -gt 0 ]; then
    say ""
    local first=() rest=()
    for ref in "${todo[@]}"; do
      if [ "$ref" = refs/heads/main ]; then first+=("$ref:$ref"); else rest+=("$ref:$ref"); fi
    done
    # main alone first, so an empty repo that takes its default branch from
    # the first push takes main. GitHub's behaviour, not tried here: look at
    # the new repo's default branch afterwards (docs/github-move.md s2).
    [ ${#first[@]} -eq 0 ] || git -C "$b" push "$new" "${first[@]}" || die "NOT COPIED: the push of main failed."
    [ ${#rest[@]} -eq 0 ] || git -C "$b" push "$new" "${rest[@]}" || die "NOT COPIED: a push failed."
  fi

  read_new
  bad=0
  for ref in $refs; do
    s=$(state "$ref")
    case $s in same|ahead) ;; *) bad=1; say "  ${ref#refs/}: $(words "$s")" ;; esac
  done
  [ $bad -eq 0 ] || die "NOT COPIED: the branches above are not in the new repo."
  say ""
  say "COPIED: all ${#G[@]} of gatech's branches and tags are in $new."
}

switch() {
  local heads
  heads=$(g ls-remote "$new" refs/heads/main) || die "$no_new"
  [ -n "$heads" ] || die "$new has no main yet: run '$0 copy $new' first, on a computer that can read gatech."
  if [ "$origin" = "$new" ]; then
    say "origin is already $new"
  elif is_gatech "$origin"; then
    local kept
    kept=$(g remote get-url gatech 2>/dev/null || true)
    if [ -z "$kept" ]; then
      g remote add gatech "$origin" || die "Could not add the remote 'gatech'."
    elif [ "$kept" != "$origin" ]; then
      die "The remote 'gatech' already names $kept, not origin's $origin. Nothing changed."
    fi
    g remote set-url origin "$new" || die "Could not change origin."
    say "origin: $origin -> $new"
    say "(the old address is kept as the remote 'gatech')"
  else
    die "origin is $origin, which is not gatech: not changed. If it should be: git remote set-url origin $new"
  fi
  g fetch --prune --quiet origin || die "Could not fetch from $new."
  say ""
  local b n waiting=0
  for b in $(g for-each-ref --format='%(refname:short)' refs/heads); do
    n=$(g rev-list --count "refs/heads/$b" --not --remotes=origin)
    if [ "$n" -gt 0 ]; then
      waiting=1
      say "  $b: $n commit(s) the new origin does not have"
    fi
  done
  if [ $waiting -eq 0 ]; then say "  every local branch is on the new origin"; fi
  say ""
  say "SWITCHED: origin is $new."
  if [ $waiting -eq 1 ]; then say "Push the branches above that are wanted: git push (main), git push -u origin <branch> (the rest)."; fi
}

$mode
