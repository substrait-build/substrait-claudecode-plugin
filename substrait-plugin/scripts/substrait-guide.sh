#!/usr/bin/env bash
# Fetch the guide to building an app into this project's .substrait/guide/: the deploy
# contract and the starter files for the installation's cloud, with the organisation's own
# rules.
#
#   substrait-guide.sh [--profile NAME]
#
# WHICH organisation is settled first (`substrait-link.sh for-project`) and recorded as the
# folder's login: nothing is fetched on a guess. Exit 4 = the person has to say which; the
# choices are printed, and --profile NAME passes the answer.
#
# Always asks the installation: a rule an admin changed is in the next fetch. A copy already
# there is replaced whole, or — when the installation cannot be reached — kept only if it is
# the same organisation's, and said to be an earlier one.
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
# shellcheck source=substrait-common.sh
. "$DIR/substrait-common.sh"

GUIDE=".substrait/guide"

want=""
case "${1:-}" in
  "") ;;
  --profile) want="${2:-}"; [ -n "$want" ] || { echo "Error: --profile needs a name." >&2; exit 1; } ;;
  *) echo "Error: unknown argument: $1" >&2; exit 1 ;;
esac

# Work in the project's root: a deploy leaves `.substrait/` out there and nowhere deeper, and
# the login the project is pinned to is found there. The nearest folder up that is an app
# (linked, or with a manifest), never past the repository or into the home folder, whose
# .substrait/ is the machine's own. A folder up that only has a login recorded is no app's
# root: it says nothing about a new one started below it.
if [ "$PWD" -ef "$HOME" ]; then
  echo "Error: the home folder is not a project. Run this in the project's own folder." >&2
  exit 1
fi
root="$PWD"
while [ "$root" != / ] && [ -n "$root" ] && [ "$root" != "$HOME" ]; do
  if [ -f "$root/substrait.yaml" ] \
     || grep -Eq '"(slug|token)"[[:space:]]*:' "$root/.substrait/config.json" 2>/dev/null; then
    cd "$root" || exit 1
    break
  fi
  [ -e "$root/.git" ] && break
  root="$(dirname "$root")"
done
if [ ! -f substrait.yaml ] && [ ! -f .substrait/config.json ]; then
  case "$(basename "$PWD")" in
    backend|frontend|cicd)
      echo "Error: $PWD is a part of an app, not its root. Run this in the project's root folder." >&2
      exit 1 ;;
  esac
fi

# The guide is a person's in an organisation: an app's deploy token cannot read it.
export SUBSTRAIT_REQUIRE_ACCOUNT=1

# drop_other — a copy fetched as somebody else's member must never be read for this one. A
# login that does not say its organisation keeps none.
drop_other() {
  [ -d "$GUIDE" ] || return 0
  substrait_guide_is_ours && return 0
  rm -rf "$GUIDE"
}

fail() {
  echo "Error: $*" >&2
  drop_other
  [ -f "$GUIDE/SKILL.md" ] && echo "An EARLIER copy of this organisation's guide is still in $PWD/$GUIDE/. Its rules may have changed since." >&2
  exit 1
}

bash "$DIR/substrait-link.sh" for-project ${want:+"$want"}; rc=$?
case "$rc" in
  0) ;;
  # Nobody has said whose guide belongs here, so one that is here may be the wrong one.
  2|4) rm -rf "$GUIDE"; exit "$rc" ;;
  *) fail "no guide was fetched." ;;
esac
if [ -n "$want" ]; then                       # the person's answer, over the environment
  export SUBSTRAIT_PROFILE="$want"
  unset SUBSTRAIT_TOKEN SUBSTRAIT_ORG SUBSTRAIT_PORTAL_URL
fi

tgz="$(mktemp)" || exit 1
new=""
trap 'rm -rf "$tgz" ${new:+"$new"}' EXIT

SUBSTRAIT_BODY_TO="$tgz"
substrait_call GET /api/guide/bundle; rc=$?
unset SUBSTRAIT_BODY_TO
if [ "$rc" -eq 2 ]; then drop_other; exit 2; fi       # not signed in: already said
[ "$rc" -eq 0 ] || fail "the installation could not be reached ($(substrait_portal_url))."
case "${SUBSTRAIT_STATUS:-}" in
  200) ;;
  401) fail "the login is no longer accepted — run /substrait:login." ;;
  404) fail "this installation does not serve the guide yet. Its operator has to update it." ;;
  *)   why="$(printf '%s' "$SUBSTRAIT_BODY" | _json_field detail 2>/dev/null)" || why=""
       fail "the guide could not be fetched (HTTP ${SUBSTRAIT_STATUS:-?})${why:+: $why}" ;;
esac

mkdir -p .substrait
if ! grep -qx '.substrait/' .gitignore 2>/dev/null; then
  [ -s .gitignore ] && printf '\n' >> .gitignore
  printf '# Substrait CLI link state\n.substrait/\n' >> .gitignore
fi
new="$(mktemp -d .substrait/guide.XXXXXX)" || exit 1
tar -xzf "$tgz" -C "$new" 2>/dev/null && [ -f "$new/SKILL.md" ] \
  || fail "the installation's answer was not a guide."
substrait_guide_owner > "$new/.from" || : > "$new/.from"
rm -rf "$GUIDE"
mv "$new" "$GUIDE" || fail "$GUIDE could not be written."
new=""

org="$(substrait_org 2>/dev/null)" || org=""
echo "Fetched the guide of ${org:-your organisation} on $(substrait_portal_url) into $PWD/$GUIDE/."
echo "Read $GUIDE/SKILL.md, then $GUIDE/reference/organisation-rules.md, and follow both."
