#ifndef INIX_COMPANION_H
#define INIX_COMPANION_H
#include <stddef.h>
#include <stdint.h>

// Inputs borrow memory only during a call. Release owned results with inix_free.
typedef struct { const uint8_t *data; size_t len; } inix_bytes;
typedef struct { uint8_t *data; size_t len; } inix_output;
void inix_free(inix_output value);
inix_output inix_sha256(inix_bytes data);
inix_output inix_hmac(inix_bytes key, inix_bytes data);
inix_output inix_kdf(inix_bytes password, inix_bytes salt, int rounds);
int inix_equal(inix_bytes lhs, inix_bytes rhs);
inix_output inix_gcm_open(inix_bytes key, inix_bytes iv, inix_bytes aad, inix_bytes sealed);
inix_output inix_cbc_open(inix_bytes key, inix_bytes iv, inix_bytes encrypted);

inix_output inix_srp_public(inix_bytes secret);
inix_output inix_srp_proof(inix_bytes secret, inix_bytes user, inix_bytes password_key,
                           inix_bytes salt, inix_bytes server_public);

inix_output inix_csr(inix_bytes pem);
int inix_identity_valid(inix_bytes pem, inix_bytes der, const char *team, int64_t through);
inix_output inix_verify_profile(inix_bytes cms, const inix_bytes *roots, size_t count);
int inix_verify_signature(inix_bytes message, inix_bytes cms, inix_bytes der);
uint32_t inix_crc32(inix_bytes data);
#if defined(__APPLE__)
#include <TargetConditionals.h>
#endif
#if (defined(__APPLE__) && TARGET_OS_IOS) || defined(INIX_TEST_SIGNER)
int inix_sign_bundle(const char *path, inix_bytes pem, inix_bytes der, inix_bytes entitlements);
#endif

typedef struct inix_channel inix_channel;
inix_channel *inix_channel_open(const char *ipv4, uint16_t port, int timeout_seconds);
int inix_channel_tls(inix_channel *channel, inix_bytes certificate, inix_bytes key, inix_bytes peer);
int inix_channel_read(inix_channel *channel, uint8_t *out, size_t len);
int inix_channel_write(inix_channel *channel, inix_bytes data);
void inix_channel_interrupt(inix_channel *channel);
void inix_channel_close(inix_channel *channel);
#endif
