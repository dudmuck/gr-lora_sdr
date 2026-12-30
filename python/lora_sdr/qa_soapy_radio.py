#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Time of received samples and of bursts, with a simulated radio. No test uses a real one."""

import collections
import queue
import threading
import time

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

try:
    from gnuradio import lora_sdr
except ImportError:
    import os
    import sys
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from gnuradio import lora_sdr

RATE, PACKET, SECOND = 1000000, 1020, 10 ** 9
TX, RX = 0, 1
END_BURST, HAS_TIME = 2, 4
TIMEOUT, TIME_ERROR = -1, -6
Result = collections.namedtuple("Result", "ret flags timeNs", defaults=(0, 0))


class SimulatedLime:
    """Behaves like the driver of the LimeSDR, see SoapyLMS7/Streaming.cpp and protocols/fifo.h of LimeSuite 23.11, and in real
    time. air contains the received signal from time 0 on. lost are the numbers of packets that don't arrive."""

    def __init__(self, air=np.zeros(0), lost=()):
        self.air, self.lost, self.calls = air, set(lost), []
        self.next_packet, self.start_time = 0, None
        self.fifo, self.partial = [], []  # packets to send: (tick, samples, flags). Samples of the one that isn't full yet
        self.partial_tick = 0
        self.lock, self.n_late = threading.Lock(), 0

    def _log(self, name, direction):
        self.calls.append((name, direction))

    def hasHardwareTime(self): return True
    def getHardwareKey(self): return "LimeSDR-Mini_v2"
    def getSampleRate(self, direction, channel): return RATE - 0.01  # not the one that the driver uses for its time
    def setSampleRate(self, direction, channel, rate): self._log("rate", direction)
    def setAntenna(self, direction, channel, name): self._log("antenna", direction)
    def setBandwidth(self, direction, channel, bandwidth): self._log("bandwidth", direction)
    def setFrequency(self, direction, channel, freq): self._log("freq", direction)
    def setGain(self, direction, channel, gain): self._log("gain", direction)
    def getStreamMTU(self, stream): return 2 * PACKET
    def deactivateStream(self, stream): self._log("deactivate", stream)

    def setupStream(self, direction, sample_format, channels):
        self._log("setup", direction)
        return direction

    def activateStream(self, stream):
        self._log("activate", stream)
        if stream == RX:
            self.start_time = time.monotonic()

    def getHardwareTime(self):
        assert self.calls[-1] != ("activate", RX) or self.next_packet, "sets the time to 0 before something is received"
        return round(self.tick() * SECOND / RATE)

    def tick(self):
        return round((time.monotonic() - self.start_time) * RATE)

    def readStream(self, stream, buffers, n, flags=0, timeoutUs=100000):
        deadline, out, first = time.monotonic() + timeoutUs * 1e-6, [], None
        while len(out) * PACKET < n:  # packets are joined without a look at their time
            while self.next_packet in self.lost:
                self.next_packet += 1
            if (self.next_packet + 1) * PACKET > self.tick():
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.0002)
                continue
            tick = self.next_packet * PACKET
            samples = np.zeros(PACKET, np.complex64)
            part = self.air[tick:tick + PACKET]
            samples[:len(part)] = part
            out.append(samples)
            first = tick if first is None else first
            self.next_packet += 1
        if not out:
            return Result(TIMEOUT)
        buffers[0][:len(out) * PACKET] = np.concatenate(out)
        return Result(len(out) * PACKET, HAS_TIME, round(first * SECOND / RATE))

    def writeStream(self, stream, buffers, n, flags=0, timeNs=0, timeoutUs=100000):
        n = min(n, 5000)  # as if the buffer was full
        tick = round(timeNs * RATE / SECOND)
        assert flags & HAS_TIME and n
        for i in range(0, n):
            if not self.partial:
                self.partial_tick = tick + i
            self.partial.append(complex(buffers[0][i]))
            end = i == n - 1 and n == len(buffers[0]) and flags & END_BURST
            if len(self.partial) == PACKET or end:
                if self.partial_tick < self.tick():
                    self.n_late += 1  # thrown away
                else:
                    self.fifo.append((self.partial_tick, self.partial, end))
                self.partial = []
        return Result(n)

    def readStreamStatus(self, stream, timeoutUs=100000):
        n_late, self.n_late = self.n_late, 0
        return Result(TIME_ERROR if n_late else TIMEOUT)

    def sent(self):
        """[(first tick, samples)] of everything that was sent without a break"""
        bursts = []
        for tick, samples, _ in self.fifo:
            if bursts and bursts[-1][0] + len(bursts[-1][1]) == tick:
                bursts[-1][1].extend(samples)
            else:
                bursts.append((tick, list(samples)))
        return [(tick, np.array(samples)) for tick, samples in bursts]


def make_tag(offset, key, value):
    tag = gr.tag_t()
    tag.offset, tag.key, tag.value = offset, pmt.intern(key), value
    return tag


def time_value(ticks):
    return pmt.make_tuple(pmt.from_uint64(int(ticks // RATE)), pmt.from_double(ticks % RATE / RATE))


class TimeTagger(gr.sync_block):
    """Gives the next time in the queue to each frame."""

    def __init__(self):
        gr.sync_block.__init__(self, "time_tagger", [np.complex64], [np.complex64])
        self.times = queue.Queue()

    def work(self, input_items, output_items):
        n = len(output_items[0])
        output_items[0][:] = input_items[0]
        for tag in self.get_tags_in_window(0, 0, n, pmt.intern("frame_len")):
            self.add_item_tag(0, tag.offset, pmt.intern("tx_time"), self.times.get())
        return n


class Gateway(gr.basic_block):
    """Calls a function for each PDU, and sends messages."""

    def __init__(self, function=lambda pdu: None):
        gr.basic_block.__init__(self, "gateway", None, None)
        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.function = function
        self.set_msg_handler(pmt.intern("in"), self.handle)

    def handle(self, pdu):
        self.function(pdu)

    def send(self, payload):
        self.message_port_pub(pmt.intern("out"), pmt.intern(payload))


class qa_soapy_radio(gr_unittest.TestCase):

    def _run(self, device, seconds, samples=None, tags=(), **kwargs):
        """Received samples, their tags {offset: time in ticks} and the reports about the bursts"""
        tb, sink, reports = gr.top_block(), blocks.vector_sink_c(), blocks.message_debug()
        radio = lora_sdr.lora_sdr_soapy_radio(device=device, samp_rate=RATE, transmit=samples is not None, **kwargs)
        tb.connect(radio, sink)
        tb.msg_connect((radio, "tx_status"), (reports, "store"))
        if samples is not None:
            tb.connect(blocks.vector_source_c(samples, False, 1, tags), radio)
        tb.start()
        time.sleep(seconds)
        tb.stop()
        tb.wait()
        times = {}
        for tag in sink.tags():
            self.assertEqual(pmt.symbol_to_string(tag.key), "rx_time")
            seconds, fraction = pmt.to_python(tag.value)
            times[tag.offset] = round((seconds + fraction) * RATE, 3)
        return np.array(sink.data()), times, [pmt.to_python(reports.get_message(i)) for i in range(reports.num_messages())]

    def test_001_time_after_lost_samples(self):
        """There is a new tag at the first sample after each gap, and nowhere else."""
        air = np.arange(1, RATE + 1).astype(np.complex64)  # each sample tells its time
        gaps = [(0, 0), (3, 1), (51, 2), (100, 1), (102, 1), (207, 64)]
        device = SimulatedLime(air, [first + i for first, n in gaps for i in range(n)])
        samples, times, _ = self._run(device, 0.5)
        ticks = samples.real - 1
        self.assertGreater(len(ticks), 300000)
        expected = {0: 0}
        expected.update({int(i) + 1: ticks[i + 1] for i in np.flatnonzero(np.diff(ticks) != 1)})
        self.assertEqual(len(expected), len(gaps))
        self.assertEqual(times, expected)

    def test_002_transmitter_is_not_touched(self):
        device = SimulatedLime()
        self._run(device, 0.05, tx_gain=30, tx_antenna="BAND1")
        self.assertIn(("activate", RX), device.calls)
        self.assertEqual([call for call in device.calls if call[1] == TX], [])

    def _bursts(self, bursts):
        """Input with bursts (time in ticks or None, length) and some samples in between"""
        samples, tags, expected, rng = [], [], [], np.random.default_rng(1)
        for start, length in bursts:
            samples.append(np.full(700, 0.5))
            offset = sum(map(len, samples))
            tags.append(make_tag(offset, "frame_len", pmt.from_long(length)))
            if start is not None:
                tags.append(make_tag(offset, "tx_time", time_value(start)))
            samples.append((rng.uniform(0.1, 0.7, length) + 1j * rng.uniform(-0.7, 0.7, length)).astype(np.complex64))
            expected.append(samples[-1])
        samples.append(np.full(700, 0.5))
        return np.concatenate(samples).astype(np.complex64), tags, expected

    def test_003_bursts_at_their_time(self):
        """Every burst is sent complete and starts at its time, rounded to a sample."""
        starts = [200000, 230000.4, 262040, 400000.5, 450000]  # the third one follows the second one directly
        lengths = [1020, 32040, 1, 20001, 5000]
        starts[2] = 230000 + lengths[1]
        samples, tags, expected = self._bursts(list(zip(starts, lengths)))
        device = SimulatedLime()
        _, _, reports = self._run(device, 0.6, samples, tags)
        sent = device.sent()
        self.assertEqual([report["result"] for report in reports], ["sent"] * len(starts))
        self.assertEqual(len(sent), len(starts) - 1)
        expected[1:3] = [np.concatenate(expected[1:3])]
        for (tick, burst), start, samples in zip(sent, starts[:2] + starts[3:], expected):
            self.assertLessEqual(abs(tick - start), 0.5)
            np.testing.assert_array_equal(burst.astype(np.complex64), samples)
        for report, start in zip(reports, starts):
            self.assertAlmostEqual((report["tx_time"][0] + report["tx_time"][1]) * RATE, start, delta=0.6)

    def test_004_bursts_that_are_left_out(self):
        """A burst that comes too late or during another one doesn't disturb the others."""
        bursts = [(200000, 5000), (100, 3000), (203000, 3001), (300000, 1500), (299000, 100), (None, 2500)]
        samples, tags, expected = self._bursts(bursts)
        device = SimulatedLime()
        _, _, reports = self._run(device, 0.5, samples, tags)
        self.assertEqual(sorted(report["result"] for report in reports), ["late"] + ["overlap"] * 2 + ["sent"] * 3)
        sent = device.sent()
        # the one without a time comes as soon as possible, here after the one before it
        self.assertEqual([tick for tick, _ in sent], [200000, 300000])
        np.testing.assert_array_equal(sent[0][1].astype(np.complex64), expected[0])
        np.testing.assert_array_equal(sent[1][1].astype(np.complex64), np.concatenate((expected[3], expected[5])))

    def test_005_report_of_the_radio(self):
        """The radio itself finds that samples are late, e.g. because the computer was busy."""
        samples, tags, _ = self._bursts([(100000, 3000), (200000, 3000)])
        device = SimulatedLime()
        write, n_calls = device.writeStream, []

        def slow_write(*args, **kwargs):
            n_calls.append(1)
            if len(n_calls) == 1:
                time.sleep(0.13)
            return write(*args, **kwargs)
        device.writeStream = slow_write
        _, _, reports = self._run(device, 0.4, samples, tags)
        self.assertEqual([report["result"] for report in reports], ["late", "sent"])
        self.assertEqual([tick for tick, _ in device.sent()], [200000])

    def test_006_end_during_a_burst(self):
        """The driver keeps a packet that isn't full. The rest of a burst must not get into the next one."""
        samples, tags, _ = self._bursts([(100000, 30000)])
        device = SimulatedLime()
        self._run(device, 0.2, samples[:700 + 7000], tags)
        self.assertEqual(device.partial, [])
        self.assertEqual([(tick, len(burst)) for tick, burst in device.sent()], [(100000, 7001)])

    def test_007_answer_to_a_frame(self):
        """The complete way of a gateway: a frame is received after lost samples, and the answer starts 0.5 s after its end."""
        sf, bw = 7, 125000
        frame = self._lora_frame("an uplink", sf, bw)
        start = 150000
        rng = np.random.default_rng(1)
        air = 0.01 * (rng.standard_normal(2 * RATE) + 1j * rng.standard_normal(2 * RATE)).astype(np.complex64)
        air[start:start + len(frame)] += 0.1 * frame
        device = SimulatedLime(air, range(40, 57))

        tb = gr.top_block()
        radio = lora_sdr.lora_sdr_soapy_radio(device=device, samp_rate=RATE, transmit=True)
        receiver = lora_sdr.lora_sdr_lora_rx_multi_sf(bw=bw, samp_rate=RATE, sfs=(7, 8), print_rx=False)
        transmitter = lora_sdr.lora_sdr_lora_tx(bw=bw, samp_rate=RATE, sf=sf, invert_iq=True, frame_zero_padd=0)
        transmitter.lora_sdr_modulate_0.set_min_output_buffer(4 * (RATE // bw << sf))
        tagger, reports, end_times = TimeTagger(), blocks.message_debug(), []

        def answer(pdu):
            info = pmt.to_python(pmt.car(pdu))
            seconds, fraction = info["end_time"]
            end_times.append(seconds + fraction)
            tagger.times.put(time_value((end_times[-1] + 0.5) * RATE))
            gateway.send("a downlink")
        gateway = Gateway(answer)
        tb.connect(radio, receiver)
        tb.connect(transmitter, tagger, radio)
        tb.msg_connect((receiver, "pdu"), (gateway, "in"))
        tb.msg_connect((gateway, "out"), (transmitter, "in"))
        tb.msg_connect((radio, "tx_status"), (reports, "store"))
        tb.start()
        deadline = time.monotonic() + 5
        while not reports.num_messages() and time.monotonic() < deadline:
            time.sleep(0.05)
        tb.stop()
        tb.wait()
        end = start + len(frame)
        self.assertEqual(len(end_times), 1)
        self.assertAlmostEqual(end_times[0] * RATE, end, delta=2)
        self.assertEqual([pmt.to_python(reports.get_message(i))["result"] for i in range(reports.num_messages())], ["sent"])
        (tick, burst), = device.sent()
        self.assertAlmostEqual(tick, end + 0.5 * RATE, delta=3)
        np.testing.assert_allclose(burst, self._lora_frame("a downlink", sf, bw, True), atol=1e-6)

    def _lora_frame(self, payload, sf, bw, invert_iq=False):
        transmitter = lora_sdr.lora_sdr_lora_tx(bw=bw, samp_rate=RATE, sf=sf, invert_iq=invert_iq, frame_zero_padd=0)
        transmitter.lora_sdr_modulate_0.set_min_output_buffer(4 * (RATE // bw << sf))
        tb, sink, gateway = gr.top_block(), blocks.vector_sink_c(), Gateway()
        tb.connect(transmitter, sink)
        tb.msg_connect((gateway, "out"), (transmitter, "in"))
        tb.start()
        gateway.send(payload)
        n, deadline = -1, time.monotonic() + 5
        while time.monotonic() < deadline and (n <= 0 or n != sink.nitems_read(0)):
            n = sink.nitems_read(0)
            time.sleep(0.05)
        tb.stop()
        tb.wait()
        return np.array(sink.data(), np.complex64)


if __name__ == "__main__":
    gr_unittest.run(qa_soapy_radio)
