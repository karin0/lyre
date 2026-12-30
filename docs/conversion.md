# Conversion and arrangement design

The Windsong Lyre has three octaves (C3 to B5), and the Nightwind Horn and the Ukulele have two (C4 to B5), all without black keys, while most songs span more. This document describes the full conversion pipeline in [lyre.py](../lyre.py), its preview MIDI output, and the design reasons and rejected alternatives behind `choose_transposes`, `drop_folds`, `drop_doublings`, and `strum`.

## Conversion steps

1. Collect parts and notes. Each channel of each track is a part, and channel 10 holds drums, which are left out. `lyre.py` collects all notes with their onsets and ends from the parts chosen with `--parts`, or from every part by default.
2. Choose transpositions and part shifts. Each beat is shifted by a semitone count in -24..24. The shifts leave the fewest notes on black keys, then the fewest melody notes outside the range, then the fewest notes outside the range, preferring the smallest shift on remaining ties. A song in one key keeps one shift. A modulation lasting several bars gets its own shift, while a chromatic run or a few borrowed chords stay on the shift around them. The chart header lists each change after the first shift, such as `transposed +5 semitones, -8 from bar 19 beat 3`. Parts that mostly strike in different bars, such as two soloists taking turns, are also shifted by octaves of their own where one shift would leave one of them outside the range. The chart header lists such a part by its number in `--list-parts`, such as `part 1 by another -12`. An accompaniment plays along with every soloist and keeps them all on one shift, so pick the soloists alone with `--parts`. The highest sounding notes are taken for the melody. Where the melody rests, those belong to the accompaniment, and in a song whose melody lies far above its accompaniment that can cost the melody an octave. `--melody` takes the melody from the given parts alone, in this step and the next. With `--octaves`, the shift may also change by whole octaves, so a passage that crosses an edge of the range, such as a chorale around C4 on the horn, moves whole and keeps its voicing. On some songs it also moves passages that should stay, so compare charts with and without it by listening.
3. Fold notes into range and drop conflicts. Notes still outside the range are folded by octaves into it (C3 to B5 for the lyre, C4 to B5 for `--horn` and `--ukulele`). A folded note is dropped where it would cover the melody, as a bass note folded above a low melody does, or where it would strike again a key on which a note already in the range still sounds. Where a line doubled in octaves leaves the range at the top, the whole phrase keeps only its lower octave. `lyre.py` prints to stderr the bars where the melody leaves the range, since a melody folded for a few notes changes its tune and may need an edit by hand. Below the range it counts only the melody of the `--melody` parts, since the highest sounding notes there usually belong to the accompaniment.
4. Resolve remaining black keys. Each note still on a black key moves one semitone down or up, whichever clashes less with the white-key notes whose onsets lie within one beat, weighted by time distance. The interval roughness table is `ROUGHNESS` in [lyre.py](../lyre.py).
5. Quantize to a beat grid. Each beat gets the coarsest grid (1, 2, 3, 4, 6, 8, 12, or 16 slots) that puts every onset in the beat within 1/32 of a quarter note of a slot, and with `--hold` every note end in it as well. A passage gets no finer grid than it uses, and a few irregular notes widen only their own beats. With `--human`, the whole song gets one grid that fits every onset, so a slot always has the same length. Notes that fall into the same slot and key merge into one press. Tempo changes move to the nearest slot of their beat.
6. Limit simultaneous keys (`--max-keys N`). A press with more than `N` keys keeps its top voice as the melody, then the bass, then the inner voices that add the most harmony. Among inner voices, those doubling a pitch class are removed first, then those a perfect fifth above another chord tone, then those nearest the top. Removed notes are dropped rather than delayed, so every kept note stays on its original onset.
7. Assign taps or holds. Every press is a tap, or with `--hold` the key stays down until the latest end among its merged notes, placed on the grid like an onset. A key pressed again is released at that press, and a note that ends within the grid tolerance of its onset stays a tap. `--max-keys` limits the keys pressed in one slot, and keys held from earlier slots do not count toward it.

Only the first time signature in the source MIDI is used for bar lines.

### Ukulele chord keys

With `--ukulele chords`, a chord key (`QWERTYU`) is added to the notes of a slot where the source strikes exactly the notes of its chord at once, in any octaves, and the bar before or after has such a chord within a sixteenth note of the same place. Chords less than a beat apart, or a dotted quarter in 6/8, 9/8, and 12/8, are thinned to the ones on a beat, and then to the earlier ones. The bar lines must align with the music for this, so a performance recorded without a metronome gets few or misplaced chords.

`--max-keys` does not apply to `--ukulele chords`, and `--hold` does not apply to `--ukulele`, since a held key sounds as long as a tap on the ukulele.

### MIDI preview

The preview MIDI written with `--midi` is named after the chart, such as `song.human.lyre.mid` beside `song.human.md`. It follows the grid of the chart, keeps the original tempo map, and plays every single-note press on a General MIDI harp, or on a nylon guitar with `--ukulele` (with ukulele chord strums on a separate steel-guitar track). A held key sounds until its release, and a tap rings for a quarter note or until the same key is pressed again. The quarter-note ring is an estimate, since each instrument in the game decays differently. Every tap rings equally long, so a song whose melody outlasts the notes around it, such as half-beat melody notes over an arpeggio of sixteenths, loses that contrast in both the preview and the game. `--horn --hold` keeps it.

## The skyline as the melody

A MIDI file does not mark its melody, so the conversion takes the skyline, the notes with no sounding note above them at their onsets, for the melody. This is a rough approximation. On POP909, a set of 909 pop piano arrangements with annotated melodies, about half of the notes that this kind of skyline selects are outside the melody (Kosta et al., ISMIR 2022, table 2). It fails in two typical ways:

- Where the melody rests, the skyline holds the bass or the arpeggio.
- Where the melody runs under a chord tone, the skyline holds the chord tone.

Any rule that reads the skyline must still give an acceptable result in both cases. Most of the rejected rules below failed in one of them.

`--melody` names the parts that carry the melody, and is set by hand. A part that tops every onset may still hand the melody to another part for whole passages, and telling such a passage from a rest inside a phrase would take a window length that no value fits in general.

Trained models find the melody more reliably. They would add a machine learning framework and a training step to a script that has neither, and would still leave the octave of each passage to a rule.

## Choosing the shifts

The order of the costs follows from what each compromise does to the music. A note on a black key has to change its pitch class, while a note outside the range only changes its octave, so black keys weigh more. A melody folded at the edge of the range breaks its intervals, while a folded accompaniment mostly keeps its harmony, so the melody weighs more than the other notes.

Soloists who take turns may play an octave apart, and a shift for the whole song then leaves one of them outside the range. The parts that strike in the same bars form an ensemble, and each ensemble gets its own octave. Comparing the time for which the parts sound was rejected, since the hands of an accompaniment can strike in turn without sounding together, and the last note of a soloist can sound on under the next one. A whole part moves even to save a single note, unlike a passage, since it does not leap within the tune. For the same reason it moves by default, while passages move only with `--octaves`.

An accompaniment joins all parts into one ensemble. Giving each soloist an octave of their own over a shared accompaniment has not been tried, since no song needed it so far.

`--octaves` lets a passage move by whole octaves. It is an option, since it also moves passages whose skyline is the bass or an inner voice, and only listening tells whether the result is better.

Several beats often tie as the place to change the shift. Moving the change to the longest gap between melody notes, and to a bar line among equal gaps, was tried and rejected. The longest gap can come before the last chord of a phrase, which then takes the shift of the next phrase and loses its top note. Allowing a change by octaves only where the melody rests for a beat was rejected as well. In most songs hardly any of the changes that `--octaves` makes fall on such a rest, and a soloist can enter under the last note of another without one.

## Folding note by note

A note that is still outside the range is folded by octaves on its own, even though a melody that leaves the range for a few notes breaks at each of them. Moving the whole bar or passage by an octave by default was tried in several forms, and made more songs worse than better. Where the melody rests, such a rule moves the passage for the sake of its bass, and a moved passage usually leaps at both of its ends. Moving only the runs of single notes in one part whose steps folding reverses was rejected as well. Such a run may be the melody itself, and the melody then sounds worse although its steps go the right way again.

Where two notes below the range fold onto one key, the later one is kept even while the earlier one sounds. Dropping it was rejected, since the bass voices below the range overlap throughout a dense arrangement, and their rhythm would thin out.

## Notes folded above the melody

An accompaniment note below the range can fold above the melody and take over its line. No rule that reads a single onset can tell it from a melody note under a chord tone, which has to be kept. The conversion therefore uses the following signs:

- The distance in the source. A note a perfect fifth or more below the top note of its onset is accompaniment.
- The previous melody note. A closer note may be the melody, which usually moves by the smaller step.
- The length of the top note. A note held for a beat or more is the melody over the notes struck under it. A shorter one may belong to an arpeggio shared by both hands, where dropping notes leaves holes.

In a recorded performance, the notes of one chord can start a few ticks apart, and these rules then judge them as separate onsets. Judging the notes within the grid tolerance as one onset was tried and rejected, since it made no audible difference and every step would have to carry a second onset time for each note.

A bass note struck alone has no top note to compare with, so it may still fold into the melody. Dropping every such note was rejected, since a steady bass line then loses only the notes that stand between higher ones and turns uneven.

## Chord keys of the ukulele

A chord key only doubles notes that the song strikes at that moment. It strums brighter than single notes and slightly louder than its own notes played singly, so it works as an accent over them. The rule is in `strum`.

- Playing the accompaniment on the chord keys, with the melody as the only single notes, was rejected. An accompaniment is often an arpeggio that never strikes a whole chord at once, so nearly all of its chords would be additions, and they sound like additions wherever they are placed.
- Replacing the notes of a struck chord by its key was rejected, since the sudden change from single notes to a strum stands out. The single notes therefore continue under it.
- Choosing the strong beats of the time signature was rejected, since at most about half of the chords that a song strikes fall on them, and a syncopated song would lose its own accents. A chord that recurs in the next bar belongs to the rhythm of the song, while a single one sounds accidental.
- Strums half a beat apart blur into one another, even where the song strikes its chords that closely.

## Quiet voices above the melody

The instruments have no dynamics, so a quiet voice above the melody sounds as loud as the melody and hides it. Dropping the notes that are much quieter than a note sounding below them works only in a file that gives each instrument its own constant velocity. In a recorded performance the velocities follow the player's touch, and the rule cuts holes into a melody that continues in soft repeated notes. The conversion therefore ignores velocities.
