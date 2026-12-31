![GitHub last commit](https://img.shields.io/github/last-commit/tapparelj/gr-lora_sdr)
![gnuradio](https://img.shields.io/badge/GNU%20Radio-3.10.11-important)
![version](https://img.shields.io/badge/Version-0.5.8-brightgreen)
[![arXiv](https://img.shields.io/badge/arXiv-2002.08208-<COLOR>.svg)](https://arxiv.org/abs/2002.08208)
[![Build conda package](https://github.com/tapparelj/gr-lora_sdr/actions/workflows/conda-build.yml/badge.svg?branch=master)](https://github.com/tapparelj/gr-lora_sdr/actions/workflows/conda-build.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0) 


## Summary
This is the fully-functional GNU Radio software-defined radio (SDR) implementation of a LoRa transceiver with all the necessary receiver components to operate correctly even at very low SNRs. The transceiver is available as a module for GNU Radio 3.10. This work has been conducted at the Telecommunication Circuits Laboratory, EPFL. 

In the GNU Radio implementation of the LoRa Tx and Rx chains the user can choose all the parameters of the transmission, such as the spreading factor, the coding rate, the bandwidth, the sync word, the presence of an explicit header and CRC.

- The module contains convenient hierarchical blocks for both Tx and Rx.
<p float="center">
  <img src="https://user-images.githubusercontent.com/66671413/182565519-e1ad1455-ac44-4aca-b339-00c1f3ba54aa.png" height="120" />
  
  <img src="https://user-images.githubusercontent.com/66671413/182562660-ea7c42fc-da74-4ebb-a269-d8ab944468f6.png" height="120" /> 
</p>

-   In the Tx chain, the implementation contains all the main blocks of the LoRa transceiver: the header- and the CRC-insertion blocks, the whitening block, the Hamming encoder block, the interleaver block, the Gray demapping block, and the modulation block.
  
![tx_flow](https://user-images.githubusercontent.com/66671413/184139150-a14a0417-7098-46ea-b6ad-ca8ba6709904.png)

-   On the receiver side there is the packet synchronization block, which performs all the necessary tasks needed for the synchronization, such as the necessary STO and CFO estimation and correction. The demodulation block follows, along with the Gray mapping block, the deinterleaving block, the Hamming decoder block and the dewhitening block, as well as a CRC verification block.

![rx_flow](https://user-images.githubusercontent.com/66671413/184138776-2e41efc0-78b4-434b-8958-3bed2443cbc4.png)

-   The implementation can be used for fully end-to-end experimental performance results of a LoRa SDR receiver at low SNRs.
-	A simple simulation framework is available in the apps/simulation folder.



## Functionalities

- Sending and receiving LoRa packets between USRP-USRP and USRP-commercial LoRa transceiver (tested with RFM95, SX1272, SX1276, SX1262, LR1110, LR2021).

- Parameters available:
	- Spreading factors: 5-12*
	- Coding rates: 0-4, and 5-7 for 4/5, 4/6 and 4/8 with long interleaving (LI)**
	- Implicit and explicit header mode
	- Payload length: 1-255 bytes
	- Sync word selection (network ID)
	- Verification of payload CRC
	- Verification of explicit header checksum
	- Low datarate optimisation mode 
	- Bandwidths of 203.125, 406.25 and 812.5 kHz, and inverted IQ***
	- Utilisation of soft-decision decoding for improved performances
	- Reception of several spreading factors at the same time with _LoRa Rx Multi-SF_ (`lora_sdr_lora_rx_multi_sf`)****
	- Reception of several channels at the same time with _LoRa Rx Multi-Channel_ (`lora_sdr_lora_rx_multi_channel`), see [Several channels](#several-channels)

\* Spreading factors 5 and 6 use the frame format of SX126x, SX128x, LR11xx and LR20xx. The SX127x has another one, for SF6 with an implicit header only: select it with `legacy_sf56`. The two formats are not compatible. Verified in both directions, with payloads up to 255 bytes and low datarate optimisation:
- The newer format with an SX1262, an LR1110 and an LR2021: coding rates 1 to 7, both header modes
- `legacy_sf56` at SF6 with an SX1272: coding rates 1 to 4; and with the SX127x compatible mode of the LR1110 and LR2021

The two sync word symbols wrap at 2^SF, so below SF7 different sync words can look the same (0x12 and 0x56 at SF5). Those where the first symbol or both wrap to 0 can be received too: checked with packets of an LR1110 and an LR2021 with 0x42 and 0x44 at SF5, and 0x81 at SF6. The SX1262 we tested lost some packets when only the second symbol was 0, as with 0x34 at SF5, also packets sent by an LR1110 or LR2021. An LR1110 received the same signals without loss.

With an SX1272 at SF6, use sync words with both digits between 1 and 7, such as 0x12 or 0x34. The one we tested received no packets when either symbol was 0, and it sends the symbol of a digit from 8 on mostly outside the channel.

\** The coding rate values are those of the explicit header, so a receiver in explicit header mode needs no setting. Semtech gives a maximum payload of 253 bytes when the CRC is on. Verified with:
- LR1110 and LR2021, in both directions: explicit header with 4/5LI (SF7, SF10), 4/6LI (SF7, SF8, SF11) and 4/8LI (SF7, SF9, SF12), implicit header with 4/5LI (SF9), 4/6LI (SF12) and 4/8LI (SF7); payloads of 3 to 253 bytes, low datarate optimisation at SF12.
- SX1262: transmitting to it with the same settings; receiving from it with an explicit header at the same settings except SF8, and with an implicit header at SF7, payloads of 13 and 100 bytes.
- SX1280 (ExpressLRS 2.4 GHz, 812.5 kHz, implicit header, no CRC), receiving only: 4/6LI at SF5 and 4/8LI at SF5 to SF8, with 8- and 13-byte payloads.

With an implicit header at SF12, the SX1262 we tested read the first payload symbol without correcting the carrier frequency offset. When the signal was 3.5 kHz or more too low, it lost some 4/5LI and 4/6LI packets, depending on their contents. The LR1110 and LR2021 received the same signals without loss, and an explicit header avoids the problem because the header block has a 4/8 code.

\*** With its standard IQ setting, the LR2021 mirrors the spectrum at 203, 406 and 812 kHz, but not at 250, 500 and 1000 kHz. Use `invert_iq` to exchange packets with it at 203, 406 and 812 kHz, or set the transceiver to inverted IQ. At SF11 and SF12, these three bandwidths need low datarate optimisation, which the automatic mode switches on. Verified with an LR2021 at 915 MHz in both directions:
- 812.5 and 1000 kHz: SF5 to SF12 with coding rates 1 to 7 and an explicit header, and one coding rate per spreading factor with an implicit header; payloads of 13 bytes, and of 253 bytes at SF5, SF7 and SF12
- 203.125, 250, 406.25 and 500 kHz: SF5, SF7 and SF12 with coding rates 1 and 7 and an explicit header, payloads of 13 bytes

\**** This block contains a complete receiver for each spreading factor in its list, so it needs no detection of the spreading factor, and frames with different ones can overlap in time. Bandwidth, sync word and header mode are the same for all. Its message port `pdu` gives each payload with its spreading factor, coding rate, CRC result, SNR, power and the time when its last symbol ended (see [Time of a frame](#time-of-a-frame)). All 8 spreading factors at 125 kHz and 500 kS/s take about 2 % of one core of a desktop CPU in noise and 12 % with traffic, when a file is processed as fast as possible. With samples that arrive in small portions, as from a radio, it is about 22 % and 37 %. Tested with recorded frames of an LR1110 and an LR2021, and soft-decision decoding:
- One frame at a time: all 624 received.
- Live with an LR2021 and a LimeSDR, all spreading factors and coding rates: all 352 received, half of them at 125 kHz and half at 1 MHz (4 MS/s).
- During a stronger frame with another spreading factor (simulated): 90 % are still received when the other one is about 6 dB (SF5) to 23 dB (SF12) stronger.
- All 8 spreading factors at random times and the same power (simulated): 2.5 % lost with two frames on air on average, nearly all of them at SF5.
- Frames of another network can be received by mistake when a stronger frame overlaps them and the sync words differ in one digit only: 9 of 98,784 (simulated).

Use soft-decision decoding (`soft_decoding`), which is off by default. With it, blocks at coding rates 4/5 to 4/8 are decoded as a whole.

The receivers use only every n-th sample when the sampling rate is n times the bandwidth. Without a filter, the noise and all signals in the whole sampled band therefore end up in the channel. A low-pass filter in front of them prevents that. After the preamble, each receiver uses a narrower one around the carrier of its frame. Both are on by default, so don't filter the input to the channel yourself; they can be switched off with _Channel filter_ (`channel_filter`). When the end of a preamble is hard to recognize, the receivers also search it with filters around other carriers. To save computing time, switch this off with _Carrier search_ (`carrier_search`). The effect of the first filter with recorded frames of an LR1110 and an LR2021 at 125 kHz and 500 kS/s, simulated:
- White noise: SF5 to SF12 need 5.6 to 6.0 dB less signal. With a carrier 28 kHz off, close to the limit of a quarter of the bandwidth, the gain at SF7 and SF10 is 4 to 5 dB.
- A signal 200 kHz away: all frames received when it is 42 dB stronger. Without the filter, 6 to 18 dB are enough to lose them all.
- Frames with other spreading factors on the same channel: no change.

Measured sensitivity, overlaps, false packets and CPU load are in [docs/multi_sf_performance.html](docs/multi_sf_performance.html). GitHub shows only its source, so download it and open it in a browser.

### Several channels

`lora_sdr_lora_rx_multi_channel` receives several channels of one radio at the same time, as a gateway does. Each channel has its own frequency, bandwidth and list of spreading factors. For example, the first eight channels of LoRaWAN in the USA and the wide one over the middle of them, with the radio at 903 MHz and 2 MS/s:

```python
channels = [(902.3e6 + 200e3 * i, 125000, (7, 8, 9, 10)) for i in range(8)] + [(903e6, 500000, (8,))]
receiver = lora_sdr.lora_sdr_lora_rx_multi_channel(2e6, 903e6, channels, sync_word=[0x34], soft_decoding=True)
```

It takes each channel out of the signal with the block `channel_selector` and gives it to a `lora_sdr_lora_rx_multi_sf`. Its message port `pdu` gives the frames of all channels, with the same entries and with `channel`, the position in the list. The sampling rate has to be a multiple of each bandwidth. A radio often has a spurious signal in the middle of its band, so choose a center frequency that isn't in a narrow channel.

Simulated with these nine channels and frames of 23 bytes, about 30 % of the time in each channel: all 457 frames are received with an SNR of 5 dB, and all 339 with -6 dB. Each one comes once, with the right channel. Its end is right within 0.2 µs and 0.7 µs. A frame is still received while another one 200 kHz beside it is 55 dB stronger. The receiver takes 0.43 cores of a desktop CPU when a file is processed as fast as possible. At the pace of a radio, it is 1.4 to 1.9 cores, because the CPU has to wake up the blocks again and again. The signal is processed in portions of 4 ms, so a frame at the end of a file needs 5 ms of signal behind it.

Tested with a LimeSDR Mini 2 at 2 MS/s and an LR1110: all 150 frames received, spread over nine such channels at 913.5 to 914.9 MHz, one frame at a time. The end of each frame fits the recorded signal within 0.2 µs. The receiver took 1.8 cores, and no samples were lost in 169 s.

### Time of a frame

The PDUs of the receivers and the tags of their output tell when a frame ended, so that an answer can be sent at the right time:
- `end_sample`: end of the last symbol, as a position in the input of the receiver, in samples with a fraction. The delay of the channel filter and of `lora_rx_multi_channel` is taken into account, but not the one of other filters in front of the receiver.
- `end_time`: the same as whole seconds and fraction of a second, in the time of the radio. It is only there if the source sets the tag `rx_time`, as the UHD and Soapy sources do at the start when the radio has a clock. After lost samples, the time is wrong until the source sets the tag again. The Soapy source only does this when the driver reports an overflow. The driver of the LimeSDR doesn't, so the time stays wrong until the flowgraph is restarted. The block `lora_sdr_soapy_radio` sets the tag after each gap.
- `snr`: signal-to-noise ratio of the preamble in dB, in the bandwidth of the signal
- `power`: power of the preamble in dB, 0 for an amplitude of 1. For the power at the antenna, add the gain of the radio, which has to be constant.
- `center_freq` and `bw`: parameters of the receiver in Hz

The time is that of the samples and doesn't depend on how long the receiver takes. `lora_sdr_soapy_radio(transmit=True)` receives and sends with the same clock. It sends a frame at the time in the tag `tx_time` at its first sample, on the frequency in the tag `tx_freq`, and its message port `tx_status` tells if the frame was in time. The transmitter `frame_tx` sets these tags from its messages. It takes spreading factor, bandwidth, frequency and time of each frame from the PDU, with the names that the receivers use. For example, a LoRaWAN device listens 1 s after the end of its frame:

```python
def handle_pdu(pdu):
    info = pmt.to_python(pmt.car(pdu))
    seconds, fraction = info["end_time"]
    settings = {"sf": info["sf"], "bw": 500000, "center_freq": 923.3e6, "tx_time": (seconds + 1, fraction)}
    answer = pmt.cons(pmt.to_pmt(settings), pmt.init_u8vector(len(payload), payload))
    self.message_port_pub(pmt.intern("out"), answer)  # connected to the port "in" of frame_tx
```

Frames are sent in the order of the messages. Without `tx_time`, a frame is sent as soon as possible. `lora_tx` takes `tx_time` as well, but its settings are fixed. In LoRaWAN, answers have no CRC and inverted IQ: `frame_tx(samp_rate, has_crc=False, invert_iq=True, sync_word=[0x34])`.

For a frame on another frequency than the one before it, the radio is tuned after the end of that frame. With the LimeSDR, only the transmitted signal is shifted, by a digital mixer in the radio, so the receiver isn't disturbed. The parameter `tx_freq` should then be in the middle of all frequencies, and `tx_bandwidth` has to cover them. Measured with a LimeSDR Mini 2 up to 2.1 MHz from `tx_freq`: tuning takes 3 to 5 ms (17 ms once in 786 times), the mixer doesn't change the level, and the receiver isn't disturbed. Leave at least 20 ms between two frames on different frequencies.

Measured with a LimeSDR Mini 2 that received its own frames (0.5 to 4 MS/s): the radio itself delays a signal by 96 samples from sending to receiving, and `lora_sdr_soapy_radio` starts that much earlier (`round_trip_delay`). Frames then started within 1.5 µs of `tx_time`. At 1 MS/s, all of them can be one sample early or late, which changes with each start of the radio. The samples have to be at the radio 5 ms before the start from 1 MS/s on (the default of `lead_time`), and 8 ms at 0.5 MS/s. Other radios need their own value for `round_trip_delay`.

Tested with an LR1110 as the device and a LimeSDR Mini 2 as the gateway, at 1 MS/s: it received all 88 answers that came 1, 2 or 5 s after its frames, with SF7, 8, 9, 10 and 12, 125 and 500 kHz, and on three frequencies. 30 of them were handed to `frame_tx` only 20 ms before their start. The answers on the frequency of the frame started within 1.9 µs of the right time (not measured for the others). In a receive window of 30 ms that opened after exactly 1 s, the LR1110 got the answers at SF7 that started from 5 ms early to 9 ms late.

With simulated frames and an SNR of 15 dB, at 125 kHz and 250 kS/s, the error is below 1 µs at SF5 to SF11 and below 1.5 µs at SF12. Near the sensitivity limit, it is up to 2 µs. With 168 recorded frames of an LR1110, the end fits the symbol boundaries in the signal within 1.3 µs. The transmitter itself switches off about 38 µs after the last symbol.

### Gateway with Basic Station

`station_bridge` makes an SDR the radio of [Basic Station](https://github.com/lorabasics/basicstation), the program that connects a LoRaWAN gateway to its network server. The station needs the build variant `sdr`, in which `src/lgwsdr.c` takes the place of the driver for the SX1301. It isn't part of Basic Station 2.0.6, but in the branch [sdr-radio](https://github.com/dudmuck/basicstation/tree/sdr-radio) of a fork. Both programs run on the same computer and talk through a socket. Its path is the parameter `device` in `station.conf`, with 63 characters at most:

```sh
python3 -m gnuradio.lora_sdr.station_bridge /run/user/1000/lora_radio --tx-gain 30 --tx-freq 925.4e6
```

- The station passes on the channels that the network server wants, and the program starts the receiver for them, again when the plan changes. The sampling rate is the lowest one that is enough, for example 2 MS/s for the first eight channels in the USA and the wide one.
- The counter of the station is the sample clock of the radio. The program tells the station four times per second how it relates to the clock of the computer.
- Without `--tx-gain`, nothing is sent. The power that the server wants is ignored. `--tx-freq` is the middle of all frequencies for sending. Only transmit into a cable or where it is allowed.
- `--rssi-offset` turns the power of the samples into dBm at the antenna. It depends on the radio and its gain. The default was measured with a LimeSDR Mini 2 at 915 MHz and is right within 2 dB for gains from 30 to 55 dB. For another radio or band, it has to be measured.
- The station hands over a frame 60 ms before its start and leaves 20 ms between two frames (`TX_AIM_GAP` and `TX_MIN_GAP`). If the radio can't send a frame, the station is told and tries the second receive window.
- The program takes much less processor time if it may only use one or two cores, for example with `taskset -c 0 python3 -m gnuradio.lora_sdr.station_bridge ...`. With a LimeSDR Mini 2 at 2 MS/s, eight channels with SF7 to SF12, a wide one and a Core i7-12700, it was 0.5 cores on one core and 0.85 on two. Without a limit, it was 2.0 cores for the same channels, measured with a simulated radio. In two runs of ten minutes, on one core and on two, all 32 frames of a LoRaWAN device arrived, and it received all 14 answers. The samples were at the radio 50 to 59 ms before the start, as without a limit. On one core, 1 ms of samples was lost when the radio started, before the station was connected, and none after it. The limit wasn't tested with a radio and many frames at the same time, or with other processors.
- If the radio gives no samples for 3 s, the program ends, and the station ends as well. A service manager such as systemd can start the program again. The station starts itself again with the option `-d`.
- Not possible: FSK, listen before talk, beacons of class B, and frames for devices with other settings than coding rate 4/5, inverted IQ, no CRC and a preamble of 8 symbols.

The test `qa_basic_station` checks both programs together, with a simulated radio and a small network server. It is skipped unless `STATION_BIN` is the path of the station:

```sh
STATION_BIN=<basicstation>/build-linux-sdr/bin/station ctest -R qa_basic_station --output-on-failure
```

Tested with the real station, a small network server and a simulated radio at 2 MS/s, whose clock was 20 ppm faster or 50 ppm slower than the one of the computer, with nine channels of the US915 band. As long as the connection to the server lasted, all frames arrived there, and all answers were sent with the right contents and frequency. Timestamps and starts were within 0.5 µs, the rounding of the counter. The program took 1.4 cores, including the simulated radio. When the server ended the connection, the answers that were still to come for earlier frames were lost. When it then wanted other channels, two frames were lost as well, because the radio started again.

Tested with a LimeSDR Mini 2 as well, connected to an LR1110 by cable (attenuator and splitter), with nine channels from 913.5 to 914.9 MHz. All 72 frames with SF7 to SF10 arrived at the server, and the LR1110 received all 72 answers with SF7 to SF12 on six frequencies, 1 to 5 s after its frame, some of them in the second receive window. In a recording of the same samples, the 42 answers that were in it started 0 to 1.6 µs after the wanted time, depending on the start of the radio. In a run of ten hours with a frame about every 5 s, all 7044 frames and 7043 of the 7044 answers arrived, no samples were lost, and the starts of the answers didn't drift. Each receiver keeps the tags of its last frames, so the program needs more memory at first: 30 MB more in this run, until each spreading factor of each channel had received about 150 frames of 26 bytes. After that it was almost level (0.14 MB per hour).

Tested with a real LoRaWAN device (version 1.0.4) and The Things Stack, again by cable, in two runs of 20 and 7 minutes. The gateway received on the channels of US915 sub-band 2 (903.9 to 905.3 MHz) and sent on 923.3 to 926.9 MHz. The device joined, and all 38 frames that it sent on these channels arrived at the server. It received all 12 answers that the station sent: the join accept, commands of the network server and messages of the application, ten in the first receive window and two in the second one. The server sends an answer right away, and the station keeps it until shortly before its start: the ones for the first window came 3 to 4.4 s ahead. The variant `sdr` of the station passes a frame to the radio 60 ms before its start, instead of the usual 20 ms, and drops one that comes later. This happened to one more message, which was queued at the last moment on purpose, for the test of the second window. It came 45 ms before its start.

Not tested with antennas, with weak signals or for a longer time than ten hours.

## Reference
### Original publication
J. Tapparel, O. Afisiadis, P. Mayoraz, A. Balatsoukas-Stimming and A. Burg, "An Open-Source LoRa Physical Layer Prototype on GNU Radio," 2020 IEEE 21st International Workshop on Signal Processing Advances in Wireless Communications (SPAWC), Atlanta, GA, USA, 2020, pp. 1-5.
[IEEE Xplore link](https://ieeexplore.ieee.org/document/9154273), [arXiv link](https://arxiv.org/abs/2002.08208)

### Updated publication

J, Tapparel and A. Burg, "Design and Implementation of LoRa Physical Layer in GNU Radio". Proceedings of the GNU Radio Conference, Knoxville, TN, USA, 2024.
[GNU Radio Proceedings](https://pubs.gnuradio.org/index.php/grcon/article/view/145)


If you find this implementation useful for your project, please consider citing the aforementioned paper.

## Prerequisites
- Gnuradio 3.10
- python 3
- cmake
- libvolk
- boost
- UHD
- gcc > 9.3.0
- gxx
- pybind11

## Installation
The out of tree module gr-lora_sdr can be installed from source or directly as a conda package.
### From source
- Clone this repository
	```sh
	git clone https://github.com/tapparelj/gr-lora_sdr.git
	```
- Go to the cloned repository
	```sh
	cd gr-lora_sdr/
	```
- You can optionally install the required dependencies using the provided conda environment, or directly install the dependencies independently and bypass the use of conda.
	You can follow this [tutorial](https://www.how2shout.com/how-to/install-anaconda-wsl-windows-10-ubuntu-linux-app.html) or simply following:
	- First download the latest release of conda, for example:
		```sh
		wget https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh
		```
	- Now run the downloaded file which is the Anaconda Installer script
		```sh
	 	bash Miniconda3-latest-Linux-x86_64.sh
		```
	- And reload the Shell
		```sh
		source ~/.bashrc
		```
	- Now copy our environment to install all the dependencies of the module automatically
		```sh
		conda env create -f environment.yml
		```
	- Start the conda environment GNU Radio 3.10 you just created
		```sh
		conda activate gr310
		```
- To build the code, create an appropriate folder and go in it:
	```sh
	mkdir build
	cd build
	```
- Run the main CMakeLists.txt
	```sh
	cmake .. -DCMAKE_INSTALL_PREFIX=<your prefix> # default to usr/local, CONDA_PREFIX or PYBOMB_PREFIX if no install prefix selected here
	```
- Finally compile the custom GNU Radio blocks composing the LoRa transceiver.
	```sh
	(sudo) make install -j$(nproc)
	```
- If you installed as sudo run
	```sh
	sudo ldconfig 
	```
- Now you should be able to run some codes. For example, open the GNU Radio Companion user interface and check if the blocks of gr-lora_sdr are available on the blocks list (e.g. under LoRa_TX).
	```sh
	gnuradio-companion &
	```
- A final verification of the transceiver functioning can be made by executing the following script, transmitting a frame every two seconds:
	```sh
	python3 examples/tx_rx_functionality_check.py 
	```

#### Usage
- An example of a LoRa transmitter and receiver can be found in gr-lora_sdr/examples/ (both python and grc).
- The .grc files can be opened with gnuradio-companion to set the different transmission parameters.
- The python file generated by grc can be executed with ``` python3 ./{file_name}.py```

### From conda
Thanks to Ryan Volz this OOT module can also directly be installed as a Conda package. Note that gnuradio will also be installed in the conda environment.

- Create or activate the conda environment you want to install this module in. Refer to the conda [getting start guide](https://conda.io/projects/conda/en/latest/user-guide/getting-started.html) if you are not familiar with it already.
- Install the module from the anaconda channel [tapparelj](https://anaconda.org/tapparelj/gnuradio-lora_sdr) with:
	```sh
	conda install -c tapparelj -c conda-forge gnuradio-lora_sdr
	```
- Depending on your needs you might want to install complementary packages for gnuradio with:
	```sh
	conda install -c conda-forge gnuradio
	```
- The gnuradio metapackage installs all of the following subpackages: 
	- `gnuradio-grc`
	- `gnuradio-iio`
	- `gnuradio-qtgui`
	- `gnuradio-soapy`
	- `gnuradio-uhd`
	- `gnuradio-video-sdl`
	- `gnuradio-zeromq`
- If you don't want all of those and their dependencies, you can install the ones you'd like individually with: 
	```sh
	conda install -c conda-forge gnuradio-uhd
	```
#### Usage
- Example gnuradio-companinon flowgraphs are installed with the package and can be found in:
	- (Linux/macOS) `$CONDA_PREFIX/share/gr-lora_sdr/examples`
	- (Windows) `%CONDA_PREFIX%\Library\share\gr-lora_sdr\examples`

   
## Frequent issues:  
- Fail to `make` after pulling a new version from git
	- If the parameters of a block have changed in the new version, you need to first clean the old installation before building the module again.
	- from within the build folder, run 
		```
		(sudo) make uninstall
		make clean
		make -j4
		(sudo) make install
		```
- "ImportError: No module named lora_sdr":
	- This issue comes probably from missing PYTHONPATH and LD_LIBRARY_PATH                             
	- Refer to https://wiki.gnuradio.org/index.php/ModuleNotFoundError to modify those variables. If you set a prefix during the "cmake" call, skip directly to point C.(Verifying that the paths exist in your folders might help.)
- The OOT blocks doesn't appear in gnuradio-companion:	
	- The new blocks can be loaded in gnuradio-companion by adding the following lines in home/{username}/.gnuradio/config.conf (If this file doesn't exist you need to create it):
		```
		[grc]
		local_blocks_path=path_to_the_downloaded_folder/gr-lora_sdr/grc
## Changelog
- Add long interleaving (coding rates 5-7: 4/5LI, 4/6LI and 4/8LI) and the SF5/SF6 frame format of SX126x, SX128x, LR11xx and LR20xx
- Add option to ignore sync words checks and print the received values
- Add optional print of received payload as hex values
- Added tagged stream input support (for frame definition of frame length)
- Fixed LLR stream format between _fft\_demod_ and _deinterleaver_ 
- added tags to crc verification output stream indication frame start, length and CRC result.
- added separator option for file input
- added preamble length option
- added parameter for frame zero-padding
- add low data-rate optimization support
- add support of spreading factors smaller than 7

 	<font size="10"> [...](./Changelog.md)</font>

## Credit
This work was inspired from [https://github.com/rpp0/gr-lora](https://github.com/rpp0/gr-lora) by Pieter Robyns, Peter Quax, Wim Lamotte and William Thenaers. Which architecture and functionalities have been improved to better emulate the physical layer of LoRa. 

## Licence
Distributed under the GPL-3.0 License License. See LICENSE for more information.
