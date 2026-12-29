# Melody and range

The lyre has three octaves, and the horn and the ukulele have two, all without black keys, while most songs span more. This document explains how `lyre.py` decides which notes keep their place when a song does not fit, in steps 2 and 3 of the conversion in the [README](../README.md#conversion), and which alternatives were tried and rejected. The rules themselves are in `choose_transposes`, `drop_folds` and `drop_doublings`.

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

Any accompaniment joins all parts into one ensemble. Giving each soloist an octave of their own over a shared accompaniment has not been tried, since no song needed it so far.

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
