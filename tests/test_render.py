import io
import random

from PIL import Image

import jax_method
import render


def test_gif_renders_for_small_and_large_votes():
    rng = random.Random(3)
    for n in (4, 15):
        games = [f"Game number {i}" for i in range(n)]
        ballots = [rng.sample(games, rng.randint(4, n)) for _ in range(4)]
        gif = render.render_gif(jax_method.tally(games, ballots, rng))
        img = Image.open(io.BytesIO(gif))
        assert img.format == "GIF" and img.n_frames > 1
        assert len(gif) < 10 * 1024 * 1024  # Discord's upload limit
