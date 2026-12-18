"""Game Night voting bot for Discord.

Run with:  python bot.py     (needs DISCORD_TOKEN, see README.md)

Flow, all on one message in the channel:
  /gamenight start  -> friends press "Suggest a game"
  host presses "Open voting" -> friends press "Vote" and rank privately
  host presses "Close & reveal" -> the animated results are posted
"""

import asyncio
import io
import logging
import os
from typing import List, Optional

import discord
from discord import app_commands

import render
from poll import CLOSED, MAX_GAMES, MAX_NAME_LENGTH, MIN_GAMES, SUGGESTING, VOTING, Poll, PollError, PollStore

log = logging.getLogger("gamenight")

STATE_FILE = os.environ.get("GAMENIGHT_STATE", "gamenight_state.json")
store = PollStore(STATE_FILE)

BLURPLE = 0x338CED
GOLD = 0xFBB315


# -- helpers ---------------------------------------------------------------


def is_host(interaction: discord.Interaction, poll: Poll) -> bool:
    if interaction.user.id == poll.host_id:
        return True
    perms = getattr(interaction.user, "guild_permissions", None)
    return bool(perms and perms.manage_guild)


def poll_embed(poll: Poll) -> discord.Embed:
    games = "\n".join(f"• {discord.utils.escape_markdown(g)}" for g in poll.games) or "*Nothing yet.*"
    embed = discord.Embed(title="Game Night Vote", color=BLURPLE)
    if poll.phase == SUGGESTING:
        embed.description = (
            "**Suggestions are open.** Press **Suggest a game** to add one. "
            "Nobody sees who suggested what.\n\n"
            f"**Games ({len(poll.games)}/{MAX_GAMES})**\n{games}"
        )
        embed.set_footer(text=f"Voting can open once there are {MIN_GAMES} games.")
    elif poll.phase == VOTING:
        embed.description = (
            "**Voting is open.** Press **Vote** to rank the games privately. "
            f"Rank at least {poll.min_picks}; you can stop there or keep going. "
            "Ballots are anonymous and final.\n\n"
            f"**Games**\n{games}\n\n**{len(poll.voted)} voted so far**"
        )
    else:
        embed.description = f"**This vote is closed.**\n\n**Games**\n{games}"
    return embed


async def refresh_poll_message(interaction: discord.Interaction, poll: Poll) -> None:
    """Redraw the public poll message after a change made from elsewhere."""
    if poll.message_id is None or interaction.channel is None:
        return
    try:
        message = interaction.channel.get_partial_message(poll.message_id)
        await message.edit(embed=poll_embed(poll), view=PollView(poll.phase))
    except discord.HTTPException:
        log.warning("Could not update the poll message", exc_info=True)


async def get_poll(interaction: discord.Interaction) -> Optional[Poll]:
    poll = store.get(interaction.channel_id)
    if poll is None:
        await interaction.response.send_message(
            "There is no vote running in this channel. Start one with `/gamenight start`.",
            ephemeral=True,
        )
    return poll


# -- the public poll message ----------------------------------------------


class SuggestModal(discord.ui.Modal, title="Suggest a game"):
    game = discord.ui.TextInput(label="Game name", max_length=MAX_NAME_LENGTH)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        poll = await get_poll(interaction)
        if poll is None:
            return
        try:
            name = poll.add_game(str(self.game.value))
        except PollError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        store.save()
        if interaction.message is not None:
            await interaction.response.edit_message(embed=poll_embed(poll), view=PollView(poll.phase))
        else:
            await interaction.response.send_message(f"Added **{name}**.", ephemeral=True)
            await refresh_poll_message(interaction, poll)


class PollView(discord.ui.View):
    """Buttons under the poll message. Persistent, so they keep working
    after the bot restarts; the poll is looked up by channel."""

    def __init__(self, phase: str = SUGGESTING):
        super().__init__(timeout=None)
        visible = {
            SUGGESTING: {"gn:suggest", "gn:open"},
            VOTING: {"gn:vote", "gn:close"},
            CLOSED: set(),
        }[phase]
        for item in list(self.children):
            if item.custom_id not in visible:
                self.remove_item(item)

    @discord.ui.button(label="Suggest a game", style=discord.ButtonStyle.primary, custom_id="gn:suggest")
    async def suggest(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        poll = await get_poll(interaction)
        if poll is None:
            return
        if poll.phase != SUGGESTING:
            await interaction.response.send_message("Suggestions are closed for this vote.", ephemeral=True)
            return
        await interaction.response.send_modal(SuggestModal())

    @discord.ui.button(label="Open voting", style=discord.ButtonStyle.success, custom_id="gn:open")
    async def open_voting(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        poll = await get_poll(interaction)
        if poll is None:
            return
        if not is_host(interaction, poll):
            await interaction.response.send_message("Only the person who started this vote can open voting.", ephemeral=True)
            return
        try:
            poll.open_voting()
        except PollError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        store.save()
        await interaction.response.edit_message(embed=poll_embed(poll), view=PollView(poll.phase))

    @discord.ui.button(label="Vote", style=discord.ButtonStyle.primary, custom_id="gn:vote")
    async def vote(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        poll = await get_poll(interaction)
        if poll is None:
            return
        try:
            poll.check_can_vote(interaction.user.id)
        except PollError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        ballot = BallotView(poll)
        await interaction.response.send_message(ballot.text(), view=ballot, ephemeral=True)

    @discord.ui.button(label="Close & reveal", style=discord.ButtonStyle.danger, custom_id="gn:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        poll = await get_poll(interaction)
        if poll is None:
            return
        if not is_host(interaction, poll):
            await interaction.response.send_message("Only the person who started this vote can close it.", ephemeral=True)
            return
        try:
            results = poll.close()
        except PollError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        # The vote is over: forget it, ballots and all.
        store.remove(poll.channel_id)
        await interaction.response.edit_message(embed=poll_embed(poll), view=None)

        try:
            gif = await asyncio.to_thread(render.render_gif, results)
        except Exception:
            log.exception("Could not render the results animation")
            gif = None
        podium = "\n".join(
            f"{('🥇', '🥈', '🥉')[p['position'] - 1]} **{discord.utils.escape_markdown(p['game'])}** · {p['score']:.1f} pts"
            for p in results["podium"]
        )
        embed = discord.Embed(title="Game Night Results", description=podium, color=GOLD)
        votes = results["metadata"]["total_votes"]
        footer = f"{votes} anonymous ballot{'s' if votes != 1 else ''} · {len(results['rounds'])} rounds"
        if results["early_win"]:
            footer += " · consensus win (over 50% of all points)"
        embed.set_footer(text=footer)
        if gif is None:
            await interaction.followup.send(embed=embed)
            return
        embed.set_image(url="attachment://results.gif")
        await interaction.followup.send(embed=embed, file=discord.File(io.BytesIO(gif), filename="results.gif"))


# -- the private ballot ----------------------------------------------------


class BallotView(discord.ui.View):
    """One voter's ballot in progress, shown only to them. The picks live
    only in this object until they are submitted."""

    def __init__(self, poll: Poll):
        super().__init__(timeout=900)
        self.channel_id = poll.channel_id
        self.games = list(poll.games)
        self.min_picks = poll.min_picks
        self.picks: List[str] = []
        self.build()

    def text(self) -> str:
        lines = ["**Your ballot** (only you can see this)"]
        if self.picks:
            lines += [f"`{i}.` {discord.utils.escape_markdown(g)}" for i, g in enumerate(self.picks, 1)]
        left = len(self.games) - len(self.picks)
        need = self.min_picks - len(self.picks)
        if left == 0:
            lines.append("\nEvery game is ranked. Press **Submit ballot** to finish.")
        elif need > 0:
            lines.append(f"\nPick your **#{len(self.picks) + 1}**. Rank at least {need} more.")
        else:
            lines.append(
                f"\nPick your **#{len(self.picks) + 1}**, or stop here: the {left} "
                f"game{'s' if left != 1 else ''} you leave unranked get no points from you."
            )
        return "\n".join(lines)

    def build(self) -> None:
        self.clear_items()
        remaining = [g for g in self.games if g not in self.picks]
        if remaining:
            select = discord.ui.Select(
                placeholder=f"Choose your #{len(self.picks) + 1} pick",
                options=[discord.SelectOption(label=g, value=str(self.games.index(g))) for g in remaining],
            )
            select.callback = self.on_pick
            self.add_item(select)
        if self.picks:
            undo = discord.ui.Button(label="Undo last pick", style=discord.ButtonStyle.secondary)
            undo.callback = self.on_undo
            self.add_item(undo)
        if not remaining:
            submit = discord.ui.Button(label="Submit ballot", style=discord.ButtonStyle.success)
            submit.callback = self.on_submit
            self.add_item(submit)
        elif len(self.picks) >= self.min_picks:
            done = discord.ui.Button(label="I don't care about the rest", style=discord.ButtonStyle.success)
            done.callback = self.on_submit
            self.add_item(done)

    async def on_pick(self, interaction: discord.Interaction) -> None:
        game = self.games[int(interaction.data["values"][0])]
        if game not in self.picks:
            self.picks.append(game)
        self.build()
        await interaction.response.edit_message(content=self.text(), view=self)

    async def on_undo(self, interaction: discord.Interaction) -> None:
        if self.picks:
            self.picks.pop()
        self.build()
        await interaction.response.edit_message(content=self.text(), view=self)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        poll = store.get(self.channel_id)
        try:
            if poll is None or poll.games != self.games:
                raise PollError("This vote is no longer open.")
            poll.submit_ballot(interaction.user.id, self.picks)
        except PollError as error:
            await interaction.response.edit_message(content=str(error), view=None)
            return
        store.save()
        self.stop()
        await interaction.response.edit_message(
            content="✅ Your ballot is in. It is stored without your name, so nobody (not even the host) can see how you voted.",
            view=None,
        )
        await refresh_poll_message(interaction, poll)


# -- slash commands --------------------------------------------------------


class GameNight(app_commands.Group):
    def __init__(self):
        super().__init__(name="gamenight", description="Anonymous game night voting", guild_only=True)

    @app_commands.command(description="Start a new game night vote in this channel")
    async def start(self, interaction: discord.Interaction) -> None:
        if store.get(interaction.channel_id) is not None:
            await interaction.response.send_message(
                "A vote is already running in this channel. Finish it or use `/gamenight cancel`.",
                ephemeral=True,
            )
            return
        poll = Poll(interaction.channel_id, interaction.user.id)
        await interaction.response.send_message(embed=poll_embed(poll), view=PollView(poll.phase))
        poll.message_id = (await interaction.original_response()).id
        store.add(poll)

    @app_commands.command(description="Remove a suggested game (host only, before voting opens)")
    @app_commands.describe(game="The game to remove")
    async def remove(self, interaction: discord.Interaction, game: str) -> None:
        poll = await get_poll(interaction)
        if poll is None:
            return
        if not is_host(interaction, poll):
            await interaction.response.send_message("Only the person who started this vote can remove games.", ephemeral=True)
            return
        try:
            removed = poll.remove_game(game)
        except PollError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        store.save()
        await interaction.response.send_message(f"Removed **{discord.utils.escape_markdown(removed)}**.", ephemeral=True)
        await refresh_poll_message(interaction, poll)

    @remove.autocomplete("game")
    async def remove_autocomplete(self, interaction: discord.Interaction, current: str):
        poll = store.get(interaction.channel_id)
        games = poll.games if poll else []
        return [app_commands.Choice(name=g, value=g) for g in games if current.casefold() in g.casefold()][:25]

    @app_commands.command(description="Cancel the vote in this channel without results (host only)")
    async def cancel(self, interaction: discord.Interaction) -> None:
        poll = await get_poll(interaction)
        if poll is None:
            return
        if not is_host(interaction, poll):
            await interaction.response.send_message("Only the person who started this vote can cancel it.", ephemeral=True)
            return
        store.remove(poll.channel_id)
        poll.phase = CLOSED
        await interaction.response.send_message("The vote was cancelled. All ballots were discarded.")
        await refresh_poll_message(interaction, poll)


class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.none())
        self.tree = app_commands.CommandTree(self)
        self.tree.add_command(GameNight())

    async def setup_hook(self) -> None:
        # Re-attach the buttons of polls that were open before a restart.
        self.add_view(PollView(SUGGESTING))
        self.add_view(PollView(VOTING))
        guild_id = os.environ.get("DISCORD_GUILD_ID")
        if guild_id:
            # Commands registered to one server show up instantly.
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

    async def on_ready(self) -> None:
        log.info("Logged in as %s", self.user)


def load_env_file(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def main() -> None:
    load_env_file()
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set DISCORD_TOKEN (see README.md) before starting the bot.")
    Bot().run(token, root_logger=True)


if __name__ == "__main__":
    main()
