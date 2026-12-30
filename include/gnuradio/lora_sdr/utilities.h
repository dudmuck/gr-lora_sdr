#ifndef UTILITIES_H
#define UTILITIES_H

#include <cmath>
#include <cstdint>
#include <string.h>
#include <iomanip>
#include <numeric>
#include <gnuradio/expj.h>
#include <pmt/pmt.h>
#include <volk/volk.h>
#include <algorithm>
#include <string>
#include <unordered_map>
#include <vector>

// Undefine VOID macro (happens on Windows) so we can use VOID as a symbol type below
#ifdef VOID
#undef VOID
#endif

#define print(message) std::cout<< message <<std::endl
namespace gr {
    namespace lora_sdr {

        // #define THREAD_MEASURE
        
        #define RESET   "\033[0m"
        #define RED     "\033[31m"      /* Red */

        #define MIN_SF  5 //minimum and maximum SF
        #define MAX_SF  12 

        typedef double LLR;    ///< Log-Likelihood Ratio type
        //typedef long double LLR; // 16 Bytes 

        enum Symbol_type {
            VOID,
            UPCHIRP,
            SYNC_WORD,
            DOWNCHIRP,
            QUARTER_DOWN,
            PAYLOAD,
            UNDETERMINED
        };
        #define LDRO_MAX_DURATION_MS 16
        enum ldro_mode {
            DISABLE,
            ENABLE,
            AUTO
        };
        /**
         *  \brief  Whether AUTO uses the low datarate optimisation: if a symbol lasts more than LDRO_MAX_DURATION_MS,
         *          and at SF11 and SF12 for 203.125, 406.25 and 812.5 kHz. The latter are the bandwidths of the SX128x,
         *          for which the drivers of the LR20xx recommend it.
         */
        inline bool auto_ldro(uint8_t sf, uint32_t bw)
        {
            for (double bw_sx128x : {203125.0, 406250.0, 812500.0})
                if (sf >= 11 && std::abs(bw / bw_sx128x - 1) < 0.01) // e.g. 812 kHz is fine too
                    return true;
            return (float)(1u << sf) * 1e3 / bw > LDRO_MAX_DURATION_MS;
        }
        /**
         *  \brief  return the modulus a%b between 0 and (b-1)
         */
        inline long mod(long a, long b)
        { return (a%b+b)%b; }

        inline double double_mod(double a, long b)
        { return fmod(fmod(a,b)+b,b);}

        /**
         *  \brief  Convert an integer into a MSB first vector of bool
         *
         *  \param  integer
         *          The integer to convert
         *  \param  n_bits
         *          The output number of bits
         */
        inline std::vector<bool> int2bool(unsigned int integer,uint8_t n_bits){
                std::vector<bool> vec(n_bits,0);
                int j=n_bits;
                for(int i=0 ;i<n_bits;i++) {
                    vec[--j]=((integer>>i)& 1);
                }
            return vec;

        };
        /**
         *  \brief  Convert a MSB first vector of bool to a integer
         *
         *  \param  b
         *          The boolean vector to convert
         */
        inline uint32_t bool2int(std::vector<bool> b){
            uint32_t integer = std::accumulate(b.begin(), b.end(), 0, [](int x, int y) { return (x << 1) + y; });
            return integer;
        };
         /**
         *  \brief  Return an modulated upchirp using s_f=bw
         *
         *  \param  chirp
         *          The pointer to the modulated upchirp
         *  \param  id
         *          The number used to modulate the chirp
         * \param   sf
         *          The spreading factor to use
         * \param os_factor
         *          The oversampling factor used to generate the upchirp
         */
        inline void build_upchirp(gr_complex* chirp, uint32_t id, uint8_t sf, uint8_t os_factor = 1){
            double N = (1 << sf)  ;
            int n_fold = N* os_factor - id*os_factor;
            for(int n = 0; n < N* os_factor; n++){
                if(n<n_fold)
                    chirp[n] = gr_complex(1.0,0.0)*gr_expj(2.0*M_PI *(n*n/(2*N)/pow(os_factor,2)+(id/N-0.5)*n/os_factor));
                else
                    chirp[n] = gr_complex(1.0,0.0)*gr_expj(2.0*M_PI *(n*n/(2*N)/pow(os_factor,2)+(id/N-1.5)*n/os_factor));

            }
        }

        /**
         *  \brief  Return the reference chirps using s_f=bw
         *
         *  \param  upchirp
         *          The pointer to the reference upchirp
         *  \param  downchirp
         *          The pointer to the reference downchirp
         * \param   sf
         *          The spreading factor to use
         */
        inline void build_ref_chirps(gr_complex* upchirp, gr_complex* downchirp, uint8_t sf, uint8_t os_factor = 1){
            double N = (1 << sf);
            build_upchirp(upchirp,0,sf,os_factor);
            volk_32fc_conjugate_32fc(&downchirp[0], &upchirp[0], N*os_factor);

            // for(uint32_t n = 0; n < N ;n++){
            //     //the scaling factor of 0.9 is here to avoid to saturate the USRP_SINK
            //     upchirp[n] =  gr_complex(0.9f, 0.0f)*gr_expj(2.0 * M_PI * (n*n/(2*N)-0.5*n));
            //     downchirp[n] = gr_complex(0.9f, 0.0f)*gr_expj(-2.0 * M_PI * (n*n/(2*N)-0.5*n));
            // }
        }
        /**
         *  \brief  Time after another one, both as (seconds, fraction of a second) like in the tag rx_time
         *
         *  \param  seconds
         *          Whole seconds of the first time
         *  \param  fraction
         *          Rest of the first time
         *  \param  duration
         *          Seconds from there to the result
         */
        inline pmt::pmt_t time_after(uint64_t seconds, double fraction, double duration)
        {
            fraction += duration;
            const double whole = std::floor(fraction);
            return pmt::make_tuple(pmt::from_uint64(seconds + (int64_t)whole), pmt::from_double(fraction - whole));
        }

        /**
         *  \brief  Entry tx_time of a PDU, as value for a tag with the types that UHD wants
         *
         *  \param  info
         *          Dictionary of the PDU
         *  \param  tx_time
         *          Gets the value, or nil if there is no such entry
         *  \return false if the entry isn't a tuple of whole seconds and the fraction of a second
         */
        inline bool read_tx_time(const pmt::pmt_t &info, pmt::pmt_t &tx_time)
        {
            tx_time = pmt::dict_ref(info, pmt::string_to_symbol("tx_time"), pmt::PMT_NIL);
            if (pmt::is_null(tx_time))
                return true;
            // Python makes a long of the seconds, and of a fraction without decimals
            const auto is_whole = [](pmt::pmt_t x) { return pmt::is_uint64(x) || (pmt::is_integer(x) && pmt::to_long(x) >= 0); };
            if (!pmt::is_tuple(tx_time) || pmt::length(tx_time) != 2 || !is_whole(pmt::tuple_ref(tx_time, 0)) ||
                !(pmt::is_real(pmt::tuple_ref(tx_time, 1)) || is_whole(pmt::tuple_ref(tx_time, 1))))
                return false;
            tx_time = pmt::make_tuple(pmt::from_uint64(pmt::to_uint64(pmt::tuple_ref(tx_time, 0))),
                                      pmt::from_double(pmt::to_double(pmt::tuple_ref(tx_time, 1))));
            return true;
        }

         // find most frequency number in vector
        inline int most_frequent(int arr[], int n)
        {
            // Insert all elements in hash.
            std::unordered_map<int, int> hash;
            for (int i = 0; i < n; i++)
                hash[arr[i]]++;
        
            // find the max frequency
            int max_count = 0, res = -1;
            for (auto i : hash) {
                if (max_count < i.second) {
                    res = i.first;
                    max_count = i.second;
                }
            }
        
            return res;
        }

       
        inline std::string random_string(int Nbytes){
        const char* charmap = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
        const size_t charmapLength = strlen(charmap);
        auto generator = [&](){ return charmap[rand()%charmapLength]; };
        std::string result;
        result.reserve(Nbytes);
        std::generate_n(std::back_inserter(result), Nbytes, generator);
        return result;
    }

        /*
         * There are two frame formats at SF5 and SF6:
         * - SX126x, SX128x, LR11xx and LR20xx send two fine-synchronisation symbols (up-chirps of
         *   value 1) after the SFD, and the first block carries sf bits per symbol, also with low
         *   datarate optimisation.
         * - The SX127x (legacy_sf56), which has SF6 with implicit header only, has no such symbols
         *   and its first block is reduced rate (sf - 2 bits per symbol), as it is from SF7 on.
         */

        /// Number of fine-synchronisation symbols between the SFD and the first block.
        inline uint8_t fine_sync_symbols(uint8_t sf, bool legacy_sf56)
        {
            return sf < 7 && !legacy_sf56 ? 2 : 0;
        }

        /// Number of codewords in the first block (8 symbols, CR 4/8), which is also its number of bits per symbol.
        inline uint8_t first_block_codewords(uint8_t sf, bool legacy_sf56)
        {
            return sf < 7 && !legacy_sf56 ? sf : sf - 2;
        }

        /// Same, from the frame_info tag at the start of a frame.
        inline uint8_t first_block_codewords(const pmt::pmt_t &frame_info)
        {
            return first_block_codewords(
                pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("sf"), pmt::string_to_symbol("error"))),
                pmt::to_bool(pmt::dict_ref(frame_info, pmt::string_to_symbol("legacy_sf56"), pmt::PMT_F)));
        }

        /// Number of symbols of a frame without long interleaving, from the first block on.
        inline uint32_t frame_symbols(uint32_t n_codewords, uint8_t cr, uint8_t sf, bool ldro, bool legacy_sf56)
        {
            const uint32_t first = first_block_codewords(sf, legacy_sf56);
            const uint32_t bits = ldro ? sf - 2 : sf;
            return 8 + (n_codewords > first ? (n_codewords - first + bits - 1) / bits * (4 + cr) : 0);
        }

        /**
         *  \brief  Values of the two sync word symbols of the preamble
         *
         *  \param  sync_word
         *          Either the sync word (each half gives a symbol, 8 times its value) or the two values
         *  \param  sf
         *          The spreading factor. Values wrap at 2^sf, so sync words can look the same below SF7:
         *          0x12 and 0x56 at SF5, for example.
         */
        inline std::vector<uint16_t> sync_word_symbols(std::vector<uint16_t> sync_word, uint8_t sf)
        {
            if (sync_word.size() == 1)
                sync_word = {uint16_t(((sync_word[0] & 0xF0) >> 4) << 3), uint16_t((sync_word[0] & 0x0F) << 3)};
            for (uint16_t &value : sync_word)
                value %= 1u << sf;
            return sync_word;
        }

        /*
         * Coding rate values, as Semtech transceivers and the explicit header use them:
         *   0: no parity, 1-4: 4/5, 4/6, 4/7, 4/8,
         *   5-7: 4/5, 4/6, 4/8 with long interleaving (LI).
         */
        static const uint8_t MAX_CR = 7;

        inline bool cr_is_li(uint8_t cr)
        {
            return cr > 4;
        }

        /// Number of parity bits per codeword of a coding rate value.
        inline uint8_t cr_parity_bits(uint8_t cr)
        {
            return cr_is_li(cr) ? (cr == 7 ? 4 : cr - 4) : cr;
        }

        /**
         * @brief Whether a frame_info tag starts a long interleaving block.
         *
         * That is the part after the explicit header block, or the whole frame in implicit header
         * mode. The tag at the start of any other frame has no coding rate.
         */
        inline bool is_li_block(const pmt::pmt_t &frame_info)
        {
            return cr_is_li(pmt::to_long(pmt::dict_ref(frame_info, pmt::string_to_symbol("cr"), pmt::from_long(0))));
        }

        /**
         * @brief Payload bytes carried by the explicit header block of an LI frame.
         *
         * The explicit header block is the same as without LI (CR 4/8, diagonal, 5 codewords for
         * the header), but only whole payload bytes count: with an even sf the last codeword only
         * repeats the next payload nibble and is ignored by receivers. The payload that follows is
         * whitened from the start of the sequence again.
         */
        inline uint32_t li_header_payload_bytes(uint8_t sf, uint32_t pay_len)
        {
            return std::min<uint32_t>(pay_len, (first_block_codewords(sf, false) - 5) / 2);
        }

        /// Number of codewords in the LI block of a frame.
        inline uint32_t li_codeword_count(uint8_t sf, bool impl_head, uint32_t pay_len, bool has_crc)
        {
            return 2 * (pay_len + (has_crc ? 2 : 0) - (impl_head ? 0 : li_header_payload_bytes(sf, pay_len)));
        }

        /**
         * @brief Bit layout of the long interleaving block.
         *
         * All codewords of a frame, except those of an explicit header block, form one block.
         * They are read out bit position by bit position: the first bit (MSB in the layout
         * of hamming_enc) of every codeword, then the second one, and so on. The stream fills
         * the symbols least significant bit first. Symbols carry sf bits, or sf - 2 (reduced
         * rate) with low datarate optimisation. In implicit header mode the first 8 symbols are
         * reduced rate from SF7 on, as they are without LI. The end of the last symbol is
         * filled with the stream again, taking the next codeword for each bit position.
         *
         * Long interleaving doesn't exist in the legacy SF5/SF6 format.
         *
         * Checked against SX1280, SX1281, SX1262, LR1110 and LR2021 frames. The symbol count is
         * the one of the time on air computation in the Semtech drivers.
         */
        class li_layout
        {
        public:
            li_layout() = default;
            li_layout(uint32_t n_codewords, uint8_t cr, uint8_t sf, bool ldro, bool impl_head)
                : n_cw(n_codewords), cw_len(4 + cr_parity_bits(cr)),
                  m_n_first(impl_head && sf >= 7 ? 8 : 0), m_first_bits(sf - 2),
                  m_bits(ldro ? sf - 2 : sf)
            {
                const uint32_t coded = n_cw * cw_len;
                const uint32_t first = m_n_first * m_first_bits;
                n_symb = coded <= first ? (coded + m_first_bits - 1) / m_first_bits
                                        : m_n_first + (coded - first + m_bits - 1) / m_bits;
            }

            uint32_t n_cw = 0;   ///< codewords in the block
            uint8_t cw_len = 0;  ///< bits per codeword
            uint32_t n_symb = 0; ///< symbols in the block

            /// Number of bits carried by a symbol of the block.
            uint8_t symbol_bits(uint32_t symbol) const
            {
                return symbol < m_n_first ? m_first_bits : m_bits;
            }

            /// Position in the stream of the least significant bit of a symbol.
            uint32_t symbol_start(uint32_t symbol) const
            {
                return symbol < m_n_first ? symbol * m_first_bits
                                          : m_n_first * m_first_bits + (symbol - m_n_first) * m_bits;
            }

            /// Codeword and bit (0: MSB) at a stream position. Returns false for the filling at the end.
            bool codeword_bit(uint32_t position, uint32_t &codeword, uint8_t &bit) const
            {
                const uint32_t coded = n_cw * cw_len;
                const bool data = position < coded;
                if (!data)
                    position = (position - coded) % coded;
                bit = position / n_cw;
                codeword = (position + (data ? 0 : 1)) % n_cw;
                return data;
            }

        private:
            uint32_t m_n_first = 0;
            uint8_t m_first_bits = 0;
            uint8_t m_bits = 0;
        };

        /// Number of symbols of a frame after the SFD and the fine-synchronisation symbols.
        inline uint32_t total_symbols(uint8_t sf, uint8_t cr, uint32_t pay_len, bool has_crc, bool impl_head, bool ldro, bool legacy_sf56)
        {
            if (!cr_is_li(cr))
                return frame_symbols(2 * pay_len + (impl_head ? 0 : 5) + (has_crc ? 4 : 0), cr, sf, ldro, legacy_sf56);
            // Without explicit header, the whole frame is one block
            return (impl_head ? 0 : 8) + li_layout(li_codeword_count(sf, impl_head, pay_len, has_crc), cr, sf, ldro, impl_head).n_symb;
        }

        /// Layout of the long interleaving block that a frame_info tag starts, see is_li_block().
        inline li_layout li_block_layout(const pmt::pmt_t &frame_info, uint8_t sf)
        {
            const auto get = [&](const char *key) {
                return pmt::dict_ref(frame_info, pmt::string_to_symbol(key), pmt::string_to_symbol("error"));
            };
            // Only an implicit header frame starts with its long interleaving block
            const bool impl_head = pmt::to_bool(get("is_header"));
            return li_layout(li_codeword_count(sf, impl_head, pmt::to_long(get("pay_len")), pmt::to_long(get("crc"))),
                             pmt::to_long(get("cr")), sf, pmt::to_bool(get("ldro")), impl_head);
        }
    }
}
#endif /* UTILITIES_H */
