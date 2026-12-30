#
# SPDX-License-Identifier: GPL-3.0-or-later
#

import pmt
from gnuradio import gr
from gnuradio.fft import window
from gnuradio.filter import firdes

from . import lora_sdr_python as lora_sdr
from .lora_sdr_lora_rx_multi_sf import _frame_collector, _frame_printer, lora_sdr_lora_rx_multi_sf

PORTION = 0.004  # seconds of the signal that are processed at once


class _channel_collector(_frame_collector):
    """Passes on the PDUs of all channels, with the number of the channel and with positions in the input of all of them."""

    def __init__(self, channels):
        """channels: input samples for each sample of the channel, and delay in input samples, for each channel"""
        gr.basic_block.__init__(self, "channel_collector", in_sig=None, out_sig=None)
        self.n_connections = self.n_running = len(channels)
        self.message_port_register_out(pmt.intern("pdu"))
        for channel, conversion in enumerate(channels):
            port, handler = f"pdu{channel}", self._make_handler(channel, *conversion)
            # GNU Radio finds the handler by its name
            handler.__name__ = "_pass_" + port
            setattr(self, handler.__name__, handler)
            self.message_port_register_in(pmt.intern(port))
            self.set_msg_handler(pmt.intern(port), handler)
        self.set_msg_handler(pmt.intern("system"), self._sender_finished)

    def _make_handler(self, channel, decimation, delay):
        end_sample = pmt.intern("end_sample")

        def handler(pdu):
            info = pmt.dict_add(pmt.car(pdu), pmt.intern("channel"), pmt.from_long(channel))
            position = pmt.to_double(pmt.dict_ref(info, end_sample, pmt.from_double(0)))
            info = pmt.dict_add(info, end_sample, pmt.from_double(position * decimation - delay))
            self.message_port_pub(pmt.intern("pdu"), pmt.cons(info, pmt.cdr(pdu)))
        return handler


class lora_sdr_lora_rx_multi_channel(gr.hier_block2):
    """Receives several channels at the same time, each with its own bandwidth and list of spreading factors, as a gateway does.

    Takes every channel out of the input and gives it to a lora_sdr_lora_rx_multi_sf. The channels can overlap. The signal is
    processed in portions of 4 ms, so a frame at the end of a file needs 5 ms of signal behind it.

    samp_rate: sampling rate of the input. It has to be a multiple of each bandwidth, and at least twice of it.
    center_freq: frequency in the middle of the input in Hz
    channels: (center frequency in Hz, bandwidth in Hz, spreading factors) for each channel. For example, a LoRaWAN gateway
        for the first eight channels in the USA, with the radio at 903 MHz and 2 MS/s:
        [(902.3e6 + 200e3 * i, 125000, (7, 8, 9, 10)) for i in range(8)] + [(903e6, 500000, (8,))]
    print_rx: print one line per received frame

    All other parameters are those of lora_sdr_lora_rx_multi_sf, and apply to every channel. Tags in the input are ignored,
    except rx_time.

    Message port:
        pdu: the payload as a PDU with the dictionary of lora_sdr_lora_rx_multi_sf, and with channel, the position in the list
            of channels. end_sample is a position in the input of this block. The delay of all filters is taken into account,
            in end_time as well.
    """

    def __init__(self, samp_rate, center_freq, channels, print_rx=True, **kwargs):
        gr.hier_block2.__init__(
            self, "lora_sdr_lora_rx_multi_channel",
            gr.io_signature(1, 1, gr.sizeof_gr_complex),
            gr.io_signature(0, 0, 0),
        )
        self.channels = [(freq, int(bw), tuple(sfs)) for freq, bw, sfs in channels]
        if not self.channels:
            raise ValueError("channels needs one or more channels")
        self.message_port_register_hier_out("pdu")

        self.selectors, self.receivers, conversions = [], [], []
        for freq, bw, sfs in self.channels:
            if samp_rate % bw or samp_rate < 2 * bw:
                raise ValueError(f"samp_rate has to be a multiple of the bandwidth {bw}, and at least twice of it")
            if abs(freq - center_freq) > (samp_rate - bw) / 2:
                raise ValueError(f"the channel at {freq / 1e6:g} MHz is not completely in the input")
            # The lowest rate that has room for a filter between the channel and what the decimation adds to it
            ratio = int(samp_rate // bw)
            decimation = ratio // next(n for n in range(2, ratio + 1) if ratio % n == 0)
            channel_rate = samp_rate / decimation
            # Leaves the signal unchanged up to 0.75 of the bandwidth: the carrier can be beside the middle by nearly bw / 4, the
            # most frame_sync can correct. What is left of a strong signal in the next channel has to be very weak, as in
            # lora_sdr_lora_rx_multi_sf, which removes everything else beside the channel.
            taps = firdes.low_pass(1, samp_rate, channel_rate / 2, channel_rate - 1.5 * bw, window.WIN_BLACKMAN) if decimation > 1 else [1]
            selector = lora_sdr.channel_selector(samp_rate, freq - center_freq, decimation, taps)
            # Many radios give a few samples at a time. Waking up all blocks for each portion would take most of the computing time.
            selector.set_output_multiple(max(1, int(PORTION * channel_rate)))
            receiver = lora_sdr_lora_rx_multi_sf(center_freq=int(freq), bw=bw, samp_rate=int(channel_rate), sfs=sfs, print_rx=False, **kwargs)
            self.connect(self, selector, receiver)
            self.selectors.append(selector)
            self.receivers.append(receiver)
            conversions.append((decimation, len(taps) // 2))

        self.collector = _channel_collector(conversions)
        for channel, receiver in enumerate(self.receivers):
            self.msg_connect((receiver, "pdu"), (self.collector, f"pdu{channel}"))
        self.msg_connect((self.collector, "pdu"), (self, "pdu"))
        if print_rx:
            self.printer = _frame_printer()
            self.msg_connect((self.collector, "pdu"), (self.printer, "pdu"))
