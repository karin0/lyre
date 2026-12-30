# Key charts and playing by hand

This document describes the key chart format written by [lyre.py](../lyre.py) and read by [play.py](../play.py), along with the options for charts meant to be played by hand.

## Key layouts

- Windsong Lyre: `QWERTYU` plays C5 to B5, `ASDFGHJ` plays C4 to B4, `ZXCVBNM` plays C3 to B3.
- Nightwind Horn: `QWERTYU` plays C5 to B5, `ASDFGHJ` plays C4 to B4.
- Ukulele: `ASDFGHJ` plays C5 to B5, `ZXCVBNM` plays C4 to B4 (one row below the same notes on the horn), and `QWERTYU` strums the chords C, Dm, Em, F, G, Am, and G7 in that order.

## Chart format

A chart is a Markdown file containing:

- The song title as a `#` heading.
- A header line giving the starting tempo in BPM, the time signature, the ticks of the source MIDI in one beat of that time signature, and the transpositions (plus per-part octave shifts).
- The keys in a fenced code block.

Inside the code block:

- A `/` closes every beat of the time signature.
- Each line is one bar, and a blank line follows every four bars.
- Each key, parenthesized chord, or space is one slot, and a space is a slot with no key pressed.
- A beat splits evenly among its slots, so each beat has its own grid.
- An uppercase letter presses a key. A lowercase letter releases that key, which stays down from its press until then. A press with no release before the next press of the same key is a tap. In a slot, releases come before presses.
- A marker such as `<150>` before a slot sets the tempo in BPM (in quarter notes per minute, as MIDI counts it) from that slot on.

In 4/4, the bar

```
(AQ)Q/TQ/R/ERT/
```

presses C4 and C5 together, then C5, G5, and C5 on the following eighth notes, F5 for a beat, and E5, F5, and G5 as a triplet, all as taps. The bar

```
(AQ)(aq)Qq/Q(qW)/ w/ /
```

presses C4 and C5 together and C5 again, each held for a sixteenth note, and holds C5 for an eighth note and D5 for a quarter note.

## Charts to play by hand

Use `--human` to write a chart for reading and playing by hand:

```sh
uv run lyre.py song.mid --human
```

In a `--human` chart, every beat has the same number of slots (the finest grid needed by the song), the header line also gives the length of a slot, all keys are taps, and tempo changes are left out. Because all keys are taps, `--hold` is rejected with `--human`. The 4/4 bar with the triplet above becomes

```
(AQ)  Q  /T  Q  /R     /E R T /
```

with one slot equal to a 1/24 note. `play.py` reads both the standard format and the `--human` format.

Use `--max-keys N` (from 1 to 21) to limit how many keys are pressed at once in a single slot. This option is meant for charts played by hand, since too many simultaneous keys are hard to press and can also conflict on a keyboard. Held keys from earlier slots do not count toward the limit. `--max-keys` does not apply to `--ukulele chords`. See [conversion.md](conversion.md#conversion-steps) for how voices are prioritized when thinning a chord.

```sh
uv run lyre.py song.mid --human --max-keys 2
uv run lyre.py song.mid --horn --max-keys 2 --hold
```
