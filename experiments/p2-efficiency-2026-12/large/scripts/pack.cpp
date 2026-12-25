// g++ -O3 -std=c++17 pack.cpp -l:libzstd.so.1 -o pack
// Read-only benchmark. No solver state is ever written in this format.
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

extern "C" {
size_t ZSTD_compressBound(size_t);
size_t ZSTD_compress(void*, size_t, const void*, size_t, int);
size_t ZSTD_decompress(void*, size_t, const void*, size_t);
unsigned ZSTD_isError(size_t);
}

using Bytes = std::vector<uint8_t>;
using Clock = std::chrono::steady_clock;
constexpr size_t batch = 1 << 20;

// One bit per 32-bit word. Zero means *all four bytes* are zero (not float equality).
size_t pack(const uint8_t* raw, uint8_t* dst) {
    size_t pos = batch / 32;
    for (size_t i = 0; i < batch; i += 32) {
        unsigned flags = 0;
        for (unsigned lane = 0; lane < 8; ++lane) {
            uint32_t word;
            std::memcpy(&word, raw+i+lane*4, 4);
            std::memcpy(dst+pos, &word, 4);
            flags |= unsigned(word!=0) << lane;
            pos += 4*(word!=0);
        }
        dst[i/32] = uint8_t(flags);
    }
    return pos;
}

void unpack(const uint8_t* src, size_t size, uint8_t* raw) {
    size_t pos = batch / 32;
    if (size < pos) throw std::runtime_error("missing bitmap");
    for (size_t i = 0; i < batch; i += 32) {
        for (unsigned lane = 0; lane < 8; ++lane) {
            auto dst = raw+i+lane*4;
            if (src[i/32] & (1U << lane)) {
                if (pos+4 > size) throw std::runtime_error("truncated words");
                std::memcpy(dst, src+pos, 4);
                pos += 4;
            } else {
                std::memset(dst, 0, 4);
            }
        }
    }
    if (size!=pos) throw std::runtime_error("trailing words");
}

void trial(const Bytes& input, unsigned mode, int level, size_t offset) {
    Bytes scratch(batch+batch/32), zipped(ZSTD_compressBound(scratch.size())), decoded(scratch.size()), raw(batch);
    size_t total = 0;
    double seconds = 0;
    for (size_t i = 0; i < input.size(); i += batch) {
        const uint8_t* src = input.data()+i;
        auto start = Clock::now();
        size_t size = batch;
        if (mode == 1) size = pack(src, scratch.data());
        if (mode == 2) {
            for (size_t k = 0; k < 4; ++k)
                for (size_t j = 0; j < batch/4; ++j) scratch[k*(batch/4)+j] = src[j*4+k];
        }
        size_t bytes = ZSTD_compress(zipped.data(), zipped.size(), mode ? scratch.data() : src, size, level);
        seconds += std::chrono::duration<double>(Clock::now()-start).count();
        if (ZSTD_isError(bytes)) throw std::runtime_error("compression failed");
        total += bytes;
        auto n = ZSTD_decompress(decoded.data(), decoded.size(), zipped.data(), bytes);
        if (n!=size) throw std::runtime_error("bad output size");
        if (mode == 1) unpack(decoded.data(), n, raw.data());
        if (mode == 2) {
            for (size_t j = 0; j < batch/4; ++j)
                for (size_t k = 0; k < 4; ++k) raw[j*4+k] = decoded[k*(batch/4)+j];
        }
        if (std::memcmp(src, mode ? raw.data() : decoded.data(), batch)) throw std::runtime_error("corrupt round trip");
    }
    std::cout << offset << ' ' << mode << ' ' << level << ' ' << total << ' ' << seconds << '\n';
}

int main(int argc, char** argv) {
    if (argc < 3) return 2;
    std::ifstream file(argv[1], std::ios::binary);
    Bytes input(32*batch);
    for (int i=2; i<argc; ++i) {
        size_t offset = std::stoull(argv[i]);
        file.seekg(offset * batch);
        if (!file.read(reinterpret_cast<char*>(input.data()), input.size())) return 1;
        for (int level : {-3, 1})
            for (unsigned j=0; j<3; ++j) trial(input, (j+i)%3, level, offset);
    }
}
