from fractions import Fraction
from pathlib import Path

import mido
import pytest

import lyre
import play

from lyre import Chart, Note, Part, Song

TPB = 480
KEY_OF = {p: k for k, p in lyre.LYRE.pitches.items()}


def song(notes: tuple[Note, ...], tempos: tuple[tuple[int, int], ...] = ((0, 500_000),)) -> Song:
    return Song((Part('', 0, None, notes),), TPB, tempos, (4, 4))


def tap(tick: int, pitch: int) -> Note:
    return Note(tick, pitch, tick + TPB // 4)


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
        song(()),
        lyre.LYRE,
    )


def test_key_map_covers_white_keys_c3_to_b5():
    pitches = lyre.LYRE.pitches
    assert [pitches[k] for k in 'ZAJQU'] == [48, 60, 71, 72, 83]
    assert len(pitches) == 21


def test_g_major_moves_to_c_major():
    g_major = tuple(tap(i * TPB, p) for i, p in enumerate((55, 57, 59, 60, 62, 64, 66, 67)))
    assert lyre.choose_transposes(
        g_major, lyre.skyline(g_major, TPB // 32), lyre.LYRE.lowest, TPB
    ) == ((0, 5),)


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
    assert lyre.choose_transposes(notes, lyre.skyline(notes, TPB // 32), lyre.LYRE.lowest, TPB) == (
        (0, 5),
    )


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
    assert lyre.choose_transposes(
        g_major, lyre.skyline(g_major, TPB // 32), lyre.HORN.lowest, TPB
    ) == ((0, 17),)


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
    assert lyre.choose_transposes(notes, lyre.skyline(notes, TPB // 32), lyre.HORN.lowest, TPB) == (
        (0, 0),
    )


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
    assert lyre.choose_transposes(notes, lyre.skyline(notes, TPB // 32), lyre.LYRE.lowest, TPB) == (
        (0, -12),
    )


# Two bars of C major in C3..B3, then two in C5..B5, one note per beat. On the horn, a single shift
# leaves one passage outside the range.
LOW_THEN_HIGH = (48, 50, 52, 53, 55, 57, 59, 55, 72, 74, 76, 77, 79, 81, 83, 79)


def test_octaves_move_a_passage_across_the_edge_of_the_range():
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(LOW_THEN_HIGH))
    transposes = lyre.choose_transposes(
        notes, lyre.skyline(notes, TPB // 32), lyre.HORN.lowest, TPB, octaves=True
    )
    assert transposes == ((0, 12), (8, 0))


def test_octaves_charge_a_change_by_two_octaves_twice():
    # Between longer passages spanning C3..B5, a passage two octaves below the lyre would save one
    # note outside the range per beat. Its notes outnumber the cost of moving there and back by one
    # octave each way, but not by two.
    count = 3 * lyre.OCTAVE_CHANGE_COST
    around = tuple((48, 60, 72, 83, 71, 59)[i % 6] for i in range(2 * count))
    pitches = around + tuple((24, 26, 28, 29, 31, 33)[i % 6] for i in range(count)) + around
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(pitches))
    transposes = lyre.choose_transposes(
        notes, lyre.skyline(notes, TPB // 32), lyre.LYRE.lowest, TPB, octaves=True
    )
    assert transposes == ((0, 0),)


def test_without_octaves_a_passage_folds_note_by_note():
    notes = tuple(tap(i * TPB, p) for i, p in enumerate(LOW_THEN_HIGH))
    assert lyre.choose_transposes(notes, lyre.skyline(notes, TPB // 32), lyre.HORN.lowest, TPB) == (
        (0, 0),
    )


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
    melody = Part('', 0, None, (tap(0, 74), tap(TPB, 86)))
    accompaniment = Part('', 1, None, (tap(2 * TPB, 50), tap(3 * TPB, 52)))
    both = Song((melody, accompaniment), TPB, ((0, 500_000),), (4, 4))

    def octave(chart: Chart) -> int:
        (_, ((low, _),)), (_, ((high, _),)) = chart.events[:2]
        return chart.instrument.pitches[high] - chart.instrument.pitches[low]

    assert octave(lyre.arrange(both)) == 0
    assert octave(lyre.arrange(both, melody=(melody,))) == 12


def test_default_chart_path_names_the_options():
    source = Path('dir/song.mid')
    assert lyre.default_chart_path(source, None, False, False, False, None, None, False) == Path(
        'dir/song.md'
    )
    assert lyre.default_chart_path(source, 2, True, True, False, (0, 6), (0,), True) == Path(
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
    assert lyre.describe(2, parts[2]) == '2: Band, channel 3, program 40, 1 notes, C5 to C5'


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
