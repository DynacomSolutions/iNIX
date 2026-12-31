#import "ParityRunner.h"

static NSDictionary<NSString *, NSString *> *PRFallbackStringsEnGB(void) {
    static NSDictionary<NSString *, NSString *> *table = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        table = @{
            @"app.title": @"iNIX Parity Runner",
            @"app.subtitle": @"Native macOS ARM64 verification harness built on Linux with iNIX",
            @"language.label": @"Language",
            @"target.title": @"Target Artifact",
            @"target.self": @"Self-test only (iNIX Parity Runner.app)",
            @"target.choose": @"Choose .app / .dmg / .pkg…",
            @"target.clear": @"Clear",
            @"target.drop_hint": @"Drop an .app, .dmg, or .pkg here to verify Gatekeeper and signing alongside the host checks.",
            @"options.quarantine": @"Run quarantine xattr probe on a temporary copy",
            @"button.run_all": @"Run All Parity Tests",
            @"button.running": @"Running…",
            @"button.export": @"Export Report…",
            @"button.copy_json": @"Copy Report JSON",
            @"copy.success": @"Copied JSON report to clipboard.",
            @"button.show_details": @"Show Details",
            @"button.hide_details": @"Hide Details",
            @"button.quit": @"Quit",
            @"menu.quit": @"Quit iNIX Parity Runner",
            @"menu.run": @"Run All Parity Tests",
            @"menu.export": @"Export Report…",
            @"status.pending": @"Pending",
            @"status.running": @"Running",
            @"status.pass": @"Verified",
            @"status.warn": @"Warn",
            @"status.partial": @"Partial",
            @"status.needs_hardware": @"Needs Hardware",
            @"status.fail": @"Failed",
            @"status.skipped": @"Skipped",
            @"summary.idle": @"Ready to run 9 native macOS ARM64 parity checks.",
            @"summary.running": @"Running native parity checks…",
            @"summary.format": @"Verified: %lu · Needs Hardware: %lu · Warn: %lu · Failed: %lu · Skipped: %lu",
            @"export.title": @"Export Parity Report",
            @"export.message": @"Choose a folder for the timestamped JSON and standalone HTML reports.",
            @"export.success": @"Exported JSON and HTML reports to %@",
            @"export.failed": @"Export failed: %@",
            @"check.env.title": @"Environment & Hardware Probe",
            @"check.env.summary": @"Checks macOS version, arm64 architecture, Gatekeeper status, and Xcode/CLT.",
            @"check.bundle.title": @"Self-Bundle & Resource Parity Check",
            @"check.bundle.summary": @"Verifies Mach-O arm64 slice, Info.plist, AppIcon.icns, and en-GB/th resources.",
            @"check.gatekeeper.title": @"Gatekeeper & Code Signing Verification",
            @"check.gatekeeper.summary": @"Runs codesign, pkgutil, and spctl assessments on this app, fixtures, and any selected artifact.",
            @"check.pkg_trust.title": @"Installer Package Trust (gk_mac_pkg_trust)",
            @"check.pkg_trust.summary": @"Checks Developer ID Installer .pkg signature, Team ID pin, and spctl install assessment.",
            @"check.offline.title": @"Offline Stapled Ticket Check (gk_mac_offline)",
            @"check.offline.summary": @"Runs xcrun stapler validate and spctl assessment for offline Gatekeeper launch.",
            @"check.oracles.title": @"Xcode Resource Compiler Oracles",
            @"check.oracles.summary": @"Compiles minimal fixtures via xcrun scntool, ibtool, actool, momc, metal, and coremlc with SHA-256 and timings.",
            @"check.gui.title": @"GUI & Display Launch Check",
            @"check.gui.summary": @"Verifies AppKit rendering, Retina scale factor, and English/Thai glyph shaping.",
            @"check.simctl.title": @"Simulator Verification (xcrun simctl)",
            @"check.simctl.summary": @"Checks installed Simulator runtimes and Apple Silicon simulator devices.",
            @"check.perf.title": @"Apple Silicon Performance Baseline",
            @"check.perf.summary": @"Records monotonic per-check duration_ms, chip model, macOS version, and Xcode version.",
            @"report.heading": @"iNIX Parity Runner Report",
            @"report.generated": @"Generated",
            @"report.language": @"Language",
            @"report.target": @"Target",
            @"report.host": @"Host",
            @"report.duration": @"Duration",
            @"report.diagnostics": @"Diagnostics",
            @"update.version_format": @"Version %@",
            @"update.check": @"Check for Updates",
            @"update.checking": @"Checking for updates…",
            @"update.up_to_date": @"Up to date (%@)",
            @"update.available": @"Update available: %@",
            @"update.install": @"Install Update (%@)",
            @"update.downloading": @"Downloading %@…",
            @"update.installing": @"Verifying and installing update…",
            @"update.error": @"Update failed: %@",
            @"menu.check_updates": @"Check for Updates…",
        };
    });
    return table;
}

static NSDictionary<NSString *, NSString *> *PRFallbackStringsTh(void) {
    static NSDictionary<NSString *, NSString *> *table = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        table = @{
            @"app.title": @"iNIX Parity Runner",
            @"app.subtitle": @"ชุดทดสอบความเข้ากันได้ macOS ARM64 แบบเนทีฟที่สร้างบน Linux ด้วย iNIX",
            @"language.label": @"ภาษา",
            @"target.title": @"ไฟล์เป้าหมาย",
            @"target.self": @"ทดสอบตัวเองเท่านั้น (iNIX Parity Runner.app)",
            @"target.choose": @"เลือก .app / .dmg / .pkg…",
            @"target.clear": @"ล้างค่า",
            @"target.drop_hint": @"วางไฟล์ .app, .dmg หรือ .pkg ที่นี่เพื่อตรวจสอบ Gatekeeper และการลงนามโค้ด",
            @"options.quarantine": @"ทดสอบ quarantine xattr บนสำเนาชั่วคราว",
            @"button.run_all": @"รันการทดสอบทั้งหมด",
            @"button.running": @"กำลังรัน…",
            @"button.export": @"ส่งออกรายงาน…",
            @"button.copy_json": @"คัดลอกรายงาน JSON",
            @"copy.success": @"คัดลอกรายงาน JSON ไปยังคลิปบอร์ดแล้ว",
            @"button.show_details": @"แสดงรายละเอียด",
            @"button.hide_details": @"ซ่อนรายละเอียด",
            @"button.quit": @"ออก",
            @"menu.quit": @"ออกจาก iNIX Parity Runner",
            @"menu.run": @"รันการทดสอบทั้งหมด",
            @"menu.export": @"ส่งออกรายงาน…",
            @"status.pending": @"รอดำเนินการ",
            @"status.running": @"กำลังรัน",
            @"status.pass": @"ยืนยันแล้ว",
            @"status.warn": @"คำเตือน",
            @"status.partial": @"บางส่วน",
            @"status.needs_hardware": @"ต้องใช้ฮาร์ดแวร์",
            @"status.fail": @"ไม่ผ่าน",
            @"status.skipped": @"ข้าม",
            @"summary.idle": @"พร้อมรันการทดสอบความเข้ากันได้ macOS ARM64 จำนวน 9 รายการ",
            @"summary.running": @"กำลังรันการทดสอบแบบเนทีฟ…",
            @"summary.format": @"ยืนยันแล้ว: %lu · ต้องใช้ฮาร์ดแวร์: %lu · คำเตือน: %lu · ไม่ผ่าน: %lu · ข้าม: %lu",
            @"export.title": @"ส่งออกรายงานความเข้ากันได้",
            @"export.message": @"เลือกโฟลเดอร์สำหรับบันทึกรายงาน JSON และ HTML แบบสแตนด์อโลน",
            @"export.success": @"ส่งออกรายงาน JSON และ HTML ไปที่ %@",
            @"export.failed": @"ส่งออกไม่สำเร็จ: %@",
            @"check.env.title": @"ตรวจสอบสภาพแวดล้อมและฮาร์ดแวร์",
            @"check.env.summary": @"ตรวจสอบเวอร์ชัน macOS, สถาปัตยกรรม arm64, Gatekeeper และ Xcode/CLT",
            @"check.bundle.title": @"ตรวจสอบบันเดิลและทรัพยากรของแอป",
            @"check.bundle.summary": @"ตรวจสอบ Mach-O arm64, Info.plist, AppIcon.icns และทรัพยากร en-GB/th",
            @"check.gatekeeper.title": @"ตรวจสอบ Gatekeeper และการลงนามโค้ด",
            @"check.gatekeeper.summary": @"รัน codesign, pkgutil และ spctl บนแอปนี้ ไฟล์ทดสอบที่แนบมา และไฟล์ที่ผู้ใช้เลือก",
            @"check.pkg_trust.title": @"ความเชื่อถือแพ็กเกจติดตั้ง (gk_mac_pkg_trust)",
            @"check.pkg_trust.summary": @"ตรวจสอบลายเซ็น Developer ID Installer .pkg, Team ID และ spctl สำหรับการติดตั้ง",
            @"check.offline.title": @"ตรวจสอบตั๋วออฟไลน์ (gk_mac_offline)",
            @"check.offline.summary": @"รัน xcrun stapler validate และ spctl สำหรับการเปิดแอปแบบออฟไลน์",
            @"check.oracles.title": @"ตรวจสอบตัวคอมไพล์ทรัพยากร Xcode",
            @"check.oracles.summary": @"คอมไพล์ไฟล์ทดสอบผ่าน xcrun scntool, ibtool, actool, momc, metal และ coremlc พร้อม SHA-256 และเวลา",
            @"check.gui.title": @"ตรวจสอบ GUI และการแสดงผล",
            @"check.gui.summary": @"ตรวจสอบการแสดงผล AppKit, Retina scale และอักษรอังกฤษ/ไทย",
            @"check.simctl.title": @"ตรวจสอบ Simulator (xcrun simctl)",
            @"check.simctl.summary": @"ตรวจสอบ Simulator runtime และอุปกรณ์ Apple Silicon ที่ติดตั้ง",
            @"check.perf.title": @"ค่าอ้างอิงประสิทธิภาพ Apple Silicon",
            @"check.perf.summary": @"บันทึก duration_ms แบบ monotonic ชื่อชิป เวอร์ชัน macOS และเวอร์ชัน Xcode",
            @"report.heading": @"รายงาน iNIX Parity Runner",
            @"report.generated": @"สร้างเมื่อ",
            @"report.language": @"ภาษา",
            @"report.target": @"เป้าหมาย",
            @"report.host": @"เครื่องโฮสต์",
            @"report.duration": @"ระยะเวลา",
            @"report.diagnostics": @"รายละเอียดการวินิจฉัย",
            @"update.version_format": @"เวอร์ชัน %@",
            @"update.check": @"ตรวจสอบอัปเดต",
            @"update.checking": @"กำลังตรวจสอบอัปเดต…",
            @"update.up_to_date": @"เป็นเวอร์ชันล่าสุดแล้ว (%@)",
            @"update.available": @"มีอัปเดตใหม่: %@",
            @"update.install": @"ติดตั้งอัปเดต (%@)",
            @"update.downloading": @"กำลังดาวน์โหลด %@…",
            @"update.installing": @"กำลังตรวจสอบและติดตั้งอัปเดต…",
            @"update.error": @"อัปเดตไม่สำเร็จ: %@",
            @"menu.check_updates": @"ตรวจสอบอัปเดต…",
        };
    });
    return table;
}

@implementation PRLocalizer

+ (NSString *)codeForLanguage:(PRLanguage)language {
    return language == PRLanguageTh ? @"th" : @"en-GB";
}

+ (NSString *)displayNameForLanguage:(PRLanguage)language {
    return language == PRLanguageTh ? @"ภาษาไทย (TH)" : @"English (UK)";
}

+ (NSBundle *)bundleForLanguage:(PRLanguage)language {
    static NSMutableDictionary<NSString *, NSBundle *> *cache = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        cache = [NSMutableDictionary dictionary];
    });
    NSString *code = [self codeForLanguage:language];
    @synchronized(cache) {
        NSBundle *cached = cache[code];
        if (cached) {
            return cached;
        }
        NSString *path = [[NSBundle mainBundle] pathForResource:code ofType:@"lproj"];
        if (path) {
            NSBundle *bundle = [NSBundle bundleWithPath:path];
            if (bundle) {
                cache[code] = bundle;
                return bundle;
            }
        }
    }
    return nil;
}

+ (NSString *)text:(NSString *)key language:(PRLanguage)language {
    NSBundle *lproj = [self bundleForLanguage:language];
    if (lproj) {
        NSString *sentinel = @"__PR_MISSING_KEY__";
        NSString *value = [lproj localizedStringForKey:key value:sentinel table:@"Localizable"];
        if (value && ![value isEqualToString:sentinel]) {
            return value;
        }
    }
    NSDictionary<NSString *, NSString *> *fallback =
        language == PRLanguageTh ? PRFallbackStringsTh() : PRFallbackStringsEnGB();
    return fallback[key] ?: PRFallbackStringsEnGB()[key] ?: key;
}

+ (NSImage *)flagImageForLanguage:(PRLanguage)language size:(NSSize)size {
    NSImage *image = [NSImage imageWithSize:size flipped:NO drawingHandler:^BOOL(NSRect rect) {
        NSBezierPath *clip = [NSBezierPath bezierPathWithRoundedRect:rect xRadius:2.5 yRadius:2.5];
        [clip addClip];

        if (language == PRLanguageEnGB) {
            // Union Jack vector rendering (navy base, white & red saltire/cross).
            [[NSColor colorWithSRGBRed:0.004 green:0.129 blue:0.412 alpha:1.0] setFill];
            NSRectFill(rect);

            NSBezierPath *whiteSaltire = [NSBezierPath bezierPath];
            [whiteSaltire moveToPoint:NSMakePoint(0, 0)];
            [whiteSaltire lineToPoint:NSMakePoint(rect.size.width, rect.size.height)];
            [whiteSaltire moveToPoint:NSMakePoint(rect.size.width, 0)];
            [whiteSaltire lineToPoint:NSMakePoint(0, rect.size.height)];
            [whiteSaltire setLineWidth:rect.size.height * 0.28];
            [[NSColor whiteColor] setStroke];
            [whiteSaltire stroke];

            NSBezierPath *redSaltire = [NSBezierPath bezierPath];
            [redSaltire moveToPoint:NSMakePoint(0, 0)];
            [redSaltire lineToPoint:NSMakePoint(rect.size.width, rect.size.height)];
            [redSaltire moveToPoint:NSMakePoint(rect.size.width, 0)];
            [redSaltire lineToPoint:NSMakePoint(0, rect.size.height)];
            [redSaltire setLineWidth:rect.size.height * 0.12];
            [[NSColor colorWithSRGBRed:0.784 green:0.063 blue:0.180 alpha:1.0] setStroke];
            [redSaltire stroke];

            [[NSColor whiteColor] setFill];
            NSRectFill(NSMakeRect(rect.size.width * 0.36, 0, rect.size.width * 0.28, rect.size.height));
            NSRectFill(NSMakeRect(0, rect.size.height * 0.30, rect.size.width, rect.size.height * 0.40));

            [[NSColor colorWithSRGBRed:0.784 green:0.063 blue:0.180 alpha:1.0] setFill];
            NSRectFill(NSMakeRect(rect.size.width * 0.41, 0, rect.size.width * 0.18, rect.size.height));
            NSRectFill(NSMakeRect(0, rect.size.height * 0.38, rect.size.width, rect.size.height * 0.24));
        } else {
            // Thai Tricolour: red / white / navy (double) / white / red (1:1:2:1:1).
            CGFloat unit = rect.size.height / 6.0;
            NSColor *red = [NSColor colorWithSRGBRed:0.647 green:0.098 blue:0.192 alpha:1.0];
            NSColor *navy = [NSColor colorWithSRGBRed:0.176 green:0.165 blue:0.290 alpha:1.0];
            [red setFill];
            NSRectFill(NSMakeRect(0, 0, rect.size.width, unit));
            NSRectFill(NSMakeRect(0, unit * 5.0, rect.size.width, unit));
            [[NSColor whiteColor] setFill];
            NSRectFill(NSMakeRect(0, unit, rect.size.width, unit));
            NSRectFill(NSMakeRect(0, unit * 4.0, rect.size.width, unit));
            [navy setFill];
            NSRectFill(NSMakeRect(0, unit * 2.0, rect.size.width, unit * 2.0));
        }

        [[NSColor colorWithWhite:0.0 alpha:0.22] setStroke];
        [clip setLineWidth:1.0];
        [clip stroke];
        return YES;
    }];
    image.template = NO;
    return image;
}

+ (NSString *)statusKey:(PRCheckStatus)status {
    switch (status) {
        case PRCheckStatusPending: return @"pending";
        case PRCheckStatusRunning: return @"running";
        case PRCheckStatusPass: return @"pass";
        case PRCheckStatusWarn: return @"warn";
        case PRCheckStatusPartial: return @"partial";
        case PRCheckStatusNeedsHardware: return @"needs_hardware";
        case PRCheckStatusFail: return @"fail";
        case PRCheckStatusSkipped: return @"skipped";
    }
    return @"pending";
}

+ (NSString *)statusLabel:(PRCheckStatus)status language:(PRLanguage)language {
    NSString *key = [NSString stringWithFormat:@"status.%@", [self statusKey:status]];
    return [self text:key language:language];
}

@end
