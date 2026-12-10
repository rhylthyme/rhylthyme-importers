"""Zwift workouts: ``.zwo`` files become fitness programs, one step per element."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from rhylthyme_importers.base import ImporterRegistry
from rhylthyme_importers.zwift import ZwiftImporter

from conftest import FIXTURES, assert_program_shape

SCHEMA = (
    Path(__file__).resolve().parents[2]
    / "rhylthyme-spec"
    / "src"
    / "rhylthyme_spec"
    / "schemas"
    / "program_schema_0.3.0-alpha.json"
)
EXAMPLE = FIXTURES / "zwift" / "threshold-ladder.zwo"


@pytest.fixture
def importer():
    return ZwiftImporter(allow_local_files=True)


def program_seconds(program):
    return sum(step["duration"]["seconds"] for t in program["tracks"] for step in t["steps"])


def steps(program):
    return [step for t in program["tracks"] for step in t["steps"]]


def assert_valid(program, tmp_path):
    assert_program_shape(program)
    if not SCHEMA.exists():
        pytest.skip("rhylthyme-spec is not checked out next to this repo")
    import json

    from rhylthyme import validate_program_file

    path = tmp_path / "program.json"
    path.write_text(json.dumps(program))
    assert validate_program_file(str(path), schema_file=str(SCHEMA))


class TestTheExample:
    """tests/fixtures/zwift/threshold-ladder.zwo, the file in the README section."""

    def test_every_element_becomes_a_step_in_order(self, importer, tmp_path):
        result = importer.import_from_url(str(EXAMPLE))
        assert result.success, result.error
        program = result.program
        assert program["name"] == "Threshold ladder"
        assert program["environmentType"] == "fitness"
        assert [t["name"] for t in program["tracks"]] == ["Workout"]
        assert [step["metadata"]["zwift"]["element"] for step in steps(program)] == [
            "Warmup",
            "SteadyState",
            "Ramp",
            "IntervalsT",
            "MaxEffort",
            "FreeRide",
            "Cooldown",
        ]
        assert [step["stepId"] for step in steps(program)] == [
            "warmup-1",
            "steady-state-2",
            "ramp-3",
            "intervals-t-4",
            "max-effort-5",
            "free-ride-6",
            "cooldown-7",
        ]
        assert_valid(program, tmp_path)

    def test_the_total_duration_is_the_elements_added_up(self, importer):
        program = importer.import_from_url(str(EXAMPLE)).program
        # 600 + 300 + 240 + 4 × (60 + 90) + 30 + 180 + 300
        assert program_seconds(program) == 600 + 300 + 240 + 600 + 30 + 180 + 300
        assert program["metadata"]["zwift"]["totalSeconds"] == 2250

    def test_intervals_are_one_step_of_the_whole_set(self, importer):
        program = importer.import_from_url(str(EXAMPLE)).program
        intervals = steps(program)[3]
        assert intervals["duration"] == {"type": "fixed", "seconds": 600}
        assert intervals["name"] == "4 × 60 s on / 90 s off"
        assert intervals["metadata"]["zwift"] == {
            "element": "IntervalsT",
            "seconds": 600,
            "repeat": 4,
            "onDuration": 60.0,
            "offDuration": 90.0,
            "onPower": 1.1,
            "offPower": 0.55,
            "startSeconds": 1140.0,
        }
        assert "at 110% FTP" in intervals["description"]
        assert "at 55% FTP" in intervals["description"]

    def test_power_targets_are_named_in_the_step(self, importer):
        program = importer.import_from_url(str(EXAMPLE)).program
        warmup, steady, ramp = steps(program)[:3]
        assert warmup["name"] == "Warm up (25% FTP–75% FTP)"
        assert steady["name"] == "Steady state (85% FTP)"
        assert ramp["name"] == "Ramp (85% FTP–105% FTP)"
        assert "ramps from 25% FTP to 75% FTP" in warmup["description"]
        assert "Hold 85% FTP." in steady["description"]

    def test_one_track_chained_step_to_step(self, importer):
        program = importer.import_from_url(str(EXAMPLE)).program
        workout = steps(program)
        assert workout[0]["startTrigger"] == {"type": "programStart"}
        for previous, step in zip(workout, workout[1:]):
            assert step["startTrigger"] == {
                "type": "afterStep",
                "stepId": previous["stepId"],
            }
        assert {step["task"] for step in workout} == {"trainer"}
        assert program["resourceConstraints"] == [
            {"task": "trainer", "maxConcurrent": 1, "description": "Smart trainer"}
        ]

    def test_an_on_screen_message_lands_on_the_step_it_is_shown_in(self, importer):
        program = importer.import_from_url(str(EXAMPLE)).program
        warmup = steps(program)[0]
        assert warmup["description"].endswith("Start easy: 25% of FTP.")
        # ...and only there.
        assert all(
            "Start easy" not in step["description"] for step in steps(program)[1:]
        )

    def test_the_file_is_kept_as_metadata(self, importer):
        program = importer.import_from_url(str(EXAMPLE)).program
        assert program["metadata"]["zwift"]["author"] == "rhylthyme-importers tests"
        assert program["metadata"]["zwift"]["sportType"] == "bike"
        assert program["metadata"]["source"]["type"] == "zwift"


class TestReadingAndRefusing:
    def test_import_from_url_refuses_a_local_path_by_default(self):
        result = ZwiftImporter().import_from_url(str(EXAMPLE))
        assert not result.success
        assert "local files" in result.error

    def test_pasted_text_imports_without_a_file(self, importer):
        result = importer.import_from_source(EXAMPLE.read_text())
        assert result.success, result.error
        assert program_seconds(result.program) == 2250

    def test_a_missing_name_is_read_from_the_source_name(self, importer):
        text = (
            "<workout_file><workout>"
            '<SteadyState Duration="120" Power="0.9"/>'
            "</workout></workout_file>"
        )
        result = importer.import_from_source(text, title="Lunch ride")
        assert result.success, result.error
        assert result.program["name"] == "Lunch ride"

    def test_a_workout_with_no_name_is_still_named(self, importer):
        text = (
            "<workout_file><workout>"
            '<SteadyState Duration="120" Power="0.9"/>'
            "</workout></workout_file>"
        )
        result = importer.import_from_source(text)
        assert result.success, result.error
        assert result.program["name"] == "Zwift workout"

    @pytest.mark.parametrize(
        "text, message",
        [
            ("", "Nothing to import"),
            ("<workout_file>", "Not valid XML"),
            ("<workout>1</workout>", "root element"),
            ("<workout_file/>", "no <workout>"),
            ("<workout_file><workout/></workout_file>", "no timed elements"),
            (
                '<workout_file><workout><SteadyState Duration="x"/></workout></workout_file>',
                "not a number",
            ),
        ],
    )
    def test_bad_input_is_refused_with_a_reason(self, importer, text, message):
        result = importer.import_from_source(text)
        assert not result.success
        assert message in result.error

    def test_a_negative_duration_is_refused(self, importer):
        result = importer.import_from_source(
            '<workout_file><workout><SteadyState Duration="-60"/></workout></workout_file>'
        )
        assert not result.success
        assert "negative" in result.error

    def test_unknown_elements_are_skipped(self, importer):
        text = (
            "<workout_file><workout>"
            '<SteadyState Duration="120" Power="0.9"/>'
            '<SomethingNew Duration="60" Power="1.0"/>'
            "</workout></workout_file>"
        )
        result = importer.import_from_source(text)
        assert result.success, result.error
        assert len(steps(result.program)) == 1

    def test_a_zero_length_element_has_no_step(self, importer):
        text = (
            "<workout_file><workout>"
            '<SteadyState Duration="0" Power="0.9"/>'
            '<SteadyState Duration="60" Power="0.9"/>'
            "</workout></workout_file>"
        )
        result = importer.import_from_source(text)
        assert result.success, result.error
        assert [step["stepId"] for step in steps(result.program)] == ["steady-state-1"]

    def test_can_import_recognises_the_file_and_the_text(self, importer):
        assert importer.can_import("ride.zwo")
        assert importer.can_import(str(EXAMPLE))
        assert importer.can_import("<workout_file>")
        assert not importer.can_import("recipe.cook")
        assert not importer.can_import("https://example.com/show.xlsx")


class TestRegistration:
    def test_the_importer_is_registered_and_named(self):
        assert ImporterRegistry.get("zwift") is not None
        assert any(i["name"] == "zwift" for i in ImporterRegistry.list_importers())

    def test_a_zwo_url_is_chosen_by_its_extension(self):
        # `.zwo` belongs to Zwift alone, so the URL picks the importer and the
        # command line fetches the text for it.
        found = ImporterRegistry.find_for_url("https://example.com/ride.zwo")
        assert found is not None and found.name == "zwift"
