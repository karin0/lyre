# Community charts

An input passed to [lyre.py](../lyre.py) without a `.mid` or `.midi` suffix is read as a text chart copied from the community, which has no built-in durations.

```sh
uv run lyre.py copy.txt
```

A chart whose default output path matches its input (such as `copy.md`) requires `-o` to choose a different output path.

## Fixed-time mode

By default, `lyre.py` assigns fixed times to keys and spaces:

- Each line is stripped. Only the capital letters of the 21 keys, parenthesized chords of them (full-width parentheses `（）` are also accepted), and spaces count, so Chinese headings and dashes in the copy are ignored.
- `#` starts a comment. Put `#` before a heading that contains one of the 21 capital letters or a space.
- A key or chord takes 0.15 s, and a space takes 0.1 s.
- Keys inside `{}`, `【】`, or `[]` take half the key time, on the guess that they mark a fast run or an arpeggio. Each bracket must close on its line.
- A key becomes a sixteenth note, so the chart gets the tempo at which four keys fill a beat (100 BPM by default).

## Beat mode and tempo markers

A tempo marker such as `<73>`, written as in the [chart format](charts.md#chart-format), switches `lyre.py` to reading the rest of the chart as beats from that slot on:

- Each separator (`/` by default) closes a beat, which splits evenly among its keys, chords, and spaces. Brackets have no effect in beat mode.
- Spaces starting a line are slots of its first beat, and only the end of a line is stripped.
- Further markers change the tempo at their slot, so a ritardando is written as in a key chart.
- Markers are written by hand, since many copies with separators lost too many spaces to be read as beats.
- A beat whose slot count differs from the most common slot count and that has a key after its first slot stops the conversion with its line number, since its missing spaces could have stood anywhere in it. A beat with no key after its first slot passes, since lost spaces do not change it.

## Directives

Lines starting with `@` are directives:

- `@note_delay S` and `@space_delay S` set the time of a key and a space in seconds, and return from beat mode to fixed times. `S` is a decimal or a fraction without spaces, such as `0.15` or `1/8`.
- `@clear` drops everything before it.
- `@bar_sep 'S'` sets the separator, `/` by default. It splits bars for `@break_after`, and beats after a tempo marker.
- `@break_after N` adds a space after each bar made of exactly `N` keys and spaces, which separates runs of single notes. It is rejected in beat mode.

## Conversion

After parsing, the keys go through steps 2 to 7 of [conversion.md](conversion.md#conversion-steps) as a single part in 4/4. Onsets that would need more than 16 slots in a beat (such as a space and a bracketed key in one beat at the default times) move by up to 1/32 beat.
