"""Poll state for one game-night vote. No Discord code in here.

Anonymity: a ballot is stored as a bare list of game names. It carries no
user id and no timestamp, and the ballot list is reshuffled on every submit
so its order says nothing about who voted when. A separate set of user ids
records only *that* someone voted, to stop double voting. Nothing links the
two, in memory or on disk.
"""

import json
import os
import random
from typing import Any, Dict, List, Optional, Set

import jax_method

MAX_GAMES = 15
MAX_NAME_LENGTH = 80
MIN_GAMES = 4  # games needed before voting can open
MIN_PICKS = 4  # games a voter must rank before they may stop early

SUGGESTING = "suggesting"
VOTING = "voting"
CLOSED = "closed"

DUPLICATE_MESSAGE = "This game is already included in this vote, please choose another."


class PollError(Exception):
    """A rule was broken; the message is safe to show to the user."""


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


class Poll:
    def __init__(self, channel_id: int, host_id: int):
        self.channel_id = channel_id
        self.host_id = host_id
        self.message_id: Optional[int] = None
        self.phase = SUGGESTING
        self.games: List[str] = []
        self.ballots: List[List[str]] = []
        self.voted: Set[int] = set()

    # -- suggestions -------------------------------------------------------

    def add_game(self, name: str) -> str:
        if self.phase != SUGGESTING:
            raise PollError("Suggestions are closed for this vote.")
        name = " ".join(name.split())
        if not name:
            raise PollError("Please type a game name.")
        if len(name) > MAX_NAME_LENGTH:
            raise PollError(f"Game names can be at most {MAX_NAME_LENGTH} characters.")
        if any(_key(name) == _key(game) for game in self.games):
            raise PollError(DUPLICATE_MESSAGE)
        if len(self.games) >= MAX_GAMES:
            raise PollError(f"This vote is full ({MAX_GAMES} games).")
        self.games.append(name)
        return name

    def remove_game(self, name: str) -> str:
        if self.phase != SUGGESTING:
            raise PollError("Games can only be removed before voting opens.")
        for game in self.games:
            if _key(game) == _key(name):
                self.games.remove(game)
                return game
        raise PollError("That game is not in this vote.")

    # -- voting ------------------------------------------------------------

    def open_voting(self) -> None:
        if self.phase != SUGGESTING:
            raise PollError("Voting has already been opened.")
        if len(self.games) < MIN_GAMES:
            raise PollError(
                f"At least {MIN_GAMES} games are needed before voting can open "
                f"({len(self.games)} so far)."
            )
        self.phase = VOTING

    @property
    def min_picks(self) -> int:
        return min(MIN_PICKS, len(self.games))

    def check_can_vote(self, user_id: int) -> None:
        if self.phase != VOTING:
            raise PollError("Voting is not open right now.")
        if user_id in self.voted:
            raise PollError("You have already voted. Ballots are final.")

    def submit_ballot(self, user_id: int, picks: List[str]) -> None:
        self.check_can_vote(user_id)
        if len(set(picks)) != len(picks) or any(p not in self.games for p in picks):
            raise PollError("That ballot does not match this vote. Please start again.")
        if len(picks) < self.min_picks:
            raise PollError(f"Please rank at least {self.min_picks} games.")
        self.voted.add(user_id)
        self.ballots.append(list(picks))
        random.shuffle(self.ballots)

    # -- results -----------------------------------------------------------

    def close(self) -> Dict[str, Any]:
        if self.phase != VOTING:
            raise PollError("There is no open vote to close.")
        if not self.ballots:
            raise PollError("Nobody has voted yet.")
        results = jax_method.tally(self.games, self.ballots)
        self.phase = CLOSED
        return results

    # -- persistence -------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "host_id": self.host_id,
            "message_id": self.message_id,
            "phase": self.phase,
            "games": self.games,
            "ballots": self.ballots,
            "voted": sorted(self.voted),  # sorted: no hint of voting order
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Poll":
        poll = cls(data["channel_id"], data["host_id"])
        poll.message_id = data.get("message_id")
        poll.phase = data["phase"]
        poll.games = list(data["games"])
        poll.ballots = [list(b) for b in data["ballots"]]
        poll.voted = set(data["voted"])
        return poll


class PollStore:
    """Open polls, one per channel, saved to a JSON file so a bot restart
    in the middle of a vote does not lose it."""

    def __init__(self, path: str):
        self.path = path
        self.polls: Dict[int, Poll] = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for item in json.load(f):
                    poll = Poll.from_dict(item)
                    self.polls[poll.channel_id] = poll

    def get(self, channel_id: int) -> Optional[Poll]:
        return self.polls.get(channel_id)

    def add(self, poll: Poll) -> None:
        self.polls[poll.channel_id] = poll
        self.save()

    def remove(self, channel_id: int) -> None:
        self.polls.pop(channel_id, None)
        self.save()

    def save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([p.to_dict() for p in self.polls.values()], f)
        os.replace(tmp, self.path)
