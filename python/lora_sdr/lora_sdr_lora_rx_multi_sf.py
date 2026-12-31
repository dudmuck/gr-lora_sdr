#
# SPDX-License-Identifier: GPL-3.0-or-later
#

import pmt
from gnuradio import blocks, gr
from gnuradio.fft import window
from gnuradio.filter import firdes

from . import lora_sdr_python as lora_sdr
from .lora_sdr_lora_rx import lora_sdr_lora_rx

CODING_RATES = ("4/4", "4/5", "4/6", "4/7", "4/8", "4/5 LI", "4/6 LI", "4/8 LI")


class _frame_collector(gr.basic_block):
    """Passes on the messages of all receivers, until every one of them has finished.

    GNU Radio stops a block without streams as soon as one of the blocks that send it messages has finished. If the
    receivers were connected directly to such a block, it would miss the last frames of those that finish later.
    """

    def __init__(self, n_connections):
        gr.basic_block.__init__(self, "frame_collector", in_sig=None, out_sig=None)
        self.n_connections = self.n_running = n_connections
        self.message_port_register_in(pmt.intern("pdu"))
        self.set_msg_handler(pmt.intern("pdu"), self._pass_pdu)
        for port in "out", "pdu":
            self.message_port_register_out(pmt.intern(port))
        self.set_msg_handler(pmt.intern("system"), self._sender_finished)

    def start(self):
        self.n_running = self.n_connections
        return True

    def _pass_pdu(self, msg):
        self.message_port_pub(pmt.intern("pdu"), msg)
        if pmt.is_pair(self.message_subscribers(pmt.intern("out"))):  # GNU Radio keeps every symbol forever
            self.message_port_pub(pmt.intern("out"), pmt.intern(bytes(pmt.u8vector_elements(pmt.cdr(msg)))))

    def _sender_finished(self, msg):
        """A block that finishes sends this message once for each connection of its message ports."""
        self.n_running -= 1
        if self.n_running == 0:
            self.system_handler(msg)


class _frame_printer(gr.basic_block):
    """Prints one line per received frame."""

    def __init__(self):
        gr.basic_block.__init__(self, "frame_printer", in_sig=None, out_sig=None)
        self.message_port_register_in(pmt.intern("pdu"))
        self.set_msg_handler(pmt.intern("pdu"), self._print)

    def _print(self, pdu):
        info, payload = pmt.to_python(pmt.car(pdu)), bytes(pmt.u8vector_elements(pmt.cdr(pdu)))
        crc = "no CRC" if "crc_valid" not in info else "CRC valid" if info["crc_valid"] else "CRC invalid"
        if info.get("crc_corrected"):
            crc += " (second decoding attempt)"
        channel = f"{info['center_freq'] / 1e6:g} MHz, " if "channel" in info else ""  # only with several channels
        print(f"{channel}SF{info['sf']}, CR {CODING_RATES[info['cr']]}, {crc}: {payload}", flush=True)


class lora_sdr_lora_rx_multi_sf(gr.hier_block2):
    """Receives frames of several spreading factors, without knowing in advance which one comes next.

    Contains a complete receiver for each spreading factor in sfs. They work independently, so frames with different
    spreading factors can overlap in time. All other parameters are those of lora_sdr_lora_rx, and apply to every
    spreading factor. Tags in the input are ignored, except rx_time.

    channel_filter removes noise and other signals beside the channel. The receivers use only every (samp_rate / bw)-th
    sample, so without a filter, all of that ends up in the channel. To find a frame, all receivers share a fixed filter
    around the channel. Then each one takes the frame through a narrower filter around its carrier, which can be beside the
    middle of the channel. Don't filter the input to the channel yourself in this case. It has no effect when samp_rate is
    bw.

    carrier_search has an effect only with this filter: when the end of a preamble can't be recognized clearly behind the fixed
    filter, it is searched with filters around other carriers, too. This finds more weak frames beside the middle of the
    channel, but needs more computing time.

    Message ports:
        out: the payload, like lora_sdr_lora_rx
        pdu: the payload as a PDU, with a dictionary that contains sf, cr, pay_len, crc and, if the frame has a CRC,
            crc_valid and crc_corrected. The latter is true if the CRC only fits since a second decoding attempt has
            replaced a part of the payload (only with soft decoding). Such a payload is more likely to be wrong than
            others with a valid CRC, above all in its last two bytes.
            It also tells when and how the frame was received:
            end_sample: end of the last symbol, as a position in the input in samples with a fraction. The delay of the
                channel filter is taken into account.
            end_time: the same as (seconds, fraction of a second), in the time of the last rx_time tag in front of the frame.
                Without such a tag, there is no end_time. After lost samples, it is wrong until the source sets a new tag.
                Not every source does: the Soapy source needs an overflow report, which the driver of the LimeSDR doesn't give.
            snr: SNR of the preamble in dB, in the bandwidth of the signal. Other signals count as noise. Without a channel
                filter, so does everything in the sampled band.
            power: power of the preamble in dB, 0 for an amplitude of 1
            center_freq, bw: the parameters of the receiver in Hz
    """

    def __init__(self, center_freq=868100000, bw=125000, cr=1, has_crc=True, impl_head=False, pay_len=255, samp_rate=250000,
                 sfs=(5, 6, 7, 8, 9, 10, 11, 12), sync_word=[0x12], soft_decoding=False, ldro_mode=2, print_rx=True,
                 legacy_sf56=False, invert_iq=False, channel_filter=True, carrier_search=True):
        gr.hier_block2.__init__(
            self, "lora_sdr_lora_rx_multi_sf",
            gr.io_signature(1, 1, gr.sizeof_gr_complex),
            gr.io_signature(0, 0, 0),
        )
        self.sfs = list(sfs)
        if not self.sfs or len(set(self.sfs)) != len(self.sfs) or not set(self.sfs) <= set(range(5, 13)):
            raise ValueError("sfs needs one or more different spreading factors from 5 to 12")

        self.message_port_register_hier_out("out")
        self.message_port_register_hier_out("pdu")

        # frame_sync needs a whole symbol at a time. With a buffer of our own, the block in front doesn't need a larger one.
        # It also stops new_frame tags: they set the spreading factor of frame_sync, but here each receiver has to keep its own.
        channel_filter = channel_filter and samp_rate > bw
        if channel_filter:
            # The filter to find a frame. A wider one lets more noise in. A narrower one cuts off a part of the signal,
            # which costs packets when another spreading factor on the channel is the limit and not the noise. The wide
            # transition loses less than a steep one when the carrier is off, by up to nearly bw / 4, the most frame_sync
            # can correct. A slow frame can be received far below the noise, so what is left of a strong signal in the next
            # channel has to be very weak. The Blackman window does that, the usual Hamming window doesn't.
            # The second output is the unfiltered signal for the filter around the carrier in frame_sync.
            taps = firdes.low_pass(1, samp_rate, 0.54 * bw, 0.2 * bw, window.WIN_BLACKMAN)
            self.input_buffer = lora_sdr.channel_filter(taps, pass_tags=False)
            input_delay = len(taps) // 2
        else:
            self.input_buffer = blocks.tag_gate(gr.sizeof_gr_complex, False)
            self.input_buffer.set_single_key("new_frame")
            input_delay = 0
        # The port is needed: without it, the call has no effect on a block with any number of outputs.
        ports = range(1 + channel_filter)
        for port in ports:
            self.input_buffer.set_min_output_buffer(port, 2 * int(samp_rate / bw) * ((1 << max(self.sfs)) + 2))
        self.connect(self, self.input_buffer)

        self.collector = _frame_collector(len(self.sfs))
        self.msg_connect((self.collector, "out"), (self, "out"))
        self.msg_connect((self.collector, "pdu"), (self, "pdu"))
        if print_rx:
            self.printer = _frame_printer()
            self.msg_connect((self.collector, "pdu"), (self.printer, "pdu"))

        self.receivers = {}
        for sf in self.sfs:
            rx = lora_sdr_lora_rx(center_freq=center_freq, bw=bw, cr=cr, has_crc=has_crc, impl_head=impl_head,
                                  pay_len=pay_len, samp_rate=samp_rate, sf=sf, sync_word=sync_word,
                                  soft_decoding=soft_decoding, ldro_mode=ldro_mode, print_rx=[False, False],
                                  legacy_sf56=legacy_sf56, invert_iq=invert_iq, unfiltered_input=channel_filter,
                                  carrier_search=carrier_search, input_delay=input_delay)
            self.receivers[sf] = rx
            for port in ports:
                self.connect((self.input_buffer, port), (rx, port))
            self.msg_connect((rx, "pdu"), (self.collector, "pdu"))
