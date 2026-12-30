import argparse
import io
import itertools
import math
import runpy
import statistics
import threading

from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pytest

from keyboard import KeyboardEvent

import lyre
import play

from lyre import Note, Part, Song
from play import BarPosition


@pytest.fixture(autouse=True)
def scan_codes_are_key_names(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(key: str) -> tuple[str]:
        return (key,)

    monkeypatch.setattr(play.keyboard, 'key_to_scan_codes', resolve)


def ignore(_: object) -> None:
    pass


def check(notes: tuple[play.Note, ...], expected: tuple[tuple[float, str], ...]) -> None:
    '''Compare taps by their press times and keys.'''
    assert all(press == release for press, release, _ in notes)
    assert [k for _, _, k in notes] == [k for _, k in expected]
    assert [t for t, _, _ in notes] == pytest.approx([t for t, _ in expected])


def rendered(notes: tuple[Note, ...], tempos: tuple[tuple[int, int], ...], hold: bool) -> str:
    song = Song((Part(0, '', 0, None, notes),), 480, tempos, (4, 4))
    return lyre.render(lyre.arrange(song, hold=hold), 'song')


def test_chart_presses_follow_the_tempo_line():
    notes = (Note(0, 60, 1), Note(0, 72, 1), Note(120, 72, 121), Note(2040, 79, 2041))
    # 120 BPM is 0.5 s per beat, so a sixteenth note is 0.125 s.
    assert play.parse_chart(rendered(notes, ((0, 500_000),), hold=False)).notes == (
        (0, 0, 'A'),
        (0, 0, 'Q'),
        (0.125, 0.125, 'Q'),
        (2.125, 2.125, 'T'),
    )


def test_chart_holds_and_tempo_changes_survive_rendering():
    notes = (Note(0, 60, 960), Note(0, 72, 480), Note(480, 72, 481), Note(960, 64, 1200))
    # A beat is 0.5 s at 120 BPM and 0.25 s from beat 2 at 240 BPM.
    assert play.parse_chart(rendered(notes, ((0, 500_000), (960, 250_000)), hold=True)).notes == (
        (0, 1, 'A'),
        (0, 0.5, 'Q'),
        (0.5, 0.5, 'Q'),
        (1, 1.125, 'D'),
    )


@pytest.mark.parametrize('value', ['0', '-1', 'nan', 'inf'])
def test_speed_must_be_positive_and_finite(value: str):
    assert play.positive('1.25') == 1.25
    with pytest.raises(argparse.ArgumentTypeError, match=f'{value} is not positive'):
        play.positive(value)


def test_each_beat_splits_evenly_among_its_slots():
    check(
        play.parse_chart('120 BPM, 4/4, transposed +0 semitones.\n```\nA/B C /GHJ/\n```\n').notes,
        ((0, 'A'), (0.5, 'B'), (0.75, 'C'), (1, 'G'), (1 + 1 / 6, 'H'), (1 + 2 / 6, 'J')),
    )


def test_chart_release_without_press_is_rejected():
    with pytest.raises(ValueError, match='Q released'):
        play.parse_chart('120 BPM, 4/4, transposed +0 semitones.\n```\nA q/\n```\n')


def test_chart_without_tempo_line_is_rejected():
    with pytest.raises(ValueError, match='tempo'):
        play.parse_chart('```\nA\n```\n')


def test_timeline_releases_held_keys_first_and_taps_last():
    notes = ((0, 1, 'Q'), (0, 1, 'W'), (1, 1, 'A'), (1, 1, 'W'))
    # W is pressed again at its release, so it goes up REPRESS_GAP earlier.
    assert [(t, k, down) for t, _, k, down in play.timeline(notes)] == [
        (0, 'Q', True),
        (0, 'W', True),
        (1 - play.REPRESS_GAP, 'W', False),
        (1, 'Q', False),
        (1, 'A', True),
        (1, 'W', True),
        (1, 'A', False),
        (1, 'W', False),
    ]


def test_timeline_releases_a_key_held_shorter_than_the_gap_right_after_its_press():
    notes = ((0, 0.01, 'Q'), (0.01, 0.01, 'Q'))
    assert [(t, k, down) for t, _, k, down in play.timeline(notes)] == [
        (0, 'Q', True),
        (0, 'Q', False),
        (0.01, 'Q', True),
        (0.01, 'Q', False),
    ]


def test_timeline_widens_a_gap_too_short_for_the_game():
    # Q is released 0.04 s before its next press, less than REPRESS_GAP.
    notes = ((0, 0.46, 'Q'), (0.5, 0.5, 'Q'))
    assert [t for t, _, _, _ in play.timeline(notes)] == [0, 0.5 - play.REPRESS_GAP, 0.5, 0.5]


def test_perform_releases_held_keys_when_stopped(monkeypatch: pytest.MonkeyPatch):
    sent: list[tuple[str, bool]] = []

    def press(key: str) -> None:
        sent.append((key, True))

    def release(key: str) -> None:
        sent.append((key, False))

    monkeypatch.setattr(play.keyboard, 'press', press)
    monkeypatch.setattr(play.keyboard, 'release', release)
    play.perform(((0, 2, 'Q'), (1, 1, 'A')), lambda at, _: at < 1)
    assert sent == [('q', True), ('q', False)]


def test_perform_resolves_every_key_before_the_first_wait(monkeypatch: pytest.MonkeyPatch):
    resolved: list[str] = []
    seen: list[list[str]] = []

    def resolve(key: str) -> tuple[str]:
        resolved.append(key)
        return (key,)

    def wait(_: float, __: set[int]) -> bool:
        seen.append(sorted(resolved))
        return False

    monkeypatch.setattr(play.keyboard, 'key_to_scan_codes', resolve)
    play.perform(((0, 0, 'Q'), (1, 1, 'A')), wait)
    assert seen == [['a', 'q']]


TURNED_ON = 3

type Sent = list[tuple[float, str, bool]]
type Event = tuple[Literal['down', 'up'], int, str]


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    '''The keys sent on a clock that only sleeping advances.'''
    now = 0.0
    keys: Sent = []

    def sleep(seconds: float) -> None:
        nonlocal now
        if seconds:
            # Rounding would stop the clock for a sleep far shorter than the time so far.
            now = max(now + seconds, math.nextafter(now, math.inf))

    def press(key: str) -> None:
        keys.append((now, key, True))

    def release(key: str) -> None:
        keys.append((now, key, False))

    monkeypatch.setattr(play.time, 'monotonic', lambda: now)
    monkeypatch.setattr(play.time, 'sleep', sleep)
    monkeypatch.setattr(play.keyboard, 'press', press)
    monkeypatch.setattr(play.keyboard, 'release', release)
    return keys


def test_play_clock_stops_while_paused_and_the_pause_releases_held_keys(sent: Sent):
    def playing() -> bool:
        return not 0.5 <= play.time.monotonic() < 2.5

    # Paused from 0.5 s to 2.5 s, so the note at 1 s of play time sounds at 3 s, and Q held
    # until 2 s of play time goes up at the pause.
    play.play(((0, 2, 'Q'), (1, 1, 'A')), playing, ignore)
    assert [(k, down) for _, k, down in sent] == [
        ('q', True),
        ('q', False),
        ('a', True),
        ('a', False),
    ]
    assert [t for t, _, _ in sent] == pytest.approx([0, 0.5, 3, 3], abs=play.POLL)


@pytest.fixture
def toggles(monkeypatch: pytest.MonkeyPatch, sent: Sent) -> list[float]:
    '''The times at which play.py toggles Scroll Lock.

    It is on at launch, reads as on for a while after the first toggle, and the player turns it on
    again at TURNED_ON.
    '''
    assert not sent
    times: list[float] = []

    def scroll_lock() -> bool:
        now = play.time.monotonic()
        return len(times) < 2 if now >= TURNED_ON else not times or now < times[0] + 0.1

    monkeypatch.setattr(play, 'scroll_lock', scroll_lock)
    monkeypatch.setattr(play, 'scroll_lock_held', lambda: False)
    monkeypatch.setattr(play, 'toggle_scroll_lock', lambda: times.append(play.time.monotonic()))
    return times


def test_song_waits_for_scroll_lock_to_be_turned_on_and_turns_it_off_at_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: Sent, toggles: list[float]
):
    play_chart(monkeypatch, tmp_path / 'song.md')
    pressed = [at for at, _, down in sent if down]
    assert pressed == pytest.approx([TURNED_ON, TURNED_ON + 1, TURNED_ON + 2], abs=play.POLL)
    assert toggles == pytest.approx([0, TURNED_ON + 2], abs=play.POLL)


def test_scroll_lock_pressed_during_the_launch_starts_the_song(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: Sent
):
    # The key is down for the first 0.1 s, and a toggle meanwhile changes nothing.
    on = True

    def held() -> bool:
        return play.time.monotonic() < 0.1

    def toggle() -> None:
        nonlocal on
        if not held():
            on = not on

    monkeypatch.setattr(play, 'scroll_lock', lambda: on)
    monkeypatch.setattr(play, 'scroll_lock_held', held)
    monkeypatch.setattr(play, 'toggle_scroll_lock', toggle)
    play_chart(monkeypatch, tmp_path / 'song.md')
    assert [at for at, _, down in sent if down] == pytest.approx([0, 1, 2], abs=play.POLL)
    assert not on


@pytest.mark.usefixtures('sent')
def test_dropped_toggle_does_not_hang(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(play, 'scroll_lock', lambda: True)
    monkeypatch.setattr(play, 'scroll_lock_held', lambda: False)
    monkeypatch.setattr(play, 'toggle_scroll_lock', lambda: None)
    play.turn_off_scroll_lock()
    assert play.time.monotonic() == pytest.approx(play.TOGGLE_TIMEOUT, abs=play.POLL)


def test_time_before_the_first_wait_does_not_count(monkeypatch: pytest.MonkeyPatch, sent: Sent):
    def resolve(key: str) -> tuple[str]:
        play.time.sleep(0.2)
        return (key,)

    monkeypatch.setattr(play.keyboard, 'key_to_scan_codes', resolve)
    play.play(((0, 0, 'A'), (0.1, 0.1, 'S')), lambda: True, ignore)
    first, second = (at for at, _, down in sent if down)
    assert second - first == pytest.approx(0.1)


def test_speed_and_start_scale_the_notes(sent: Sent):
    # At double speed from 2 s, the note at 3 s sounds half a second after the start.
    play.play(((2, 2, 'A'), (3, 5, 'S')), lambda: True, ignore, start=2, speed=2)
    assert [(key, down) for _, key, down in sent] == [
        ('a', True),
        ('a', False),
        ('s', True),
        ('s', False),
    ]
    assert [t for t, _, _ in sent] == pytest.approx([0, 0, 0.5, 1.5], abs=play.POLL)


def test_notes_moved_ahead_of_the_start_keep_their_distance(sent: Sent):
    shown: list[float] = []
    notes = ((1.5, 1.5, 'A'), (2, 2, 'S'))
    play.play(notes, lambda: True, shown.append, start=2, speed=0.25)
    pressed = [at for at, _, down in sent if down]
    assert pressed == pytest.approx([0, 2], abs=play.POLL)
    assert set(shown) == {2}


@pytest.mark.usefixtures('sent')
def test_position_updates_each_second_of_the_song():
    # The pause at 61 s shows no further position.
    def playing() -> bool:
        return not 1.6 <= play.time.monotonic() < 5

    shown: list[float] = []
    notes = ((60, 60, 'A'), (63.5, 63.5, 'S'))
    assert play.play(notes, playing, shown.append, start=60, speed=2)
    assert shown == [60, 61, 62, 63]


def test_display_updates_one_line(capsys: pytest.CaptureFixture[str]):
    with play.display(75.5) as show:
        show(0)
        show(62)
    assert capsys.readouterr().out == '\r0:00 / 1:15\r1:02 / 1:15\n'


def test_blocked_console_does_not_hold_up_the_player(monkeypatch: pytest.MonkeyPatch):
    unblocked = threading.Event()
    written: list[str] = []

    class Console(io.StringIO):
        def write(self, text: str) -> int:
            assert unblocked.wait(5)
            written.append(text)
            return len(text)

    monkeypatch.setattr('sys.stdout', Console())
    with play.display(9) as show:
        show(1)
        show(2)
        assert not written
        unblocked.set()
    assert ''.join(written) == '\r0:01 / 0:09\r0:02 / 0:09\n'


def test_random_moves_are_small_and_differ_by_seed():
    # Gaps of 1 s, 0.1 s and 0.05 s, so the notes may move by 30, 20, 10 and 10 ms.
    notes = tuple((at, at, 'A') for at in (0, 1, 1.1, 1.15))
    limits = (0.03, 0.02, 0.01, 0.01)
    seeds = [play.randomize(notes, seed) for seed in range(200)]
    for i, limit in enumerate(limits):
        moves = [moved[i][0] - notes[i][0] for moved in seeds]
        assert limit * 0.9 < max(moves) <= limit + 1e-9
        assert -limit - 1e-9 <= min(moves) < -limit * 0.9
    assert play.randomize(notes, 7) == seeds[7]


@pytest.mark.parametrize('speed', [0.5, 2])
def test_random_moves_keep_their_limit_at_any_speed(speed: float):
    # A fifth of the gap of 1 s allows more than 30 ms at both speeds.
    notes = tuple((at, at, 'A') for at in range(5000))
    moved = play.randomize(notes, 1, speed)
    moves = [(press - at) / speed for at, (press, _, _) in enumerate(moved)]
    assert 0.027 < max(moves) <= 0.03 + 1e-9
    assert -0.03 - 1e-9 <= min(moves) < -0.027


def test_random_tempo_stays_within_its_limits_and_returns_to_the_chart():
    # Two hours, over which even small errors of the tempo would add up.
    step = 0.5
    notes = tuple((i * step, i * step, 'A') for i in range(14400))
    swayed = play.sway(notes, 1)
    tempos = [step / (after - at) for (at, _, _), (after, _, _) in itertools.pairwise(swayed)]
    assert 0.96 - 1e-9 <= min(tempos) < 0.965
    assert 1.055 < max(tempos) <= 1.06 + 1e-9
    shifts = [after - at for (at, _, _), (after, _, _) in zip(notes, swayed, strict=True)]
    assert max(map(abs, shifts)) < 0.31
    # The tempo of one note is close to that of the next, unlike a pause.
    assert max(abs(b - a) for a, b in itertools.pairwise(tempos)) < 0.03
    assert play.sway(notes, 1) == swayed
    assert play.sway(notes, 2) != swayed


def test_random_tempo_keeps_chords_and_legato_together():
    notes = ((4, 5, 'A'), (4, 4, 'S'), (5, 6, 'D'))
    (a_down, a_up, _), (s_down, _, _), (d_down, _, _) = moved = play.sway(notes, 1)
    assert a_down == s_down
    assert a_up == d_down
    assert moved != notes


def test_random_moves_drift_from_note_to_note():
    # Independent moves would change by 1.41 times their own spread from one note to the next.
    notes = tuple((at, at, 'A') for at in range(5000))
    moves = [press - at for at, (press, _, _) in enumerate(play.randomize(notes, 1))]
    spread = statistics.pstdev(moves)
    assert spread == pytest.approx(play.RANDOM_LIMIT / 2, rel=0.15)
    changes = statistics.pstdev([b - a for a, b in itertools.pairwise(moves)])
    assert 0.6 < changes / spread < 0.85


def test_random_releases_stay_between_presses_and_do_not_limit_their_moves():
    taps = tuple((at, at, 'A') for at in range(200))
    held = tuple((at, at + 0.99, 'A') for at in range(200))
    moved = play.randomize(held, 1)
    assert [press for press, _, _ in moved] == [press for press, _, _ in play.randomize(taps, 1)]
    for (press, release, _), (following, _, _) in itertools.pairwise(moved):
        assert press < release < following


def test_random_moves_keep_chords_and_legato_together():
    notes = ((0, 1, 'A'), (0, 0, 'S'), (1, 2, 'D'))
    (a_down, a_up, _), (s_down, _, _), (d_down, _, _) = moved = play.randomize(notes, 1)
    assert a_down == s_down
    assert a_up == d_down
    assert moved != notes


def play_chart(monkeypatch: pytest.MonkeyPatch, chart: Path, *options: str) -> None:
    chart.write_text('60 BPM, 4/4, transposed +0 semitones.\n```\nA/S/D/\n```\n', encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['play.py', str(chart), *options])
    play.main()


def test_interrupt_ends_with_one_line(monkeypatch: pytest.MonkeyPatch):
    def interrupt(_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(argparse.ArgumentParser, 'parse_args', interrupt)
    with pytest.raises(SystemExit, match=r'^interrupted$'):
        runpy.run_path(play.__file__, run_name='__main__')


@pytest.mark.usefixtures('toggles')
def test_finished_song_shows_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    play_chart(monkeypatch, tmp_path / 'song.md')
    assert capsys.readouterr().out == '\r0:00 / 0:02\r0:01 / 0:02\r0:02 / 0:02\n'


@pytest.mark.usefixtures('toggles')
def test_printed_seed_repeats_the_performance_from_any_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    played: list[tuple[play.Note, ...]] = []

    def record(notes: tuple[play.Note, ...], *_: object) -> bool:
        played.append(notes)
        return False

    monkeypatch.setattr(play, 'play', record)
    play_chart(monkeypatch, tmp_path / 'song.md', '-r')
    label, seed = capsys.readouterr().out.split()
    assert label == 'seed'
    play_chart(monkeypatch, tmp_path / 'song.md', '-r', seed)
    play_chart(monkeypatch, tmp_path / 'song.md', '-r', seed, '-f', '1')
    play_chart(monkeypatch, tmp_path / 'song.md')
    first, again, later, plain = played
    assert again == first
    assert later == first[1:]
    check(plain, ((0, 'A'), (1, 'S'), (2, 'D')))
    assert first != plain


@pytest.mark.usefixtures('toggles')
def test_random_varies_both_the_tempo_and_the_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    played: list[tuple[play.Note, ...]] = []

    def record(notes: tuple[play.Note, ...], *_: object) -> bool:
        played.append(notes)
        return False

    monkeypatch.setattr(play, 'play', record)
    play_chart(monkeypatch, tmp_path / 'song.md', '-s', '0.5')
    play_chart(monkeypatch, tmp_path / 'song.md', '-s', '0.5', '-r', '1')
    plain, varied = played
    assert varied == play.randomize(play.sway(plain, 1), 1, 0.5)


def test_random_is_rejected_when_stepping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    with pytest.raises(SystemExit):
        play_chart(monkeypatch, tmp_path / 'song.md', '-k', '-r', '0')
    assert '--random does not apply to --step' in capsys.readouterr().err


@pytest.mark.usefixtures('sent')
@pytest.mark.parametrize(('triggers', 'last'), [(2, '0:01 / 0:02\n'), (3, '0:02 / 0:02\n')])
def test_stepping_shows_the_end_only_after_the_last_note(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    triggers: int,
    last: str,
):
    hook_events(monkeypatch, (K_DOWN, K_UP) * triggers)
    play_chart(monkeypatch, tmp_path / 'song.md', '-k')
    assert capsys.readouterr().out.split('\r')[-1] == last


@pytest.mark.parametrize(
    ('value', 'start'),
    [
        ('83', 83),
        ('1:23', 83),
        ('1:02.5', 62.5),
        ('0', 0),
        ('b15', BarPosition(15, 1, 0)),
        ('b15:3', BarPosition(15, 3, 0)),
        ('b015:03:048', BarPosition(15, 3, 48)),
    ],
)
def test_start_takes_a_time_or_a_bar(value: str, start: float | BarPosition):
    assert play.start_position(value) == start


@pytest.mark.parametrize(
    'value', ['-1', 'nan', 'inf', '1:', ':5', '1:2:3', '', 'b', 'b1:', 'b1::2', 'b1:2:3:4', 'b1.5']
)
def test_malformed_start_is_rejected(value: str):
    with pytest.raises(argparse.ArgumentTypeError, match='is not a position'):
        play.start_position(value)


@pytest.mark.parametrize(
    ('position', 'seconds'),
    [
        (BarPosition(1), 0),
        (BarPosition(1, 3), 1),
        # The tempo doubles on bar 2.
        (BarPosition(2, 1, 240), 2.125),
        (BarPosition(2, 2), 2.25),
        (BarPosition(3), math.inf),
    ],
)
def test_a_bar_position_follows_the_tempo_changes(position: BarPosition, seconds: float):
    notes = (Note(0, 60, 1), Note(2160, 62, 2161), Note(2400, 64, 2401))
    chart = play.parse_chart(rendered(notes, ((0, 500_000), (1920, 250_000)), hold=False))
    assert chart.seconds(position) == seconds


@pytest.mark.parametrize('signature', [(4, 4), (6, 8), (3, 2)])
def test_a_bar_position_finds_the_onset_that_lyre_moved_to_a_slot(signature: tuple[int, int]):
    beat = 480 * 4 // signature[1]
    onset = signature[0] * beat + beat + 15  # 1/32 of a quarter note after bar 2 beat 2.
    song = Song(
        (Part(0, '', 0, None, (Note(0, 60, 1), Note(onset, 62, onset + 1))),),
        480,
        ((0, 500_000),),
        signature,
    )
    chart = play.parse_chart(lyre.render(lyre.arrange(song), 'song'))
    assert chart.seconds(BarPosition(2, 2, 15)) == chart.notes[1][0]


def test_a_bar_position_finds_an_onset_off_every_grid():
    # No grid fits both 120 and 320 in a half note, so 320 moves to slot 5 of 16, at 300.
    notes = tuple(Note(tick, 62, tick + 1) for tick in (0, 120, 320, 960))
    song = Song((Part(0, '', 0, None, notes),), 480, ((0, 500_000),), (2, 2))
    chart = play.parse_chart(lyre.render(lyre.arrange(song), 'song'))
    assert chart.seconds(BarPosition(1, 1, 320)) == chart.notes[2][0]


@pytest.mark.parametrize(
    ('position', 'message'),
    [
        (BarPosition(0), 'bars count from 1'),
        (BarPosition(1, 0), 'beats from 1 to 3'),
        (BarPosition(1, 4), 'beats from 1 to 3'),
        (BarPosition(1, 1, 480), 'has 480 ticks'),
    ],
)
def test_a_bar_position_outside_its_bar_is_rejected(position: BarPosition, message: str):
    chart = play.parse_chart('120 BPM, 3/4, 480 ticks per beat.\n```\nA/S/D/\n```\n')
    with pytest.raises(ValueError, match=message):
        chart.seconds(position)


def test_only_a_tick_needs_the_resolution_of_the_chart():
    chart = play.parse_chart('120 BPM, 4/4, transposed +0 semitones.\n```\nA/S/D/F/\n```\n')
    assert chart.seconds(BarPosition(1, 2, 0)) == 0.5
    with pytest.raises(ValueError, match='no ticks per beat'):
        chart.seconds(BarPosition(1, 2, 1))


def start_at(monkeypatch: pytest.MonkeyPatch, chart: Path, start: str) -> None:
    # A slot is 0.15 s, so S is on 3 s, and the summed slots end just below it.
    keys = ('A   /' + '    /' * 4) + 'S  D/'
    text = f'100 BPM, 4/4, transposed +0 semitones.\n```\n{keys}\n```\n'
    chart.write_text(text, encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['play.py', str(chart), '--from', start])
    play.main()


@pytest.mark.usefixtures('toggles')
@pytest.mark.parametrize('start', ['0:03', 'b2:2'])
def test_start_keeps_the_note_on_it_and_drops_the_earlier_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: Sent, start: str
):
    start_at(monkeypatch, tmp_path / 'song.md', start)
    assert [key for _, key, down in sent if down] == ['s', 'd']
    assert sent[0][0] == pytest.approx(TURNED_ON, abs=play.POLL)


@pytest.mark.usefixtures('toggles')
@pytest.mark.parametrize(
    ('start', 'message'),
    [
        ('4', 'no notes at or after --from'),
        ('b9', 'no notes at or after --from'),
        ('b1:5', 'beats from 1 to 4'),
    ],
)
def test_start_outside_the_song_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    start: str,
    message: str,
):
    with pytest.raises(SystemExit):
        start_at(monkeypatch, tmp_path / 'song.md', start)
    assert message in capsys.readouterr().err


def hook_events(monkeypatch: pytest.MonkeyPatch, events: tuple[Event, ...]) -> None:
    def hook(callback: Callable[[KeyboardEvent], None]) -> None:
        # Quitting after the events ends a player that missed one.
        for event_type, code, name in (*events, QUIT):
            callback(KeyboardEvent(event_type, code, name))

    monkeypatch.setattr(play.keyboard, 'hook', hook)


def step_with(
    monkeypatch: pytest.MonkeyPatch,
    notes: tuple[play.Note, ...],
    events: tuple[Event, ...],
    show: Callable[[float], None] = ignore,
    start: float = 0,
) -> None:
    hook_events(monkeypatch, events)
    play.step(notes, show, start)


K_DOWN: Event = ('down', 37, 'k')
K_UP: Event = ('up', 37, 'k')
QUIT: Event = ('down', 41, play.QUIT)


def test_step_keeps_the_gap_before_a_repeated_key(monkeypatch: pytest.MonkeyPatch, sent: Sent):
    # Q is held until the second trigger, which presses it again in a chord with W. The third
    # trigger presses A, which was up, right after the release of W.
    notes = ((0, 1, 'Q'), (1, 1, 'Q'), (1, 2, 'W'), (2, 2, 'A'))
    step_with(monkeypatch, notes, (K_DOWN, K_UP) * 3)
    gap = play.REPRESS_GAP
    assert sent == [
        (0, 'q', True),
        (0, 'q', False),
        (gap, 'q', True),
        (gap, 'w', True),
        (gap, 'q', False),
        (gap, 'w', False),
        (gap, 'a', True),
        (gap, 'a', False),
    ]


@pytest.mark.usefixtures('sent')
def test_step_shows_the_position_of_the_latest_press(monkeypatch: pytest.MonkeyPatch):
    shown: list[float] = []
    notes = ((62, 62, 'A'), (64.5, 64.5, 'S'), (70, 75, 'D'))
    step_with(monkeypatch, notes, (K_DOWN, K_UP) * 3, shown.append, start=60)
    assert shown == [60, 62, 64.5, 70]


def test_step_ignores_the_repeat_of_a_held_trigger(monkeypatch: pytest.MonkeyPatch, sent: Sent):
    step_with(monkeypatch, ((0, 0, 'A'), (1, 1, 'S')), (K_DOWN, K_DOWN))
    assert [key for _, key, down in sent if down] == ['a']


def test_step_takes_triggers_under_caps_lock_and_shift(monkeypatch: pytest.MonkeyPatch, sent: Sent):
    # Caps Lock names the key K. Shift pressed before the release changes the name of that event.
    events: tuple[Event, ...] = (('down', 37, 'K'), K_UP, K_DOWN, ('up', 37, 'K'), K_DOWN)
    step_with(monkeypatch, ((0, 0, 'A'), (1, 1, 'S'), (2, 2, 'D')), events)
    assert [key for _, key, down in sent if down] == ['a', 's', 'd']
