#!/usr/bin/env python3
"""Exercise the NFC discovery command with synthetic kernel replies."""
import contextlib
import errno
import io
from pathlib import Path
import runpy
import struct
import unittest
from unittest.mock import Mock, call, patch


TOOL = Path(__file__).resolve().parents[1] / "glue/tools/rubens-nfc"
nfc = runpy.run_path(str(TOOL))
attr = nfc["attr"]


def message(kind, seq, payload):
    return struct.pack("=IHHII", len(payload) + 16, kind, 0, seq, 0) + payload


def ack(seq, error=0):
    return message(2, seq, struct.pack("=i", -error))


def event(index):
    return message(33, 0, bytes([9, 1, 0, 0]) + attr(1, index)), (0, 1)


class Discovery(unittest.TestCase):
    def setUp(self):
        self.ctrl = Mock()
        self.events = Mock()
        group = attr(1, b"events\0") + attr(2, 29)
        family = attr(1, struct.pack("=H", 33)) + attr(7, attr(1, group))
        reply = message(16, 1, bytes([1, 2, 0, 0]) + family)
        self.ctrl.recvfrom.return_value = (reply + ack(1), (0, 0))
        self.reader = nfc["Controller"](self.ctrl, 0)

    def discover(self, replies, ready):
        self.ctrl.recvfrom.side_effect = [(reply, (0, 0)) for reply in replies]
        with patch("select.select", side_effect=ready), contextlib.redirect_stdout(io.StringIO()):
            return self.reader.discover(self.events, 0xfe, 10)

    def commands(self):
        return [c.args[0][16] for c in self.ctrl.sendto.call_args_list[1:]]

    def test_tag(self):
        # A different reader may signal before ours. Only fetch our targets.
        self.events.recvfrom.side_effect = [event(1), event(0)]
        tag = message(33, 3, bytes([8, 1, 0, 0]) + attr(3, 1 << 4))
        done = message(3, 3, bytes(4))
        tags = self.discover([ack(2), tag + done, ack(4, errno.EINVAL)],
                             [([self.events], [], [])] * 2)
        self.events.assert_has_calls([call.bind((0, 0)), call.setsockopt(270, 1, 29)])
        self.assertEqual(self.commands(), [6, 8, 7])
        self.assertEqual(nfc["protocols"](nfc["number"](tags[0][3])), "ISO 14443-A")

    def test_timeout(self):
        self.assertEqual(self.discover([ack(2), ack(3)], [([], [], [])]), [])
        self.assertEqual(self.commands(), [6, 7])

    def test_interrupt(self):
        with self.assertRaises(KeyboardInterrupt):
            self.discover([ack(2), ack(3)], [KeyboardInterrupt()])
        self.assertEqual(self.commands(), [6, 7])

    def test_busy(self):
        with self.assertRaises(OSError) as error:
            self.discover([ack(2, errno.EBUSY)], [])
        self.assertEqual(error.exception.errno, errno.EBUSY)
        self.assertEqual(self.commands(), [6])

    @patch("time.sleep")
    def test_power_cycle(self, sleep):
        self.reader.powered = Mock(side_effect=[0, 1, 0] * 3)
        self.reader.request = Mock()
        self.reader.cycle()
        self.assertEqual(self.reader.request.call_args_list, [call(2), call(3)] * 3)

    def test_preserve_powered_reader(self):
        self.reader.powered = Mock(return_value=1)
        self.reader.request = Mock()
        with self.assertRaisesRegex(RuntimeError, "already powered"):
            self.reader.cycle()
        self.reader.request.assert_not_called()

    @patch("time.sleep", side_effect=KeyboardInterrupt)
    def test_power_cycle_interrupt(self, sleep):
        self.reader.powered = Mock(return_value=0)
        self.reader.request = Mock()
        with self.assertRaises(KeyboardInterrupt):
            self.reader.cycle()
        self.assertEqual(self.reader.request.call_args_list, [call(2), call(3)])

    def test_power_cycle_busy(self):
        self.reader.powered = Mock(return_value=0)
        self.reader.request = Mock(side_effect=OSError(errno.EBUSY, "busy"))
        with self.assertRaises(OSError):
            self.reader.cycle()
        self.reader.request.assert_called_once_with(2)


if __name__ == "__main__":
    unittest.main()
