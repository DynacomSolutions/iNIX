// Paired TLS for lockdownd and its services. No DNS, HTTP proxy or remote relay.
#include "internal.h"
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/tcp.h>
#include <openssl/ssl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

struct inix_channel {
    int fd;
    SSL *ssl;
    X509 *peer;
};

inix_channel *inix_channel_open(const char *ipv4, uint16_t port, int timeout_seconds) {
    struct sockaddr_in addr = {.sin_port = htons(port), .sin_family = AF_INET};
    if (inet_pton(AF_INET, ipv4, &addr.sin_addr) != 1 || !port || timeout_seconds <= 0) return NULL;
    uint32_t ip = ntohl(addr.sin_addr.s_addr);
    if ((ip >> 24) != 127 && (ip >> 24) != 10 && (ip >> 20) != 0xac1 && (ip >> 16) != 0xc0a8)
        return NULL;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return NULL;
    struct timeval timeout = {.tv_sec = timeout_seconds};
#ifdef __APPLE__
    int enabled = 1;
    addr.sin_len = sizeof(addr);
    if (setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)) ||
        setsockopt(fd, IPPROTO_TCP, TCP_CONNECTIONTIMEOUT, &timeout_seconds, sizeof(timeout_seconds))) goto fail;
#endif
    if (setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)) ||
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
        connect(fd, (struct sockaddr *)&addr, sizeof(addr))) goto fail;
    inix_channel *channel = OPENSSL_zalloc(sizeof(inix_channel));
    if (channel) {
        channel->fd = fd;
        return channel;
    }
fail:
    close(fd);
    return NULL;
}

static int check_paired_device(X509_STORE_CTX *store, void *context) {
    inix_channel *channel = context;
    X509 *offered = X509_STORE_CTX_get0_cert(store);
    return offered && X509_cmp(offered, channel->peer) == 0;
}

static X509 *read_certificate(inix_bytes raw) {
    BIO *bio = read_bio(raw);
    X509 *cert = bio ? PEM_read_bio_X509(bio, NULL, no_password, NULL) : NULL;
    BIO_free(bio);
    return cert;
}

int inix_channel_tls(inix_channel *c, inix_bytes certificate, inix_bytes key, inix_bytes peer) {
    if (!c || c->ssl || c->peer) return 0;
    SSL_CTX *ctx = SSL_CTX_new(TLS_client_method());
    EVP_PKEY *private_key = read_private_key(key);
    X509 *host = read_certificate(certificate);
    c->peer = read_certificate(peer);
    int ok = 0;
    if (ctx && private_key && host && c->peer &&
        SSL_CTX_use_certificate(ctx, host) == 1 && SSL_CTX_use_PrivateKey(ctx, private_key) == 1 &&
        SSL_CTX_check_private_key(ctx) == 1) {
        SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER, NULL);
        SSL_CTX_set_cert_verify_callback(ctx, check_paired_device, c);
        c->ssl = SSL_new(ctx);
        ok = c->ssl && SSL_set_fd(c->ssl, c->fd) == 1 && SSL_connect(c->ssl) == 1 &&
             SSL_get0_peer_certificate(c->ssl) != NULL;
    }
    SSL_CTX_free(ctx);
    EVP_PKEY_free(private_key);
    X509_free(host);
    return ok;
}

int inix_channel_read(inix_channel *c, uint8_t *out, size_t len) {
    while (len) {
        ssize_t n = c->ssl ? SSL_read(c->ssl, out, (int)(len > INT_MAX ? INT_MAX : len)) :
                             recv(c->fd, out, len, 0);
        if (n < 0 && !c->ssl && errno == EINTR) continue;
        if (n <= 0) return 0;
        out += n;
        len -= (size_t)n;
    }
    return 1;
}

int inix_channel_write(inix_channel *c, inix_bytes data) {
    while (data.len) {
        ssize_t n = c->ssl ? SSL_write(c->ssl, data.data, (int)(data.len > INT_MAX ? INT_MAX : data.len)) :
                             send(c->fd, data.data, data.len, 0);
        if (n < 0 && !c->ssl && errno == EINTR) continue;
        if (n <= 0) return 0;
        data.data += n;
        data.len -= (size_t)n;
    }
    return 1;
}

// Wake a blocked heartbeat read. Only its reader may touch the TLS state.
void inix_channel_interrupt(inix_channel *c) {
    if (c) shutdown(c->fd, SHUT_RDWR);
}

void inix_channel_close(inix_channel *c) {
    if (!c) return;
    SSL_free(c->ssl);
    X509_free(c->peer);
    close(c->fd);
    OPENSSL_free(c);
}
