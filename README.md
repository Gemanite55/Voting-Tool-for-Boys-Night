# Voting Tool for Boys Night

Ranked, anonymous game-night voting using the Jax Method, as a Discord bot.

`boys_night_vote_Jax.py` is the original desktop version and is unchanged.

## How a vote works

1. Someone runs `/gamenight start` in a channel. The bot posts the vote.
2. Everyone presses **Suggest a game**. Suggestions are anonymous, there can
   be up to 15, and a game that is already in gets
   "This game is already included in this vote, please choose another."
3. The person who started the vote presses **Open voting** (needs 4+ games).
4. Everyone presses **Vote** and ranks games from dropdowns in a message only
   they can see. After 4 picks an **I don't care about the rest** button
   appears: it submits the ballot as it stands, and the unranked games get no
   points from that voter. Ballots are final once submitted.
5. The host presses **Close & reveal**. The bot posts the animated
   round-by-round results and the podium.

Other commands: `/gamenight remove` (host, before voting opens) and
`/gamenight cancel` (host, throws the vote away).

## The Jax Method

- With N games, a ballot's 1st pick is worth N points, its 2nd N-1, and so on.
- Each round the lowest-scoring game is eliminated. On each ballot its points
  cascade down that ballot's surviving picks: 50% to the top one, 50% of the
  remainder to the next, and so on.
- A game holding more than 50% of all points in play wins immediately.
- Otherwise it runs until three games are left: the podium.
- A tie for elimination goes against the game placed last most often; if that
  cannot separate them it is random. An exact tie on the podium goes to the
  game that was suggested first.

## Anonymity

- A ballot is stored as a list of game names only: no user, no timestamp, and
  the stored ballots are reshuffled on every submit.
- The bot separately remembers who has voted, only to stop double voting.
- The channel only ever shows how many people have voted.
- When a vote closes or is cancelled, its ballots are deleted.

## Setup (once)

1. Go to <https://discord.com/developers/applications>, press **New
   Application**, and name it.
2. Open **Bot**, press **Reset Token**, and copy the token.
3. Open **Installation**. Under **Guild Install** add the scopes `bot` and
   `applications.commands`, and the permissions **Send Messages**, **Embed
   Links** and **Attach Files**. Open the install link and add the bot to
   your server.
4. On the computer that will run the bot, install Python 3.10 or newer, then:

   ```bash
   pip install -r requirements.txt
   ```

5. Copy `.env.example` to `.env` and paste the token in. Optionally add your
   server's ID (right-click the server with Developer Mode on, **Copy Server
   ID**) so the commands appear straight away.

## Running

```bash
python bot.py
```

Leave it running while a vote is in progress. An open vote is saved to
`gamenight_state.json`, so restarting the bot mid-vote does not lose it.

## Tests

```bash
pip install pytest
```

```bash
python -m pytest
```
