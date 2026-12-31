#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Time of received samples and of bursts, with a simulated radio. No test uses a real one."""

import collections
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
DELAY = 96  # samples from the time for sending to the time when the radio receives the same signal
TX, RX = 0, 1
END_BURST, HAS_TIME = 2, 4
TIMEOUT, OVERFLOW, TIME_ERROR = -1, -4, -6
Result = collections.namedtuple("Result", "ret flags timeNs", defaults=(0, 0))


class Range(collections.namedtuple("Range", "low high")):
    def minimum(self): return self.low
    def maximum(self): return self.high


class SimulatedLime:
    """Behaves like the driver of the LimeSDR, see SoapyLMS7/Streaming.cpp and protocols/fifo.h of LimeSuite 23.11, and in real
    time. air contains the received signal from time 0 on. lost are the numbers of packets that don't arrive. DELAY and the
    sample that is lost with odd times are measured with a LimeSDR Mini 2."""

    def __init__(self, air=np.zeros(0), lost=()):
        self.air, self.lost, self.calls = air, set(lost), []
        self.next_packet, self.start_time = 0, None
        self.fifo, self.partial = [], []  # packets to send: (tick, samples, flags). Samples of the one that isn't full yet
        self.partial_tick = 0
        self.lo, self.mixer, self.tuned = 0, 0, []  # transmit frequencies, and (tick, frequency) after each change
        self.lock, self.n_late = threading.Lock(), 0

    def _log(self, name, direction):
        self.calls.append((name, direction))

    def hasHardwareTime(self): return True
    def getHardwareKey(self): return "LimeSDR-Mini_v2"
    def getSampleRate(self, direction, channel): return RATE - 0.01  # not the one that the driver uses for its time
    def setSampleRate(self, direction, channel, rate): self._log("rate", direction)
    def setAntenna(self, direction, channel, name): self._log("antenna", direction)
    def setBandwidth(self, direction, channel, bandwidth): self._log("bandwidth", direction)
    def listFrequencies(self, direction, channel): return ["RF", "BB"]
    def getFrequencyRange(self, direction, channel, name): return [Range(-16e6, 16e6)]
    def setGain(self, direction, channel, gain): self._log("gain", direction)
    def getStreamMTU(self, stream): return 2 * PACKET
    def deactivateStream(self, stream): self._log("deactivate", stream)
    def closeStream(self, stream): self._log("close", stream)

    def setFrequency(self, direction, channel, *name_and_freq):
        *name, freq = name_and_freq
        self._log("mixer" if name else "freq", direction)
        if direction == TX:
            self.lo, self.mixer = (self.lo, freq) if name else (freq, self.mixer)
            self.tuned.append((self.tick() if self.start_time else 0, self.lo + self.mixer))

    def setupStream(self, direction, sample_format, channels):
        self._log("setup", direction)
        return direction

    def activateStream(self, stream):
        self._log("activate", stream)
        if stream == RX:
            self.next_packet, self.start_time = 0, time.monotonic()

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
        """[(first tick, samples)] of everything that was sent without a break, as the radio itself would receive it"""
        bursts = []
        for tick, samples, _ in self.fifo:
            tick += DELAY + tick % 2
            if bursts and bursts[-1][0] + len(bursts[-1][1]) == tick:
                bursts[-1][1].extend(samples)
            else:
                bursts.append((tick, list(samples)))
        # without a zero in front
        return [(tick + (samples[0] == 0), np.array(samples[int(samples[0] == 0):])) for tick, samples in bursts]

    def frequencies(self):
        """One for each burst in sent(). None if it changed during the burst"""
        found = []
        for tick, samples in self.sent():
            end = tick + len(samples)
            changes = [i for i, (changed, _) in enumerate(self.tuned) if changed < end]
            found.append(self.tuned[changes[-1]][1] if self.tuned[changes[-1]][0] < tick - DELAY else None)
        return found


def make_tag(offset, key, value):
    tag = gr.tag_t()
    tag.offset, tag.key, tag.value = offset, pmt.intern(key), value
    return tag


def time_value(ticks):
    return pmt.make_tuple(pmt.from_uint64(int(ticks // RATE)), pmt.from_double(ticks % RATE / RATE))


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

    def send(self, payload, **info):
        self.message_port_pub(pmt.intern("out"), pmt.cons(pmt.to_pmt(info), pmt.init_u8vector(len(payload), list(payload))))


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
        """Input with bursts (time in ticks or None, length, frequency if any) and some samples in between"""
        samples, tags, expected, rng = [], [], [], np.random.default_rng(1)
        for start, length, *freq in bursts:
            samples.append(np.full(700, 0.5))
            offset = sum(map(len, samples))
            tags.append(make_tag(offset, "frame_len", pmt.from_long(length)))
            if start is not None:
                tags.append(make_tag(offset, "tx_time", time_value(start)))
            if freq:
                tags.append(make_tag(offset, "tx_freq", pmt.from_double(freq[0])))
            samples.append((rng.uniform(0.1, 0.7, length) + 1j * rng.uniform(-0.7, 0.7, length)).astype(np.complex64))
            expected.append(samples[-1])
        samples.append(np.full(700, 0.5))
        return np.concatenate(samples).astype(np.complex64), tags, expected

    def test_003_bursts_at_their_time(self):
        """Every burst is sent complete and starts at its time, rounded to a sample."""
        starts = [200000, 230000.4, 262040, 400000.5, 450001]  # the third one follows the second one directly, the last one is odd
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

    def test_007_frequency_of_each_burst(self):
        """The radio is tuned after the end of a burst and before the next one, and the receiver isn't touched."""
        bursts = [(100000, 30000, 924e6), (150000, 20000), (200000, 3000, 927.5e6), (203000, 3000, 927.5e6), (206000, 3000, 923e6),
                  (240000, 3000, 990e6), (270000, 3000, 923e6), (None, 3000, 925e6), (None, 3000, 924e6)]
        samples, tags, expected = self._bursts(bursts)
        for has_mixer in True, False:
            with self.subTest(has_mixer=has_mixer):
                device = SimulatedLime()
                if not has_mixer:
                    device.listFrequencies = lambda direction, channel: ["RF"]
                    tune = device.setFrequency

                    def limited(direction, channel, freq):
                        if freq > 950e6:
                            raise RuntimeError("out of range")
                        tune(direction, channel, freq)
                    device.setFrequency = limited
                _, _, reports = self._run(device, 0.6, samples, tags, tx_freq=925e6, rx_freq=903e6)
                reports.sort(key=lambda report: report["tx_time"])  # those of bursts that are left out come first
                # The fifth one is on another frequency directly after the fourth one, so there is no time to tune.
                self.assertEqual([report["result"] for report in reports], ["sent"] * 4 + ["late", "frequency"] + ["sent"] * 3)
                sent = device.sent()
                self.assertEqual([tick for tick, _ in sent][:4], [100000, 150000, 200000, 270000])
                expected_bursts = expected[:2] + [np.concatenate(expected[2:4])] + expected[6:]
                self.assertEqual(len(sent), len(expected_bursts))
                for (_, burst), samples_ in zip(sent, expected_bursts):
                    np.testing.assert_array_equal(burst.astype(np.complex64), samples_)
                self.assertEqual(device.frequencies(), [924e6, 925e6, 927.5e6, 923e6, 925e6, 924e6])
                n_oscillator = [call for call in device.calls if call[0] == "freq"].count(("freq", TX))
                self.assertEqual(n_oscillator == 1, has_mixer)
                self.assertEqual(device.calls.count(("freq", RX)), 1)

    def test_008_answer_to_a_frame(self):
        """The complete way of a gateway: a frame is received after lost samples, and two answers with other settings follow,
        0.5 s and 0.7 s after its end."""
        sf, bw = 7, 125000
        frame, downlink = self._lora_frame(b"an uplink", sf, bw), bytes(range(250, 256)) + bytes(5)
        answers = [(0.5, dict(sf=9, bw=500000, center_freq=923.9e6)), (0.7, dict(sf=10, bw=500000, center_freq=923.3e6))]
        start = 150000
        rng = np.random.default_rng(1)
        air = 0.01 * (rng.standard_normal(2 * RATE) + 1j * rng.standard_normal(2 * RATE)).astype(np.complex64)
        air[start:start + len(frame)] += 0.1 * frame
        device = SimulatedLime(air, range(40, 57))

        tb = gr.top_block()
        radio = lora_sdr.lora_sdr_soapy_radio(device=device, samp_rate=RATE, transmit=True, tx_freq=925.4e6)
        receiver = lora_sdr.lora_sdr_lora_rx_multi_sf(bw=bw, samp_rate=RATE, sfs=(7, 8), print_rx=False)
        transmitter = lora_sdr.frame_tx(samp_rate=RATE, has_crc=False, invert_iq=True)
        reports, end_times = blocks.message_debug(), []

        def answer(pdu):
            info = pmt.to_python(pmt.car(pdu))
            seconds, fraction = info["end_time"]
            end_times.append(seconds + fraction)
            for delay, settings in answers:
                gateway.send(downlink, tx_time=(seconds, fraction + delay), **settings)
        gateway = Gateway(answer)
        tb.connect(radio, receiver)
        tb.connect(transmitter, radio)
        tb.msg_connect((receiver, "pdu"), (gateway, "in"))
        tb.msg_connect((gateway, "out"), (transmitter, "in"))
        tb.msg_connect((radio, "tx_status"), (reports, "store"))
        tb.start()
        deadline = time.monotonic() + 5
        while reports.num_messages() < len(answers) and time.monotonic() < deadline:
            time.sleep(0.05)
        tb.stop()
        tb.wait()
        end = start + len(frame)
        self.assertEqual(len(end_times), 1)
        self.assertAlmostEqual(end_times[0] * RATE, end, delta=2)
        self.assertEqual([pmt.to_python(reports.get_message(i))["result"] for i in range(reports.num_messages())], ["sent"] * 2)
        self.assertEqual(device.frequencies(), [settings["center_freq"] for _, settings in answers])
        for (tick, burst), (delay, settings) in zip(device.sent(), answers):
            self.assertAlmostEqual(tick, end + delay * RATE, delta=3)
            np.testing.assert_allclose(burst, self._lora_frame(downlink, settings["sf"], settings["bw"], invert_iq=True, has_crc=False), atol=1e-3)

    def test_009_radio_stops(self):
        """The flowgraph can be stopped when the radio doesn't work any more, even if a burst waits for the end of the one before"""
        device = SimulatedLime()
        tb, gateway = gr.top_block(), Gateway()
        radio = lora_sdr.lora_sdr_soapy_radio(device=device, samp_rate=RATE, transmit=True, tx_freq=925e6)
        transmitter = lora_sdr.frame_tx(samp_rate=RATE)
        tb.connect(transmitter, radio, blocks.null_sink(gr.sizeof_gr_complex))
        tb.msg_connect((gateway, "out"), (transmitter, "in"))
        tb.start()
        time.sleep(0.1)
        for number in range(2):
            gateway.send(b"frame", center_freq=924e6 + 1e6 * number, tx_time=(0, 0.2 + 0.1 * number))
        time.sleep(0.05)
        tick, stopped = device.tick, device.tick()
        device.tick = lambda: stopped

        def stop():
            tb.stop()
            tb.wait()
        thread = threading.Thread(target=stop)
        thread.start()
        thread.join(5)
        in_time = not thread.is_alive()
        device.tick = tick  # to end the test in any case
        thread.join()
        self.assertTrue(in_time)
        radio.close()
        self.assertEqual([call for call in device.calls if call[0] == "close"], [("close", RX), ("close", TX)])

    def test_010_small_buffer(self):
        """The source goes on directly after an overflow. Otherwise, a buffer for only 50 ms would run over again and again."""
        device, overflows = SimulatedLime(np.arange(1, 2 * RATE + 1).astype(np.complex64)), []
        read = device.readStream

        def limited_read(stream, buffers, n, flags=0, timeoutUs=100000):
            wanted = device.tick() > 200000 and not any(overflows)
            if wanted and timeoutUs < 100000:
                return Result(TIMEOUT)  # The source gives out what it has. So the overflow comes with the first read of the next call.
            if wanted or device.tick() - device.next_packet * PACKET > 50000:
                overflows.append(wanted)
                device.next_packet = device.tick() // PACKET
                return Result(OVERFLOW)
            return read(stream, buffers, n, flags, timeoutUs)
        device.readStream = limited_read
        samples, times, _ = self._run(device, 1)
        self.assertTrue(any(overflows))
        self.assertLess(len(overflows), 4)
        self.assertGreater(len(samples), 0.8 * RATE)
        for offset, tick in times.items():
            self.assertEqual(samples[offset].real - 1, tick)

    def _lora_frame(self, payload, sf, bw, **kind):
        transmitter = lora_sdr.lora_sdr_lora_tx(bw=bw, samp_rate=RATE, sf=sf, frame_zero_padd=0, **kind)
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
