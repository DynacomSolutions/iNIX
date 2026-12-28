// All three builds call the same Objective-C and Embedded Swift code.
extern unsigned pixel_seed(void);
extern unsigned render(unsigned seed, unsigned pixels);
extern long write(int fd, const void *data, unsigned long count);

int main(void) {
    unsigned seed = pixel_seed();
    unsigned result = seed;
    for (unsigned frame = 0; frame < 32; frame++)
        result = render(result, 512 * 512);
    unsigned words[] = {seed, result};
    return write(1, words, sizeof(words)) == sizeof(words) ? 0 : 1;
}
