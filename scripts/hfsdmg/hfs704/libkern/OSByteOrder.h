/* iNIX shim (INIX-605): the OSByteOrder macros fsck_hfs uses, on glibc byteswap.h. */
#pragma once
#include <stdint.h>
#include <endian.h>
#define OSSwapInt16(x) __builtin_bswap16(x)
#define OSSwapInt32(x) __builtin_bswap32(x)
#define OSSwapInt64(x) __builtin_bswap64(x)
#define OSSwapBigToHostInt16(x) be16toh(x)
#define OSSwapBigToHostInt32(x) be32toh(x)
#define OSSwapBigToHostInt64(x) be64toh(x)
#define OSSwapHostToBigInt16(x) htobe16(x)
#define OSSwapHostToBigInt32(x) htobe32(x)
#define OSSwapHostToBigInt64(x) htobe64(x)
#define OSSwapLittleToHostInt16(x) le16toh(x)
#define OSSwapLittleToHostInt32(x) le32toh(x)
#define OSSwapLittleToHostInt64(x) le64toh(x)
#define OSSwapHostToLittleInt16(x) htole16(x)
#define OSSwapHostToLittleInt32(x) htole32(x)
#define OSSwapHostToLittleInt64(x) htole64(x)
#define OSSwapBigToHostConstInt16 OSSwapBigToHostInt16
#define OSSwapBigToHostConstInt32 OSSwapBigToHostInt32
#define OSSwapHostToBigConstInt16 OSSwapHostToBigInt16
#define OSSwapHostToBigConstInt32 OSSwapHostToBigInt32
