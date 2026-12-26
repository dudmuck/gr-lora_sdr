#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Reception of several spreading factors with one block, and the PDUs that tell which one a frame had."""

import time

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_long_interleaving import LoraTestCase, _Burst, frame_info_tag, lora_sdr

BW = 125000
SAMP_RATE = 2 * BW
SFS = range(5, 13)


class qa_multi_sf(LoraTestCase):

    def _frame(self, payload, sf, cr=1, **kwargs):
        tx = lora_sdr.lora_sdr_lora_tx(bw=BW, cr=cr, samp_rate=SAMP_RATE, sf=sf, frame_zero_padd=0,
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

    def _receive_multi(self, samples, n_frames, snr=20, tags=(), **kwargs):
        """[(sf, cr, crc_valid, payload)] of the PDUs, and the payloads of the other message port"""
        rng = np.random.default_rng(1)
        samples = np.concatenate((samples, np.zeros(10 * SAMP_RATE // BW << 12)))
        noise = rng.standard_normal(len(samples)) + 1j * rng.standard_normal(len(samples))
        samples = samples + noise * np.sqrt(0.5 * 10 ** (-snr / 10))
        source = blocks.vector_source_c(samples.astype(np.complex64), False, 1, tags)
        rx = lora_sdr.lora_sdr_lora_rx_multi_sf(bw=BW, samp_rate=SAMP_RATE, print_rx=False, **kwargs)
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
        frames = []
        for i in range(pdus.num_messages()):
            info = pmt.to_python(pmt.car(pdus.get_message(i)))
            payload = bytes(pmt.u8vector_elements(pmt.cdr(pdus.get_message(i)))).decode(errors="replace")
            self.assertEqual(info["pay_len"], len(payload))
            frames.append((info["sf"], info["cr"], info.get("crc_valid"), payload))
        return frames, [pmt.symbol_to_string(payloads.get_message(i)) for i in range(payloads.num_messages())]

    def test_001_one_after_another(self):
        gap, samples, expected = np.zeros(3000), [np.zeros(12345)], []
        for i, sf in enumerate((12, 5, 9, 7, 6, 11, 8, 10, 5, 7)):
            frame = (sf, 1 + i % 7, True, f"frame {i} with SF{sf}")
            samples += [self._frame(frame[3], sf, cr=frame[1]), gap]
            expected.append(frame)
        frames, payloads = self._receive_multi(np.concatenate(samples), len(expected))
        self.assertEqual(sorted(frames), sorted(expected))
        self.assertEqual(sorted(payloads), sorted(frame[3] for frame in expected))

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

    def test_004_pdu_with_wrong_crc(self):
        for crc, valid in (("cdab", True), ("cdaa", False)):
            with self.subTest(valid=valid):
                source = blocks.vector_source_b(list(bytes.fromhex("abcd" + crc)), False, 1,
                                                [frame_info_tag(0, sf=8, cr=2, pay_len=2, crc=1)])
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
                                 dict(sf=8, cr=2, pay_len=2, crc=1, crc_valid=valid))
                self.assertEqual(pmt.u8vector_elements(pmt.cdr(pdus.get_message(0))), [0xAB, 0xCD])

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
        for sf in sfs:
            with self.subTest(sf=sf):
                tag = gr.tag_t()
                tag.key, tag.value = pmt.intern("new_frame"), pmt.to_pmt({"sf": sf})
                frames, _ = self._receive_multi(np.concatenate(samples), len(sfs), sfs=sfs, tags=[tag])
                self.assertEqual(sorted(frames), [(sf, 1, True, f"with SF{sf}") for sf in sfs])


if __name__ == "__main__":
    gr_unittest.run(qa_multi_sf)
