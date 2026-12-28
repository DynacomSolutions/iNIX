// Apple's SRP-6a profile uses SHA-256, a pre-derived password and no username in x.
// RFC 5054 Appendix A, 2048-bit group. OpenSSL's legacy SRP API uses SHA-1.
#include "internal.h"
#include <openssl/bn.h>

static const char modulus[] =
    "AC6BDB41324A9A9BF166DE5E1389582FAF72B6651987EE07FC3192943DB56050"
    "A37329CBB4A099ED8193E0757767A13DD52312AB4B03310DCD7F48A9DA04FD50"
    "E8083969EDB767B0CF6095179A163AB3661A05FBD5FAAAE82918A9962F0B93B8"
    "55F97993EC975EEAA80D740ADBF4FF747359D041D5C33EA71D281E446B14773B"
    "CA97B43A23FB801676BD207A436C6481F1D2B9078717461A5B9D32E688F87748"
    "544523B524B0D57D5EA77A2775D2ECFA032CFBDBF52FB3786160279004E57AE6"
    "AF874E7303CE53299CCC041C7BC308D82A5698F3A8D0C38271AE35F8E9DBFBB6"
    "94B5C803D89F7AE435DE236D525F54759B65E372FCD68EF20FA7111F9E4AFF73";

enum { width = (sizeof(modulus) - 1) / 2, hash_size = 32 };

static int digest(uint8_t *out, const inix_bytes *parts, size_t count) {
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    int ok = ctx && EVP_DigestInit_ex(ctx, EVP_sha256(), NULL);
    for (size_t i = 0; ok && i < count; ++i) ok = EVP_DigestUpdate(ctx, parts[i].data, parts[i].len);
    ok = ok && EVP_DigestFinal_ex(ctx, out, NULL);
    EVP_MD_CTX_free(ctx);
    return ok;
}

#define HASH(to, ...) digest(to, (inix_bytes[]){__VA_ARGS__}, sizeof((inix_bytes[]){__VA_ARGS__}) / sizeof(inix_bytes))
#define VIEW(buf) view(buf, sizeof(buf))

static int init(BN_CTX *ctx, inix_bytes secret, BIGNUM *n, BIGNUM *g, BIGNUM *a, BIGNUM *A) {
    return A && secret.len == hash_size && BN_hex2bn(&n, modulus) &&
           BN_set_word(g, 2) && BN_bin2bn(secret.data, hash_size, a) && !BN_is_zero(a) &&
           BN_mod_exp_mont_consttime(A, g, a, n, ctx, NULL);
}

inix_output inix_srp_public(inix_bytes secret) {
    BN_CTX *ctx = BN_CTX_secure_new();
    if (!ctx) return EMPTY;
    BN_CTX_start(ctx);
    BIGNUM *n = BN_CTX_get(ctx), *g = BN_CTX_get(ctx), *a = BN_CTX_get(ctx), *A = BN_CTX_get(ctx);
    uint8_t data[width];
    inix_output result = EMPTY;
    if (init(ctx, secret, n, g, a, A)) {
        int size = BN_bn2bin(A, data);
        if (size > 0) result = copy_bytes(data, (size_t)size);
    }
    BN_CTX_end(ctx);
    BN_CTX_free(ctx);
    return result;
}

inix_output inix_srp_proof(inix_bytes secret, inix_bytes user, inix_bytes password_key,
                           inix_bytes salt, inix_bytes server_public) {
    if (!user.len || password_key.len != hash_size || !salt.len ||
        !server_public.len || server_public.len > width) return EMPTY;
    BN_CTX *ctx = BN_CTX_secure_new();
    if (!ctx) return EMPTY;
    BN_CTX_start(ctx);
    BIGNUM *n = BN_CTX_get(ctx), *g = BN_CTX_get(ctx), *a = BN_CTX_get(ctx), *A = BN_CTX_get(ctx);
    BIGNUM *B = BN_CTX_get(ctx), *u = BN_CTX_get(ctx), *k = BN_CTX_get(ctx), *x = BN_CTX_get(ctx);
    BIGNUM *base = BN_CTX_get(ctx), *exponent = BN_CTX_get(ctx), *S = BN_CTX_get(ctx);
    uint8_t Nbuf[width], gbuf[width], Abuf[width], Bbuf[width], shared[width];
    uint8_t hash[hash_size], inner[hash_size], mix[hash_size], username[hash_size];
    uint8_t result[3 * hash_size];
    uint8_t *K = result, *M1 = result + hash_size, *M2 = result + 2 * hash_size;
    inix_output output = EMPTY;
    if (!S || !init(ctx, secret, n, g, a, A) ||
        !BN_bin2bn(server_public.data, (int)server_public.len, B) || BN_is_zero(B) || BN_cmp(B, n) >= 0 ||
        BN_bn2binpad(n, Nbuf, width) != width || BN_bn2binpad(g, gbuf, width) != width ||
        BN_bn2binpad(A, Abuf, width) != width || BN_bn2binpad(B, Bbuf, width) != width ||
        !HASH(hash, VIEW(Nbuf), VIEW(gbuf)) || !BN_bin2bn(hash, hash_size, k) ||
        !HASH(hash, VIEW(Abuf), VIEW(Bbuf)) || !BN_bin2bn(hash, hash_size, u) || BN_is_zero(u) ||
        !HASH(inner, view(":", 1), password_key) || !HASH(hash, salt, VIEW(inner)) || !BN_bin2bn(hash, hash_size, x) ||
        !BN_mod_exp_mont_consttime(base, g, x, n, ctx, NULL) || !BN_mod_mul(base, base, k, n, ctx) ||
        !BN_mod_sub(base, B, base, n, ctx) || BN_is_zero(base) ||
        !BN_mul(exponent, u, x, ctx) || !BN_add(exponent, a, exponent) ||
        !BN_mod_exp_mont_consttime(S, base, exponent, n, ctx, NULL) || BN_is_zero(S)) goto done;

    int length = BN_bn2bin(S, shared);
    if (length <= 0 || !HASH(K, view(shared, (size_t)length)) || !HASH(hash, VIEW(gbuf)) ||
        !HASH(mix, VIEW(Nbuf)) || !HASH(username, user)) goto done;
    for (int i = 0; i < hash_size; ++i) mix[i] ^= hash[i];
    size_t size = (size_t)BN_num_bytes(A);
    inix_bytes public_key = view(Abuf + width - size, size);
    if (HASH(M1, VIEW(mix), VIEW(username), salt, public_key, server_public, view(K, hash_size)) &&
        HASH(M2, public_key, view(M1, hash_size), view(K, hash_size))) output = copy_bytes(result, sizeof(result));
done:
    OPENSSL_cleanse(shared, sizeof(shared));
    OPENSSL_cleanse(inner, sizeof(inner));
    OPENSSL_cleanse(hash, sizeof(hash));
    OPENSSL_cleanse(result, sizeof(result));
    BN_CTX_end(ctx);
    BN_CTX_free(ctx);
    return output;
}
