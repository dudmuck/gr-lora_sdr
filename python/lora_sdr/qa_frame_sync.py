#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Detection of frames by frame_sync at any time and carrier frequency offset."""

import os
import time

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

try:
    from gnuradio import lora_sdr
except ImportError:
    import sys
    dirname, filename = os.path.split(os.path.abspath(__file__))
    sys.path.append(os.path.join(dirname, "bindings"))
    from gnuradio import lora_sdr

SF = 7
BW = 125000
OS = 4      # samples per chip at the receiver
STEPS = 8   # time offsets per receiver sample
SAMPLES_PER_SYMBOL = OS << SF


class _Source(gr.basic_block):
    """Sends payloads as messages."""

    def __init__(self):
        gr.basic_block.__init__(self, "source", in_sig=None, out_sig=None)
        self.message_port_register_out(pmt.intern("out"))

    def send(self, payload):
        self.message_port_pub(pmt.intern("out"), pmt.intern(payload))


class qa_frame_sync(gr_unittest.TestCase):

    def _frame(self):
        """One frame with OS * STEPS samples per chip."""
        source, sink = _Source(), blocks.vector_sink_c()
        tx = lora_sdr.lora_sdr_lora_tx(bw=BW, cr=1, has_crc=True, impl_head=False, samp_rate=OS * STEPS * BW, sf=SF,
                                       ldro_mode=0, frame_zero_padd=64)
        tx.lora_sdr_modulate_0.set_min_output_buffer(4 * STEPS * SAMPLES_PER_SYMBOL)
        tb = gr.top_block()
        tb.msg_connect((source, "out"), (tx, "in"))
        tb.connect(tx, sink)
        tb.start()
        source.send("LoRa!")
        n, deadline = -1, time.time() + 10
        while time.time() < deadline and (n <= 0 or n != sink.nitems_read(0)):
            n = sink.nitems_read(0)
            time.sleep(0.1)
        tb.stop()
        tb.wait()
        return np.array(sink.data(), np.complex64)

    def _count_frames(self, samples, snr):
        """The number of frames that frame_sync detects."""
        rng = np.random.default_rng(1)
        noise = rng.standard_normal(len(samples)) + 1j * rng.standard_normal(len(samples))
        samples = samples + noise * np.sqrt(0.5 * 10 ** (-snr / 10))
        rx = lora_sdr.lora_sdr_lora_rx(bw=BW, cr=1, has_crc=True, impl_head=False, samp_rate=OS * BW, sf=SF, ldro_mode=0,
                                       print_rx=[False, False])
        symbols = blocks.vector_sink_c()
        rx.connect(rx.lora_sdr_frame_sync_0, symbols)
        tb = gr.top_block()
        tb.connect(blocks.vector_source_c(samples.astype(np.complex64), False), rx, blocks.null_sink(gr.sizeof_char))
        tb.run()
        info = [pmt.to_python(tag.value) for tag in symbols.tags() if pmt.symbol_to_string(tag.key) == "frame_info"]
        return sum(i["is_header"] for i in info)

    def test_001_window_in_the_middle_of_a_chirp(self):
        """The receiver starts looking for a preamble at any time. With a window that begins in the middle of a chirp and
        some fractional offsets, the two halves cancel each other in the right bin and are the highest in both next to it."""
        frame = self._frame()
        offsets = range(0, OS * STEPS, 2)
        for cfo in np.arange(-0.5, 0.5, 0.125):  # in bins
            with self.subTest(cfo=cfo):
                frames = [np.zeros(20 * SAMPLES_PER_SYMBOL + SAMPLES_PER_SYMBOL // 2)]
                for offset in offsets:
                    samples = frame[offset::STEPS]
                    samples = samples * np.exp(2j * np.pi * cfo / SAMPLES_PER_SYMBOL * np.arange(len(samples)))
                    # After a frame, the windows are a quarter of a symbol after the start of its preamble symbols.
                    symbols = len(samples) // SAMPLES_PER_SYMBOL + 20
                    pad = symbols * SAMPLES_PER_SYMBOL + 3 * SAMPLES_PER_SYMBOL // 4 - len(samples)
                    frames += [samples, np.zeros(pad)]
                self.assertEqual(self._count_frames(np.concatenate(frames), snr=10), len(offsets))


if __name__ == "__main__":
    gr_unittest.run(qa_frame_sync)
