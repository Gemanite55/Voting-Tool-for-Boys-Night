"""Render the Jax Method results as an animated GIF for Discord.

Each round shows the standings as a bar chart, flags the game that is being
eliminated, drops it, and then slides the surviving bars to their new scores
as the eliminated game's points cascade down the ballots. The last frame
crowns the winner and the podium.
"""

import io
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

WIDTH = 800
MARGIN = 28
LABEL_W = 210  # gutter for game names, left of the bars
VALUE_W = 130  # room right of the longest bar for "12.5 pts · 31%"
TOP = 96
ROW_MAX = 44
PLOT_H = 400

SURFACE = "#191919"
INK = "#efefef"
INK_2 = "#9c9c9c"
BASELINE = "#474747"
BAR = "#338ced"
ELIMINATED = "#dc3c3d"
WINNER = "#fbb315"

HOLD_MS = 1400
FLAG_MS = 1400
STEP_MS = 50
DROP_STEPS = 6
MOVE_STEPS = 12
FINAL_MS = 20000


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size)


def _fit(draw: ImageDraw.ImageDraw, text: str, font, max_w: float) -> str:
    if draw.textlength(text, font=font) <= max_w:
        return text
    while len(text) > 1 and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)


class _Renderer:
    def __init__(self, results: Dict[str, Any]):
        self.results = results
        self.rounds: List[Dict[str, Any]] = results["rounds"]
        n = results["metadata"]["total_games"]
        self.row_h = min(ROW_MAX, PLOT_H // n)
        self.bar_h = max(8, int(self.row_h * 0.62))
        self.height = TOP + self.row_h * n + 56
        self.max_score = max(max(r["game_totals"].values()) for r in self.rounds) or 1.0
        self.bar_x0 = MARGIN + LABEL_W
        self.bar_w = WIDTH - MARGIN - VALUE_W - self.bar_x0
        self.f_title = _font(30)
        self.f_sub = _font(17)
        self.f_label = _font(max(12, min(17, int(self.row_h * 0.42))))
        self.f_tag = _font(max(11, min(14, int(self.row_h * 0.36))))
        self.frames: List[Image.Image] = []
        self.durations: List[int] = []

    def _frame(
        self,
        title: str,
        subtitle: str,
        rows: List[Tuple[str, float, float, float, float]],
        flagged: Optional[str] = None,
        flag_scale: float = 1.0,
        winner: Optional[str] = None,
        tags: Optional[Dict[str, str]] = None,
        duration: int = STEP_MS,
    ) -> None:
        """rows: (game, slot position, score, percentage, total-for-pct unused)."""
        img = Image.new("RGB", (WIDTH, self.height), SURFACE)
        d = ImageDraw.Draw(img)
        d.text((MARGIN, 22), title, font=self.f_title, fill=WINNER if winner else INK)
        d.text((MARGIN, 62), subtitle, font=self.f_sub, fill=INK_2)

        for game, slot, score, pct, _ in rows:
            cy = TOP + slot * self.row_h + self.row_h / 2
            is_flag = game == flagged
            scale = flag_scale if is_flag else 1.0
            color = ELIMINATED if is_flag else WINNER if game == winner else BAR
            tag = (tags or {}).get(game)
            name = f"{tag}  {game}" if tag else game
            name = _fit(d, name, self.f_label, LABEL_W - 14)
            d.text(
                (self.bar_x0 - 12, cy),
                name,
                font=self.f_label,
                fill=INK_2 if is_flag else INK,
                anchor="rm",
            )
            length = self.bar_w * score / self.max_score * scale
            if length >= 1:
                d.rounded_rectangle(
                    (self.bar_x0, cy - self.bar_h / 2, self.bar_x0 + max(length, 5), cy + self.bar_h / 2),
                    radius=4,
                    fill=color,
                    corners=(False, True, True, False),
                )
            if is_flag:
                if scale > 0.5:
                    d.text(
                        (self.bar_x0 + length + 10, cy),
                        "ELIMINATED",
                        font=self.f_tag,
                        fill=ELIMINATED,
                        anchor="lm",
                    )
            else:
                d.text(
                    (self.bar_x0 + length + 10, cy),
                    f"{score:.1f} pts · {pct:.0f}%",
                    font=self.f_tag,
                    fill=INK_2,
                    anchor="lm",
                )

        # Baseline the bars grow from.
        d.line(
            (self.bar_x0, TOP + 2, self.bar_x0, TOP + self.row_h * self.results["metadata"]["total_games"] - 2),
            fill=BASELINE,
            width=1,
        )
        votes = self.results["metadata"]["total_votes"]
        d.text(
            (MARGIN, self.height - 30),
            f"Jax Method · {votes} anonymous ballot{'s' if votes != 1 else ''}",
            font=self.f_tag,
            fill=INK_2,
        )
        self.frames.append(img.quantize(colors=48, dither=Image.Dither.NONE))
        self.durations.append(duration)

    @staticmethod
    def _rows(rnd: Dict[str, Any]) -> List[Tuple[str, float, float, float, float]]:
        return [
            (g, float(i), rnd["game_totals"][g], rnd["percentages"][g], 0.0)
            for i, g in enumerate(rnd["active_games"])
        ]

    def build(self) -> bytes:
        last = len(self.rounds) - 1
        for i, rnd in enumerate(self.rounds):
            rows = self._rows(rnd)
            left = len(rows)
            title = f"Round {rnd['round']}"
            subtitle = f"{left} games in the running"
            if i == last:
                break
            out = rnd["eliminated"]
            self._frame(title, subtitle, rows, duration=HOLD_MS)
            self._frame(title, f"Lowest score: {out} is out", rows, flagged=out, duration=FLAG_MS)
            for s in range(1, DROP_STEPS + 1):
                self._frame(
                    title,
                    f"Lowest score: {out} is out",
                    rows,
                    flagged=out,
                    flag_scale=1 - _ease(s / DROP_STEPS),
                )
            nxt = self.rounds[i + 1]
            start = {g: (slot, score, pct) for g, slot, score, pct, _ in rows if g != out}
            end = {g: (slot, score, pct) for g, slot, score, pct, _ in self._rows(nxt)}
            for s in range(1, MOVE_STEPS + 1):
                t = _ease(s / MOVE_STEPS)
                mid = [
                    (g, *(a + (b - a) * t for a, b in zip(start[g], end[g])), 0.0)
                    for g in end
                ]
                self._frame(title, f"{out}'s points move down each ballot", mid)

        final = self.rounds[last]
        rows = self._rows(final)
        winner = self.results["winner"]
        self._frame(f"Round {final['round']}", f"{len(rows)} games in the running", rows, duration=HOLD_MS)
        tags = {p["game"]: ("1st", "2nd", "3rd")[p["position"] - 1] for p in self.results["podium"]}
        subtitle = (
            "Consensus win: more than half of all the points"
            if self.results["early_win"]
            else "Top of the podium"
        )
        title = _fit(ImageDraw.Draw(Image.new("RGB", (1, 1))), f"Winner: {winner}", self.f_title, WIDTH - 2 * MARGIN)
        self._frame(title, subtitle, rows, winner=winner, tags=tags, duration=FINAL_MS)

        buf = io.BytesIO()
        self.frames[0].save(
            buf,
            format="GIF",
            save_all=True,
            append_images=self.frames[1:],
            duration=self.durations,
            loop=0,
            disposal=1,
        )
        return buf.getvalue()


def render_gif(results: Dict[str, Any]) -> bytes:
    """Return the animated results as GIF bytes."""
    return _Renderer(results).build()
