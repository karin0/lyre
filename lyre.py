'''Convert a MIDI file or a community chart into a key chart for an instrument in Genshin Impact.'''

import argparse
import ast
import bisect
import math
import re
import sys

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path

import mido

ROWS = LOWER, MIDDLE, UPPER = 'ZXCVBNM', 'ASDFGHJ', 'QWERTYU'
KEYS = ''.join(ROWS)  # In ascending pitch on every instrument.
WHITE = (0, 2, 4, 5, 7, 9, 11)
HIGHEST = 83  # B5 on every instrument.

# Roughness of each interval class 0..6 (unison through tritone).
ROUGHNESS = (0, 1, 0.5, 0.1, 0.1, 0.1, 0.8)
GRID_DIVISIONS = (1, 2, 3, 4, 6, 8, 12, 16)
DRUM_CHANNEL = 9
# Black-key notes a change of transposition must save. Several bars of a new key exceed it, a
# chromatic run or a few borrowed chords do not.
KEY_CHANGE_COST = 16
# Skyline notes outside the range that a change of shift by an octave must save, with --octaves.
# A four-bar chorale around C4 moves onto the horn at 5 or less, and lower values also move single
# beats. A value per song waits on a song needing it.
OCTAVE_CHANGE_COST = 5
# Semitones below the top note of its onset from which a note is accompaniment, a perfect fifth. A
# melody running under a chord tone stays closer to it.
ACCOMPANIMENT_DISTANCE = 7
# Share of the bars in which the sparser of two parts strikes, from which they play together. A
# soloist who takes over with a pickup after each four-bar phrase shares two bars in five.
TOGETHER_SHARE = Fraction(1, 2)
BARS_PER_PARAGRAPH = 4
# The preview of a chord key: the strings sound one after another, brighter than single notes and
# fading faster, as in recordings of the game. In them a strum adds about 2 dB to three single
# notes and loses 10 dB in 0.2 s. The velocity and the ring are lower than these give, chosen by
# listening on the Microsoft GS Wavetable Synth.
STRING_DELAY = 10_000  # Microseconds between two strings.
STRUM_PROGRAM = 25  # Steel guitar.
STRUM_VELOCITY = 55
STRUM_RING = 150_000  # Microseconds until the strings are released.
VELOCITY = 80
MIDI_SUFFIXES = ('.mid', '.midi')

SLOT_PATTERN = rf'\([{KEYS}]+\)|[{KEYS}]| '
LOOSE_TOKEN = re.compile(rf'{SLOT_PATTERN}|[{{【\[]|[}}】\]]')
SLOT = re.compile(SLOT_PATTERN)
TEMPO_MARKER = re.compile(r'<([\d.]+)>')
BEAT_TOKEN = re.compile(rf'{TEMPO_MARKER.pattern}|{SLOT_PATTERN}')
NOTE_DELAY = Fraction('0.15')
SPACE_DELAY = Fraction('0.1')
LOOSE_TICKS_PER_BEAT = 480
ASCII_PARENTHESES = str.maketrans(  # Chinese input methods write the full-width ones.
    '\N{FULLWIDTH LEFT PARENTHESIS}\N{FULLWIDTH RIGHT PARENTHESIS}', '()'
)


def row(keys: str, lowest: int) -> dict[str, int]:
    return {k: lowest + w for k, w in zip(keys, WHITE, strict=True)}


@dataclass(frozen=True)
class Instrument:
    pitches: Mapping[str, int]  # key -> pitch, for the keys that play single notes
    program: int  # The General MIDI program of the preview.
    # key -> pitches in the order they sound, for the keys that strum a chord.
    chords: Mapping[str, tuple[int, ...]] = field(default_factory=dict[str, tuple[int, ...]])

    @property
    def lowest(self) -> int:
        return min(self.pitches.values())

    @property
    def key_of(self) -> dict[int, str]:
        return {p: k for k, p in self.pitches.items()}


HARP = 46  # The closest timbre to the lyre.
LYRE = Instrument(row(LOWER, 48) | row(MIDDLE, 60) | row(UPPER, 72), HARP)
HORN = Instrument(row(MIDDLE, 60) | row(UPPER, 72), HARP)
NYLON_GUITAR = 24  # The closest timbre to the ukulele.
UKULELE_NOTES = Instrument(row(LOWER, 60) | row(MIDDLE, 72), NYLON_GUITAR)
UKULELE_CHORDS = replace(
    UKULELE_NOTES,
    chords={  # C, Dm, Em, F, G, Am and G7, measured on a recording of the game.
        'Q': (67, 60, 64, 72),
        'W': (69, 62, 65),
        'E': (67, 64, 71),
        'R': (69, 60, 65),
        'T': (67, 62, 71),
        'Y': (69, 60, 64),
        'U': (67, 62, 65, 71),
    },
)
UKULELES = {'chords': UKULELE_CHORDS, 'notes': UKULELE_NOTES}


@dataclass(frozen=True)
class Note:
    tick: int
    pitch: int
    end: int


@dataclass(frozen=True)
class Strike:
    '''A note once it has its key.'''

    tick: int
    key: str
    end: int


@dataclass(frozen=True)
class Part:
    '''The pitched notes of one channel in one track.'''

    index: int  # In the source, as --list-parts shows it.
    name: str
    channel: int
    program: int | None
    notes: tuple[Note, ...]


@dataclass(frozen=True)
class Song:
    parts: tuple[Part, ...]
    ticks_per_beat: int
    tempos: tuple[tuple[int, int], ...]  # (tick, microseconds per quarter note), from tick 0
    time_signature: tuple[int, int]

    @property
    def notes(self) -> tuple[Note, ...]:
        return tuple(
            sorted((n for p in self.parts for n in p.notes), key=lambda n: (n.tick, n.pitch))
        )


# A tick, the order among the messages of one tick, and the message.
type TimedMessage = tuple[int, int, mido.Message | mido.MetaMessage]

# A key and the beats it stays down, 0 for a tap.
type Press = tuple[str, Fraction]


@dataclass(frozen=True)
class Chart:
    '''Times are in beats of the time signature, on the grid chosen for each beat.'''

    events: tuple[tuple[Fraction, tuple[Press, ...]], ...]  # (time, presses in the order of KEYS)
    tempos: tuple[tuple[Fraction, int], ...]  # (time, microseconds per quarter note)
    beat_ticks: int
    beats_per_bar: int
    transposes: tuple[tuple[Fraction, int], ...]  # (time, semitones), from time 0
    part_shifts: tuple[tuple[int, int], ...]  # (part index, semitones on top of `transposes`)
    folded_melody: tuple[Fraction, ...]  # The times where the melody leaves the range.
    song: Song
    instrument: Instrument


def read_midi(path: Path) -> Song:
    midi = mido.MidiFile(path)
    parts: list[Part] = []
    tempos: list[tuple[int, int]] = []
    signatures: list[tuple[int, tuple[int, int]]] = []
    for track in midi.tracks:
        tick = 0
        notes: dict[int, list[Note]] = {}  # channel -> notes
        programs: dict[int, int] = {}
        sounding: dict[tuple[int, int], list[int]] = {}  # (channel, pitch) -> onsets
        for msg in track:
            tick += msg.time
            match msg:
                case mido.Message(type='note_on', velocity=v, channel=c, note=pitch) if (
                    v > 0 and c != DRUM_CHANNEL
                ):
                    sounding.setdefault((c, pitch), []).append(tick)
                case mido.Message(type='note_on' | 'note_off', channel=c, note=pitch) if (
                    sounding.get((c, pitch))
                ):
                    notes.setdefault(c, []).append(Note(sounding[c, pitch].pop(0), pitch, tick))
                case mido.Message(type='program_change', channel=c, program=program):
                    programs[c] = program
                case mido.MetaMessage(type='set_tempo', tempo=tempo):
                    tempos.append((tick, tempo))
                case mido.MetaMessage(type='time_signature', numerator=n, denominator=d):
                    signatures.append((tick, (n, d)))
                case _:
                    pass
        for (c, pitch), ts in sounding.items():
            notes.setdefault(c, []).extend(Note(t, pitch, tick) for t in ts)
        parts.extend(
            Part(i, track.name, c, programs.get(c), tuple(sorted(notes[c], key=lambda n: n.tick)))
            for i, c in enumerate(sorted(notes), len(parts))
        )
    tempos.sort(key=lambda t: t[0])
    if not tempos or tempos[0][0] > 0:
        tempos.insert(0, (0, 500_000))  # The MIDI default of 120 BPM.
    return Song(
        parts=tuple(parts),
        ticks_per_beat=midi.ticks_per_beat,
        tempos=tuple(tempos),
        time_signature=min(signatures)[1] if signatures else (4, 4),
    )


def positive(value: str, line: int) -> Fraction:
    if (number := Fraction(value)) <= 0:
        raise ValueError(f'line {line}: {value} is not positive')
    return number


def read_loose(text: str) -> Song:
    '''Read a community chart as one part of taps in 4/4.

    With fixed delays, a key takes a sixteenth note at the tempo its delay implies. From a
    tempo marker on, each separator closes a beat that splits evenly among its slots.
    '''
    tpb = LOOSE_TICKS_PER_BEAT
    notes: list[Note] = []
    tempos: list[tuple[int, int]] = []
    beats: list[tuple[int, str, int, bool]] = []  # (line, text, slots, key after the first slot)
    now = Fraction(0)  # In beats.
    note_delay, space_delay = NOTE_DELAY, SPACE_DELAY
    bpm: Fraction | None = None  # Set while reading beats.
    bar_sep = '/'
    break_after = None
    pending = ''  # The unclosed beat.

    def press(token: str, at: Fraction) -> None:
        tick = round(at * tpb)
        notes.extend(Note(tick, LYRE.pitches[k], tick) for k in token.strip('()'))

    def set_tempo(at: Fraction) -> None:
        tempo = round(4 * note_delay * 1_000_000) if bpm is None else round(60_000_000 / bpm)
        tick = round(at * tpb)
        if tempos and tempos[-1][0] == tick:
            tempos.pop()
        if not tempos or tempos[-1][1] != tempo:
            tempos.append((tick, tempo))

    def read_timed(text: str, line: int) -> None:
        nonlocal now
        beat_seconds = 4 * note_delay
        depth = 0
        for bar in text.split(bar_sep):
            for token in LOOSE_TOKEN.findall(bar):
                match token:
                    case '{' | '【' | '[':
                        depth += 1
                    case '}' | '】' | ']':
                        depth = max(depth - 1, 0)
                    case ' ':
                        now += space_delay / beat_seconds
                    case _:
                        press(token, now)
                        now += (note_delay / 2 if depth else note_delay) / beat_seconds
            if break_after and break_after.fullmatch(bar):
                now += space_delay / beat_seconds
        if depth:
            raise ValueError(f'line {line}: unclosed bracket')

    def close_beat(beat: str, line: int) -> None:
        nonlocal now, bpm
        slots = SLOT.findall(beat)
        beats.append((line, beat, len(slots), any(s != ' ' for s in slots[1:])))
        i = 0
        for token in BEAT_TOKEN.finditer(beat):
            at = now + Fraction(i, len(slots) or 1)
            if token[1]:
                bpm = positive(token[1], line)
                set_tempo(at)
            else:
                if token[0] != ' ':
                    press(token[0], at)
                i += 1
        now += 1

    def close_pending(line: int) -> None:
        nonlocal pending, bpm
        if SLOT.search(pending):
            close_beat(pending, line)
        elif markers := TEMPO_MARKER.findall(pending):
            bpm = positive(markers[-1], line)
            set_tempo(now)
        pending = ''

    set_tempo(now)
    number = 0
    for number, raw in enumerate(text.splitlines(), 1):
        code = raw.partition('#')[0].translate(ASCII_PARENTHESES)
        line = code.strip()
        if not line:
            continue
        if line.startswith('@'):
            close_pending(number)
            match line.split(maxsplit=1):
                case ['@clear']:
                    notes.clear()
                    tempos.clear()
                    beats.clear()
                    now = Fraction(0)
                    set_tempo(now)
                case ['@bar_sep', arg]:
                    bar_sep = ast.literal_eval(arg)
                case ['@break_after', arg]:
                    if bpm is not None:
                        raise ValueError(f'line {number}: @break_after after a tempo marker')
                    break_after = re.compile(f'[{KEYS} ]{{{int(arg)}}}')
                case ['@note_delay', arg]:
                    note_delay, bpm = positive(arg, number), None
                    set_tempo(now)
                case ['@space_delay', arg]:
                    space_delay, bpm = Fraction(arg), None
                    set_tempo(now)
                case _:
                    raise ValueError(f'unknown directive: {line}')
            continue
        if bpm is None:
            marker = TEMPO_MARKER.search(line)
            split = marker.start() if marker else len(line)
            read_timed(line[:split], number)
            if not marker:
                continue
            line = line[split:]
            bpm = positive(marker[1], number)  # Reads the next lines as beats.
        else:
            line = code.rstrip()  # Spaces starting a line are slots of its first beat.
        *closed, pending = (pending + line).split(bar_sep)
        for beat in closed:
            close_beat(beat, number)
    close_pending(number)

    # A beat off the common slot count most likely lost spaces in the copy, which could have
    # stood anywhere in it.
    counts = Counter(slots for _, _, slots, _ in beats)
    if counts:
        grid = counts.most_common(1)[0][0]
        if off := [f'line {n}: {t!r}' for n, t, slots, late in beats if slots != grid and late]:
            raise ValueError(f'beats off the grid of {grid} slots: {'; '.join(off)}')
    return Song(
        parts=(Part(0, '', 0, None, tuple(notes)),),
        ticks_per_beat=tpb,
        tempos=tuple(tempos),
        time_signature=(4, 4),
    )


def is_white(pitch: int) -> bool:
    return pitch % 12 in WHITE


def fold(pitch: int, lowest: int) -> int:
    while pitch < lowest:
        pitch += 12
    while pitch > HIGHEST:
        pitch -= 12
    return pitch


def skyline(notes: tuple[Note, ...], tolerance: int) -> tuple[Note, ...]:
    '''The notes that no sounding note lies above at their onsets.

    A note sounds at its onset even when it ends there, as a tap from a community chart does. One
    that ends within `tolerance` ticks after a later onset has ended by it, since legato notes in a
    recorded performance overlap.
    '''
    sounding: list[Note] = []
    tops: list[Note] = []
    for n in sorted(notes, key=lambda n: (n.tick, -n.pitch)):
        sounding = [m for m in sounding if m.tick == n.tick or m.end > n.tick + tolerance]
        if all(m.pitch <= n.pitch for m in sounding):
            tops.append(n)
        sounding.append(n)
    return tuple(tops)


# Notes on black keys, melody notes outside the range, notes outside the range, semitones shifted.
type Cost = tuple[int, int, int, int]


@dataclass(frozen=True)
class Shifts:
    cost: Cost
    transposes: tuple[tuple[int, int], ...]  # (first beat, semitones)


def add(a: Cost, b: Cost) -> Cost:
    return a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3]


def choose_transposes(
    notes: tuple[Note, ...],
    melody: tuple[Note, ...],
    lowest: int,
    beat: int,
    *,
    octaves: bool = False,
) -> Shifts:
    '''Split the song into passages in one key and shift each.

    Each beat costs its notes on black keys, then its `melody` notes outside the range, then its
    notes outside the range, then the shift. A change of shift costs KEY_CHANGE_COST black keys.
    A black key costs more than any octave fold because resolving it changes the pitch class.
    Folding the melody before the others keeps the melody's intervals when the song spans more
    octaves than the range. With `octaves`, a change by whole octaves costs OCTAVE_CHANGE_COST
    melody notes outside the range per octave instead, so a passage that crosses an edge of the
    range moves whole rather than folding note by note.
    '''
    shifts = range(-24, 25)
    count = max((n.tick for n in notes), default=-1) // beat + 1
    pitches: list[list[int]] = [[] for _ in range(count)]
    tops: list[list[int]] = [[] for _ in range(count)]
    for n in notes:
        pitches[n.tick // beat].append(n.pitch)
    for n in melody:
        tops[n.tick // beat].append(n.pitch)

    def outside(k: int, moved: list[int]) -> int:
        return sum(not lowest <= p + k <= HIGHEST for p in moved)

    def cost(b: int, k: int) -> Cost:
        black = sum(not is_white(p + k) for p in pitches[b])
        return black, outside(k, tops[b]), outside(k, pitches[b]), abs(k)

    octaves_of = {
        k: tuple(j for j in shifts if octaves and j != k and (j - k) % 12 == 0) for k in shifts
    }
    best: dict[int, Cost] = dict.fromkeys(shifts, (0, 0, 0, 0))
    sources: list[dict[int, int]] = []  # Per beat, the shift of the previous beat for each shift.
    for b in range(count):
        cheapest = min(shifts, key=lambda k: best[k])
        change = add(best[cheapest], (KEY_CHANGE_COST, 0, 0, 0))
        source: dict[int, int] = {}
        previous: dict[int, Cost] = {}
        for k in shifts:
            # The first of equal costs wins, so a shift stays on ties.
            moves: list[tuple[Cost, int]] = [(best[k], k), (change, cheapest)]
            moves += (
                (add(best[j], (0, OCTAVE_CHANGE_COST * abs(j - k) // 12, 0, 0)), j)
                for j in octaves_of[k]
            )
            previous[k], source[k] = min(moves, key=lambda m: m[0])
        best = {k: add(previous[k], cost(b, k)) for k in shifts}
        sources.append(source)
    k = min(shifts, key=lambda k: (best[k], abs(k)))
    total = best[k]
    path = [k]
    for source in reversed(sources[1:]):
        k = source[k]
        path.append(k)
    path.reverse()
    return Shifts(total, tuple((b, k) for b, k in enumerate(path) if not b or k != path[b - 1]))


def ensembles(parts: tuple[Part, ...], window: int) -> tuple[tuple[Part, ...], ...]:
    '''Group the parts that play together, directly or through other parts.

    Parts play together when enough of the windows, each `window` ticks long, hold onsets of both.
    Sounding notes do not count, since the last note of a soloist may sound on under the next.
    '''
    struck = {p.index: {n.tick // window for n in p.notes} for p in parts}

    def together(a: Part, b: Part) -> bool:
        mine, other = struck[a.index], struck[b.index]
        return len(mine & other) >= TOGETHER_SHARE * min(len(mine), len(other))

    groups: list[tuple[Part, ...]] = []
    for p in parts:
        joined = (p,)
        apart: list[tuple[Part, ...]] = []
        for group in groups:
            if any(together(p, q) for q in group):
                joined += group
            else:
                apart.append(group)
        groups = [*apart, joined]
    return tuple(groups)


def shift_parts(song: Song, part_shifts: Mapping[int, int]) -> Song:
    '''Keep the parts in `part_shifts`, each shifted by its semitones.'''
    return replace(
        song,
        parts=tuple(
            replace(p, notes=tuple(replace(n, pitch=n.pitch + k) for n in p.notes))
            for p in song.parts
            if (k := part_shifts.get(p.index)) is not None
        ),
    )


def melody_line(song: Song, melody: frozenset[int], tolerance: int) -> tuple[Note, ...]:
    '''The skyline of the `melody` parts, or of the whole song when `melody` is empty.'''
    chosen = tuple(n for p in song.parts if p.index in melody for n in p.notes)
    return skyline(chosen if melody else song.notes, tolerance)


def choose_part_shifts(
    song: Song, melody: frozenset[int], lowest: int, beat: int, tolerance: int, *, octaves: bool
) -> dict[int, int]:
    '''Shift each ensemble by the octaves that `choose_transposes` can fit best, by part index.

    Soloists taking turns may play an octave apart, so that one shift for both leaves one of them
    outside the range. The largest ensemble stays, or the largest one with a `melody` part, and
    the others are placed in turn. An ensemble moves only when that saves a compromise other than a
    larger shift. Saving one note is enough, since a part that moves whole keeps its intervals.
    '''

    def cost(part_shifts: dict[int, int]) -> tuple[int, int, int]:
        moved = shift_parts(song, part_shifts)
        line = melody_line(moved, melody, tolerance)
        return choose_transposes(moved.notes, line, lowest, beat, octaves=octaves).cost[:3]

    # The first signature may be a pickup of one beat, in which two hands strike in turn.
    window = max(song.time_signature[0] * beat, 4 * song.ticks_per_beat)
    first, *others = sorted(
        ensembles(song.parts, window),
        key=lambda parts: (
            melody.isdisjoint(p.index for p in parts),
            -sum(len(p.notes) for p in parts),
        ),
    )
    chosen = {p.index: 0 for p in first}
    for parts in others:
        # The first of equal costs wins, so an ensemble stays on ties.
        candidates = (chosen | {p.index: k for p in parts} for k in (0, -12, 12, -24, 24))
        chosen = min(candidates, key=cost)
    return chosen


def shift_at(transposes: tuple[tuple[int, int], ...], beat: int) -> int:
    return transposes[bisect.bisect_right(transposes, beat, key=lambda t: t[0]) - 1][1]


def drop_folds(
    sources: tuple[Note, ...],
    melody: tuple[Note, ...],
    transposes: tuple[tuple[int, int], ...],
    lowest: int,
    beat: int,
    tolerance: int,
) -> tuple[Note, ...]:
    '''Shift `sources` by `transposes`, and drop the notes that folding would raise above the
    melody or onto a sounding key.

    At an onset, a note at least ACCOMPANIMENT_DISTANCE below the top note is dropped when folding
    raises it above that note. A closer one may carry the melody, as one under a chord tone does,
    and so may the top note, as one over a bass note does. The melody usually moves by the smaller
    step, so the closer notes are dropped where the top note lies nearer the previous melody note.
    A `melody` note held for a beat, or up to `tolerance` ticks less, carries the melody over the
    notes struck under it while it sounds on for more than `tolerance` ticks, so the notes raised
    above it are dropped as well, including those struck under it in the source and raised above it
    by a larger shift. A note folded onto a note that lies in the range and sounds on for more than
    `tolerance` ticks would only strike that key again and blur the rhythm of the held note.
    '''

    def shift(tick: int) -> int:
        return shift_at(transposes, tick // beat)

    notes = tuple(replace(n, pitch=n.pitch + shift(n.tick)) for n in sources)
    tops: dict[int, int] = {}
    for n in melody:
        pitch = n.pitch + shift(n.tick)
        tops[n.tick] = max(tops.get(n.tick, pitch), pitch)
    folded = tuple(fold(n.pitch, lowest) for n in notes)
    struck: dict[int, list[int]] = {}
    for i, n in enumerate(notes):
        struck.setdefault(n.tick, []).append(i)
    dropped: set[int] = set()
    previous: int | None = None
    for tick in sorted(tops):
        top = fold(tops[tick], lowest)
        crossing = [i for i in struck[tick] if folded[i] > max(top, notes[i].pitch)]
        far = {i for i in crossing if tops[tick] - notes[i].pitch >= ACCOMPANIMENT_DISTANCE}
        dropped |= far
        crossing = [i for i in crossing if i not in far]
        # With --melody, a note above the top note belongs to another part.
        highest = max(
            folded[i] for i in struck[tick] if i not in far and notes[i].pitch <= tops[tick]
        )
        if crossing and previous is not None and abs(top - previous) < abs(highest - previous):
            dropped.update(crossing)
            previous = top
        else:
            previous = highest
    held = tuple(m for m in melody if m.end - m.tick >= beat - tolerance)
    for i, n in enumerate(sources):
        above = [m for m in held if m.tick < n.tick < m.end - tolerance and m.pitch > n.pitch]
        if not above:
            continue
        m = max(above, key=lambda m: m.pitch + shift(m.tick))
        raised = folded[i] > notes[i].pitch or shift(n.tick) > shift(m.tick)
        if raised and folded[i] > fold(m.pitch + shift(m.tick), lowest):
            dropped.add(i)
    of_pitch: dict[int, list[Note]] = {}
    for n in notes:
        of_pitch.setdefault(n.pitch, []).append(n)
    for i, n in enumerate(notes):
        if folded[i] != n.pitch and any(
            m.tick < n.tick < m.end - tolerance for m in of_pitch.get(folded[i], ())
        ):
            dropped.add(i)
    return tuple(n for i, n in enumerate(notes) if i not in dropped)


def drop_doublings(
    notes: tuple[Note, ...], melody: tuple[Note, ...], lowest: int, beat: int
) -> tuple[Note, ...]:
    '''Keep only the lower octave of a line doubled in octaves where its upper octave leaves the
    range.

    Folding only the notes above the range breaks the doubled line, since the notes between its
    two octaves then top some onsets and not others. An onset doubles the line when its top note
    lies in the top octave of the range or above it, the note an octave below is struck with it,
    and the onset is in `melody` or its top note leaves the range. Doubled onsets less than a beat
    apart form a phrase, and a phrase whose top notes leave the range anywhere drops the notes
    that would fold above its lower octave. A lower top note rules out the octaves of an
    accompaniment under a resting melody.
    '''
    melodic = {n.tick for n in melody}
    struck: dict[int, list[int]] = {}
    for i, n in enumerate(notes):
        struck.setdefault(n.tick, []).append(i)
    phrases: list[list[tuple[int, int]]] = []  # Per phrase, the tick and top note of each onset.
    for tick in sorted(struck):
        pitches = {notes[i].pitch for i in struck[tick]}
        top = max(pitches)
        if (
            HIGHEST - 12 < top <= HIGHEST + 12
            and top - 12 in pitches
            and (tick in melodic or top > HIGHEST)
        ):
            if phrases and tick - phrases[-1][-1][0] < beat:
                phrases[-1].append((tick, top))
            else:
                phrases.append([(tick, top)])
    dropped = {
        i
        for phrase in phrases
        if any(top > HIGHEST for _, top in phrase)
        for tick, top in phrase
        for i in struck[tick]
        if fold(notes[i].pitch, lowest) > top - 12
    }
    return tuple(n for i, n in enumerate(notes) if i not in dropped)


def roughness(a: int, b: int) -> float:
    ic = abs(a - b) % 12
    return ROUGHNESS[min(ic, 12 - ic)]


def clash(pitch: int, tick: int, context: list[Note], window: int) -> float:
    return sum((1 - abs(n.tick - tick) / window) * roughness(pitch, n.pitch) for n in context)


def resolve(notes: tuple[Note, ...], window: int) -> tuple[Note, ...]:
    '''Move each black-key note to the white neighbour that clashes least with nearby notes.

    Nearby notes are the white ones (original or already resolved) with onsets within
    `window` ticks, weighted linearly down to zero at the window edge.
    '''
    resolved: list[Note] = []
    for i, note in enumerate(notes):
        if is_white(note.pitch):
            resolved.append(note)
            continue
        context = [n for n in resolved if note.tick - n.tick < window] + [
            n for n in notes[i + 1 :] if n.tick - note.tick < window and is_white(n.pitch)
        ]
        pitch = min(
            (note.pitch - 1, note.pitch + 1), key=lambda p: clash(p, note.tick, context, window)
        )
        resolved.append(replace(note, pitch=pitch))
    return tuple(resolved)


def strum(
    song: Song,
    ticks: Iterable[int],
    transposes: tuple[tuple[int, int], ...],
    beat: int,
    chords: Mapping[str, tuple[int, ...]],
) -> tuple[Strike, ...]:
    '''Strike a chord key at those of the `ticks` where the source strikes exactly the notes of its
    chord, in any octaves, if the bar before or after has a chord within a sixteenth note of the
    same place.

    Chords less than a beat apart, or a dotted quarter in a compound time, blur into one another,
    so the ones on a beat and then the earlier ones stay.
    '''
    tpb = song.ticks_per_beat
    numerator, denominator = song.time_signature
    bar = numerator * beat
    pulse = 3 * beat if denominator == 8 and numerator % 3 == 0 else tpb
    drift = (tpb - 1) // 8  # Less than a 32nd note, by which a performance strays from the score.
    key_of = {frozenset(p % 12 for p in pitches): k for k, pitches in chords.items()}
    played = frozenset(ticks)

    def key_for(struck: Iterable[Note]) -> str | None:
        return key_of.get(
            frozenset((n.pitch + shift_at(transposes, n.tick // beat)) % 12 for n in struck)
        )

    groups: list[list[Note]] = []  # The notes struck at once or rolled, each soon after another.
    for n in song.notes:
        if groups and n.tick - groups[-1][-1].tick <= drift:
            groups[-1].append(n)
        else:
            groups.append([n])
    found: dict[int, str] = {}  # tick -> key, in ascending order
    for group in groups:
        first, last = group[0].tick, group[-1].tick
        heard = sorted(played.intersection(n.tick for n in group))
        # A grace note or a run may lead into a chord struck at one tick.
        exact = {t: key_for(n for n in group if n.tick == t) for t in heard}
        if any(exact.values()):
            found |= {t: key for t, key in exact.items() if key}
        # A chord may be rolled, while a longer group is a run of notes.
        elif heard and last - first <= 2 * drift and (key := key_for(group)):
            found[min(heard, key=lambda t: max(last - t, t - first, drift))] = key
    starts = list(found)

    def recurs(tick: int) -> bool:
        return any(
            bisect.bisect_left(starts, t - tpb // 4) < bisect.bisect_right(starts, t + tpb // 4)
            for t in (tick - bar, tick + bar)
        )

    def off_beat(tick: int) -> bool:
        offset = tick % bar
        nearest = round(Fraction(offset, pulse)) * pulse
        # The rest of an odd bar, shorter than a beat, leads to the next bar.
        on_beat = abs(offset - nearest) <= drift and nearest + pulse <= bar
        return not on_beat and bar - offset > drift

    kept: list[int] = []
    for tick in sorted(filter(recurs, starts), key=lambda t: (off_beat(t), t)):
        if all(abs(tick - k) >= pulse - drift for k in kept):
            kept.append(tick)
    return tuple(Strike(tick, found[tick], tick) for tick in sorted(kept))


def choose_division(offsets: tuple[int, ...], beat: int, tolerance: int) -> int:
    '''The coarsest beat subdivision that places every offset within `tolerance` of a slot.'''
    for n in GRID_DIVISIONS:
        if all(abs(o * n - round(Fraction(o * n, beat)) * beat) <= tolerance * n for o in offsets):
            return n
    return GRID_DIVISIONS[-1]


def thin(pitches: tuple[int, ...], max_keys: int) -> tuple[int, ...]:
    '''Keep the top voice, then the bass, then the inner voices that add the most harmony.

    Among inner voices, octave doublings go first, then perfect fifths above another chord
    tone, then the voices nearest the top.
    '''
    kept = list(pitches)

    def redundancy(p: int) -> tuple[bool, bool, int]:
        classes = [q % 12 for q in kept]
        return classes.count(p % 12) > 1, (p - 7) % 12 in classes, p

    while len(kept) > max_keys:
        kept.remove(max(kept[1:-1] or kept[:1], key=redundancy))
    return tuple(kept)


def arrange(
    song: Song,
    max_keys: int | None = None,
    instrument: Instrument = LYRE,
    *,
    hold: bool = False,
    uniform: bool = False,
    octaves: bool = False,
    melody: frozenset[int] = frozenset(),
) -> Chart:
    '''With `hold`, a key stays down until its note ends or the key is pressed again.
    With `uniform`, every beat shares one grid. With `octaves`, passages move by whole octaves
    into the range. The skyline of the parts with the indices in `melody`, or of the whole song, is
    the melody.'''
    tpb = song.ticks_per_beat
    numerator, denominator = song.time_signature
    beat = tpb * 4 // denominator
    tolerance = tpb // 32
    lowest = instrument.lowest
    part_shifts = choose_part_shifts(song, melody, lowest, beat, tolerance, octaves=octaves)
    song = shift_parts(song, part_shifts)
    line = melody_line(song, melody, tolerance)
    transposes = choose_transposes(song.notes, line, lowest, beat, octaves=octaves).transposes
    notes = drop_folds(song.notes, line, transposes, lowest, beat, tolerance)
    notes = drop_doublings(notes, line, lowest, beat)
    notes = tuple(replace(n, pitch=fold(n.pitch, lowest)) for n in notes)
    key_of = instrument.key_of
    strikes = tuple(Strike(n.tick, key_of[n.pitch], n.end) for n in resolve(notes, beat))
    strikes += strum(song, (s.tick for s in strikes), transposes, beat, instrument.chords)
    offsets: dict[int, list[int]] = {}  # beat -> offsets in ticks of the onsets and releases
    for tick in (
        (s.tick for s in strikes) if not hold else (t for s in strikes for t in (s.tick, s.end))
    ):
        offsets.setdefault(tick // beat, []).append(tick % beat)
    divisions = {b: choose_division(tuple(o), beat, tolerance) for b, o in offsets.items()}
    if uniform:
        every = tuple(o for beat_offsets in offsets.values() for o in beat_offsets)
        divisions = dict.fromkeys(offsets, choose_division(every, beat, tolerance))

    def snap(tick: int) -> Fraction:
        b, offset = divmod(tick, beat)
        n = divisions.get(b, 1)
        return b + Fraction(round(Fraction(offset * n, beat)), n)

    # The skyline of a whole song below the range is mostly the accompaniment of a resting melody.
    bottom = lowest if melody else 0
    folded_melody = {
        snap(n.tick)
        for n in line
        if not bottom <= n.pitch + shift_at(transposes, n.tick // beat) <= HIGHEST
    }
    slots: dict[Fraction, dict[str, int]] = {}  # time -> key -> latest end tick
    for s in strikes:
        ends = slots.setdefault(snap(s.tick), {})
        ends[s.key] = max(ends.get(s.key, s.end), s.end)
    events: list[tuple[Fraction, tuple[Press, ...]]] = []
    next_press: dict[str, Fraction] = {}
    for at in sorted(slots, reverse=True):
        ends = slots[at]
        keys = sorted(ends, key=KEYS.index)
        if max_keys:
            keys = [key_of[p] for p in thin(tuple(instrument.pitches[k] for k in keys), max_keys)]
        presses: list[Press] = []
        for k in keys:
            release = snap(ends[k])
            release = min(release, next_press.get(k, release))
            presses.append((k, max(release - at, Fraction(0)) if hold else Fraction(0)))
            next_press[k] = at
        events.append((at, tuple(presses)))
    return Chart(
        events=tuple(reversed(events)),
        tempos=tuple((snap(tick), tempo) for tick, tempo in song.tempos),
        beat_ticks=beat,
        beats_per_bar=numerator,
        transposes=tuple((Fraction(b), k) for b, k in transposes),
        part_shifts=tuple(sorted((i, k) for i, k in part_shifts.items() if k)),
        folded_melody=tuple(sorted(folded_melody)),
        song=song,
        instrument=instrument,
    )


def bar_ranges(chart: Chart, times: tuple[Fraction, ...]) -> str:
    '''The bars that hold the times, such as `51, 88-89`.'''
    ranges: list[tuple[int, int]] = []
    for bar in sorted({t // chart.beats_per_bar + 1 for t in times}):
        if ranges and bar == ranges[-1][1] + 1:
            ranges[-1] = ranges[-1][0], bar
        else:
            ranges.append((bar, bar))
    return ', '.join(f'{a}-{b}' if a < b else f'{a}' for a, b in ranges)


def bpm(tempo: int) -> str:
    return f'{round(mido.tempo2bpm(tempo), 2):g}'


def render(chart: Chart, title: str, *, human: bool = False) -> str:
    '''Write each beat as the slots of its grid, the finest one its presses, releases and
    tempo changes need.

    For a human, every beat has the slots of the finest grid in the song, and tempo changes
    are left out.
    '''
    presses: dict[Fraction, str] = {}
    releases: dict[Fraction, list[str]] = {}
    for at, keys in chart.events:
        presses[at] = ''.join(k for k, _ in keys)
        for k, length in keys:
            if length:
                releases.setdefault(at + length, []).append(k)
    tempos = sorted(dict(chart.tempos).items())  # The last tempo at one time wins.
    start = bpm(tempos[0][1])
    markers: dict[Fraction, str] = {}
    current = start
    for at, tempo in tempos if not human else ():
        if (value := bpm(tempo)) != current:
            markers[at] = f'<{value}>'
            current = value
    beats: dict[int, list[Fraction]] = {}
    for at in (*presses, *releases, *markers):
        beats.setdefault(math.floor(at), []).append(at - math.floor(at))

    def cell(at: Fraction) -> str:
        keys = ''.join(sorted(releases.get(at, ()), key=KEYS.index)).lower()
        keys += presses.get(at, '')
        return markers.get(at, '') + (f'({keys})' if len(keys) > 1 else keys or ' ')

    song_slots = math.lcm(*(offset.denominator for o in beats.values() for offset in o))

    def beat_text(b: int) -> str:
        n = song_slots if human else math.lcm(*(offset.denominator for offset in beats.get(b, ())))
        return ''.join(cell(b + Fraction(k, n)) for k in range(n))

    bar_count = max(beats, default=-1) // chart.beats_per_bar + 1
    lines: list[str] = []
    for bar in range(bar_count):
        if bar and bar % BARS_PER_PARAGRAPH == 0:
            lines.append('')
        first = bar * chart.beats_per_bar
        lines.append(''.join(f'{beat_text(b)}/' for b in range(first, first + chart.beats_per_bar)))

    body = '\n'.join(lines)
    numerator, denominator = chart.song.time_signature
    slot = f'one slot = {Fraction(1, song_slots * denominator)} note, ' if human else ''
    changes = ''.join(
        f', {k:+d} from bar {b // numerator + 1} beat {b % numerator + 1}'
        for b, k in ((int(at), k) for at, k in chart.transposes[1:])
    )
    changes += ''.join(f', part {i} by another {k:+d}' for i, k in chart.part_shifts)
    return (
        f'# {title}\n\n'
        f'{start} BPM, {numerator}/{denominator}, {chart.beat_ticks} ticks per beat, {slot}'
        f'transposed {chart.transposes[0][1]:+d} semitones{changes}.\n\n'
        f'```\n{body}\n```\n'
    )


def voice(
    starts: Mapping[int, list[tuple[int, int]]],
    ring: int,
    channel: int,
    program: int,
    velocity: int,
) -> list[TimedMessage]:
    '''Sound each pitch at its starts, each (tick, held ticks), or for `ring` ticks after a tap.'''
    events: list[TimedMessage] = [
        (0, 0, mido.Message('program_change', channel=channel, program=program))
    ]
    for pitch, presses in starts.items():
        for (start, held), following in zip(presses, [*presses[1:], None], strict=True):
            end = start + (held or ring)
            end = end if following is None else min(end, following[0])
            on = mido.Message('note_on', channel=channel, note=pitch, velocity=velocity)
            events.append((start, 2, on))
            events.append((end, 1, mido.Message('note_off', channel=channel, note=pitch)))
    return events


def write_midi(chart: Chart, path: Path) -> None:
    '''Render the chart on the original tempo map, with the chord keys on a track of their own.

    A held key sounds until its release, a tapped one rings for a quarter note, and a chord key
    for STRUM_RING.
    '''
    song, instrument = chart.song, chart.instrument
    tpb = song.ticks_per_beat
    singles: dict[int, list[tuple[int, int]]] = {}  # pitch -> (tick, held ticks)
    strums: dict[int, list[tuple[int, int]]] = {}
    for at, keys in chart.events:
        start = round(at * chart.beat_ticks)
        for k, length in keys:
            if k in instrument.pitches:
                held = round(length * chart.beat_ticks)
                singles.setdefault(instrument.pitches[k], []).append((start, held))
                continue
            _, tempo = song.tempos[bisect.bisect_right(song.tempos, start, key=lambda t: t[0]) - 1]
            for i, p in enumerate(instrument.chords[k]):
                delay = i * STRING_DELAY * tpb // tempo
                strums.setdefault(p, []).append((start + delay, STRUM_RING * tpb // tempo))

    numerator, denominator = song.time_signature
    signature = mido.MetaMessage('time_signature', numerator=numerator, denominator=denominator)
    voices: list[list[TimedMessage]] = [
        [
            *((tick, 0, mido.MetaMessage('set_tempo', tempo=tempo)) for tick, tempo in song.tempos),
            (0, 0, signature),
            *voice(singles, tpb, 0, instrument.program, VELOCITY),
        ]
    ]
    if strums:
        voices.append(voice(strums, tpb, 1, STRUM_PROGRAM, STRUM_VELOCITY))
    midi = mido.MidiFile(ticks_per_beat=tpb)
    for events in voices:
        track = mido.MidiTrack()
        now = 0
        for tick, _, msg in sorted(events, key=lambda e: (e[0], e[1])):
            track.append(msg.copy(time=tick - now))
            now = tick
        midi.tracks.append(track)
    midi.save(path)


PITCH_NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')


def pitch_name(pitch: int) -> str:
    return f'{PITCH_NAMES[pitch % 12]}{pitch // 12 - 1}'


def describe(part: Part) -> str:
    pitches = [n.pitch for n in part.notes]
    program = '' if part.program is None else f', program {part.program}'
    return (
        f'{part.index}: {part.name or '(unnamed)'}, channel {part.channel}{program}, '
        f'{len(pitches)} notes, {pitch_name(min(pitches))} to {pitch_name(max(pitches))}'
    )


def default_chart_path(
    source: Path,
    max_keys: int | None,
    instrument: str,
    octaves: bool,
    hold: bool,
    parts: tuple[int, ...] | None,
    melody: tuple[int, ...] | None,
    human: bool,
) -> Path:
    tags = instrument + ('.octaves' if octaves else '')
    tags += f'.max{max_keys}' if max_keys else ''
    tags += ('.hold' if hold else '') + (f'.parts{'+'.join(map(str, parts))}' if parts else '')
    tags += f'.melody{'+'.join(map(str, melody))}' if melody else ''
    return source.with_suffix(tags + ('.human' if human else '') + '.md')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='a MIDI file or a community chart')
    parser.add_argument(
        '-o', '--output', type=Path, help='chart path, default: named after the input and options'
    )
    parser.add_argument(
        '--human', action='store_true', help='write a chart to read and play by hand'
    )
    parser.add_argument(
        '--midi', action='store_true', help='also write a MIDI preview beside the chart'
    )
    parser.add_argument(
        '--max-keys', type=int, choices=range(1, 22), metavar='N', help='keys pressed at once'
    )
    instruments = parser.add_mutually_exclusive_group()
    instruments.add_argument('--horn', action='store_true', help='play on the horn, C4 to B5')
    instruments.add_argument(
        '--ukulele',
        choices=UKULELES,
        help='play on the ukulele, C4 to B5, with the accompaniment on its chord keys or as notes',
    )
    parser.add_argument(
        '--octaves',
        action='store_true',
        help='move passages by whole octaves into the range',
    )
    parser.add_argument(
        '--hold', action='store_true', help='hold keys for the note durations, for sustaining'
    )
    parser.add_argument(
        '--parts',
        type=int,
        nargs='+',
        metavar='N',
        help='arrange only these parts, see --list-parts',
    )
    parser.add_argument(
        '--melody',
        type=int,
        nargs='+',
        metavar='N',
        help='take the melody from these parts, see --list-parts',
    )
    parser.add_argument(
        '--list-parts', action='store_true', help='list the parts of the input and exit'
    )
    args = parser.parse_args()
    source: Path = args.source
    song = (
        read_midi(source)
        if source.suffix.lower() in MIDI_SUFFIXES
        else read_loose(source.read_text(encoding='utf-8-sig'))
    )
    if not song.notes:
        parser.error('the input has no notes')
    if args.list_parts:
        print('\n'.join(describe(p) for p in song.parts))
        return
    parts: tuple[int, ...] | None = args.parts and tuple(sorted(set(args.parts)))
    melody: tuple[int, ...] | None = args.melody and tuple(sorted(set(args.melody)))
    for chosen in (parts, melody):
        if chosen and (chosen[-1] >= len(song.parts) or chosen[0] < 0):
            parser.error(f'the input has parts 0 to {len(song.parts) - 1}')
    if parts and melody and not set(melody) <= set(parts):
        parser.error('--melody takes parts among --parts')
    if parts:
        song = replace(song, parts=tuple(song.parts[i] for i in parts))
    human: bool = args.human
    if human and args.hold:
        parser.error('--hold does not apply to --human')
    ukulele: str | None = args.ukulele
    if ukulele and args.hold:
        parser.error('--hold does not apply to --ukulele, whose notes last equally long')
    if ukulele == 'chords' and args.max_keys:
        parser.error('--max-keys does not apply to --ukulele chords')
    if ukulele:
        instrument, tag = UKULELES[ukulele], f'.ukulele.{ukulele}'
    elif args.horn:
        instrument, tag = HORN, '.horn'
    else:
        instrument, tag = LYRE, ''
    chart = arrange(
        song,
        args.max_keys,
        instrument,
        hold=args.hold,
        uniform=human,
        octaves=args.octaves,
        melody=frozenset(melody or ()),
    )
    chart_path: Path = args.output or default_chart_path(
        source, args.max_keys, tag, args.octaves, args.hold, parts, melody, human
    )
    preview_path = chart_path.with_suffix('.lyre.mid') if args.midi else None
    if source.resolve() in (path.resolve() for path in (chart_path, preview_path) if path):
        parser.error('the output would overwrite the input, pass another -o')
    chart_path.write_text(render(chart, source.stem, human=human), encoding='utf-8')
    print(chart_path)
    if preview_path:
        write_midi(chart, preview_path)
        print(preview_path)
    if chart.folded_melody:
        bars = bar_ranges(chart, chart.folded_melody)
        print(f'the melody leaves the range in bars {bars}', file=sys.stderr)


if __name__ == '__main__':
    main()
