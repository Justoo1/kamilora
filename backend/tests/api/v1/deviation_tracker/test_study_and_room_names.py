"""A deviation names its own study and room (Nii, 2026-10-17: "fix the read
only access error"). The deviation page used to ask Study Radar and Facility
for them, and someone who reports deviations without those apps' rights got
403 and a blank Study line."""

from tests.api.v1.document_management.conftest import make_study

from .conftest import auth_only


def test_a_reporter_sees_the_study_without_a_study_radar_right(
    client, db, seeded_company, seeded_config, dvt_reporter_headers
):
    study = make_study(db, seeded_company, number="S-DVT-1", title="Rat study")
    created = client.post(
        "/deviation_tracker/deviations",
        headers=auth_only(dvt_reporter_headers),
        json={
            "record_type": "deviation",
            "description": "Fixture deviation on a study.",
            "date_of_occurrence": "2026-01-01",
            "study_id": str(study.id),
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["study_label"] == "S-DVT-1"

    # The reporter holds no Study Radar group: asking it is refused...
    refused = client.get(
        f"/study_radar/studies/{study.id}", headers=auth_only(dvt_reporter_headers)
    )
    assert refused.status_code == 403
    # ...and the deviation says which study it is anyway.
    fetched = client.get(
        f"/deviation_tracker/deviations/{created.json()['id']}",
        headers=auth_only(dvt_reporter_headers),
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["study_label"] == "S-DVT-1"
    assert fetched.json()["room_name"] is None


def test_the_labels_fall_back_and_read_the_room():
    from api.v1.deviation_tracker.models import Deviation
    from api.v1.facility.models import Room
    from api.v1.study_radar.models import Study

    assert Deviation().study_label is None
    assert Deviation(study=Study(title="Untitled number")).study_label == (
        "Untitled number"
    )
    assert Deviation(room=Room(name="Necropsy 2")).room_name == "Necropsy 2"
