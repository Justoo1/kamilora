"""Linked groups: a group in one module that brings a group in another.

An animal's health records are entered in Veterinary Care and are read-only
on the test system's page, so somebody granted Test System User cannot do the
job without Veterinary User. The link makes that one grant, not two an
administrator has to remember (Nii, 2026-11-18). The rules under test:

- granting the first group brings the second, marked `linked:<module>`;
- the linked group brings its own module's companions;
- removing the first takes the second away again;
- a linked group taken off by hand stays off, and one granted by hand is
  never pruned;
- a Test System Super User gets Veterinary Manager, which countersigns;
- nothing wider than what is declared is handed out, and links never chain;
- the startup backfill catches up everyone already holding the first group.
"""

import pytest

from api.v1.security_groups.services import backfill_companion_group_memberships
from core.permissions import (
    collect_app_permissions,
    collect_group_links,
    validate_group_links,
)

from .test_companion_groups import (
    add_groups,
    group,
    make_user,
    memberships,
    opt_outs,
    remove_groups,
    set_groups,
)

VET_USER = ("veterinary", "User")
VET_MANAGER = ("veterinary", "Manager")
LINKED = "linked:veterinary"


@pytest.fixture
def user(client, db, seeded_company):
    return make_user(client, db, seeded_company.id)


@pytest.fixture
def tms_user(db):
    return group(db, "test_management", "Test System User")


@pytest.fixture
def tms_super_user(db):
    return group(db, "test_management", "Test System Super User")


@pytest.fixture
def vet_user(db):
    return group(db, *VET_USER)


class TestDeclarations:
    def test_every_declaration_is_valid(self):
        links = collect_group_links()
        validate_group_links(collect_app_permissions(), links)
        assert set(links["veterinary"]) == {
            (("test_management", "Test System User"), VET_USER),
            (("test_management", "Test System Super User"), VET_MANAGER),
        }

    def test_a_link_to_an_unknown_group_is_refused(self):
        with pytest.raises(ValueError, match="not a declared group"):
            validate_group_links(
                collect_app_permissions(),
                {"veterinary": [(("test_management", "No Such Group"), VET_USER)]},
            )

    def test_a_module_links_only_to_its_own_groups(self):
        """No module hands out another module's working rights."""
        with pytest.raises(ValueError, match="links only to its own groups"):
            validate_group_links(
                collect_app_permissions(),
                {
                    "veterinary": [
                        (
                            ("test_management", "Test System User"),
                            ("test_management", "Test System Super User"),
                        )
                    ]
                },
            )


class TestTheLink:
    def test_test_system_user_brings_veterinary_user(
        self, client, db, admin_auth_headers, user, tms_user
    ):
        resp = add_groups(client, admin_auth_headers, user, tms_user)
        assert resp.status_code == 200, resp.text

        held = memberships(db, user)
        assert held[("test_management", "Test System User")] is None
        assert held[VET_USER] == LINKED
        # Veterinary User and nothing wider: the clinical tiers stay a choice.
        assert ("veterinary", "Veterinarian") not in held
        assert ("veterinary", "Manager") not in held

    def test_the_linked_group_opens_its_own_module(
        self, client, db, admin_auth_headers, user, tms_user
    ):
        """A case hangs off a room and a study: Veterinary Care's companions
        come with a linked Veterinary User as they do with a granted one."""
        add_groups(client, admin_auth_headers, user, tms_user)
        held = memberships(db, user)
        assert held[("facility", "Facility User")] == "companion:veterinary"
        assert held[("study_radar", "Guest")] == "companion:veterinary"

    def test_a_viewer_gets_nothing(self, client, db, admin_auth_headers, user):
        """Reading the colony is not recording on it."""
        add_groups(
            client,
            admin_auth_headers,
            user,
            group(db, "test_management", "Test System Viewer"),
        )
        assert VET_USER not in memberships(db, user)

    def test_removing_test_system_user_takes_veterinary_user_away(
        self, client, db, admin_auth_headers, user, tms_user
    ):
        add_groups(client, admin_auth_headers, user, tms_user)
        resp = remove_groups(client, admin_auth_headers, user, tms_user)
        assert resp.status_code == 200, resp.text

        held = memberships(db, user)
        assert VET_USER not in held
        assert ("facility", "Facility User") not in held
        # Pruned because nothing brings it any more, not taken off by hand.
        assert opt_outs(db, user) == set()

    def test_the_super_user_is_the_veterinary_manager(
        self, client, db, admin_auth_headers, user, tms_super_user
    ):
        """What the Super User could do to an animal's records on the test
        system's page (delete a line, countersign a physical exam) is the
        Veterinary Manager's there now, and comes with the same grant: no
        second step before an exam can be countersigned (Nii, 2026-11-18)."""
        add_groups(client, admin_auth_headers, user, tms_super_user)
        held = memberships(db, user)
        assert held[VET_MANAGER] == LINKED
        manager = group(db, *VET_MANAGER)
        assert {"record", "treat", "delete"} <= set(manager.permissions.split(","))
        # Veterinarian is linked from nothing: an administrator's choice.
        assert ("veterinary", "Veterinarian") not in held

    def test_each_group_brings_its_own(
        self, client, db, admin_auth_headers, user, tms_user, tms_super_user
    ):
        add_groups(client, admin_auth_headers, user, tms_user, tms_super_user)
        held = memberships(db, user)
        assert held[VET_USER] == LINKED and held[VET_MANAGER] == LINKED

        remove_groups(client, admin_auth_headers, user, tms_super_user)
        held = memberships(db, user)
        assert held[VET_USER] == LINKED
        assert VET_MANAGER not in held

    def test_veterinary_user_taken_off_by_hand_stays_off(
        self, client, db, admin_auth_headers, user, tms_user, vet_user
    ):
        add_groups(client, admin_auth_headers, user, tms_user)
        resp = remove_groups(client, admin_auth_headers, user, vet_user)
        assert resp.status_code == 200, resp.text
        assert VET_USER not in memberships(db, user)
        assert vet_user.id in opt_outs(db, user)

        # Neither the startup backfill nor another grant brings it back.
        backfill_companion_group_memberships(db)
        add_groups(
            client,
            admin_auth_headers,
            user,
            group(db, "test_management", "Test System Archivist"),
        )
        assert VET_USER not in memberships(db, user)

        # Granted again by hand, it is the administrator's own.
        add_groups(client, admin_auth_headers, user, vet_user)
        assert memberships(db, user)[VET_USER] is None

    def test_veterinary_user_granted_by_hand_is_never_pruned(
        self, client, db, admin_auth_headers, user, tms_user, vet_user
    ):
        add_groups(client, admin_auth_headers, user, tms_user)
        # Held as a linked group, then granted by hand: the hand grant wins.
        add_groups(client, admin_auth_headers, user, vet_user)
        assert memberships(db, user)[VET_USER] is None

        remove_groups(client, admin_auth_headers, user, tms_user)
        assert memberships(db, user)[VET_USER] is None

    def test_replacing_a_users_groups_keeps_the_link_in_step(
        self, client, db, admin_auth_headers, user, tms_user
    ):
        resp = set_groups(client, admin_auth_headers, user, [tms_user])
        assert resp.status_code == 200, resp.text
        assert memberships(db, user)[VET_USER] == LINKED

        resp = set_groups(client, admin_auth_headers, user, [])
        assert resp.status_code == 200, resp.text
        assert VET_USER not in memberships(db, user)


class TestBackfill:
    def test_everyone_already_recording_is_caught_up_at_startup(
        self, client, db, seeded_company, tms_user
    ):
        """The people who held Test System User before the link existed: the
        first start after the deploy gives them Veterinary User, with no
        migration and nobody having to remember them."""
        from api.v1.security_groups.models import UserGroup

        before = make_user(client, db, seeded_company.id)
        # As an administrator granted it long ago: a plain row, no sync run.
        db.add(UserGroup(user_id=before.id, group_id=tms_user.id))
        db.commit()
        assert VET_USER not in memberships(db, before)

        backfill_companion_group_memberships(db)
        assert memberships(db, before)[VET_USER] == LINKED

        # And a second start changes nothing.
        users_changed, added, removed = backfill_companion_group_memberships(db)
        assert (users_changed, added, removed) == (0, 0, 0)

    def test_a_linked_recorder_can_record(
        self, client, db, admin_auth_headers, seeded_company, user, tms_user
    ):
        from api.v1.hr.models import Species
        from api.v1.test_management.models import TestSystem

        from .test_companion_groups import login

        species = Species(company_id=seeded_company.id, name="Link test beagle")
        db.add(species)
        db.flush()
        animal = TestSystem(
            company_id=seeded_company.id, name="LINK-1", species_id=species.id
        )
        db.add(animal)
        db.commit()

        add_groups(client, admin_auth_headers, user, tms_user)
        response = client.post(
            f"/veterinary/animals/{animal.id}/records/wormings",
            headers=login(client, user),
            json={"wormed_on": "2026-09-01"},
        )
        assert response.status_code == 201, response.text
