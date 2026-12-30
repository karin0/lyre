'''Play a key chart on the Windsong Lyre by sending key presses to the focused window.'''

import argparse
import bisect
import ctypes
import itertools
import math
import queue
import random
import re
import secrets
import sys
import threading
import time

from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import keyboard

# Press and release in seconds from the start of the song, and the key. A tap releases where it
# presses.
type Note = tuple[float, float, str]

HEADER = re.compile(r'([\d.]+) BPM, (\d+)/(\d+)(?:, (\d+) ticks per beat)?')
TIMESTAMP = re.compile(r'(?:(\d{1,3}):)?(\d{1,5}(?:\.\d+)?)')
BAR_POSITION = re.compile(r'b(\d{1,5})(?::(\d{1,3})(?::(\d{1,5}))?)?')
TOKEN = re.compile(r'<([\d.]+)>|\(([A-Za-z]+)\)|([A-Za-z ])')
# The game reads keys once a frame and drops a press that follows a release of the same key
# in one frame. Two frames at the lowest frame rate of 30 fps cover the jitter of a frame.
REPRESS_GAP = 2 / 30
POLL = 0.02
# The furthest that --random moves a moment, as a share of the shorter gap beside it and in seconds
# of playing. A share under a half keeps the order of the notes. The game reads keys once a frame,
# which hides a move much shorter than the 1/60 s of a frame.
RANDOM_SHARE = 0.2
RANDOM_LIMIT = 0.03
RANDOM_ROWS = 8
# The furthest that --random slows the tempo down and speeds it up, as a share of the tempo.
# Listeners notice slowing down more.
SWAY_SLOW = 0.04
SWAY_FAST = 0.06
SWAY_PERIOD = (10, 20)  # The shortest and longest seconds of a faster and a slower stretch.
TRIGGERS = frozenset(('k', ',', 'space'))
QUIT = '`'
VK_SCROLL = 0x91
SCROLL_SCAN = 0x46
KEYEVENTF_KEYUP = 0x2
TOGGLE_TIMEOUT = 1  # The longest wait in seconds for Windows to handle a toggle of Scroll Lock.


@dataclass(frozen=True)
class BarPosition:
    '''A position as sequencers show it, with bars and beats counted from 1.'''

    bar: int
    beat: int = 1
    tick: int = 0


@dataclass(frozen=True)
class Chart:
    notes: tuple[Note, ...]
    slots: tuple[tuple[Fraction, float], ...]  # (beats, seconds) from the start of the song
    time_signature: tuple[int, int]
    ticks_per_beat: int | None

    def seconds(self, position: BarPosition) -> float:
        '''The time of the first slot from `position` on, or infinity after the last slot.'''
        beats_per_bar, unit = self.time_signature
        if position.bar < 1 or not 1 <= position.beat <= beats_per_bar:
            raise ValueError(f'bars count from 1 and beats from 1 to {beats_per_bar}')
        at = Fraction((position.bar - 1) * beats_per_bar + position.beat - 1)
        if position.tick:
            if self.ticks_per_beat is None:
                raise ValueError('the chart gives no ticks per beat, convert its source again')
            if position.tick >= self.ticks_per_beat:
                raise ValueError(f'a beat of the chart has {self.ticks_per_beat} ticks')
            at += Fraction(position.tick, self.ticks_per_beat)
        # lyre.py moves an onset to its slot by up to 1/32 of a quarter note, or of a beat where
        # no grid fits the beat.
        at -= max(Fraction(unit, 4 * 32), Fraction(1, 32))
        return next((seconds for beats, seconds in self.slots if beats >= at), math.inf)


def parse_chart(text: str) -> Chart:
    '''Time the notes of a chart written by lyre.py from its header tempo and tempo markers.

    Each beat is split evenly among its slots. A lowercase key releases the key pressed before
    it, and a key pressed with no release before its next press is a tap.
    '''
    header = HEADER.search(text)
    if header is None:
        raise ValueError('chart has no tempo line')
    time_signature = int(header[2]), int(header[3])
    quarters_per_beat = 4 / time_signature[1]
    bpm = float(header[1])
    now = 0.0
    notes: list[Note] = []
    slots: list[tuple[Fraction, float]] = []
    held: dict[str, int] = {}  # key -> index of its latest press in notes
    for beat, content in enumerate(text.split('```')[1].replace('\n', '').split('/')):
        tokens = TOKEN.findall(content)
        slot_count = sum(1 for marker, _, _ in tokens if not marker)
        slot = 0
        for marker, chord, single in tokens:
            if marker:
                bpm = float(marker)
                continue
            # The sum of slot lengths can miss a whole second by a rounding error.
            at = round(now, 6)
            slots.append((beat + Fraction(slot, slot_count), at))
            slot += 1
            for key in chord or single.strip():
                if key.isupper():
                    held[key] = len(notes)
                    notes.append((at, at, key))
                elif (i := held.pop(key.upper(), None)) is not None:
                    notes[i] = (notes[i][0], at, key.upper())
                else:
                    raise ValueError(f'{key.upper()} released without a press')
            now += 60 / bpm * quarters_per_beat / slot_count
    return Chart(tuple(notes), tuple(slots), time_signature, int(header[4]) if header[4] else None)


def pink_noise(generator: random.Random) -> Iterator[float]:
    '''Random numbers from -1 to 1 that drift like the timing of a person, with a spread of 0.5.

    A person who plays early stays early for some notes. The deviations have a 1/f spectrum
    (Hennig et al. 2011, doi:10.1371/journal.pone.0026457), which the Voss-McCartney algorithm
    approximates by a sum of rows. Row 0 changes at every number and row k at every 2**k-th,
    except that the last row changes as often as the one before it.
    '''
    rows = [generator.uniform(-1, 1) for _ in range(RANDOM_ROWS)]
    # A uniform number from -1 to 1 has a variance of 1/3.
    scale = 0.5 / math.sqrt(RANDOM_ROWS / 3)
    for i in itertools.count(1):
        yield max(-1, min(sum(rows) * scale, 1))
        trailing_zeros = (i & -i).bit_length() - 1
        for row in (0, min(trailing_zeros + 1, RANDOM_ROWS - 1)):
            rows[row] = generator.uniform(-1, 1)


def sway(notes: tuple[Note, ...], seed: int) -> tuple[Note, ...]:
    '''Speed the song up and slow it down smoothly at random, the same way for the same seed.

    A faster stretch and a slower one, in either order, make up for each other, so the song is back
    on the chart after each pair.
    '''
    # A text gives other numbers than the same seed gives `randomize`.
    generator = random.Random(f'sway {seed}')  # noqa: S311 (the timing of notes is no secret)
    end = max((release for _, release, _ in notes), default=0)
    # The most that a second of the chart may shrink and grow.
    shrink, grow = 1 - 1 / (1 + SWAY_FAST), 1 / (1 - SWAY_SLOW) - 1
    knots, shifts = [0.0], [0.0]
    while knots[-1] <= end:
        first, second = (generator.uniform(*SWAY_PERIOD) for _ in range(2))
        depth = generator.uniform(0.5, 1)
        sign = generator.choice((-1, 1))
        away_limit, back_limit = (shrink, grow) if sign < 0 else (grow, shrink)
        # The stretch with the lower limit lasts longer, so that both can reach their limits.
        away = first * back_limit / (shrink + grow)
        back = second * away_limit / (shrink + grow)
        # The steepest slope of a half cosine of height h over t seconds is h * pi / (2 * t).
        height = depth * min(away_limit * away, back_limit * back) * 2 / math.pi
        knots += [knots[-1] + away, knots[-1] + away + back]
        shifts += [sign * height, 0]

    def moved(at: float) -> float:
        i = bisect.bisect_right(knots, at) - 1
        share = (at - knots[i]) / (knots[i + 1] - knots[i])
        return at + shifts[i] + (shifts[i + 1] - shifts[i]) * (1 - math.cos(math.pi * share)) / 2

    return tuple((moved(press), moved(release), key) for press, release, key in notes)


def randomize(notes: tuple[Note, ...], seed: int, speed: float = 1) -> tuple[Note, ...]:
    '''Move each moment with a press a little, the same way for the same seed.

    The keys of one moment move together, so a chord stays whole. A release between two presses
    moves in proportion to its place between them, so it stays between them, and a key released
    where the next one is pressed still is. Each moment moves from its own time in the chart, so the
    moves do not add up over the song. RANDOM_LIMIT holds for the notes played at `speed`.
    '''
    presses = sorted({press for press, _, _ in notes})
    gaps = [math.inf, *(after - at for at, after in itertools.pairwise(presses)), math.inf]
    noise = pink_noise(random.Random(seed))  # noqa: S311 (the timing of notes is no secret)
    limit = RANDOM_LIMIT * speed
    moves = [min(RANDOM_SHARE * min(gap), limit) * next(noise) for gap in itertools.pairwise(gaps)]

    def moved(at: float) -> float:
        i = bisect.bisect_right(presses, at) - 1
        if i == len(presses) - 1:
            return at + moves[i]
        share = (at - presses[i]) / (presses[i + 1] - presses[i])
        return at + moves[i] + share * (moves[i + 1] - moves[i])

    return tuple((moved(press), moved(release), key) for press, release, key in notes)


def timeline(notes: tuple[Note, ...]) -> list[tuple[float, int, str, bool]]:
    '''Key actions (seconds, order, key, down) sorted by time.

    At one moment, held keys release before new presses, and taps release after all presses
    so that a chord goes down together. A held key goes up at least REPRESS_GAP before its next
    press, or right after its own press if the two are closer than that.
    '''
    following: dict[str, float] = {}  # key -> its next press
    actions: list[tuple[float, int, str, bool]] = []
    for press, release, key in sorted(notes, reverse=True):
        release = max(press, min(release, following.get(key, math.inf) - REPRESS_GAP))
        following[key] = press
        actions.append((press, 1, key, True))
        actions.append((release, 2 if release == press else 0, key, False))
    return sorted(actions)


def release(down: set[int]) -> None:
    for code in down:
        keyboard.release(code)
    down.clear()


def perform(notes: tuple[Note, ...], wait: Callable[[float, set[int]], bool]) -> bool:
    '''Send each key action once `wait` returns for its time, and tell whether all were sent.

    It stops when `wait` returns False. `wait` receives the scan codes held down and may release
    them, and a later release of a key that is up is skipped. A chord waits until each of its keys
    has been up for REPRESS_GAP, since `wait` may return for a release and the next press at once.
    '''
    # keyboard builds its name table on the first lookup, which would delay the first note.
    codes = {key: keyboard.key_to_scan_codes(key.lower())[0] for _, _, key in notes}
    down: set[int] = set()
    ready: dict[int, float] = {}  # scan code -> when the game accepts its next press
    try:
        for (at, _, press), actions in itertools.groupby(
            timeline(notes), key=lambda a: (a[0], a[1], a[3])
        ):
            if not wait(at, down):
                return False
            chord = [codes[key] for _, _, key, _ in actions]
            if press:
                now = time.monotonic()
                time.sleep(max(0, *(ready.get(code, now) - now for code in chord)))
                for code in chord:
                    keyboard.press(code)
                    down.add(code)
            else:
                for code in down.intersection(chord):
                    keyboard.release(code)
                    down.discard(code)
                    ready[code] = time.monotonic() + REPRESS_GAP
    finally:
        release(down)
    return True


def scroll_lock() -> bool:
    return bool(ctypes.windll.user32.GetKeyState(VK_SCROLL) & 1)


def scroll_lock_held() -> bool:
    return bool(ctypes.windll.user32.GetAsyncKeyState(VK_SCROLL) & 0x8000)


def toggle_scroll_lock() -> None:
    # keyboard.send('scroll lock') sends the extended scan code 0xE046 first, which is Ctrl+Break.
    user32 = ctypes.windll.user32
    user32.keybd_event(VK_SCROLL, SCROLL_SCAN, 0, 0)
    user32.keybd_event(VK_SCROLL, SCROLL_SCAN, KEYEVENTF_KEYUP, 0)


def turn_off_scroll_lock() -> None:
    '''Turn Scroll Lock off, or leave it on while its key is down, as the player just pressed it.

    Windows takes a toggle sent while the key is down for a key repeat, which changes nothing.
    '''
    if scroll_lock() and not scroll_lock_held():
        toggle_scroll_lock()
        deadline = time.monotonic() + TOGGLE_TIMEOUT
        while scroll_lock() and time.monotonic() < deadline:
            time.sleep(POLL)


def minutes(seconds: float) -> str:
    return f'{int(seconds) // 60}:{int(seconds) % 60:02}'


@contextmanager
def display(length: float) -> Generator[Callable[[float], None]]:
    '''Give a function that shows a position in the song over the one before, on one line.

    The legacy Windows console blocks output while text in it is selected, so a thread of its own
    prints the positions, and the keys go on.
    '''
    positions: queue.SimpleQueue[float | None] = queue.SimpleQueue()

    def run() -> None:
        while (position := positions.get()) is not None:
            print(f'\r{minutes(position)} / {minutes(length)}', end='', flush=True)
        print()

    thread = threading.Thread(target=run)
    thread.start()
    try:
        yield positions.put
    finally:
        positions.put(None)
        thread.join()


def play(
    notes: tuple[Note, ...],
    playing: Callable[[], bool],
    show: Callable[[float], None],
    start: float = 0,
    speed: float = 1,
) -> bool:
    '''Send the notes on a clock that runs while `playing` holds, from `start`, or from the first
    press where --random moved it ahead of `start`.

    A pause releases the held keys, and they stay up after it. `show` gets the position
    whenever its second changes. It and `start` are times in the song at its own tempo, while the
    clock counts the seconds of playing at `speed`.
    '''
    clock = min(start, *(press for press, _, _ in notes)) / speed
    last = time.monotonic()
    running = False
    shown = -1

    def wait(at: float, down: set[int]) -> bool:
        nonlocal clock, last, running, shown
        while True:
            now = time.monotonic()
            if running:
                clock += now - last
            last = now
            running = playing()
            if not running:
                release(down)
            if running and clock >= at:
                return True
            if (position := int(max(start, clock * speed))) != shown:
                show(position)
                shown = position
            time.sleep(min(at - clock, POLL) if running else POLL)

    return perform(tuple((down / speed, up / speed, key) for down, up, key in notes), wait)


def step(notes: tuple[Note, ...], show: Callable[[float], None], start: float = 0) -> bool:
    '''Advance to the next press on each trigger key, ignoring the key repeat of a held trigger.

    Releases between two presses are sent with the later press, and those after the last
    press on one more trigger. While waiting for a trigger, `show` gets the position of the latest
    press, or `start` before the first. The result tells whether the song was played to its end.
    '''
    downs: queue.SimpleQueue[str] = queue.SimpleQueue()
    held: set[int] = set()

    def on_event(event: keyboard.KeyboardEvent) -> None:
        # The name follows Shift and Caps Lock, the scan code does not.
        if event.event_type == keyboard.KEY_UP:
            held.discard(event.scan_code)
        elif event.scan_code not in held:
            held.add(event.scan_code)
            downs.put((event.name or '').lower())

    keyboard.hook(on_event)
    presses = iter(sorted({press for press, _, _ in notes}))
    reached = -math.inf

    def wait(at: float, _: set[int]) -> bool:
        nonlocal reached
        while at > reached:
            show(max(start, reached))
            while (name := downs.get()) not in TRIGGERS:
                if name == QUIT:
                    return False
            reached = next(presses, math.inf)
        return True

    return perform(notes, wait)


def positive(value: str) -> float:
    if not 0 < (number := float(value)) < math.inf:
        raise argparse.ArgumentTypeError(f'{value} is not positive and finite')
    return number


def start_position(value: str) -> float | BarPosition:
    if match := TIMESTAMP.fullmatch(value):
        return int(match[1] or 0) * 60 + float(match[2])
    if match := BAR_POSITION.fullmatch(value):
        return BarPosition(*(int(number) for number in match.groups() if number))
    raise argparse.ArgumentTypeError(f'{value} is not a position such as 1:23, 83 or b15:3:240')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('chart', type=Path)
    parser.add_argument(
        '-f',
        '--from',
        dest='start',
        type=start_position,
        default=0,
        metavar='POSITION',
        help='start at a time of the song at its own tempo, such as 1:23 (min:sec) or 83 (sec), '
        'or at a position such as b15, b15:3 or b15:3:240 (bar:beat:tick)',
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        '-k', '--step', action='store_true', help='press on each K, comma or space; ` quits'
    )
    mode.add_argument(
        '-s', '--speed', type=positive, default=1, help='multiply the tempo, such as 0.8 or 1.25'
    )
    parser.add_argument(
        '-r',
        '--random',
        dest='seed',
        type=int,
        nargs='?',
        const=secrets.randbelow(1_000_000),
        metavar='SEED',
        help='vary the tempo and the notes a little at random, as a hand does, and print the seed, '
        'which plays the song the same way when given here',
    )
    args = parser.parse_args()
    if args.step and args.seed is not None:
        parser.error('--random does not apply to --step, whose timing is that of your presses')
    if not args.step:
        # A press during the rest of the startup counts, so an earlier song's lock goes off first.
        turn_off_scroll_lock()
    path: Path = args.chart
    chart = parse_chart(path.read_text(encoding='utf-8'))
    start: float | BarPosition = args.start
    if isinstance(start, BarPosition):
        try:
            start = chart.seconds(start)
        except ValueError as e:
            parser.error(str(e))
    # Moving the whole song before the cut gives a passage the same moves from any start.
    moved = chart.notes
    if args.seed is not None:
        moved = randomize(sway(moved, args.seed), args.seed, args.speed)
    notes = tuple(
        note for note, (press, _, _) in zip(moved, chart.notes, strict=True) if press >= start
    )
    if not notes:
        parser.error('the chart has no notes at or after --from')
    if args.seed is not None:
        print(f'seed {args.seed}')
    length = max(release for _, release, _ in notes)
    with display(length) as show:
        if args.step:
            finished = step(notes, show, start)
        else:
            finished = play(notes, scroll_lock, show, start, args.speed)
            turn_off_scroll_lock()
        if finished:
            show(length)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('interrupted')
