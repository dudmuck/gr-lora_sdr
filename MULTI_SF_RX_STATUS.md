# Multi-SF LoRa receiver status and next steps

**Snapshot date** — 2026-12-28

**Resume here.** The long-interleaving stall and the deinterleaver's loss of codewords are fixed on all three branches. The last frames of a file are no longer lost. The Multi-SF receiver now filters the input by default when the sample rate exceeds the bandwidth. Start with the [performance report](docs/multi_sf_performance.html). Check the eight incorrect payloads that passed CRC, then trace the remaining foreign packets with the filter enabled. Keep synchronization fixed while evaluating collision-aware decoding. Upstream `master` (`9b51855`) is merged since `8842490`, and reception is unchanged. Since `c722b58`, the result no longer depends on how full the input buffer is. Since `0f2a1e3`, a [very short packet](#fixed-stop-after-a-very-short-packet-0f2a1e3) no longer stops the receiver.

Newer work is on the branch `multi-sf-better-sync`. Its version of this document has the live tests and an explanation for the incorrect payloads that passed CRC.

## Branches and verification

| Branch | Reviewed tip | Tests passed | Remote |
|---|---|---:|---|
| `multi-sf-rx` | `0f2a1e3` | 88/88 | `fork/multi-sf-rx` is the same |
| `sf5-sf6` | `64710f9` | 77/77 | `fork/sf5-sf6` is the same |
| `long-interleaving` | `6ce38dd` | 35/35 | `fork/long-interleaving` is the same |

Remote tips were checked with `git ls-remote` on 2026-12-28 at 14:30. `multi-sf-rx` was pushed together with this document. `fork/master` is the same as upstream's `master` (`9b51855`). The fork has the stall fix and the deinterleaver fix on all three branches. `long-interleaving` has the four latest commits of `master` since `ff87f86`. It isn't affected by the [read in front of the input](#fixed-read-in-front-of-the-input-c722b58). The Multi-SF wrapper, channel filter and performance report are on `multi-sf-rx`.

To rerun QA from the repository root with GNU Radio and the build dependencies available, use a fresh build directory for the checked-out branch.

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

## Fixed read in front of the input (`c722b58`)

The fix is `c722b58` on `multi-sf-rx`, `f82f4bc` on `sf5-sf6` and `9240820` on `multi-sf-better-sync`. Upstream `master` and `long-interleaving` don't have this error.

`refine_frac_offsets()` in [frame_sync](lib/frame_sync_impl.cc) could leave a time offset of more than half a chip. From 0.875 chips on, the first sample of each symbol was read in front of the input. When the input buffer is completely full, the block before has already overwritten that place, so the result depended on the timing of the blocks. This was noticed in damaged packets of another network, which differed from run to run.

- **Who was affected:** mainly files at full speed and overloaded receivers, because the buffer is hardly ever full otherwise. In simulation, own packets only reach such an offset when the carrier drifts by 2 to 4 bins.
- **Fix:** whole chips are moved into the read position. GNU Radio ignores a negative number of consumed samples. If moving the chips would need one, the offset is limited to half a chip instead.
- **Reception, recordings:** in 33 replays of 29 live recordings, 35,234 valid packets of the own network arrived both before and after. One was lost and another one gained. After a moved chip, the next search starts one chip earlier, which can change the result for a packet at the limit.
- **Reception, `sf5-sf6`:** in simulation, both versions received 2,417 of 10,770 packets at 28 levels, most of them below the sensitivity limit. The recordings weren't replayed with this branch.
- **Test:** 029 in [qa_frame_sync.py](python/lora_sdr/qa_frame_sync.py) compares the symbols with a huge and a small input buffer. It fails without the fix.

## Merge of upstream `master` (`8842490`)

`master` is merged into `sf5-sf6` (`7efd412`), and `sf5-sf6` into this branch (`8842490`). It had four new commits: the fix for 1-byte payloads with CRC (#168), which this branch already had, faster soft decoding in `fft_demod` (#165), a fix of the simulation script (#164), and conda packages for 64-bit Linux only (#170).

- **Conflict in [fft_demod](lib/fft_demod_impl.cc):** the merge has upstream's faster loop, but with `bin_to_symbol()` of these branches. Upstream's formula there would lose the tolerance to a frequency that drifts down.
- **Reception, recordings:** in 33 replays of 29 live recordings with soft decoding, all 36,370 frames are identical.
- **Reception near the sensitivity limit:** with the same noise, both versions received the same 9,060 frames (SF7 and SF10, all coding rates, 64 combinations of coding rate and level).
- **CPU load at the pace of a radio:** all eight SFs with traffic take 32% of a core at 125 kHz and 160% at 1 MHz, the same as before within the spread. The demodulator is faster, but only a small part of the load.
- **CPU load with a file at full speed:** 125 kHz takes 12.2% of a core instead of 11.0%. The blocks before the demodulator then work in smaller pieces and wake up 2 to 3 times as often. 1 MHz takes 100% instead of 104%.
- **One SF, `sf5-sf6`:** a receiver with soft decoding mostly needs 20 to 29% less CPU time.
- **Simulation script:** [tx_rx_simulation.py](apps/simulation/flowgraph/tx_rx_simulation.py) stopped with an error before and works now. It misses the last frame of each run.
- **Tests:** upstream's `qa_crc_verif.py` adds 3 tests. It mostly repeats [qa_crc.py](python/lora_sdr/qa_crc.py).

## Fixed stop after a very short packet (`0f2a1e3`)

One packet with an explicit header, no CRC and 1 byte at SF10 or SF11, or 1 to 2 bytes at SF12, stopped the receiver for its spreading factor until a restart. Such a payload doesn't fill the first interleaver block. [header_decoder](lib/header_decoder_impl.cc) gave out the rest of the block, which is only padding, as payload. `dewhitening` neither uses nor consumes it, so it never got any further.

- **Fix:** `header_decoder` gives out only the payload and its CRC. It is `64710f9` on `sf5-sf6`, merged as `0f2a1e3` into this branch and as `a39ffb1` into `multi-sf-better-sync`. `long-interleaving` has it as `6ce38dd`.
- **Multi-SF receiver before the fix:** only the spreading factor of the short packet stopped at first. In a mix of 48 packets, 16 of them very short, 23 arrived. When many more SF10 packets followed, the buffers of the stopped receiver filled up. After 320 s of dense traffic, the whole block took no more input and no spreading factor received anything.
- **With the fix:** all 48 packets arrive, and the block receives everything in 2,250 s of the same traffic.
- **Receiver for one SF:** 1,920 of 1,920 packets with mixed lengths arrive, compared with 1,496 before. In 33 replays of 29 live recordings at SF7 to SF12, all 30,302 frames are identical.
- **Implicit header:** very short packets also stopped upstream `master` and `long-interleaving`, because `frame_sync` expected about 1.8 billion more symbols. This branch and `sf5-sf6` never had that error. It is fixed in `6ce38dd` too. Upstream `master` still has these errors. A pull request should wait for [#174](https://github.com/tapparelj/gr-lora_sdr/pull/174), because the new test fails now and then without it.
- **Test:** [qa_short_frames.py](python/lora_sdr/qa_short_frames.py). Its third test covers this error.

## Hang at SF5 and SF6 on other branches (`c10db2c`)

This branch and `sf5-sf6` aren't affected. Upstream `master` and `long-interleaving` stopped working at the first frame with an explicit header at SF5 or SF6. The first block has only 3 or 4 codewords there, but the header needs 5. `header_decoder` then published an invalid header again and again without consuming anything. It fully loaded a CPU core and used 150 to 350 MB more memory per second.

- **Fix:** such a block is reported once as an invalid header and dropped. It is `c10db2c` on `long-interleaving` and `8ac3840` on `fix-sf56-explicit-header`, which is based on `master`. Upstream pull request [#173](https://github.com/tapparelj/gr-lora_sdr/pull/173) was open on 2026-12-28. The fix doesn't add support for explicit headers at SF5 and SF6, which is on `sf5-sf6`.
- **Checks:** 28 recordings finish at SF5 and SF6 on both branches, with at most 55 MB. At SF7 to SF12, all 29,588 frames on `long-interleaving` are identical. Test: `qa_header_decoder.py`.
- **Replays with `master`:** without the fix, use a memory limit at SF5 and SF6. With soft decoding, `master` also gives different results from run to run, for example 592 to 855 valid packets from the same recording. `crc_verif` gets the length wrong there when several frames reach it in one call. The branches in the [table](#branches-and-verification) have the fix (`b3478d9`). Upstream pull request [#174](https://github.com/tapparelj/gr-lora_sdr/pull/174) with it was open on 2026-12-28.

## Fixed loss at the end of a file

The fix is `bdf0e76`. Only the Multi-SF wrapper had this error.

GNU Radio stops a block that only receives messages as soon as one of the blocks that send to it has finished. At the end of a file, the receiver of one SF finishes first. Packets that the others decoded after that never reached the output, the PDU port and the printed text included. Live reception wasn't affected.

The messages now go through `_frame_collector` in [lora_sdr_lora_rx_multi_sf.py](python/lora_sdr/lora_sdr_lora_rx_multi_sf.py). It counts the receivers that have finished and stops after the last one. Blocks connected to the `pdu` or `out` ports of the wrapper need no change. A block connected directly to several entries of `receivers` can still lose packets this way.

| Experiment | `6a0916f` | `bdf0e76` |
|---|---:|---:|
| Last packet of a short file, all eight SFs, 0.5 to 50 ms of silence after it, received | 31 of 72 | 72 of 72 |
| Test 011 in `qa_multi_sf.py` on a busy computer, failed | 39 of 40 | 0 of 40 |
| Test 006 in `qa_multi_sf.py` on a busy computer, failed | 5 of 40 | 0 of 40 |

The performance report used to advise 0.1 seconds of silence after the last packet. That was mostly due to this error. In simulations at 125 kHz and 500 kS/s, 0.5 ms are now enough at every SF. Without any silence, the last packet is still lost. Test 011 checks a packet at the end of a short file, and a second start of the same flowgraph.

## Fixed loss with a slow next block

The fix is `7bc6bd4` on `multi-sf-rx`, `1aadc6d` on `sf5-sf6` and `6022406` on `long-interleaving`.

Without long interleaving, the deinterleaver always wrote a whole block of codewords, also when the output buffer had less room. The rest was lost, and the packet was damaged. In [qa_deinterleaver.py](python/lora_sdr/qa_deinterleaver.py), 1,437 to 1,458 of about 4,500 codewords arrived before the fix. Now all of them do.

Three recordings of an LR2021 gave exactly the same packets on `6a0916f` and `bdf0e76`: 176 of 176 at 125 kHz bandwidth, 176 of 176 at 1 MHz, and 672 of 1,620 weak ones. So the results below, measured before these two fixes, still apply.

## Fixed stall in long interleaving

The fix is `41954d4` on `multi-sf-rx`, `689a21d` on `sf5-sf6` and `5bc7050` on `long-interleaving`.

A 255-byte payload plus two CRC bytes can require 514 codewords in one block. GNU Radio offered space for at most 512 in the soft-decoding run. Waiting for all 514 to fit could stall the entire receiver indefinitely. This affects implicit headers and explicit headers at SF5–SF8. Even when the transmitter limits payloads with CRC to 253 bytes, a damaged header can pass its checksum and announce 255.

[The deinterleaver](lib/deinterleaver_impl.cc) now emits as many codewords as fit on each call. It writes the `frame_info` tag once and holds the last input symbol until the last codeword is out. In the recorded simulation results, the eight-SF run `mix 2 120 0.5` stalled at 42.486 seconds on `ee0d924` and completed all 120 seconds on `41954d4`.

For a focused check, run `LD_LIBRARY_PATH="$build_dir/lib" python "$build_dir/run_qa.py" python/lora_sdr/qa_long_interleaving.py`. In [qa_long_interleaving.py](python/lora_sdr/qa_long_interleaving.py), test 025 sends three consecutive maximum-length frames per soft-decoding configuration. Test 026 checks hard-decoded codewords and tag offsets across two blocks with output limits down to one item.

**Suggested regression test.** Follow a checksum-valid header announcing 255 bytes with known good packets on several SFs. Verify that the receiver delivers the later packets within a timeout.

## Multi-SF changes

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
| `7bc6bd4` | The deinterleaver no longer loses codewords when the next block is slow to read, see [above](#fixed-loss-with-a-slow-next-block). |
| `bdf0e76` | The last frames of a file are no longer lost, see [above](#fixed-loss-at-the-end-of-a-file). |
| `8842490` | Merge of `sf5-sf6` with upstream `master`, see [above](#merge-of-upstream-master-8842490). |
| `c722b58` | No more samples are read in front of the input, see [above](#fixed-read-in-front-of-the-input-c722b58). |

## Full receiver with default filtering (`397c39b`)

The [performance report](docs/multi_sf_performance.html) compares the full receiver with `4438770`. At 125 kHz bandwidth and 500 kS/s, the filter alone reduced the signal needed for 90% reception in white noise by about 6 dB, with no measurable CPU increase. The change on overlapping packets in the same channel was small.

| Experiment | Result |
|---|---|
| Simulated overlaps, 56 ordered SF pairs at five levels | 28,631/41,160 wanted packets, up from 25,976 on `4438770`. The stronger packets arrived in 183,137/183,140 cases. |
| LR1110 and LR2021 recording replay | 624/624 isolated packets. In overlaps, 1,003/1,230 weaker and 7,522/7,522 stronger packets arrived. With the filter off, 1,006 weaker packets arrived. |
| TX `0x12`, six foreign RX words during overlaps | 12/98,784 foreign accepts, including five at SF5. RX `0x22` accepted three across all SFs, `0x32` five and `0x34` none. |
| Noise alone, all eight SFs for 60 minutes | Two SF5 frames failed CRC. None passed. |
| Sensitivity runs | **8/15,120 incorrect payloads passed CRC**, compared with 0/15,120 on `4438770`. |

The current receiver has been tested with simulations and fixed-gain recordings. Live reception, hardware AGC and front-end overload from strong adjacent channels remain untested.

## Earlier synchronization benchmarks (`ee0d924`)

These unfiltered runs used different signals and counts from the full receiver report. Compare versions within each table.

The competing-peak rule improved rejection of neighboring sync words at a small cost in reception. [Test 020](python/lora_sdr/qa_frame_sync.py) now requires at least 36/40 instead of 38/40. The review measured 37/40 at SF7 and 40/40 at SF9. Test 028 checks that a disturbed identifier still allows the intended word while rejecting a competing one.

The overlap experiments combine recorded LR1110 and LR2021 IQ in software. Gain steps and ramps are simulated. The LimeSDR recordings used fixed gain. Physical automatic gain control (AGC) remains untested.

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

### 1. Trace the eight incorrect payloads that passed CRC

These occurred with the standard decoder in noise, before any list decoding. In the cases examined, the same bit was wrong in the last payload byte and the CRC. Keep these separate from valid packets received on the wrong network.

Start with the two entries in `wrong_valid` at SF7, seed 2, −10 dB in `multi_sf_report/397c39b/f_all.jsonl`. Replay the matching noise job from `j_noise` and compare the transmitted bytes, received bytes and received CRC for each frame. Score every decoder experiment against the exact transmitted bytes. Applications that cannot tolerate these errors need an independent integrity check.

### 2. Trace the remaining SF5 foreign accepts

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

### 3. Improve decoding during collisions

Start in [fft_demod_impl.cc](lib/fft_demod_impl.cc) and [hamming_dec_impl.cc](lib/hamming_dec_impl.cc). Compare each collided packet to its clean counterpart. Measure correct-bin rank, header validity, soft-bit confidence and codeword score gaps. Test whether estimating structured interference across FFT bins improves likelihoods. Global LLR clipping gave no gain in the earlier 1,680-attempt subset. Keep synchronization fixed during decoder comparisons.

### 4. Evaluate CRC-aided list decoding cautiously

An offline experiment at `546430a` retried one runner-up Hamming codeword at a time at the eight least-confident payload positions, keeping received CRC bytes fixed. It recovered 67 additional correct payloads from 600 CRC failures, **but also accepted one incorrect correction**. The false case was SF9 under SF7 at +18 dB, seed 172, CR 4/7, packet #070. It was the first-ranked retry.

Keep this experimental. Check exact transmitted bytes independently of the CRC, quantify false corrections on held-out corrupt packets, preserve original CRC status and flag any corrections. Leave packets without CRC and packets already passing CRC unchanged.

### 5. Validate on physical AGC hardware

Compare fixed gain and AGC on the same input levels, with and without overlaps. Prioritize SF5 under SF8 at +6 dB and SF6 under SF10 at +8 dB. Record gain timing, clipping, settling behavior and exact payloads. The software gain profiles do not model those hardware effects.

## Evidence to retain

Paths below are relative to the sibling capture directory. The review's temporary builds and one-off scripts may expire. Preserve a portable replay harness and per-packet logs with the next experiment.

| Path | Contents |
|---|---|
| `multi_sf_report/README.txt`, `multi_sf_report/397c39b/` | Report rebuild instructions, raw results and replay jobs. Update scratch paths before rerunning. |
| `multi_sf_report/ee0d924/data/after_fix.jsonl` | Results on `41954d4` for the two signals that previously stalled the receiver |
| `multi_sf_report/merge_master/` | Comparison before and after the merges, scripts and results. See `README.txt` in `multi-sf-rx/`, `sf5-sf6/`, `better-sync/` and `long-interleaving/` |
| `multi_sf_report/short_frames/` | Search for the stop after a very short packet, comparisons before and after the fix, and the merges into the other branches (`merges/`). Start with `README.txt` |
| `multi_sf_report/master_varies/` | Search for the reason why `master` gives different results from run to run. Start with `README.txt` |
| `multi_sf_report/sf56_explicit_hang/` | `c10db2c`: search for the hang at SF5 and SF6, comparisons before and after the fix. Start with `README.txt` |
| `multi_sf_report/varying_packets/` | `c722b58`: search for the packets that varied from run to run, comparisons before and after the fix. Start with `README.txt` |
| `multisf_live_a944ab9/` | The three LR2021 recordings, the sender's logs and the packets received on `6a0916f` |
| `similar_sync_words/result.txt`, `h.jsonl.gz` | Rule selection, held-out receiver comparisons and remaining foreign accepts |
| `similar_sync_words/qsw2.jsonl.gz`, `qsw3.jsonl.gz` | `ee0d924` and recovery-disabled 56-pair results, seed 201 |
| `gain_changes/pairs_b0b5963.jsonl.gz` | Previous fixed-gain baseline, unchanged by `c5c9f7c` |
| `gain_changes_overlap/result.txt`, `gain_changes/result.txt` | Combined collision and gain profiles, plus isolated gain tests |
| `sf5_false_packets/result.txt` | Wrong-network and back-to-back controls |
| `estimator_experiment/result.txt` | Prior weighting experiments. No repeatable gain justified replacing the fractional offset estimator. |
