# lyre

`lyre.py` converts a MIDI file or a chart copied from the community into a key chart for the Windsong Lyre, the Nightwind Horn or the Ukulele in Genshin Impact, written for `play.py` or for a human to read, and optionally renders the chart back to MIDI for listening. `play.py` plays a chart in the game.

```sh
uv run lyre.py song.mid                             # writes song.md
uv run lyre.py song.mid --human                     # writes song.human.md
uv run lyre.py song.mid --midi                      # writes song.md and song.lyre.mid
uv run lyre.py song.mid --horn --max-keys 2 --hold  # writes song.horn.max2.hold.md
uv run lyre.py song.mid --max-keys 2 -o easy.md     # writes easy.md
uv run lyre.py song.mid --horn --octaves            # writes song.horn.octaves.md
uv run lyre.py song.mid --ukulele chords            # writes song.ukulele.chords.md
uv run lyre.py song.mid --list-parts                # lists the parts to pick with --parts
uv run lyre.py copy.sh                              # reads a community chart, writes copy.md
uv run lyre.py song.mid --parts 0 5                 # writes song.parts0+5.md
uv run lyre.py song.mid --melody 0                  # writes song.melody0.md
uv run play.py song.md                              # plays song.md in the focused window
uv run play.py song.md -f 1:23                      # plays song.md from 1:23
uv run play.py song.md -f b15:3                     # plays song.md from bar 15 beat 3
uv run play.py song.md -r                           # varies the timing a little at random
./check.sh                                          # ruff, pyright, pytest
```

## Instruments

The lyre has the 21 white keys C3 to B5. `QWERTYU` plays C5 to B5, `ASDFGHJ` C4 to B4, `ZXCVBNM` C3 to B3. The horn has only the upper two rows, C4 to B5. The lyre plucks, while the horn sounds for as long as a key is held, and each held key releases on its own.

The ukulele plucks as well. `ASDFGHJ` plays C5 to B5 and `ZXCVBNM` C4 to B4, one row below the same notes on the horn. Each key of `QWERTYU` strums a chord, in this order C, Dm, Em, F, G, Am and G7. `--ukulele chords` plays the same notes as `--horn` and adds a chord key where the song itself strikes that chord in a recurring rhythm. `--ukulele notes` leaves the chord keys out.

## Chart format

A chart is a text file in Markdown, with the song title as its heading, a line giving the starting tempo, time signature, ticks per beat of the source MIDI and transpositions, and the keys in a code block. A `/` closes every beat of the time signature, a line is one bar, and a blank line follows every four bars. Each key, parenthesized chord, or space is one slot, and a space is a slot with nothing pressed. A beat is split evenly among its slots, so each beat has its own grid. An uppercase letter presses a key. A lowercase letter releases that key, which stays down from its press until then, and a press with no release before the next press of the same key is a tap. In a slot, releases come before presses. A marker such as `<150>` before a slot sets the tempo in BPM, in quarter notes per minute as MIDI counts it, from that slot on. In 4/4, the bar

```
(AQ)Q/TQ/R/EFG/
```

presses C4 and C5 together, then C5, G5 and C5 on the following eighth notes, F5 for a beat, and E5, F5 and G5 as a triplet, all as taps. The bar

```
(AQ)(aq)Qq/Q(qW)/ w/ /
```

presses C4 and C5 together and then C5 again, each held for a sixteenth note, then holds C5 for an eighth note and D5 for a quarter note.

`--human` writes a chart to read and play by hand. Every beat has the same slots, the tempo line also gives the length of a slot, all keys are taps, and tempo changes are left out, so `--hold` is rejected. The bar above with the triplet becomes

```
(AQ)  Q  /T  Q  /R     /E F G /
```

with one slot a 1/24 note. `play.py` reads both formats.

## Conversion

1. Each channel of each track is a part, and channel 10 holds drums, which are left out. All notes of the parts chosen with `--parts`, or of every part by default, are collected with their onsets and ends.
2. Each beat is shifted by a semitone count in -24..24. The shifts leave the fewest notes on black keys, then the fewest melody notes outside the range, then the fewest notes outside the range, preferring the smallest shift on remaining ties. A song in one key keeps one shift. A modulation lasting several bars gets its own shift, while a chromatic run or a few borrowed chords stay on the shift around them. The chart lists each change after the first shift, such as `transposed +5 semitones, -8 from bar 19 beat 3`. Parts that mostly strike in different bars, such as two soloists taking turns, are also shifted by octaves of their own where one shift would leave one of them outside the range. The chart lists such a part by its number in `--list-parts`, such as `part 1 by another -12`. An accompaniment plays along with every soloist and keeps them all on one shift, so pick the soloists alone with `--parts`. The highest sounding notes are taken for the melody. Where the melody rests, these belong to the accompaniment, and in a song whose melody lies far above its accompaniment that can cost the melody an octave. `--melody` takes the melody from the given parts alone, in this step and the next. With `--octaves`, the shift may also change by whole octaves, so a passage that crosses an edge of the range, such as a chorale around C4 on the horn, moves whole and keeps its voicing. On some songs it also moves passages that should stay, so compare the charts with and without it by listening.
3. Notes still outside the range are folded by octaves into it. The range is C3 to B5, or C4 to B5 with `--horn` and `--ukulele`. A folded note is dropped where it would cover the melody, as a bass note folded above a low melody does, or where it would only strike again a key on which a note already in the range still sounds. Where a line doubled in octaves leaves the range at the top, the whole phrase keeps only its lower octave. `lyre.py` prints the bars where the melody leaves the range, since a melody folded for a few notes changes its tune and may need an edit by hand. Below the range it counts only the melody of the `--melody` parts, since the highest sounding notes there usually belong to the accompaniment.
4. Each note still on a black key moves one semitone down or up, whichever clashes less with the white-key notes whose onsets lie within one beat, weighted by time distance. The interval roughness table is `ROUGHNESS` in `lyre.py`.
5. Each beat gets the coarsest grid (1, 2, 3, 4, 6, 8, 12 or 16 slots) that puts every onset in the beat within 1/32 of a quarter note of a slot, and with `--hold` every note end in it as well. A passage gets no finer grid than it uses, and a few irregular notes widen only their own beats. With `--human`, the whole song gets the one grid that fits every onset, so that a slot always has the same length. Notes that fall into the same slot and key merge into one press. Tempo changes move to the nearest slot of their beat.
6. With `--max-keys N`, a press with more than N keys keeps its top voice as the melody, then the bass, then the inner voices that add the most harmony. Among inner voices, those doubling a pitch class are removed first, then those a perfect fifth above another chord tone, then those nearest the top. Removed notes are dropped rather than delayed, so every kept note stays on its original onset.
7. Every press is a tap, or with `--hold` the key stays down until the latest end among its merged notes, placed on the grid like an onset. A key pressed again is released at that press, and a note that ends within the grid tolerance of its onset stays a tap. `--max-keys` limits the keys pressed in one slot, and keys held from earlier slots do not count toward it.

With `--ukulele chords`, a chord key is added to the notes of a slot where the source strikes exactly the notes of its chord at once, in any octaves, and the bar before or after has such a chord within a sixteenth note of the same place. Chords less than a beat apart, or a dotted quarter in 6/8, 9/8 and 12/8, are thinned to the ones on a beat, and then to the earlier ones. The bar lines have to be right for this, so a performance recorded without a metronome gets few or misplaced chords.

`--max-keys` does not apply to `--ukulele chords`, and `--hold` does not apply to the ukulele, since a held key sounds as long as a tap there.

Only the first time signature is used for bar lines.

## Community charts

An input without a `.mid` or `.midi` suffix is a chart copied from the community, which has no durations. Each line is stripped, and only the capital letters of the 21 keys, chords of them in parentheses and spaces count, so Chinese headings and dashes in the copy are ignored, and `#` starts a comment. Put `#` before a heading that contains one of those letters or a space. A key or chord takes 0.15 s, a space 0.1 s. Keys inside `{}`, `【】` or `[]` take half the key time, on the guess that they mark a fast run or an arpeggio, and each bracket must close on its line. A key becomes a sixteenth note, so the chart gets the tempo at which four keys fill a beat, 100 BPM by default.

A tempo marker such as `<73>`, written as in the chart format above, reads the rest of the chart as beats from that slot on. Each separator closes a beat, which splits evenly among its keys, chords and spaces, and brackets change nothing. Spaces starting a line are slots of its first beat, and only the end of a line is stripped. Further markers change the tempo at their slot, so a ritardando is written as in a key chart. Markers are written by hand, since many copies with separators lost too many spaces to be read as beats. A beat whose slot count differs from the most common one and that has a key after its first slot stops the conversion with its line, because its missing spaces could have stood anywhere in it. A beat with only its first slot pressed is a rest and passes.

Lines starting with `@` are directives:

- `@note_delay S` and `@space_delay S` set the time of a key and a space in seconds, and return from beats to fixed times. `S` is a decimal or a fraction without spaces, such as `0.15` or `1/8`.
- `@clear` drops everything before it.
- `@bar_sep 'S'` sets the separator, `/` by default. It splits bars for `@break_after`, and beats after a tempo marker.
- `@break_after N` adds a space after each bar made of exactly N keys and spaces, which separates runs of single notes. It is rejected in beats.

The keys then go through steps 2 to 7 above as one part in 4/4. Onsets that would need more than 16 slots in a beat, such as a space and a bracketed key in one beat at the default times, move by up to 1/32 beat. A chart whose default path is its input, such as `copy.md`, needs `-o`.

The preview MIDI written with `--midi` is named after the chart, such as `song.human.lyre.mid` beside `song.human.md`. It follows the grid of the chart, keeps the original tempo map and plays every press on a General MIDI harp, or on a nylon guitar with `--ukulele`. A held key sounds until its release, and a tap rings for a quarter note or until the same key is pressed again. The ring of a quarter note is an estimate, since each instrument in the game decays differently. Every tap rings equally long, so a song whose melody outlasts the notes around it, such as half-beat melody notes over an arpeggio of sixteenths, loses that contrast in the preview and in the game alike. `--horn --hold` keeps it.

## Playing

`play.py` sends key presses to the focused window. The game runs on Windows and only accepts them from a process with administrator rights. The keys of a chord go down together. A held key goes up at least `REPRESS_GAP` in `play.py` before its next press, since the game drops a press that follows a release of the same key too closely.

The song plays while Scroll Lock is on and pauses while it is off. At launch, `play.py` turns off Scroll Lock if it was left on, so switch to the game and turn it on there to start the song at once. A pause releases the held keys, and they stay up after it. `-f`, or `--from`, starts from a time such as `1:23` (minutes and seconds) or `83` (seconds), or from a position such as `b15`, `b15:3` or `b15:3:240` (bar, beat and tick), and leaves out every key pressed before it, even one still held there. Bars, beats and ticks count as a sequencer such as Cakewalk shows them for the source or preview MIDI. After a change of time signature in the source, they no longer agree, since the chart keeps the first one. A tick needs a chart that gives its ticks per beat, so convert the source of an older chart again. A song played to its end turns Scroll Lock off, so the next song waits for it.

The terminal shows the position and the length of the song up to its last note, such as `1:23 / 4:21`, on one line updated every second of the song. In the legacy Windows console, a click into the window can start a text selection, which freezes this line until Esc is pressed there, while the song goes on. `play.py` then also waits for the Esc before it exits.

`-s` multiplies every tempo of the chart, such as `-s 0.8` to play it slower, while `REPRESS_GAP` keeps its length. The position, the length and `-f` always count time at the tempo of the chart, so a position means the same place in the song at every speed.

`-r`, or `--random`, varies the timing a little at random, so the song sounds slightly different each time, as if played by hand. It prints a seed such as `seed 482913`, and `-r 482913` plays the same chart the same way again at the same speed, from any start. The tempo slows down by up to 4% and speeds up by up to 6%, in smooth stretches that make up for each other every 10 to 20 seconds of the chart. The song may be up to about 0.3 seconds of the chart early or late in between, so leave `-r` out to play along with others or with a recording. Each note also moves by up to a fifth of the shorter gap beside it, and by at most 30 ms at any speed, so a fast run stays even. Neighbouring notes tend to move the same way, as a player who is early stays early for some notes. The keys of a chord move together. `-r` cannot be combined with `-k`, where your own presses set the timing.

With `-k`, each press of `K`, `,` or space sends the next key or chord after the releases before it, `REPRESS_GAP` later where it repeats a key released just then, rests are skipped, `` ` `` quits, and Scroll Lock has no effect. While it waits for a trigger, it shows the position of the latest press. The releases after the last press need one more trigger.

Keys still down are released when playing stops.
