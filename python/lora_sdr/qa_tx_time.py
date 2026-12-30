#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""PDUs as input of the transmitter: any bytes as payload, and the time for the first sample of the frame."""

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

BW = 125000


def make_pdu(payload, tx_time=None):
    info = pmt.make_dict() if tx_time is None else pmt.to_pmt({"tx_time": tx_time})
    return pmt.cons(info, pmt.init_u8vector(len(payload), list(payload)))


class Messages(gr.basic_block):
    """Publishes the messages when the flowgraph starts."""

    def __init__(self, messages):
        gr.basic_block.__init__(self, "messages", None, None)
        self.messages = messages
        self.message_port_register_out(pmt.intern("out"))

    def start(self):
        for message in self.messages:
            self.message_port_pub(pmt.intern("out"), message)
        return True


class qa_tx_time(gr_unittest.TestCase):

    def _send(self, messages, n_frames, sf=7, legacy_sf56=False, pay_len=255, **kind):
        """The samples from lora_tx, their tags {key: {offset: value}} and the payloads that lora_rx gets from them"""
        kind = {"cr": 1, "has_crc": True, "impl_head": False, "ldro_mode": 0, **kind}
        tb, source, sink, pdus = gr.top_block(), Messages(messages), blocks.vector_sink_c(), blocks.message_debug()
        tx = lora_sdr.lora_sdr_lora_tx(bw=BW, samp_rate=BW, sf=sf, frame_zero_padd=10 << sf, legacy_sf56=legacy_sf56, **kind)
        tx.lora_sdr_modulate_0.set_min_output_buffer(4 << sf)
        rx = lora_sdr.lora_sdr_lora_rx(bw=BW, samp_rate=BW, sf=sf, pay_len=pay_len, legacy_sf56=legacy_sf56,
                                       print_rx=[False, False], **kind)
        tb.msg_connect((source, "out"), (tx, "in"))
        tb.connect(tx, sink)
        tb.connect(tx, rx, blocks.null_sink(gr.sizeof_char))
        tb.msg_connect((rx, "pdu"), (pdus, "store"))
        tb.start()
        n, deadline = -1, time.monotonic() + 10
        while time.monotonic() < deadline and (pdus.num_messages() < n_frames or n != sink.nitems_read(0)):
            n = sink.nitems_read(0)
            time.sleep(0.05)
        tb.stop()
        tb.wait()
        tags = {"frame_len": {}, "tx_time": {}}
        for tag in sink.tags():
            tags.setdefault(pmt.symbol_to_string(tag.key), {})[tag.offset] = tag.value
        payloads = [bytes(pmt.u8vector_elements(pmt.cdr(pdus.get_message(i)))) for i in range(pdus.num_messages())]
        return np.array(sink.data(), np.complex64), tags, payloads

    def test_001_time_of_each_frame(self):
        """The first sample of a frame has its time, also with several frames in the queue and some without a time."""
        times = [None, (3, 0.25), (4, 0.999999), None, None, (2 ** 33, 0.0), (7, 0.5)]
        for sf, cr, impl_head, has_crc, ldro_mode, legacy_sf56 in (
                (7, 1, False, True, 0, False), (8, 4, True, False, 1, False), (7, 5, False, True, 0, False),
                (8, 7, True, True, 0, False), (5, 2, False, True, 0, False), (6, 3, True, True, 0, True)):
            kind = dict(sf=sf, cr=cr, impl_head=impl_head, has_crc=has_crc, ldro_mode=ldro_mode, legacy_sf56=legacy_sf56)
            with self.subTest(**kind):
                payloads = [bytes((40 * i + j) % 256 for j in range(12)) for i in range(len(times))]
                samples, tags, received = self._send([make_pdu(*x) for x in zip(payloads, times)], len(times), pay_len=12, **kind)
                self.assertEqual(received, payloads)
                starts = sorted(tags["frame_len"])
                self.assertEqual(len(starts), len(times))
                # one frame directly after the other
                ends = [start + pmt.to_long(tags["frame_len"][start]) for start in starts]
                self.assertEqual(starts, [0] + ends[:-1])
                self.assertEqual(ends[-1], len(samples))
                self.assertEqual({start: pmt.to_python(value) for start, value in tags["tx_time"].items()},
                                 {start: value for start, value in zip(starts, times) if value is not None})
                for value in tags["tx_time"].values():  # the types that UHD wants
                    self.assertTrue(pmt.is_uint64(pmt.tuple_ref(value, 0)) and pmt.is_real(pmt.tuple_ref(value, 1)))

    def test_002_any_bytes(self):
        payload = bytes(range(255))
        _, _, received = self._send([make_pdu(payload), make_pdu(bytes(3)), make_pdu(b"\xff")], 3)
        self.assertEqual(received, [payload, bytes(3), b"\xff"])

    def test_003_same_frame_as_from_a_string(self):
        text = "a message string"
        samples, tags, received = self._send([pmt.intern(text), make_pdu(text.encode()), make_pdu(text.encode(), (1, 0.5))], 3)
        self.assertEqual(received, [text.encode()] * 3)
        frames = samples.reshape(3, -1)
        np.testing.assert_array_equal(frames[1], frames[0])
        np.testing.assert_array_equal(frames[2], frames[0])
        self.assertEqual(list(tags["tx_time"]), [2 * frames.shape[1]])

    def test_004_wrong_messages(self):
        """A frame with a wrong time isn't sent, because it would come at any time. The next ones aren't disturbed."""
        wrong = [make_pdu(b"wrong", tx_time) for tx_time in (1.5, (1,), (-1, 0.5), (1.5, 0.5), (1, "a"), (1, 0.5, 0), "now")]
        wrong += [make_pdu(b""), make_pdu(b"", (1, 0.5)), make_pdu(bytes(256))]
        _, tags, received = self._send(wrong + [make_pdu(b"right", (1, 0)), make_pdu(b"right, too")] + wrong, 2)
        self.assertEqual(received, [b"right", b"right, too"])
        self.assertEqual({start: pmt.to_python(value) for start, value in tags["tx_time"].items()}, {0: (1, 0.0)})

    def test_005_whitening_of_hex_strings(self):
        """In a PDU, the payload always consists of bytes."""
        outputs = []
        for is_hex, message in (True, pmt.intern("00a5ff10")), (True, make_pdu(b"\x00\xa5\xff\x10")), (False, make_pdu(b"\x00\xa5\xff\x10")):
            tb, sink = gr.top_block(), blocks.vector_sink_b()
            source, whitening = Messages([message]), lora_sdr.whitening(is_hex, False, ",", "packet_len")
            tb.msg_connect((source, "out"), (whitening, "msg"))
            tb.connect(whitening, sink)
            tb.start()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and sink.nitems_read(0) < 8:
                time.sleep(0.02)
            tb.stop()
            tb.wait()
            outputs.append(sink.data())
        self.assertEqual(len(outputs[0]), 8)
        self.assertEqual(outputs[1:], outputs[:1] * 2)


if __name__ == "__main__":
    gr_unittest.run(qa_tx_time)
