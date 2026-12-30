# lyre

Convert a MIDI file or a [community chart](#more) into a key chart for the Windsong Lyre, the Nightwind Horn or the Ukulele in Genshin Impact, and let the computer play it in the game.

## Quick start

```sh
git clone https://github.com/karin0/lyre
cd lyre
uv run lyre.py song.mid  # writes the chart song.md
uv run play.py song.md   # gets ready to play it
```

Run `play.py` on Windows in a terminal (such as PowerShell) opened as administrator, since the game ignores its keys otherwise. Then switch to the game, take out the instrument, and press Scroll Lock to start.

## Converting a song

```sh
uv run lyre.py song.mid                   # Windsong Lyre
uv run lyre.py song.mid --horn            # Nightwind Horn
uv run lyre.py song.mid --ukulele chords  # Ukulele, with chords
uv run lyre.py song.mid --ukulele notes   # Ukulele, single notes only
```

The command prints the name of the chart that it writes, such as `song.horn.md`.

### Options

These can be combined, such as `--horn --hold --midi`.

| Option | Use |
|---|---|
| `--midi` | Also write a MIDI file, to listen to the result before playing it. |
| `--list-parts` | List the parts (tracks) of the song with their numbers. |
| `--parts 0 5` | Convert only these parts. In a song with many instruments, usually choose the main melody and one or two parts with its chords or accompaniment. Default: all parts except drums. |
| `--melody 0` | Tell which of the converted parts has the main melody. The others stay as accompaniment. Default: the highest note at each moment, from any of the converted parts. |
| `--hold` | Hold long notes on the horn. Add it when the song has few notes at a time, and leave it out when the notes are dense, since they blur. |
| `--octaves` | Try this when the melody of a passage sounds broken, and keep the version that sounds better. |
| `-o easy.md` | Choose the name of the chart. |

### Charts to play by hand

Add `--human` for a chart that is easy to read, and `--max-keys` to limit the keys pressed at once.

```sh
uv run lyre.py song.mid --human --max-keys 2
```

[docs/charts.md](docs/charts.md) explains how to read it.

### After converting

- The song may sound higher or lower than the original, since it has to fit the instrument.
- If `lyre.py` prints `the melody leaves the range in bars ...`, listen to those bars, since the tune may have changed there. Try `--melody` or `--octaves`, or edit the MIDI file.

## Playing in the game

| Action | Key |
|---|---|
| Start or continue | Turn Scroll Lock on in the game |
| Pause | Turn Scroll Lock off |
| Quit | Press Ctrl+C in the terminal |

At the end of the song, `play.py` turns Scroll Lock off and quits.

### Options

Put them after the chart, such as `uv run play.py song.md -s 1.2 -r`.

| Option | Use |
|---|---|
| `-s 1.2` | Play faster, or slower with a number below 1. |
| `-f 1:23` | Start from this time of the song. |
| `-f b15:3` | Start from bar 15 beat 3, as a MIDI editor counts them. `b15` and `b15:3:240` (with ticks) work as well. |
| `-r` | Vary the timing slightly, so that it sounds more like a person. Leave it out when you play with others, since the song can drift by up to about 0.3 seconds. |
| `-r 482913` | Repeat a variation by the seed that `-r` printed. |

### Pressing the rhythm yourself

With `-k`, you press one key in the rhythm of the song, and `play.py` plays the right notes.

```sh
uv run play.py song.md -k
```

| Action | Key |
|---|---|
| Play the next note or chord | `K`, `,` or space |
| Quit | `` ` `` |

Scroll Lock has no effect here, and `-s` and `-r` cannot be used. If the song ends with a held note, press once more to release it.

### Problems

- If the game does not react, open the terminal as administrator, and check that Scroll Lock is on and the game window is active.
- If the time in the terminal stops while the song goes on, press Esc in the terminal.

## More

- To convert a chart copied from the community, save it as a text file and run `uv run lyre.py copy.txt`. [docs/community-charts.md](docs/community-charts.md) describes its format.
- To let an AI arrange a song, have it read [AGENTS.md](AGENTS.md) first, which lists the documents that it needs.
- To learn how the conversion works, read [docs/conversion.md](docs/conversion.md).
