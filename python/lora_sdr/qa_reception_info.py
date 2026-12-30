#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""When and how a frame was received: end, time, power and SNR in the PDU."""

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_channel_filter import CENTER_FREQ, transmit
from qa_frame_sync import BW, OS, STEPS, FrameSyncTestCase, lora_sdr

PADDING = 64  # samples after each frame of FrameSyncTestCase._frame()


def time_tag(offset, seconds, fraction):
    tag = gr.tag_t()
    tag.offset, tag.key = offset, pmt.intern("rx_time")
    tag.value = pmt.make_tuple(pmt.from_uint64(seconds), pmt.from_double(fraction))
    return tag


class qa_reception_info(FrameSyncTestCase):

    def _signal(self, frames, sf, snr, amplitude=1.0, seed=1):
        """Several frames (samples, time of the first sample, carrier, inverted IQ), see transmit(), and where they end"""
        rng = np.random.default_rng(seed)
        parts, ends, n = [np.zeros(12 * OS << sf)], [], 12 * OS << sf
        for frame, start, carrier, invert_iq in frames:
            samples = transmit(np.concatenate((frame, np.zeros(20 * STEPS))), start, carrier, invert_iq)
            ends.append(n + (len(frame) - PADDING - start) / (STEPS * (1 + carrier * BW / CENTER_FREQ)))
            parts += [samples, np.zeros((10 * OS << sf) + rng.integers(OS << sf))]
            n += len(samples) + len(parts[-1])
        samples = np.concatenate(parts)
        noise = rng.standard_normal(len(samples)) + 1j * rng.standard_normal(len(samples))
        # the noise is given for the bandwidth of the signal
        return amplitude * (samples + noise * np.sqrt(0.5 * OS * 10 ** (-snr / 10))), ends

    def _pdus(self, samples, multi_sf=False, tags=(), **kwargs):
        """The dictionaries of all PDUs"""
        kwargs = {"center_freq": CENTER_FREQ, "bw": BW, "samp_rate": OS * BW, "ldro_mode": 0, "soft_decoding": True, **kwargs}
        source, pdus = blocks.vector_source_c(samples.astype(np.complex64), False, 1, tags), blocks.message_debug()
        tb = gr.top_block()
        if multi_sf:
            rx = lora_sdr.lora_sdr_lora_rx_multi_sf(print_rx=False, **kwargs)
        else:
            rx = lora_sdr.lora_sdr_lora_rx(print_rx=[False, False], **kwargs)
            tb.connect(rx, blocks.null_sink(gr.sizeof_char))
        tb.connect(source, rx)
        tb.msg_connect((rx, "pdu"), (pdus, "store"))
        tb.run()
        return [pmt.to_python(pmt.car(pdus.get_message(i))) for i in range(pdus.num_messages())]

    def test_001_end_of_a_frame(self):
        """The end of the last symbol, at any time between two samples and with any carrier. With some of them, the integer
        carrier offset is one bin wrong, and the time one chip."""
        for sf, n_frames, highest_carrier, invert_iq, channel_filter in (
                (5, 60, 0.2, False, True), (5, 60, 0.2, True, False), (7, 30, 0.2, False, False), (7, 30, 0.2, True, True),
                (10, 6, 0.05, False, True)):
            rng = np.random.default_rng(sf)
            frame = self._frame("LoRa! " * 5, sf)
            samples, ends = self._signal([(frame, rng.uniform(0, STEPS), rng.uniform(-1, 1) * highest_carrier, invert_iq)
                                          for _ in range(n_frames)], sf, snr=15)
            pdus = self._pdus(samples, sf=sf, invert_iq=invert_iq, channel_filter=channel_filter)
            with self.subTest(sf=sf, invert_iq=invert_iq, channel_filter=channel_filter):
                self.assertEqual(len(pdus), n_frames)
                np.testing.assert_allclose([pdu["end_sample"] for pdu in pdus], ends, atol=0.25 * OS, rtol=0)
                self.assertEqual({(pdu["bw"], pdu["center_freq"], pdu["sf"]) for pdu in pdus}, {(BW, CENTER_FREQ, sf)})

    def test_002_all_kinds_of_frames(self):
        """The end depends on the number of symbols."""
        for sf, payload, cr, impl_head, has_crc, ldro_mode, legacy_sf56 in (
                (7, "LoRa! LoRa!", 4, False, True, 0, False), (7, "LoRa! LoRa!", 6, False, True, 0, False),
                (8, "LoRa! LoRa!", 5, True, True, 0, False), (8, "LoRa! LoRa!", 2, True, False, 1, False),
                (9, "Lo", 1, True, False, 0, False), (6, "LoRa! LoRa!", 3, True, True, 0, True), (5, "LoRa! " * 40, 1, False, True, 0, False)):
            kind = dict(cr=cr, impl_head=impl_head, has_crc=has_crc, ldro_mode=ldro_mode, legacy_sf56=legacy_sf56)
            with self.subTest(sf=sf, length=len(payload), **kind):
                frame = self._frame(payload, sf, **kind)
                samples, ends = self._signal([(frame, 3, 0.05, False)] * 2, sf, snr=20)
                pdus = self._pdus(samples, sf=sf, pay_len=len(payload), channel_filter=True, **kind)
                np.testing.assert_allclose([pdu["end_sample"] for pdu in pdus], ends, atol=0.25 * OS, rtol=0)

    def test_003_time_from_the_tags_of_the_radio(self):
        """The time follows from the last rx_time tag. After lost samples, there is a new one."""
        sf, samp_rate = 7, OS * BW
        frame = self._frame("LoRa! " * 3, sf)
        samples, ends = self._signal([(frame, 0, 0.1, False)] * 4, sf, snr=20)
        gap = round(ends[1]) + 1000
        for multi_sf, channel_filter, os_factor in (False, True, OS), (False, False, OS), (True, True, OS), (True, False, OS), (True, True, 1):
            with self.subTest(multi_sf=multi_sf, channel_filter=channel_filter, os_factor=os_factor):
                step = OS // os_factor
                tags = [time_tag(0, 1700000000, 0.999), time_tag(gap // step, 1700000007, 0.25)]
                kwargs = dict(sfs=(sf, 9)) if multi_sf else dict(sf=sf)
                pdus = self._pdus(samples[::step], multi_sf, tags, samp_rate=samp_rate // step, channel_filter=channel_filter, **kwargs)
                self.assertEqual(len(pdus), 4)
                for i, pdu in enumerate(pdus):
                    self.assertAlmostEqual(pdu["end_sample"], ends[i] / step, delta=0.25 * os_factor)
                    seconds, fraction = pdu["end_time"]
                    self.assertTrue(0 <= fraction < 1)
                    expected = 0.999 + ends[i] / samp_rate if i < 2 else 7.25 + (ends[i] - gap // step * step) / samp_rate
                    self.assertAlmostEqual(seconds - 1700000000 + fraction, expected, delta=0.25 / BW)

    def test_004_no_time_without_a_tag(self):
        frame = self._frame("LoRa!", 7)
        samples, _ = self._signal([(frame, 0, 0, False)], 7, snr=20)
        pdus = self._pdus(samples, sf=7)
        self.assertEqual(len(pdus), 1)
        self.assertNotIn("end_time", pdus[0])

    def test_005_power_and_snr(self):
        """Power relative to an amplitude of 1, and SNR in the bandwidth of the signal."""
        for sf, snr, amplitude in (7, 15, 0.01), (7, 0, 1), (7, -6, 0.1), (9, -12, 0.5):
            rng = np.random.default_rng(sf)
            frame = self._frame("LoRa! " * 2, sf)
            for sign in -1, 1:
                samples, _ = self._signal([(frame, rng.uniform(0, STEPS), sign * rng.uniform(0.02, 0.1), False)
                                           for _ in range(12)], sf, snr, amplitude)
                pdus = self._pdus(samples, sf=sf, channel_filter=True)
                with self.subTest(sf=sf, snr=snr, sign=sign):
                    self.assertGreaterEqual(len(pdus), 11)
                    self.assertAlmostEqual(np.mean([pdu["snr"] for pdu in pdus]), snr, delta=0.8)
                    self.assertAlmostEqual(np.mean([pdu["power"] for pdu in pdus]), 20 * np.log10(amplitude), delta=0.5)
                    self.assertLess(np.std([pdu["snr"] for pdu in pdus]), 1.5)


if __name__ == "__main__":
    gr_unittest.run(qa_reception_info)
