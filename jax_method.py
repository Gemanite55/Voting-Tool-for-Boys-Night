"""The Jax Method tally, extracted from the original desktop tool.

Pure Python with no GUI or Discord dependencies, so it can be tested alone.

Rules:
* Every ballot ranks some or all of the games, best first. With N games in
  the vote, a ballot's 1st pick is worth N points, its 2nd N-1, and so on.
  Games a voter left unranked get nothing from that ballot (those points are
  simply thrown away).
* Each round the lowest-scoring game is eliminated. On every ballot, the
  points that game held cascade down the ballot's surviving picks: the top
  surviving pick gets 50%, the next gets 50% of what is left, and so on.
* If any game ever holds more than 50% of all points in play it wins on the
  spot: points only ever move between games, so nobody can catch it.
* Otherwise elimination continues until three games are left: the podium.
"""

import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

METHOD_NAME = "Jax Method Voting with 50% cascade redistribution"
PODIUM_SIZE = 3


def tally(
    games: Sequence[str],
    ballots: Sequence[Sequence[str]],
    rng: Optional[random.Random] = None,
) -> Dict[str, Any]:
    """Run the Jax Method.

    games:   every game in the vote.
    ballots: one list per voter, game names best-first. A ballot may rank
             only some of the games.

    Returns a dict with "winner", "podium", "early_win", "metadata" and
    "rounds". Each round has "round", "game_totals", "percentages",
    "active_games" (best first) and, unless it is the last, "eliminated".
    """
    games = list(games)
    if not games:
        raise ValueError("No games to evaluate")
    if not ballots:
        raise ValueError("No votes provided")
    if len(set(games)) != len(games):
        raise ValueError("Duplicate game in the game list")
    for ballot in ballots:
        if len(set(ballot)) != len(ballot):
            raise ValueError("A ballot ranks the same game twice")
        if any(game not in games for game in ballot):
            raise ValueError("A ballot ranks a game that is not in the vote")

    rng = rng or random.Random()
    ballots = [list(b) for b in ballots]
    n = len(games)

    # Points each ballot currently gives each game.
    ballot_points: List[Dict[str, float]] = [
        {game: float(n - i) for i, game in enumerate(ballot)} for ballot in ballots
    ]

    results: Dict[str, Any] = {
        "metadata": {
            "total_games": n,
            "total_votes": len(ballots),
            "method": METHOD_NAME,
        },
        "rounds": [],
        "early_win": False,
    }

    active = list(games)
    round_num = 1

    while len(active) > PODIUM_SIZE:
        totals = _totals(active, ballot_points)
        total_points = sum(totals.values())
        ranked = _standings(totals)
        round_info: Dict[str, Any] = {
            "round": round_num,
            "game_totals": totals,
            "percentages": _percentages(totals, total_points),
            "active_games": [g for g, _ in ranked],
        }
        results["rounds"].append(round_info)

        # Consensus win: strictly more than half of all points in play.
        leader, leader_points = ranked[0]
        if total_points > 0 and leader_points > total_points * 0.5:
            results["early_win"] = True
            return _finish(results, ranked)

        low = min(totals.values())
        candidates = [g for g in active if totals[g] == low]
        eliminated = (
            candidates[0]
            if len(candidates) == 1
            else _break_tie(candidates, ballots, rng)
        )
        round_info["eliminated"] = eliminated
        active.remove(eliminated)
        _redistribute(eliminated, active, ballot_points, ballots)
        round_num += 1

    totals = _totals(active, ballot_points)
    ranked = _standings(totals)
    results["rounds"].append(
        {
            "round": round_num,
            "game_totals": totals,
            "percentages": _percentages(totals, sum(totals.values())),
            "active_games": [g for g, _ in ranked],
        }
    )
    return _finish(results, ranked)


def _finish(results: Dict[str, Any], ranked: List[Tuple[str, float]]) -> Dict[str, Any]:
    results["podium"] = [
        {"position": i + 1, "game": game, "score": score}
        for i, (game, score) in enumerate(ranked[:PODIUM_SIZE])
    ]
    results["winner"] = ranked[0][0]
    return results


def _totals(active: List[str], ballot_points: List[Dict[str, float]]) -> Dict[str, float]:
    totals = {game: 0.0 for game in active}
    for ballot in ballot_points:
        for game, points in ballot.items():
            if game in totals:
                totals[game] += points
    return totals


def _standings(totals: Dict[str, float]) -> List[Tuple[str, float]]:
    # Stable sort: ties keep the order the games were suggested in.
    return sorted(totals.items(), key=lambda item: item[1], reverse=True)


def _percentages(totals: Dict[str, float], total_points: float) -> Dict[str, float]:
    if total_points <= 0:
        return {game: 0.0 for game in totals}
    return {game: score / total_points * 100 for game, score in totals.items()}


def _redistribute(
    eliminated: str,
    active: List[str],
    ballot_points: List[Dict[str, float]],
    ballots: List[List[str]],
) -> None:
    for points, order in zip(ballot_points, ballots):
        if eliminated not in points:
            continue
        pool = points.pop(eliminated)
        for game in order:
            if game not in active:
                continue
            share = pool * 0.5
            points[game] = points.get(game, 0.0) + share
            pool -= share
            if pool < 0.001:
                break


def _break_tie(candidates: List[str], ballots: List[List[str]], rng: random.Random) -> str:
    """Pick which of several lowest-scoring games is eliminated.

    The game that is most often the worst-placed of the tied games goes. If
    that is still tied, compare who is most often second-worst, and so on.
    A game a voter did not rank counts as placed below every game they did.
    As a last resort the choice is random.
    """
    depth = 0
    while len(candidates) > 1 and depth < len(candidates):
        counts = {c: 0 for c in candidates}
        for ballot in ballots:
            # Tiers of tied candidates on this ballot, worst first.
            unranked = [c for c in candidates if c not in ballot]
            ranked = [g for g in reversed(ballot) if g in counts]
            tiers = ([unranked] if unranked else []) + [[g] for g in ranked]
            seen = 0
            for tier in tiers:
                if seen <= depth < seen + len(tier):
                    for game in tier:
                        counts[game] += 1
                    break
                seen += len(tier)
        most = max(counts.values())
        candidates = [c for c in candidates if counts[c] == most]
        depth += 1
    if len(candidates) == 1:
        return candidates[0]
    return rng.choice(candidates)
