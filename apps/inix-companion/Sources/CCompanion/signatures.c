#include "internal.h"

#if (defined(__APPLE__) && TARGET_OS_IOS) || defined(INIX_TEST_SIGNER)
#include <rcodesign.h>

// The caller owns a fresh, private staging directory. Require a real identity
// and explicit entitlements. No ad hoc fallback or timestamp service.
int inix_sign_bundle(const char *path, inix_bytes pem, inix_bytes der, inix_bytes entitlements) {
    if (!path || !pem.len || !der.len || !entitlements.len) return 0;
    rcodesign_identity identity = {der.data, der.len, pem.data, pem.len};
    rcodesign_entitlements item = {"", entitlements.data, entitlements.len};
    rcodesign_sign_options options = {NULL, &item, 1, 0};
    return rcodesign_sign(path, NULL, &identity, &options, NULL) == 0;
}
#endif
#include <openssl/cms.h>
#include <openssl/x509v3.h>

static inix_output contents(BIO *bio) {
    char *data = NULL;
    long length = BIO_get_mem_data(bio, &data);
    return length > 0 ? copy_bytes(data, (size_t)length) : EMPTY;
}

inix_output inix_csr(inix_bytes pem) {
    EVP_PKEY *key = read_private_key(pem);
    X509_REQ *request = X509_REQ_new();
    X509_NAME *name = X509_NAME_new();
    BIO *out = BIO_new(BIO_s_mem());
    inix_output result = EMPTY;
    if (key && request && name && out &&
        X509_NAME_add_entry_by_NID(name, NID_commonName, MBSTRING_ASC,
                                   (unsigned char *)"iNIX Companion", -1, -1, 0) == 1 &&
        X509_REQ_set_version(request, 0) && X509_REQ_set_subject_name(request, name) &&
        X509_REQ_set_pubkey(request, key) && X509_REQ_sign(request, key, EVP_sha256()) > 0 &&
        PEM_write_bio_X509_REQ(out, request)) result = contents(out);
    BIO_free(out);
    X509_NAME_free(name);
    X509_REQ_free(request);
    EVP_PKEY_free(key);
    return result;
}

static X509 *parse_cert(inix_bytes der) {
    if (!der.len || der.len > LONG_MAX) return NULL;
    const uint8_t *cursor = der.data;
    X509 *cert = d2i_X509(NULL, &cursor, (long)der.len);
    if (cursor != der.data + der.len) {
        X509_free(cert);
        return NULL;
    }
    return cert;
}

static CMS_ContentInfo *parse_cms(inix_bytes der) {
    if (!der.len || der.len > LONG_MAX) return NULL;
    const uint8_t *cursor = der.data;
    CMS_ContentInfo *cms = d2i_CMS_ContentInfo(NULL, &cursor, (long)der.len);
    if (cursor != der.data + der.len) {
        CMS_ContentInfo_free(cms);
        return NULL;
    }
    return cms;
}

int inix_identity_valid(inix_bytes pem, inix_bytes der, const char *team, int64_t through) {
    X509 *cert = parse_cert(der);
    EVP_PKEY *key = read_private_key(pem);
    time_t expiry = (time_t)through;
    char unit[256];
    int ok = cert && key && X509_check_private_key(cert, key) == 1 &&
        X509_cmp_current_time(X509_get0_notBefore(cert)) < 0 &&
        X509_cmp_time(X509_get0_notAfter(cert), &expiry) > 0 &&
        X509_NAME_get_text_by_NID(X509_get_subject_name(cert), NID_organizationalUnitName,
                                  unit, sizeof(unit)) == (int)strlen(team) && strcmp(unit, team) == 0;
    X509_free(cert);
    EVP_PKEY_free(key);
    return ok;
}

// Verify the CMS with an isolated Apple-only store. Its leaf signs profiles,
// not S/MIME. The authenticated eContent is the only plist returned to Swift.
inix_output inix_verify_profile(inix_bytes raw, const inix_bytes *roots, size_t count) {
    CMS_ContentInfo *cms = parse_cms(raw);
    X509_STORE *store = X509_STORE_new();
    BIO *out = BIO_new(BIO_s_mem());
    inix_output result = EMPTY;
    if (!cms || !count || CMS_is_detached(cms) != 0 || !out || !store ||
        !X509_STORE_set_purpose(store, X509_PURPOSE_ANY)) goto done;
    for (size_t i = 0; i < count; ++i) {
        X509 *root = parse_cert(roots[i]);
        int ok = root && X509_STORE_add_cert(store, root);
        X509_free(root);
        if (!ok) goto done;
    }
    if (CMS_verify(cms, NULL, store, NULL, out, CMS_BINARY) != 1) goto done;
    STACK_OF(X509) *signers = CMS_get0_signers(cms);
    if (signers && sk_X509_num(signers) == 1) {
        static const char profile_signer_cn[] = "Apple iPhone OS Provisioning Profile Signing";
        X509_NAME *subject = X509_get_subject_name(sk_X509_value(signers, 0));
        char common[256];
        if (X509_NAME_get_text_by_NID(subject, NID_commonName, common, sizeof(common)) ==
                (int)(sizeof(profile_signer_cn) - 1) &&
            strcmp(common, profile_signer_cn) == 0) result = contents(out);
    }
    sk_X509_free(signers);
done:
    BIO_free(out);
    X509_STORE_free(store);
    CMS_ContentInfo_free(cms);
    return result;
}

// The signer must be the exact DER certificate in the verified provisioning
// profile. Never select certificates from the untrusted Mach-O signature.
int inix_verify_signature(inix_bytes message, inix_bytes raw, inix_bytes der) {
    CMS_ContentInfo *cms = parse_cms(raw);
    X509 *leaf = parse_cert(der);
    STACK_OF(X509) *trusted = sk_X509_new_null();
    BIO *content = read_bio(message);
    int ok = cms && CMS_is_detached(cms) == 1 && leaf && trusted && content &&
        sk_X509_push(trusted, leaf) && sk_CMS_SignerInfo_num(CMS_get0_SignerInfos(cms)) == 1 &&
        CMS_verify(cms, trusted, NULL, content, NULL,
                   CMS_NOINTERN | CMS_NO_SIGNER_CERT_VERIFY | CMS_BINARY) == 1;
    BIO_free(content);
    sk_X509_free(trusted);
    X509_free(leaf);
    CMS_ContentInfo_free(cms);
    return ok;
}
