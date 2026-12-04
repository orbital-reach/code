#!/usr/bin/env python3
"""
Which 7-segment display on the physical control panel is which, and whether
each one's digits and segments are wired right: show test patterns, and
type what is seen.

The panel's three 4-digit displays (docs/control-panel.md s10, s12; page 5
of the teammate's diagram, docs/control-panel/capstone-control-board-
2026-11-21.pdf) each hang off a MAX7219, and the three are chained: the
Pi's GPIO 10 is the first chip's DIN, GPIO 11 every chip's CLK, GPIO 8
every chip's LOAD, all three through a 74HCT125 at 5 V. "MAX 1" here is the
first in the chain, the chip whose DIN is the Pi's, as the diagram numbers
them. Which display each chip drives is however the wires went, so this
asks, and the answers become the station's map. Run it again after any
rewiring.

It runs ON THE PANEL'S PI and writes no file there. It asks questions, so
it needs a terminal: start it from the station host or the demo laptop with

    scripts/panel_display_check.sh

which sends this file over `ssh -t` and keeps a log on that side. Each
pattern stays up until somebody answers, so nothing depends on timing.
Ctrl+C or `q` stops it, dark.

It drives GPIO 8, 10 and 11 only, so panel_sender.py can stay running
beside it unless it was started with --displays, which drives the same
three: then `sudo systemctl stop panel-sender` first, and `start` after.
Each pattern goes down the chain as the sender's does (the same edges, in
the same order: test_panel_displays.py holds the two together). Nothing
comes back from the displays: the last chip's DOUT goes nowhere, so the
only check is a look.

Every chip starts in shutdown, blank (datasheet), and may wake with any
settings at all (s12: one display showed gibberish before anything had sent
it a bit), so each step sends every setting again before its digits.
`--hold-us N` waits N microseconds at each edge, for when digits come out
wrong; `--intensity` is 0-15, the chips' own 16 steps.
"""
import argparse
import signal
from time import sleep

import RPi.GPIO as GPIO

DIN, CLK, LOAD = 10, 11, 8
CHIPS = 3
DIGITS = 4

# MAX7219 registers (datasheet, Table 2).
DIGIT_0, DECODE, INTENSITY, SCAN_LIMIT, SHUTDOWN, TEST = 0x01, 0x09, 0x0A, 0x0B, 0x0C, 0x0F

# No-decode mode: one bit a segment (datasheet, Table 6).
DP, A, B, C, D, E, F, G = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01
FONT = {
    ' ': 0, '-': G,
    '0': A | B | C | D | E | F, '1': B | C, '2': A | B | D | E | G,
    '3': A | B | C | D | G, '4': B | C | F | G, '5': A | C | D | F | G,
    '6': A | C | D | E | F | G, '7': A | B | C, '8': A | B | C | D | E | F | G,
    '9': A | B | C | D | F | G,
}


def encode(text):
    """Four segment bytes, leftmost digit first, for text such as '1.2.3.4.':
    a dot lights the decimal point of the character before it."""
    out = []
    for ch in text:
        if ch == '.' and out:
            out[-1] |= DP
        else:
            out.append(FONT[ch])
    if len(out) != DIGITS:
        raise ValueError(f'{text!r} is {len(out)} digits, not {DIGITS}')
    return out


def send(words, hold_s=0.0):
    """One 16-bit word to each chip, words[0] to MAX 1. The chain is one long
    shift register: the first bits in are pushed furthest, so MAX 3's word
    goes first and MAX 1's last, each most significant bit first; LOAD's
    rising edge latches all three at once."""
    GPIO.output(LOAD, 0)
    for word in reversed(words):
        for bit in range(15, -1, -1):
            GPIO.output(DIN, (word >> bit) & 1)
            if hold_s:
                sleep(hold_s)
            GPIO.output(CLK, 1)
            if hold_s:
                sleep(hold_s)
            GPIO.output(CLK, 0)
    GPIO.output(LOAD, 1)
    if hold_s:
        sleep(hold_s)


def setup(intensity, test, hold_s):
    """Every setting, on every chip: a chip that missed one, or woke with
    nonsense, is put right by the next step."""
    for register, value in ((TEST, 1 if test else 0), (DECODE, 0),
                            (SCAN_LIMIT, DIGITS - 1), (INTENSITY, intensity),
                            (SHUTDOWN, 1)):
        send([(register << 8) | value] * CHIPS, hold_s)


def show(texts, intensity, hold_s, test=False):
    """texts[k] on MAX k+1; None leaves that chip blank."""
    setup(intensity, test, hold_s)
    segments = [encode(t) if t is not None else [0] * DIGITS for t in texts]
    for digit in range(DIGITS):
        send([((DIGIT_0 + digit) << 8) | segments[k][digit] for k in range(CHIPS)], hold_s)


def dark(hold_s):
    """Blank and asleep: what a chip is at power-on."""
    send([(TEST << 8)] * CHIPS, hold_s)
    for digit in range(DIGITS):
        send([(DIGIT_0 + digit) << 8] * CHIPS, hold_s)
    send([(SHUTDOWN << 8)] * CHIPS, hold_s)


def stop(signum, frame):
    raise SystemExit(f'stopped by signal {signum}')


def ask(prompt):
    print(prompt, flush=True)
    return input('> ').strip()


class Stop(Exception):
    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--intensity', type=int, default=15, choices=range(16),
                        metavar='0-15', help="brightness, the chips' 16 steps (default 15)")
    parser.add_argument('--hold-us', type=float, default=0.0,
                        help='wait this long at each clock and load edge')
    args = parser.parse_args()
    hold_s = args.hold_us / 1e6
    answers = []

    def step(name, texts, prompt, test=False):
        """Show a pattern until answered: r sends it again, q stops."""
        while True:
            if texts is None:
                dark(hold_s)
            else:
                show(texts, args.intensity, hold_s, test)
            answer = ask(prompt + '\nr: send it again.  q: stop.')
            if answer.lower() == 'q':
                raise Stop
            if answer.lower() != 'r':
                break
        answers.append((name, answer))
        print(f'DISPLAY {name} = {answer or "(as asked)"}', flush=True)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    # LOAD high while idle: its rising edge is the latch.
    GPIO.setup(LOAD, GPIO.OUT, initial=GPIO.HIGH)
    GPIO.setup(DIN, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(CLK, GPIO.OUT, initial=GPIO.LOW)
    print(f'panel_display_check: {CHIPS} chips, intensity {args.intensity}, '
          f'hold {args.hold_us:g} us', flush=True)
    try:
        step('all-off', None,
             '\nAll three displays should be DARK now.\n'
             'Type what you see on any that is lit, or just press Enter.')
        step('all-on', [None] * CHIPS,
             '\nEvery segment of every display should be ON now: 8.8.8.8. on all three.\n'
             'Type any display, digit or segment that is dark, or just press Enter.',
             test=True)
        for k in range(CHIPS):
            number = str(k + 1)
            texts = [None] * CHIPS
            texts[k] = number * DIGITS
            step(f'MAX{number}', texts,
                 f'\n[{number}/{CHIPS}] One display should show {number * DIGITS} '
                 f'(MAX {number}), the others dark.\n'
                 'Which display is it? Name it by where it is on the panel.\n'
                 'Enter alone: none lit. Say so if more than one is lit.')
        step('1234', ['1.2.3.4.'] * CHIPS,
             '\nAll three should read 1.2.3.4. : a dot after each digit.\n'
             'Type what any of them shows instead, or just press Enter.')
        step('5678', ['5678'] * CHIPS,
             '\nAll three should read 5678, no dots.\n'
             'Type what any of them shows instead, or just press Enter.')
        dark(hold_s)
        print('\nSUMMARY')
        for name, answer in answers:
            print(f'  {name}: {answer or "(as asked)"}')
        print('DONE', flush=True)
    except (KeyboardInterrupt, EOFError, Stop):
        print('\nstopped', flush=True)
    finally:
        dark(hold_s)
        GPIO.cleanup((DIN, CLK, LOAD))


if __name__ == '__main__':
    main()
