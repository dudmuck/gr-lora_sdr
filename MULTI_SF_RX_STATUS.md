# Multi-SF LoRa receiver status and next steps

**Snapshot date** — 2026-12-30

**Resume here.** The branch `multi-sf-better-sync` merges a better soft decoder, better synchronization, a deinterleaver fix and a faster preamble search into the Multi-SF receiver. It receives more than `multi-sf-rx` in every comparison, needs less CPU time and accepts no more packets from networks with a similar sync word. Start with the [performance report](docs/multi_sf_performance.html). It received all packets in a live test at normal signal levels. In a live test with overlapping packets near the limits, it received 1,012 of 1,240 weaker packets, compared with 904 for `multi-sf-rx`. Since then, a check of the sync word's phase has reduced the packets accepted from such networks (`d0f6b2b`). A short live test with `2ac8490`, which has neither the common offset nor the second attempt described below, passed: 445 of 490 weaker packets near the limits arrived. With automatic gain on the LimeSDR, all 231 single packets arrived, and overlapping packets about as well as with fixed gain. Upstream `master` (`9b51855`) is merged since `94fc086`, and reception is unchanged. Since `9240820`, the result no longer depends on how full the input buffer is. Since `a39ffb1`, a [very short packet](#fixed-stop-after-a-very-short-packet-a39ffb1) no longer stops the receiver. Since `0ad21f9`, the soft decoder uses [one common offset](#common-offset-at-sf11-and-sf12-0ad21f9) for all symbols of a block at SF11 and SF12. This brings more of the weakest packets there: 222 of 360 in a [live test](#live-test-at-sf11-and-sf12-0ad21f9) near the limit, compared with 146 without it. Since `277012b`, the soft decoder makes a [second attempt](#second-attempt-after-a-wrong-crc-277012b) when the CRC is wrong: in a [live test](#live-test-of-the-second-attempt-277012b) near the limits, 1,862 of 2,575 packets arrived, compared with 1,619 without it and 817 with `multi-sf-rx`. Since `3d7f0a4`, the output marks these [corrected packets](#mark-for-corrected-packets-3d7f0a4). Since `a6cf683`, the check of the sync word also works [when the carrier offset is wrong by one bin](#sync-word-check-with-a-wrong-carrier-offset-a6cf683): 4 instead of 9 of 98,784 foreign packets get through in the simulated overlaps. Since `79cfb63`, the second attempt [chooses by probability](#choice-by-probability-in-the-second-attempt-79cfb63) instead of fixed limits: in another [live test](#live-test-of-the-choice-by-probability-79cfb63), 1,686 of 2,575 packets arrived, compared with 1,646 with fixed limits, 1,388 without a second attempt and 609 with `multi-sf-rx`. Since `c2609d8`, the [channel filter](#channel-filter-with-a-lower-cutoff-c2609d8) has a lower cutoff and a wider transition, which brings about 0.13 dB with weak packets. In a [live test](#live-test-of-the-channel-filter-c2609d8) near the limits, 1,711 of 2,575 packets arrived, compared with 1,630 with the previous filter and 548 with `multi-sf-rx`. Since `bc8cc70`, a [second filter around the carrier](#filter-around-the-carrier-bc8cc70) helps more the further the carrier is off. In a [live test](#live-test-of-the-filter-around-the-carrier-bc8cc70), it brought 0.15 dB with weak packets at 7 kHz and 0.57 dB at 27 kHz. Since `bcf6843`, a [search for weak preambles](#search-for-weak-preambles-beside-the-channel-bcf6843) beside the channel helps in the same way. In a [live test](#live-test-of-the-search-for-weak-preambles-bcf6843), it brought another 0.13 dB at 7 kHz and 1.07 dB at 27 kHz. Since `fa8d688`, this search no longer loses packets next to a much stronger signal [on a neighbor channel](#neighbor-channel-with-the-same-sf-fa8d688). In a [live test](#live-test-with-a-strong-neighbor-channel-fa8d688) with a neighbor 36 or 39 dB stronger, 1,164 of 1,200 packets arrived, compared with 1,091 without the fix. At SF10 and SF12, such a neighbor still got through the channel filter. Since `3ee48c0`, a [Blackman window](#channel-filter-that-lowers-other-channels-more-3ee48c0) lowers it by 85 instead of 59 dB: 472 instead of 394 of 480 packets arrive from the recording of this test. In a [live test](#live-test-of-the-deeper-channel-filter-3ee48c0) with new packets, 898 of 910 arrived, compared with 850 with the previous filter. Since `c95126a`, the search for a preamble ignores [pulses from a neighbor channel](#pulses-from-a-neighbor-channel-c95126a). They cost packets at SF6 and SF7 when the neighbor was below the channel: 4,680 instead of 4,611 of 4,720 packets arrive from the recording of this test. A [live test](#live-test-of-the-check-for-pulses-c95126a) with new packets confirms it, 193 instead of 179 of 200 at SF6. At SF5, hardly any packet arrived next to such a neighbor, with either version. Since `80c9329`, the receiver [sets these pulses to zero](#pulses-set-to-zero-80c9329): from the recording of this test, 1,131 instead of 27 of 1,200 packets arrive at SF5 with the neighbor below, and 8,379 instead of 6,940 of 8,480 in total. In a [live test](#live-test-of-the-blanking-of-pulses-512abfd) with new packets, 985 instead of 844 of 990 arrived next to such a neighbor. This costs about 0.02 dB with weak packets, and a few packets at SF8 to SF10 next to the neighbor ([next steps](#4-find-the-small-loss-at-sf8-to-sf10-next-to-a-strong-neighbor)).

## Branches and verification

| Branch | Reviewed tip | Tests passed | Remote |
|---|---|---:|---|
| `multi-sf-better-sync` | `512abfd` | 139/139 | `fork/multi-sf-better-sync` was at `959f7f8`, which has the same code |
| `better-sync` (fixed SF) | `e6dad23` | 124/124 | `fork/better-sync` is at `3e6000d`, which has the same code |
| `multi-sf-rx` | `0f2a1e3` | 88/88 | `fork/multi-sf-rx` is the same |
| `sf5-sf6` | `64710f9` | 77/77 | `fork/sf5-sf6` is the same |
| `long-interleaving` | `6ce38dd` | 35/35 | `fork/long-interleaving` is at `86ffac6`, which only corrects a test |

Remote tips were checked with `git ls-remote` on 2026-12-30 at 11:06, before this document was committed. If you read this on the fork, `multi-sf-better-sync` has been pushed since then. `fork/master` is at `9b51855`. Upstream's `master` is one merge ahead (`7a050b8`, pull request #174), which isn't in these branches yet. The four latest commits of `9b51855` are merged into all branches of this table and into `soft-block-decoder`, see [below](#merge-of-upstream-master-94fc086).

`better-sync` was built on `soft-block-decoder` (now `f2b1355`, 82/82 tests, no branch on the fork), which is based on `sf5-sf6`. `multi-sf-rx` now has the deinterleaver fix and the fix for the end of a file too. They didn't change what it receives from three live recordings, so the comparisons below still apply.

For the receiver with one known SF on `better-sync`, the [single-SF report](docs/single_sf_sensitivity.html) shows the gain and the CPU load of each step, compared with hard decoding on `sf5-sf6`. It also describes the option `channel_filter` of `lora_rx`, which is off by default, and the search for weak preambles. It uses the same two filters as here, but the first one is a little narrower: a cutoff of 0.5 and a transition of 0.2 of the bandwidth. Since `512abfd`, this first filter has a Blackman window in both receivers.

To rerun QA from the repository root with GNU Radio and the build dependencies available, use a fresh build directory for the checked-out branch. The module now also needs `gnuradio-fft` and `gnuradio-filter`, which are part of GNU Radio.

```bash
git status --short --branch
git log -1 --oneline
build_dir=$(mktemp -d /tmp/lora-qa.XXXXXXXX)
unset LDFLAGS CXXFLAGS CFLAGS CPPFLAGS   # conda's flags can make the tests load an installed library
cmake -S . -B "$build_dir" -DCMAKE_BUILD_TYPE=Release -DENABLE_DOXYGEN=OFF
cmake --build "$build_dir" -j6
cat > "$build_dir/run_qa.py" <<'EOF'
import os, runpy, sys, gnuradio
build = os.path.dirname(os.path.abspath(__file__))
gnuradio.__path__.insert(0, build + "/test_modules/gnuradio")
from gnuradio import lora_sdr
libs = {line.split()[-1] for line in open("/proc/self/maps") if "libgnuradio-lora_sdr" in line}
assert lora_sdr.__file__.startswith(build) and all(lib.startswith(build) for lib in libs), libs
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))   # the tests import helpers from each other
runpy.run_path(sys.argv[0], run_name="__main__")
EOF
for t in python/lora_sdr/qa_*.py; do
  echo "$t"
  LD_LIBRARY_PATH="$build_dir/lib" python "$build_dir/run_qa.py" "$t" 2>&1 | grep -aE '^(Ran|OK|FAIL|ERROR|[A-Za-z]*Error)'
done
```

**Don't use `ctest` when another version of the module is installed.** Python finds the installed `gnuradio.lora_sdr` before the one in the build directory, so CTest tests the installed version. `run_qa.py` puts the build first. Run the files one after another: `qa_frame_sync.py` alone uses 3,870 of the 4,096 shared memory segments that Linux allows by default.

If GNU Radio cannot create `fftw_wisdom.lock` in the user cache, run `mkdir -p "$build_dir/cache/gnuradio"` and set `XDG_CACHE_HOME="$build_dir/cache"`.

## Changes since `multi-sf-rx`

| Commit | Change |
|---|---|
| `7b1f0d9` | Soft decoding of whole interleaver blocks at coding rates 4/5 to 4/8. Long interleaving and 4/4 are unchanged. Needs `soft_decoding=True`, which is off by default. |
| `d030ccf` | The preamble search also looks between two FFT bins. |
| `0535ac9` | Both sync word symbols and both downchirps are found together, instead of one symbol at a time. |
| `0cbafcd` | Symbols are interpolated between the samples. |
| `38907a7` | The deinterleaver no longer loses codewords when the next block is slow to read. The fix is `7bc6bd4` on `multi-sf-rx`, `1aadc6d` on `sf5-sf6` and `6022406` on `long-interleaving`. |
| `ae48712` | Faster preamble search: up to 16 windows per call, with GNU Radio's FFT. Reception is unchanged. |
| `02b4d52` | A frame is rejected again when another sync word fits clearly better than the expected one. `0535ac9` had weakened this check. |
| `76ea175` | The last frames of a file are no longer lost, see [below](#fixed-loss-at-the-end-of-a-file). |
| `d0f6b2b` | The sync word is checked with the phase of the preamble, see [below](#sync-word-check-with-the-phase-of-the-preamble-d0f6b2b). It replaces the check of `02b4d52`. |
| `968d864` | The search for the sync word ends when there are no more upchirps, see [below](#end-of-the-pattern-search-968d864). Less CPU load in noise, reception is unchanged. |
| `f1b8b7c` | `fft_demod` keeps its FFT plan and buffers, see [below](#fft-plan-in-fft_demod-f1b8b7c). Less CPU load with packets, reception is identical. |
| `94fc086` | Merge of upstream `master`, see [below](#merge-of-upstream-master-94fc086). Soft decoding of 4/4 and long interleaving needs less CPU time. |
| `9240820` | No more samples are read in front of the input, see [below](#fixed-read-in-front-of-the-input-9240820). The fix is `c722b58` on `multi-sf-rx` and `f82f4bc` on `sf5-sf6`. |
| `a39ffb1` | A very short packet no longer stops the receiver, see [below](#fixed-stop-after-a-very-short-packet-a39ffb1). |
| `0ad21f9` | Merge of `better-sync` with `8013afb`: soft decoding with one common offset per block at SF11 and SF12, see [below](#common-offset-at-sf11-and-sf12-0ad21f9). |
| `277012b` | Merge of `better-sync` with `e87b64e`: second attempt when the CRC is wrong, see [below](#second-attempt-after-a-wrong-crc-277012b). Needs `soft_decoding=True`. |
| `3d7f0a4` | Merge of `better-sync` with `a29aa4f`: `crc_corrected` in the `frame_info` tag and the `pdu` message marks packets of the second attempt, see [below](#mark-for-corrected-packets-3d7f0a4). Reception is identical. |
| `a6cf683` | Merge of `better-sync` with `dbad96d`: the check of the sync word allows for a wrong carrier offset, see [below](#sync-word-check-with-a-wrong-carrier-offset-a6cf683). |
| `79cfb63` | Merge of `better-sync` with `55be9de`: the second attempt chooses the new block by its probability, see [below](#choice-by-probability-in-the-second-attempt-79cfb63). |
| `c2609d8` | Channel filter with a lower cutoff and a wider transition, see [below](#channel-filter-with-a-lower-cutoff-c2609d8). |
| `690dd5d` | Merge of `better-sync` with `9ddee87`: option `channel_filter` of `lora_rx`, and the block `channel_filter`. The Multi-SF receiver is unchanged. |
| `bc8cc70` | Header and payload come through a second filter around the carrier, see [below](#filter-around-the-carrier-bc8cc70). |
| `98e6a98` | Merge of `better-sync` with `f6193fa` and `e7e4de3`: the end of weak preambles is found more often, see [below](#search-for-weak-preambles-beside-the-channel-bcf6843). |
| `bcf6843` | Option `carrier_search` of the Multi-SF receiver, to switch off the second part of it. |
| `fa8d688` | Merge of `better-sync` with `4f00eb8`: pieces of chirps from a neighbor channel are no longer taken for the end of a preamble, see [below](#neighbor-channel-with-the-same-sf-fa8d688). |
| `3ee48c0` | The filter for finding frames has a Blackman window and lowers other channels more, see [below](#channel-filter-that-lowers-other-channels-more-3ee48c0). |
| `c95126a` | Merge of `better-sync` with `01378be`: the search for a preamble ignores the pulses of a strong neighbor channel, see [below](#pulses-from-a-neighbor-channel-c95126a). |
| `80c9329` | Merge of `better-sync` with `acdd1a0`: the pulses of a strong neighbor channel are set to zero, see [below](#pulses-set-to-zero-80c9329). |
| `512abfd` | Merge of `better-sync` with `e6dad23`: the first filter of `lora_rx` has a Blackman window too, see [below](#pulses-set-to-zero-80c9329). The Multi-SF receiver is unchanged. |

## Full receiver (`79cfb63`)

Both versions got the same signals, with soft decoding and the channel filter from before `c2609d8`. The [performance report](docs/multi_sf_performance.html) has the details.

| Experiment | `multi-sf-rx` (`397c39b`) | `multi-sf-better-sync` (`79cfb63`) |
|---|---:|---:|
| SNR for 90% reception, SF7 / SF12 | −9.1 / −22.5 dB | −9.7 / −23.0 dB |
| Simulated overlaps, 56 ordered SF pairs at five levels, of 41,160 | 28,631 | 31,558 |
| Stronger packets in these overlaps, of 183,140 | 183,137 | 183,134 |
| All eight SFs at random times, two packets on air on average, lost | 4.3% | 2.2% |
| Recordings, one packet at a time, of 624 | 624 | 624 |
| Recorded overlaps, weaker packets, of 1,230 | 1,003 | 1,088 |
| TX `0x12`, six foreign RX words during overlaps, of 98,784 | 12 | 4 |
| Noise alone for 60 minutes, frames with a bad CRC (none passed) | 2 | 2 |
| Incorrect payloads that passed CRC, sensitivity runs, of 15,120 | 8 | 3 |
| Incorrect payloads that passed CRC, overlap runs, of 41,160 | 5 | 12 |
| CPU load at 125 kHz, noise / traffic, in % of one core | 8 / 12 | 2 / 7 |

The version before `a6cf683` and `79cfb63`, `277012b`, received 31,455 packets of the simulated overlaps, and 9 foreign ones got through. See below for [the sync word check](#sync-word-check-with-a-wrong-carrier-offset-a6cf683) and [the second attempt](#choice-by-probability-in-the-second-attempt-79cfb63).

Sensitivity improved by 0.4 to 0.7 dB. The tolerance to a stronger packet of another SF improved by up to 1.3 dB and got worse in none of the 56 pairs. The CPU load is for a file processed at full speed on the fast cores. At the pace of a radio and on all cores, it was about 22% in noise and 37% with traffic (`2ac8490`), mainly because the CPU runs at a lower clock then, see [below](#cpu-load-at-the-pace-of-a-radio).

At 1 MHz bandwidth, the load for a file is 19% in noise and 59% with traffic, compared with 68% and 99% for `multi-sf-rx`. `277012b` needed 55% with traffic, in a series in which `multi-sf-rx` also needed 2 to 3% less. On all cores, traffic took 71% instead of 60% with `0ad21f9`. At the pace of a radio, it was 82% and 193% (`2ac8490`).

## Live test (`a944ab9`)

On 2026-12-27, an LR2021 sent through cable and a step attenuator to a LimeSDR, at 915 MHz. The receiver ran with all eight SFs, soft decoding and fixed gain. No samples were lost.

| Experiment | `multi-sf-rx` | `multi-sf-better-sync` |
|---|---:|---:|
| All SFs and coding rates at 125 kHz, 1 MS/s, of 176 | 176 | 176 |
| The same packets at 1 MHz, 4 MS/s, of 176 | 176 | 176 |
| Weak packets, coding rate 4/5, three levels per SF, of 1,620 | 672 | 1,059 |
| Real noise for 97 seconds, frames | not run | 0 |

`multi-sf-better-sync` received live. `multi-sf-rx` (`6a0916f`) got the recordings of the same signals. Replaying the weak packets through `multi-sf-better-sync` gave the same result as live. With the later phase check (`1c148ce`), 1,078 of them arrive, with the common offset (`0ad21f9`) 1,102, with the second attempt (`277012b`) 1,226, and with its later rule (`79cfb63`) 1,242.

- **Gain near the limit:** 1.0 dB on average (95% confidence ±0.1 dB). The simulation shows less, 0.4 to 0.6 dB, but it mixes all coding rates. With 4/5 only, earlier tests with a fixed SF also showed about 1 dB. SF5 was too weak for a good comparison, because the attenuator stayed at 40 dB or more.
- **CPU load:** 24% of a core at 125 kHz and 89% at 1 MHz, with packets on air about half and a tenth of the time.
- **False detection:** at 1 MHz, one SF5 frame of 208 bytes with a bad CRC came out during an SF10 packet with long interleaving. That packet arrived too. `multi-sf-rx` doesn't output this frame.

## Live test with overlapping packets (`76ea175`)

On 2026-12-27, an LR1110 and an LR2021 sent at the same time through a splitter and the attenuator to the LimeSDR. One repeated a stronger packet without pauses, the other sent the weaker packets, all with sync word `0x12` and coding rate 4/5. `multi-sf-better-sync` received live. A replay gave exactly the same frames. `multi-sf-rx` (`bdf0e76`) got the same recording. No samples were lost.

| Pair at 125 kHz | Other packet stronger by | Weaker packets sent | `multi-sf-rx` | `multi-sf-better-sync` |
|---|---:|---:|---:|---:|
| SF7 under SF9 | 7.8 to 13.6 dB | 240 | 170 | 185 |
| SF8 under SF12 | 11.8 to 17.3 dB | 240 | 176 | 190 |
| SF9 under SF7 | 13.6 to 17.3 dB | 180 | 109 | 147 |
| SF10 under SF8 | 13.6 to 17.3 dB | 80 | 80 | 80 |
| SF11 under SF10 | 17.8 to 22.5 dB | 120 | 79 | 98 |
| SF12 under SF7 | 19.8 to 22.5 dB | 80 | 72 | 79 |
| SF5 under SF8 | 4.1 to 7.9 dB | 180 | 105 | 116 |
| SF6 under SF10 | 6.0 to 9.1 dB | 120 | 113 | 117 |
| All |  | 1,240 | 904 | 1,012 |

- **Gain:** the other packet may be 0.66 dB stronger than with `multi-sf-rx` (95% confidence 0.54 to 0.75 dB). No run got worse. The live limits are 0.3 dB below the simulated ones, and 0.5 dB with `multi-sf-rx`.
- **Stronger packets:** all 6,625 arrived with both versions. No incorrect payload passed the CRC.
- **500 kHz bandwidth, 2 MS/s:** all 220 weaker and 4,949 stronger packets arrived in four pairs below the limits. The LR1110 can't use 1 MHz at 915 MHz.
- **1 MHz without pauses:** all 4,514 packets of the LR2021 alone arrived. The load was 119% of a core, including tuning to the channel and recording.
- **Foreign packets:** receivers with six other sync words accepted 9 of 7,440 weaker packets, compared with 2 for `multi-sf-rx`, and none of the stronger ones.
- **With the later phase check (`1c148ce`):** from the same recording, 1,011 weaker and all stronger packets arrive, and 1 foreign packet is accepted. With the common offset (`0ad21f9`), 1,015 weaker packets arrive, with the second attempt (`277012b`) 1,046, and with its later rule (`79cfb63`) 1,039. The rest is the same.

### Short repeat with a later version (`2ac8490`)

In the evening of 2026-12-27, the same setup was used again at 125 kHz, with both chips at 0 dBm or less. This is the first live test of the phase check and of the limit of the pattern search. In two runs, the weaker packets had 64 instead of 12 preamble symbols.

| Pair | Other packet stronger by | Weaker packets sent | Received live |
|---|---:|---:|---:|
| SF7 under SF9 | 11.8 dB | 60 | 52 |
| SF7 under SF9, preamble 64 | 11.8 dB | 60 | 50 |
| SF8 under SF12 | 15.9 dB | 60 | 53 |
| SF9 under SF7 | 15.9 dB | 60 | 60 |
| SF10 under SF8 | 17.4 dB | 40 | 39 |
| SF11 under SF10 | 17.4 dB | 30 | 30 |
| SF5 under SF8 | 6.1 dB | 60 | 51 |
| SF5 under SF8, preamble 64 | 6.1 dB | 60 | 52 |
| SF6 under SF10 | 9.1 dB | 60 | 58 |
| All |  | 490 | 445 |

- **Comparison:** the simulation predicts 449. The version of the midday test (`617920d`) gets 444 from the same recording, and `277012b` 467.
- **Stronger packets:** all 1,783 arrived. No samples were lost, and the load was 26% of a core.
- **Foreign packets:** receivers with six other sync words accepted 2 of 2,940 weaker packets, and also 2 with `617920d`. That is too few to compare the versions. All four were in the SF5 run with 64 preamble symbols, but a simulation shows no effect of the preamble length: 7 of 10,000 with 12 symbols and 6 of 10,000 with 64.

## Live test with automatic gain (`fc3cba5`)

Later that evening, the LR1110 and the LR2021 sent through the splitter and the attenuator again, at 125 kHz and with 12 preamble symbols. The driver of the LimeSDR has no automatic gain. The receive program therefore changed the radio's analog gain itself. It aimed at -20 dBFS, lowered the gain at once and raised it after 50 ms of low level. A gain step reached the samples 2.5 to 5 ms after the decision.

Each set of packets was sent twice, once with automatic and once with fixed gain. The stronger packets had pauses of 5 to 200 ms, so that the gain rose between them and fell during weaker packets.

| Packets | Other packet stronger by | Sent | Automatic gain | Fixed gain |
|---|---:|---:|---:|---:|
| Single, SF5 to SF12, 0 to -17 dBm |  | 231 | 231 | 231 |
| SF5 under SF8 | 6.0 dB | 60 | 53 | 59 |
| SF6 under SF10 | 9.1 dB | 60 | 60 | 60 |
| SF7 under SF9 | 11.8 dB | 60 | 58 | 49 |
| SF9 under SF7 | 15.9 dB | 50 | 50 | 49 |
| SF10 under SF8 | 17.4 dB | 30 | 30 | 30 |
| All weaker packets |  | 260 | 251 | 247 |

- **Gain:** it changed 1,004 times with single packets and 2,041 times with overlaps, between 35 and 60 dB. Strong packets overloaded the receiver at first: 309 and 787 blocks of 1 ms had clipping.
- **Stronger packets:** all 752 arrived in both runs. No samples were lost, and no incorrect payload passed the CRC.
- **Automatic against fixed gain:** the time between the two chips' packets was random, so the two runs can't be compared packet by packet. The same gain control applied in software to the recording with fixed gain gave 243 to 244 instead of 247 weaker packets, and all stronger ones. That is the cost of the gain changes. The larger differences in the table, in both directions, are therefore most likely chance.
- **Lost packets:** in 20 of the 22 cases, the stronger packet covered the whole preamble of the weaker one.
- **Limits of this test:** the radio was tuned 250 kHz away from the signal. A radio with its own automatic gain can react faster or slower.

### With the radio tuned to the channel

The same packets were sent again with the LimeSDR tuned exactly to 915 MHz. Each gain step makes its DC offset jump to about -30 dBFS, and it takes about 30 ms to die away. On the channel, this jump lies in the middle of the signal.

| Packets | Sent | 250 kHz away, automatic | 250 kHz away, fixed | On the channel, automatic | On the channel, fixed |
|---|---:|---:|---:|---:|---:|
| Single | 231 | 231 | 231 | 229 | 231 |
| Weaker, during overlaps | 260 | 251 | 247 | 239 | 250 |
| Stronger | 752 | 752 | 752 | 752 | 752 |

- **Fixed gain:** tuning to the channel does no harm.
- **Automatic gain:** a first-order high-pass filter at 200 Hz, applied to the recordings afterwards, brings back 6 of the 21 lost weaker packets (245 instead of 239). With fixed gain it costs one (249 instead of 250). At 1 kHz and above, the filter damages the signal: 235 and 242 packets. The gain steps alone, applied in software to the recording with fixed gain, leave 245 to 249 of 250. The rest of the difference is probably chance.
- **Single packets:** both lost ones were SF5 at full power, where the gain has to fall furthest.

**Advice:** with automatic gain, tune the radio away from the channel, for example by 250 kHz, and shift the signal in software. If that isn't possible, filter out the DC offset at about 200 Hz. The receiver has no such filter.

Three or more overlapping packets, a radio's own automatic gain and overload from strong adjacent channels haven't been tested live.

## Live test at SF11 and SF12 (`0ad21f9`)

On 2026-12-28, the LR2021 sent weak packets through the splitter and the attenuator to the LimeSDR, at 125 kHz and coding rate 4/5. First it sent alone, then under a packet that the LR1110 repeated without pauses. `0ad21f9` received live, and a replay gave the same packets. `afd672a`, without the [common offset](#common-offset-at-sf11-and-sf12-0ad21f9), got the same recording.

| Packets | Sent | `afd672a` | `0ad21f9`, live |
|---|---:|---:|---:|
| Weak, SF11, three levels | 180 | 71 | 116 |
| Weak, SF12, three levels | 180 | 75 | 106 |
| Weak, after 4 s in standby, SF11 and SF12 | 60 | 29 | 45 |
| SF11 under SF10, 20.5 to 22.2 dB stronger | 120 | 110 | 113 |
| SF12 under SF7, 23.3 to 25.4 dB stronger | 120 | 83 | 100 |

- **Gain:** 0.66 dB with weak packets (95% confidence 0.53 to 0.82 dB), 0.79 dB at SF11 and 0.54 dB at SF12. Only one packet, during an overlap, arrived with `afd672a` but not with `0ad21f9`.
- **With the second attempt (`277012b`):** 509 of the 660 packets in the table arrive from the recording, compared with 480 with `0ad21f9`. With its later rule (`79cfb63`), it is 525.
- **Stronger packets:** all 3,715 arrived with both versions. No samples were lost, and the load was 21 to 28% of a core.
- **Foreign packets:** receivers with six other sync words accepted none of the packets during overlaps.
- **Wrong payloads with a valid CRC:** one with each version, wrong in the last byte only, see [below](#wrong-payloads-with-a-valid-crc).
- **Not covered, a strong drift:** the standby was meant to make the carrier drift. But the LR2021's carrier moved by at most 0.3 bins during the preamble, with and without standby. The LR1110 drifts by 0.75 to 0.9 bins at SF12 after a standby, but its signal can't be made weak enough with this setup.

## Live test of the second attempt (`277012b`)

In the evening of 2026-12-28, the same setup was used again, at 125 kHz and with levels near the limits. `277012b` received live, and a replay gave exactly the same packets. `babb7c1`, without the [second attempt](#second-attempt-after-a-wrong-crc-277012b), and `multi-sf-rx` (`397c39b`) got the same recording.

| Packets | Sent | `multi-sf-rx` | `babb7c1` | `277012b`, live |
|---|---:|---:|---:|---:|
| Weak, SF5 to SF12, 4/5, 16 bytes, three levels per SF | 1,845 | 423 | 1,005 | 1,199 |
| Weak, SF7 to SF9, 4/5 and 4/6, 12 to 60 bytes | 270 | 140 | 247 | 265 |
| Under a packet of another SF, 6 to 25 dB stronger, nine runs | 460 | 254 | 367 | 398 |
| All | 2,575 | 817 | 1,619 | 1,862 |

- **Gain of the second attempt:** 0.33 dB with weak packets at 4/5 (95% confidence 0.28 to 0.37 dB), 0.20 to 0.44 dB depending on the SF. No packet arrived with `babb7c1` but not with `277012b`.
- **Against `multi-sf-rx`:** 1.45 dB (95% confidence 1.36 to 1.55 dB).
- **Stronger packets:** all 2,712 arrived with every version. No samples were lost, and the load was 21 to 26% of a core.
- **Wrong payloads with a valid CRC:** 5, compared with 2 with `babb7c1` and 6 with `multi-sf-rx`. The three additional ones are wrong in the last two bytes only, see [below](#wrong-payloads-with-a-valid-crc).
- **Delay:** packets of the second attempt come out as soon after their end as the others.
- **Foreign packets:** receivers with six other sync words accepted none of the packets during overlaps.
- **Receiver for one SF:** `lora_rx` of `better-sync` with `e87b64e` gets exactly the same weak packets from the recording when it has the same channel filter.
- **With the later rule (`79cfb63`):** 1,912 of the 2,575 packets arrive from the recording, and 4 wrong payloads have a valid CRC.

## Live test of the choice by probability (`79cfb63`)

In the morning of 2026-12-29, the same test ran again with new packets. `79cfb63` received live, and a replay gave exactly the same packets. The other versions got the same recording. Except at SF8, the weak packets were 0.1 to 0.3 dB weaker against the noise than the evening before, so compare only within this table.

| Packets | Sent | `multi-sf-rx` | `babb7c1`, no second attempt | `d6c5959`, fixed limits | `79cfb63`, live |
|---|---:|---:|---:|---:|---:|
| Weak, SF5 to SF12, 4/5, 16 bytes, three levels per SF | 1,845 | 276 | 787 | 988 | 1,020 |
| Weak, SF7 to SF9, 4/5 and 4/6, 12 to 60 bytes | 270 | 91 | 241 | 259 | 262 |
| Under a packet of another SF, 6 to 25 dB stronger, nine runs | 460 | 242 | 360 | 399 | 404 |
| All | 2,575 | 609 | 1,388 | 1,646 | 1,686 |

- **Gain of the [new rule](#choice-by-probability-in-the-second-attempt-79cfb63):** 0.06 dB with weak packets at 4/5 (95% confidence 0.03 to 0.09 dB). 61 packets only arrive with it, and 21 only with the fixed limits.
- **Gain of the whole second attempt:** 0.39 dB (95% confidence 0.35 to 0.44 dB). Against `multi-sf-rx`, all changes gain 1.48 dB (1.37 to 1.81 dB).
- **Stronger packets:** all 2,707 arrived with every version. No samples were lost, and the load was 21 to 26% of a core.
- **Wrong payloads with a valid CRC:** 3, compared with 4 with the fixed limits, 3 without a second attempt and 1 with `multi-sf-rx`. All are wrong in the last two bytes only. None of the 298 [marked](#mark-for-corrected-packets-3d7f0a4) packets is wrong.
- **Delay:** packets of the second attempt come out at most a few milliseconds later than the others.
- **Foreign packets:** receivers with six other sync words accepted none of the packets during overlaps. Without the fix of [the sync word check](#sync-word-check-with-a-wrong-carrier-offset-a6cf683) (`277012b`), it is the same, so this test doesn't show its benefit. Of the own packets, 4 only arrive without the fix and 3 only with it, because the search windows are at slightly other places.
- **Receiver for one SF:** `lora_rx` of `better-sync` gets exactly the same weak packets from the recording when it has the same channel filter.

## Live test of the channel filter (`c2609d8`)

At midday on 2026-12-29, the same test ran again with new packets. `c2609d8` received live, and a replay gave exactly the same packets. The other versions got the same recording, which was made before the channel filter. The levels were 0.5 dB lower than in the morning, so compare only within this table.

| Packets | Sent | `multi-sf-rx` | `79cfb63`, previous filter | `c2609d8`, live |
|---|---:|---:|---:|---:|
| Weak, SF5 to SF12, 4/5, 16 bytes, three levels per SF | 1,845 | 224 | 972 | 1,044 |
| Weak, SF7 to SF9, 4/5 and 4/6, 12 to 60 bytes | 270 | 68 | 258 | 265 |
| Under a packet of another SF, 6 to 25 dB stronger, nine runs | 460 | 256 | 400 | 402 |
| All | 2,575 | 548 | 1,630 | 1,711 |

- **Gain of the [new filter](#channel-filter-with-a-lower-cutoff-c2609d8):** 0.13 dB with weak packets at 4/5 (95% confidence 0.08 to 0.18 dB), as in the comparison before. 142 packets only arrive with it, and 61 only with the previous one.
- **Overlaps:** 17 packets only arrive with the new filter and 15 only with the previous one, so there is no real difference.
- **All changes:** 1.63 dB better than `multi-sf-rx` (95% confidence 1.53 to 1.98 dB).
- **Stronger packets:** all 2,720 arrived with every version. No samples were lost, and the load was 21 to 26% of a core.
- **Wrong payloads with a valid CRC:** 3, compared with 4 with the previous filter and 3 with `multi-sf-rx`. All are wrong in the last byte only. Of the 324 [marked](#mark-for-corrected-packets-3d7f0a4) packets, 1 is wrong.
- **Foreign packets:** receivers with six other sync words accepted none of the packets during overlaps.

## Live test of the filter around the carrier (`bc8cc70`)

In the afternoon of 2026-12-29, `bc8cc70` received live with the same setup, this time also with the carriers further off. A replay gave exactly the same packets, and the other versions got the same recordings. Both chips always sent at 915.0 MHz. For the larger offsets, the tuning and the sample rate of the LimeSDR were lowered together, by 8 and 20 kHz at 915 MHz, as with a slow crystal.

| Packets | Carrier off by | Sent | `multi-sf-rx` | `c2609d8`, one filter | `bc8cc70`, live | Gain of the second filter |
|---|---|---:|---:|---:|---:|---:|
| Weak, SF5 to SF12, 4/5, 16 bytes, three levels per SF | 7 kHz | 927 | 146 | 563 | 604 | 0.15 dB |
| The same | 15 kHz | 927 | 141 | 560 | 659 | 0.41 dB |
| The same | 27 kHz | 927 | 75 | 390 | 544 | 0.57 dB |
| Under a packet of another SF, 6 to 25 dB stronger, nine runs | 3 or 7 kHz | 460 | 247 | 397 | 395 | not calculated |
| The same, five of the runs | 23 or 27 kHz | 260 | 65 | 127 | 172 | not calculated |

The weak packets were sent up to 0.5 dB stronger at 15 kHz and up to 1 dB stronger at 27 kHz, so compare only within a row.

- **Gain of the [second filter](#filter-around-the-carrier-bc8cc70):** the 95% confidence is 0.09 to 0.20 dB at 7 kHz, 0.32 to 0.50 dB at 15 kHz and 0.48 to 0.69 dB at 27 kHz. In the three runs with weak packets, 306 packets only arrive with both filters, and 12 only with one.
- **Overlaps:** close to the channel, 3 packets only arrive with both filters and 5 only with one, so there is no real difference. Far off, it is 47 and 2.
- **What is left:** at 27 kHz, the receiver needs 1.2 dB more signal than at 7 kHz (1.6 dB with one filter). 337 of the 927 packets there are not found at all, with one filter or both, because the preamble always comes through the first one. At 7 kHz, it is 182. For this, each packet was cut out of the recording and followed through the receiver. About 10 more per run are found with a damaged header.
- **Stronger packets:** all 3,985 arrived with every version. No samples were lost, and the load was 16 to 27% of a core.
- **Wrong payloads with a valid CRC:** 1, the same packet as with one filter, wrong in the last byte only, and 4 with `multi-sf-rx`. None of the 287 [marked](#mark-for-corrected-packets-3d7f0a4) packets is wrong.
- **Foreign packets:** of the 460 weaker packets close to the channel, receivers with six other sync words accepted one (at SF9, by the receiver for `0x32`), with one filter or both.
- **How to imitate an offset:** detuning alone is not enough. Carrier and symbol clock of a radio come from the same crystal, and the receiver uses that. In a trial with an earlier recording, detuning by 20 kHz alone lost nearly all packets from SF10 to SF12.

## Live test of the search for weak preambles (`bcf6843`)

In the evening of 2026-12-29, `bcf6843` received live with the same setup and new packets, which had not been used to choose its settings. A replay gave exactly the same packets, and the other versions got the same recordings. The offsets were made as in the [test above](#live-test-of-the-filter-around-the-carrier-bc8cc70). This time, one run had the carrier of the weak packets in the middle of the channel, with the tuning and the sample rate raised by 7.4 kHz at 915 MHz.

| Packets | Carrier off by | Sent | `multi-sf-rx` | `bc8cc70` | Lower limit only | `bcf6843`, live | Gain against `bc8cc70` (95% confidence) |
|---|---|---:|---:|---:|---:|---:|---:|
| Weak, SF5 to SF12, 4/5, 16 bytes, three levels per SF | 0 kHz | 927 | 178 | 647 | 657 | 667 | 0.07 dB (0.02 to 0.12) |
| The same | 7 kHz | 927 | 137 | 602 | 628 | 637 | 0.13 dB (0.07 to 0.19) |
| The same | 15 kHz | 927 | 74 | 536 | 564 | 621 | 0.35 dB (0.24 to 0.45) |
| The same | 27 kHz | 927 | 21 | 443 | 507 | 687 | 1.07 dB (0.91 to 1.27) |
| Under a packet of another SF, 6 to 25 dB stronger, nine runs | 3 or 7 kHz | 460 | 251 | 402 | 409 | 408 | not calculated |
| The same, five of the runs | 23 or 27 kHz | 260 | 57 | 184 | 189 | 207 | not calculated |

The weak packets were sent 0.5 dB stronger at 27 kHz, so compare only within a row. "Lower limit only" is `bcf6843` with `carrier_search=False`.

- **Middle of the channel:** no loss, unlike in the [simulation](#search-for-weak-preambles-beside-the-channel-bcf6843). 32 packets only arrive with the search and 12 only without it.
- **Large offsets:** at 27 kHz, the receiver needs 0.3 dB more signal than at 7 kHz, before 1.1 dB. 151 of the 927 packets there are not found at all, before 418. At 7 kHz, it is 111 instead of 181.
- **Overlaps:** close to the channel, 9 packets only arrive with the search and 3 only without it. Far off, it is 30 and 7. All 3,978 stronger packets arrived with every version.
- **Wrong payloads with a valid CRC:** 6, the same number as with `bc8cc70`. 3 of the 530 [marked](#mark-for-corrected-packets-3d7f0a4) packets are wrong. One SF5 packet is wrong in 4 of 16 bytes, the others only in one of the last two bytes.
- **Foreign packets:** of the 460 weaker packets close to the channel, receivers with six other sync words accepted none.
- **Load:** 23 to 31% of a core, recording included. No samples were lost.
- **Not covered:** a strong signal on a neighbor channel, see the next test.

## Live test with a strong neighbor channel (`fa8d688`)

In the morning of 2026-12-30, `fa8d688` received live with the same setup, now with both chips on different channels. The LR2021 sent the wanted packets at 915.0 MHz (16 bytes, 125 kHz, coding rate 4/5, SNR 6 dB, carrier 7.5 kHz off). At the same time, the LR1110 repeated short packets (12 bytes, pauses of 6 ms) at 915.15 or 914.85 MHz with the same SF. It was 39 dB stronger, in some runs at SF6 and SF7 36 dB. A replay gave exactly the same packets, and the other versions got the same recording.

| Wanted packets | Sent | `bc8cc70` | `bcf6843` | `bcf6843`, `carrier_search=False` | `fa8d688`, live |
|---|---:|---:|---:|---:|---:|
| SF6 | 480 | 455 | 420 | 445 | 466 |
| SF7 | 360 | 359 | 337 | 354 | 359 |
| SF8 and SF9 | 240 | 238 | 230 | 238 | 238 |
| SF10 and SF12 | 120 | 99 | 104 | 99 | 101 |
| All | 1,200 | 1,151 | 1,091 | 1,136 | 1,164 |
| All, decoded from eight starting points | 9,600 | 9,222 | 8,748 | 9,046 | 9,289 |

- **The [fix](#neighbor-channel-with-the-same-sf-fa8d688) works:** 89 packets only arrive with it and 16 only without it. From eight starting points, it brings 5.6% of the sent packets (95% confidence 4.0 to 7.3%). The difference to `bc8cc70`, without the search for weak preambles, isn't significant (0.7%, −0.3 to 1.7%).
- **Exception:** at SF10 with the neighbor above the channel, 201 of 320 packets arrive (eight starting points), with `bcf6843` 282. With the neighbor below the channel, none is lost at SF10. The reason for this difference isn't known.
- **Cause of the exception (solved since [`3ee48c0`](#channel-filter-that-lowers-other-channels-more-3ee48c0)):** the channel filter lowers this neighbor by 59 dB on average. What is left is about 13 dB below the noise, and SF10 and SF12 can still receive that. While the receiver takes such a packet, it misses the wanted one. Three packets of the neighbor were even accepted with a valid CRC. The search of `bcf6843` found some of the wanted packets again, but the stricter rule rejects them too.
- **Receivers for one SF:** `lora_rx` with `channel_filter=True` gets 1,185 of the 1,200 packets, with `bcf6843` 1,153 and with `bc8cc70` 1,193. Its cutoff of 0.5 of the bandwidth lowers the neighbor by 66 dB, and all SF10 packets arrive. With the cutoff of the Multi-SF receiver (0.54), it loses the same number of them.
- **Without the neighbor:** all 110 wanted packets arrived.
- **Load:** 27% of a core, recording included. No samples were lost.

## Live test of the deeper channel filter (`3ee48c0`)

Later that morning, `3ee48c0` received live with the same setup and new packets. The filter had been chosen with the recording of the test above. There were more packets at SF10 to SF12, longer pauses between the wanted packets, and a second part with the neighbor 200 kHz away. The LR1110 was always 39 dB stronger. At 200 kHz, the outer part of its signal is beyond the edge of the 500 kS/s. A replay gave exactly the same packets, and `fa8d688` with the previous filter got the same recordings.

| Neighbor | Wanted packets | Sent | `fa8d688` | `3ee48c0`, live | Eight starting points, sent | `fa8d688` | `3ee48c0` |
|---|---|---:|---:|---:|---:|---:|---:|
| 150 kHz | SF6 | 120 | 113 | 113 | 960 | 899 | 886 |
| 150 kHz | SF7 | 120 | 118 | 117 | 960 | 944 | 936 |
| 150 kHz | SF10 | 180 | 163 | 180 | 1,440 | 1,292 | 1,438 |
| 150 kHz | SF11 | 100 | 80 | 98 | 800 | 613 | 791 |
| 150 kHz | SF12 | 70 | 62 | 70 | 560 | 490 | 560 |
| 200 kHz | SF7 | 80 | 80 | 80 | 640 | 640 | 640 |
| 200 kHz | SF10 | 100 | 100 | 100 | 800 | 798 | 800 |
| 200 kHz | SF11 | 80 | 75 | 80 | 640 | 607 | 640 |
| 200 kHz | SF12 | 60 | 59 | 60 | 480 | 465 | 480 |
| Both | All | 910 | 850 | 898 | 7,280 | 6,748 | 7,171 |

- **The [filter](#channel-filter-that-lowers-other-channels-more-3ee48c0) works:** 53 packets only arrive with it and 5 only without it. From eight starting points, it brings 5.8% of the sent packets (95% confidence 4.2 to 7.5%), and 14.1% (10.6 to 17.5%) at SF10 to SF12 with the neighbor 150 kHz away.
- **Neighbor's packets:** none of the 5,137 is accepted. With `fa8d688`, it is 14.
- **Either side:** with `fa8d688`, packets are also lost at SF10 to SF12 with the neighbor below the channel, unlike at SF10 in the test above.
- **Still lost:** at SF6 with the neighbor below the channel, 53 of 60 packets arrive, and 57 of 60 at SF7. Both versions lose about the same there. The cause was found later, and most of these packets arrive since [`c95126a`](#pulses-from-a-neighbor-channel-c95126a). With the neighbor above, all 120 arrive.
- **Without the neighbor:** all 90 wanted packets arrived.
- **Load:** at most 26% of a core, recording included. No samples were lost.

## Live test of the check for pulses (`c95126a`)

The same morning, `c95126a` received live with the same setup and new packets. The limit of the [check](#pulses-from-a-neighbor-channel-c95126a) had been chosen with the recordings of both tests above. The LR1110 was 150 kHz away and 39 dB stronger, the LR2021 had an SNR of 6 dB. Most wanted packets had SF5 to SF7 with the neighbor below the channel. SF5 and a neighbor with another SF were new. A replay gave exactly the same packets, and `3ee48c0` got the same recordings.

| Neighbor | Wanted packets | Sent | `3ee48c0` | `c95126a`, live | Eight starting points, sent | `3ee48c0` | `c95126a` |
|---|---|---:|---:|---:|---:|---:|---:|
| Below, same SF | SF5 | 150 | 2 | 2 | 1,200 | 11 | 27 |
| Below, same SF | SF6 | 200 | 179 | 193 | 1,600 | 1,427 | 1,530 |
| Below, same SF | SF7 | 150 | 148 | 149 | 1,200 | 1,184 | 1,192 |
| Below, same SF | SF8 | 60 | 58 | 60 | 480 | 459 | 480 |
| Below, same SF | SF9 | 60 | 59 | 60 | 480 | 462 | 480 |
| Below, same SF | SF10 | 40 | 39 | 40 | 320 | 319 | 320 |
| Above, same SF | SF5 | 60 | 44 | 42 | 480 | 352 | 334 |
| Above, same SF | SF6 | 60 | 56 | 58 | 480 | 448 | 464 |
| Above, same SF | SF7 | 40 | 40 | 40 | 320 | 320 | 320 |
| Below, SF7 | SF5 | 40 | 33 | 34 | 320 | 262 | 262 |
| Below, SF5 | SF6 | 40 | 29 | 32 | 320 | 242 | 251 |
| Below, SF8 | SF6 | 40 | 40 | 40 | 320 | 315 | 320 |
| Below, SF6 | SF7 | 40 | 40 | 40 | 320 | 320 | 320 |
| Below, SF9 | SF7 | 40 | 40 | 40 | 320 | 320 | 320 |
| Below, SF7 | SF9 | 40 | 40 | 40 | 320 | 320 | 320 |
| All | All | 1,060 | 847 | 870 | 8,480 | 6,761 | 6,940 |

- **The check works:** 35 packets only arrive with it and 12 only without it. From eight starting points, it brings 2.1% of the sent packets (95% confidence 1.0 to 3.3%), and 6.4% (2.4 to 10.8%) at SF6 with the neighbor below.
- **SF5 is mostly lost with the neighbor below:** only 2 of 150 packets arrive, with or without the check. Without the neighbor, all 20 arrived. Of the 166 packets lost in part B, about 49 came with the right length and a wrong CRC. The others had a wrong header or weren't found. The pulses also damage the data: each one lasts about 50 µs, a fifth of a symbol at SF5. This was confirmed later and is mostly solved since [`80c9329`](#pulses-set-to-zero-80c9329). The simulation, with a neighbor 32 dB stronger, didn't show it this strongly. The small loss with the neighbor above can be chance.
- **Neighbor with another SF:** 226 instead of 222 of 240 packets arrive, which isn't significant. Packets are only lost at SF5, and at SF6 with an SF5 neighbor.
- **Wrong payloads with a valid CRC:** 2 live, both at SF5. From eight starting points, it is 14, and 8 with `3ee48c0`, also all at SF5.
- **Receivers for one SF:** `lora_rx` with `channel_filter=True` gets 7,133 instead of 7,034 of 8,480 packets from the same recordings, from eight starting points (+99, 95% confidence 25 to 176). At SF6 with the neighbor below, it is 1,584 instead of 1,491 of 1,600, and at SF5 40 of 1,200.
- **Neighbor's packets:** none of the 12,813 is accepted.
- **Load:** at most 25% of a core, recording included. No samples were lost.

## Live test of the blanking of pulses (`512abfd`)

The same day, `512abfd` received live with the same setup and new packets. The limits of the [blanking](#pulses-set-to-zero-80c9329) had been chosen with the recordings of the three tests above. Its Multi-SF receiver is the same as in `80c9329`. The LR1110 was 150 kHz away and 39 dB stronger, the LR2021 had an SNR of 6 dB. There were more wanted packets at SF8 to SF10 than before. A replay gave exactly the same packets, and `c95126a` got the same recordings.

| Neighbor | Wanted packets | Sent | `c95126a` | `512abfd`, live | Eight starting points, sent | `c95126a` | `512abfd` |
|---|---|---:|---:|---:|---:|---:|---:|
| Below, same SF | SF5 | 120 | 1 | 118 | 960 | 8 | 939 |
| Below, same SF | SF6 | 80 | 76 | 79 | 640 | 613 | 632 |
| Below, same SF | SF7 | 60 | 60 | 60 | 480 | 480 | 480 |
| Below, same SF | SF8 | 160 | 160 | 160 | 1,280 | 1,280 | 1,279 |
| Below, same SF | SF9 | 160 | 160 | 160 | 1,280 | 1,280 | 1,275 |
| Below, same SF | SF10 | 160 | 160 | 159 | 1,280 | 1,280 | 1,267 |
| Above, same SF | SF5 | 40 | 31 | 39 | 320 | 248 | 312 |
| Above, same SF | SF8 | 30 | 30 | 30 | 240 | 240 | 240 |
| Above, same SF | SF10 | 30 | 30 | 30 | 240 | 235 | 240 |
| Below, SF7 | SF5 | 30 | 24 | 30 | 240 | 192 | 240 |
| Below, SF5 | SF6 | 30 | 22 | 30 | 240 | 156 | 240 |
| Below, SF7 | SF8 | 30 | 30 | 30 | 240 | 240 | 240 |
| Below, SF8 | SF9 | 30 | 30 | 30 | 240 | 240 | 240 |
| Below, SF9 | SF10 | 30 | 30 | 30 | 240 | 240 | 240 |
| All | All | 990 | 844 | 985 | 7,920 | 6,732 | 7,864 |

- **The blanking works:** 143 packets only arrive with it and 2 only without it. From eight starting points, it brings 14.3% of the sent packets (95% confidence 12.1 to 16.5%). With another SF on the neighbor channel, all 150 packets arrive, before 136.
- **SF8 to SF10 with the neighbor below:** the small loss is confirmed. From eight starting points, 3,821 instead of 3,840 of 3,840 packets arrive (95% confidence 0.0 to 1.1% fewer). Four different packets are concerned: 534 (SF8), 681 (SF9), 756 and 838 (SF10). Number 838 is lost from every starting point.
- **Lost packets:** three at SF5, one at SF6 and one at SF10. None of them was received with a wrong CRC, so they fail in the search, the synchronization or the header.
- **Wrong payloads with a valid CRC:** none, also from eight starting points. With `c95126a`, it is 6 there.
- **Receivers for one SF:** `lora_rx` with `channel_filter=True`, which now has the Blackman window too, gets 7,868 instead of 6,861 of 7,920 packets from the same recordings, from eight starting points. At SF5 with the neighbor below, it is 926 instead of 9 of 960, and at SF6 to SF10 6,390 instead of 6,352 of 6,400.
- **Neighbor's packets:** none of the 8,807 is accepted.
- **Load:** at most 28% of a core, recording included. No samples were lost.

## Sync word check with the phase of the preamble (`d0f6b2b`)

**Cause of the foreign packets.** `0x12` and the words that get through differ in one of the two sync symbols only. In the nine cases of the live test, this symbol was weak, and noise or the other packet was about as strong at the expected bin. The old check compared powers only. The phase tells them apart: upchirps and sync symbols of one transmitter lie on one phase line, whose slope is the carrier offset. In at least six of the nine cases, the symbol that was sent fits this line and the expected bin doesn't.

**The check.** `fits_other_sync_word()` in [frame_sync_impl.cc](lib/frame_sync_impl.cc) looks for the phase line with the highest energy of up to eight upchirps and both sync symbols, for the expected sync word and for others that differ in one symbol or have the highest bins in both. It allows a drift of up to 0.08 bins per symbol. A frame is rejected when another sync word has more energy by `MIN_OTHER_ENERGY_GAIN` times the noise.

- **Offset:** the sync symbols have the same offset in bins as the upchirps (2,329 of 2,329 packets). With an offset of one chip, the phase of a sync symbol also changes by 2π · value / 2^SF. With an offset of the carrier, it doesn't, see [below](#sync-word-check-with-a-wrong-carrier-offset-a6cf683).
- **Limits:** another symbol counts only with at least a quarter of the power of the expected one, because a fast drift would otherwise reject strong frames ([test 006](python/lora_sdr/qa_frame_sync.py)). It must also have at most twice the power of the strongest upchirp, or up to four times since `a6cf683` when hardly anything is left of the expected one. Use the upchirps after the fine corrections for this: with the values before them, two strong foreign frames got in.
- **Don't require a local peak** at the other symbol. Peaks between two bins are common, and in the recorded decisions this let about 60 times as many foreign packets through.

The strictness is a trade-off. With a margin of 0.5 instead of 1, the recorded decisions gave 12 instead of 14 foreign packets and lost 40 instead of 31 of 21,912 own ones.

| Fixed SF (`lora_rx`), soft decoding | `02b4d52` | `d0f6b2b` |
|---|---:|---:|
| Recordings near the limit, SF7, own packets, of 6,000 | 5,301 | 5,337 |
| Recordings near the limit, SF12, own packets, of 1,200 | 748 | 748 |
| The same SF7 recordings with RX `0x13` and `0x32`, of 12,000 | 16 | 3 |
| Simulated near the limit, SF5 to SF12, own packets, of 21,960 | 19,300 | 19,425 |
| The same with RX `0x13` and `0x32`, of 43,920 | 105 | 19 |

Test 007 in [qa_weak_frames.py](python/lora_sdr/qa_weak_frames.py) puts a signal as strong as the sync symbol at the expected bin, with a random phase. Without the check, 403 of 1,200 foreign packets were accepted and 400 of 600 own ones received. With it, it was 58 and 555.

## Sync word check with a wrong carrier offset (`a6cf683`)

With the check above, 9 of 98,784 simulated foreign packets still got through under a stronger packet of another SF. The recorded decisions show why:

| Cause | Packets | With `a6cf683` |
|---|---:|---|
| Integer carrier offset wrong by one bin | 4 | rejected |
| The sent sync symbol had more than twice the power of the upchirps | 1 | rejected |
| The expected symbol fits as well as the sent one, by chance | 4 | still accepted |

- **Carrier offset:** the other signal can move the single upchirp or the downchirps that give this offset. All symbols are then one bin off. The check took this for a time offset of one chip and turned the sync symbols by 90° and 180° at SF5, for `0x12`. The downchirps tell the two apart: a time offset moves them in the opposite direction to the upchirps, a carrier offset in the same.
- **Own packets:** the wrong turn also rejected some of them. In 93,482 recorded decisions about own packets at SF5 to SF10, the check now rejects 34 instead of 45.
- **Power:** a symbol of another sync word now counts with up to `MAX_CLEAR_OTHER_POWER` (4) times the power of the strongest upchirp, if it has at least `CLEAR_OTHER_POWER` (6) times the power of the expected one. Don't raise the limit in general: when another signal is at the place of another sync word, this would reject many more own packets (39% instead of 8% in the worst simulated case).
- **Not enough:** using the offset from `sync_pattern` instead of 0 as the value of the upchirps corrects most of the wrong carrier offsets, but not those from the ordinary path.

| Same signals before and after | Sent | `b88fc89` | `a6cf683` |
|---|---:|---:|---:|
| Foreign packets under a stronger packet of another SF | 98,784 | 9 | 4 |
| Foreign packets, other signals at SF5 to SF7 | 338,688 | 54 | 33 |
| Own packets of these signals | 56,448 | 55,355 | 55,363 |
| Own packets under a stronger packet of another SF | 41,160 | 31,455 | 31,460 |
| Own packets, all eight SFs at random times | 128,597 | 92,759 | 92,817 |
| Own packets in noise | 15,120 | 11,976 | 11,975 |

- **Noise:** the difference comes from two runs, with 2 more packets at SF5 and 3 fewer at SF9. The latter begins with an own packet that is no longer rejected. The search for the next preambles then uses other windows, and some borderline packets change.
- **Recordings:** all 20 recordings with the own sync word give the same packets with a valid CRC, and one gives a weak one more. Of the two foreign packets that got through in the recorded overlaps, one is left.
- **Live:** [one test](#live-test-of-the-choice-by-probability-79cfb63) with 460 weaker packets. No foreign packet was accepted, with or without this change.
- **Tests:** 011 and 012 in [qa_weak_frames.py](python/lora_sdr/qa_weak_frames.py). Each fails without its part of the change.

## End of the pattern search (`968d864`)

After a detection, [sync_pattern](lib/sync_pattern.cc) looks for the sync word and the downchirps in every window. In noise, a window often passes for a weak upchirp, so the search used to go on until the next detection. Meanwhile, `frame_sync` handles one window per call instead of up to 16.

Now the search ends after `MAX_UNCLEAR_WINDOWS` (12) windows in a row without a clear upchirp, which has more than `MIN_CLEAR_POWER` (4) times the noise in its window. Five of the 12 can be the pattern itself, the other seven are for disturbed upchirps. A preamble can still have any length, because each clear upchirp starts the count again.

| Load in % of one core | `0fd25b7` | With the limit |
|---|---:|---:|
| Noise, 1 MHz, a file at full speed | 37 | 19 |
| Noise, 1 MHz, at the pace of a radio | 90 | 82 |
| Traffic, 1 MHz, at the pace of a radio | 195 | 193 |
| Noise / traffic, 125 kHz, at the pace of a radio | 23 / 35 | 22 / 37 |

- **Choice of the limit:** in recorded searches it saves 98% of the windows in noise. Of 86,744 patterns found, it would have missed 20, all of them false ones.
- **Long preambles:** 8 to 512 upchirps at SF5 to SF11, near the sensitivity limit, partly with a stronger packet of another SF or a clock offset. Both versions received 12,504 of 20,240 packets, with the same number in each of the 177 runs. A limit that is too strict loses 5 to 12% with 32 and more upchirps.
- **Tests:** 008 (long weak preambles) and 009 (number of calls in noise) in [qa_weak_frames.py](python/lora_sdr/qa_weak_frames.py). Test 009 needs GNU Radio's performance counters and is skipped without them.

Compare loads only between runs that alternate between the versions. The same version differed by up to 10% from one session to the next.

## FFT plan in `fft_demod` (`f1b8b7c`)

[fft_demod](lib/fft_demod_impl.cc) calculated the FFT plan and allocated its buffers again for every symbol. Now it prepares them when the spreading factor changes. The FFT is the same.

- **Reception:** the block's output is identical in 32 settings (SF5 to SF12, hard decoding, block decoding, LLRs). In 13 replays of 11 live recordings, all 31,181 frames are identical and in the same order.
- **One SF, strong packets at 125 kHz:** SF7, SF10 and SF12 need 10 to 12% less CPU time with soft decoding, and 10 to 21% with hard decoding.
- **All eight SFs, traffic at the pace of a radio:** 195 → 189% of a core at 1 MHz, 39 → 37% at 125 kHz.
- **Test:** 006 in [qa_block_decoding.py](python/lora_sdr/qa_block_decoding.py) changes the spreading factor from frame to frame. It fails if an old plan is used.

## Merge of upstream `master` (`94fc086`)

Upstream `master` had four new commits: the fix for 1-byte payloads with CRC (#168), which this branch already had, faster soft decoding in `fft_demod` (#165), a fix of the simulation script (#164), and conda packages for 64-bit Linux only (#170).

- **Conflict in [fft_demod](lib/fft_demod_impl.cc):** the merge has upstream's faster loop, but with `bin_to_symbol()` of this branch. Upstream's formula there would lose the tolerance to a frequency that drifts down. `sf5-sf6` has the same solution (`7efd412`), and `multi-sf-rx` got it by merging `sf5-sf6` (`8842490`). Reception is unchanged on both.
- **Other branches:** `sf5-sf6` is merged into `better-sync` (`0d9186b`) and `soft-block-decoder` (`c6853ab`), which also brings the [fixed read in front of the input](#fixed-read-in-front-of-the-input-9240820). Only the test list in `python/lora_sdr/CMakeLists.txt` conflicted. `long-interleaving` got `master` itself (`ff87f86`), with the same conflict in `fft_demod`. All valid packets from the recordings are identical on the three branches, on `long-interleaving` checked at SF7 to SF12. `multi-sf-better-sync` needs nothing from these merges.
- **What gets faster:** only soft decoding of 4/4 and long interleaving. The receiver for one SF needs 12 to 18% less CPU time at SF7 and 19 to 24% less at SF10. The coding rates 4/5 to 4/8 are decoded as whole blocks, which the merge doesn't change.
- **Reception, recordings:** in 33 replays of 29 live recordings, 36,746 of 36,747 frames are identical. The other one is a damaged frame of another network with a wrong CRC. Two such frames also vary by a few bytes from run to run without the merge. The cause is fixed since `9240820`, see [below](#fixed-read-in-front-of-the-input-9240820).
- **Reception, 4/4 and long interleaving:** with the same noise near the sensitivity limit, both versions received the same 10,204 frames (SF7 and SF10, 56 combinations of coding rate and level).
- **Simulation script:** [tx_rx_simulation.py](apps/simulation/flowgraph/tx_rx_simulation.py) stopped with an error before and works now. It misses the last frame of each run.
- **Tests:** upstream's `qa_crc_verif.py` adds 3 tests. It mostly repeats [qa_crc.py](python/lora_sdr/qa_crc.py).

## Fixed read in front of the input (`9240820`)

The fix is `9240820` on `multi-sf-better-sync`, `c722b58` on `multi-sf-rx` and `f82f4bc` on `sf5-sf6`. `better-sync` and `soft-block-decoder` got it by merging `sf5-sf6`. Upstream `master` and `long-interleaving` don't have this error.

`refine_frac_offsets()` in [frame_sync](lib/frame_sync_impl.cc) could leave a time offset of more than half a chip. From 0.875 chips on, the first sample of each symbol was read in front of the input. When the input buffer is completely full, the block before has already overwritten that place, so the result depended on the timing of the blocks.

- **Who was affected:** mainly files at full speed and overloaded receivers, because the buffer is hardly ever full otherwise. In the recordings, 4 of 36,600 frames received with the own sync word had such an offset. In simulation, own packets only reach it when the carrier drifts by 2 to 4 bins.
- **Fix:** whole chips are moved into the read position. GNU Radio ignores a negative number of consumed samples. If moving the chips would need one, the offset is limited to half a chip instead.
- **Repeated runs:** 16 runs over the same section, with the input in random portions, gave 13 different results before and one after.
- **Reception, recordings:** in 33 replays of 29 live recordings, all valid packets of the own network are identical. One packet of another network with a valid CRC is no longer accepted.
- **Reception, simulation:** 14,130 of 17,950 packets, compared with 14,131 before (SF5, SF7, SF9 and SF12 at 51 levels, partly with carrier offsets of 22 to 31 kHz).
- **Test:** 029 in [qa_frame_sync.py](python/lora_sdr/qa_frame_sync.py) compares the symbols with a huge and a small input buffer. It fails without the fix.

## Fixed stop after a very short packet (`a39ffb1`)

One packet with an explicit header, no CRC and 1 byte at SF10 or SF11, or 1 to 2 bytes at SF12, stopped the receiver for its spreading factor until a restart. Such a payload doesn't fill the first interleaver block. [header_decoder](lib/header_decoder_impl.cc) gave out the rest of the block, which is only padding, as payload. `dewhitening` neither uses nor consumes it, so it never got any further.

- **Fix:** `header_decoder` gives out only the payload and its CRC. It is `64710f9` on `sf5-sf6`, merged as `a39ffb1` into this branch, `0f2a1e3` into `multi-sf-rx`, `e1f26ab` into `better-sync` and `f2b1355` into `soft-block-decoder`. `long-interleaving` has it as `6ce38dd`.
- **Multi-SF receiver before the fix:** only the spreading factor of the short packet stopped at first. In a mix of 48 packets, 16 of them very short, 23 arrived. When many more SF10 packets followed, the buffers of the stopped receiver filled up. After 320 s of dense traffic, the whole block took no more input and no spreading factor received anything.
- **With the fix:** all 48 packets arrive, and the block receives everything in 2,250 s of the same traffic.
- **Receiver for one SF:** 1,920 of 1,920 packets with mixed lengths arrive, compared with 1,496 before. In 33 replays of 29 live recordings at SF7 to SF12, all 30,617 frames are identical.
- **Implicit header:** very short packets also stopped upstream `master` and `long-interleaving`, because `frame_sync` expected about 1.8 billion more symbols. This branch and `sf5-sf6` never had that error. It is fixed in `6ce38dd` too. Upstream `master` still has these errors. A pull request should wait for [#174](https://github.com/tapparelj/gr-lora_sdr/pull/174), because the new test fails now and then without it.
- **Test:** [qa_short_frames.py](python/lora_sdr/qa_short_frames.py). Its third test covers this error.

## Common offset at SF11 and SF12 (`0ad21f9`)

At 125 kHz, SF11 and SF12 use low data rate optimisation (LDRO): only every fourth value is sent, so each value can be in any of four bins. Soft decoding took the highest of the four in every symbol on its own. That gave the noise four chances and lost up to half of the power of a symbol between two bins.

The carrier and the clock drift slowly, so all symbols of a block have about the same offset. `decode_block()` in [fft_demod](lib/fft_demod_impl.cc) now looks for the best block at each offset, in steps of half a bin, and takes the one with the highest metric. It tries seven offsets in frequency and three in time. The change is `8013afb` on `better-sync`.

| Same signals before and after | Sent | `afd672a` | `0ad21f9` |
|---|---:|---:|---:|
| Simulated in noise, SF11 / SF12 | 1,512 each | 1,037 / 1,127 | 1,130 / 1,190 |
| Simulated under a stronger packet of another SF, SF11 / SF12 | 2,940 each | 2,248 / 2,359 | 2,323 / 2,434 |
| Recording of the weak live packets, SF11 / SF12 | 90 each | 81 / 71 | 88 / 87 |
| Recording of the live overlaps, all weaker packets | 1,240 | 1,011 | 1,015 |

- **Where the gain is:** the SNR for 90% reception improves by only about 0.1 dB in this simulation, the SNR for 50% by 0.3 to 0.5 dB. It mixes all coding rates, and the payload of packets with long interleaving doesn't benefit. For one SF at 4/5, the level for 10% loss improves by 0.6 to 0.7 dB.
- **Unchanged:** all stronger packets, foreign packets, all eight SFs at random times, and noise. The other SFs use the common offset only for the first block, which is always at reduced rate from SF7 on, and receive practically the same as before. Hard decoding is the same code as before. All other live recordings give the same packets.
- **CPU load:** no measurable difference for all eight SFs (7.5% at 125 kHz and 60 → 59% at 1 MHz, traffic from a file). A receiver for SF12 alone needs 4 to 5% more.
- **Limit:** the carrier must drift slowly. When it swings by a full bin to both sides (30 Hz at SF12) up to three times during a packet, fewer packets arrive: 437 instead of 513 of 2,700, simulated with one SF. With swings of half a bin, more arrive than before.
- **Live test:** 0.66 dB better with weak packets at coding rate 4/5, see [above](#live-test-at-sf11-and-sf12-0ad21f9). A strong drift hasn't been tested live.
- **Test:** 007 in [qa_block_decoding.py](python/lora_sdr/qa_block_decoding.py).

## Second attempt after a wrong CRC (`277012b`)

Near the sensitivity limit, usually only one block of a damaged payload is wrong, and the right one had almost the same metric. With soft decoding, `fft_demod` now holds the payload blocks of a packet with CRC until its end. If the CRC is wrong, `crc_correction` in [crc_correction.cc](lib/crc_correction.cc) replaces one block by one of its 16 best candidates, if the CRC fits then. The change is `e87b64e` on `better-sync`. Since `79cfb63`, it chooses the block [in another way](#choice-by-probability-in-the-second-attempt-79cfb63).

| Same signals before and after | Sent | `babb7c1` | `277012b` | Wrong payload with a valid CRC |
|---|---:|---:|---:|---:|
| Simulated in noise | 15,120 | 11,732 | 11,976 | 3 → 5 |
| Simulated under a stronger packet of another SF | 41,160 | 31,007 | 31,455 | 7 → 12 |
| Simulated, all eight SFs at random times | 128,597 | 91,017 | 92,759 | 14 → 20 |
| Recording of the weak live packets | 1,620 | 1,102 | 1,226 | 0 → 1 |
| Recording of the live overlaps, weaker packets | 1,240 | 1,015 | 1,046 | 0 → 0 |
| Recording of the live test at SF11 and SF12 | 660 | 480 | 509 | 1 → 2 |

- **Where the gain is:** mostly below the level for 90% reception, which hardly changes in this simulation because it mixes all coding rates. For one SF at 4/5, the level for 10% loss improves by 0.3 to 0.5 dB (SF7 to SF12), at 4/6 by 0.4 dB, and at 4/7 and 4/8 by less than 0.1 dB. SF5 gains most in the live recording, 58 instead of 25 of 300.
- **Nothing lost:** each recording and each simulated level has at least as many right packets as before. Stronger packets, foreign packets and noise give the same results.
- **More wrong payloads:** every attempt is another chance for a wrong payload to pass the CRC. In the simulations, there are 13 more for 2,434 more right packets. Nearly all of them are wrong in the last two bytes only, see [below](#wrong-payloads-with-a-valid-crc).
- **Rules against that, until `79cfb63`:** nothing is replaced when there are as many close candidates as in noise, or when a second one that fits is about equally good. At the end of a packet, the list of candidates must also be long enough to see such a second one.
- **CPU load:** 7.3 → 6.9% at 125 kHz and 59 → 55% at 1 MHz, traffic from a file. The payload is now passed on in one piece, so the blocks after `fft_demod` wake up less often. The attempts themselves take no measurable time.
- **Unchanged:** hard decoding, packets without a CRC, 4/4 and long interleaving.
- **Limit:** only one block can be replaced.
- **Mark:** since `3d7f0a4`, the output tells which packets were corrected, see [below](#mark-for-corrected-packets-3d7f0a4).
- **Live test:** 0.33 dB better with weak packets at coding rate 4/5, see [above](#live-test-of-the-second-attempt-277012b).
- **Earlier experiment:** a version tried offline at `546430a` replaced single Hamming codewords at the eight least-confident payload positions. It recovered 67 more packets from 600 CRC failures, but also accepted one wrong one. Replacing whole blocks and rejecting unclear cases gives a better ratio. Keep checking every change against the exact transmitted bytes, on held-out signals.
- **Tests:** 008 to 010 in [qa_block_decoding.py](python/lora_sdr/qa_block_decoding.py) and 010 in [qa_weak_frames.py](python/lora_sdr/qa_weak_frames.py).

## Choice by probability in the second attempt (`79cfb63`)

Several blocks can make the CRC fit: by accident, as many are tried, or because the CRC doesn't cover the last two bytes of the payload. The first rule had fixed limits for this and a list of 16 candidates per block, which often didn't contain the right one. Now `crc_correction::correct()` in [crc_correction.cc](lib/crc_correction.cc) estimates how likely each candidate is:

- **Weight:** a candidate has the weight exp(−5 · distance), with the distance of its metric to the one of the best block.
- **Decision:** the most likely candidate that makes the CRC fit is taken if it has at least 99.5% of the total weight. The total is the weight of all candidates that fit, plus the share of all possible packets that would fit by accident (1 in 65,536).
- **Noise and destroyed packets:** many blocks are about equally likely there, so that share is high, and nothing is replaced.
- **Candidates:** up to 256 per block, from a search with more values than before. It only runs when the CRC is wrong. For this, the metrics of all blocks are kept until the end of the packet, up to about 17 MB for 255 bytes at SF12.

The change is `55be9de` on `better-sync`. The rule was chosen on one half of 1.4 million simulated packets for one SF, with random contents and lengths, and checked on the other half. There, the second attempt recovers 58,444 instead of 53,490 packets of 678,500, with 63 instead of 116 wrong payloads.

| Same signals before and after | Sent | `a6cf683` | `79cfb63` | Wrong payload with a valid CRC |
|---|---:|---:|---:|---:|
| Simulated in noise | 15,120 | 11,975 | 12,013 | 5 → 3 |
| Simulated under a stronger packet of another SF | 41,160 | 31,460 | 31,558 | 12 → 12 |
| Simulated, all eight SFs at random times | 128,597 | 92,817 | 92,855 | 19 → 17 |
| Recording of the weak live packets | 1,620 | 1,227 | 1,242 | 1 → 1 |
| Recording of the live overlaps, weaker packets | 1,240 | 1,046 | 1,039 | 0 → 0 |
| Recording of the live test at SF11 and SF12 | 660 | 509 | 525 | 2 → 1 |
| Recording of the live test of the second attempt | 2,575 | 1,864 | 1,912 | 5 → 4 |

- **Not better everywhere:** the new rule is more careful in some cases, so each larger set of signals also has packets that only the first one recovers. In the live overlaps, there are more of them (10) than new ones (3).
- **Unchanged:** the number of decoded frames, stronger packets, foreign packets and noise.
- **CPU load:** for recordings from a file, 3.5% of a core with weak packets, as before, and 6.2 instead of 6.0% with overlaps. One packet with a wrong CRC takes at most 17 ms at SF5 to SF9, and 89 ms at SF12 with 255 bytes at 4/8. It lasts 14 s then.
- **Setting:** `MIN_PROBABILITY` is a trade-off. In the simulations for one SF, both halves together, 99% gives 5% more recovered packets than 99.5% and 176 instead of 130 wrong payloads, 99.8% gives 9% fewer and 90. The slope of 5 hardly matters: 4 to 7 give similar results.
- **Wrong payloads that remain:** most have a valid CRC already without a second attempt, 197 of 260 in the second half of these simulations.
- **Live test:** 0.06 dB better than the fixed limits with weak packets at coding rate 4/5, see [above](#live-test-of-the-choice-by-probability-79cfb63).
- **Tests:** 009, 012 and 013 in [qa_block_decoding.py](python/lora_sdr/qa_block_decoding.py). 012 fails with the first rule, and leaving out the share of accidental fits makes 013 fail.

## Mark for corrected packets (`3d7f0a4`)

A packet corrected by the [second attempt](#second-attempt-after-a-wrong-crc-277012b) is more likely to be wrong than others with a valid CRC. The `frame_info` tag after `crc_verif` and the `pdu` message now have `crc_corrected` next to `crc_valid`. It is true if the CRC only fits since a block was replaced. The change is `a29aa4f` on `better-sync`. `b88fc89` adds it to the line that the Multi-SF receiver prints: `CRC valid (second decoding attempt)`.

The recordings of the [live test](#live-test-of-the-second-attempt-277012b) near the limits give exactly the same packets as before. The 246 packets that only the second attempt recovers are marked, and no others:

| Packets with a valid CRC | Received | Wrong payload |
|---|---:|---:|
| Marked | 246 | 3 |
| Other weak packets | 1,621 | 2 |
| Stronger packets of overlaps | 2,712 | 0 |

- **With the later rule (`79cfb63`):** none of the 298 marked packets of its [live test](#live-test-of-the-choice-by-probability-79cfb63) is wrong, and 3 of the 4,098 others.
- **Use:** an application can check marked packets more strictly, or drop them. Without them, it gets the same packets as without the second attempt.
- **When it is there:** in every packet with a CRC, like `crc_valid`. With hard decoding, 4/4 and long interleaving it is always false, as there is no second attempt.
- **Compatibility:** code that compares the whole dictionary sees one more entry.
- **How it gets there:** the `frame_info` tag at the start of a packet is made before the payload is decoded. So `fft_demod` adds the result to the tag of the payload, and `header_decoder` and `dewhitening` pass it on as a tag of its own, `crc_corrected`.
- **Tests:** 011 in [qa_block_decoding.py](python/lora_sdr/qa_block_decoding.py), 004 in [qa_crc_verif.py](python/lora_sdr/qa_crc_verif.py), 010 in [qa_weak_frames.py](python/lora_sdr/qa_weak_frames.py), 004 and 012 in [qa_multi_sf.py](python/lora_sdr/qa_multi_sf.py).

## Pulses set to zero (`80c9329`)

In a [live test](#live-test-of-the-check-for-pulses-c95126a) next to a strong neighbor, hardly any SF5 packet arrived with an SF5 neighbor below the channel, although the search for a preamble no longer took the pulses for upchirps.

**Cause.** A pulse lasts about a fifth of a symbol at SF5 and is stronger than the packet. With known time, carrier and content of the packets, 65% of the data symbols are wrong while the neighbor sends, and none without it. At SF6, it is 13%, and 28% with an SF5 neighbor.

**Fix (`acdd1a0` on `better-sync`).** A LoRa signal has the same power in the whole symbol, so a short part with much more power comes from something else. The new class [pulse_finder](lib/pulse_finder.h) finds these parts: they have a sample with more than 12 times the median power of the symbol (`MIN_PEAK`) and go on for as long as the power is above 4 times the median (`MIN_POWER`). They are set to zero in two places, in the search and the synchronization (`blank_pulses()` in [frame_sync](lib/frame_sync_impl.cc)) and in the data symbols ([fft_demod](lib/fft_demod_impl.cc)). Either place alone isn't enough: with a receiver for SF5 only, 283 of 300 packets arrive with both, 63 and 101 with one of them, and 7 without.

| Same signals | Sent | `c95126a` | `80c9329` |
|---|---:|---:|---:|
| Third live test, neighbor with the same SF, eight starting points | 6,560 | 5,147 | 6,459 |
| Of these, SF5 with the neighbor below | 1,200 | 27 | 1,131 |
| Of these, SF5 with the neighbor above | 480 | 334 | 480 |
| Third live test, neighbor with another SF, eight starting points | 1,920 | 1,793 | 1,920 |
| First live test, 150 kHz away, four starting points | 4,800 | 4,770 | 4,797 |
| Second live test, 150 kHz away, eight starting points | 4,720 | 4,680 | 4,677 |
| Second live test, 200 kHz away, eight starting points | 2,560 | 2,560 | 2,560 |
| All three tests, SF6 with the neighbor below | 3,040 | 2,934 | 3,025 |
| All three tests, SF8 to SF10 with the neighbor below | 2,640 | 2,638 | 2,610 |
| Simulated, 150 kHz away, 24 to 54 dB stronger | 5,040 | 4,484 | 4,874 |
| Simulated, 200 kHz away, 42 to 66 dB stronger | 4,200 | 3,966 | 4,045 |
| Weak live packets, carrier 7 kHz off, eight recordings | 8,199 | 6,034 | 5,993 |
| Weak live packets, carrier 0, 15 and 27 kHz off, five recordings | 4,635 | 3,496 | 3,483 |
| Weaker packets of live overlaps, seven recordings | 2,820 | 2,436 | 2,436 |
| Weaker packets of overlaps, 56 SF pairs, simulated | 41,160 | 31,406 | 31,399 |
| TX `0x12`, six foreign RX words during overlaps | 98,784 | 7 | 7 |

- **Weak packets:** the sensitivity is 0.02 dB lower at 7 kHz (95% confidence 0.00 to 0.04 dB). At 0, 15 and 27 kHz, the difference isn't significant. The highest noise sample of a symbol sometimes is above the limit too.
- **SF8 to SF10 with the neighbor below:** 28 fewer packets arrive (95% confidence 5 to 57). Eight different packets are concerned. The [live test](#live-test-of-the-blanking-of-pulses-512abfd) shows a loss of this kind again. The reason isn't known yet.
- **Still lost at SF5:** 8 of the 150 packets with the neighbor below, from every starting point. Their data symbols can be read, so they fail in the search or the synchronization.
- **Wrong payloads with a valid CRC:** none in the third live test, before 14.
- **Stronger packets:** 13 instead of 25 of 183,140 are lost in the simulated overlaps. In the live recordings, all arrive as before.
- **Choice of the limits:** a limit of 8 costs 0.1 dB with weak packets, and 16 brings fewer packets next to the neighbor (6,323). 14 gives the same as 12 within chance. With the first limit alone, 31,176 of 41,160 weaker packets arrive in the simulated overlaps: only those samples of a longer signal are removed where the wanted signal adds to it, and the rest cancels it. Second limits from 2 to 6 give the same.
- **Check for pulses of `c95126a`:** it is still there, but its test also passes without it now.
- **Live:** see the [live test](#live-test-of-the-blanking-of-pulses-512abfd).
- **Load:** from a file at 125 kHz, noise takes 3.1% of a core (before 2.5%), overlaps 7.3% (6.6%) and weak packets 3.7% (3.2%).
- **Checks:** 138 of 138 tests pass. Tests: 016 and 017 in [qa_channel_filter.py](python/lora_sdr/qa_channel_filter.py). The first one fails without the blanking, the second one with the first limit alone.

**Receivers for one SF (`512abfd`).** What the first filter leaves of a very strong neighbor can look like a preamble when its pulses are gone. The Multi-SF receiver has had a Blackman window there since `3ee48c0`, and `lora_rx` has it since `e6dad23`. In a simulation with a neighbor 52 dB above the noise, 377 of 400 frames arrive at SF7 with the blanking and the Hamming window, and all 400 with the Blackman window. In the third live test, from four starting points, `lora_rx` with `channel_filter=True` gets 4,197 of 4,240 packets with both changes, before 3,566. The [single-SF report](docs/single_sf_sensitivity.html) has the details. The last packet of a recording now needs up to 70 chips after its end. Test: 018 in [qa_channel_filter.py](python/lora_sdr/qa_channel_filter.py).

## Pulses from a neighbor channel (`c95126a`)

Two live tests [next to a strong neighbor channel](#live-test-of-the-deeper-channel-filter-3ee48c0) lost packets at SF6, and fewer at SF7, when the neighbor was below the channel.

**Cause.** At the end of each chirp, when the frequency jumps back, the LR1110 sends a short pulse. 90 to 190 kHz above its carrier, it is 27 dB below the signal, and on the other side 40 to 45 dB. An ideal chirp has such pulses on both sides, at about 21 to 23 dB. With the neighbor below, the pulse is in the wanted channel, about 12 dB stronger than the wanted packets, where no channel filter can remove it. With the same SF, it comes once per symbol and in the same bins. The search for a preamble took these pulses for upchirps, and `frame_sync` missed the wanted packet while it followed them. A receiver for this SF alone loses the same packets.

**Fix (`01378be` on `better-sync`).** A whole chirp has its power in one or two bins, a pulse in many. In [frame_sync](lib/frame_sync_impl.cc), a preamble now only counts when the mean power 2.5 to 4 bins beside the peak is at most a quarter of the peak, both without the noise (`is_wide_peak()`, `MAX_POWER_BESIDE_PEAK`). In these recordings, it was at most 21% for the right preambles and mostly 30 to 80% for the pulses. The power of the last windows is stored anyway, so this needs no additional FFT.

| Same signals | Sent | `3ee48c0` | `c95126a` |
|---|---:|---:|---:|
| First live test, 150 kHz away, four starting points | 4,800 | 4,707 | 4,770 |
| Second live test, 150 kHz away, eight starting points | 4,720 | 4,611 | 4,680 |
| Of both, SF6 with the neighbor below | 1,440 | 1,330 | 1,404 |
| Of both, SF7 with the neighbor below | 1,200 | 1,164 | 1,184 |
| Second live test, 200 kHz away, eight starting points | 2,560 | 2,560 | 2,560 |
| Simulated, 150 kHz away, 24 to 54 dB stronger | 5,040 | 4,469 | 4,484 |
| Simulated, 200 kHz away, 42 to 66 dB stronger | 4,200 | 3,961 | 3,966 |
| Weak live packets, carrier 7 kHz off, eight recordings | 8,199 | 6,032 | 6,034 |
| Weak live packets, carrier 0, 15 and 27 kHz off, five recordings | 4,635 | 3,498 | 3,496 |
| Weaker packets of live overlaps, seven recordings | 2,820 | 2,437 | 2,436 |
| Weaker packets of overlaps, 56 SF pairs, simulated | 41,160 | 31,404 | 31,406 |
| TX `0x12`, six foreign RX words during overlaps | 98,784 | 7 | 7 |

- **Next to the strong neighbor:** 63 more packets arrive in the first test (95% confidence 27 to 103) and 69 in the second (24 to 117).
- **Receivers for one SF:** `lora_rx` with `channel_filter=True` gets 9,566 instead of 9,462 of 9,600 packets of the first test, from eight starting points. In the second one, it is 4,657 instead of 4,637 of 4,720, which can be chance.
- **SF5:** in a simulation with a neighbor 32 dB stronger and without pauses, 786 instead of 580 of 1,000 frames arrive.
- **Choice of the limit:** with a receiver for the wanted SF only, limits of 0.15, 0.2, 0.25 and 0.3 give 4,724, 4,731, 4,738 and 4,715 of 4,800 packets at SF6 and SF7, and 4,567 without the check. Using only the side with less power brings no more.
- **Load:** unchanged. From a file at 125 kHz, noise takes 2.4% of a core (before 2.4%), overlaps 6.4% (6.7%) and weak packets 3.1% (3.0%).
- **Still lost:** 36 of the 1,440 packets at SF6 with the neighbor below. In the cases looked at, the receiver doesn't detect them. A false detection just below the limit can also still cost a packet. Since [`80c9329`](#pulses-set-to-zero-80c9329), all 1,440 arrive.
- **Checks:** 136 of 136 tests pass. Test: 015 in [qa_channel_filter.py](python/lora_sdr/qa_channel_filter.py), which fails without the check.
- **Live:** see the [live test](#live-test-of-the-check-for-pulses-c95126a).

## Channel filter that lowers other channels more (`3ee48c0`)

In a [live test](#live-test-with-a-strong-neighbor-channel-fa8d688), a signal 150 kHz away and 39 dB stronger got through the filter for finding frames. The receivers for SF10 and SF12 took what was left of it for frames and missed the wanted ones. The filter now has a Blackman window instead of the Hamming window of `firdes.low_pass`, with the same cutoff (0.54 of the bandwidth) and transition (0.2). It lowers this signal by 85 instead of 59 dB on average, with 67 instead of 49 taps.

| Same signals | Sent | Hamming (before) | Blackman (now) |
|---|---:|---:|---:|
| Live test with a strong neighbor, four starting points | 4,800 | 4,645 | 4,707 |
| Of these, SF10 and SF12 | 480 | 394 | 472 |
| Of these, SF6 to SF9 | 4,320 | 4,251 | 4,235 |
| Simulated, 150 kHz away, 24 to 54 dB stronger | 5,040 | 4,460 | 4,469 |
| Simulated, 200 kHz away, 42 to 66 dB stronger | 4,200 | 3,857 | 3,961 |
| Weak live packets, carrier 7 kHz off, eight recordings | 8,199 | 6,009 | 6,032 |
| Weak live packets, carrier 0, 15 and 27 kHz off, five recordings | 4,635 | 3,498 | 3,498 |
| Weaker packets of live overlaps, seven recordings | 2,820 | 2,443 | 2,437 |
| Weaker packets of overlaps, 56 SF pairs, simulated | 41,160 | 31,385 | 31,404 |
| TX `0x12`, six foreign RX words during overlaps | 98,784 | 7 | 7 |

- **Next to the strong neighbor:** 62 more packets arrive (95% confidence 15 to 112). None of the neighbor's packets is received any more, before 8.
- **Weak packets:** the sensitivity differs by at most 0.01 dB at each carrier offset (95% confidence up to 0.08 dB). A calculation gives the same.
- **Stronger packets:** 24 instead of 35 of 183,140 are lost in the simulated overlaps. In the live recordings, all arrive as before.
- **Wrong payloads with a valid CRC:** 15 instead of 12 in all live recordings of the table.
- **Load:** unchanged. From a file at 125 kHz, noise takes 2.4% of a core (before 2.5%), overlaps 6.7% (6.6%) and weak packets 3.0% (3.1%).
- **Not changed:** the filter around the carrier in [centred_filter.cc](lib/centred_filter.cc) keeps its Hamming window. A Blackman window there receives no more and takes 5% more computing time with overlaps. `lora_rx` for one SF didn't need the change then: with its cutoff of 0.5, it received 4,735 instead of 4,734 of the 4,800 packets. Since the pulses are set to zero, it does, and has this window [since `512abfd`](#pulses-set-to-zero-80c9329).
- **Alternative:** a Kaiser window (7.0) with a transition of 0.26 needs only 51 taps and receives about the same, but lowers the near edge of the other channel less.
- **Checks:** 135 of 135 tests pass. Test: 015 in [qa_multi_sf.py](python/lora_sdr/qa_multi_sf.py), which fails with the Hamming window. Test 014 there now has 300 instead of 150 frames per SF, because other noise was enough to miss its limit.
- **Live:** see the [live test](#live-test-of-the-deeper-channel-filter-3ee48c0).

First trials with other filters and the recording of the first live test next to a strong neighbor, from four starting points:

| First filter, cutoff / transition | Receiver | Taps | SF10, neighbor above | All |
|---|---|---:|---:|---:|
| 0.54 / 0.2, Hamming (before) | Multi-SF | 49 | 102 of 160 | 4,645 of 4,800 |
| 0.54 / 0.2, Blackman (now) | Multi-SF | 67 | 156 | 4,707 |
| 0.54 / 0.2, Hamming | one SF | 49 | 102 | 4,645 |
| 0.5 / 0.2, Hamming | one SF | 49 | 160 | 4,734 |
| 0.56 / 0.12, Hamming (before `c2609d8`) | one SF | 81 | 157 | 4,506 |

## Neighbor channel with the same SF (`fa8d688`)

With the [search for weak preambles](#search-for-weak-preambles-beside-the-channel-bcf6843), the simulation lost about 1% more packets next to a much stronger signal 150 kHz away.

**Cause.** The carrier search moves the filter up to 1/4 of the bandwidth towards the neighbor, which lets a part of each of its chirps through. With the same SF, these pieces repeat from symbol to symbol and pass for two network identifiers and two downchirps. The receiver takes them for the end of a preamble, starts there and misses the wanted packet. 122 of 144 such false ends were within the neighbor's own preambles.

**Fix (`4f00eb8` on `better-sync`).** A whole chirp has its power in one or two bins, a piece has a wide peak. In [sync_pattern](lib/sync_pattern.cc), the four symbols together now need at least twice the mean power of the bins 2 and 3 beside them (`MIN_SHARPNESS`). In the logged cases, all false ends were below 2 and the right ones above 2.5, weak packets included. The rule also applies to the normal search.

| Simulated, stronger signal without pauses | Sent | `bc8cc70` | `bcf6843` | `fa8d688` |
|---|---:|---:|---:|---:|
| 150 kHz away, 24 to 54 dB stronger | 5,040 | 4,450 | 4,391 | 4,460 |
| Of these, with the same SF (SF7, SF10) | 2,016 | 1,821 | 1,755 | 1,823 |
| 200 kHz away, 42 to 66 dB stronger | 4,200 | 3,841 | 3,848 | 3,857 |
| Weaker packets of overlaps, 56 SF pairs | 41,160 | 31,235 | 31,385 | 31,385 |
| Stronger packets in these overlaps | 183,140 | 183,122 | 183,102 | 183,105 |
| TX `0x12`, six foreign RX words during overlaps | 98,784 | 5 | 7 | 7 |

- **New signals:** the rule was chosen with some of the signals of the first rows. With others (one SF at a time, 11 SF pairs, 150 and 175 kHz, normal and inverted IQ), 19,664 instead of 19,383 of 20,832 packets arrive. Without the carrier search, it is 19,619, before 19,536.
- **Choice of the limit:** 1.5, 2 and 3 gave 3,441, 3,448 and 3,444 of 4,032 packets. With 3, a weak packet of a live recording was lost.
- **Recordings:** the six recordings of the [live test](#live-test-of-the-search-for-weak-preambles-bcf6843) near the limits give exactly the same packets as before.
- **Load:** unchanged. From a file at 125 kHz, noise takes 2.5% of a core (before 2.4%), overlaps 6.6% (6.6%) and weak packets 3.1% (3.0%).
- **Checks:** 134 of 134 tests pass. Test: 014 in [qa_channel_filter.py](python/lora_sdr/qa_channel_filter.py), which fails without the rule.
- **Live test:** 1,164 instead of 1,091 of 1,200 packets next to a neighbor 36 or 39 dB stronger, see [above](#live-test-with-a-strong-neighbor-channel-fa8d688).

## Search for weak preambles beside the channel (`bcf6843`)

The last symbols of the preamble tell the receiver which network a packet belongs to and where its header begins. Many weak packets were lost because the receiver noticed the preamble, but did not recognize these symbols behind the filter around the channel. Two changes help:

- **Lower limit (`f6193fa`):** [sync_pattern](lib/sync_pattern.cc) accepts weaker symbols, `FALSE_RATE` is 1e-3 instead of 1e-5. This is always active.
- **Carrier search (`e7e4de3`):** when the normal search reaches 70% of its limit, `search_carriers()` in [frame_sync](lib/frame_sync_impl.cc) searches again in the unfiltered input, with filters around five carriers from −1/4 to 1/4 of the bandwidth. The stored preamble is then filtered again around the carrier found. `carrier_search=False` switches it off.

| Recordings of three live tests | Carrier off by | Sent | `bc8cc70` | Lower limit | Both (`bcf6843`) | Gain (95% confidence) |
|---|---|---:|---:|---:|---:|---:|
| Weak packets | 7 kHz | 4,617 | 2,945 | 3,058 | 3,128 | 0.12 dB (0.09 to 0.15) |
| Weak packets | 15 kHz | 927 | 659 | 688 | 756 | 0.47 dB (0.34 to 0.63) |
| Weak packets | 27 kHz | 927 | 544 | 603 | 767 | 1.07 dB (0.91 to 1.24) |
| Weaker packets of overlaps | 3 or 7 kHz | 1,380 | 1,193 | 1,219 | 1,223 | not calculated |
| Weaker packets of overlaps | 23 or 27 kHz | 260 | 172 | 184 | 206 | not calculated |

| Simulated | Sent | `bc8cc70` | `bcf6843` |
|---|---:|---:|---:|
| Weaker packets of overlaps, 56 SF pairs | 41,160 | 31,235 | 31,385 |
| Stronger packets in these overlaps | 183,140 | 183,122 | 183,102 |
| Packets with a stronger signal 150 or 200 kHz away | 9,240 | 8,291 | 8,239 |
| TX `0x12`, six foreign RX words during overlaps | 98,784 | 5 | 7 |

- **Large offsets:** at 27 kHz, the receiver needs 0.4 dB more signal than at 7 kHz, before 1.2 dB. 113 of the 927 packets there are not found at all, before 337. At 7 kHz, it is 121 instead of 182.
- **Overlaps:** the tolerance to the other packet changes by 0.03 dB on average in the simulation (−0.02 to 0.11 dB).
- **Cost in the middle of the channel:** five more searches find a wrong end more often. In a simulation with one SF and the carrier less than 4 kHz off, 5,887 instead of 5,910 of 6,000 packets arrive (SF5 to SF9), and 5,877 instead of 5,909 with 16 upchirps. It was twice as much before this rule: when the normal search finds the end and the carrier is within 1/16 of the bandwidth of the middle, its result stays. A higher limit for the five carriers would avoid the rest, but costs more packets beside the channel. The [live test](#live-test-of-the-search-for-weak-preambles-bcf6843) didn't show this loss.
- **Cost with a strong neighbor:** with a signal 150 kHz away that is 24 to 54 dB stronger and has no pauses, 4,391 instead of 4,450 of 5,040 packets arrive (4,441 with `carrier_search=False`). Most of them are lost when the neighbor uses the same SF. At 200 kHz, it is 3,848 instead of 3,841 of 4,200. This is solved since `fa8d688`, see [above](#neighbor-channel-with-the-same-sf-fa8d688).
- **Stronger packets:** 38 instead of 18 are lost in the simulated overlaps. Nearly all the additional ones are SF5 packets above SF10, also because of the carrier search. Since `fa8d688`, it is 35. In the recordings, the number is the same as before.
- **Wrong payloads with a valid CRC:** 4 in the recordings, before 5.
- **Load:** at the simulated pace of a radio, noise takes 36% of a core instead of 32% at 125 kHz, and 79% instead of 76% at 1 MHz. Traffic takes 44% as before, and 183% instead of 180%. Two runs of one version differ by up to 8%. From a file, a recording with many overlaps takes about 18% more computing time with the carrier search than without it.
- **Limit:** a carrier more than 1/4 of the bandwidth off can't be found, because the downchirps don't tell it unambiguously.
- **Checks:** 133 of 133 tests pass. Tests: 011 to 013 in [qa_channel_filter.py](python/lora_sdr/qa_channel_filter.py), 013 in [qa_weak_frames.py](python/lora_sdr/qa_weak_frames.py), 014 in [qa_multi_sf.py](python/lora_sdr/qa_multi_sf.py). The search also helps with inverted IQ and with 2, 4, 8 and 16 samples per chip.
- **Live test:** the settings were chosen with these recordings. New packets confirmed the gain: 0.13 dB at 7 kHz, 0.35 dB at 15 kHz and 1.07 dB at 27 kHz, see [above](#live-test-of-the-search-for-weak-preambles-bcf6843).

## Filter around the carrier (`bc8cc70`)

The filter in front of the receivers is around the channel, but the carrier of a packet can be beside the middle of it. Now each receiver uses that filter only to find a packet. The preamble tells it where the carrier is, and it takes header and payload through a narrower filter around the carrier, with a cutoff of 0.5 and a transition of 0.1 of the bandwidth ([centred_filter.cc](lib/centred_filter.cc)). `channel_filter=False` switches off both.

| Same signals, complete block | Sent | One filter (`c2609d8`) | Both filters (`bc8cc70`) |
|---|---:|---:|---:|
| Weak live packets, eight recordings | 8,325 | 5,792 | 6,141 |
| Weaker packets of live overlaps, six recordings | 3,350 | 2,931 | 2,927 |
| Weaker packets of overlaps, simulated (56 SF pairs) | 41,160 | 31,393 | 31,235 |
| Stronger signal 150 or 200 kHz away, simulated | 7,392 | 6,278 | 6,443 |
| Packets at normal levels, five recordings | 632 | 632 | 632 |
| Foreign packets that get through, simulated | 98,784 | 5 | 5 |

| Weak live packets, by carrier offset | Sent | One filter | Both filters | Gain |
|---|---:|---:|---:|---:|
| Carrier on the channel | 5,535 | 3,672 | 3,795 | 0.08 dB |
| 7 kHz off, as in these recordings | 5,535 | 3,458 | 3,726 | 0.17 dB |
| 15 kHz off | 5,535 | 2,710 | 3,411 | 0.43 dB |
| 31 kHz off | 5,535 | 719 | 2,181 | 1.12 dB |

The second table is with a receiver for each SF alone and a prototype with the same filters. The first filter was shifted to get the offsets.

- **Weak packets:** 412 packets only arrive with both filters, and 63 only with one. With a large offset, the preamble was the limit, because it still came through the first filter. The [search for weak preambles](#search-for-weak-preambles-beside-the-channel-bcf6843) improves this.
- **Overlaps:** the tolerance to the other packet is 0.03 dB lower in the simulation, where the carriers are 1.5 to 3 kHz off. The message of `bc8cc70` says "without an offset", which is wrong. In the live recordings, 16 additional packets arrive and 20 others no longer do.
- **Load:** the second filter works only on the symbols of packets. From a file, traffic takes 8.8% instead of 7.2% of a core at 125 kHz, and 71% instead of 57% at 1 MHz (11 times real time). Noise takes the same within the scatter. At the simulated pace of a radio, traffic takes 38% instead of 36%, and 174% instead of 159%.
- **One block for both signals:** `frame_sync` needs the filtered signal and the unfiltered one with the same delay. With a filter and a delay side by side, all receivers woke up several times as often, and a recording at 125 kHz took 71% instead of 37% of a core at the pace of a radio. The block `channel_filter` gives out both together, and the same recording takes 40%. Measure such changes at the pace of a radio, because a run from a file doesn't show this.
- **Checks:** 128 of 128 tests pass. All 19 recordings through the new build give exactly the frames of the comparison. Tests: [qa_channel_filter.py](python/lora_sdr/qa_channel_filter.py), 013 in [qa_multi_sf.py](python/lora_sdr/qa_multi_sf.py).
- **Live test:** 0.15 dB better with weak packets at 7 kHz, 0.41 dB at 15 kHz and 0.57 dB at 27 kHz, see [above](#live-test-of-the-filter-around-the-carrier-bc8cc70).

## Channel filter with a lower cutoff (`c2609d8`)

Since `bc8cc70`, this is the first of [two filters](#filter-around-the-carrier-bc8cc70). The filter in front of the receivers now has a cutoff of 0.54 instead of 0.56 of the bandwidth and a transition of 0.2 instead of 0.12 (`firdes.low_pass` in [lora_sdr_lora_rx_multi_sf.py](python/lora_sdr/lora_sdr_lora_rx_multi_sf.py)). The lower cutoff lets less noise in. The wider transition loses less signal when the carrier is off.

| Same signals, cutoff / transition | Sent | 0.56 / 0.12 (before) | 0.54 / 0.2 (now) | 0.5 / 0.2 | 0.5 / 0.1 |
|---|---:|---:|---:|---:|---:|
| Weak live packets, carrier on the channel | 3,690 | 2,379 | 2,551 | 2,675 | 2,711 |
| Carrier 7 kHz off, as in the live tests | 3,690 | 2,266 | 2,410 | 2,494 | 2,468 |
| 15 kHz off | 3,690 | 1,877 | 1,925 | 1,928 | 1,726 |
| 31 kHz off | 3,690 | 518 | 558 | 438 | 340 |
| Weak packets through the complete block, four recordings | 2,520 | 2,022 | 2,082 | 2,111 | 2,111 |
| Weaker packets of overlaps, five recordings | 2,890 | 2,541 | 2,529 | 2,488 | 2,495 |
| Simulated under a stronger packet of another SF | 41,160 | 31,558 | 31,393 | 30,964 | not run |

The first four rows are from the live tests of 28 and 29 December, with a receiver for each SF alone. The filter was shifted to get the offsets.

- **Weak packets:** 0.13 dB better at 7 kHz, 0.16 dB without an offset, 0.05 dB at 15 and 31 kHz. A calculation of the signal and noise after the filter gives the same within 0.1 dB, so new filters can be calculated first (`theory.py`).
- **Overlaps:** the other packet is the limit there and not the noise, so a narrower filter only takes signal away. The new one costs 0.03 dB of the tolerance to it, a cutoff of 0.5 with the same transition 0.12 dB. In the live recordings, 40 additional packets arrive and 52 others no longer do, which can be chance.
- **Neighboring channels:** a signal 200 kHz away and up to 54 dB stronger disturbs no more than before, and one 150 kHz away slightly less (simulated, SF5, SF7 and SF10). At 66 dB and 200 kHz, some more packets are lost. A later [live test](#live-test-with-a-strong-neighbor-channel-fa8d688) showed that a neighbor 150 kHz away and 39 dB stronger costs more packets at SF10 than with the previous filter, but fewer in total. This is solved since [`3ee48c0`](#channel-filter-that-lowers-other-channels-more-3ee48c0), which has another window.
- **Unchanged:** all 632 packets recorded at normal levels arrive. 5 instead of 4 of 98,784 foreign packets get through. The CPU load of the filter is about 0.1% of a core at 125 kHz with both.
- **Checks:** 117 of 117 tests pass. Five recordings through the new build give exactly the frames of the comparison.
- **Live test:** 0.13 dB better with weak packets at coding rate 4/5, see [above](#live-test-of-the-channel-filter-c2609d8).

## Hang at SF5 and SF6 on other branches (`c10db2c`)

This branch and `sf5-sf6` aren't affected. Upstream `master` and `long-interleaving` stopped working at the first frame with an explicit header at SF5 or SF6. The first block has only 3 or 4 codewords there, but the header needs 5. `header_decoder` then published an invalid header again and again without consuming anything. It fully loaded a CPU core and used 150 to 350 MB more memory per second.

- **Fix:** such a block is reported once as an invalid header and dropped. It is `c10db2c` on `long-interleaving` and `8ac3840` on `fix-sf56-explicit-header`, which is based on `master`. Upstream pull request [#173](https://github.com/tapparelj/gr-lora_sdr/pull/173) was open on 2026-12-28. The fix doesn't add support for explicit headers at SF5 and SF6, which is on `sf5-sf6`.
- **Checks:** 28 recordings finish at SF5 and SF6 on both branches, with at most 55 MB. At SF7 to SF12, all 29,588 frames on `long-interleaving` are identical. Test: `qa_header_decoder.py`.
- **Replays with `master`:** without the fix, use a memory limit at SF5 and SF6. With soft decoding, `master` also gives different results from run to run, for example 592 to 855 valid packets from the same recording. `crc_verif` gets the length wrong there when several frames reach it in one call. The branches in the [table](#branches-and-verification) have the fix (`b3478d9`). Upstream pull request [#174](https://github.com/tapparelj/gr-lora_sdr/pull/174) with it was open on 2026-12-28.

## CPU load at the pace of a radio

The load in percent is much higher at the pace of a radio than with a file. This is mainly the clock of the CPU, not more work. The load is a share of time: busy cores run at about 3 GHz, partly idle ones at about 1 GHz.

| All eight SFs (`fc3cba5`) | Load, file | Load, pace of a radio | Work, file | Work, pace of a radio |
|---|---:|---:|---:|---:|
| 125 kHz, noise | 2.5% at 3.29 GHz | 31% at 0.89 GHz | 84 | 280 |
| 125 kHz, traffic | 10% at 2.93 GHz | 44% at 0.90 GHz | 290 | 390 |
| 1 MHz, noise | 20% at 3.31 GHz | 98% at 0.95 GHz | 670 | 910 |
| 1 MHz, traffic | 88% at 2.60 GHz | 201% at 1.03 GHz | 2,280 | 2,040 |

Work is in million clock cycles per second of signal, accurate to about 10%. The loads include the measuring setup. The pace was simulated, with portions of 2 ms, on an i7-12700.

- **Counter-test:** with all threads on two cores, these ran at about 3 GHz, and traffic at 1 MHz took 77 to 84% at the pace of a radio, as with a file.
- **Extra work:** each portion of samples wakes up all receivers. At 125 kHz, portions of 8 to 16 ms instead of 2 ms save 19 to 25%. At 1 MHz, portions above 2 ms save nothing more.
- **Not worth a change:** `set_min_noutput_items` at the input filter doesn't collect larger portions. A block that does would add delay and could lose the end of a file.
- **Reserve:** use the speed with a file, about 12 times real time with traffic at 1 MHz on the fast cores (`79cfb63`).

## Wrong payloads with a valid CRC

This is a property of LoRa's CRC, not a fault of the receiver. The CRC is calculated from all payload bytes except the last two, which are only XORed onto it. When the same bits are wrong in these two bytes and in the received CRC, the errors cancel out.

- **Check:** all 51 wrong payloads of the simulated runs with `2ac8490` and `397c39b` were compared with the sent packets. In 50 of them, only the last two bytes are wrong, mostly by one or two bits. As their CRC was accepted, the received CRC must have the same wrong bits.
- **The other one:** it has three wrong bytes in the middle, at SF5. That fits chance: a 16-bit CRC misses 1 in 65,536, and 39,590 frames had a wrong CRC.
- **Frequency:** about 1 for every 800 frames with a wrong CRC, so mainly with very weak or disturbed packets. The differences between these two versions (5 and 8, 9 and 5) are small counts of this effect.
- **With the second attempt (`277012b`):** more of them pass, 37 instead of 24 of 184,877 simulated packets, while 2,434 more are right. Of the 13 additional ones, 11 are wrong in the last two bytes only. With the [later rule](#choice-by-probability-in-the-second-attempt-79cfb63) (`79cfb63`), 32 instead of 36 pass, and 174 more are right.
- **Consequence:** the receiver can't detect this with the CRC alone. Applications that can't accept it need a check of their own in the payload. Packets of the second attempt are wrong more often, and are [marked](#mark-for-corrected-packets-3d7f0a4).

## Fixed loss at the end of a file

The fix is `76ea175` on `multi-sf-better-sync` and `bdf0e76` on `multi-sf-rx`.

GNU Radio stops a block that only receives messages as soon as one of the blocks that send to it has finished. At the end of a file, the receiver of one SF finishes first. Packets that the others decoded after that never reached the output, the PDU port and the printed text included. In short files, nearly every packet was lost: in simulations with all eight SFs and up to 50 ms of silence at the end, 14 of 168 arrived. Live reception wasn't affected.

The messages now go through `_frame_collector` in [lora_sdr_lora_rx_multi_sf.py](python/lora_sdr/lora_sdr_lora_rx_multi_sf.py). It counts the receivers that have finished and stops after the last one. Blocks connected to the `pdu` or `out` ports of the wrapper need no change. A block connected directly to several entries of `receivers` can still lose packets this way.

| Experiment | Before | `76ea175` |
|---|---:|---:|
| SF7 packet at the end of a short file, receivers for SF5 and SF7, delivered | 0 of 60 | 50 of 50 |
| Test 006 in `qa_multi_sf.py` on a busy computer, failed | 12 of 120 | 0 of 120 |

The earlier advice to append 0.1 seconds of silence to a file was mostly due to this error. In simulations at 125 kHz and 500 kS/s, 0.5 ms are now enough at every SF. Without any silence, the last packet is still lost. Test 011 checks a packet at the end of a short file, and a second start of the same flowgraph.

## Fixed stall in long interleaving

The fix is `41954d4` on `multi-sf-rx`, `689a21d` on `sf5-sf6` and `5bc7050` on `long-interleaving`.

A 255-byte payload plus two CRC bytes can require 514 codewords in one block. GNU Radio offered space for at most 512 in the soft-decoding run. Waiting for all 514 to fit could stall the entire receiver indefinitely. This affects implicit headers and explicit headers at SF5–SF8. Even when the transmitter limits payloads with CRC to 253 bytes, a damaged header can pass its checksum and announce 255.

[The deinterleaver](lib/deinterleaver_impl.cc) now emits as many codewords as fit on each call. It writes the `frame_info` tag once and holds the last input symbol until the last codeword is out. In the recorded simulation results, the eight-SF run `mix 2 120 0.5` stalled at 42.486 seconds on `ee0d924` and completed all 120 seconds on `41954d4`.

For a focused check, run only `qa_long_interleaving.py` with `run_qa.py` as shown above. In [qa_long_interleaving.py](python/lora_sdr/qa_long_interleaving.py), test 025 sends three consecutive maximum-length frames per soft-decoding configuration. Test 026 checks hard-decoded codewords and tag offsets across two blocks with output limits down to one item.

**Suggested regression test.** Follow a checksum-valid header announcing 255 bytes with known good packets on several SFs. Verify that the receiver delivers the later packets within a timeout.

## Changes up to `multi-sf-rx`

| Multi-SF commit | Change |
|---|---|
| `077bff8`, `97857e0` | Fixed transitions to much lower SFs and changes at arbitrary sample offsets. The Multi-SF wrapper isolates its fixed-SF receivers from incoming tags. |
| `8d18ba5` | Added detection using summed, normalized FFT powers across preamble windows. |
| `546430a` | Combined both downchirps for integer carrier offset and allowed recovery of disturbed sync symbols. |
| `c2fbdb6` | Added strength checks and early rejection of false detections that could hide the next preamble. |
| `b0b5963`, `c5c9f7c` | Allowed gain drops during acquisition, including when a stronger frame of another SF overlaps. |
| `ee0d924` | In the disturbed-identifier recovery path, reject a stronger competing sync-symbol peak at a multiple of eight when its power is at most twice the strongest preamble upchirp. |
| `41954d4` | Fixed the long-interleaving stall described above. |
| `28917b8`, `397c39b` | Added a shared FFT low-pass filter before the SF receivers and enabled it by default in Python and GRC when `samp_rate > bw`. Set `channel_filter=False` for already filtered input or unfiltered comparisons. |
| `5d11e22` | Added the performance report measured on `397c39b`. |

## Effect of the channel filter (`397c39b`)

The report in `5d11e22` compared the full receiver with `4438770`. At 125 kHz bandwidth and 500 kS/s, the filter alone reduced the signal needed for 90% reception in white noise by about 6 dB, with no measurable CPU increase. The change on overlapping packets in the same channel was small. This was the first filter. It has [changed](#channel-filter-with-a-lower-cutoff-c2609d8) since then.

| Experiment | Result |
|---|---|
| Simulated overlaps, 56 ordered SF pairs at five levels | 28,631/41,160 wanted packets, up from 25,976 on `4438770` |
| Recorded overlaps | 1,003/1,230 weaker packets with the filter and 1,006 without it |

## Earlier synchronization benchmarks (`ee0d924`)

These unfiltered runs used different signals and counts from the full receiver report. Compare versions within each table.

The competing-peak rule improved rejection of neighboring sync words at a small cost in reception. [Test 020](python/lora_sdr/qa_frame_sync.py) now requires at least 36/40 instead of 38/40. The review measured 37/40 at SF7 and 40/40 at SF9. Test 028 checks that a disturbed identifier still allows the intended word while rejecting a competing one.

The overlap experiments combine recorded LR1110 and LR2021 IQ in software. Gain steps and ramps are simulated. The LimeSDR recordings used fixed gain. For real gain changes, see the [live test with automatic gain](#live-test-with-automatic-gain-fc3cba5).

| Eight-symbol preamble benchmark | Disturbed-ID recovery off | `c5c9f7c` | `ee0d924` |
|---|---:|---:|---:|
| Correct packets across all 56 ordered SF pairs, of 24,696 | 19,570 | 19,947 | 19,898 |
| Correct weak packets in noise, of 3,528 | 3,203 | 3,257 | 3,249 |

The new rule retains 328 of the 377 additional overlap decodes. The net cost against the previous commit is 49 packets, or 0.20 percentage points. SF8 and SF9 account for 28 of those 49 net losses.

The `ee0d924` 56-pair file records **4,798 losses**. Of these, 2,962 were located but incorrectly decoded, 987 were rejected during synchronization, and 849 were missed. The first category includes possible header and residual timing errors. Separate these from payload errors before choosing a decoder change.

### Foreign packets during overlaps

These counts use valid CRCs and the held-out 12-pair replay with seed 601. The transmitter used `0x12`. Foreign receivers used `0x13`, `0x32`, `0x11` and `0x42`.

| Received packets | Before softer check, `8d18ba5` | `c5c9f7c` | `ee0d924` |
|---|---:|---:|---:|
| Foreign, constant gain, of 8,064 | 0 | 80 | 3 |
| Foreign, falling gain, of 16,128 | 2 | 13 | 2 |
| Own, constant gain, of 2,016 | 1,814 | 1,843 | 1,842 |
| Own, falling gain, of 4,032 | 3,442 | 3,419 | 3,419 |

The five remaining foreign accepts were SF5 under SF6 at +4 dB with RX `0x32` (three), and SF10 under SF12 at +20 dB with RX `0x11` and `0x13` (one each). Positive dB means the interferer is stronger. Count detector starts, accepted syncs, emitted PDUs and CRC-valid foreign payloads separately. A valid payload CRC cannot tell which sync word was transmitted.

## Next steps in priority order

### 1. Improve decoding during collisions

Start in [fft_demod_impl.cc](lib/fft_demod_impl.cc) and [hamming_dec_impl.cc](lib/hamming_dec_impl.cc). Compare each collided packet to its clean counterpart. Measure correct-bin rank, header validity, soft-bit confidence and codeword score gaps. Test whether estimating structured interference across FFT bins improves likelihoods. Global LLR clipping gave no gain in the earlier 1,680-attempt subset. Keep synchronization fixed during decoder comparisons, and score every experiment against the exact transmitted bytes, because [wrong payloads can pass the CRC](#wrong-payloads-with-a-valid-crc).

### 2. Extend the test with automatic gain

A gain control in the receive program, acting on the LimeSDR's analog gain, has been tested at 125 kHz (see [above](#live-test-with-automatic-gain-fc3cba5)). Still open are a radio with its own automatic gain, and 500 kHz and 1 MHz. Compare with fixed gain by applying the gain control to the same recording, because two live runs differ by chance.

### 3. Test the common offset with a drifting carrier

The [live test](#live-test-at-sf11-and-sf12-0ad21f9) had hardly any drift. A transmitter with a drifting carrier is needed that can also be made weak enough, for example the LR1110 with a second attenuator. Until then, add noise to its recordings from cold starts (`multisf_live_lr1110/`).

### 4. Find the small loss at SF8 to SF10 next to a strong neighbor

Since the [blanking](#pulses-set-to-zero-80c9329), a few packets at SF8 to SF10 are lost when the neighbor is below the channel: 28 of 2,640 in the recordings of the first three tests and 19 of 3,840 in the [last one](#live-test-of-the-blanking-of-pulses-512abfd). These are twelve different packets. Start with number 838 in `multisf_blank_512abfd/`, which is lost from every starting point, and compare the samples before and after the blanking in its preamble. The 8 of 150 SF5 packets that fail in the search or the synchronization are in `multisf_pulses_c95126a/`.

### 5. Foreign accepts during overlaps, only with a new idea

With TX `0x12` during stronger packets of another SF, 4 of 98,784 come through (5 with the filter of `c2609d8`), compared with 12 on `397c39b`. With the [search for weak preambles](#search-for-weak-preambles-beside-the-channel-bcf6843), it is 7 instead of 5. In the four, the expected symbol fits as well as the sent one, so the present check can't do more (see [above](#sync-word-check-with-a-wrong-carrier-offset-a6cf683)).

| RX sync word | `0x11` | `0x13` | `0x22` | `0x32` | `0x42` | `0x34` |
|---|---:|---:|---:|---:|---:|---:|
| `397c39b` | 1 | 1 | 3 | 5 | 2 | 0 |
| `590a9a4`, without a working check | 11 | 21 | 30 | 27 | 8 | 0 |
| `a944ab9`, comparing the power only (`02b4d52`) | 4 | 6 | 7 | 11 | 5 | 0 |
| `2ac8490` to `b88fc89`, with the phase (`d0f6b2b`) | 2 | 0 | 6 | 1 | 0 | 0 |
| `a6cf683`, also with a wrong carrier offset | 0 | 0 | 3 | 1 | 0 | 0 |

Of the 4, 2 are at SF5 and 2 at SF10. None of the 439,968 stronger packets was accepted. The results per SF pair are in `multi_sf_report/277012b/x.jsonl` and, for `a6cf683`, in `multi_sf_report/nine_cases/sim.tgz`. `0535ac9` had caused the increase: it finds the sync word and the downchirps together, but the check after it was ignored.

In the live tests, 1 of 7,440 (recording), 2 of 2,940, 1 of 2,760 and 0 of 2,760 came through. Test every further change against foreign words and own packets on the same signals, as a stricter rule costs own packets.

**Earlier findings with `ee0d924`**

The expanded review replay included RX `0x22`, which was absent from the four-receiver held-out set. With TX `0x12`, the expected transmitted bins are [8, 16]. An RX configured for `0x22` expects [16, 16]. Interference can make the latter pair the two strongest observed bins, so the ordinary path can accept it.

| Expanded SF5 sweep | Recovery enabled | Recovery disabled |
|---|---:|---:|
| Correct own payloads, of 5,040 | 4,052 | 4,039 |
| CRC-valid foreign payloads, of 75,600 receiver attempts | 16 | 16 |
| Foreign accepts by receiver | `0x22` 10, `0x32` 5, `0x42` 1 | Same counts |

These are repeated receiver evaluations of the same waveforms. Disabling [find_disturbed_net_ids()](lib/frame_sync_impl.cc) in a temporary build left the counts unchanged. Tightening that fallback further is unlikely to address these cases.

**Replay recipe for the earlier unfiltered sweep**

Reproduce the original result first. When using the Multi-SF wrapper, set `channel_filter=False` for that comparison, then repeat the same waveforms with the default filter and record which accepts persist.

1. Use the sibling capture directory `../gr-lora_sdr-captures/`. Run `tools/multisf/ov_cut.py` with an existing output directory to extract the two `B_mixed.cf32` recordings. Use `similar_sync_words/det_s.py` as the signal-generation reference. Some scripts hard-code old scratch directories and require instrumented builds. Replace those paths before running.
2. Use 915 MHz, 125 kHz bandwidth, 500 kS/s, soft decoding, automatic LDRO and TX `0x12`. Trim the first four preamble symbols of the desired packet to leave eight. Keep the interfering cuts intact.
3. Mix SF5 under SF6 at +4 dB and SF5 under SF8 at +6 dB. Use seeds 601, 713, 714, 715 and 716, with 168 desired frames per pair and seed, split equally between the two transmitter assignments.
4. For each mixture run flat gain, a 12 dB step down at symbol 4, and a 12 dB linear-in-dB ramp from symbols 1 to 6. Apply gain to the whole mixture. Reset at each desired cut start and hold the reduced gain until the next cut.
5. Run all 16 RX words formed from two digits each in 1 through 4. Match CRC-valid payloads to the transmitted sequence in order. Compare the stock build with a diagnostic build where only `find_disturbed_net_ids()` returns false.

Start with SF5 under SF6, seed 714, flat gain, RX `0x22`. Payload indices 17 and 49 matched the transmitted sequence (zero-based). Log the sample offset, raw identifier bins, expected and competing peak powers, phase relative to the preamble, acceptance path and resulting PDU together. Check reverse TX/RX directions and fresh seeds before changing a threshold. At low SFs, exclude aliases that wrap to identical symbol pairs.

## Evidence to retain

Paths below are relative to the sibling capture directory. The review's temporary builds and one-off scripts may expire. Preserve a portable replay harness and per-packet logs with the next experiment.

| Path | Contents |
|---|---|
| `multi_sf_report/README.txt`, `multi_sf_report/79cfb63/` | Report rebuild instructions and raw results of both versions |
| `multi_sf_report/sf5_loss/` | `80c9329`: cause of the loss at SF5 next to a strong neighbor channel, comparison of the limits, scripts and results. Start with `README.txt` |
| `multi_sf_report/lora_rx_window/` | `512abfd`: Blackman window for `lora_rx`, comparison before and after both changes. Start with `README.txt` |
| `multi_sf_report/sf6_loss/` | `c95126a`: cause of the loss at SF6 and SF7 next to a strong neighbor channel, comparison of the limits, scripts and results. Start with `README.txt` |
| `multi_sf_report/stop_band/` | `3ee48c0`: windows for the channel filters, calculation, scripts and results. Start with `README.txt` |
| `multi_sf_report/neighbour_search/` | `fa8d688`: cause of the loss next to a strong neighbor channel, comparison of the limits, scripts and results. Start with `README.txt` |
| `multi_sf_report/carrier_search/` | `bcf6843`: search for weak preambles, comparison of the rules, scripts and results. Start with `README.txt`. The first attempts are in `multi_sf_report/side_search/` |
| `tools/sens/analysis/centred_filter/` | `9ddee87`, `bc8cc70`: filter around the carrier, first for one SF, then for the complete block (`multi_sf/`). Patches, scripts and results. Start with `README.txt` |
| `multi_sf_report/channel_filter_2/` | `c2609d8`: comparison of the filters, calculation, scripts and results. Start with `README.txt` |
| `multi_sf_report/277012b/` | Report and raw results of the version before `a6cf683` and `79cfb63` |
| `multi_sf_report/second_attempt/` | `277012b`: comparison before and after the merge, scripts and results. Start with `README.txt` |
| `multi_sf_report/corrected_mark/` | `3d7f0a4`: replays of the live test with the mark, and the comparison with the packets that only the second attempt recovers. Start with `README.txt` |
| `multi_sf_report/probability_rule/` | `79cfb63`: comparison before and after the merge, scripts and results. Start with `README.txt` |
| `tools/sens/analysis/rules/` | `55be9de`: comparison of the rules on the same 1.4 million packets and 67 recordings, tests and loads for one SF. Start with `README.txt` |
| `tools/sens/analysis/retry/` | `e87b64e`: choice of the rules, simulations with random contents and damaged packets for one SF. Start with `README.txt` |
| `multi_sf_report/0ad21f9/` | Report and raw results of the version before the second attempt |
| `multi_sf_report/common_offset/` | `0ad21f9`: comparison before and after the merge, scripts and results. Start with `README.txt` |
| `multi_sf_report/2ac8490/` | Report and raw results of the version before the common offset |
| `multi_sf_report/1c148ce/` | The same for the version before the limit of the pattern search |
| `multi_sf_report/a944ab9/` | The same for the version before the phase check |
| `multisf_live_a944ab9/` | Live test: plan, sender logs, received packets, recordings and scripts |
| `multisf_overlap_58b7d96/` | Live test with overlaps: the same, plus a rehearsal with simulated signals (`sim_air.py`). Results in `result.txt` |
| `multisf_offset_0ad21f9/` | Live test at SF11 and SF12: plans, sender logs, recordings and scripts. Results in `README.txt` and `result.txt` |
| `multisf_filter_c2609d8/` | Live test of the channel filter: plans, sender logs, recordings and scripts. Results in `README.txt` and `result.txt` |
| `multisf_window_3ee48c0/` | Live test of the deeper channel filter: plans, sender logs, recordings and scripts. Results in `README.txt` and `result.txt` |
| `multisf_blank_512abfd/` | Live test of the blanking of pulses: plans, sender logs, recordings and scripts, and the receivers for one SF in `one_sf/`. Results in `README.txt` and `result.txt` |
| `multisf_pulses_c95126a/` | Live test of the check for pulses: plans, sender logs, recordings and scripts, and the receivers for one SF in `one_sf/`. Results in `README.txt` and `result.txt` |
| `multisf_neighbour_fa8d688/` | Live test with a strong neighbor channel: plans, sender logs, recordings and scripts, receivers for one SF (`one_sf/`) and other filters (`window/`). Results in `README.txt`, `result.txt` and `shifts.txt` |
| `multisf_search_bcf6843/` | Live test of the search for weak preambles, with four carrier offsets: plans, sender logs, recordings and scripts. Results in `README.txt`, `result.txt` and `stages.txt` |
| `multisf_centred_bc8cc70/` | Live test of the filter around the carrier, with three carrier offsets: plans, sender logs, recordings and scripts. Results in `README.txt`, `result.txt` and `stages.txt` |
| `multisf_prob_79cfb63/` | Live test of the choice by probability: plans, sender logs, recordings and scripts. Results in `README.txt` and `result.txt` |
| `multisf_retry_277012b/` | Live test of the second attempt: plans, sender logs, recordings and scripts. Results in `README.txt` and `result.txt` |
| `multisf_overlap_2ac8490/` | Short repeat of the live test with overlaps. Results in `README.txt` and `result_B.json` |
| `multisf_agc/`, `multisf_agc_center/` | Live tests with automatic gain, 250 kHz away from the channel and tuned to it: plans, logs with every gain change, recordings and scripts. Results in `README.txt` |
| `multi_sf_report/590a9a4/` | The same for the version before `02b4d52` |
| `multi_sf_report/foreign_fix/` | Search for the commit that let more foreign packets through, and variants of the first fix |
| `multi_sf_report/phase_check/` | The check with the phase: the nine live cases, recorded decisions, comparison of rules and results. Start with `README.txt` |
| `multi_sf_report/nine_cases/` | `a6cf683`: the nine foreign packets, recorded decisions, comparison of rules and results. Start with `README.txt` |
| `multi_sf_report/search_limit/` | The limit of the pattern search: recorded searches, comparison of rules, long preambles and loads |
| `multi_sf_report/faster_search/` | CPU time per thread at the pace of a radio, before and after `ae48712` |
| `multi_sf_report/fft_plan/` | `f1b8b7c`: comparison of the output and loads |
| `multi_sf_report/merge_master/` | `94fc086`: comparison before and after the merge of upstream `master`, scripts and results. Start with `README.txt`. The folders `sf5-sf6/`, `multi-sf-rx/`, `better-sync/` and `long-interleaving/` have the same for the other branches |
| `multi_sf_report/short_frames/` | Search for the stop after a very short packet, comparisons before and after the fix, and the merges into the other branches (`merges/`). Start with `README.txt` |
| `multi_sf_report/master_varies/` | Search for the reason why `master` gives different results from run to run. Start with `README.txt` |
| `multi_sf_report/sf56_explicit_hang/` | `c10db2c`: search for the hang at SF5 and SF6, comparisons before and after the fix. Start with `README.txt` |
| `multi_sf_report/varying_packets/` | `9240820`: search for the packets that varied from run to run, comparisons before and after the fix. Start with `README.txt` |
| `multi_sf_report/wrong_payloads/` | Comparison of the wrong payloads that passed the CRC with the sent packets (`tail.py`) |
| `multi_sf_report/radio_pace/` | Load, clock and wake-ups of the blocks, with a file and at the pace of a radio |
| `multi_sf_report/397c39b/` | Previous report, replay jobs and scripts. Update scratch paths before rerunning. |
| `multi_sf_report/ee0d924/data/after_fix.jsonl` | Results on `41954d4` for the two signals that previously stalled the receiver |
| `similar_sync_words/result.txt`, `h.jsonl.gz` | Rule selection, held-out receiver comparisons and remaining foreign accepts |
| `similar_sync_words/qsw2.jsonl.gz`, `qsw3.jsonl.gz` | `ee0d924` and recovery-disabled 56-pair results, seed 201 |
| `gain_changes/pairs_b0b5963.jsonl.gz` | Previous fixed-gain baseline, unchanged by `c5c9f7c` |
| `gain_changes_overlap/result.txt`, `gain_changes/result.txt` | Combined collision and gain profiles, plus isolated gain tests |
| `sf5_false_packets/result.txt` | Wrong-network and back-to-back controls |
| `estimator_experiment/result.txt` | Prior weighting experiments. No repeatable gain justified replacing the fractional offset estimator. |
