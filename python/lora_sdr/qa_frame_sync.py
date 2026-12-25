#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Carrier frequency offset estimated by frame_sync, from which it also takes the clock offset."""

import time

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_long_interleaving import LoraTestCase, _Burst, lora_sdr

BW = 812500
OS = 4      # samples per chip at the receiver
STEPS = 8   # time offsets per receiver sample


class qa_frame_sync(LoraTestCase):

    def _frame(self, payload, sf):
        """One frame with OS * STEPS samples per chip."""
        samp_rate = OS * STEPS * BW
        tx = lora_sdr.lora_sdr_lora_tx(bw=BW, cr=1, has_crc=True, impl_head=False, samp_rate=samp_rate, sf=sf,
                                       ldro_mode=0, frame_zero_padd=64)
        tx.lora_sdr_modulate_0.set_min_output_buffer(4 * (OS * STEPS << sf))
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

    def _check_offsets(self, invert_iq):
        """The estimate doesn't depend on the time offset. One bin at SF5 and 812.5 kHz is 28 ppm of clock offset at
        915 MHz, which is too much for the end of a long frame."""
        sf, center_freq, payload = 5, 915000000, "LoRa! " * 42
        frame = self._frame(payload, sf)
        for cfo in (-0.25, 0, 0.6):  # in bins, before mirroring
            # The sender derives both frequencies from one crystal. Mirroring the spectrum changes the sign of the
            # carrier offset only.
            ppm = cfo * BW / (1 << sf) / center_freq * (-1 if invert_iq else 1)
            t = np.arange(int(len(frame) / STEPS / (1 + ppm)) - 2)
            for offset in range(0, OS * STEPS, 2):
                with self.subTest(cfo=cfo, offset=offset / (OS * STEPS)):
                    samples = np.interp(t * (1 + ppm) * STEPS + offset, np.arange(len(frame)), frame)
                    samples *= np.exp(2j * np.pi * cfo / (OS << sf) * t)
                    if invert_iq:
                        samples = samples.conj()
                    pad = np.zeros(20 * OS << sf)
                    src = blocks.vector_source_c(np.concatenate((pad, samples, pad)).astype(np.complex64).tolist(), False)
                    rx = lora_sdr.lora_sdr_lora_rx(center_freq=center_freq, bw=BW, cr=1, has_crc=True, impl_head=False,
                                                   samp_rate=OS * BW, sf=sf, ldro_mode=0, print_rx=[False, False],
                                                   invert_iq=invert_iq)
                    sink, symbols = blocks.vector_sink_b(), blocks.vector_sink_c()
                    rx.connect(rx.lora_sdr_frame_sync_0, symbols)
                    tb = gr.top_block()
                    tb.connect(src, rx, sink)
                    tb.run()
                    info = [pmt.to_python(tag.value) for tag in symbols.tags()
                            if pmt.symbol_to_string(tag.key) == "frame_info"]
                    self.assertAlmostEqual(info[0]["cfo_int"] + info[0]["cfo_frac"], cfo, delta=0.1)
                    self.assertEqual(bytes(sink.data()).decode(errors="replace"), payload)

    def test_001_carrier_and_time_offsets(self):
        self._check_offsets(False)

    def test_002_carrier_and_time_offsets_inverted_iq(self):
        self._check_offsets(True)


if __name__ == "__main__":
    gr_unittest.run(qa_frame_sync)
