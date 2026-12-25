// g++ -O3 -std=c++17 zero_words.cpp -o zero_words
// Read-only microbenchmark. Input range from hu_precision.payload, in bytes.
// No solver file uses this encoding. Requires x86-64 GCC or Clang.
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <immintrin.h>
#include <iostream>
#include <stdexcept>
#include <vector>

using Word = uint64_t;
using Words = std::vector<Word>;
using Masks = std::vector<uint8_t>;
using Clock = std::chrono::steady_clock;
using Encode = size_t (*)(const Word*, size_t, uint8_t*, Word*);
using Decode = size_t (*)(Word*, size_t, const uint8_t*, const Word*);

// Lengths passed to the kernels are multiples of eight. Compare bit patterns:
// preserve -0.0, subnormals and NaN payloads. Both end pointers are checked.
size_t simple(const Word* src, size_t count, uint8_t* masks, Word* values) {
    size_t pos = 0;
    for (size_t i = 0; i < count; i += 8) {
        unsigned mask = 0;
        for (unsigned k = 0; k < 8; ++k) {
            const auto value = src[i+k];
            mask |= unsigned(value != 0) << k;
            values[pos] = value;
            pos += value != 0;
        }
        masks[i/8] = uint8_t(mask);
    }
    return pos;
}

size_t expand(Word* dst, size_t count, const uint8_t* masks, const Word* values) {
    size_t pos = 0;
    for (size_t i = 0; i < count; i += 8) {
        unsigned mask = masks[i/8];
        for (unsigned k = 0; k < 8; ++k)
            dst[i+k] = mask & (1U << k) ? values[pos++] : 0;
    }
    return pos;
}

__attribute__((target("avx512f,popcnt")))
size_t compress8(const Word* src, size_t count, uint8_t* masks, Word* values) {
    size_t pos = 0;
    for (size_t i = 0; i < count; i += 8) {
        const auto x = _mm512_loadu_si512(src+i);
        const auto m = _mm512_cmpneq_epi64_mask(x, _mm512_setzero_si512());
        masks[i/8] = m;
        _mm512_mask_compressstoreu_epi64(values+pos,m,x);
        pos += __builtin_popcount(m);
    }
    return pos;
}

__attribute__((target("avx512f,popcnt")))
size_t expand8(Word* dst, size_t count, const uint8_t* masks, const Word* values) {
    size_t pos = 0;
    for (size_t i = 0; i < count; i += 8) {
        const auto m = masks[i/8];
        _mm512_storeu_si512(dst+i,_mm512_maskz_expandloadu_epi64(m,values+pos));
        pos += __builtin_popcount(m);
    }
    return pos;
}

void check(Encode encode, Decode decode) {
    for (unsigned m = 0; m < 256; ++m) {
        std::array<Word,8> input = {1ULL<<63,1,0x7ff8000000000011ULL,0xfff0000000000000ULL,
                                  0x7ff0000000000000ULL,0x8000000000000001ULL,3,~0ULL};
        for (size_t i=0; i<8; ++i) if (!(m & (1U<<i))) input[i]=0;
        std::array<Word,8> packed{},output{};
        uint8_t mask=0;
        auto count=encode(input.data(),8,&mask,packed.data());
        if (mask!=m || count!=size_t(__builtin_popcount(m)) ||
            decode(output.data(),8,&mask,packed.data())!=count || input!=output)
            throw std::runtime_error("mask validation failed");
    }
}

constexpr size_t block = 16384; // 128 KiB of original values
struct Chunk {
    Masks masks;
    Words values;
};

void bench(const Words& input, const char* name, Encode encode, Decode decode) {
    const size_t chunks=input.size()/block;
    std::vector<Chunk> data(chunks);
    Words scratch(block), restored(input.size());
    Masks flags(block/8);
    size_t payload=0, allocated=0, dense=0;
    double pack_seconds=0, unpack_seconds=0;
    for (size_t pass=0; pass<4; ++pass) {
        auto start=Clock::now();
        for (size_t i=0; i<chunks; ++i) {
            const Word* source=input.data()+i*block;
            auto& c=data[i];
            const size_t n=encode ? encode(source,block,flags.data(),scratch.data()) : block;
            if (n>block) throw std::runtime_error("invalid output size");
            if (n*sizeof(Word)+flags.size()>=block*sizeof(Word)) {
                c.masks.clear();c.values.assign(source,source+block);
            } else {
                c.masks.assign(flags.begin(),flags.end());c.values.assign(scratch.begin(),scratch.begin()+n);
            }
        }
        auto middle=Clock::now();
        for (size_t i=0; i<chunks; ++i) {
            auto& c=data[i];auto* dst=restored.data()+i*block;
            if (c.masks.empty()) {
                std::memcpy(dst,c.values.data(),block*sizeof(Word));
            } else {
                // Supply a valid address for the all-zero chunk as well.
                const Word* v=c.values.empty()?scratch.data():c.values.data();
                if (decode(dst,block,c.masks.data(),v)!=c.values.size()) throw std::runtime_error("invalid consumption");
            }
        }
        auto end=Clock::now();
        if (restored!=input) throw std::runtime_error("lossless verification failed");
        if (pass!=0) {
            pack_seconds+=std::chrono::duration<double>(middle-start).count();
            unpack_seconds+=std::chrono::duration<double>(end-middle).count();
        }
    }
    for (const auto& c:data) {
        dense+=c.masks.empty();
        payload+=c.masks.size()+c.values.size()*sizeof(Word);
        allocated+=sizeof(Chunk)+c.masks.capacity()+c.values.capacity()*sizeof(Word);
    }
    std::cout << name << ' ' << input.size()*sizeof(Word) << ' ' << payload << ' ' << allocated << ' '
              << chunks << ' ' << dense << ' ' << pack_seconds/3 << ' ' << unpack_seconds/3 << '\n';
}

int main(int argc,char** argv) {
    if (argc!=4) return 2;
    const size_t begin=std::stoull(argv[2]), bytes=std::stoull(argv[3]);
    std::ifstream file(argv[1],std::ios::binary|std::ios::ate);
    if (!file || begin>size_t(file.tellg()) || bytes>size_t(file.tellg())-begin || bytes%8) return 2;
    const size_t samples=16;
    const size_t span=std::min<size_t>(16,bytes/(8*block*samples))*block;
    if (!span) return 2;
    Words input(samples*span);
    for (size_t i=0; i<samples; ++i) {
        const size_t from=begin+8*((bytes/8)*(2*i+1)/(2*samples)-span/2);
        file.seekg(from);
        if (!file.read(reinterpret_cast<char*>(input.data()+span*i),span*8)) return 2;
    }
    check(simple,expand);
    const bool fast=__builtin_cpu_supports("avx512f") && __builtin_cpu_supports("popcnt");
    if (fast) check(compress8,expand8);
    bench(input,"copy",nullptr,nullptr);
    bench(input,"scalar",simple,expand);
    if (fast) bench(input,"vector",compress8,expand8);
}
