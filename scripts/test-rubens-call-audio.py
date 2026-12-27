#!/usr/bin/env python3
"""Exercise the C daemon with private D-Bus services, mock ALSA and a socket pair."""
import argparse
import os
from pathlib import Path
import select
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import warnings

from gi.repository import Gio, GLib


MM = "org.freedesktop.ModemManager1"
VOICE = MM + ".Modem.Voice"
MODEM = "/org/freedesktop/ModemManager1/Modem/0"
CALLS = [f"/org/freedesktop/ModemManager1/Call/{i}" for i in range(2)]
CA = "org.mobian_project.CallAudio"
AUDIO = "/org/mobian_project/CallAudio"
ON, OFF, MUTE = 0x2F20, 0x2F21, 0x2F02

# Set fd 3 and LISTEN_PID after spawning, without running preexec_fn in GLib.
LAUNCH = """
import os, sys
fd = int(sys.argv[1])
if fd != 3:
    os.dup2(fd, 3)
    os.close(fd)
os.set_inheritable(3, True)
os.environ["LISTEN_PID"] = str(os.getpid())
os.execv(sys.argv[2], sys.argv[2:])
"""


class AudioTests(unittest.TestCase):
    def setUp(self):
        # PyGObject probes deprecated asyncio policies on each iteration in 3.15.
        warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"gi\.events")
        daemon = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        daemon.up()
        self.addCleanup(daemon.down)
        self.address = daemon.get_bus_address()
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.bus = Gio.DBusConnection.new_for_address_sync(self.address, flags, None, None)
        self.addCleanup(self.bus.close_sync, None)
        for name in (MM, CA):
            result = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                        "org.freedesktop.DBus", "RequestName",
                                        GLib.Variant("(su)", (name, 0)), None,
                                        Gio.DBusCallFlags.NONE, 2000, None)
            self.assertEqual(result.unpack(), (1,))

        self.props = {}
        self.queried = set()
        for path in CALLS:
            self.export(path, MM + ".Call", "i", State=0)
        self.export(AUDIO, CA, "u", MicState=255, SpeakerState=0)

    def launch(self, *, existing_call=False, busy=False):
        if existing_call:
            self.props[CALLS[0]]["State"] = GLib.Variant("i", 4)
        self.fd, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(self.fd.close)
        with child:
            if busy:
                # Fill the daemon's transmit queue before it can send SPEECH_ON.
                child.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
                self.queued = 0
                with self.assertRaises(BlockingIOError):
                    while child.send(b"x", socket.MSG_DONTWAIT):
                        self.queued += 1
            env = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=self.address, DBUS_SESSION_BUS_ADDRESS=self.address,
                       LISTEN_FDS="1", LISTEN_FDNAMES="speech")
            self.proc = subprocess.Popen([sys.executable, "-c", LAUNCH, str(child.fileno()), BINARY],
                                         env=env, pass_fds=(child.fileno(),), stdout=subprocess.PIPE, bufsize=0)
        self.addCleanup(self.cleanup_process)
        # The scan can discover an active call before querying the next one.
        # Acknowledge its speech commands before waiting for the scan to end.
        if existing_call:
            self.start()
        # Wait for the startup scan before emitting a separate StateChanged.
        self.assertTrue(self.wait_for(until=lambda: self.queried.issuperset(CALLS)))

    def cleanup_process(self):
        self.proc.kill()
        self.proc.wait(timeout=2)
        self.proc.stdout.close()

    def export(self, path, iface, kind, **values):
        self.props[path] = {k: GLib.Variant(kind, v) for k, v in values.items()}
        props = "".join(f'<property name="{k}" type="{kind}" access="read"/>' for k in values)
        node = Gio.DBusNodeInfo.new_for_xml(f'<node><interface name="{iface}">{props}</interface></node>')
        def get_property(bus, sender, p, i, key):
            self.queried.add(p)
            return self.props[p][key]
        handle = self.bus.register_object(path, node.interfaces[0], None, get_property, None)
        self.addCleanup(self.bus.unregister_object, handle)

    def state(self, index, value, *, added=False):
        path = CALLS[index]
        old = self.props[path]["State"].unpack()
        self.props[path]["State"] = GLib.Variant("i", value)
        if added:
            self.bus.emit_signal(None, MODEM, VOICE, "CallAdded", GLib.Variant("(o)", (path,)))
        else:
            self.bus.emit_signal(None, path, MM + ".Call", "StateChanged", GLib.Variant("(iiu)", (old, value, 0)))

    def change(self, **values):
        changed = {k: GLib.Variant("u", v) for k, v in values.items()}
        self.props[AUDIO].update(changed)
        self.bus.emit_signal(None, AUDIO, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (CA, changed, [])))

    def wait_for(self, *fds, timeout=2, until=None):
        # Serve Properties.Get/GetAll and introspection while awaiting the daemon.
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            while GLib.MainContext.default().iteration(False):
                pass
            if (until and until()) or select.select(fds, [], [], 0.005)[0]:
                return True
        return False

    def quiet(self):
        self.assertFalse(self.wait_for(self.fd, self.proc.stdout, timeout=0.1))

    def line(self, expected):
        self.assertTrue(self.wait_for(self.proc.stdout), f"waiting for {expected}")
        self.assertEqual(self.proc.stdout.readline().decode().strip(), expected)

    def command(self, opcode, value=0, *, result=0):
        self.assertTrue(self.wait_for(self.fd), f"waiting for {opcode:#x}")
        packet = self.fd.recv(4096)
        if opcode == ON:
            self.assertEqual(len(packet), 150)
            self.assertEqual(struct.unpack_from("<IIIHHHHH", packet), (0, 150, 5, 134, ON, 0xA2A2, 25, 128))
            info = bytearray(128)
            info[2], info[17], info[84] = 3, 1, 2  # 48 kHz, muted, dual PA
            self.assertEqual(packet[22:], info)
        else:
            self.assertEqual(struct.unpack("<IHHII", packet), (0xFFFFFFFF, value, opcode, 5, 0))
        if result is not None:
            self.fd.send(struct.pack("<IHHII", 0xFFFFFFFF, result, opcode | 0x8000, 4, 0))

    def start(self):
        self.line("profile handset")
        self.command(ON)
        self.command(MUTE, 1)

    def stop(self):
        self.command(MUTE, 1)
        self.command(OFF)
        self.line("closed")

    def drain_queue(self):
        for _ in range(self.queued):
            self.assertEqual(self.fd.recv(4096, socket.MSG_DONTWAIT), b"x")

    def test_transient_backpressure(self):
        self.launch(busy=True)
        self.state(0, 4)
        self.line("profile handset")
        self.assertFalse(self.wait_for(self.proc.stdout, timeout=0.1))
        self.drain_queue()
        self.command(ON)
        self.command(MUTE, 1)
        self.state(0, 7)
        self.stop()

    def test_backpressure_timeout(self):
        self.launch(busy=True)
        self.state(0, 4)
        self.line("profile handset")
        self.assertFalse(self.wait_for(self.proc.stdout, timeout=0.4))
        self.line("closed")  # bounded even when the shutdown command also blocks
        self.drain_queue()
        self.quiet()

    def test_route(self):
        self.launch()
        self.state(0, 3, added=True)  # ringing
        self.quiet()
        self.state(0, 4)
        self.start()
        self.quiet()  # unknown microphone state stays muted
        self.change(MicState=1)
        self.command(MUTE, 0)
        self.change(SpeakerState=1)
        self.line("profile stereo")
        self.change(MicState=255)
        self.command(MUTE, 1)
        self.change(SpeakerState=0)
        self.line("profile handset")
        self.state(1, 4, added=True)
        self.quiet()
        self.state(0, 5)  # holding one call must leave the other active
        self.quiet()
        self.bus.emit_signal(None, MODEM, VOICE, "CallDeleted", GLib.Variant("(o)", (CALLS[1],)))
        self.stop()
        self.quiet()

    def test_refusal_and_shutdown(self):
        self.launch()
        self.state(0, 4)
        self.line("profile handset")
        self.command(ON, result=1)
        self.command(OFF)
        self.line("closed")
        self.state(0, 4, added=True)  # late duplicate after a rejected command
        self.quiet()
        self.state(1, 7)  # ending another call cannot reopen the failed route
        self.quiet()
        self.state(0, 7)
        self.quiet()
        self.state(1, 4)
        self.start()
        self.proc.terminate()
        self.stop()
        self.assertEqual(self.proc.wait(timeout=2), 0)

    def test_wrong_sender_and_ack_timeout(self):
        self.launch()
        peer = Gio.DBusConnection.new_for_address_sync(
            self.address, self.bus.get_flags(), None, None)
        self.addCleanup(peer.close_sync, None)
        peer.emit_signal(None, CALLS[0], MM + ".Call", "StateChanged", GLib.Variant("(iiu)", (0, 4, 0)))
        self.quiet()
        self.state(0, 4)
        self.line("profile handset")
        self.command(ON, result=None)
        self.fd.send(struct.pack("<IHHII", 0xFFFFFFFF, 0, MUTE | 0x8000, 4, 0))
        self.quiet()  # unrelated indication cannot complete SPEECH_ON
        self.command(OFF)
        self.line("closed")

    def test_service_loss(self):
        self.launch()
        self.state(0, 4)
        self.start()
        self.assertTrue(self.wait_for(until=lambda: AUDIO in self.queried))
        self.change(MicState=1, SpeakerState=1)
        self.command(MUTE, 0)
        self.line("profile stereo")

        def release(name):
            reply = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                       "org.freedesktop.DBus", "ReleaseName",
                                       GLib.Variant("(s)", (name,)), None,
                                       Gio.DBusCallFlags.NONE, 2000, None)
            self.assertEqual(reply.unpack(), (1,))

        release(CA)
        self.command(MUTE, 1)
        self.line("profile handset")
        release(MM)
        self.stop()
        self.assertEqual(self.proc.wait(timeout=2), 0)

    def test_existing_call(self):
        self.launch(existing_call=True)
        self.state(0, 4)
        self.quiet()
        self.state(0, 7)
        self.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, help="prebuilt test-call-audio harness")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rubens-call-audio.", dir="/tmp") as tmp:
        BINARY = args.binary or Path(tmp) / "test-call-audio"
        if not args.binary:
            src = Path(__file__).resolve().parents[1] / "src/rubens-call-audio/test-call-audio.c"
            flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "gio-unix-2.0"], text=True)
            subprocess.run(["cc", "-Wall", "-Wextra", "-O2", "-o", BINARY, src, *shlex.split(flags)], check=True)
        unittest.main(argv=[sys.argv[0]])
