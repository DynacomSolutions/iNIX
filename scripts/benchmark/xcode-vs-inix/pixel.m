// Use the Objective-C layout encoding to seed the same RGBA image on both hosts.
typedef struct Pixel {
    unsigned char red, green, blue, alpha;
} Pixel;

unsigned pixel_seed(void) {
    const char *p = @encode(Pixel);
    unsigned seed = 0;
    while (*p) seed = seed * 33u + (unsigned char)*p++;
    return seed;
}
