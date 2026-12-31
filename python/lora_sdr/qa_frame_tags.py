#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Small buffers between the blocks of the receiver, so that the tags of old frames don't stay in memory."""

import ctypes
import mmap
import os
import time
import unittest

import numpy as np
import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_frame_tx import lora_sdr
from qa_multi_channel import make_frames


def frame_info(offset, **info):
    value = pmt.make_dict()
    for key, number in info.items():
        value = pmt.dict_add(value, pmt.intern(key), pmt.from_bool(number) if isinstance(number, bool) else pmt.from_long(number))
    return gr.tag_utils.python_to_tag((offset, pmt.intern("frame_info"), value))


class _SlowSink(gr.sync_block):
    """Takes only a few items at a time, and later than they come. The buffer in front of it is always nearly full."""

    def __init__(self, portion):
        gr.sync_block.__init__(self, "slow_sink", in_sig=[np.uint8], out_sig=None)
        self.set_max_noutput_items(portion)
        self.items = bytearray()

    def work(self, input_items, output_items):
        time.sleep(1e-5)
        self.items += input_items[0].tobytes()
        return len(input_items[0])


class qa_frame_tags(gr_unittest.TestCase):

    def _run(self, items, tags, block, portion):
        """Output of a block with a small buffer that is nearly full all the time"""
        block.set_max_output_buffer(4096)
        sink, tb = _SlowSink(portion), gr.top_block()
        tb.connect(blocks.vector_source_b(items, False, 1, tags), block, sink)
        tb.run()
        return bytes(sink.items)

    def test_001_dewhitening_waits_for_room(self):
        """The payload of a frame is written in portions when the output has no room for all of it."""
        pay_len, n_frames, rng = 255, 60, np.random.default_rng(1)
        nibbles = rng.integers(0, 16, (n_frames, 2 * (pay_len + 2)), np.uint8)
        tags = [frame_info(i * nibbles.shape[1], crc=1, pay_len=pay_len) for i in range(n_frames)]
        # The same frame alone, for which there is always enough room
        expected = b"".join(self._run(frame.tolist(), tags[:1], lora_sdr.dewhitening(), 100) for frame in nibbles)
        self.assertEqual(len(expected), n_frames * (pay_len + 2))
        self.assertEqual(self._run(nibbles.ravel().tolist(), tags, lora_sdr.dewhitening(), 30), expected)

    def test_002_header_decoder_waits_for_room(self):
        """The payload nibbles in the block of the header are only written when there is room for them."""
        sf, pay_len, cr, n_frames, rng = 12, 20, 1, 400, np.random.default_rng(2)
        header = [pay_len >> 4, pay_len & 15, cr << 1 | 1]
        bits = [[h >> 3 - i & 1 for i in range(4)] for h in header]
        n1, n2, n3 = bits
        c4 = n1[0] ^ n1[1] ^ n1[2] ^ n1[3]
        c3 = n1[0] ^ n2[0] ^ n2[1] ^ n2[2] ^ n3[3]
        c2 = n1[1] ^ n2[0] ^ n2[3] ^ n3[0] ^ n3[2]
        c1 = n1[2] ^ n2[1] ^ n2[3] ^ n3[1] ^ n3[2] ^ n3[3]
        c0 = n1[3] ^ n2[2] ^ n3[0] ^ n3[1] ^ n3[2] ^ n3[3]
        header += [c4, c3 << 3 | c2 << 2 | c1 << 1 | c0]
        payload = rng.integers(0, 16, (n_frames, 2 * (pay_len + 2)), np.uint8)
        in_header = sf - 2 - len(header)
        items, tags = [], []
        for nibbles in payload.tolist():
            tags.append(frame_info(len(items), is_header=True, sf=sf))
            items += header + nibbles[:in_header]
            tags.append(frame_info(len(items), is_header=False, sf=sf))
            items += nibbles[in_header:]
        block = lora_sdr.header_decoder(False, cr, pay_len, True, 2, False)
        self.assertEqual(self._run(items, tags, block, 3), payload.tobytes())

    def _receiver(self, frames, repeat, **kwargs):
        """Flowgraph, receiver and sink of the messages. The sink counts them and keeps the last ones."""
        class Counter(gr.basic_block):
            def __init__(self):
                gr.basic_block.__init__(self, "counter", None, None)
                self.n, self.last = 0, []
                self.message_port_register_in(pmt.intern("in"))
                self.set_msg_handler(pmt.intern("in"), self.count)

            def count(self, pdu):
                if pmt.to_python(pmt.car(pdu)).get("crc_valid"):
                    self.n += 1
                    self.last = self.last[-9:] + [bytes(pmt.u8vector_elements(pmt.cdr(pdu)))]
        tb, counter = gr.top_block(), Counter()
        rx = lora_sdr.lora_sdr_lora_rx(bw=500000, samp_rate=1000000, sf=7, print_rx=[False, False], **kwargs)
        tb.connect(blocks.vector_source_c(frames, repeat), rx)
        tb.msg_connect((rx, "pdu"), (counter, "in"))
        return tb, rx, counter

    def _frames(self, payloads):
        rng, gap = np.random.default_rng(3), np.zeros(4000)
        x = np.concatenate([part for frame in make_frames([(p, 7, 500000) for p in payloads], 1000000) for part in (frame, gap)])
        return (x + 0.01 * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))).astype(np.complex64)

    def test_003_buffers(self):
        """The buffers with small items have one page. The longest frames fit."""
        payloads = [bytes([i]) * 255 for i in range(5)]
        for soft_decoding in False, True:
            with self.subTest(soft_decoding=soft_decoding):
                tb, rx, counter = self._receiver(self._frames(payloads), False, soft_decoding=soft_decoding)
                tb.run()
                self.assertEqual(counter.last, payloads)
                for block in (rx.lora_sdr_hamming_dec_0, rx.lora_sdr_header_decoder_0, rx.lora_sdr_dewhitening_0):
                    self.assertEqual(block.max_output_buffer(0), mmap.ALLOCATIONGRANULARITY)

    @unittest.skipUnless(os.name == "posix" and hasattr(ctypes.CDLL(None), "mallinfo2"), "needs glibc")
    def test_004_memory(self):
        """The memory in use doesn't grow with the number of frames."""
        class Info(ctypes.Structure):
            _fields_ = [(name, ctypes.c_size_t) for name in ("arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks", "fsmblks",
                                                             "uordblks", "fordblks", "keepcost")]
        libc = ctypes.CDLL(None)
        libc.mallinfo2.restype = Info
        for soft_decoding in False, True:
            with self.subTest(soft_decoding=soft_decoding):
                tb, _, counter = self._receiver(self._frames([bytes([i]) * 20 for i in range(20)]), True, soft_decoding=soft_decoding)
                tb.start()
                used, deadline = [], time.monotonic() + 30
                for n in 500, 2000:
                    while counter.n < n and time.monotonic() < deadline:
                        time.sleep(0.01)
                    used.append(libc.mallinfo2().uordblks)
                tb.stop()
                tb.wait()
                self.assertGreaterEqual(counter.n, 2000)
                self.assertLess(used[1] - used[0], 1e6)


if __name__ == '__main__':
    gr_unittest.run(qa_frame_tags)
