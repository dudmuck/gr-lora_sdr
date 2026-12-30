#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Reception of several spreading factors with one block, and the PDUs that tell which one a frame had."""

import collections
import contextlib
import io
import threading
import time

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_long_interleaving import LoraTestCase, _Burst, frame_info_tag, lora_sdr

BW = 125000
SAMP_RATE = 2 * BW
SFS = range(5, 13)


class qa_multi_sf(LoraTestCase):

    def _frame(self, payload, sf, cr=1, samp_rate=SAMP_RATE, **kwargs):
        tx = lora_sdr.lora_sdr_lora_tx(bw=BW, cr=cr, samp_rate=samp_rate, sf=sf, frame_zero_padd=0,
                                       **{"has_crc": True, "impl_head": False, **kwargs})
        burst, sink = _Burst([payload]), blocks.vector_sink_c()
        tb = gr.top_block()
        tb.msg_connect((burst, "out"), (tx, "in"))
        tb.connect(tx, sink)
        tb.start()
        n, deadline = -1, time.time() + 10
        while time.time() < deadline and (n <= 0 or n != sink.nitems_read(0)):
            n = sink.nitems_read(0)
            time.sleep(0.1)
        tb.stop()
        tb.wait()
        return np.array(sink.data(), np.complex64)

    def _receive_multi(self, samples, n_frames, snr=20, tags=(), samp_rate=SAMP_RATE, **kwargs):
        """[(sf, cr, crc_valid, payload)] of the PDUs, and the messages of the other port. The numbers of corrected
        frames are in n_corrected."""
        rng = np.random.default_rng(1)
        samples = np.concatenate((samples, np.zeros(10 * samp_rate // BW << 12)))
        noise = rng.standard_normal(len(samples)) + 1j * rng.standard_normal(len(samples))
        samples = samples + noise * np.sqrt(0.5 * 10 ** (-snr / 10))
        source = blocks.vector_source_c(samples.astype(np.complex64), False, 1, tags)
        rx = lora_sdr.lora_sdr_lora_rx_multi_sf(bw=BW, samp_rate=samp_rate, print_rx=False, **kwargs)
        pdus, payloads = blocks.message_debug(), blocks.message_debug()
        tb = gr.top_block()
        tb.connect(source, rx)
        tb.msg_connect((rx, "pdu"), (pdus, "store"))
        tb.msg_connect((rx, "out"), (payloads, "store"))
        tb.start()
        deadline = time.time() + 20
        while time.time() < deadline and (min(pdus.num_messages(), payloads.num_messages()) < n_frames or
                                          source.nitems_written(0) < len(samples)):
            time.sleep(0.02)
        tb.stop()
        tb.wait()
        frames, self.n_corrected = [], collections.Counter()
        for i in range(pdus.num_messages()):
            info = pmt.to_python(pmt.car(pdus.get_message(i)))
            payload = bytes(pmt.u8vector_elements(pmt.cdr(pdus.get_message(i))))
            self.assertEqual(info["pay_len"], len(payload))
            frames.append((info["sf"], info["cr"], info.get("crc_valid"), payload.decode(errors="replace")))
            self.assertEqual("crc_corrected" in info, "crc_valid" in info)
            if info.get("crc_corrected"):
                self.assertTrue(info["crc_valid"])
                self.n_corrected[info["sf"]] += 1
        return frames, [payloads.get_message(i) for i in range(payloads.num_messages())]

    def test_001_one_after_another(self):
        gap, samples, expected = np.zeros(3000), [np.zeros(12345)], []
        for i, sf in enumerate((12, 5, 9, 7, 6, 11, 8, 10, 5, 7)):
            frame = (sf, 1 + i % 7, True, f"frame {i} with SF{sf}")
            samples += [self._frame(frame[3], sf, cr=frame[1]), gap]
            expected.append(frame)
        frames, payloads = self._receive_multi(np.concatenate(samples), len(expected))
        self.assertEqual(sorted(frames), sorted(expected))
        self.assertEqual(sorted(map(pmt.symbol_to_string, payloads)), sorted(frame[3] for frame in expected))

    def test_002_overlapping(self):
        """The frames of all other spreading factors arrive during the one with the slowest."""
        samples = np.concatenate((np.zeros(5000), self._frame("the slow one", 12)))
        expected, start = [(12, 1, True, "the slow one")], 20000
        for sf in (7, 11, 5, 10, 6, 9, 8, 7):
            frame = self._frame(f"SF{sf} at {start}", sf)
            self.assertLess(start + len(frame), len(samples))
            samples[start:start + len(frame)] += frame
            expected.append((sf, 1, True, f"SF{sf} at {start}"))
            start += len(frame) + 1000
            if sf in (11, 10):  # these are long: the next ones overlap with them too
                start -= len(frame) // 2
        frames, _ = self._receive_multi(samples, len(expected))
        self.assertEqual(sorted(frames), sorted(expected))

    def test_003_implicit_header_without_crc(self):
        sfs = (7, 9)
        samples = [np.zeros(1000)]
        for sf in (9, 8, 7):  # there is no receiver for SF8
            samples += [self._frame(f"implicit SF{sf}", sf, cr=3, impl_head=True, has_crc=False), np.zeros(3000)]
        frames, _ = self._receive_multi(np.concatenate(samples), len(sfs), sfs=sfs, cr=3, impl_head=True, has_crc=False,
                                        pay_len=12)
        self.assertEqual(sorted(frames), [(sf, 3, None, f"implicit SF{sf}") for sf in sfs])

    def test_004_pdu_with_wrong_or_corrected_crc(self):
        for crc, valid, corrected, printed in (("cdab", True, False, "CRC valid"), ("cdaa", False, False, "CRC invalid"),
                                               ("cdab", True, True, "CRC valid (second decoding attempt)")):
            with self.subTest(valid=valid, corrected=corrected):
                tags = [frame_info_tag(0, sf=8, cr=2, pay_len=2, crc=1)]
                if corrected:
                    tags.append(gr.tag_utils.python_to_tag((1, pmt.intern("crc_corrected"), pmt.PMT_T)))
                source = blocks.vector_source_b(list(bytes.fromhex("abcd" + crc)), False, 1, tags)
                crc_verif, pdus, tb = lora_sdr.crc_verif(0, False), blocks.message_debug(), gr.top_block()
                tb.connect(source, crc_verif)
                tb.msg_connect((crc_verif, "pdu"), (pdus, "store"))
                tb.start()
                deadline = time.time() + 5
                while not pdus.num_messages() and time.time() < deadline:
                    time.sleep(0.01)
                tb.stop()
                tb.wait()
                self.assertEqual(pmt.to_python(pmt.car(pdus.get_message(0))),
                                 dict(sf=8, cr=2, pay_len=2, crc=1, crc_valid=valid, crc_corrected=corrected))
                self.assertEqual(pmt.u8vector_elements(pmt.cdr(pdus.get_message(0))), [0xAB, 0xCD])
                rx = lora_sdr.lora_sdr_lora_rx_multi_sf(sfs=(8,), print_rx=True)
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    rx.printer._print(pdus.get_message(0))
                self.assertEqual(output.getvalue(), f"SF8, CR 4/6, {printed}: {bytes([0xAB, 0xCD])}\n")

    def test_005_spreading_factor_list(self):
        for sfs in ((), (7, 7), (4, 7), (12, 13)):
            with self.subTest(sfs=sfs):
                self.assertRaises(ValueError, lora_sdr.lora_sdr_lora_rx_multi_sf, sfs=sfs)

    def test_006_tag_with_spreading_factor(self):
        """Every receiver keeps its spreading factor when there is a new_frame tag for frame_sync in the input."""
        sfs = (5, 7)
        samples = [np.zeros(3000)]
        for sf in sfs:
            samples += [self._frame(f"with SF{sf}", sf), np.zeros(3000)]
        for sf, channel_filter in ((5, True), (7, True), (5, False), (7, False)):
            with self.subTest(sf=sf, channel_filter=channel_filter):
                tag = gr.tag_t()
                tag.key, tag.value = pmt.intern("new_frame"), pmt.to_pmt({"sf": sf})
                frames, _ = self._receive_multi(np.concatenate(samples), len(sfs), sfs=sfs, tags=[tag],
                                                channel_filter=channel_filter)
                self.assertEqual(sorted(frames), [(sf, 1, True, f"with SF{sf}") for sf in sfs])

    def test_007_channel_filter_noise(self):
        """Without a filter, the noise in the whole sampled band counts, here 4 times the bandwidth."""
        samp_rate, sfs = 4 * BW, (7, 8)
        samples, expected = [np.zeros(3000)], []
        for i in range(5):
            for sf, amplitude in ((7, 10 ** (2.7 / 20)), (8, 1)):
                expected.append((sf, 1, True, f"frame {i} with SF{sf}"))
                samples += [amplitude * self._frame(expected[-1][3], sf, samp_rate=samp_rate), np.zeros(3000)]
        for channel_filter in (False, True):
            with self.subTest(channel_filter=channel_filter):
                # -10 dB in the channel for SF8, 3 dB from the limits with and without a filter
                frames, _ = self._receive_multi(np.concatenate(samples), len(expected) if channel_filter else 0,
                                                snr=-16, samp_rate=samp_rate, sfs=sfs, soft_decoding=True,
                                                channel_filter=channel_filter)
                received = sorted(set(frames) & set(expected))
                if channel_filter:
                    self.assertEqual(received, sorted(expected))
                else:
                    self.assertLess(len(received), 4)

    def test_008_channel_filter_other_channels(self):
        """Signals on other channels neither disturb the frames nor are received."""
        samp_rate, sfs = 4 * BW, (7, 9)
        wanted = [(sf, 1, True, f"wanted SF{sf}") for sf in (7, 9, 7)]
        samples = [np.zeros(3000)]
        for sf, _, _, payload in wanted:
            samples += [self._frame(payload, sf, samp_rate=samp_rate), np.zeros(3000)]
        samples = np.concatenate(samples)
        other = np.concatenate([self._frame(f"other channel {i}", 7 + 2 * (i % 2), samp_rate=samp_rate)
                                for i in range(8)])
        self.assertGreater(len(other), len(samples))
        for channel in (-200000, 200000, 2 * BW):
            shift = np.exp(2j * np.pi * channel / samp_rate * np.arange(len(samples)))
            for channel_filter in (False, True):
                with self.subTest(channel=channel, channel_filter=channel_filter):
                    frames, _ = self._receive_multi(samples + 10 * other[:len(samples)] * shift,
                                                    len(wanted) if channel_filter else 0, samp_rate=samp_rate, sfs=sfs,
                                                    channel_filter=channel_filter)
                    if channel_filter:
                        self.assertEqual(sorted(frames), sorted(wanted))
                    else:
                        self.assertNotEqual(sorted(frames), sorted(wanted))

    def test_009_channel_filter_carrier_offset(self):
        """The filter lets frames through whose carrier is off by nearly a quarter of the bandwidth."""
        samp_rate, sfs = 4 * BW, (5, 7, 10)
        expected = [(sf, 1, True, f"SF{sf} off channel") for sf in sfs]
        samples = [np.zeros(3000)]
        for sf, _, _, payload in expected:
            samples += [self._frame(payload, sf, samp_rate=samp_rate), np.zeros(3000)]
        samples = np.concatenate(samples)
        for offset in (-0.22, 0.22):
            with self.subTest(offset=offset):
                # the higher the carrier frequency, the smaller the clock offset frame_sync expects: there is none here
                shift = np.exp(2j * np.pi * offset * BW / samp_rate * np.arange(len(samples)))
                frames, _ = self._receive_multi(samples * shift, len(expected), samp_rate=samp_rate, sfs=sfs,
                                                center_freq=4000000000, channel_filter=True)
                self.assertEqual(sorted(frames), sorted(expected))

    def test_010_channel_filter_default(self):
        """The filter is on by default, but there is nothing to filter when the sampling rate is the bandwidth."""
        for samp_rate, kwargs, name in ((2 * BW, {}, "channel_filter"), (BW, {}, "tag_gate"),
                                        (2 * BW, {"channel_filter": False}, "tag_gate")):
            with self.subTest(samp_rate=samp_rate, **kwargs):
                rx = lora_sdr.lora_sdr_lora_rx_multi_sf(bw=BW, samp_rate=samp_rate, sfs=(7,), print_rx=False, **kwargs)
                self.assertEqual(rx.input_buffer.name(), name)

    def test_011_last_frame_of_a_file(self):
        """The receiver for SF5 finishes first here. A frame that another one decodes after that isn't lost."""
        samples = np.concatenate((np.zeros(3000), self._frame("the last one", 7), np.zeros(1000)))
        noise = np.random.default_rng(1).standard_normal((2, len(samples)))
        samples = samples + 0.07 * (noise[0] + 1j * noise[1])
        source = blocks.vector_source_c(samples.astype(np.complex64), False)
        rx = lora_sdr.lora_sdr_lora_rx_multi_sf(bw=BW, samp_rate=SAMP_RATE, print_rx=False, sfs=(5, 7))
        pdus, payloads = blocks.message_debug(), blocks.message_debug()
        tb = gr.top_block()
        tb.connect(source, rx)
        tb.msg_connect((rx, "pdu"), (pdus, "store"))
        tb.msg_connect((rx, "out"), (payloads, "store"))
        for n_runs in (1, 2):
            with self.subTest(n_runs=n_runs):
                source.rewind()
                tb.start()
                # Without a limit, the test would hang if the receiver didn't finish.
                waiting = threading.Thread(target=tb.wait, daemon=True)
                waiting.start()
                waiting.join(20)
                self.assertFalse(waiting.is_alive())
                self.assertEqual(pdus.num_messages(), n_runs)
                self.assertEqual(payloads.num_messages(), n_runs)
                self.assertEqual(bytes(pmt.u8vector_elements(pmt.cdr(pdus.get_message(n_runs - 1)))), b"the last one")
                self.assertEqual(pmt.symbol_to_string(payloads.get_message(n_runs - 1)), "the last one")

    def test_012_corrected_frames(self):
        """Near the sensitivity limit, the PDUs tell which frames needed the second attempt of soft decoding."""
        sfs, payload = (7, 8), "a frame with 30 bytes of data."
        samples = [np.zeros(3000)]
        for sf, amplitude, n_frames in (7, 10 ** (2.6 / 20), 60), (8, 1, 60):
            samples += n_frames * [amplitude * self._frame(payload, sf), np.zeros(3000)]
        for soft_decoding in True, False:
            with self.subTest(soft_decoding=soft_decoding):
                frames, _ = self._receive_multi(np.concatenate(samples), 0, snr=-16, sfs=sfs, soft_decoding=soft_decoding)
                self.assertEqual(set(self.n_corrected), set(sfs) if soft_decoding else set())

    def test_013_weak_frames_beside_the_channel(self):
        """After the preamble, each receiver has a filter around the carrier of its frame. With the first filter alone, a
        part of the signal is missing."""
        samp_rate, n_frames, rng = 4 * BW, 200, np.random.default_rng(1)
        samples = [np.zeros(3000)]
        frames = {sf: amplitude * self._frame(f"SF{sf} off channel", sf, samp_rate=samp_rate)
                  for sf, amplitude in ((6, 10 ** (5.5 / 20)), (8, 1))}
        for _ in range(n_frames):
            for sf, frame in frames.items():
                offset = rng.choice((-1, 1)) * rng.uniform(0.18, 0.22)
                samples += [frame * np.exp(2j * np.pi * offset * BW / samp_rate * np.arange(len(frame))),
                            np.zeros(3000 + rng.integers(1000))]
        samples = np.concatenate(samples)
        for invert_iq in False, True:
            with self.subTest(invert_iq=invert_iq):
                # as in test_009, for the clock offset
                received, _ = self._receive_multi(samples.conj() if invert_iq else samples, 0, snr=-19, samp_rate=samp_rate,
                                                  sfs=tuple(frames), soft_decoding=True, center_freq=4000000000,
                                                  invert_iq=invert_iq)
                for sf in frames: # 80 to 101 with the first filter alone
                    self.assertGreater(received.count((sf, 1, True, f"SF{sf} off channel")), 112)

    def test_014_preambles_beside_the_channel(self):
        """The receivers use the unfiltered input to find weak preambles."""
        samp_rate, n_frames, rng = 4 * BW, 300, np.random.default_rng(1)
        samples = [np.zeros(3000)]
        frames = {sf: amplitude * self._frame(f"SF{sf} off channel", sf, samp_rate=samp_rate)
                  for sf, amplitude in ((6, 10 ** (5.5 / 20)), (8, 1))}
        for _ in range(n_frames):
            for frame in frames.values():
                offset = rng.choice((-1, 1)) * rng.uniform(0.22, 0.27)
                samples += [frame * np.exp(2j * np.pi * offset * BW / samp_rate * np.arange(len(frame))),
                            np.zeros(3000 + rng.integers(1000))]
        n_right = {}
        for carrier_search in True, False:
            received, _ = self._receive_multi(np.concatenate(samples), 0, snr=-18.5, samp_rate=samp_rate, sfs=tuple(frames),
                                              soft_decoding=True, center_freq=4000000000, carrier_search=carrier_search)
            n_right[carrier_search] = [received.count((sf, 1, True, f"SF{sf} off channel")) for sf in frames]
        for sf, with_search, without in zip(frames, n_right[True], n_right[False]):
            with self.subTest(sf=sf):
                self.assertGreater(with_search, without)
        # 42 more on average. The noise changes that by about 10.
        self.assertGreaterEqual(sum(n_right[True]), sum(n_right[False]) + 15)

    def test_015_slow_frames_next_to_a_strong_channel(self):
        """What the filter leaves of a much stronger signal in the next channel isn't received as a frame. It can have the
        same spreading factor, and frames as slow as these are received far below the noise."""
        samp_rate, sf, n_frames, rng = 4 * BW, 11, 8, np.random.default_rng(1)
        expected = [(sf, 1, True, f"wanted frame {i}") for i in range(n_frames)]
        samples = [np.zeros(3000)]
        for _, _, _, payload in expected:  # with long pauses, in which a receiver could find something else
            samples += [self._frame(payload, sf, samp_rate=samp_rate), np.zeros(rng.integers(20, 80) * (4 << sf))]
        samples = np.concatenate(samples)
        other = self._frame("next channel", sf, samp_rate=samp_rate)
        other = np.concatenate((other[:np.flatnonzero(other)[-1] + 1], np.zeros(3000)))
        other = np.tile(other, len(samples) // len(other) + 2)
        for channel in -1.2, 1.2:  # in bandwidths
            with self.subTest(channel=channel):
                start = rng.integers(len(other) - len(samples))
                shift = np.exp(2j * np.pi * channel * BW / samp_rate * np.arange(len(samples)))
                # 6 dB in the channel for the wanted frames, 46 dB for the others
                frames, _ = self._receive_multi(samples + 100 * other[start:start + len(samples)] * shift, n_frames, snr=0,
                                                samp_rate=samp_rate, sfs=(sf,), soft_decoding=True)
                self.assertEqual(sorted(frames), expected)


if __name__ == "__main__":
    gr_unittest.run(qa_multi_sf)
