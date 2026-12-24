#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Payload CRC, in particular of 1-byte payloads: SX1262, LR1110 and LR2021 send the payload byte followed by 0."""

import time

import pmt
from gnuradio import blocks, gr, gr_unittest

from qa_long_interleaving import LoraTestCase, _Burst, frame_info_tag, lora_sdr


class qa_crc(LoraTestCase):

    def test_001_series_of_frames(self):
        """Frames with and without errors reach crc_verif back to back, and none disturbs the next one."""
        frames = [  # payload, CRC as received (low byte first), valid
            ("0b", "0b00", True),
            ("abcd", "cdab", True),
            ("80", "8100", False),
            ("80", "8001", False),
            ("00", "0000", True),
            ("1234", "3412", True)]
        data, tags = b"", []
        for payload, crc, _ in frames:
            tags.append(frame_info_tag(len(data), crc=1, pay_len=len(payload) // 2))
            data += bytes.fromhex(payload + crc)
        tb = gr.top_block()
        crc_verif = lora_sdr.crc_verif(0, True)
        sink, crc_ok = blocks.vector_sink_b(), blocks.vector_sink_b()
        tb.connect(blocks.vector_source_b(list(data), False, 1, tags), crc_verif, sink)
        tb.connect((crc_verif, 1), crc_ok)
        tb.run()
        self.assertEqual(bytes(sink.data()).hex(), "".join(payload for payload, _, _ in frames))
        self.assertEqual([bool(v) for v in crc_ok.data()], [valid for _, _, valid in frames])
        offset, expected = 0, []
        for payload, _, valid in frames:
            expected.append((offset, valid))
            offset += len(payload) // 2
        self.assertEqual([(tag.offset, pmt.to_bool(pmt.dict_ref(tag.value, pmt.intern("crc_valid"), pmt.PMT_NIL)))
                          for tag in sink.tags()], expected)

    def test_002_encode(self):
        """The four CRC nibbles that add_crc appends, low nibble first."""
        for payload, nibbles in (("0b", [0xB, 0, 0, 0]), ("80", [0, 8, 0, 0]), ("00", [0, 0, 0, 0]), ("abcd", [0xD, 0xC, 0xB, 0xA])):
            with self.subTest(payload=payload):
                self.assertEqual(self._add_crc(payload)[-4:], nibbles)

    def test_003_loopback_one_byte(self):
        for sf, cr, impl_head in ((7, 1, False), (7, 4, True), (9, 2, False), (12, 1, True), (8, 5, False), (7, 7, True)):
            with self.subTest(sf=sf, cr=cr, impl_head=impl_head):
                self._loopback(sf=sf, cr=cr, impl_head=impl_head, has_crc=True, pay_len=1, soft_decoding=cr > 2)

    def _add_crc(self, payload):
        """Nibbles that leave add_crc for a payload given in hex."""
        n = len(payload) + 4
        burst, whitening, sink = _Burst([payload]), lora_sdr.whitening(True, False), blocks.vector_sink_b()
        tb = gr.top_block()
        tb.msg_connect((burst, "out"), (whitening, "msg"))
        tb.connect(whitening, lora_sdr.add_crc(True), sink)
        tb.start()
        deadline = time.time() + 5
        while len(sink.data()) < n and time.time() < deadline:
            time.sleep(0.01)
        tb.stop()
        tb.wait()
        return list(sink.data())


if __name__ == "__main__":
    gr_unittest.run(qa_crc)
