import pytest

import poll as pollmod
from poll import Poll, PollError, PollStore


def make_poll(games=("Halo", "Peak", "Valheim", "Minecraft", "Among Us")):
    p = Poll(channel_id=1, host_id=10)
    for g in games:
        p.add_game(g)
    return p


def test_duplicate_game_gets_the_exact_message():
    p = make_poll()
    for dupe in ("Halo", "halo", "  HALO ", "Among  Us"):
        with pytest.raises(PollError) as e:
            p.add_game(dupe)
        assert str(e.value) == "This game is already included in this vote, please choose another."
    assert len(p.games) == 5


def test_voting_needs_four_games():
    p = make_poll(("A", "B", "C"))
    with pytest.raises(PollError):
        p.open_voting()
    p.add_game("D")
    p.open_voting()
    with pytest.raises(PollError):
        p.add_game("E")


def test_ballot_needs_at_least_four_picks():
    p = make_poll()
    p.open_voting()
    with pytest.raises(PollError):
        p.submit_ballot(1, ["Halo", "Peak", "Valheim"])
    assert 1 not in p.voted
    p.submit_ballot(1, ["Halo", "Peak", "Valheim", "Minecraft"])
    assert p.ballots == [["Halo", "Peak", "Valheim", "Minecraft"]]


def test_one_ballot_each_and_final():
    p = make_poll()
    p.open_voting()
    p.submit_ballot(1, p.games)
    with pytest.raises(PollError):
        p.submit_ballot(1, list(reversed(p.games)))
    assert len(p.ballots) == 1


def test_stored_state_does_not_link_voters_to_ballots(tmp_path):
    p = make_poll()
    p.open_voting()
    p.submit_ballot(111, p.games)
    p.submit_ballot(222, list(reversed(p.games)))
    data = p.to_dict()
    assert data["voted"] == [111, 222]
    for ballot in data["ballots"]:
        assert all(isinstance(x, str) for x in ballot)  # game names only

    store = PollStore(str(tmp_path / "state.json"))
    store.add(p)
    again = PollStore(str(tmp_path / "state.json")).get(1)
    assert again.phase == pollmod.VOTING
    assert again.voted == {111, 222}
    assert sorted(again.ballots) == sorted(p.ballots)


def test_close_returns_results():
    p = make_poll()
    p.open_voting()
    with pytest.raises(PollError):
        p.close()
    p.submit_ballot(1, p.games)
    results = p.close()
    assert results["winner"] == "Halo"
    assert p.phase == pollmod.CLOSED
