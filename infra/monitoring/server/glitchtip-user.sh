#!/usr/bin/env bash
# =============================================================================
#  glitchtip-user.sh — manage GlitchTip accounts from the monitoring server.
#
#  GlitchTip's own sign-up accepts any email address (Cloudflare Access only
#  checks who opens the page, not what is typed into the form), so sign-up
#  stays closed and an owner adds people here instead. Only addresses on
#  GLITCHTIP_EMAIL_DOMAIN (default example.org) are accepted.
#
#  Usage (on the monitoring server, from this directory):
#    ./glitchtip-user.sh add <email> [member|admin|manager|owner]
#    ./glitchtip-user.sh remove <email>
#    ./glitchtip-user.sh list
#    ./glitchtip-user.sh delete-org <slug>     # an organization with no projects
#
#  "add" creates the account (or updates the role of an existing one), puts it
#  in the main organization (the first one created) and every team in it. The
#  person then opens GlitchTip, clicks "Forgot password" and sets their own
#  password from the email they receive; nobody else ever knows it.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"

CONTAINER=monitor-glitchtip
domain="${GLITCHTIP_EMAIL_DOMAIN:-}"
if [[ -z "$domain" && -f .env ]]; then
  domain="$({ grep -E '^GLITCHTIP_EMAIL_DOMAIN=' .env || true; } | tail -n 1 | cut -d= -f2-)"
fi
domain="${domain:-example.org}"

usage() { sed -n '11,15p' "$0" | sed 's/^#  //' >&2; exit 1; }

action="${1:-}"
email="$(printf '%s' "${2:-}" | tr '[:upper:]' '[:lower:]' | xargs)"
role="$(printf '%s' "${3:-member}" | tr '[:upper:]' '[:lower:]')"

case "$action" in
  add)
    [[ -n "$email" ]] || usage
    if [[ "$email" != *@"$domain" ]]; then
      echo "ERROR: only @$domain addresses can have a GlitchTip account (got '$email')." >&2
      exit 1
    fi
    [[ "$role" =~ ^(member|admin|manager|owner)$ ]] || { echo "ERROR: role must be member, admin, manager or owner." >&2; exit 1; }
    ;;
  remove) [[ -n "$email" ]] || usage ;;
  delete-org) [[ -n "${2:-}" ]] || usage ;;
  list) ;;
  *) usage ;;
esac

docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null | grep -q true \
  || { echo "ERROR: $CONTAINER is not running (docker compose --env-file .env up -d)." >&2; exit 1; }

# The Django shell prints start-up warnings on stderr; our own lines start
# with "| " (results) or "! " (refusals) on stdout.
output="$(docker exec -i \
  -e GT_ACTION="$action" -e GT_EMAIL="$email" -e GT_ROLE="$role" -e GT_ORG_SLUG="${2:-}" \
  "$CONTAINER" ./manage.py shell 2>/tmp/glitchtip-user.err <<'PY'
import os, secrets
from django.db import transaction
from allauth.account.models import EmailAddress
from apps.organizations_ext.models import (
    Organization, OrganizationOwner, OrganizationUser, OrganizationUserRole,
)
from apps.projects.models import Project
from apps.teams.models import Team
from apps.users.models import User

ROLES = {
    "member": OrganizationUserRole.MEMBER, "admin": OrganizationUserRole.ADMIN,
    "manager": OrganizationUserRole.MANAGER, "owner": OrganizationUserRole.OWNER,
}
action, email = os.environ["GT_ACTION"], os.environ["GT_EMAIL"]


def say(line):
    print("| " + line)


def refuse(line):
    print("! " + line)
    raise SystemExit(0)


main_org = Organization.objects.order_by("id").first()

if action == "add":
    if main_org is None:
        refuse("No organization yet: sign in to GlitchTip once and create it first.")
    with transaction.atomic():
        user = User.objects.filter(email__iexact=email).first()
        created = user is None
        if created:
            # A random password nobody knows: the person sets their own via
            # "Forgot password".
            user = User.objects.create_user(email=email, password=secrets.token_urlsafe(32))
        EmailAddress.objects.update_or_create(
            user=user, email=email, defaults={"verified": True, "primary": True}
        )
        member = OrganizationUser.objects.filter(organization=main_org, user=user).first()
        if member is None:
            member = main_org.add_user(user, role=ROLES[os.environ["GT_ROLE"]])
        else:
            member.role = ROLES[os.environ["GT_ROLE"]]
            member.save(update_fields=["role"])
        teams = list(Team.objects.filter(organization=main_org))
        for team in teams:
            team.members.add(member)
    say(f"{'Created' if created else 'Updated'} {email}: {member.get_role_display()} of "
        f"'{main_org.name}', teams: {', '.join(t.slug for t in teams) or 'none'}")

elif action == "remove":
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        refuse(f"No account for {email}.")
    # GlitchTip will not leave an organization without members: an organization
    # this account is alone in goes with it (if it holds no projects).
    alone_in = []
    for m in OrganizationUser.objects.filter(user=user).select_related("organization"):
        org = m.organization
        others = OrganizationUser.objects.filter(organization=org).exclude(user=user)
        if not others.exists():
            if Project.objects.filter(organization=org).exists():
                refuse(f"{email} is the only member of '{org.name}', which has projects: "
                       "delete them in GlitchTip first.")
            alone_in.append(org)
        elif OrganizationOwner.objects.filter(organization=org, organization_user=m).exists():
            refuse(f"{email} is the primary owner of '{org.name}', which has other "
                   "members: make someone else the owner in GlitchTip first.")
    with transaction.atomic():
        for org in alone_in:
            org.delete()
        user.delete()
    gone = f" and its own organization(s): {', '.join(o.name for o in alone_in)}" if alone_in else ""
    say(f"Removed {email}{gone}.")

elif action == "list":
    for org in Organization.objects.order_by("id"):
        projects = Project.objects.filter(organization=org).count()
        tag = "  (main)" if org == main_org else ""
        say(f"{org.name} [{org.slug}]{tag}: {projects} project(s)")
        for m in OrganizationUser.objects.filter(organization=org).select_related("user"):
            say(f"    {m.user.email if m.user else m.email}  {m.get_role_display()}")
    orphans = User.objects.filter(organizations_ext_organizationuser__isnull=True)
    for u in orphans:
        say(f"No organization: {u.email}")

elif action == "delete-org":
    org = Organization.objects.filter(slug=os.environ["GT_ORG_SLUG"]).first()
    if org is None:
        refuse(f"No organization '{os.environ['GT_ORG_SLUG']}'.")
    if org == main_org:
        refuse("That is the main organization; it is never deleted from here.")
    if Project.objects.filter(organization=org).exists():
        refuse(f"'{org.name}' has projects; delete them in GlitchTip first.")
    name = org.name
    org.delete()
    say(f"Deleted organization '{name}'.")
PY
)" || true

if grep -q '^! ' <<<"$output"; then
  grep '^! ' <<<"$output" | sed 's/^! /ERROR: /' >&2
  exit 1
fi
if ! grep -q '^| ' <<<"$output"; then
  echo "ERROR: GlitchTip did not answer as expected. Its last error:" >&2
  grep -E 'Error|error' /tmp/glitchtip-user.err | tail -n 2 >&2 || true
  exit 1
fi
grep '^| ' <<<"$output" | sed 's/^| //'

if [[ "$action" == "add" ]]; then
  url="$({ grep -E '^GLITCHTIP_URL=' .env || true; } | cut -d= -f2-)"
  echo
  echo "Next: they open ${url:-GlitchTip}, click \"Forgot password\", enter $email,"
  echo "and set their own password from the email. Then they sign in."
fi
