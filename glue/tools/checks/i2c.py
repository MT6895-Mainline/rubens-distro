"""Exercise fixed Rubens register reads with Linux i2c-dev."""
import ctypes as c
from contextlib import ExitStack
import fcntl
from pathlib import Path
import sys
import time


I2C_RDWR = 0x0707
I2C_M_RD = 1


class Message(c.Structure):
    _fields_ = [("addr", c.c_uint16), ("flags", c.c_uint16), ("length", c.c_uint16),
                ("buf", c.POINTER(c.c_uint8))]


class Transfer(c.Structure):
    _fields_ = [("msgs", c.POINTER(Message)), ("count", c.c_uint32)]


def transfer(fd, *messages):
    data = (Message * len(messages))(*messages)
    if fcntl.ioctl(fd, I2C_RDWR, Transfer(data, len(data))) != len(data):
        raise OSError("incomplete I2C transfer")


def read(fd, addr, reg, size, fill, split):
    # The write phase only selects a register. No configuration bytes follow.
    index = (c.c_uint8 * 1)(reg)
    buf = (c.c_uint8 * size)(*([fill] * size))
    select = Message(addr, 0, 1, index)
    receive = Message(addr, I2C_M_RD, size, buf)
    if split:
        transfer(fd, select)
        transfer(fd, receive)
    else:
        transfer(fd, select, receive)
    return bytes(buf)


def samples(split):
    # Only the ID/revision prefix is invariant. Later bytes include live status.
    tcpc = bytes.fromhex("cf2975634102120011301210")
    for size in ((1, 16, 17) if split else range(1, 18)):
        yield 1, 0x42, 0, size, b"\x09"
    for size in ((2, 4, 16, 17) if split else (*range(1, 19), 20, 24, 32)):
        yield 5, 0x4e, 0, size, tcpc[:size]
    yield 5, 0x34, 0, 1, b"\x72"
    if not split:
        yield 5, 0x4e, 2, 2, tcpc[2:4]
        # BQ28Z610 returns little-endian words in %, mV and tenths of a kelvin.
        yield 7, 0x55, 0x2c, 2, (0, 100)
        yield 7, 0x55, 0x08, 2, (3000, 4800)
        yield 7, 0x55, 0x06, 2, (2600, 3300)


def validate(data, fill, expected):
    # A completely discharged gauge can legitimately return 0% (two zero bytes).
    if expected == (0, 100) and not any(data):
        return
    if not any(data):
        raise ValueError("all-zero response")
    if data == bytes([fill]) * len(data):
        raise ValueError("receive buffer unchanged")
    if isinstance(expected, bytes):
        if not data.startswith(expected):
            raise ValueError(f"expected {expected.hex()}, got {data[:len(expected)].hex()}")
    else:
        value = int.from_bytes(data, "little")
        if not expected[0] <= value <= expected[1]:
            raise ValueError(f"{value} outside {expected}")


def exercise(split):
    if b"xiaomi,rubens" not in Path("/proc/device-tree/compatible").read_bytes().split(b"\0"):
        raise RuntimeError("register probes require Xiaomi Rubens")
    cases = list(samples(split))
    count = short = 0
    with ExitStack() as stack:
        buses = {bus: stack.enter_context(open(f"/dev/i2c-{bus}", "r+b", buffering=0))
                 for bus in sorted({case[0] for case in cases})}
        for i in range(100 if split else 500):
            fill = (0xa5, 0x00, 0x55, 0xff)[i % 4]
            for bus, addr, reg, size, expected in cases:
                try:
                    data = read(buses[bus], addr, reg, size, fill, split)
                    validate(data, fill, expected)
                except (OSError, ValueError) as exc:
                    raise RuntimeError(f"I2C{bus} address {addr:#04x} register {reg:#04x} "
                                       f"length {size}, round {i + 1}: {exc}") from exc
                count += 1
                short += size <= 16
            if i % 10 == 9:
                time.sleep(0.01)
    print(f"      {count} reads passed ({short} up to 16 bytes)")


if __name__ == "__main__":
    if sys.argv[1:] not in (["combined"], ["split"]):
        sys.exit("Use rubens-test --full i2c")
    try:
        exercise(sys.argv[1] == "split")
    except (OSError, RuntimeError) as error:
        sys.exit(f"      {error}")
