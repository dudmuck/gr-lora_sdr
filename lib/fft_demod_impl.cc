#ifdef HAVE_CONFIG_H
#include "config.h"
#endif

#include <gnuradio/io_signature.h>

#include <boost/math/special_functions/bessel.hpp>  // to compute LLR
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <utility>

#include "fft_demod_impl.h"

namespace gr {
    namespace lora_sdr {

        fft_demod::sptr
        fft_demod::make( bool soft_decoding, bool max_log_approx) {
            return gnuradio::get_initial_sptr(new fft_demod_impl(soft_decoding, max_log_approx));
        }

        /*
         * The private constructor
         */
        fft_demod_impl::fft_demod_impl(bool soft_decoding, bool max_log_approx)
            : gr::block("fft_demod",
                        gr::io_signature::make(1, 1, sizeof(gr_complex)),
                        gr::io_signature::make(1, 1, soft_decoding ? MAX_SF * sizeof(LLR) : sizeof(uint16_t))),
                        m_soft_decoding(soft_decoding), max_log_approx(max_log_approx), 
                        m_new_frame(true) {
            set_sf(MIN_SF);//accept any new sf
            m_symb_cnt = 0;
            // m_samples_per_symbol = (uint32_t)(1u << m_sf);
            m_ldro = false;

            set_tag_propagation_policy(TPP_DONT);
#ifdef GRLORA_MEASUREMENTS
            int num = 0;  // check next file name to use
            while (1) {
                std::ifstream infile("../../matlab/measurements/energy" + std::to_string(num) + ".txt");
                if (!infile.good())
                    break;
                num++;
            }
            energy_file.open("../../matlab/measurements/energy" + std::to_string(num) + ".txt", std::ios::out | std::ios::trunc);
#endif
#ifdef GRLORA_DEBUG
            idx_file.open("../data/idx.txt", std::ios::out | std::ios::trunc);
#endif
#ifdef GRLORA_SNR_MEASUREMENTS_SAVE
            SNRestim_file.open("../data/SNR_estimation.txt", std::ios::out | std::ios::trunc); //std::ios::trunc);
            //SNRestim_file << "New exp" << std::endl;
#endif
#ifdef GRLORA_BESSEL_MEASUREMENTS_SAVE
            bessel_file.open("../data/BesselArg.txt", std::ios::out | std::ios::trunc);
#endif
        }
        /*
         * Our virtual destructor.
         */
        fft_demod_impl::~fft_demod_impl() {}

        void fft_demod_impl::forecast(int noutput_items, gr_vector_int &ninput_items_required) {
            ninput_items_required[0] = m_items_required;
        }
        void fft_demod_impl::set_sf(int sf){//Set he new sf for the frame
        // std::cout<<"[fft_demod_impl.cc] new sf received "<<sf<<std::endl;
        m_sf = sf;
        m_samples_per_symbol = (uint32_t)(1u << m_sf);
        m_upchirp.resize(m_samples_per_symbol);
        m_downchirp.resize(m_samples_per_symbol);

        // FFT demodulation preparations
        m_fft.resize(m_samples_per_symbol);
        m_fft_mag_sq.resize(m_samples_per_symbol);
        m_dechirped.resize(m_samples_per_symbol);
        m_fft_plan.reset(kiss_fft_alloc(m_samples_per_symbol, 0, nullptr, nullptr));

        m_half_chip.resize(m_samples_per_symbol / 4);
        for (uint32_t value = 0; value < m_half_chip.size(); value++)
            m_half_chip[value] = gr_expj(-2 * M_PI * (4 * value + 1) / m_samples_per_symbol);
    }


        void fft_demod_impl::compute_fft_mag(const gr_complex *samples) {
            // Multiply with ideal downchirp
            volk_32fc_x2_multiply_32fc(&m_dechirped[0], samples, &m_downchirp[0], m_samples_per_symbol);
            // do the FFT
            static_assert(sizeof(kiss_fft_cpx) == sizeof(gr_complex), "kiss_fft has to use float");
            kiss_fft(m_fft_plan.get(), reinterpret_cast<const kiss_fft_cpx *>(&m_dechirped[0]), reinterpret_cast<kiss_fft_cpx *>(&m_fft[0]));
            // Get magnitude squared
            volk_32fc_magnitude_squared_32f(&m_fft_mag_sq[0], &m_fft[0], m_samples_per_symbol);
        }

        // Use in Hard-decoding
        uint16_t fft_demod_impl::get_symbol_val(const gr_complex *samples) {
            compute_fft_mag(samples);

            // Return argmax
            uint16_t idx = std::max_element(m_fft_mag_sq.begin(), m_fft_mag_sq.end()) - m_fft_mag_sq.begin();
            // std::cout << " hard-dec idx " << idx /*<< " m_fft_mag_sq " << m_fft_mag_sq[0] */<< std::endl;

#ifdef GRLORA_MEASUREMENTS
            const float rec_en = std::accumulate(m_fft_mag_sq.begin(), m_fft_mag_sq.end(), 0.0f);
            energy_file << std::fixed << std::setprecision(10) << m_fft_mag_sq[idx] << "," << m_fft_mag_sq[mod(idx - 1, m_samples_per_symbol)] << "," << m_fft_mag_sq[mod(idx + 1, m_samples_per_symbol)] << "," << rec_en << "," << std::endl;
#endif
            // std::cout<<"SNR est = "<<m_fft_mag_sq[idx]<<","<<rec_en<<","<<10*log10(m_fft_mag_sq[idx]/(rec_en-m_fft_mag_sq[idx]))<<std::endl;

#ifdef GRLORA_DEBUG
            idx_file << idx << ", ";
#endif
            //  std::cout<<idx<<", ";

            return idx;
        }

        // Use in Soft-decoding
        /**
         *  \brief  Logarithm of the modified Bessel function of the first kind of order 0
         *
         *  Polynomial approximations of Abramowitz and Stegun (9.8.1 and 9.8.2), absolute error below 1e-6.
         */
        static inline double log_bessel_i0(double x) {
            if (x < 3.75) {
                double t = (x / 3.75) * (x / 3.75);
                double poly = 1 + t * (3.5156229 + t * (3.0899424 + t * (1.2067492 + t * (0.2659732 + t * (0.0360768 + t * 0.0045813)))));
                return std::log(poly);
            }
            double t = 3.75 / x;
            double poly = 0.39894228 + t * (0.01328592 + t * (0.00225319 + t * (-0.00157565 + t * (0.00916281 +
                          t * (-0.02057706 + t * (0.02635537 + t * (-0.01647633 + t * 0.00392377)))))));
            return x - 0.5 * std::log(x) + std::log(poly);
        }

        std::vector<LLR> fft_demod_impl::get_LLRs(const gr_complex *samples) {
            compute_fft_mag(samples);

            // Compute LLRs of the SF bits
            std::vector<double> LLs(m_samples_per_symbol);   // 2**sf  Log-Likelihood
            std::vector<LLR> LLRs(MAX_SF,0);        //      Log-Likelihood Ratios

            
            //static double Ps_frame = 0; // Signal Power estimation updated at each rx new frame
            //static double Pn_frame = 0; // Signal Power estimation updated at each rx new frame

            // compute SNR estimate at each received symbol as SNR remains constant during 1 simulation run
            // Estimate signal power
            int symbol_idx = std::max_element(m_fft_mag_sq.begin(), m_fft_mag_sq.end()) - m_fft_mag_sq.begin();

            // Estimate noise power
            double signal_energy = 0;
            double noise_energy = 0;

            int n_adjacent_bins = 1; // Put '0' for best accurate SNR estimation but if symbols energy splitted in 2 bins, put '1' for safety
            for (int i = 0; i < (int)m_samples_per_symbol; i++) {
                if ( mod(std::abs(i - symbol_idx), m_samples_per_symbol-1) < 1 + n_adjacent_bins ) 
                    signal_energy += m_fft_mag_sq[i];
                else
                    noise_energy += m_fft_mag_sq[i];   
            }
            // If you want to use a normalized constant identical to all symbols within a frame, but it leads to same performance
            // Lowpass filter update
            //double p = 0.99; // proportion to keep
            //Ps_est = p*Ps_est + (1-p)*  signal_energy / m_samples_per_symbol;
            //Pn_est = p*Pn_est + (1-p)* noise_energy / (m_samples_per_symbol-1-2*n_adjacent_bins); // remove used bins for better estimation
            // Signal and noise power estimation for each received symbol
            m_Ps_est = signal_energy / m_samples_per_symbol;
            m_Pn_est = noise_energy / (m_samples_per_symbol-1-2*n_adjacent_bins);
            
#ifdef GRLORA_SNR_MEASUREMENTS_SAVE
            SNRestim_file << std::setprecision(6) << m_Ps_est << "," << m_Pn_est << std::endl;
#endif
            /*static int num_frames = 0;
            if (m_new_frame) { 
                Ps_frame = Ps_est;
                Pn_frame = Pn_est;
                m_new_frame = false; // will be set back to True by new_frame_handler()
                num_frames++;
                //if (num_frames % 100 == 0) std::cout << "-----> SNRdB estim: " << 10*std::log10(Ps_frame/Pn_frame) << std::endl;
            }*/

#ifdef GRLORA_BESSEL_MEASUREMENTS_SAVE
            for (uint32_t n = 0; n < m_samples_per_symbol; n++) {
                bessel_file << std::setprecision(8) << std::sqrt(Ps_frame) / Pn_frame * std::sqrt(m_fft_mag_sq[n]) << ","  << Ps_frame << "," << Pn_frame << "," << m_fft_mag_sq[n] << std::endl;
            }            
#endif
            //double SNRdB_estimate = 10*std::log10(Ps_frame/Pn_frame);
            double SNRdB_estimate = 10*std::log10(m_Ps_est/m_Pn_est);
            //std::cout << "SNR " << SNRdB_estimate << std::endl;
            //  Normalize fft_mag to 1 to avoid Bessel overflow
            for (uint32_t i = 0; i < m_samples_per_symbol; i++) {  // upgrade to avoid for loop
                m_fft_mag_sq[i] *= m_samples_per_symbol; // Normalized |Y[n]| * sqrt(N) => |Y[n]|² * N (depends on kiss FFT library)
                //m_fft_mag_sq[i] /= Ps_frame; // // Normalize to avoid Bessel overflow (does not change the performances)
            }

            bool clipping = false;
            for (uint32_t n = 0; n < m_samples_per_symbol; n++) {
                double bessel_arg = std::sqrt(m_Ps_est) / m_Pn_est * std::sqrt(m_fft_mag_sq[n]);
                // Manage overflow of Bessel function
                if (bessel_arg < 713)  // 713 ~ log(std::numeric_limits<LLR>::max())
                    LLs[n] = max_log_approx ? log_bessel_i0(bessel_arg) : boost::math::cyl_bessel_i(0, bessel_arg);  // Log-Likelihood, or Likelihood computed safely
                else {
                    //std::cerr << RED << "Log-Likelihood clipping :-( SNR: " << SNRdB_estimate << " |Y|: " << std::sqrt(m_fft_mag_sq[n]) << RESET << std::endl;
                    //LLs[n] = std::numeric_limits<LLR>::max();  // clipping
                    clipping = true;
                }
                //LLs[n] = m_fft_mag_sq[n]; // same performance with just |Y[n]| or |Y[n]|²
            }

            if (clipping) // change to max-log formula with only |Y[n]|² to avoid overflows, solve LLR computation incapacity in high SNR
                for (uint32_t n = 0; n < m_samples_per_symbol; n++) LLs[n] = m_fft_mag_sq[n];

            // Log-Likelihood Ratio estimations
            if (max_log_approx) {
                std::vector<double> max_X1(m_sf, 0), max_X0(m_sf, 0); // X1 = set of symbols where i-th bit is '1'
                for (uint32_t n = 0; n < m_samples_per_symbol; n++) {  // for all symbols n : 0 --> 2^sf
                    uint32_t s = bin_to_symbol(n);
                    s = (s ^ (s >> 1u));  // Gray encoding formula               // Gray demap before (in this block)
                    for (uint32_t i = 0; i < m_sf; i++) { // sf bits => sf LLRs
                        if (s & (1u << i)) {  // if i-th bit of symbol n is '1'
                            if (LLs[n] > max_X1[i]) max_X1[i] = LLs[n];
                        } else {              // if i-th bit of symbol n is '0'
                            if (LLs[n] > max_X0[i]) max_X0[i] = LLs[n];
                        }
                    }
                }
                for (uint32_t i = 0; i < m_sf; i++)
                    LLRs[m_sf - 1 - i] = max_X1[i] - max_X0[i];  // [MSB ... ... LSB]
            } else {
                // Without max-log approximation of the LLR estimation
                for (uint32_t i = 0; i < m_sf; i++) {
                    double sum_X1(0), sum_X0(0); // X1 = set of symbols where i-th bit is '1'
                    for (uint32_t n = 0; n < m_samples_per_symbol; n++) {  // for all symbols n : 0 --> 2^sf
                        uint32_t s = bin_to_symbol(n);
                        s = (s ^ (s >> 1u));  // Gray demap
                        if (s & (1u << i)) sum_X1 += LLs[n]; // Likelihood
                        else sum_X0 += LLs[n];
                    }
                    LLRs[m_sf - 1 - i] = std::log(sum_X1) - std::log(sum_X0); // [MSB ... ... LSB]
                }
            }

#ifdef GRLORA_LLR_MEASUREMENTS_SAVE
            // Save Log-Likelihood and LLR for debug
            std::ofstream LL_file, LLR_file;
            LL_file.open("../data/fft_LL.txt", std::ios::out | std::ios::trunc);
            LLR_file.open("../data/LLR.txt", std::ios::out | std::ios::trunc);

            for (uint32_t n = 0; n < m_samples_per_symbol; n++) 
                LL_file << std::fixed << std::setprecision(10) << m_fft_mag_sq[n] << "," << LLs[n] << std::endl;
            LL_file.close();
            for (uint32_t i = 0; i < m_sf; i++) LLR_file << std::fixed << std::setprecision(10) << LLRs[i] << std::endl;
            LLR_file.close();
#endif

            return LLRs;
        }

        void fft_demod_impl::add_metrics(const gr_complex *samples) {
            const uint32_t symb_idx = m_noise_block.size();
            compute_fft_mag(samples);
            const uint32_t N = m_samples_per_symbol;
            const uint32_t n_bits = m_reduced_rate ? m_sf - 2 : m_sf;

            // Noise power, without the highest bin and its neighbours. It is limited to 40 dB below the peak, otherwise
            // the metrics of disturbed symbols vanish next to those of clean ones.
            const uint32_t peak = std::max_element(m_fft_mag_sq.begin(), m_fft_mag_sq.end()) - m_fft_mag_sq.begin();
            double noise = 0;
            for (uint32_t i = 2; i < N - 1; i++)
                noise += m_fft_mag_sq[(peak + i) % N];
            noise = std::max({noise / (N - 3), 1e-4 * m_fft_mag_sq[peak], (double)std::numeric_limits<float>::min()});

            // The log-likelihood of a value, ln I0(2 A |Y| / noise power), is close to linear in |Y| at the signal
            // levels that matter. Relative to the noise amplitude, it doesn't depend on the gain.
            const float scale = 1 / std::sqrt(noise);
            m_peak_block.push_back(std::sqrt(m_fft_mag_sq[peak]) * scale);
            const auto index = [&](uint32_t value) {  // Gray demap and rotate
                return block_decoder::rotate(value ^ (value >> 1u), symb_idx, n_bits);
            };
            if (m_reduced_rate) {
                for (int i = 0; i < N_OFFSETS; i++) {
                    std::vector<float> metrics(1u << n_bits);
                    const bool in_time = i >= N_FREQ_OFFSETS;
                    const int half_bins = in_time ? 2 * (i - N_FREQ_OFFSETS) + 1 : i;
                    for (uint32_t value = 0; value < metrics.size(); value++) {
                        const uint32_t bin = 4 * value + half_bins / 2;
                        float power = m_fft_mag_sq[bin];
                        // In the middle between two bins, both have the same magnitude. With an offset in frequency
                        // they have opposite signs. One in time also changes the phase where the chirp wraps around.
                        if (half_bins % 2)
                            power = std::norm(m_fft[bin] - (in_time ? m_half_chip[value] * m_fft[bin + 1] : m_fft[bin + 1])) / 2;
                        metrics[index(value)] = std::sqrt(power) * scale;
                    }
                    m_offset_metrics[i].push_back(std::move(metrics));
                }
            } else {
                std::vector<float> metrics(N);
                for (uint32_t n = 0; n < N; n++)
                    metrics[index(bin_to_symbol(n))] = std::sqrt(m_fft_mag_sq[n]) * scale;
                m_metrics_block.push_back(std::move(metrics));
            }
            m_noise_block.push_back(std::sqrt(noise));
        }

        void fft_demod_impl::clear_block() {
            m_metrics_block.clear();
            m_noise_block.clear();
            m_peak_block.clear();
            for (auto &metrics : m_offset_metrics)
                metrics.clear();
        }

        std::vector<block_decoder::candidate> fft_demod_impl::decode_block(size_t max_blocks) {
            const size_t n_symb = m_noise_block.size();

            // Give symbols less weight that are disturbed, for example by a pulse: those with more noise than the
            // others, unless their peak is as far above the noise as usual. Then only the gain has changed.
            auto median = [](std::vector<float> v) {
                std::nth_element(v.begin(), v.begin() + v.size() / 2, v.end());
                return v[v.size() / 2];
            };
            const float usual_noise = median(m_noise_block), usual_peak = median(m_peak_block);
            const auto apply_weights = [&](std::vector<std::vector<float>> &metrics) {
                for (size_t i = 0; i < n_symb; i++) {
                    const float peak_ratio = m_peak_block[i] / usual_peak;
                    const float weight = std::max(usual_noise / m_noise_block[i], peak_ratio * peak_ratio);
                    if (weight < 1)
                        for (float &metric : metrics[i])
                            metric *= weight;
                }
            };

            std::vector<block_decoder::candidate> best;
            if (m_reduced_rate) {
                // The carrier and the clock drift slowly, so all symbols of a block have about the same offset. Look
                // for the best block at each offset, those with the highest peaks first, until the peaks of the
                // others can't add up to more.
                std::array<std::pair<float, int>, N_OFFSETS> limits;
                for (int i = 0; i < N_OFFSETS; i++) {
                    apply_weights(m_offset_metrics[i]);
                    limits[i] = {0, i};
                    for (const std::vector<float> &metrics : m_offset_metrics[i])
                        limits[i].first += *std::max_element(metrics.begin(), metrics.end());
                }
                std::sort(limits.rbegin(), limits.rend());
                for (const auto &[limit, i] : limits) {
                    if (!best.empty() && limit <= best[0].metric)
                        break;
                    for (block_decoder::candidate &c : m_block_decoder.decode(m_offset_metrics[i], n_symb - 4, max_blocks)) {
                        // The same block can be found at several offsets, the highest metric counts
                        auto same = std::find_if(best.begin(), best.end(), [&c](const block_decoder::candidate &b) { return b.values == c.values; });
                        if (same == best.end())
                            best.push_back(std::move(c));
                        else
                            same->metric = std::max(same->metric, c.metric);
                    }
                    std::stable_sort(best.begin(), best.end(), [](const block_decoder::candidate &a, const block_decoder::candidate &b) { return a.metric > b.metric; });
                    if (best.size() > max_blocks)
                        best.resize(max_blocks);
                }
            } else {
                apply_weights(m_metrics_block);
                best = m_block_decoder.decode(m_metrics_block, n_symb - 4, max_blocks);
            }
            clear_block();
            return best;
        }

        void fft_demod_impl::add_decisions(const std::vector<uint32_t> &block, uint32_t n_bits) {
            for (uint32_t i = 0; i < block.size(); i++) {
                LLRs_block.emplace_back(MAX_SF, 0);
                for (uint32_t bit = 0; bit < n_bits; bit++)
                    LLRs_block.back()[m_sf - 1 - bit] = (block[i] >> ((bit + i) % n_bits)) & 1 ? 1 : -1;  // [MSB ... ... LSB]
            }
        }

        void fft_demod_impl::header_cr_handler(pmt::pmt_t cr) {
            m_cr = pmt::to_long(cr);
        };

        int fft_demod_impl::general_work(int noutput_items,
                                         gr_vector_int &ninput_items,
                                         gr_vector_const_void_star &input_items,
                                         gr_vector_void_star &output_items) {
            const gr_complex *in = (const gr_complex *)input_items[0];
            uint16_t *out1 = (uint16_t *)output_items[0];
            LLR *out2 = (LLR *)output_items[0];
            int to_output = 0;
            std::vector<tag_t> tags;
            get_tags_in_window(tags, 0, 0, m_samples_per_symbol, pmt::string_to_symbol("frame_info"));
            if (tags.size()) 
            {
                pmt::pmt_t err = pmt::string_to_symbol("error");
                is_header = pmt::to_bool(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("is_header"), err));
                if (is_header) // new frame beginning
                {
                    int cfo_int = pmt::to_long(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("cfo_int"), err));
                    float cfo_frac = pmt::to_float(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("cfo_frac"), err));
                    int sf = pmt::to_double(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("sf"), err));
                    if(sf != m_sf)
                        set_sf(sf);
                    m_header_reduced_rate = first_block_codewords(tags[0].value) < m_sf;
                     //create downchirp taking CFO_int into account
                    build_upchirp(&m_upchirp[0], mod(cfo_int, m_samples_per_symbol), m_sf);
                    volk_32fc_conjugate_32fc(&m_downchirp[0], &m_upchirp[0], m_samples_per_symbol);
                    // adapt the downchirp to the cfo_frac of the frame
                    for (uint32_t n = 0; n < m_samples_per_symbol; n++)
                    {
                        m_downchirp[n] = m_downchirp[n] * gr_expj(-2 * M_PI * cfo_frac / m_samples_per_symbol * n);
                    }
                    output.clear();
                    LLRs_block.clear();
                    clear_block();
                    m_n_output = 0;
                    m_hold_payload = false;
                    m_first_block.clear();
                    m_header_nibbles = pmt::to_bool(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("impl_head"), pmt::PMT_F)) ? 0 : 5;
                } 
                else
                {
                    m_cr = pmt::to_long(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("cr"), err));
                    m_ldro = pmt::to_bool(pmt::dict_ref(tags[0].value,pmt::string_to_symbol("ldro"),err));
                    m_symb_numb = pmt::to_long(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("symb_numb"), err));                
                }
                m_li_block = is_li_block(tags[0].value);
                if (!is_header) {
                    // With a CRC, wait for the whole payload, see crc_correction
                    const int pay_len = pmt::to_long(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("pay_len"), pmt::from_long(0)));
                    m_hold_payload = !m_first_block.empty() && !m_li_block && m_cr >= 1 && m_cr <= 4 && pay_len > 0 &&
                                     pmt::to_long(pmt::dict_ref(tags[0].value, pmt::string_to_symbol("crc"), pmt::from_long(0)));
                    if (m_hold_payload)
                        m_correction.start(m_first_block, m_header_reduced_rate ? m_sf - 2 : m_sf, m_header_nibbles, m_ldro ? m_sf - 2 : m_sf, pay_len);
                }
                if (m_li_block)
                {
                    m_li = li_block_layout(tags[0].value, m_sf);
                    m_li_symb_cnt = 0;
                }
            }
            if((uint32_t)ninput_items[0]>=m_samples_per_symbol)//check if we have enough samples at the input
            {
                // The deinterleaver collects long interleaving blocks, which can be hundreds of symbols long
                block_size = m_li_block ? 1 : 4 + (is_header ? 4 : m_cr);
                // The symbol completing a block releases the whole block: wait until it fits
                // Long interleaving has another code, and CR 4/4 has none
                const bool block_decoding = m_soft_decoding && !m_li_block && (is_header || (m_cr >= 1 && m_cr <= 4));
                const size_t pending = block_decoding ? m_noise_block.size() : m_soft_decoding ? LLRs_block.size() : output.size();
                if (pending + 1 >= block_size && (uint32_t)noutput_items < block_size && !m_hold_payload)
                    return 0;

                if (tags.size()){
                    if (m_hold_payload) {
                        m_payload_tag = tags[0];
                    } else {
                        tags[0].offset = nitems_written(0);
                        add_item_tag(0, tags[0]);  // 8 LoRa symbols in the header
                    }
                }

                m_reduced_rate = m_li_block ? m_li.symbol_bits(m_li_symb_cnt++) < m_sf
                                            : is_header ? m_header_reduced_rate : m_ldro;
                if (m_n_output > 0) {
                    // The rest of the frame is still to be written
                } else if (block_decoding) {
                    add_metrics(in);
                    if (m_noise_block.size() == block_size) {
                        std::vector<block_decoder::candidate> best = decode_block(m_hold_payload ? crc_correction::N_CANDIDATES : 1);
                        const uint32_t n_bits = m_reduced_rate ? m_sf - 2 : m_sf;
                        if (m_hold_payload) {
                            m_correction.add_block(std::move(best));
                            if (8 + m_correction.size() * block_size >= m_symb_numb) {
                                for (const std::vector<uint32_t> &block : m_correction.finish())
                                    add_decisions(block, n_bits);
                                m_payload_tag.offset = nitems_written(0);
                                m_payload_tag.value = pmt::dict_add(m_payload_tag.value, pmt::string_to_symbol("crc_corrected"), pmt::from_bool(m_correction.corrected()));
                                add_item_tag(0, m_payload_tag);
                            }
                        } else {
                            add_decisions(best[0].values, n_bits);
                            if (is_header)
                                m_first_block = std::move(best[0].values);
                        }
                    }
                } else if (m_soft_decoding) {
                    LLRs_block.push_back(get_LLRs(in));  // Store 'sf' LLRs
                } else {                                 // Hard decoding
                    // shift by -1 and use reduce rate if needed
                    output.push_back(bin_to_symbol(get_symbol_val(in)));
                }

                if (m_hold_payload) {
                    to_output = std::min<size_t>(LLRs_block.size() - m_n_output, noutput_items);
                    for (int i = 0; i < to_output; i++)
                        memcpy(out2 + i * MAX_SF, LLRs_block[m_n_output + i].data(), m_sf * sizeof(LLR));
                    m_n_output += to_output;
                    if (m_n_output < LLRs_block.size())
                        return to_output;  // keep the last symbol until everything is written
                    m_n_output = 0;
                    LLRs_block.clear();
                } else if (output.size() == block_size || LLRs_block.size() == block_size) {
                    if (m_soft_decoding) {
                        for (uint32_t i = 0; i < block_size; i++)
                            memcpy(out2 + i * MAX_SF, LLRs_block[i].data(), m_sf * sizeof(LLR));
                        LLRs_block.clear();
                    } else {  // Hard decoding
                        memcpy(out1, output.data(), block_size * sizeof(uint16_t));
                        output.clear();
                    }
                    to_output = block_size;
                } 
                else
                {
                    to_output = 0;
                }
                consume_each(m_samples_per_symbol);
                m_items_required = 1u << MIN_SF;
                m_symb_cnt += 1;
                if(m_symb_cnt == m_symb_numb){
                // std::cout<<"fft_demod_impl.cc end of frame\n";
                // set_sf(0);
                m_symb_cnt = 0;
                }
            }
            else{
                m_items_required = m_samples_per_symbol;
                to_output = 0;
            }
            if (noutput_items < to_output)
            {
                print(RED<<"fft_demod not enough space in output buffer!!"<<RESET);
            }
            
            return to_output;
        }

    } /* namespace lora_sdr */
} /* namespace gr */
