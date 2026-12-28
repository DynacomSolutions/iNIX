#pragma once
#include "CCompanion.h"
#include <limits.h>
#include <string.h>
#include <openssl/evp.h>
#include <openssl/pem.h>

#define EMPTY ((inix_output){NULL, 0})

static inline inix_bytes view(const void *data, size_t len) {
    return (inix_bytes){data, len};
}

static inline inix_output copy_bytes(const void *data, size_t len) {
    uint8_t *copy = len && data ? OPENSSL_memdup(data, len) : NULL;
    return (inix_output){copy, copy ? len : 0};
}

static inline BIO *read_bio(inix_bytes data) {
    return data.len && data.len <= INT_MAX ? BIO_new_mem_buf(data.data, (int)data.len) : NULL;
}

static inline int no_password(char *buf, int size, int rwflag, void *arg) {
    (void)buf; (void)size; (void)rwflag; (void)arg;
    return 0;
}

static inline EVP_PKEY *read_private_key(inix_bytes raw) {
    BIO *bio = read_bio(raw);
    EVP_PKEY *key = bio ? PEM_read_bio_PrivateKey(bio, NULL, no_password, NULL) : NULL;
    BIO_free(bio);
    return key;
}
