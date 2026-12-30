# Agent notes

- Tracked files describe songs by their musical traits, such as a four-bar chorale around C4. Song names, per-song measurements, and listening results go only in issues, and per-song scripts in the untracked `songs/`.
- After changing the code, run `./check.sh`, which runs ruff, pyright and pytest.

## Documentation index

Read the relevant documents before arranging a song or changing `lyre.py`:

- [docs/conversion.md](docs/conversion.md): conversion steps, ukulele chord-key rules, preview MIDI behavior, and the design reasons and rejected alternatives for shifting, folding, and dropping notes. Read before arranging a song or changing how `lyre.py` converts notes.
- [docs/charts.md](docs/charts.md): key chart syntax, instrument key layouts, and hand-played charts (`--human`, `--max-keys`). Read before editing a chart or arranging for hand play.
- [docs/community-charts.md](docs/community-charts.md): community text chart format, tempo markers, and `@` directives. Read before converting or fixing a community chart.
