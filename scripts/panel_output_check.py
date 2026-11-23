#!/usr/bin/env python3
"""
Which light on the physical control panel is on which output: light them
one at a time, and type what lit.

The panel's lights (docs/control-panel.md s10, s12) hang off 74HC595s
chained from the Pi's GPIO 17 (data), 27 (clock) and 22 (latch), with every
chip's enable (pin 13) on GPIO 18, low for on. Each 595 output switches a
ULN2803 channel, which connects a 12 V light's minus side to ground. Which
light is on which output is however the wires went, so this asks, and the
answers become the station's map: resources/gamepads/panel.yaml,
`wiring: outputs: lights:`. Run it again after any rewiring.

It runs ON THE PANEL'S PI and writes no file there. It asks questions, so it
needs a terminal: start it from the station host or the demo laptop with

    scripts/panel_output_check.sh

which sends this file over `ssh -t` and keeps a log on that side. Each
light stays on until somebody answers, so nothing depends on timing. Ctrl+C
or `q` stops it, dark.

It drives GPIO 17, 18, 22 and 27 only, never the inputs' 23-25, so
panel_input_check.py can run beside it. panel_sender.py with --outputs, and
the teammate's light_test.py and led_*.py, drive the same four pins: run
one of those at a time.

Each step rewrites the whole chain the way panel_sender.py does: no waits
between edges, and OR1's QA clocked in last (test_panel.py holds the two to
the same bits). A light that comes on here then comes on for the station
too. `--hold-us N` waits N microseconds at each edge, for when lights come
out wrong: on 2026-11-21 the inputs' load line read wrong until it was held.
"""
import argparse
import signal
from time import sleep

import RPi.GPIO as GPIO

DATA, CLOCK, LATCH, ENABLE = 17, 27, 22, 18
BLINK_HALF_S = 0.5     # one flash a second: never three a second or more (Blink.msg)


def output_names(count):
    """OR1.QA, OR1.QB ... in the order the station's LIGHTS line counts them."""
    return [f'OR{1 + i // 8}.Q{"ABCDEFGH"[i % 8]}' for i in range(count)]


def one_hot(count, index):
    return [1 if i == index else 0 for i in range(count)]


def shift_order(bits):
    """panel_sender.shift_order: the first bit in ends at the last chip's QH."""
    return list(reversed(bits))


def write_outputs(bits, hold_s=0.0):
    """panel_sender.write_outputs, with an optional wait at each edge."""
    for bit in shift_order(bits):
        GPIO.output(DATA, bit)
        if hold_s:
            sleep(hold_s)
        GPIO.output(CLOCK, 1)
        if hold_s:
            sleep(hold_s)
        GPIO.output(CLOCK, 0)
    GPIO.output(LATCH, 1)
    if hold_s:
        sleep(hold_s)
    GPIO.output(LATCH, 0)


def stop(signum, frame):
    raise SystemExit(f'stopped by signal {signum}')


def ask(prompt):
    print(prompt, flush=True)
    return input('> ').strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--outputs', type=int, default=24,
                        help='how many outputs: 8 per 74HC595 (default 24)')
    parser.add_argument('--hold-us', type=float, default=0.0,
                        help='wait this long at each clock and latch edge')
    args = parser.parse_args()
    hold_s = args.hold_us / 1e6
    names = output_names(args.outputs)
    answers = {}

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    # Enable high (dark) until a known pattern is latched, as panel_sender.
    GPIO.setup(ENABLE, GPIO.OUT, initial=GPIO.HIGH)
    GPIO.setup(DATA, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(CLOCK, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(LATCH, GPIO.OUT, initial=GPIO.LOW)
    try:
        write_outputs([0] * args.outputs, hold_s)
        GPIO.output(ENABLE, GPIO.LOW)
        print(f'panel_output_check: {args.outputs} outputs, hold {args.hold_us:g} us')
        answers['all off'] = ask(
            '\nEvery light should be OFF now.\n'
            'Type any light that is ON, or just press Enter if all are dark.')
        print(f'LIGHT all-off = {answers["all off"] or "(all dark)"}', flush=True)

        i = 0
        while i < len(names):
            name = names[i]
            bits = one_hot(args.outputs, i)
            write_outputs(bits, hold_s)
            answer = ask(
                f'\n[{i + 1}/{len(names)}] {name} is ON.\n'
                'Which light is lit? Name it by what it is (light A, the light by '
                'switch 3, Forward, Help...).\n'
                'Enter alone: nothing lit.  b: blink it.  q: stop.')
            if answer.lower() == 'q':
                break
            if answer.lower() == 'b':
                for _ in range(3):
                    write_outputs([0] * args.outputs, hold_s)
                    sleep(BLINK_HALF_S)
                    write_outputs(bits, hold_s)
                    sleep(BLINK_HALF_S)
                continue
            answers[name] = answer
            print(f'LIGHT {name} = {answer or "(nothing)"}', flush=True)
            i += 1

        write_outputs([0] * args.outputs, hold_s)
        if i == len(names):     # every output asked about, not stopped early
            answers['never lit'] = ask(
                '\nAll off again. Did any light on the panel never come on?\n'
                'Type which, or just press Enter.')
            print(f'LIGHT never-lit = {answers["never lit"] or "(none)"}', flush=True)

        print('\nSUMMARY')
        for name in names:
            if name in answers:
                print(f'  {name}: {answers[name] or "(nothing)"}')
        print('DONE', flush=True)
    except (KeyboardInterrupt, EOFError):
        print('\nstopped', flush=True)
    finally:
        # Dark on the way out, and the enable let go.
        write_outputs([0] * args.outputs, hold_s)
        GPIO.output(ENABLE, GPIO.HIGH)
        GPIO.cleanup((DATA, CLOCK, LATCH, ENABLE))


if __name__ == '__main__':
    main()
