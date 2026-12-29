from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import mido
import pytest

import lyre
import play

from lyre import Chart, Instrument, Note, Part, Song

TPB = 480
KEY_OF = {p: k for k, p in lyre.LYRE.pitches.items()}


def song(notes: tuple[Note, ...], tempos: tuple[tuple[int, int], ...] = ((0, 500_000),)) -> Song:
    return Song((Part(0, '', 0, None, notes),), TPB, tempos, (4, 4))


def tap(tick: int, pitch: int) -> Note:
    return Note(tick, pitch, tick + TPB // 4)


def transposes(
    notes: tuple[Note, ...], instrument: Instrument, *, octaves: bool = False
) -> tuple[tuple[int, int], ...]:
    line = lyre.skyline(notes, TPB // 32)
    return lyre.choose_transposes(notes, line, instrument.lowest, TPB, octaves=octaves).transposes


def chart(
    events: tuple[tuple[Fraction | int, tuple[tuple[str, Fraction | int], ...]], ...],
    tempos: tuple[tuple[Fraction | int, int], ...] = ((0, 500_000),),
) -> Chart:
    return Chart(
        tuple((Fraction(at), tuple((k, Fraction(n)) for k, n in keys)) for at, keys in events),
        tuple((Fraction(at), tempo) for at, tempo in tempos),
        TPB,
        4,
        ((Fraction(0), 0),),
        (),
        (),
        song(()),
        lyre.LYRE,
    )


def test_key_map_covers_white_keys_c3_to_b5():
    pitches = lyre.LYRE.pitches
    assert [pitches[k] for k in 'ZAJQU'] == [48, 60, 71, 72, 83]
    assert len(pitches) == 21


def test_g_major_moves_to_c_major():
    g_major = tuple(tap(i * TPB, p) for i, p in enumerate((55, 57, 59, 60, 62, 64, 66, 67)))
    assert transposes(g_major, lyre.LYRE) == ((0, 5),)


G_MAJOR = (55, 57, 59, 60, 62, 64, 67, 66)
A_FLAT_MAJOR = (56, 58, 60, 61, 63, 65, 67, 68)


def test_key_change_shifts_the_passage_after_it():
    # Four bars of G major, then four of A flat major, one note per beat. One shift for both
    # would leave 20 or 24 notes on black keys, more than a change of shift costs.
    pitches = G_MAJOR * 4 + A_FLAT_MAJOR * 4
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(pitches))
    text = lyre.render(lyre.arrange(song(notes)), 't')
    assert text.split('\n')[2] == (
        '120 BPM, 4/4, 480 ticks per beat, transposed +5 semitones, +4 from bar 9 beat 1.'
    )
    assert lyre.arrange(song(notes)).events[32] == (32, (('A', 0),))


def test_brief_chromatic_passage_keeps_the_shift():
    pitches = G_MAJOR * 4 + A_FLAT_MAJOR + G_MAJOR * 4
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(pitches))
    assert transposes(notes, lyre.LYRE) == ((0, 5),)


def test_out_of_range_is_folded_by_octaves():
    assert lyre.fold(36, lyre.LYRE.lowest) == 48
    assert lyre.fold(95, lyre.LYRE.lowest) == 83
    assert lyre.fold(60, lyre.LYRE.lowest) == 60
    assert lyre.fold(50, lyre.HORN.lowest) == 62


def test_accidental_takes_the_consonant_neighbour():
    # A#3 under F5: A3 forms a major third with F, B3 a tritone.
    notes = (tap(0, 58), tap(0, 77))
    assert lyre.resolve(notes, TPB) == (tap(0, 57), tap(0, 77))


def test_grid_is_the_coarsest_that_fits_every_onset():
    assert lyre.choose_division((0, 240), TPB, TPB // 32) == 2
    assert lyre.choose_division((0, 120), TPB, TPB // 32) == 4
    assert lyre.choose_division((0, 160, 320), TPB, TPB // 32) == 3
    assert lyre.choose_division((5, 470), TPB, TPB // 32) == 1


def test_each_beat_gets_its_own_grid():
    notes = (tap(0, 60), tap(0, 64), tap(240, 67), tap(TPB + 160, 65), tap(4 * TPB, 72))
    body = lyre.render(lyre.arrange(song(notes)), 't').split('```\n')[1]
    assert body == '(AD)G/ F / / /\nQ/ / / /\n'


def test_human_chart_shares_one_grid_and_leaves_out_tempo_changes():
    notes = (tap(0, 60), tap(0, 64), tap(240, 67), tap(TPB + 160, 65), tap(4 * TPB, 72))
    chart = lyre.arrange(song(notes, ((0, 500_000), (TPB, 400_000))), uniform=True)
    text = lyre.render(chart, 't', human=True)
    assert text.split('\n')[2] == (
        '120 BPM, 4/4, 480 ticks per beat, one slot = 1/24 note, transposed +0 semitones.'
    )
    assert (
        text.split('```\n')[1] == '(AD)  G  /  F   /      /      /\nQ     /      /      /      /\n'
    )


def test_preview_midi_matches_chart(tmp_path: Path):
    path = tmp_path / 'out.mid'
    lyre.write_midi(chart(((0, (('A', 0), ('D', 3))), (1, (('A', 0),)), (4, (('Q', 0),)))), path)
    tick = 0
    starts: list[tuple[int, int]] = []
    ends: dict[int, list[int]] = {}
    for msg in mido.MidiFile(path).tracks[0]:
        tick += msg.time
        match msg:
            case mido.Message(type='note_on', note=pitch):
                starts.append((tick, pitch))
            case mido.Message(type='note_off', note=pitch):
                ends.setdefault(pitch, []).append(tick)
            case _:
                pass
    assert sorted(starts) == [(0, 60), (0, 64), (TPB, 60), (4 * TPB, 72)]
    # A repeated key cuts off its own ring, and a held key sounds until its release.
    assert ends[60] == [TPB, 2 * TPB]
    assert ends[64] == [3 * TPB]


def test_thin_keeps_outer_voices():
    assert lyre.thin((52, 57, 60), 2) == (52, 60)
    assert lyre.thin((57, 60, 72), 2) == (57, 72)
    assert lyre.thin((52, 57, 60), 1) == (60,)
    assert lyre.thin((60, 64), 2) == (60, 64)


def test_thin_drops_doublings_then_fifths():
    # C3 E3 G3 C4 E4: E3 and C4 are doublings, the one nearer the top goes first.
    assert lyre.thin((48, 52, 55, 60, 64), 4) == (48, 52, 55, 64)
    assert lyre.thin((48, 55, 57, 64), 3) == (48, 57, 64)


def test_thin_keeps_the_last_copy_of_a_doubled_tone():
    # C3 F3 F4 G4 B4: once F4 is gone, F3 is no doubling, and the fifth G4 goes next.
    assert lyre.thin((48, 53, 65, 67, 71), 3) == (48, 53, 71)


def test_max_keys_caps_every_press():
    notes = tuple(tap(0, p) for p in (48, 52, 55, 60))
    assert lyre.arrange(song(notes), 2).events == ((0, (('Z', 0), ('A', 0))),)


def test_black_keys_outweigh_octave_folds():
    # A G major bass line under a melody with one F sharp and one C. Shifting by 10 folds nothing
    # but puts the C on a black key; shifting by 17 folds two notes and keeps every key white.
    pitches = (50, 52, 55, 59) * 5 + (60, 64, 66, 67, 71)
    g_major = tuple(tap(i * TPB, p) for i, p in enumerate(pitches))
    assert transposes(g_major, lyre.HORN) == ((0, 17),)


@pytest.mark.parametrize('length', [0, TPB // 4])
def test_horn_folds_the_accompaniment_before_the_melody(length: int):
    # A melody over C4..B5 above a C3 triad at every onset, also as the zero-length taps of a
    # community chart. Shifting by 12 would fold fewer notes but split the melody at C5.
    melody = (60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83)
    notes = tuple(
        Note(i * TPB, p, i * TPB + length)
        for i, top in enumerate(melody)
        for p in (48, 52, 55, top)
    )
    assert transposes(notes, lyre.HORN) == ((0, 0),)


def test_held_melody_folds_after_the_arpeggio_under_it():
    # Each melody note of C5..C6 is held for a beat over an arpeggio of G2, B2 and D3. Counting
    # the arpeggio as the top of its onsets would shift by 12 and fold most of the melody.
    melody = (72, 74, 76, 77, 79, 81, 83, 84)
    notes = tuple(
        n
        for i, top in enumerate(melody)
        for n in (
            Note(i * TPB, top, (i + 1) * TPB),
            *(tap(i * TPB + j * TPB // 4, p) for j, p in enumerate((43, 47, 50), 1)),
        )
    )
    assert transposes(notes, lyre.LYRE) == ((0, -12),)


# Two bars of C major in C3..B3, then two in C5..B5, one note per beat. On the horn, a single shift
# leaves one passage outside the range.
LOW_THEN_HIGH = (48, 50, 52, 53, 55, 57, 59, 55, 72, 74, 76, 77, 79, 81, 83, 79)


def test_octaves_move_a_passage_across_the_edge_of_the_range():
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(LOW_THEN_HIGH))
    moved = transposes(notes, lyre.HORN, octaves=True)
    assert moved == ((0, 12), (8, 0))


def test_octaves_charge_a_change_by_two_octaves_twice():
    # Between longer passages spanning C3..B5, a passage two octaves below the lyre would save one
    # note outside the range per beat. Its notes outnumber the cost of moving there and back by one
    # octave each way, but not by two.
    count = 3 * lyre.OCTAVE_CHANGE_COST
    around = tuple((48, 60, 72, 83, 71, 59)[i % 6] for i in range(2 * count))
    pitches = around + tuple((24, 26, 28, 29, 31, 33)[i % 6] for i in range(count)) + around
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(pitches))
    moved = transposes(notes, lyre.LYRE, octaves=True)
    assert moved == ((0, 0),)


# Four bars, one note per beat, over C4..E5 and with its phrase an octave higher.
SOLO = (60, 62, 64, 67, 69, 71, 72, 74, 76, 74, 72, 71, 69, 67, 64, 62)


def solo(index: int, bar: int, octave: int) -> Part:
    notes = tuple(tap((4 * bar + i) * TPB, p + 12 * octave) for i, p in enumerate(SOLO))
    return Part(index, '', index, None, notes)


def pitches_of(chart: Chart) -> list[int]:
    return [chart.instrument.pitches[k] for _, keys in chart.events for k, _ in keys]


def band(*parts: Part) -> Song:
    return Song(parts, TPB, ((0, 500_000),), (4, 4))


def test_a_soloist_taking_turns_moves_as_a_whole():
    # The second soloist enters on the last beat of the first one, an octave higher, and leaves
    # the horn for less than two changes of shift would cost.
    low, high = solo(0, 0, 0), solo(1, 4, 1)
    last = low.notes[-1]
    low = replace(low, notes=(*low.notes[:-1], replace(last, end=last.tick + 3 * TPB // 2)))
    again = replace(low, notes=low.notes + solo(0, 8, 0).notes)
    song = band(again, high)
    chart = lyre.arrange(song, instrument=lyre.HORN)
    assert pitches_of(chart) == [*SOLO, *SOLO, *SOLO]
    assert chart.part_shifts == ((1, -12),)
    assert chart.folded_melody == ()
    assert 'transposed +0 semitones, part 1 by another -12.' in lyre.render(chart, 't')


def test_a_soloist_in_the_range_stays():
    song = band(solo(0, 0, 0), solo(1, 4, 1))
    assert lyre.arrange(song).part_shifts == ()


def test_parts_that_play_together_move_together():
    # The hands of a waltz strike in turn. A flute doubles the oboe that takes turns with them.
    bass = Part(0, '', 0, None, tuple(tap(3 * i * TPB, 48) for i in range(8)))
    chords = Part(
        1, '', 1, None, tuple(tap((3 * i + j) * TPB, 64) for i in range(8) for j in (1, 2))
    )
    oboe, flute = solo(2, 6, 0), solo(3, 6, 1)
    groups = lyre.ensembles((bass, chords, oboe, flute), 3 * TPB)
    assert sorted(sorted(p.index for p in g) for g in groups) == [[0, 1], [2, 3]]


def test_hands_striking_in_turn_after_a_pickup_bar_move_together():
    # A bass and chords on alternate beats, in a file that starts with a bar of 1/4. The bass lies
    # below the horn.
    bass = Part(0, '', 0, None, tuple(tap(2 * i * TPB, 48) for i in range(16)))
    chords = Part(1, '', 1, None, tuple(n for i in range(16) for n in chord(2 * i + 1, 60, 83)))
    song = Song((bass, chords), TPB, ((0, 500_000),), (1, 4))
    assert lyre.arrange(song, instrument=lyre.HORN).part_shifts == ()


def test_soloists_trading_bars_get_octaves_of_their_own():
    # Each soloist plays every other bar, holding its last note into the bar of the other.
    def trade(index: int, first: int) -> Part:
        notes = tuple(
            replace(n, tick=(8 * i + 4 * first + j) * TPB, end=(8 * i + 4 * first + j) * TPB + 500)
            for i in range(4)
            for j, n in enumerate(chord(0, *(p + 12 * index for p in (60, 64, 67, 72))))
        )
        return Part(index, '', index, None, notes)

    chart = lyre.arrange(band(trade(0, 0), trade(1, 1)), instrument=lyre.HORN)
    assert chart.part_shifts == ((1, -12),)


def test_the_melody_part_keeps_its_octave():
    # The accompaniment of the melody part has more notes, and only their own order would move it.
    low = solo(0, 0, 0)
    low = replace(low, notes=low.notes + solo(0, 8, 0).notes)
    song = band(low, solo(1, 4, 1))
    chart = lyre.arrange(song, instrument=lyre.HORN, melody=frozenset({1}))
    assert chart.part_shifts == ((0, 12),)


def test_notes_outside_the_melody_parts_do_not_count_as_melody():
    # The middle soloist has a D6 in each chord. Folding it costs less than folding the melody.
    first = tuple(tap(i * TPB, (60, 72, 83)[i % 3]) for i in range(60))
    chords = tuple(n for i in range(8) for n in chord(60 + i, 60, 62, 64, 86))
    last = tuple(tap((68 + i) * TPB, (60, 72, 83)[i % 3]) for i in range(12))
    parts = (Part(i, '', i, None, notes) for i, notes in enumerate((first, chords, last)))
    chart = lyre.arrange(band(*parts), instrument=lyre.HORN, melody=frozenset({2}))
    assert chart.folded_melody == ()
    assert chart.transposes == ((0, 0),)
    assert chart.part_shifts == ()


def test_without_octaves_a_passage_folds_note_by_note():
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(LOW_THEN_HIGH))
    assert transposes(notes, lyre.HORN) == ((0, 0),)


def test_bass_folded_above_a_low_melody_is_dropped():
    # A melody D4 E4 over C3 and A3. On the horn, A3 would fold to A4 above the E4 nearer D4.
    notes = (tap(0, 62), tap(TPB, 48), tap(TPB, 57), tap(TPB, 64))
    assert (
        lyre.drop_folds(
            notes, lyre.skyline(notes, TPB // 32), ((0, 0),), lyre.HORN.lowest, TPB, TPB // 32
        )
        == notes[:2] + notes[3:]
    )


def test_melody_folded_above_a_chord_tone_is_kept():
    # A melody E5 A3 over C3 and C4. On the horn, A3 folds to A4 above the C4, and A4 is nearer E5.
    notes = (tap(0, 76), tap(TPB, 48), tap(TPB, 57), tap(TPB, 60))
    assert (
        lyre.drop_folds(
            notes, lyre.skyline(notes, TPB // 32), ((0, 0),), lyre.HORN.lowest, TPB, TPB // 32
        )
        == notes
    )


def test_note_a_fifth_below_the_top_is_dropped_when_folded_above_it():
    # A melody B4 E4 over A3 or B3. On the horn, each folds above the E4 and nearer the B4. The A3
    # lies a perfect fifth below the E4 and is accompaniment. The B3, a fourth below, may be melody.
    far = (tap(0, 71), tap(TPB, 57), tap(TPB, 64))
    close = (tap(0, 71), tap(TPB, 59), tap(TPB, 64))
    assert (
        lyre.drop_folds(
            far, lyre.skyline(far, TPB // 32), ((0, 0),), lyre.HORN.lowest, TPB, TPB // 32
        )
        == far[:1] + far[2:]
    )
    assert (
        lyre.drop_folds(
            close, lyre.skyline(close, TPB // 32), ((0, 0),), lyre.HORN.lowest, TPB, TPB // 32
        )
        == close
    )


def test_part_above_the_chosen_melody_does_not_become_the_previous_melody_note():
    # A melody D4 E4 over B3, with an A5 of another part over the D4. On the horn, B3 folds to B4,
    # nearer the A5 than E4 is, but farther from the D4.
    notes = (tap(0, 62), tap(0, 81), tap(TPB, 59), tap(TPB, 64))
    assert (
        lyre.drop_folds(notes, (notes[0], notes[3]), ((0, 0),), lyre.HORN.lowest, TPB, TPB // 32)
        == notes[:2] + notes[3:]
    )


def test_bass_folded_above_a_held_melody_note_is_dropped():
    # A melody G4 held for a beat over A3. On the horn, A3 would fold to A4 above the G4.
    notes = (Note(0, 67, TPB), tap(TPB // 2, 57))
    assert (
        lyre.drop_folds(
            notes, lyre.skyline(notes, TPB // 32), ((0, 0),), lyre.HORN.lowest, TPB, TPB // 32
        )
        == notes[:1]
    )


def test_melody_note_a_little_short_of_a_beat_counts_as_held():
    # As above, with the G4 ending 1/32 beat early, as in a recorded performance.
    notes = (Note(0, 67, TPB - TPB // 32), tap(TPB // 2, 57))
    line = lyre.skyline(notes, TPB // 32)
    kept = lyre.drop_folds(notes, line, ((0, 0),), lyre.HORN.lowest, TPB, TPB // 32)
    assert kept == notes[:1]


def test_skyline_follows_a_falling_legato_line():
    # C5 B4 A4, each ending 5 ticks after the next starts, over a C4 that stays under them.
    line = (Note(0, 72, 485), Note(480, 71, 965), Note(960, 69, 1440))
    notes = (line[0], Note(0, 60, 1440), *line[1:])
    assert lyre.skyline(notes, TPB // 32) == line


def test_bass_folded_above_a_short_or_ending_note_is_kept():
    # On the horn, A3 folds to A4 above a G4 of half a beat, as in an arpeggio shared by the
    # hands, and above a G4 held for a beat that ends 1/32 beat after the A3 starts, as legato does.
    tolerance = TPB // 32
    short = (Note(0, 67, TPB // 2), tap(TPB // 4, 57))
    ending = (Note(0, 67, TPB), tap(TPB - tolerance, 57))
    assert (
        lyre.drop_folds(
            short, lyre.skyline(short, TPB // 32), ((0, 0),), lyre.HORN.lowest, TPB, tolerance
        )
        == short
    )
    assert (
        lyre.drop_folds(
            ending, lyre.skyline(ending, TPB // 32), ((0, 0),), lyre.HORN.lowest, TPB, tolerance
        )
        == ending
    )


def test_note_folded_onto_a_sounding_key_is_dropped():
    # An A2 ostinato folds onto the A3 of a chord held for a beat. It is dropped while the A3
    # sounds, and kept once the A3 ends or sounds on for only 1/64 beat, as legato does.
    tolerance = TPB // 32
    held = Note(0, 57, TPB)
    notes = (held, tap(TPB // 4, 45), tap(TPB - TPB // 64, 45), tap(TPB, 45))
    assert (
        lyre.drop_folds(
            notes, lyre.skyline(notes, TPB // 32), ((0, 0),), lyre.LYRE.lowest, TPB, tolerance
        )
        == notes[:1] + notes[2:]
    )


def test_notes_compare_with_a_held_melody_note_by_their_source_pitches():
    # A G4 held for two beats, with a shift of +12 from beat 1. The E4 struck under it would rise to
    # E5 above it. A D3 held under a rest, with -12 from beat 1, has an F3 struck above it, which
    # falls to F2 and folds to F3 again, above the D3 as in the source.
    raised = (Note(0, 67, 2 * TPB), tap(TPB, 64))
    assert lyre.drop_folds(
        raised, raised[:1], ((0, 0), (1, 12)), lyre.LYRE.lowest, TPB, TPB // 32
    ) == (raised[0],)
    kept = (Note(0, 50, 2 * TPB), tap(TPB, 53))
    assert lyre.drop_folds(
        kept, kept[:1], ((0, 0), (1, -12)), lyre.LYRE.lowest, TPB, TPB // 32
    ) == (
        kept[0],
        Note(TPB, 41, TPB + TPB // 4),
    )


def test_a_doubled_line_leaving_the_range_keeps_its_lower_octave():
    # A melody E4 C5 E4 doubled in octaves, whose C6 leaves the lyre, then C3 and C4 struck where
    # the melody rests. Folding C6 alone would leave E5 E4 on top of the doubled line.
    line = (tap(0, 64), tap(0, 76), tap(TPB // 2, 72), tap(TPB // 2, 84))
    line += (tap(TPB, 64), tap(TPB, 76))
    rest = (tap(3 * TPB // 2, 48), tap(3 * TPB // 2, 60))
    notes = line + rest
    kept = lyre.drop_doublings(notes, lyre.skyline(notes, TPB // 32), lyre.LYRE.lowest, TPB)
    assert kept == (line[0], line[2], line[3], line[4], *rest)


def test_horn_keeps_every_key_on_the_upper_rows():
    notes = (tap(0, 43), tap(0, 67), tap(TPB, 50))
    chart = lyre.arrange(song(notes), instrument=lyre.HORN)
    assert {k for _, keys in chart.events for k, _ in keys} <= set('ASDFGHJQWERTYU')


def test_melody_parts_keep_their_notes_in_the_range():
    # A melody D5 D6 rests while the other hand plays D3 E3, which the skyline then holds. Keeping
    # the octave of the melody pushes the accompaniment below C3.
    melody = Part(0, '', 0, None, (tap(0, 74), tap(TPB, 86)))
    accompaniment = Part(1, '', 1, None, (tap(2 * TPB, 50), tap(3 * TPB, 52)))
    both = Song((melody, accompaniment), TPB, ((0, 500_000),), (4, 4))

    def octave(chart: Chart) -> int:
        (_, ((low, _),)), (_, ((high, _),)) = chart.events[:2]
        return chart.instrument.pitches[high] - chart.instrument.pitches[low]

    assert octave(lyre.arrange(both)) == 0
    assert octave(lyre.arrange(both, melody=frozenset({0}))) == 12


def chord(beat: float, *pitches: int) -> tuple[Note, ...]:
    return tuple(tap(int(beat * TPB), p) for p in pitches)


C_CHORD = (60, 64, 67)


def strums(notes: tuple[Note, ...], signature: tuple[int, int] = (4, 4)) -> list[tuple[float, str]]:
    '''The time in beats of the time signature and the key of each chord key struck.'''
    source = Song((Part(0, '', 0, None, notes),), TPB, ((0, 500_000),), signature)
    chart = lyre.arrange(source, instrument=lyre.UKULELE_CHORDS)
    return [(float(at), k) for at, keys in chart.events for k, _ in keys if k in 'QWERTYU']


def test_ukulele_notes_sit_a_row_below_the_horn():
    notes = tuple(tap(i * TPB, p) for i, p in enumerate((60, 71, 72, 83)))

    def keys(instrument: lyre.Instrument) -> str:
        return ''.join(
            k
            for _, keys in lyre.arrange(song(notes), instrument=instrument).events
            for k, _ in keys
        )

    assert keys(lyre.HORN) == 'AJQU'
    assert keys(lyre.UKULELE_NOTES) == 'ZMAJ'


def test_ukulele_chords_add_to_the_notes():
    notes = chord(0, *C_CHORD, 76) + chord(1, 74) + chord(4, *C_CHORD)
    with_chords = lyre.arrange(song(notes), instrument=lyre.UKULELE_CHORDS).events
    singles = lyre.arrange(song(notes), instrument=lyre.UKULELE_NOTES).events
    added = tuple(
        (at, (*keys, ('Q', Fraction(0))) if at in (0, 4) else keys) for at, keys in singles
    )
    assert with_chords == added


def test_ukulele_strums_every_chord_key_on_exactly_its_notes():
    triads = ((48, 52, 55), (50, 53, 57), (52, 55, 59), (53, 57, 60), (55, 59, 62), (57, 60, 64))
    chords = (*triads, (55, 59, 62, 65))
    notes = tuple(n for i, pitches in enumerate(chords) for n in chord(4 * i, *pitches))
    assert strums(notes) == [(4 * i, k) for i, k in enumerate('QWERTYU')]
    # A fifth without its third, and a chord with a sixth added, are other chords.
    assert not strums(chord(0, 60, 67) + chord(4, 60, 67))
    assert not strums(chord(0, 60, 64, 67, 69) + chord(4, 60, 64, 67, 69))


def test_ukulele_leaves_out_a_chord_that_does_not_recur_in_the_next_bar():
    notes = chord(0, *C_CHORD) + chord(4, *C_CHORD) + chord(9, *C_CHORD) + chord(17, *C_CHORD)
    assert strums(notes) == [(0, 'Q'), (4, 'Q')]
    # The harmony may change, and the chord may come between the beats.
    assert strums(chord(1.5, *C_CHORD) + chord(5.5, 60, 65, 69)) == [(1.5, 'Q'), (5.5, 'R')]


def test_ukulele_strums_are_at_least_a_beat_apart():
    # The chord on beat 2 stays rather than the earlier one before it.
    close = tuple(n for bar in (0, 4) for at in (0.5, 1, 3, 3.5) for n in chord(bar + at, *C_CHORD))
    assert [at for at, _ in strums(close)] == [1, 3, 5, 7]


def test_ukulele_prefers_the_chord_on_a_beat_to_one_a_sixteenth_before_it():
    pushed = tuple(n for bar in (0, 4) for at in (0.75, 1) for n in chord(bar + at, *C_CHORD))
    assert [at for at, _ in strums(pushed)] == [1, 5]
    between = tuple(n for bar in (0, 4) for at in (1.25, 1.75) for n in chord(bar + at, *C_CHORD))
    assert [at for at, _ in strums(between)] == [1.25, 5.25]


def test_ukulele_reads_the_beats_of_a_performance_that_strays_from_them():
    early = TPB // 20

    def strummed(*ticks: int) -> list[int]:
        notes = tuple(tap(4 * TPB * bar + t, p) for bar in (0, 1) for t in ticks for p in C_CHORD)
        return [round(at * 16) for at, _ in strums(notes)]

    # A downbeat struck early still goes before the chord half a beat ahead of it.
    assert strummed(7 * TPB // 2, 4 * TPB - early) == [63, 127]
    # Two beats struck closer together are still two beats.
    assert strummed(early, TPB - early) == [1, 15, 65, 79]


def test_ukulele_chord_recurs_within_a_sixteenth_of_its_place():
    assert strums(chord(1.75, *C_CHORD) + chord(6, *C_CHORD)) == [(1.75, 'Q'), (6, 'Q')]
    assert not strums(chord(1.5, *C_CHORD) + chord(6, *C_CHORD))


@pytest.mark.parametrize('signature', [(3, 8), (5, 8), (7, 8), (9, 8), (7, 16)])
def test_ukulele_strums_in_a_bar_of_an_odd_length(signature: tuple[int, int]):
    # Counted in quarter notes, as `chord` does.
    numerator, denominator = signature
    bar = numerator * 4 / denominator
    down = tuple(n for i in range(4) for n in chord(i * bar, *C_CHORD))
    assert [at for at, _ in strums(down, signature)] == [i * numerator for i in range(4)]
    late = tuple(n for i in range(4) for n in chord(i * bar + 0.75, *C_CHORD))
    assert len(strums(late, signature)) == 4


def test_ukulele_prefers_a_downbeat_to_the_end_of_an_odd_bar():
    notes = tuple(n for i in range(4) for at in (0, 3) for n in chord(i * 3.5 + at, *C_CHORD))
    assert [at for at, _ in strums(notes, (7, 8))] == [0, 7, 14, 21, 27]


def test_ukulele_strums_a_dotted_quarter_apart_in_a_compound_time():
    eighths = tuple(n for i in range(12) for n in chord(i / 2, *C_CHORD))
    assert [at for at, _ in strums(eighths, (6, 8))] == [0, 3, 6, 9]
    assert [at for at, _ in strums(eighths, (3, 4))] == [0, 1, 2, 3, 4, 5]
    # Of two chords between the beats, the earlier one stays.
    between = tuple(n for i in (1, 2, 7, 8) for n in chord(i / 2, *C_CHORD))
    assert [at for at, _ in strums(between, (6, 8))] == [1, 7]


def test_ukulele_strums_once_for_a_chord_rolled_in_a_performance():
    def rolled(tick: int) -> tuple[Note, ...]:
        return tuple(tap(tick + i * 12, p) for i, p in enumerate(C_CHORD))

    assert strums(rolled(0) + rolled(4 * TPB)) == [(0, 'Q'), (4, 'Q')]
    # The first and last notes of a slow roll are further apart than each is from the second.
    slow = tuple(tap(bar * 4 * TPB + i * 45, p) for bar in (1, 2) for i, p in enumerate(C_CHORD))
    assert len(strums(slow)) == 2
    # A faster run than 32nd notes over the notes of the chord.
    arpeggio = tuple(
        tap(bar * 4 * TPB + i * 40, p) for bar in (0, 1) for i, p in enumerate(C_CHORD * 2)
    )
    assert not strums(arpeggio)
    # The notes of a run of 32nd notes are apart.
    run = tuple(
        tap(bar * 4 * TPB + i * TPB // 8, p) for bar in (0, 1) for i, p in enumerate(C_CHORD)
    )
    assert not strums(run)


def test_ukulele_strums_a_chord_of_four_notes_rolled_as_slowly_as_one_of_three():
    bars = (0, 4 * TPB)
    assert (
        len(strums(tuple(tap(t + i * 38, p) for t in bars for i, p in enumerate((48, *C_CHORD)))))
        == 2
    )
    assert len(strums(tuple(tap(t + i * 57, p) for t in bars for i, p in enumerate(C_CHORD)))) == 2


def test_ukulele_strums_a_chord_after_a_grace_note():
    notes = tuple(n for t in (4, 8) for n in (tap(t * TPB - 40, 71), *chord(t, *C_CHORD)))
    assert strums(notes) == [(4, 'Q'), (8, 'Q')]


def test_ukulele_leaves_out_a_chord_that_a_change_of_shift_splits():
    # G major moves down to C from beat 8, and its first chord starts just before that beat.
    first = (tap(8 * TPB - 10, 55), tap(8 * TPB, 59), tap(8 * TPB, 62))
    notes = first + chord(12, 55, 59, 62) + chord(16, 55, 59, 62)
    strikes = lyre.strum(
        song(notes),
        (n.tick for n in notes),
        ((0, 0), (8, -7)),
        TPB,
        lyre.UKULELE_CHORDS.chords,
    )
    assert [(s.tick // TPB, s.key) for s in strikes] == [(12, 'Q'), (16, 'Q')]


def test_ukulele_reads_the_chord_after_the_shift():
    g_major = tuple(tap(i * TPB, p) for i, p in enumerate(G_MAJOR * 2))
    d_chord = tuple(n for bar in (4, 5) for n in chord(4 * bar, 62, 66, 69))
    # G major moves to C major by 5, and its D chord to G.
    assert strums(g_major + d_chord) == [(16, 'T'), (20, 'T')]


def test_preview_strums_a_chord_key_on_its_own_track(tmp_path: Path):
    path = tmp_path / 'out.mid'
    notes = chord(0, *C_CHORD) + chord(4, *C_CHORD)
    source = song(notes, ((0, 500_000), (4 * TPB, 1_000_000)))
    lyre.write_midi(lyre.arrange(source, instrument=lyre.UKULELE_CHORDS), path)
    singles, strummed = lyre.read_midi(path).parts
    assert singles.channel != strummed.channel
    assert singles.program != strummed.program
    assert [n.pitch for n in singles.notes] == [*C_CHORD, *C_CHORD]
    # The strings of Q in the order G4 C4 E4 C5, 10 ms apart at either tempo.
    assert [(n.tick, n.pitch) for n in strummed.notes] == [
        (0, 67),
        (9, 60),
        (19, 64),
        (28, 72),
        (4 * TPB, 67),
        (4 * TPB + 4, 60),
        (4 * TPB + 9, 64),
        (4 * TPB + 14, 72),
    ]
    # A strum fades in the same time at either tempo.
    assert [n.end - n.tick for n in strummed.notes] == [144] * 4 + [72] * 4


@pytest.mark.parametrize(
    ('options', 'message'),
    [
        (['--ukulele', 'chords', '--hold'], '--hold does not apply'),
        (['--ukulele', 'notes', '--hold'], '--hold does not apply'),
        (['--ukulele', 'chords', '--max-keys', '2'], '--max-keys does not apply'),
        (['--ukulele', 'notes', '--horn'], 'not allowed with'),
    ],
)
def test_cli_rejects_options_without_effect_on_the_ukulele(
    options: list[str],
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    source = tmp_path / 'in.txt'
    source.write_text('QWE')
    monkeypatch.setattr('sys.argv', ['lyre.py', str(source), *options])
    with pytest.raises(SystemExit):
        lyre.main()
    assert message in capsys.readouterr().err
    monkeypatch.setattr(
        'sys.argv', ['lyre.py', str(source), '--ukulele', 'notes', '--max-keys', '2']
    )
    lyre.main()
    assert (tmp_path / 'in.ukulele.notes.max2.md').exists()


def test_default_chart_path_names_the_options():
    source = Path('dir/song.mid')
    assert lyre.default_chart_path(source, None, '', False, False, None, None, False) == Path(
        'dir/song.md'
    )
    assert lyre.default_chart_path(source, 2, '.horn', True, False, (0, 6), (0,), True) == Path(
        'dir/song.horn.octaves.max2.parts0+6.melody0.human.md'
    )


def test_read_midi_pairs_note_ends_and_starts_at_the_default_tempo(tmp_path: Path):
    messages = (
        (0, mido.Message('note_on', note=60, velocity=80)),
        (TPB, mido.MetaMessage('set_tempo', tempo=400_000)),
        (0, mido.Message('note_on', note=64, velocity=80)),
        (TPB, mido.Message('note_off', note=60)),
        (0, mido.Message('note_on', note=64, velocity=0)),
        (0, mido.Message('note_on', note=67, velocity=80)),
    )
    track = mido.MidiTrack(msg.copy(time=delta) for delta, msg in messages)
    midi = mido.MidiFile(ticks_per_beat=TPB)
    midi.tracks.append(track)
    path = tmp_path / 'in.mid'
    midi.save(path)
    result = lyre.read_midi(path)
    # A note left sounding ends with its track.
    assert result.notes == (
        Note(0, 60, 2 * TPB),
        Note(TPB, 64, 2 * TPB),
        Note(2 * TPB, 67, 2 * TPB),
    )
    assert result.tempos == ((0, 500_000), (TPB, 400_000))


def test_parts_split_tracks_and_channels_without_drums(tmp_path: Path):
    midi = mido.MidiFile(ticks_per_beat=TPB)
    midi.tracks.append(mido.MidiTrack([mido.Message('note_on', note=60, velocity=80)]))
    midi.tracks.append(
        mido.MidiTrack(
            [
                mido.MetaMessage('track_name', name='Band'),
                mido.Message('program_change', channel=3, program=40),
                mido.Message('note_on', channel=3, note=72, velocity=80),
                mido.Message('note_on', channel=1, note=48, velocity=80),
                mido.Message('note_on', channel=9, note=36, velocity=80),
            ]
        )
    )
    path = tmp_path / 'in.mid'
    midi.save(path)
    parts = lyre.read_midi(path).parts
    assert [(p.name, p.channel, p.program) for p in parts] == [
        ('', 0, None),
        ('Band', 1, None),
        ('Band', 3, 40),
    ]
    assert lyre.describe(parts[2]) == '2: Band, channel 3, program 40, 1 notes, C5 to C5'


def test_hold_keeps_keys_down_until_the_note_ends_or_the_key_repeats():
    notes = (
        Note(0, 60, 2 * TPB),
        Note(0, 72, 4 * TPB),
        Note(TPB, 72, 3 * TPB),
        Note(TPB, 64, TPB + 10),
    )
    # C4 holds two beats, C5 is cut by its repeat, and E4 ends within the grid tolerance.
    assert lyre.arrange(song(notes), hold=True).events == (
        (0, (('A', 2), ('Q', 1))),
        (1, (('D', 0), ('Q', 2))),
    )
    assert lyre.arrange(song(notes)).events == (
        (0, (('A', 0), ('Q', 0))),
        (1, (('D', 0), ('Q', 0))),
    )


def test_render_writes_releases_and_tempo_changes():
    tempos = ((0, 500_000), (1, 500_000), (Fraction(5, 2), 400_000))
    text = lyre.render(chart(((0, (('A', 2), ('Q', 1))), (1, (('Q', 0),))), tempos), 't')
    assert text.split('```\n')[1] == '(AQ)/(qQ)/a<150> / /\n'
    assert text.split('\n')[2].startswith('120 BPM,')


def test_cli_writes_the_preview_only_with_midi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    midi = mido.MidiFile(ticks_per_beat=TPB)
    midi.tracks.append(mido.MidiTrack([mido.Message('note_on', note=60, velocity=80)]))
    midi.save(tmp_path / 'in.mid')
    for argv in (['in.mid', '--human'], ['in.mid', '--midi']):
        monkeypatch.setattr('sys.argv', ['lyre.py', str(tmp_path / argv[0]), *argv[1:]])
        lyre.main()
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        'in.human.md',
        'in.lyre.mid',
        'in.md',
        'in.mid',
    ]


def test_folded_melody_is_timed_as_in_the_chart():
    scale = tuple(tap(i * TPB, p) for i, p in enumerate(sorted(lyre.LYRE.pitches.values())))
    early = tap(4 * TPB - 5, 84)
    result = lyre.arrange(song((*scale[:4], early, *scale[5:])))
    assert result.folded_melody == (4,)
    assert 4 in dict(result.events)


# The scale of C fills the range of the lyre, so any shift folds more notes than it saves.
@pytest.mark.parametrize(
    ('outside', 'options', 'message'),
    [
        ({}, [], ''),
        ({1: 84, 5: 84, 9: 84, 17: 84}, [], 'the melody leaves the range in bars 1-3, 5\n'),
        ({1: 47}, [], ''),
        ({1: 47}, ['--melody', '0'], 'the melody leaves the range in bars 1\n'),
    ],
)
def test_cli_reports_the_bars_where_the_melody_leaves_the_range(
    outside: dict[int, int],
    options: list[str],
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    scale = sorted(lyre.LYRE.pitches.values())
    midi = mido.MidiFile(ticks_per_beat=TPB)
    track = mido.MidiTrack()
    for pitch in (dict(enumerate(scale)) | outside).values():
        track.append(mido.Message('note_on', note=pitch, velocity=80))
        track.append(mido.Message('note_off', note=pitch).copy(time=TPB))
    midi.tracks.append(track)
    midi.save(tmp_path / 'in.mid')
    monkeypatch.setattr('sys.argv', ['lyre.py', str(tmp_path / 'in.mid'), *options])
    lyre.main()
    assert capsys.readouterr().err == message


def loose(text: str) -> list[tuple[Fraction, str]]:
    '''Onsets in beats and keys of a community chart, which holds only taps.'''
    song = lyre.read_loose(text)
    tpb = song.ticks_per_beat
    assert all(n.end == n.tick for n in song.notes)
    return [(Fraction(n.tick, tpb), KEY_OF[n.pitch]) for n in song.notes]


def test_loose_key_is_a_sixteenth_at_the_tempo_of_its_delay():
    # 0.15 s per key makes a beat 0.6 s, and a space of 0.1 s is 1/6 beat.
    assert loose('第一段OIL——————\n(AD) G/H  # 作者\n') == [
        (0, 'A'),
        (0, 'D'),
        (Fraction(5, 12), 'G'),
        (Fraction(2, 3), 'H'),
    ]
    assert lyre.read_loose('A').tempos == ((0, 600_000),)


def test_loose_directives():
    text = "Z\n@clear\n@bar_sep ' '\n@break_after 2\n@note_delay 0.2\n@space_delay 0.5\nAS D\n"
    # A beat of 0.8 s puts D at 0.9 s.
    assert loose(text) == [(0, 'A'), (Fraction(1, 4), 'S'), (Fraction(9, 8), 'D')]
    assert lyre.read_loose(text).tempos == ((0, 800_000),)


def test_loose_bracket_run_takes_half_delays():
    assert loose('{AS}D 【(WX】]Q\n') == [
        (0, 'A'),
        (Fraction(1, 8), 'S'),
        (Fraction(1, 4), 'D'),
        (Fraction(2, 3), 'W'),
        (Fraction(19, 24), 'X'),
        (Fraction(11, 12), 'Q'),
    ]


def test_loose_full_width_parentheses_hold_a_chord():
    left, right = '\N{FULLWIDTH LEFT PARENTHESIS}', '\N{FULLWIDTH RIGHT PARENTHESIS}'
    assert loose(f'{left}AD{right}G') == loose('(AD)G')


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('A\n{AS\nDF}G\n', 'line 2: unclosed bracket'),
        ('A\n<0>B/\n', 'line 2: 0 is not positive'),
        ('<60>A/\n<0>B/\n', 'line 2: 0 is not positive'),
        ('A\n@note_delay 0\n', 'line 2: 0 is not positive'),
    ],
)
def test_loose_error_names_its_line(text: str, message: str):
    with pytest.raises(ValueError, match=message):
        lyre.read_loose(text)


def test_loose_unknown_directive_is_rejected():
    with pytest.raises(ValueError, match='@break_if'):
        lyre.read_loose('@break_if len(bar) == 4\n')


def test_loose_beats_after_a_tempo_marker_split_evenly_across_lines():
    # A beat holding only a key on its first slot is a rest, whatever its slot count.
    text = '<120>(AQ) Q /T{QR}E/\n(NH)/G Q\nH/\n'
    assert loose(text) == [
        (0, 'A'),
        (0, 'Q'),
        (Fraction(1, 2), 'Q'),
        (1, 'T'),
        (Fraction(5, 4), 'Q'),
        (Fraction(3, 2), 'R'),
        (Fraction(7, 4), 'E'),
        (2, 'N'),
        (2, 'H'),
        (3, 'G'),
        (Fraction(7, 2), 'Q'),
        (Fraction(15, 4), 'H'),
    ]
    assert lyre.read_loose(text).tempos == ((0, 500_000),)


def test_loose_marker_on_its_own_line_starts_beats_that_keep_their_leading_spaces():
    text = '<120>\n  A /B/  # 作者\n'
    assert loose(text) == [(Fraction(1, 2), 'A'), (1, 'B')]
    assert lyre.read_loose(text).tempos == ((0, 500_000),)


def test_loose_beat_that_lost_spaces_is_rejected():
    with pytest.raises(ValueError, match=r"line 3: '\(YZN\)C '"):
        lyre.read_loose('<73>(TZ) B /(EA)   /\n(YZN)\nC /N M /\n')


def test_loose_tempo_marker_changes_the_tempo_at_its_slot():
    text = '<60>A <120>B /<90>  C /\n'
    assert loose(text) == [(0, 'A'), (Fraction(1, 2), 'B'), (Fraction(3, 2), 'C')]
    assert lyre.read_loose(text).tempos == ((0, 1_000_000), (240, 500_000), (TPB, 666_667))


def test_loose_tempo_marker_before_a_directive_is_kept():
    text = "<120>A/\n<90>\n@bar_sep '|'\nB|\n"
    assert loose(text) == [(0, 'A'), (1, 'B')]
    assert lyre.read_loose(text).tempos == ((0, 500_000), (TPB, 666_667))


def test_loose_switches_between_beats_and_delays():
    # At the default 100 BPM, a key takes a quarter of a beat.
    text = 'AB<120>C /\n@note_delay 0.25\nDE\n'
    assert loose(text) == [
        (0, 'A'),
        (Fraction(1, 4), 'B'),
        (Fraction(1, 2), 'C'),
        (Fraction(3, 2), 'D'),
        (Fraction(7, 4), 'E'),
    ]
    assert lyre.read_loose(text).tempos == ((0, 600_000), (240, 500_000), (720, 1_000_000))
    with pytest.raises(ValueError, match='@break_after'):
        lyre.read_loose('<120>A/\n@break_after 4\n')


def test_cli_converts_a_community_chart_to_its_timing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    # Windows editors may start a file with a byte order mark.
    text = '@note_delay 0.15\n(AD) G/H\n'
    (tmp_path / 'in.sh').write_text(text, encoding='utf-8-sig')
    monkeypatch.setattr('sys.argv', ['lyre.py', str(tmp_path / 'in.sh')])
    lyre.main()
    notes = play.parse_chart((tmp_path / 'in.md').read_text(encoding='utf-8')).notes
    assert [(k, t) for t, _, k in notes] == [
        ('A', 0),
        ('D', 0),
        ('G', pytest.approx(0.25)),
        ('H', pytest.approx(0.4)),
    ]


def test_cli_refuses_to_overwrite_the_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / 'in.md').write_text('A\n', encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['lyre.py', str(tmp_path / 'in.md')])
    with pytest.raises(SystemExit):
        lyre.main()
    assert (tmp_path / 'in.md').read_text(encoding='utf-8') == 'A\n'


def test_cli_refuses_to_overwrite_the_input_with_the_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    source = tmp_path / 'song.lyre.mid'
    midi = mido.MidiFile(ticks_per_beat=TPB)
    midi.tracks.append(mido.MidiTrack([mido.Message('note_on', note=60, velocity=80)]))
    midi.save(source)
    before = source.read_bytes()
    chart_path = tmp_path / 'song.md'
    monkeypatch.setattr('sys.argv', ['lyre.py', str(source), '--midi', '-o', str(chart_path)])
    with pytest.raises(SystemExit):
        lyre.main()
    assert source.read_bytes() == before
    assert not chart_path.exists()


def test_cli_rejects_an_input_without_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    (tmp_path / 'in.sh').write_text('# empty\n', encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['lyre.py', str(tmp_path / 'in.sh'), '--list-parts'])
    with pytest.raises(SystemExit):
        lyre.main()
    assert 'no notes' in capsys.readouterr().err
