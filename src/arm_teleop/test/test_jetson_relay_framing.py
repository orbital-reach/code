"""
The relay's reply parser, fed the bytes the arm actually sent.

scripts/jetson_relay.py replaces one method of Elephant's relay, read(),
because on this arm it lost about half the get_angles replies and every
acknowledgement of refresh mode 1 (docs/mycobot-teleop-investigation.md,
2026-10-01). These tests drive the replacement with three get_angles responses
captured off the Jetson's serial port by scripts/mycobot_raw_serial.py, byte
for byte, including the ~140 bytes of servo-bus traffic in front of each
reply.

A transcription of the vendor's parser runs on the same bytes, as the negative
control. It has to lose capture 3 and the refresh-mode acknowledgement exactly
as the relay did on the arm. If it does not, these captures do not reproduce
the failure, and nothing else here proves anything.
"""
import importlib.util
import pathlib
import struct
import time

import pytest

RELAY = pathlib.Path(__file__).resolve().parents[3] / 'scripts' / 'jetson_relay.py'

GET_ANGLES = [0xfe, 0xfe, 0x02, 0x20, 0xfa]
SET_FRESH_1 = [0xfe, 0xfe, 0x03, 0x16, 0x01, 0xfa]
SET_FRESH_0 = [0xfe, 0xfe, 0x03, 0x16, 0x00, 0xfa]

# The board acknowledges set_fresh_mode with this frame whichever mode was
# asked for - so for mode 1 the answer is byte for byte the command.
FRESH_ACK = bytes(SET_FRESH_1)

# The reply in all three captures: the angles in centidegrees,
# 6.32 -39.90 -79.10 121.72 -1.93 40.16.
REPLY = bytes.fromhex('fefe0e200278f06ae11a2f8cff3f0fb0fa')

# get_angles at that pose, 2026-10-01. Each starts with the board's own
# servo-bus traffic - a ping, a sync read of servos 1 to 6, and their six status
# packets - then the reply. Captures 1 and 2 end `... fd fe fe 0e 20`. In
# capture 3 one byte of servo 6's packet reads 4b instead of 4c, its checksum
# becomes 0xfe, and the stream ends `... fe fe fe 0e 20`.
CAPTURE_1 = bytes.fromhex(
    'ffff070201f5fffffe0a82380f010203'
    '04050619ffff011100b807000016047a'
    '2a000000c1070000a8ffff021100c609'
    '000000007b25000000c5090000afffff'
    '0311007c04000000007a220000007c04'
    '00004fffff041100970200008f805212'
    '1010d04c080828feffff051100160800'
    '000000190447230080fcffff06110037'
    '06000000004c2600000036060000fdfe'
    'fe0e200278f06ae11a2f8cff3f0fb0fa')
CAPTURE_2 = bytes.fromhex(
    'ffff070201f5fffffe0a82380f010203'
    '04050619ffff011100b807000016047a'
    '2a000000c1070100a7ffff021100c609'
    '000000007b25000000c5090000afffff'
    '0311007c04000000007a220000007c04'
    '00004fffff0411009702000000000000'
    '1f80a4feffff05110016080000000000'
    '190447230080fcffff06110037060000'
    '00004c2600000036060000fdfefe0e20'
    '0278f06ae11a2f8cff3f0fb0fa')
CAPTURE_3 = bytes.fromhex(
    'ffff070201f5fffffe0a82380f010203'
    '04050619ffff011100b807000016047a'
    '2a000000c1070000a8ffff021100c609'
    '000000007a25000000c5090000b0ffff'
    '0311007c04000000007a220000007c04'
    '00004fffff0411000000009702000004'
    'a465028afeffff051100160000000000'
    '000800001904472300fcffff06110037'
    '06000000004b2600000036060000fefe'
    'fe0e200278f06ae11a2f8cff3f0fb0fa')


@pytest.fixture(scope='module')
def relay():
    """Import the launcher as a module; importing it starts nothing."""
    spec = importlib.util.spec_from_file_location('jetson_relay', RELAY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def vendor_read(stream, command):
    """
    Elephant's Server_280.read(), as a function of the bytes it would see.

    Transcribed from ~/pymycobot/demo/Server_280.py on the arm, read
    2026-10-01, with one byte per step as their serial.read() delivers them.
    When the bytes run out before a frame completes it returns b'', which is
    what their loop returns once its 0.5 s wait expires.
    """
    datas, data_len, k, pre = b'', -1, 0, 0
    for byte in stream:
        data = bytes([byte])
        k += 1
        if data_len == 1 and data == b'\xfa':
            datas += data
            if list(datas) == command:
                datas, data_len, k, pre = b'', -1, 0, 0
                continue
            return datas
        elif len(datas) == 2:
            data_len = struct.unpack('b', data)[0]
            datas += data
        elif len(datas) > 2 and data_len > 0:
            datas += data
            data_len -= 1
        elif data == b'\xfe':
            if datas == b'':
                datas += data
                pre = k
            elif k - 1 == pre:
                datas += data
            else:
                datas = b'\xfe'
                pre = k
    return b''


# ------------------------------------------------- the captures are faithful

def test_the_captures_are_whole():
    """Each capture ends in the reply, so a parser has everything it needs."""
    for capture in (CAPTURE_1, CAPTURE_2, CAPTURE_3):
        assert capture.endswith(REPLY)
    assert CAPTURE_1[-18] == 0xfd and CAPTURE_2[-18] == 0xfd
    assert CAPTURE_3[-18] == 0xfe, 'the byte that breaks the vendor parser'


def test_the_vendor_parser_fails_on_these_bytes_as_it_did_on_the_arm():
    """
    The negative control: reproduce both field failures from captured bytes.

    Through the vendor relay, about half the get_angles requests and every
    refresh-mode-1 request came back empty. On the same bytes its parser
    succeeds on captures 1 and 2, loses capture 3 to the stray 0xfe, and
    discards the refresh-mode-1 acknowledgement as an echo.
    """
    assert vendor_read(CAPTURE_1, GET_ANGLES) == REPLY
    assert vendor_read(CAPTURE_2, GET_ANGLES) == REPLY
    assert vendor_read(CAPTURE_3, GET_ANGLES) == b'', \
        'capture 3 no longer reproduces the lost reply'
    assert vendor_read(FRESH_ACK, SET_FRESH_1) == b'', \
        'the acknowledgement equal to its command is no longer discarded'
    assert vendor_read(FRESH_ACK, SET_FRESH_0) == FRESH_ACK


# ------------------------------------------------------ the strict parser

def test_every_captured_reply_is_found(relay):
    """Including capture 3, which the vendor's parser loses."""
    for capture in (CAPTURE_1, CAPTURE_2, CAPTURE_3):
        assert relay.find_reply(capture, 0x20) == REPLY


def test_an_acknowledgement_equal_to_its_command_is_kept(relay):
    """This line does not echo, so a copy of the command IS the answer."""
    assert relay.find_reply(FRESH_ACK, 0x16) == FRESH_ACK


def test_servo_traffic_alone_is_not_a_reply(relay):
    """Everything before the reply, including the stray 0xfe, yields nothing."""
    assert relay.find_reply(CAPTURE_3[:-len(REPLY)], 0x20) is None


def test_a_reply_is_returned_exactly_when_its_last_byte_arrives(relay):
    """Byte by byte, as the serial port delivers it: never early, never late."""
    buf = bytearray()
    for n, byte in enumerate(CAPTURE_3, 1):
        buf.append(byte)
        found = relay.find_reply(buf, 0x20)
        if n < len(CAPTURE_3):
            assert found is None, 'returned before byte %d of %d' % (
                n, len(CAPTURE_3))
    assert found == REPLY


def test_a_reply_to_another_command_is_not_taken(relay):
    """A late or stray frame with the wrong opcode is not this command's."""
    assert relay.find_reply(REPLY, 0x16) is None
    assert relay.find_reply(FRESH_ACK + REPLY, 0x20) == REPLY


def test_a_frame_without_its_closing_byte_is_not_taken(relay):
    """The 0xfa must be exactly where the length says it is."""
    assert relay.find_reply(REPLY[:-1] + b'\x00', 0x20) is None


def test_an_implausible_length_does_not_hide_a_later_reply(relay):
    """A false header claiming 255 bytes must not hide the real reply."""
    assert relay.find_reply(b'\xfe\xfe\xff' + REPLY, 0x20) == REPLY


# ---------------------------------------------------------- the read loop

class FakeSerial:
    """Hands out a script of bytes in uneven chunks, then nothing."""

    def __init__(self, data=b'', chunk=7):
        """Queue data; record resets and writes in order."""
        self.data = bytearray(data)
        self.chunk = chunk
        self.calls = []

    @property
    def in_waiting(self):
        """Report a chunk's worth at most, like a port mid-transfer."""
        return min(self.chunk, len(self.data))

    def read(self, n=1):
        """Return up to n queued bytes, or b'' when there are none."""
        out = bytes(self.data[:n])
        del self.data[:n]
        if not out:
            time.sleep(0.01)                # a real port blocks to its timeout
        return out

    def reset_input_buffer(self):
        """Note the reset."""
        self.calls.append('reset')

    def write(self, command):
        """Note the write."""
        self.calls.append(('write', list(command)))

    def flush(self):
        """Nothing buffered here."""


class VendorStandIn:
    """The parts of MycobotServer that StrictRelay leans on."""

    def write(self, command):
        """Send as the vendor does."""
        self.mc.write(command)
        self.mc.flush()


def _strict(relay, serial):
    """Build a StrictRelay on a fake port, skipping the vendor's blocking init."""
    node = object.__new__(relay.with_strict_reads(VendorStandIn))
    node.mc = serial
    return node


def test_the_read_loop_returns_the_reply_from_the_lossy_capture(relay):
    """Capture 3 in uneven chunks still yields the reply."""
    node = _strict(relay, FakeSerial(CAPTURE_3, chunk=13))
    assert node.read(GET_ANGLES) == REPLY


def test_no_reply_is_b_empty_after_the_vendors_wait(relay):
    """Nothing answered: b'' after about half a second, as before."""
    node = _strict(relay, FakeSerial(b''))
    started = time.monotonic()
    assert node.read(GET_ANGLES) == b''
    assert 0.4 < time.monotonic() - started < 1.5


def test_write_drops_stale_input_before_sending(relay):
    """A reply can then never be a leftover from the previous command."""
    port = FakeSerial()
    _strict(relay, port).write(GET_ANGLES)
    assert port.calls == ['reset', ('write', GET_ANGLES)]


def test_the_strict_parser_is_the_default():
    """The vendor's parser must be asked for by name, never fallen into."""
    source = RELAY.read_text()
    assert "p.add_argument('--vendor-parser', action='store_true'," in source
    assert 'server_cls = MycobotServer if args.vendor_parser' in source
    assert 'else with_strict_reads(MycobotServer, tap=args.tap, bus=bus)' \
        in source


def test_tap_keeps_the_bytes_write_would_drop(relay, capsys):
    """
    --tap logs the servo-bus traffic before the reset, then the command.

    Those bytes are the board's own position polls during motion - the only
    encoder record a teleop run has, since the bridge never reads while it
    drives. scripts/mycobot_bus_decode.py reads these S/R lines.
    """
    port = FakeSerial(bytes([0xff, 0xff, 0x07, 0x02, 0x01, 0xf5]), chunk=64)
    node = object.__new__(relay.with_strict_reads(VendorStandIn, tap=True))
    node.mc = port
    node.write(GET_ANGLES)
    lines = capsys.readouterr().out.split('\n')
    assert lines[0].startswith('R ') and lines[0].endswith(' ffff070201f5')
    assert lines[1].startswith('S ') and lines[1].endswith(' ' + bytes(GET_ANGLES).hex())
    assert port.calls == ['reset', ('write', GET_ANGLES)]


def test_without_tap_nothing_is_printed(relay, capsys):
    """The default relay stays quiet; only --tap prints bytes."""
    port = FakeSerial(bytes([0xff, 0xff, 0x07, 0x02, 0x01, 0xf5]), chunk=64)
    _strict(relay, port).write(GET_ANGLES)
    assert capsys.readouterr().out == ''
