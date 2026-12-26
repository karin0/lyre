import argparse

from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pytest

from keyboard import KeyboardEvent

import lyre
import play

from lyre import Note, Part, Song


@pytest.fixture(autouse=True)
def scan_codes_are_key_names(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(key: str) -> tuple[str]:
        return (key,)

    monkeypatch.setattr(play.keyboard, 'key_to_scan_codes', resolve)


def check(notes: tuple[play.Note, ...], expected: tuple[tuple[float, str], ...]) -> None:
    '''Compare taps by their press times and keys.'''
    assert all(press == release for press, release, _ in notes)
    assert [k for _, _, k in notes] == [k for _, k in expected]
    assert [t for t, _, _ in notes] == pytest.approx([t for t, _ in expected])


def rendered(notes: tuple[Note, ...], tempos: tuple[tuple[int, int], ...], hold: bool) -> str:
    song = Song((Part('', 0, None, notes),), 480, tempos, (4, 4))
    return lyre.render(lyre.arrange(song, hold=hold), 'song')


def test_chart_presses_follow_the_tempo_line():
    notes = (Note(0, 60, 1), Note(0, 72, 1), Note(120, 72, 121), Note(2040, 79, 2041))
    # 120 BPM is 0.5 s per beat, so a sixteenth note is 0.125 s.
    assert play.parse_chart(rendered(notes, ((0, 500_000),), hold=False)) == (
        (0, 0, 'A'),
        (0, 0, 'Q'),
        (0.125, 0.125, 'Q'),
        (2.125, 2.125, 'T'),
    )


def test_chart_holds_and_tempo_changes_survive_rendering():
    notes = (Note(0, 60, 960), Note(0, 72, 480), Note(480, 72, 481), Note(960, 64, 1200))
    # A beat is 0.5 s at 120 BPM and 0.25 s from beat 2 at 240 BPM.
    assert play.parse_chart(rendered(notes, ((0, 500_000), (960, 250_000)), hold=True)) == (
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
        play.parse_chart('120 BPM, 4/4, transposed +0 semitones.\n```\nA/B C /GHJ/\n```\n'),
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


def test_play_clock_stops_while_paused_and_the_pause_releases_held_keys(
    monkeypatch: pytest.MonkeyPatch,
):
    now = 0.0
    sent: list[tuple[float, str, bool]] = []

    def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds

    def press(key: str) -> None:
        sent.append((now, key, True))

    def release(key: str) -> None:
        sent.append((now, key, False))

    monkeypatch.setattr(play.time, 'monotonic', lambda: now)
    monkeypatch.setattr(play.time, 'sleep', sleep)
    monkeypatch.setattr(play.keyboard, 'press', press)
    monkeypatch.setattr(play.keyboard, 'release', release)
    # Paused from 1.5 s to 3.5 s, so the note at 1 s of play time sounds at 4 s, and Q held
    # until 2 s of play time goes up at the pause.
    play.play(((0, 2, 'Q'), (1, 1, 'A')), lambda: not 1.5 <= now < 3.5)
    assert [(k, down) for _, k, down in sent] == [
        ('q', True),
        ('q', False),
        ('a', True),
        ('a', False),
    ]
    assert [t for t, _, _ in sent] == pytest.approx([play.START_DELAY, 1.5, 4, 4], abs=play.POLL)


def test_song_played_to_its_end_turns_scroll_lock_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    chart = tmp_path / 'song.md'
    chart.write_text('120 BPM, 4/4, transposed +0 semitones.\n```\nA/\n```\n', encoding='utf-8')
    now = 0.0
    toggled: list[float] = []

    def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds

    def ignore(_: str) -> None:
        pass

    monkeypatch.setattr('sys.argv', ['play.py', str(chart)])
    monkeypatch.setattr(play, 'scroll_lock', lambda: True)
    monkeypatch.setattr(play.time, 'monotonic', lambda: now)
    monkeypatch.setattr(play.time, 'sleep', sleep)
    monkeypatch.setattr(play.keyboard, 'press', ignore)
    monkeypatch.setattr(play.keyboard, 'release', ignore)
    monkeypatch.setattr(play, 'toggle_scroll_lock', lambda: toggled.append(now))
    play.main()
    assert toggled == [pytest.approx(play.START_DELAY)]


type Sent = list[tuple[float, str, bool]]
type Event = tuple[Literal['down', 'up'], int, str]


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    '''The keys sent on a clock that only sleeping advances.'''
    now = 0.0
    keys: Sent = []

    def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds

    def press(key: str) -> None:
        keys.append((now, key, True))

    def release(key: str) -> None:
        keys.append((now, key, False))

    monkeypatch.setattr(play.time, 'monotonic', lambda: now)
    monkeypatch.setattr(play.time, 'sleep', sleep)
    monkeypatch.setattr(play.keyboard, 'press', press)
    monkeypatch.setattr(play.keyboard, 'release', release)
    return keys


def test_speed_and_start_scale_the_notes_but_not_the_delay(sent: Sent):
    # At double speed from 2 s, the note at 3 s sounds half a second after the delay.
    play.play(((2, 2, 'A'), (3, 5, 'S')), lambda: True, start=2, speed=2)
    delay = play.START_DELAY
    assert [(key, down) for _, key, down in sent] == [
        ('a', True),
        ('a', False),
        ('s', True),
        ('s', False),
    ]
    assert [t for t, _, _ in sent] == pytest.approx(
        [delay, delay, delay + 0.5, delay + 1.5], abs=play.POLL
    )


@pytest.mark.usefixtures('sent')
def test_position_updates_each_second_of_the_song_on_one_line(capsys: pytest.CaptureFixture[str]):
    # The pause at 1:01 prints no further line.
    def playing() -> bool:
        return not 1.6 <= play.time.monotonic() < 5

    play.play(((60, 60, 'A'), (63.5, 63.5, 'S')), playing, start=60, speed=2)
    assert capsys.readouterr().out.split('\r') == [
        '',
        '1:00 / 1:03',
        '1:01 / 1:03',
        '1:02 / 1:03',
        '1:03 / 1:03',
        '1:03 / 1:03',
    ]


def test_blocked_output_pauses_the_song(monkeypatch: pytest.MonkeyPatch, sent: Sent):
    def show(position: float, _: float) -> None:
        if position == 2:
            play.time.sleep(100)

    monkeypatch.setattr(play, 'show', show)
    play.play(((1, 1, 'A'), (3, 3, 'S'), (4, 4, 'D')), lambda: True)
    delay = play.START_DELAY
    assert [t for t, _, down in sent if down] == pytest.approx(
        [delay + 1, delay + 103, delay + 104], abs=play.POLL
    )


@pytest.mark.parametrize(
    ('value', 'seconds'), [('83', 83), ('1:23', 83), ('1:02.5', 62.5), ('0', 0)]
)
def test_start_takes_minutes_or_seconds(value: str, seconds: float):
    assert play.timestamp(value) == seconds


@pytest.mark.parametrize('value', ['-1', 'nan', 'inf', '1:', ':5', '1:2:3', ''])
def test_malformed_start_is_rejected(value: str):
    with pytest.raises(argparse.ArgumentTypeError, match='is not a time'):
        play.timestamp(value)


def start_at(monkeypatch: pytest.MonkeyPatch, chart: Path, start: str) -> None:
    # A slot is 0.15 s, so S is on 3 s, and the summed slots end just below it.
    keys = ('A   /' + '    /' * 4) + 'S  D/'
    text = f'100 BPM, 4/4, transposed +0 semitones.\n```\n{keys}\n```\n'
    chart.write_text(text, encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['play.py', str(chart), '--start', start])
    monkeypatch.setattr(play, 'scroll_lock', lambda: True)
    monkeypatch.setattr(play, 'toggle_scroll_lock', lambda: None)
    play.main()


def test_start_keeps_the_note_on_it_and_drops_the_earlier_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: Sent
):
    start_at(monkeypatch, tmp_path / 'song.md', '0:03')
    assert [key for _, key, down in sent if down] == ['s', 'd']
    assert sent[0][0] == pytest.approx(play.START_DELAY, abs=play.POLL)


def test_start_after_the_last_note_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    with pytest.raises(SystemExit):
        start_at(monkeypatch, tmp_path / 'song.md', '4')
    assert 'no notes from --start on' in capsys.readouterr().err


def step_with(
    monkeypatch: pytest.MonkeyPatch,
    notes: tuple[play.Note, ...],
    events: tuple[Event, ...],
    start: float = 0,
) -> None:
    def hook(callback: Callable[[KeyboardEvent], None]) -> None:
        # Quitting after the events ends a player that missed one.
        for event_type, code, name in (*events, QUIT):
            callback(KeyboardEvent(event_type, code, name))

    monkeypatch.setattr(play.keyboard, 'hook', hook)
    play.step(notes, start)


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
def test_step_shows_the_position_of_the_latest_press(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    notes = ((62, 62, 'A'), (64.5, 64.5, 'S'), (70, 75, 'D'))
    step_with(monkeypatch, notes, (K_DOWN, K_UP) * 3, start=60)
    assert capsys.readouterr().out.split('\r') == [
        '',
        '1:00 / 1:15',
        '1:02 / 1:15',
        '1:04 / 1:15',
        '1:10 / 1:15',
    ]


@pytest.mark.usefixtures('sent')
@pytest.mark.parametrize(('triggers', 'last'), [(1, '0:01 / 0:02'), (2, '0:02 / 0:02')])
def test_step_shows_the_end_only_after_the_last_note(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    triggers: int,
    last: str,
):
    step_with(monkeypatch, ((1, 1, 'A'), (2, 2, 'S')), (K_DOWN, K_UP) * triggers)
    assert capsys.readouterr().out.split('\r')[-1] == last


def test_step_sends_the_keys_before_showing_their_position(
    monkeypatch: pytest.MonkeyPatch, sent: Sent
):
    presses_shown: list[tuple[float, int]] = []

    def show(position: float, _: float) -> None:
        presses_shown.append((position, sum(down for _, _, down in sent)))

    monkeypatch.setattr(play, 'show', show)
    step_with(monkeypatch, ((1, 1, 'A'), (2, 2, 'S')), (K_DOWN,))
    assert presses_shown == [(0, 0), (1, 1)]


def test_step_ignores_the_repeat_of_a_held_trigger(monkeypatch: pytest.MonkeyPatch, sent: Sent):
    step_with(monkeypatch, ((0, 0, 'A'), (1, 1, 'S')), (K_DOWN, K_DOWN))
    assert [key for _, key, down in sent if down] == ['a']


def test_step_takes_triggers_under_caps_lock_and_shift(monkeypatch: pytest.MonkeyPatch, sent: Sent):
    # Caps Lock names the key K. Shift pressed before the release changes the name of that event.
    events: tuple[Event, ...] = (('down', 37, 'K'), K_UP, K_DOWN, ('up', 37, 'K'), K_DOWN)
    step_with(monkeypatch, ((0, 0, 'A'), (1, 1, 'S'), (2, 2, 'D')), events)
    assert [key for _, key, down in sent if down] == ['a', 's', 'd']
