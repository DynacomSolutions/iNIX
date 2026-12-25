/* 10.INIX-859: the simulated device's logging filter. On the Mac the device's diagnosticd writes <device data>/Library/Preferences/Logging/
 * com.apple.diagnosticd.filter.plist (62 bytes, {global = 0x900070000}) about 1 s after it starts at boot, before any app (xctest-oracle run in
 * docs/research/artifacts/inix-859); libtrace reads it, and with it debug messages are off. Without it (Linux before 859) libtrace's global
 * level is debug, and lsd sent each debug message (R3 58f-58h, run 61). This app prints the file's bytes as hex and what os_log_type_enabled
 * gives for debug and info, then exits 0:
 *   logfilter859 file <hex>|absent debug <0|1> info <0|1> */
#include <os/log.h>
#include <stdio.h>
#include <stdlib.h>

int main(void)
{
    const char *d = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
    char p[1024], hex[1024] = "absent";
    snprintf(p, sizeof p, "%s/Library/Preferences/Logging/com.apple.diagnosticd.filter.plist", d ? d : "");
    FILE *f = d ? fopen(p, "rb") : NULL;
    if (f) {
        unsigned char b[400]; size_t n = fread(b, 1, sizeof b, f); fclose(f);
        for (size_t i = 0; i < n; i++) snprintf(hex + 2 * i, 3, "%02x", b[i]);
        if (!n) snprintf(hex, sizeof hex, "empty");
    }
    printf("logfilter859 file %s debug %d info %d\n", hex, os_log_type_enabled(OS_LOG_DEFAULT, OS_LOG_TYPE_DEBUG),
           os_log_type_enabled(OS_LOG_DEFAULT, OS_LOG_TYPE_INFO));
    return 0;
}
