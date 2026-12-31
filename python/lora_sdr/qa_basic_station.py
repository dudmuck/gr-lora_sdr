#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""The radio for Basic Station, with the real station (src/lgwsdr.c), a simulated radio and a small network server

Skipped unless the environment variable STATION_BIN is the path of a station with the build variant "sdr"."""

import base64
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest

import numpy as np
from gnuradio import gr_unittest

import qa_soapy_radio
from qa_multi_channel import make_frames
from gnuradio.lora_sdr import station_bridge as sb

STATION = os.environ.get("STATION_BIN")
NOISE = 0.02  # in I and Q
UNUSED = (-1, 0, 0)
PLAN = {"msgtype": "router_config", "NetID": None, "JoinEui": None, "bcning": None, "hwspec": "sx1301/1", "sx1301_conf": [{}],
        "max_eirp": 30.0, "nocca": True, "nodc": True, "nodwell": True}
# SF, bandwidth and direction of each data rate. Channels with their lowest and highest data rate
US915 = {**PLAN, "region": "US915", "freq_range": [902000000, 928000000],
         "DRs": [(10, 125, 0), (9, 125, 0), (8, 125, 0), (7, 125, 0), (8, 500, 0)] + 3 * [UNUSED]
                + [(12, 500, 1), (11, 500, 1), (10, 500, 1), (9, 500, 1), (8, 500, 1), (7, 500, 1)] + 2 * [UNUSED],
         "upchannels": [(903900000 + 200000 * i, 0, 3) for i in range(8)] + [(904600000, 4, 4)]}
EU868 = {**PLAN, "region": "EU863", "freq_range": [863000000, 870000000],
         "DRs": [(12, 125, 0), (11, 125, 0), (10, 125, 0), (9, 125, 0), (8, 125, 0), (7, 125, 0), (7, 250, 0), (0, 0, 0)] + 8 * [UNUSED],
         "upchannels": [(868100000, 0, 5), (868300000, 0, 5), (868500000, 0, 5), (868300000, 6, 6), (868800000, 7, 7)]}  # the last one is FSK


class WebSocket:
    """The server's side of a connection, as far as the station needs it"""

    TEXT, CLOSE, PING, PONG = 1, 8, 9, 10

    def __init__(self, connection):
        self.file, head = connection.makefile("rwb"), []
        while (line := self.file.readline()) not in (b"\r\n", b""):
            head.append(line.decode())
        self.path = head[0].split()[1]
        key = re.search(r"(?im)^Sec-WebSocket-Key:\s*(\S+)", "".join(head))[1]
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.file.write(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
        self.file.flush()

    def _read(self, n):
        data = self.file.read(n)
        if len(data) < n:
            raise ConnectionError("closed")
        return data

    def messages(self):
        """Until the station closes the connection. It waits for the answer to that."""
        while True:
            kind, size = self._read(2)
            size &= 127  # without the bit for the mask, which is always there
            if size > 125:
                size, = struct.unpack(">H", self._read(2)) if size == 126 else struct.unpack(">Q", self._read(8))
            mask = self._read(4)
            data = bytes(byte ^ mask[i % 4] for i, byte in enumerate(self._read(size)))
            if kind & 15 == self.CLOSE:
                return self._write(self.CLOSE, data)
            if kind & 15 == self.PING:
                self._write(self.PONG, data)
            elif kind & 15 != self.PONG:
                yield json.loads(data)

    def _write(self, kind, data):
        self.file.write(struct.pack(">BB", 0x80 | kind, len(data)) if len(data) < 126 else struct.pack(">BBH", 0x80 | kind, 126, len(data)))
        self.file.write(data)
        self.file.flush()

    def send(self, message):
        self._write(self.TEXT, json.dumps(message).encode())


class NetworkServer:
    """Sends the channel plan, collects what the station reports, and calls a function for each frame that returns the settings of the answer"""

    def __init__(self, test, plan, answer):
        self.plan, self.answer = plan, answer
        self.frames, self.sent = [], []
        self.listener = socket.create_server(("127.0.0.1", 0))
        test.addCleanup(self.listener.close)
        test.addCleanup(self.listener.shutdown, socket.SHUT_RDWR)  # ends accept()
        self.address = "ws://127.0.0.1:%d" % self.listener.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            while True:
                connection, _ = self.listener.accept()
                with connection:
                    self._serve(WebSocket(connection))
        except OSError:
            pass  # the end of the test, or of the station

    def _serve(self, station):
        if station.path == "/router-info":  # the station asks for the address first
            for message in station.messages():
                station.send({"router": message["router"], "muxs": "::0", "uri": self.address + "/traffic"})
            return
        station.send({**self.plan, "MuxTime": time.time()})
        for message in station.messages():
            if message["msgtype"] == "updf":
                self.frames.append(message)
                info = message["upinfo"]
                station.send({"msgtype": "dnmsg", "DevEui": "00-00-00-00-11-00-00-01", "dC": 0, "diid": message["FCnt"], "priority": 0, "RxDelay": 1,
                              "xtime": info["xtime"], "rctx": info["rctx"], "MuxTime": time.time(), **self.answer(message)})
            elif message["msgtype"] == "dntxed":
                self.sent.append(message)


def frame_bytes(message):
    """The frame that the station has taken apart"""
    return (struct.pack("<BiBH", message["MHdr"], message["DevAddr"], message["FCtrl"], message["FCnt"]) + bytes.fromhex(message["FOpts"])
            + bytes([message["FPort"]]) + bytes.fromhex(message["FRMPayload"]) + struct.pack("<i", message["MIC"]))


@unittest.skipUnless(STATION, "STATION_BIN isn't set")
class qa_basic_station(gr_unittest.TestCase):

    def _run(self, plan, public, uplinks, answers, rate, drift, tx_freq, wrap=None):
        """Receives and sends in real time, and compares everything.

        uplinks: (data rate, channel, end in s, amplitude, whether it has a CRC). The first one without a CRC must not arrive.
        answers: for each uplink with a CRC, settings of the network server, and the delay, frequency and data rate that follow
        drift: how much faster the clock of the radio is than the one of the computer
        wrap: time in s when the 32 bits of the counter start again from 0"""
        self.addCleanup(setattr, qa_soapy_radio, "RATE", qa_soapy_radio.RATE)
        self.addCleanup(setattr, sb, "FIRST_COUNT", sb.FIRST_COUNT)
        qa_soapy_radio.RATE = rate
        sync_word, data_rates = [0x34 if public else 0x12], plan["DRs"]

        # The signal
        rng, payloads, ends = np.random.default_rng(1), [], []
        air = (NOISE * rng.standard_normal(round(2 * rate * (max(end for _, _, end, _, _ in uplinks) + 0.1)), np.float32)).view(np.complex64)
        channels = [(freq, data_rates[high][1] * 1000, ()) for freq, low, high in plan["upchannels"] if data_rates[high][0]]
        center, lowest_rate = sb.radio_settings(channels)
        self.assertEqual(lowest_rate, rate)
        for number, (data_rate, channel, end, amplitude, has_crc) in enumerate(uplinks):
            sf, bw, _ = data_rates[data_rate]
            payloads.append(struct.pack("<BIBHB", 0x40, 0x260B1000 + number, 0x80, 300 + number, 1 + number) + rng.bytes(4 + 3 * number))
            frame, = make_frames([(payloads[-1], sf, 1000 * bw)], rate, sync_word=sync_word, has_crc=has_crc)
            ends.append(round(end * rate))
            shift = np.exp(2j * np.pi * ((plan["upchannels"][channel][0] - center) / rate * np.arange(len(frame)) % 1))
            air[ends[-1] - len(frame):ends[-1]] += amplitude * frame * shift
        with_crc = [number for number, uplink in enumerate(uplinks) if uplink[-1]]

        class Radio(qa_soapy_radio.SimulatedLime):
            def tick(self):
                return round((time.monotonic() - self.start_time) * rate * (1 + drift))

        # The three programs
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path, log, device = folder.name + "/radio", [], Radio(air)

        def add_to_log(line):
            log.append(line)
            if wrap and line.startswith("radio started"):  # The counter starts directly after this.
                sb.FIRST_COUNT = 2 ** 32 - round(1e6 * (wrap - device.tick() / rate))
        bridge = sb.StationBridge(path, device, tx_gain=10, tx_freq=tx_freq, rx_gain=30, log=add_to_log)
        thread = threading.Thread(target=bridge.run)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(bridge.stop)
        downlinks = {300 + number: rng.bytes(12 + 5 * number) for number in with_crc}
        server = NetworkServer(self, plan, lambda message: {**answers[with_crc.index(message["FCnt"] - 300)][0], "pdu": downlinks[message["FCnt"]].hex()})
        radio = {"type": "SX1257", "rssi_offset": 0, "tx_enable": True, "antenna_gain": 0}
        with open(folder.name + "/station.conf", "w") as file:
            json.dump({"SX1301_conf": {"lorawan_public": public, "clksrc": 1, "device": path, "radio_0": radio, "radio_1": {**radio, "tx_enable": False}},
                       "station_conf": {"routerid": "::1", "log_file": "stderr", "log_level": "DEBUG"}}, file)
        with open(folder.name + "/tc.uri", "w") as file:
            file.write(server.address)
        with open(folder.name + "/log", "wb") as file:
            station = subprocess.Popen([STATION, "--home", folder.name, "--temp", folder.name], stdout=file, stderr=file, cwd=folder.name)
        self.addCleanup(station.wait)
        self.addCleanup(station.kill)

        def wait_until(condition, seconds, text):
            deadline = time.monotonic() + seconds
            while not condition():
                if time.monotonic() > deadline or not thread.is_alive():
                    with open(folder.name + "/log", errors="replace") as file:
                        self.fail("\n".join([text, "Bridge:"] + log + ["Station:"] + file.read().splitlines()[-40:]))
                time.sleep(0.02)
        # The station reports an answer shortly after its start, the bridge when all of its samples are at the radio.
        wait_until(lambda: len(server.sent) == bridge.n_sent == len(answers), 20 + ends[-1] / rate, "not all answers were sent")
        # Without the radio, the station ends.
        bridge.stop()
        thread.join()
        self.assertNotEqual(station.wait(5), 0)
        with open(folder.name + "/log", errors="replace") as file:
            self.assertIn("Lost connection to radio", file.read())

        # Received frames
        self.assertEqual(bridge.n_received, len(uplinks))
        self.assertEqual([message["FCnt"] - 300 for message in server.frames], with_crc)
        first = server.frames[0]["upinfo"]["xtime"]
        for message, number in zip(server.frames, with_crc):
            data_rate, channel, _, amplitude, _ = uplinks[number]
            self.assertEqual((frame_bytes(message), message["DR"], message["Freq"]), (payloads[number], data_rate, plan["upchannels"][channel][0]))
            self.assertAlmostEqual(message["upinfo"]["xtime"] - first, (ends[number] - ends[with_crc[0]]) * 1e6 / rate, delta=2)
            level = 20 * np.log10(amplitude)
            self.assertAlmostEqual(message["upinfo"]["rssi"], level + bridge.rssi_offset, delta=1.5)
            noise = 10 * np.log10(2 * NOISE ** 2 * data_rates[data_rate][1] * 1000 / rate)
            self.assertAlmostEqual(message["upinfo"]["snr"], level - noise, delta=2)

        # Answers
        sent = device.sent()
        self.assertEqual(len(sent), len(answers))
        self.assertEqual(sorted(message["diid"] for message in server.sent), [300 + number for number in with_crc])
        expected = sorted((ends[number] + delay * rate, freq, data_rate, number) for number, (_, delay, freq, data_rate) in zip(with_crc, answers))
        for (tick, burst), got_freq, (start, freq, data_rate, number) in zip(sent, device.frequencies(), expected):
            self.assertAlmostEqual(tick, start, delta=1.5e-6 * rate)
            self.assertEqual(got_freq, freq)
            sf, bw, _ = data_rates[data_rate]
            samples, = make_frames([(downlinks[300 + number], sf, 1000 * bw)], rate, sync_word=sync_word, has_crc=False, invert_iq=True)
            np.testing.assert_allclose(burst, bridge.amplitude * samples, atol=1e-3)
            message, = [message for message in server.sent if message["diid"] == 300 + number]
            self.assertEqual((message["Freq"], message["DR"]), (freq, data_rate))
        # The station waits with a frame until 60 ms before its start. So this also compares its time with the counter.
        lead_times = [float(re.search(r"handed over ([-\d.]+) ms ahead", line)[1]) for line in log if "handed over" in line]
        self.assertLessEqual(max(lead_times), 60.5)
        return log

    def test_001_nine_channels(self):
        """All channels of a gateway for the USA. The station hands over the fifth answer before the end of the 32 bits of the counter,
        and it starts after it. The last frame comes after more than 5 s, when the station would miss the clock of the radio."""
        uplinks = [(3 - i % 4, i, 2.5 + 0.3 * i, 0.05 + 0.01 * i, True) for i in range(8)] + [(4, 8, 7.5, 0.2, True)]
        answers = [(dict(RX1DR=13 - i % 4, RX1Freq=923300000 + 600000 * i, RX2DR=8, RX2Freq=923300000), 1, 923300000 + 600000 * i, 13 - i % 4)
                   for i in range(8)] + [(dict(RX1DR=13, RX1Freq=923900000, RX2DR=8, RX2Freq=923300000), 1, 923900000, 13)]
        self._run(US915, True, uplinks, answers, 2000000, -50e-6, 925400000, wrap=4.67)

    def test_002_other_settings(self):
        """Another plan and sync word, a frame without a CRC, and an answer that the radio can't send in the first window"""
        uplinks = [(0, 0, 2.6, 0.1, True), (6, 3, 2.9, 0.05, True), (4, 1, 3.1, 0.1, False), (5, 2, 4.0, 0.07, True)]
        second = dict(RX2DR=3, RX2Freq=869525000)
        answers = [(dict(RX1DR=5, RX1Freq=890000000, **second), 2, 869525000, 3), (dict(RX1DR=6, RX1Freq=868300000, **second), 1, 868300000, 6),
                   (dict(RX1DR=0, RX1Freq=868500000, **second), 1, 868500000, 0)]
        plan = {**EU868, "freq_range": [863000000, 900000000]}
        log = self._run(plan, False, uplinks, answers, 1000000, 20e-6, 868500000)
        self.assertEqual(len([line for line in log if line.startswith("not sent: frequency (SF7 125 kHz, 890.000 MHz")]), 1)


if __name__ == "__main__":
    gr_unittest.run(qa_basic_station)
