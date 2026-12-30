# Unreleased
- Add _lora\_rx\_multi\_sf_ (GRC: _LoRa Rx Multi-SF_), which receives several spreading factors without knowing in advance which one comes next. It contains a complete receiver for each of them, so frames with different spreading factors can overlap
    - _crc\_verif_ and _lora\_rx_ have a new message port `pdu`: the payload with a dictionary that contains the spreading factor, coding rate and CRC result. The `frame_info` tags after _header\_decoder_ contain the spreading factor too
    - Tags in its input are ignored, so a `new_frame` tag doesn't change the spreading factor of the receivers
    - A low-pass filter in front of the receivers keeps noise and other channels out. At 4 times the bandwidth, they need nearly 6 dB less signal with it. After the preamble, each receiver uses a narrower filter around the carrier of its frame, as _lora\_rx_ with `channel_filter`. Recordings of an LR2021 at 125 kHz with a carrier offset of 7 kHz have the same packet loss at a 0.17 dB lower level with it. Both can be switched off with `channel_filter`
- Add _lora\_rx\_multi\_channel_ (GRC: _LoRa Rx Multi-Channel_), which receives several channels of one radio at the same time, each with its own bandwidth and spreading factors, for a gateway
    - It contains a _lora\_rx\_multi\_sf_ for each channel. The new block _channel\_selector_ takes the channel out of the signal. It gives each `rx_time` tag the time of the output sample it moves to, so the time of a frame stays exact
- Add _station\_bridge_, a program that makes an SDR the radio of Basic Station, so that both are a LoRaWAN gateway. The station needs the build variant `sdr`
    - _lora\_sdr\_soapy\_radio_ has a new method `close`, and its flowgraph can be stopped when the radio doesn't work any more
- Add long interleaving, selected with the coding rate values Semtech transceivers use: 5 (4/5LI), 6 (4/6LI) and 7 (4/8LI)
    - Implicit and explicit header, with or without low datarate optimisation. With an explicit header the receiver recognises it from the coding rate in the header
    - _header_ has a new optional parameter `sf`, needed for long interleaving with an explicit header. _hamming\_enc_ and _interleaver_ have a new optional parameter `impl_head`, needed for long interleaving with an implicit header
    - Verified on frames of an SX1280 (SF5 to SF8), and in both directions with an SX1262, an LR1110 and an LR2021 (SF7 to SF12)
- Add inverted IQ, selected with `invert_iq` of _lora\_tx_, _lora\_rx_, _modulate_ and _frame\_sync_. The LR20xx needs it at 203, 406 and 812 kHz, where it mirrors the spectrum with its standard setting
    - Verified in both directions with an LR2021 from 203 to 1000 kHz, see the README
- Soft decoding now decodes each block of 4 + CR symbols as a whole at coding rates 4/5 to 4/8, including the first block with the header. Before, every codeword was decoded on its own, from the bits of the symbols
    - Recordings of a signal generator and an LR2021 at 125 kHz and 4/5 have 10% packet loss at a 0.5 to 0.7 dB lower level (SF7 and SF12)
    - With low datarate optimisation, and in the first block, a value can be in any of four bins. All symbols of a block are now decoded with the same offset, in steps of half a bin, instead of the highest of the four bins in each symbol. SF11 and SF12 at 125 kHz have 10% packet loss at a further 0.6 to 0.7 dB lower level, and gain more when the carrier or the clock drifts
    - At these coding rates, the soft output of _fft\_demod_ is now the decision for every bit (+1 or -1) instead of a log-likelihood ratio. Long interleaving and 4/4 are unchanged
- _frame\_sync_ also looks for a preamble in the middle between two bins. Weak frames with such a frequency and time offset were often missed: at SF7 and -10 dB, 92% are now received instead of 79%.
- _frame\_sync_ needs less CPU time to look for preambles, also with the additional search between the bins. In noise at 125 kHz and 4 samples per chip, a receiver takes 4.3 ms per second of signal at SF5 instead of 16 ms, 1.5 ms at SF7 instead of 5.7 ms, and 1.2 ms at SF12 instead of 2.3 ms
    - It searches up to 16 symbols per call when there is enough input, so the gain is smaller when the samples come in small portions
    - It uses the FFT of GNU Radio (_gnuradio-fft_), which prepares each size once per computer. This takes up to 0.1 s when a spreading factor is used for the first time
- _frame\_sync_ finds the end of the preamble from both network identifiers and the two downchirps together, instead of deciding about every symbol on its own. It no longer loses a frame when noise or another signal changes some symbols before the payload. In simulations near the sensitivity limit, 1.0% to 2.1% of the frames aren't synchronised instead of 4.7% to 8.0% (SF5, SF7 and SF9)
    - There, slightly more frames are accepted whose sync word differs from the expected one in one symbol only: at most 1.0% instead of 0.6%, and 11% as before for frames with 0x12 when 0x22 is expected (SF5, -4 dB). A frame is rejected when another sync word fits clearly better
    - Only with a sync word that is checked in both symbols, and whose symbols aren't within 2 of 0
- _frame\_sync_ interpolates between the samples, as symbols seldom begin exactly at one. Before, up to 5% of the power of a symbol was lost with 4 samples per chip
    - Together with the two changes above and the decoding of whole blocks, recordings at 125 kHz and 4/5 have 10% packet loss at a 0.9 to 1.1 dB lower level than before (SF7 and SF12, with `soft_decoding`)
- Add a channel filter to _lora\_rx_, switched on with `channel_filter`. Without one, all noise and signals in the sampled band end up in the channel, as before. Don't filter the input to the channel when it is on
    - The preamble comes through a fixed filter around the channel, and the symbols after it through a narrower one around the carrier of the frame. For this, _frame\_sync_ has an optional second input for the signal in front of the fixed filter
    - Compared with the fixed filter alone, recordings of an LR2021 at 125 kHz (SF5 to SF12) have the same packet loss at a 0.13 dB lower level with a carrier offset of 7 kHz, 0.45 dB with 15 kHz and 1.2 dB with 31 kHz
    - The block in front of the receiver then needs no larger output buffer at SF11 and SF12
    - The new block _channel\_filter_ gives both signals to _frame\_sync_, the filtered one and the one in front of the filter with the same delay. With a filter and a delay side by side, _frame\_sync_ has to wait for both of them, in many small portions, and takes clearly more CPU time at the pace of a radio
    - It uses the filter of GNU Radio (_gnuradio-filter_)
- The automatic low datarate optimisation is now also on at SF11 and SF12 for 203.125, 406.25 and 812.5 kHz, as recommended for the LR20xx to be compatible with the SX128x. **Set `ldro_mode` on both sides if the other one runs an earlier version**
- Use the frame format of SX126x, SX128x, LR11xx and LR20xx at SF5 and SF6: two fine-synchronisation up-chirps after the SFD, and a first block at full rate
    - SF5 and SF6 now work with an explicit header
    - The previous format, the one of the SX127x at SF6, needs the new option `legacy_sf56` of _lora\_tx_, _lora\_rx_, _modulate_, _frame\_sync_, _hamming\_enc_ and _interleaver_
    - Verified in both directions with an SX1262, an LR1110 and an LR2021, and `legacy_sf56` with an SX1272
- Fix sync words with a symbol value of 2^SF or more at SF5 and SF6, such as 0x34 at SF5
- Fix _frame\_sync_ reading outside its buffer when a large CFO/STO estimate moves the network-ID window (segfault)
- Fix _frame\_sync_ estimating the carrier frequency offset one bin too low at some time offsets. The clock offset derived from it was wrong too, which corrupted the end of long frames at wide bandwidths
- Fix _frame\_sync_ missing frames when it looks for the preamble with windows that begin in the middle of an up-chirp. In a simulation at SF7, 0 dB SNR and random offsets, 13 of 1000 frames were lost, now none
- Fix _frame\_sync_ copying samples of the preamble before they arrive, or after they left its input buffer. When the preamble is 2 to 6 symbols longer than `preamble_len`, the logged SNR was up to 8 dB too low
- Fix _frame\_sync_ using a wrong quarter of a symbol for the first network identifier with a negative carrier frequency offset
- Fix _frame\_sync_ rejecting frames whose carrier drifts by about one bin during the preamble, as with an LR1110 at SF12: preamble symbols can now be two bins off, and the second network identifier one off from the first, with the payload aligned to the second one
- Fix _frame\_sync_ missing preambles when a stronger frame with another spreading factor moves the highest bin by one or two in some symbols
- Fix _frame\_sync_ losing a frame when it reads one preamble symbol wrong after the detection, with any sync word
- Fix _frame\_sync_ losing frames when the first symbol of the sync word is 1 to 3 away from a preamble symbol, such as `[2, 16]`
- _frame\_sync_ estimates the fractional carrier and time offsets with all preamble symbols it has stored instead of the first four, and takes a drifting carrier into account. More frames are received during a stronger frame with another spreading factor (mostly at SF5), near the sensitivity limit, and from transmitters whose carrier drifts
- Fix _frame\_sync_ losing about 15% of the frames when the first symbol of the sync word wraps to 0, as with 0x42 at SF5, and all of them when both symbols do, as with 0x44 at SF5
- Fix _frame\_sync_ when a `new_frame` tag changes the spreading factor: it crashed after a change to a lower one and received nothing after a change to a higher one
- Add the center frequency to the GRC block _LoRa Rx_. It always used 868.1 MHz to get the clock offset from the carrier frequency offset
- Fix 1-byte payloads with CRC: _crc\_verif_ rejected them and then corrupted the frames after them, _add\_crc_ read outside its buffer
- Fix _crc\_verif_ holding back a frame until more input arrives when two frames reach it in one call
- Fix _fft\_demod_ failing on reduced rate symbols (first block and low datarate optimisation) when the frequency drifts down by more than half a bin; they now tolerate 1.5 bins down and 2.5 up instead of 0.5 and 3.5
- Fix _deinterleaver_ losing codewords when the next block is slower: it always wrote a whole block, also when there was less room for it. Messages "Not enough output space!" came from there
- Fix _header\_decoder_ returning too many items when an implicit header frame arrives in several pieces
- Fix _fft\_demod_ writing a full block when the output buffer has less room
- Fix receiver stopping after the first frame that fits in the first interleaver block, e.g. 1 or 2 bytes with an implicit header at SF12, or 1 byte with an explicit header and no CRC at SF10
# v0.5.8
- Add option to ignore sync words checks and print the received values
# v0.5.7
- Add optional print of received payload as hex values
- Update conda-smithy configuration 
# v0.5.6
- Added tagged stream input support (for frame definition of frame length)
- Fixed LLR stream format between _fft\_demod_ and _deinterleaver_ 
# v0.5.5
- added tags to crc verification output stream indication frame start, length and CRC result.
# v0.5.4
- added separator option for file input
# v0.5.3
- added parameter for preamble length
# v0.5.2
- added parameter for frame zero-padding

# v0.5.1
- Fixed an issue when running simulations on multiple threads while using soft-decision decoding

# v0.5.0
- add low datarate optimisation support
    - Can be enabled, disabled or used automatically for configuration using symbols longer than 16ms
    - Compatible with semtech transceiver (verified with semtech sx1276)
- add support of spreading factors smaller than 7
    - Compatible with semtech transceiver (verified with semtech sx1276)
- add sampling frequency offset estimation and compensation
    - Estimation leverages the relation between CFO and SFO, both caused by the same reference clock
    - The compensation method consists in a two step refinement of the estimates in the preamble and a puncturing/insertion of samples during the payload
- Add PRR simulation script in apps/
- Simplify spreading factor setup in receiver 

# v0.4.0
- Port to GNU Radio 3.10
- Added hierarchical blocks for easy Tx and Rx utilisation
- fixed issue with buffer sizes for spreading factor 12
- move sample flowgraphs from apps to examples

# v0.3.0
- Added soft-decision decoding as an option
- Added choice of different sampling rate and bandwidth for both transmitter and receiver
- Added callback to set coding rate and spreading factor of the transmitter during flowgraph runtime
- Updated documentation of each block
- Cleaned legacy unused blocks

# v0.2.0
 - Update to GNU Radio 3.8.2
 - Supports custom network identifiers/sync words
 - Improved message passing between blocks
 - Fixed bug for negative CFO

# v0.1.0
- Initial transceiver supporting 
    - Spreading factors: 7-12 (without reduce rate mode)
    - Coding rates: 0-4
    - Implicit and explicit header mode
    - Payload length: 1-255 bytes
    - Verification of payload CRC
    - Verification of explicit header checksum

