#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""The radio for Basic Station, with a simulated radio and a simulated station"""

import os
import socket
import struct
import tempfile
import threading
import time

import numpy as np
from gnuradio import gr_unittest

from qa_multi_channel import make_frames
from qa_soapy_radio import RATE, SimulatedLime
from gnuradio.lora_sdr import station_bridge as sb

# The wide channel lies over the middle of the others.
CHANNELS = [(902800000, 125000, (7, 8)), (903000000, 125000, (7, 8)), (903200000, 125000, (7, 8)), (903000000, 500000, (8,))]


class Station:
    """Speaks to the bridge like src/lgwsdr.c"""

    def __init__(self, test, path):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        test.addCleanup(self.socket.close)
        self.socket.settimeout(5)
        self.socket.connect(path)
        self.clock = None

    def start(self, channels, version=sb.VERSION, sync_word=0x12):
        values = [v for freq, bw, sfs in channels for v in (freq, bw, sum(1 << sf for sf in sfs))]
        self.socket.send(sb.START_FORMAT.pack(sb.START, version, sync_word, len(channels), *values, *[0] * (30 - len(values))))
        _, ok, text = self.read(sb.STARTED_FORMAT)
        return bool(ok), text.rstrip(b"\0").decode()

    def read(self, wanted):
        """The next message with this format. Keeps the clock up to date."""
        types = {sb.STARTED_FORMAT: sb.STARTED, sb.CLOCK_FORMAT: sb.CLOCK, sb.FRAME_FORMAT: sb.FRAME, sb.NOT_SENT_FORMAT: sb.NOT_SENT}
        deadline = time.monotonic() + 5  # The clock comes all the time, so the timeout of the socket isn't enough.
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError("no such message")
            message = self.socket.recv(1024)
            if not message:
                raise ConnectionError
            kind, = struct.unpack_from("=I", message)
            if kind == sb.CLOCK:
                self.clock = sb.CLOCK_FORMAT.unpack(message)
            if kind == types[wanted]:
                return wanted.unpack(message)

    def send(self, number, count, freq=923300000, bw=500000, preamble=8, sf=7, cr=1, invert=1, crc=0, payload=b"answer"):
        self.socket.send(sb.SEND_FORMAT.pack(sb.SEND, number, count % 2 ** 32, freq, bw, 20, preamble, len(payload), sf, cr, invert, crc, payload))

    def count(self):
        """The counter now, as the station gets it"""
        if not self.clock:
            self.read(sb.CLOCK_FORMAT)
        _, drift, host, counter = self.clock
        return (counter + (time.monotonic_ns() - host) * (1 + drift * 1e-9)) / 1000

    def not_sent(self):
        _, number, text = self.read(sb.NOT_SENT_FORMAT)
        return number, text.rstrip(b"\0").decode()


class qa_station_bridge(gr_unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)  # after the end of the bridge
        self.path, self.log, self.error = self.folder.name + "/radio", [], None

    def _bridge(self, device, **settings):
        """Runs until the end of the test"""
        bridge = sb.StationBridge(self.path, device, log=self.log.append, **settings)

        def run():
            try:
                bridge.run()
            except RuntimeError as error:
                self.error = str(error)
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(bridge.stop)
        self.thread = thread
        return bridge

    def test_001_clock_comparison(self):
        """The time of the radio comes in steps of 4 ms, and at least 0.8 ms too late, by 0.3 ms more on average"""
        rng = np.random.default_rng(1)
        for ratio in 1, 1 + 30e-6, 1 - 30e-6:
            with self.subTest(ratio=ratio):
                clocks, host, start = sb.ClockComparison(), 10 ** 15, 10 ** 15 - 10 ** 8

                def truth():
                    return (host - start) * ratio
                previous, asked = None, host + sb.SECOND
                while host < 10 ** 15 + 40 * sb.SECOND:
                    host += 200000 if host < 10 ** 15 + sb.SECOND else 5000000 + int(rng.integers(0, 300000))
                    clocks.add(host, int((truth() - 800000 - rng.exponential(300000)) // 4000000 * 4000000))
                    if host >= asked:  # as often as the station does it, which accepts corrections up to 100 ppm of this time
                        time_, drift = clocks.result(host)
                        self.assertAlmostEqual(truth() - time_, 800000, delta=250000)
                        if previous:
                            self.assertAlmostEqual(truth() - time_, previous, delta=210000)
                        previous, asked = truth() - time_, host + 2100000000
                self.assertAlmostEqual(drift, ratio - 1, delta=1e-5)

    def test_007_radio_settings(self):
        def channels(first, n, *more):
            return [(first + 200000 * i, 125000, (7,)) for i in range(n)] + list(more)
        self.assertEqual(sb.radio_settings(channels(902300000, 8, (903000000, 500000, (8,)))), (903000000, 2000000))
        self.assertEqual(sb.radio_settings(channels(867100000, 8)), (867800000, 2000000))
        for n in 1, 2, 3, 5:  # the middle isn't in a channel, and all of them are in the band without its edges
            wanted = channels(868100000, n)
            center, rate = sb.radio_settings(wanted)
            for freq, bw, _ in wanted:
                self.assertGreaterEqual(abs(freq - center), bw / 2 + 25000)
                self.assertLessEqual(abs(freq - center) + bw / 2, 0.4 * rate)
        self.assertEqual(sb.radio_settings(channels(868100000, 3), 4000000)[1], 4000000)
        self.assertRaises(ValueError, sb.radio_settings, channels(868100000, 8), 1000000)
        self.assertRaises(ValueError, sb.radio_settings, [(868100000, 300000, (7,))])

    def test_002_frames_and_answers(self):
        """Every frame arrives with the right count, and its answer starts at the right one"""
        uplinks = [(0, 7, b"first", 1500000), (3, 8, b"second", 1700000), (2, 8, b"third", 1900000)]
        air = 0.003 * np.random.default_rng(1).standard_normal((2, 2300000)).astype(np.float32)
        air = air[0] + 1j * air[1]
        ends, (center, _) = [], sb.radio_settings(CHANNELS)
        for channel, sf, payload, position in uplinks:
            freq, bw, _ = CHANNELS[channel]
            frame, = make_frames([(payload, sf, bw)], RATE)
            air[position:position + len(frame)] += 0.1 * frame * np.exp(2j * np.pi * (freq - center) / RATE * np.arange(len(frame)))
            ends.append(position + len(frame))
        device = SimulatedLime(air)
        self._bridge(device, tx_gain=10, tx_freq=925e6, rssi_offset=-50)
        station = Station(self, self.path)
        self.assertEqual(station.start(CHANNELS), (True, ""))
        counts = []
        for number, (channel, sf, payload, _) in enumerate(uplinks):
            _, count, freq, bw, rssi, snr, size, got_channel, got_sf, cr, status, _, got = station.read(sb.FRAME_FORMAT)
            self.assertEqual((got_channel, got_sf, cr, status, got[:size]), (channel, sf, 1, sb.CRC_OK, payload))
            self.assertEqual((freq, bw), CHANNELS[channel][:2])
            self.assertAlmostEqual(rssi, -70, delta=1)
            self.assertTrue(15 < snr <= 31)
            counts.append(count)
            station.send(number, count + 500000, freq=923300000 + 600000 * number, sf=7 + number, payload=payload)
        for count, end in zip(counts, ends):
            self.assertAlmostEqual(count - counts[0], (end - ends[0]) * 1e6 / RATE, delta=2)
        # What the station thinks is now. The simulated radio tells its time without a delay.
        self.assertAlmostEqual(station.count() - counts[0], (device.tick() - ends[0]) * 1e6 / RATE, delta=1000)
        deadline = time.monotonic() + 3
        while sum(line.startswith("sent") for line in self.log) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
        sent = device.sent()
        self.assertEqual(len(sent), 3)
        self.assertEqual(device.frequencies(), [923300000, 923900000, 924500000])
        for number, ((tick, burst), end) in enumerate(zip(sent, ends)):
            self.assertAlmostEqual(tick, end + RATE // 2, delta=3)
            expected, = make_frames([(uplinks[number][2], 7 + number, 500000)], RATE, has_crc=False, invert_iq=True)
            np.testing.assert_allclose(burst, 0.5 * expected, atol=1e-3)

    def test_003_frames_that_cannot_be_sent(self):
        """The station is told, because it can choose another time or gateway"""
        device = SimulatedLime()
        self._bridge(device, tx_gain=10, tx_freq=925e6)
        station = Station(self, self.path)
        station.start(CHANNELS)
        in_time = 60000
        wrong = [(dict(preamble=10), "preamble"), (dict(crc=1), "CRC"), (dict(invert=0), "inverted"), (dict(cr=2), "CR"), (dict(sf=4), "SF4"),
                 (dict(bw=300000), "300000"), (dict(payload=b""), "0 bytes")]
        for number, (settings, text) in enumerate(wrong):
            station.send(number, int(station.count()) + in_time, **settings)
            got_number, reason = station.not_sent()
            self.assertEqual(got_number, number)
            self.assertIn(text, reason)
        for wait, text in ((-10000, "wrong time"), (3000000, "wrong time"), (2000, "late")):
            station.send(99, int(station.count()) + wait)
            self.assertEqual(station.not_sent(), (99, text))
        station.send(98, int(station.count()) + in_time, freq=990000000)
        self.assertEqual(station.not_sent(), (98, "frequency"))
        self.assertEqual(device.sent(), [])
        station.send(1, int(station.count()) + in_time)
        time.sleep(0.2)
        self.assertEqual(len(device.sent()), 1)

    def test_004_receive_only(self):
        device = SimulatedLime()
        bridge = self._bridge(device, rx_gain=30)
        self.assertEqual(bridge.rssi_offset, -31)
        station = Station(self, self.path)
        station.start(CHANNELS)
        station.send(1, int(station.count()) + 60000)
        self.assertEqual(station.not_sent(), (1, "the transmitter is off"))
        self.assertTrue(all(direction == 1 for _, direction in device.calls))  # nothing was done with the transmitter

    def test_005_connections(self):
        device = SimulatedLime()
        left_over = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        left_over.bind(self.path)
        left_over.close()
        self._bridge(device)
        with self.assertRaisesRegex(RuntimeError, "another program"):
            sb.StationBridge(self.path, device)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

        def n_starts():
            return device.calls.count(("activate", 1))
        station = Station(self, self.path)
        self.assertTrue(station.start(CHANNELS)[0])
        self.assertEqual(Station(self, self.path).start(CHANNELS), (False, "another station is connected"))
        time.sleep(0.3)
        self.assertLess(abs(station.count() - sb.FIRST_COUNT), 2e6)
        station.socket.close()
        station = Station(self, self.path)  # the same plan: the radio goes on, and the counter starts again
        self.assertTrue(station.start(CHANNELS)[0])
        self.assertLess(abs(station.count() - sb.FIRST_COUNT), 2e5)
        self.assertEqual(n_starts(), 1)
        station.socket.close()
        station = Station(self, self.path)
        self.assertTrue(station.start(CHANNELS[:2])[0])
        self.assertEqual((n_starts(), device.calls.count(("close", 1))), (2, 1))
        station.socket.close()
        for channels, version, text in (([(902800000, 125000, (7,)), (950000000, 125000, (7,))], sb.VERSION, "sampling rate"), ([], sb.VERSION, "no channels"),
                                        (CHANNELS, 77, "version 77")):
            station = Station(self, self.path)
            ok, reason = station.start(channels, version)
            self.assertFalse(ok)
            self.assertIn(text, reason)
        self.assertTrue(Station(self, self.path).start(CHANNELS)[0])

    def test_006_radio_stops(self):
        """The program ends then, also while a frame is being sent, and the station notices it."""
        device, timeout = SimulatedLime(), sb.RADIO_TIMEOUT
        sb.RADIO_TIMEOUT = sb.SECOND // 2
        self.addCleanup(setattr, sb, "RADIO_TIMEOUT", timeout)
        bridge = self._bridge(device, tx_gain=10, tx_freq=925e6)
        station = Station(self, self.path)
        station.start(CHANNELS)
        for number in range(2):  # the second one waits for the end of the first one, to change the frequency
            station.send(number, int(station.count()) + 60000 + 100000 * number, freq=923300000 + 600000 * number)
        time.sleep(0.05)
        tick, stopped = device.tick, device.tick()
        device.tick = lambda: stopped
        self.thread.join(3)
        self.assertFalse(self.thread.is_alive())
        self.assertEqual(self.error, "the radio has stopped")
        self.assertRaises(ConnectionError, station.read, sb.FRAME_FORMAT)
        self.assertFalse(os.path.exists(self.path))
        device.tick = tick  # to end the test
        bridge.flowgraph.stop()
        bridge.flowgraph.wait()

    def test_008_path_of_something_else(self):
        """An old socket is deleted, but never a file, such as station.conf by mistake"""
        for path in self.path, self.path + ".new":
            with open(path, "w") as file:
                file.write("settings")
            self.assertRaisesRegex(RuntimeError, "isn't a socket", sb.StationBridge, self.path, SimulatedLime())
            with open(path) as file:
                self.assertEqual(file.read(), "settings")
            os.unlink(path)
            os.mkdir(path)
            self.assertRaisesRegex(RuntimeError, "isn't a socket", sb.StationBridge, self.path, SimulatedLime())
            os.rmdir(path)

    def test_009_frame_directly_after_the_start(self):
        """lgw_start() fails if the first message after the answer isn't the clock. Here, a frame comes as soon as the lock is free."""
        bridge, frames = self._bridge(SimulatedLime()), []
        info = {"end_time": (0, 0.5), "crc": True, "crc_valid": True, "power": -20, "snr": 10, "center_freq": 903e6, "bw": 125000,
                "channel": 1, "sf": 7, "cr": 1}

        class Lock:
            lock = threading.Lock()

            def __enter__(self):
                self.lock.acquire()

            def __exit__(self, *_):
                self.lock.release()
                if bridge.station and bridge.epoch is not None and not frames:
                    frames.append(info)
                    bridge._on_frame(info, b"frame")
        bridge.lock = Lock()
        station = Station(self, self.path)
        self.assertEqual(station.start(CHANNELS), (True, ""))
        self.assertEqual([struct.unpack_from("=I", station.socket.recv(1024))[0] for _ in range(2)], [sb.CLOCK, sb.FRAME])


if __name__ == "__main__":
    gr_unittest.run(qa_station_bridge)
