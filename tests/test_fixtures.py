"""The synthetic fixtures contain each canary exactly once (task 2.2, partly)."""

from tests.support.fixtures import CANARIES, fixture_files

# A canary is unique to its place, except where a fixture deliberately records it twice: the
# private parent's title is also the archived item's recorded original location, and the
# off-list tag is on one live item and in two archive records.
EXPECTED_COUNTS = {"untagged parent title": 2, "tag off the allow-list": 3}


def test_each_canary_appears_the_expected_number_of_times() -> None:
    corpus = "\n".join(fixture_files().values())
    for place, canary in CANARIES.items():
        assert corpus.count(canary) == EXPECTED_COUNTS.get(place, 1), place


def test_the_off_list_tag_is_present_on_a_visible_item_and_in_the_archive_record() -> None:
    files = fixture_files()
    assert ":canarytag:" in files["inbox.org"]
    assert "canarytag" in files["archive/inbox.org_archive"]


def test_fixtures_use_only_synthetic_names() -> None:
    corpus = "\n".join(fixture_files().values())
    assert "Pat Example" in corpus
    assert "@" not in corpus.replace("@advisor", "")
