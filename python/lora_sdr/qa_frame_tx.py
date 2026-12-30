#!/usr/bin/env python3
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Transmitter whose frames each have their own spreading factor, bandwidth, frequency and time."""

import itertools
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


def make_pdu(payload, **info):
    return pmt.cons(pmt.to_pmt(info) if info else pmt.make_dict(), pmt.init_u8vector(len(payload), list(payload)))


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


class qa_frame_tx(gr_unittest.TestCase):

    def _send(self, transmitter, messages):
        """The samples and their tags [(offset, key, value)]"""
        tb, source, sink = gr.top_block(), Messages(messages), blocks.vector_sink_c()
        tb.msg_connect((source, "out"), (transmitter, "in"))
        tb.connect(transmitter, sink)
        tb.start()
        n, deadline = -1, time.monotonic() + 10
        while time.monotonic() < deadline and (n <= 0 or n != sink.nitems_read(0)):
            n = sink.nitems_read(0)
            time.sleep(0.05)
        tb.stop()
        tb.wait()
        tags = sorted((tag.offset, pmt.symbol_to_string(tag.key), pmt.to_python(tag.value)) for tag in sink.tags())
        return np.array(sink.data(), np.complex64), tags

    def _lora_tx(self, payload, samp_rate, sf, bw, **kind):
        """The same frame from the transmitter that consists of single blocks"""
        transmitter = lora_sdr.lora_sdr_lora_tx(bw=bw, samp_rate=samp_rate, sf=sf, frame_zero_padd=0, **kind)
        transmitter.lora_sdr_modulate_0.set_min_output_buffer(4 * (samp_rate // bw << sf))
        return self._send(transmitter, [make_pdu(payload)])[0]

    def test_001_same_frames_as_lora_tx(self):
        rng = np.random.default_rng(1)
        kinds = itertools.cycle((
            dict(cr=1, has_crc=True, impl_head=False, ldro_mode=2, invert_iq=False, sync_word=[0x12]),
            dict(cr=1, has_crc=False, impl_head=False, ldro_mode=2, invert_iq=True, sync_word=[0x34]),
            dict(cr=2, has_crc=True, impl_head=True, ldro_mode=1, invert_iq=False, sync_word=[24, 80]),
            dict(cr=3, has_crc=False, impl_head=True, ldro_mode=0, invert_iq=True, sync_word=[0x12]),
            dict(cr=4, has_crc=True, impl_head=False, ldro_mode=1, invert_iq=False, sync_word=[0x34]),
            dict(cr=0, has_crc=True, impl_head=False, ldro_mode=0, invert_iq=False, sync_word=[0x12])))
        for sf, n_bytes in itertools.product(range(5, 13), (1, 2, 3, 14, 40)):
            kind, payload = next(kinds), rng.bytes(n_bytes)
            with self.subTest(sf=sf, n_bytes=n_bytes, **kind):
                samples, tags = self._send(lora_sdr.frame_tx(samp_rate=125000, sf=sf, **kind), [make_pdu(payload)])
                self.assertEqual(tags, [(0, "frame_len", len(samples))])
                np.testing.assert_allclose(samples, self._lora_tx(payload, 125000, sf, 125000, **kind), atol=2e-3)

    def test_002_settings_of_each_frame(self):
        """Frames with other settings directly one after the other, as strings and as PDUs"""
        rate, rng = 1000000, np.random.default_rng(2)
        settings = [dict(sf=12, bw=500000, center_freq=923.3e6, tx_time=(3, 0.25)), dict(sf=7), dict(bw=250000, center_freq=923300000),
                    dict(sf=5, bw=125000.0, tx_time=(2 ** 33, 0)), dict(sf=10, bw=500000, snr=3.5, cr=4), {}, dict(sf=11, tx_time=(4, 0.999999))]
        payloads = [rng.bytes(int(n)) for n in rng.integers(1, 30, len(settings))]
        messages = [make_pdu(payload, **info) for payload, info in zip(payloads, settings)] + [pmt.intern("a string")]
        samples, tags = self._send(lora_sdr.frame_tx(samp_rate=rate, sf=8, bw=125000, has_crc=False, invert_iq=True), messages)
        start, expected = 0, []
        for payload, info in zip(payloads + [b"a string"], settings + [{}]):
            frame = self._lora_tx(payload, rate, info.get("sf", 8), int(info.get("bw", 125000)), has_crc=False, invert_iq=True)
            np.testing.assert_allclose(samples[start:start + len(frame)], frame, atol=2e-3)
            expected.append((start, "frame_len", len(frame)))
            if "center_freq" in info:
                expected.append((start, "tx_freq", info["center_freq"]))
            if "tx_time" in info:
                expected.append((start, "tx_time", info["tx_time"]))
            start += len(frame)
        self.assertEqual(len(samples), start)
        self.assertEqual(tags, expected)

    def test_003_received(self):
        """Longest frame, with any bytes, through the receiver"""
        for sf, kind in (7, {}), (9, dict(has_crc=False, invert_iq=True)), (5, dict(cr=4)):
            with self.subTest(sf=sf, **kind):
                payloads = [bytes(range(255)), b"\0"]
                frames = [self._send(lora_sdr.frame_tx(samp_rate=125000, **kind), [make_pdu(p, sf=sf)])[0] for p in payloads]
                samples = np.concatenate([x for frame in frames for x in (np.zeros(40 << sf), frame)] + [np.zeros(40 << sf)])
                receiver = lora_sdr.lora_sdr_lora_rx(bw=125000, samp_rate=125000, sf=sf, print_rx=[False, False],
                                                     invert_iq=kind.get("invert_iq", False))
                tb, pdus = gr.top_block(), blocks.message_debug()
                tb.connect(blocks.vector_source_c(samples), receiver, blocks.null_sink(1))
                tb.msg_connect((receiver, "pdu"), (pdus, "store"))
                tb.start()
                deadline = time.monotonic() + 10
                while pdus.num_messages() < 2 and time.monotonic() < deadline:
                    time.sleep(0.05)
                tb.stop()
                tb.wait()
                received = [bytes(pmt.u8vector_elements(pmt.cdr(pdus.get_message(i)))) for i in range(pdus.num_messages())]
                self.assertEqual(received, payloads)

    def test_004_wrong_messages(self):
        """A frame with a wrong entry isn't sent, and the others aren't disturbed."""
        wrong = [make_pdu(b"wrong", **info) for info in (
            dict(sf=4), dict(sf=13), dict(sf=7.5), dict(sf="7"), dict(sf=-1), dict(bw=0), dict(bw=-125000), dict(bw=300000), dict(bw=2000000),
            dict(bw="wide"), dict(bw=float("nan")), dict(center_freq=-1), dict(center_freq="high"), dict(center_freq=float("inf")),
            dict(tx_time=1.5), dict(tx_time=(1,)), dict(tx_time=(-1, 0.5)), dict(tx_time=(1, "a")))]
        wrong += [make_pdu(b""), make_pdu(bytes(256)), pmt.intern(""), pmt.from_long(3), pmt.PMT_NIL]
        right = [make_pdu(b"right", sf=9, tx_time=(1, 0)), make_pdu(b"right, too")]
        block = lora_sdr.frame_tx(samp_rate=1000000)
        samples, tags = self._send(block, wrong + right[:1] + wrong + right[1:] + wrong)
        frames = [self._lora_tx(b"right", 1000000, 9, 125000), self._lora_tx(b"right, too", 1000000, 7, 125000)]
        np.testing.assert_allclose(samples, np.concatenate(frames), atol=2e-3)
        self.assertEqual(tags, [(0, "frame_len", len(frames[0])), (0, "tx_time", (1, 0.0)), (len(frames[0]), "frame_len", len(frames[1]))])

    def test_005_wrong_parameters(self):
        for wrong in (dict(sf=4), dict(sf=13), dict(bw=300000), dict(bw=0), dict(cr=5), dict(ldro_mode=3), dict(sync_word=[]), dict(sync_word=[1, 2, 3])):
            with self.subTest(**wrong), self.assertRaises(ValueError):
                lora_sdr.frame_tx(samp_rate=1000000, **wrong)


if __name__ == "__main__":
    gr_unittest.run(qa_frame_tx)
