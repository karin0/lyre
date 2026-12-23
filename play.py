'''Play a key chart on the Windsong Lyre by sending key presses to the focused window.'''

import argparse
import ctypes
import itertools
import math
import queue
import re
import time

from collections.abc import Callable
from pathlib import Path

import keyboard

# Press and release in seconds from the start, and the key. A tap releases where it presses.
type Note = tuple[float, float, str]

HEADER = re.compile(r'([\d.]+) BPM, \d+/(\d+)')
TOKEN = re.compile(r'<([\d.]+)>|\(([A-Za-z]+)\)|([A-Za-z ])')
START_DELAY = 1  # Time to switch to the game window.
# The game reads keys once a frame and drops a press that follows a release of the same key
# in one frame. Two frames at the lowest frame rate of 30 fps cover the jitter of a frame.
REPRESS_GAP = 2 / 30
POLL = 0.02
TRIGGERS = frozenset(('k', ',', 'space'))
QUIT = '`'
VK_SCROLL = 0x91
SCROLL_SCAN = 0x46
KEYEVENTF_KEYUP = 0x2


def parse_chart(text: str, speed: float = 1) -> tuple[Note, ...]:
    '''Time the notes of a chart written by lyre.py from its header tempo and tempo markers.

    Every tempo is multiplied by `speed`, and each beat is split evenly among its slots. A
    lowercase key releases the key pressed before it, and a key pressed with no release before
    its next press is a tap.
    '''
    header = HEADER.search(text)
    if header is None:
        raise ValueError('chart has no tempo line')
    quarters_per_beat = 4 / int(header[2])
    bpm = float(header[1])
    now = 0.0
    notes: list[Note] = []
    held: dict[str, int] = {}  # key -> index of its latest press in notes
    for beat in text.split('```')[1].replace('\n', '').split('/'):
        tokens = TOKEN.findall(beat)
        slots = sum(1 for marker, _, _ in tokens if not marker)
        for marker, chord, single in tokens:
            if marker:
                bpm = float(marker)
                continue
            for key in chord or single.strip():
                if key.isupper():
                    held[key] = len(notes)
                    notes.append((now, now, key))
                elif (i := held.pop(key.upper(), None)) is not None:
                    notes[i] = (notes[i][0], now, key.upper())
                else:
                    raise ValueError(f'{key.upper()} released without a press')
            now += 60 / (bpm * speed) * quarters_per_beat / slots
    return tuple(notes)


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


def perform(notes: tuple[Note, ...], wait: Callable[[float, set[int]], bool]) -> None:
    '''Send each key action once `wait` returns for its time, stopping when it returns False.

    `wait` receives the scan codes held down and may release them, and a later release of a
    key that is up is skipped. A chord waits until each of its keys has been up for REPRESS_GAP,
    since `wait` may return for a release and the next press at once.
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
                return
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


def scroll_lock() -> bool:
    return bool(ctypes.windll.user32.GetKeyState(VK_SCROLL) & 1)


def toggle_scroll_lock() -> None:
    # keyboard.send('scroll lock') sends the extended scan code 0xE046 first, which is Ctrl+Break.
    user32 = ctypes.windll.user32
    user32.keybd_event(VK_SCROLL, SCROLL_SCAN, 0, 0)
    user32.keybd_event(VK_SCROLL, SCROLL_SCAN, KEYEVENTF_KEYUP, 0)


def play(notes: tuple[Note, ...], playing: Callable[[], bool]) -> None:
    '''Send the notes on a clock that runs while `playing` holds, from START_DELAY before 0.

    A pause releases the held keys, and they stay up after it.
    '''
    clock = -START_DELAY
    last = time.monotonic()

    def wait(at: float, down: set[int]) -> bool:
        nonlocal clock, last
        while True:
            now = time.monotonic()
            if playing():
                clock += now - last
            else:
                release(down)
            last = now
            if clock >= at:
                return True
            time.sleep(min(at - clock, POLL))

    perform(notes, wait)


def step(notes: tuple[Note, ...]) -> None:
    '''Advance to the next press on each trigger key, ignoring the key repeat of a held trigger.

    Releases between two presses are sent with the later press, and those after the last
    press on one more trigger.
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
            while (name := downs.get()) not in TRIGGERS:
                if name == QUIT:
                    return False
            reached = next(presses, math.inf)
        return True

    perform(notes, wait)


def positive(value: str) -> float:
    if not 0 < (number := float(value)) < math.inf:
        raise argparse.ArgumentTypeError(f'{value} is not positive and finite')
    return number


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('chart', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        '-k', '--step', action='store_true', help='press on each K, comma or space; ` quits'
    )
    mode.add_argument(
        '-s', '--speed', type=positive, default=1, help='multiply the tempo, such as 0.8 or 1.25'
    )
    args = parser.parse_args()
    chart: Path = args.chart
    notes = parse_chart(chart.read_text(encoding='utf-8'), args.speed)
    if args.step:
        step(notes)
    else:
        play(notes, scroll_lock)
        if scroll_lock():
            toggle_scroll_lock()


if __name__ == '__main__':
    main()
