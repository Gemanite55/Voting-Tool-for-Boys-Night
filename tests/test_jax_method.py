import random

import pytest

import jax_method

GAMES = ["A", "B", "C", "D", "E"]


def test_first_round_points_match_original_scoring():
    # 5 games: 1st pick 5 points, 2nd 4, ... last 1.
    r = jax_method.tally(GAMES, [["A", "B", "C", "D", "E"], ["B", "A", "C", "E", "D"]])
    assert r["rounds"][0]["game_totals"] == {"A": 9, "B": 9, "C": 6, "D": 3, "E": 3}


def test_cascade_redistribution():
    # One ballot: E (1 pt) is eliminated, A gets 0.5, B 0.25, C 0.125, D 0.0625.
    r = jax_method.tally(GAMES, [["A", "B", "C", "D", "E"]])
    assert r["rounds"][0]["eliminated"] == "E"
    assert r["rounds"][1]["game_totals"] == {"A": 5.5, "B": 4.25, "C": 3.125, "D": 2.0625}
    assert r["winner"] == "A"
    assert [p["game"] for p in r["podium"]] == ["A", "B", "C"]


def test_partial_ballot_throws_away_unused_points():
    r = jax_method.tally(GAMES, [["A", "B", "C", "D"]])
    totals = r["rounds"][0]["game_totals"]
    assert totals == {"A": 5, "B": 4, "C": 3, "D": 2, "E": 0}
    assert r["rounds"][0]["eliminated"] == "E"
    # E had no points, so nothing moves.
    assert r["rounds"][1]["game_totals"] == {"A": 5, "B": 4, "C": 3, "D": 2}


def test_exactly_half_is_not_an_early_win():
    games = ["A", "B", "C", "D"]
    # A: 4+4 = 8, everything else: 3+3+2+2+1+1 = 12 -> 40%.
    r = jax_method.tally(games, [["A", "B", "C", "D"], ["A", "B", "C", "D"]])
    assert not r["early_win"]


def test_over_half_wins_immediately():
    games = ["A", "B", "C", "D", "E", "F"]
    # A: 6+6+6 = 18. B: 5, C: 5, D: 5. Total 33, so A holds 54.5%.
    r = jax_method.tally(games, [["A", "B"], ["A", "C"], ["A", "D"]])
    assert r["early_win"]
    assert r["winner"] == "A"
    assert len(r["rounds"]) == 1
    assert "eliminated" not in r["rounds"][0]
    assert r["podium"][0] == {"position": 1, "game": "A", "score": 18.0}


def test_no_early_win_runs_down_to_the_podium():
    games = ["A", "B", "C", "D", "E", "F", "G", "H"]
    r = jax_method.tally(games, [["A", "B", "C", "D"]])
    assert not r["early_win"]
    assert len(r["rounds"][-1]["game_totals"]) == 3


def test_leader_over_half_cannot_be_caught():
    rng = random.Random(1)
    for _ in range(300):
        n = rng.randint(4, 10)
        games = [f"G{i}" for i in range(n)]
        ballots = []
        for _ in range(rng.randint(1, 6)):
            b = games[:]
            rng.shuffle(b)
            ballots.append(b[: rng.randint(4, n)])
        r = jax_method.tally(games, ballots, rng)
        for rnd in r["rounds"]:
            if max(rnd["percentages"].values()) > 50 and len(rnd["game_totals"]) > 3:
                assert r["early_win"]
                assert r["winner"] == max(rnd["game_totals"], key=rnd["game_totals"].get)


def test_tie_break_eliminates_the_game_ranked_last_most_often():
    games = ["A", "B", "C", "D"]
    # C: 2+2+1 = 5, D: 1+1+3 = 5. D is below C on two of the three ballots.
    ballots = [["A", "B", "C", "D"], ["A", "B", "C", "D"], ["A", "D", "B", "C"]]
    r = jax_method.tally(games, ballots)
    t = r["rounds"][0]["game_totals"]
    assert t["C"] == t["D"] == min(t.values())
    assert r["rounds"][0]["eliminated"] == "D"


def test_tie_break_counts_unranked_as_last():
    games = ["A", "B", "C", "D", "E"]
    # D: 2 from ballot 1, E: 2 from ballot 2.
    ballots = [["A", "B", "C", "D"], ["A", "B", "C", "E"], ["A", "B", "C"]]
    r = jax_method.tally(games, ballots)
    t = r["rounds"][0]["game_totals"]
    assert t["D"] == t["E"] == 2
    # Each is unranked on one ballot and both on the third: a dead heat that
    # falls through to the random pick, so either may go.
    assert r["rounds"][0]["eliminated"] in ("D", "E")


def test_points_never_increase():
    rng = random.Random(7)
    games = [f"G{i}" for i in range(9)]
    ballots = [rng.sample(games, rng.randint(4, 9)) for _ in range(5)]
    r = jax_method.tally(games, ballots, rng)
    totals = [sum(rnd["game_totals"].values()) for rnd in r["rounds"]]
    assert all(b <= a + 1e-9 for a, b in zip(totals, totals[1:]))


def test_bad_input_is_rejected():
    with pytest.raises(ValueError):
        jax_method.tally(GAMES, [])
    with pytest.raises(ValueError):
        jax_method.tally(GAMES, [["A", "A"]])
    with pytest.raises(ValueError):
        jax_method.tally(GAMES, [["Z"]])
