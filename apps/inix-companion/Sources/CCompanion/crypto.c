#include "internal.h"
#include <openssl/hmac.h>
#include <zlib.h>

void inix_free(inix_output value) {
    OPENSSL_clear_free(value.data, value.len);
}

uint32_t inix_crc32(inix_bytes input) {
    return (uint32_t)crc32_z(0, input.data, input.len);
}

int inix_equal(inix_bytes lhs, inix_bytes rhs) {
    return lhs.len == rhs.len && lhs.len && CRYPTO_memcmp(lhs.data, rhs.data, lhs.len) == 0;
}

inix_output inix_sha256(inix_bytes data) {
    uint8_t hash[32];
    if (!EVP_Digest(data.data, data.len, hash, NULL, EVP_sha256(), NULL)) return EMPTY;
    inix_output result = copy_bytes(hash, sizeof(hash));
    OPENSSL_cleanse(hash, sizeof(hash));
    return result;
}

inix_output inix_hmac(inix_bytes key, inix_bytes data) {
    uint8_t mac[32];
    if (!key.len || key.len > INT_MAX ||
        !HMAC(EVP_sha256(), key.data, (int)key.len, data.data, data.len, mac, NULL)) return EMPTY;
    inix_output result = copy_bytes(mac, sizeof(mac));
    OPENSSL_cleanse(mac, sizeof(mac));
    return result;
}

inix_output inix_kdf(inix_bytes password, inix_bytes salt, int rounds) {
    uint8_t key[32];
    if (!password.len || !salt.len || password.len > INT_MAX || salt.len > INT_MAX || rounds < 1 ||
        !PKCS5_PBKDF2_HMAC((const char *)password.data, (int)password.len, salt.data, (int)salt.len,
                           rounds, EVP_sha256(), sizeof(key), key)) return EMPTY;
    inix_output result = copy_bytes(key, sizeof(key));
    OPENSSL_cleanse(key, sizeof(key));
    return result;
}

static inix_output decrypt(inix_bytes key, inix_bytes iv, inix_bytes aad, inix_bytes data, int gcm) {
    size_t tag = gcm ? 16 : 0;
    if (key.len != 32 || !iv.len || (!gcm && iv.len != 16) || iv.len > INT_MAX ||
        aad.len > INT_MAX || data.len <= tag || data.len > INT_MAX - EVP_MAX_BLOCK_LENGTH) return EMPTY;
    size_t capacity = data.len + EVP_MAX_BLOCK_LENGTH;
    uint8_t *plain = OPENSSL_malloc(capacity);
    EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
    int length = 0, last = 0;
    inix_output result = EMPTY;
    const EVP_CIPHER *cipher = gcm ? EVP_aes_256_gcm() : EVP_aes_256_cbc();
    if (ctx && plain && EVP_DecryptInit_ex(ctx, cipher, NULL, NULL, NULL) == 1 &&
        (!gcm || EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, (int)iv.len, NULL) == 1) &&
        EVP_DecryptInit_ex(ctx, NULL, NULL, key.data, iv.data) == 1 &&
        (!aad.len || EVP_DecryptUpdate(ctx, NULL, &length, aad.data, (int)aad.len) == 1) &&
        EVP_DecryptUpdate(ctx, plain, &length, data.data, (int)(data.len - tag)) == 1 &&
        (!gcm || EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, (int)tag,
                                     (void *)(data.data + data.len - tag)) == 1) &&
        EVP_DecryptFinal_ex(ctx, plain + length, &last) == 1) {
        result = copy_bytes(plain, (size_t)(length + last));
    }
    EVP_CIPHER_CTX_free(ctx);
    OPENSSL_clear_free(plain, capacity);
    return result;
}

inix_output inix_gcm_open(inix_bytes key, inix_bytes iv, inix_bytes aad, inix_bytes sealed) {
    return decrypt(key, iv, aad, sealed, 1);
}

inix_output inix_cbc_open(inix_bytes key, inix_bytes iv, inix_bytes encrypted) {
    return decrypt(key, iv, view(NULL, 0), encrypted, 0);
}
