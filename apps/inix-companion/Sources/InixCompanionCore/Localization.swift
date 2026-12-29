import Foundation

public enum AppLanguage: String, CaseIterable, Codable, Identifiable, Sendable {
    case enGB = "en-GB"
    case th = "th"

    public static let defaultsKey = "inix.companion.language"

    public var id: String { rawValue }

    public var nativeDisplayName: String {
        switch self {
        case .enGB:
            return "English (UK)"
        case .th:
            return "ไทย"
        }
    }

    public var flagEmoji: String {
        switch self {
        case .enGB:
            return "🇬🇧"
        case .th:
            return "🇹🇭"
        }
    }

    public var localeIdentifier: String {
        rawValue
    }

    public var locale: Locale {
        Locale(identifier: rawValue)
    }

    public static func resolve(
        storedValue: String? = nil,
        preferredLanguages: [String] = Locale.preferredLanguages
    ) -> AppLanguage {
        if let storedValue, let exact = AppLanguage(rawValue: storedValue) {
            return exact
        }
        if let storedValue {
            let lowered = storedValue.lowercased()
            if lowered.hasPrefix("th") {
                return .th
            }
            if lowered.hasPrefix("en") {
                return .enGB
            }
        }
        for preferred in preferredLanguages {
            let lowered = preferred.lowercased()
            if lowered.hasPrefix("th") {
                return .th
            }
            if lowered.hasPrefix("en") {
                return .enGB
            }
        }
        return .enGB
    }
}

public enum CompanionLocalizer {
    public static func text(_ key: String, language: AppLanguage) -> String {
        switch language {
        case .enGB:
            return enGB[key] ?? key
        case .th:
            return th[key] ?? enGB[key] ?? key
        }
    }

    public static func format(
        _ key: String,
        language: AppLanguage,
        _ arguments: CVarArg...
    ) -> String {
        let template = text(key, language: language)
        return String(format: template, locale: language.locale, arguments: arguments)
    }

    public static func formatRemainingTTL(_ seconds: TimeInterval, language: AppLanguage) -> String {
        if seconds <= 0 {
            return text("ttl.expired", language: language)
        }
        let totalMinutes = Int(seconds / 60)
        let days = totalMinutes / (24 * 60)
        let hours = (totalMinutes % (24 * 60)) / 60
        let minutes = totalMinutes % 60
        if days > 0 {
            return format("ttl.dhm", language: language, days, hours, minutes)
        }
        if hours > 0 {
            return format("ttl.hm", language: language, hours, minutes)
        }
        return format("ttl.m", language: language, max(1, minutes))
    }

    public static func statusLabel(for decision: RefreshDecision, language: AppLanguage) -> String {
        switch decision {
        case .skip:
            return text("status.badge.valid", language: language)
        case .refreshDue:
            return text("status.badge.due", language: language)
        case .expired:
            return text("status.badge.expired", language: language)
        }
    }

    public static func formatDate(_ date: Date, language: AppLanguage) -> String {
        let formatter = DateFormatter()
        formatter.locale = language.locale
        formatter.dateStyle = .medium
        formatter.timeStyle = .short
        return formatter.string(from: date)
    }

    public static func allKeys(for language: AppLanguage) -> Set<String> {
        switch language {
        case .enGB:
            return Set(enGB.keys)
        case .th:
            return Set(th.keys)
        }
    }

    private static let enGB: [String: String] = [
        // Common / language
        "app.companion.title": "iNIX Companion",
        "app.probe.title": "iNIX Probe",
        "tab.dashboard": "Dashboard",
        "tab.settings": "Settings",
        "language.title": "Language",
        "language.picker.accessibility": "Select language",
        "common.save": "Save",
        "common.cancel": "Cancel",
        "common.apply": "Apply",
        "common.configured": "Configured",
        "common.missing": "Missing",
        "common.setup_required": "Setup required",

        // Dashboard
        "dashboard.section.slots": "Personal Team Slots",
        "dashboard.slots.active_apps": "Active apps",
        "dashboard.slots.app_ids": "App IDs (7-day window)",
        "dashboard.slots.live_container": "LiveContainer hosted",
        "dashboard.slots.pairing_file": "Pairing file",
        "dashboard.slots.renewal_threshold": "Renewal threshold",
        "dashboard.section.status": "Status",
        "dashboard.action.refresh_all": "Refresh All Apps",
        "dashboard.action.refreshing": "Refreshing…",
        "dashboard.section.installed_apps": "Installed Apps",
        "dashboard.empty_apps": "Import the encrypted USB setup in Settings to register the companion and probe.",
        "dashboard.action.add_app": "Add App",
        "dashboard.section.probe_report": "Last Probe Report",
        "dashboard.probe.bundle_id": "Bundle ID",
        "dashboard.probe.profile_uuid": "Profile UUID",
        "dashboard.probe.expires": "Expires",
        "dashboard.probe.provenance": "Provenance",
        "dashboard.probe.provenance_untrusted": "Untrusted external URL",
        "dashboard.probe.data_marker": "Data marker",

        // App Row
        "status.badge.valid": "Valid",
        "status.badge.due": "Due",
        "status.badge.expired": "Expired",
        "row.ttl_format": "TTL: %@",
        "row.mode.live_container": "LiveContainer export",
        "row.mode.native": "Native slot",
        "row.rollback.verified": "rolled back",
        "row.rollback.unverified": "failed (rollback unverified)",
        "row.last_error_format": "Last error (%@): %@",

        // TTL formatting
        "ttl.expired": "Expired",
        "ttl.dhm": "%dd %dh %dm",
        "ttl.hm": "%dh %dm",
        "ttl.m": "%dm",

        // Register sheet
        "register.title": "Register App",
        "register.section.identity": "App Identity",
        "register.field.bundle_id": "Bundle ID (e.g. dev.example.app)",
        "register.field.display_name": "Display name",
        "register.field.team_id": "Team identifier",
        "register.field.profile_uuid": "Profile UUID",
        "register.section.expiry_mode": "Expiry & Mode",
        "register.field.expires_at": "Expires at",
        "register.field.live_container": "Hosted in LiveContainer",

        // Settings
        "settings.title": "Settings",
        "settings.section.language": "Language",
        "settings.language.hint": "Changes apply immediately across iNIX Companion.",
        "settings.section.usb_setup": "USB Setup",
        "settings.usb.companion_probe": "Companion and probe",
        "settings.usb.passphrase": "Transfer passphrase",
        "settings.usb.import_button": "Import encrypted setup",
        "settings.usb.hint": "Enter the passphrase you chose on the computer, then select iNIX.inixsetup in Files.",
        "settings.section.tunnel": "Local tunnel",
        "settings.tunnel.ipv4": "Device IPv4 address",
        "settings.tunnel.hint": "Start the local VPN and enter the device address from its configuration. Keep it connected during refresh.",
        "settings.tunnel.replace_pairing": "Replace device pairing record",
        "settings.section.account": "Apple Account",
        "settings.account.sign_out": "Sign out",
        "settings.account.verification_code": "Verification code",
        "settings.account.email": "Apple Account",
        "settings.account.password": "Password",
        "settings.account.verify_code": "Verify code",
        "settings.account.sign_in": "Sign in",
        "settings.account.cancel_verification": "Cancel verification",
        "settings.account.hint": "Use the same account as the USB setup. The device Keychain stores the password for background renewal. Sign out to remove it.",
        "settings.section.anisette": "Anisette Server",
        "settings.anisette.placeholder": "https://anisette.example.com",
        "settings.anisette.valid": "Valid URL configured.",
        "settings.anisette.invalid_hint": "Enter an HTTPS URL (or HTTP localhost for testing). Placeholder .invalid hosts and embedded credentials are rejected.",
        "settings.anisette.invalid_error": "Invalid Anisette URL (%@). Use HTTPS without credentials or .invalid hosts.",
        "settings.section.refresh_policy": "Refresh Policy",
        "settings.policy.current_threshold": "Current threshold",
        "settings.policy.use_default": "Use Default (24h = 86400s)",
        "settings.policy.use_layer_a": "Use Layer A Test Override (6d 23h 55m = 604500s)",
        "settings.policy.custom_seconds": "Custom seconds",
        "settings.section.live_container": "Optional LiveContainer Mode",
        "settings.live_container.toggle": "Export LiveContainer-compatible .ipa",
        "settings.live_container.hint": "Hosts extra apps inside LiveContainer to stay under the Personal Team app ceiling.",

        // Status banners
        "banner.idle": "Idle",
        "banner.anisette_rejected": "Rejected Anisette URL (%@). Enter a valid HTTPS URL (no credentials or .invalid hosts).",
        "banner.anisette_saved": "Saved Anisette URL: %@",
        "banner.usb_imported": "USB setup imported. Sign in to enable refresh.",
        "banner.pairing_updated": "Device pairing record updated.",
        "banner.import_failed": "Could not import the selected file.",
        "banner.auth_code_prompt": "Enter the code from your trusted device.",
        "banner.auth_signed_in": "Signed in to your Personal Team.",
        "banner.auth_failed": "Could not authenticate with Apple.",
        "banner.sign_out_locked": "Unlock your device and try again.",
        "banner.signed_out": "Signed out.",
        "banner.profile_verify_failed": "Could not verify the installed companion profile.",
        "banner.invalid_bundle_id": "Invalid bundle identifier: %@",
        "banner.invalid_bundle_id_short": "Invalid bundle identifier.",
        "banner.team_id_required": "Team identifier is required.",
        "banner.slot_limit": "Cannot register app: free Personal Team slot limit reached.",
        "banner.save_app_failed": "Cannot save the managed app.",
        "banner.registered_app": "Registered %@ (%@).",
        "banner.removed_app": "Removed %@.",
        "banner.remove_app_failed": "Cannot remove the managed app.",
        "banner.probe_recorded": "External (untrusted) probe report recorded for %@",
        "banner.invalid_link": "Invalid link: %@",
        "banner.refresh_in_progress": "Refresh already in progress.",
        "banner.configure_anisette": "Configure a valid HTTPS Anisette URL in Settings (current: %@).",
        "banner.import_usb_first": "Import your encrypted USB setup in Settings.",
        "banner.no_managed_apps": "No managed apps registered.",
        "banner.unknown_bundle_id": "Unknown bundle identifier: %@",
        "banner.refresh_failed": "Refresh failed for %@: %@",
        "banner.unknown_error": "unknown error",
        "banner.all_apps_valid": "All apps are valid outside the renewal window.",
        "banner.refreshed_count": "Refreshed %d app(s) over loopback.",
        "banner.bundle_valid": "%@ is valid outside the renewal window.",
        "banner.refreshed_bundle": "Refreshed %@ over loopback.",
        "banner.status_summary": "Active %d/%d, App IDs %d/%d, Threshold %ds",
        "banner.threshold_layer_a": "Layer A short-cycle threshold set (6d 23h 55m = 604500s).",
        "banner.threshold_default": "Default threshold set (24h = 86400s).",

        // Notifications & coordinator errors
        "notification.failure.title": "Refresh failed for %@",
        "notification.failure.body": "%@ could not renew (%@). Remaining validity: %@.",
        "notification.expiry_warning.title": "App expiry warning: %@",
        "notification.expiry_warning.body": "%@ failed to renew earlier (%@). Open iNIX Companion to retry.",
        "coordinator.error.invalid_anisette_url": "Invalid Anisette URL: %@",
        "coordinator.error.missing_pairing_file": "Stored device pairing file is missing",
        "coordinator.error.team_mismatch": "Team identifier mismatch (expected %@, got %@)",
        "coordinator.error.metadata_mismatch": "Signed artifact metadata mismatch: %@",
        "coordinator.error.non_monotonic_expiration": "Renewed profile expiration (%@) is not newer than %@",
        "coordinator.error.signature_verification_failed": "Signature verification failed: %@",
        "coordinator.error.refresh_in_progress": "Refresh already in progress for %@",
        "coordinator.error.cancelled": "Refresh cancelled before install",
        "coordinator.error.local_record_update_failed": "Installed the app but could not update its local record.",

        // App Intents
        "intent.refresh.title": "Refresh Installed Apps",
        "intent.refresh.description": "Refreshes all iNIX-managed Personal Team apps over the local loopback tunnel.",
        "intent.refresh.short_title": "Refresh Apps",

        // Probe app
        "probe.section.profile": "Embedded Provisioning Profile",
        "probe.field.bundle_id": "Bundle ID",
        "probe.field.profile_uuid": "Profile UUID",
        "probe.field.team_id": "Team ID",
        "probe.field.created": "Created",
        "probe.field.expires": "Expires",
        "probe.field.remaining_ttl": "Remaining TTL",
        "probe.field.data_marker": "Data marker",
        "probe.field.status": "Status",
        "probe.reading": "Reading embedded.mobileprovision…",
        "probe.section.verification": "Layer A Verification",
        "probe.json_path_hint": "Status JSON written to Documents/inix-refresh-probe-status.json",
        "probe.send_report": "Send Report to iNIX Companion",
        "probe.error.missing_profile": "embedded.mobileprovision not found in app bundle.",
        "probe.error.parse_failed": "Failed to parse profile: %@",
    ]

    private static let th: [String: String] = [
        // Common / language
        "app.companion.title": "iNIX Companion",
        "app.probe.title": "iNIX Probe",
        "tab.dashboard": "แดชบอร์ด",
        "tab.settings": "การตั้งค่า",
        "language.title": "ภาษา",
        "language.picker.accessibility": "เลือกภาษา",
        "common.save": "บันทึก",
        "common.cancel": "ยกเลิก",
        "common.apply": "ใช้งาน",
        "common.configured": "ตั้งค่าแล้ว",
        "common.missing": "ยังไม่มี",
        "common.setup_required": "ต้องตั้งค่าก่อน",

        // Dashboard
        "dashboard.section.slots": "โควต้า Personal Team",
        "dashboard.slots.active_apps": "แอปที่ใช้งานอยู่",
        "dashboard.slots.app_ids": "App IDs (รอบ 7 วัน)",
        "dashboard.slots.live_container": "โฮสต์ใน LiveContainer",
        "dashboard.slots.pairing_file": "ไฟล์จับคู่เครื่อง",
        "dashboard.slots.renewal_threshold": "เกณฑ์ต่ออายุ",
        "dashboard.section.status": "สถานะ",
        "dashboard.action.refresh_all": "ต่ออายุทุกแอป",
        "dashboard.action.refreshing": "กำลังต่ออายุ…",
        "dashboard.section.installed_apps": "แอปที่ติดตั้ง",
        "dashboard.empty_apps": "นำเข้าไฟล์ตั้งค่า USB ที่เข้ารหัสในเมนูการตั้งค่า เพื่อลงทะเบียนแอป Companion และ Probe",
        "dashboard.action.add_app": "เพิ่มแอป",
        "dashboard.section.probe_report": "รายงาน Probe ล่าสุด",
        "dashboard.probe.bundle_id": "Bundle ID",
        "dashboard.probe.profile_uuid": "Profile UUID",
        "dashboard.probe.expires": "หมดอายุ",
        "dashboard.probe.provenance": "แหล่งที่มา",
        "dashboard.probe.provenance_untrusted": "URL ภายนอกที่ยังไม่ยืนยัน",
        "dashboard.probe.data_marker": "ตัวระบุข้อมูล",

        // App Row
        "status.badge.valid": "ใช้งานได้",
        "status.badge.due": "ถึงกำหนดต่ออายุ",
        "status.badge.expired": "หมดอายุแล้ว",
        "row.ttl_format": "เวลาคงเหลือ: %@",
        "row.mode.live_container": "ส่งออก LiveContainer",
        "row.mode.native": "สล็อตเนทีฟ",
        "row.rollback.verified": "ย้อนกลับแล้ว",
        "row.rollback.unverified": "ล้มเหลว (ยังไม่ได้ยืนยันการย้อนกลับ)",
        "row.last_error_format": "ข้อผิดพลาดล่าสุด (%@): %@",

        // TTL formatting
        "ttl.expired": "หมดอายุแล้ว",
        "ttl.dhm": "%d วัน %d ชม. %d นาที",
        "ttl.hm": "%d ชม. %d นาที",
        "ttl.m": "%d นาที",

        // Register sheet
        "register.title": "ลงทะเบียนแอป",
        "register.section.identity": "ข้อมูลระบุตัวตนแอป",
        "register.field.bundle_id": "Bundle ID (เช่น dev.example.app)",
        "register.field.display_name": "ชื่อที่แสดง",
        "register.field.team_id": "Team identifier",
        "register.field.profile_uuid": "Profile UUID",
        "register.section.expiry_mode": "วันหมดอายุและโหมด",
        "register.field.expires_at": "หมดอายุเมื่อ",
        "register.field.live_container": "โฮสต์ใน LiveContainer",

        // Settings
        "settings.title": "การตั้งค่า",
        "settings.section.language": "ภาษา",
        "settings.language.hint": "การเปลี่ยนภาษามีผลทันทีทั้งแอป iNIX Companion",
        "settings.section.usb_setup": "การตั้งค่า USB",
        "settings.usb.companion_probe": "Companion และ Probe",
        "settings.usb.passphrase": "รหัสผ่านสำหรับถ่ายโอน",
        "settings.usb.import_button": "นำเข้าไฟล์ตั้งค่าที่เข้ารหัส",
        "settings.usb.hint": "กรอกรหัสผ่านที่ตั้งไว้บนคอมพิวเตอร์ แล้วเลือกไฟล์ iNIX.inixsetup ในแอป Files",
        "settings.section.tunnel": "อุโมงค์เครือข่ายภายใน",
        "settings.tunnel.ipv4": "ที่อยู่ IPv4 ของเครื่อง",
        "settings.tunnel.hint": "เปิด VPN ภายในเครื่องแล้วกรอกที่อยู่ IP ของเครื่องตามการตั้งค่า และคงการเชื่อมต่อไว้ระหว่างต่ออายุ",
        "settings.tunnel.replace_pairing": "เปลี่ยนไฟล์จับคู่เครื่อง",
        "settings.section.account": "บัญชี Apple",
        "settings.account.sign_out": "ออกจากระบบ",
        "settings.account.verification_code": "รหัสยืนยันตัวตน",
        "settings.account.email": "บัญชี Apple",
        "settings.account.password": "รหัสผ่าน",
        "settings.account.verify_code": "ยืนยันรหัส",
        "settings.account.sign_in": "เข้าสู่ระบบ",
        "settings.account.cancel_verification": "ยกเลิกการยืนยัน",
        "settings.account.hint": "ใช้บัญชีเดียวกับการตั้งค่า USB ระบบจะเก็บรหัสผ่านไว้ใน Keychain ของเครื่องเพื่อต่ออายุเบื้องหลัง กดออกจากระบบเพื่อลบออก",
        "settings.section.anisette": "เซิร์ฟเวอร์ Anisette",
        "settings.anisette.placeholder": "https://anisette.example.com",
        "settings.anisette.valid": "ตั้งค่า URL ที่ถูกต้องแล้ว",
        "settings.anisette.invalid_hint": "กรอก URL แบบ HTTPS (หรือ HTTP localhost สำหรับทดสอบ) ระบบจะปฏิเสธโดเมน .invalid และ URL ที่มีรหัสผ่านฝังอยู่",
        "settings.anisette.invalid_error": "URL ของ Anisette ไม่ถูกต้อง (%@) กรุณาใช้ HTTPS โดยไม่มีรหัสผ่านหรือโดเมน .invalid",
        "settings.section.refresh_policy": "นโยบายการต่ออายุ",
        "settings.policy.current_threshold": "เกณฑ์ปัจจุบัน",
        "settings.policy.use_default": "ใช้ค่าเริ่มต้น (24 ชม. = 86400s)",
        "settings.policy.use_layer_a": "ใช้โหมดทดสอบ Layer A (6 วัน 23 ชม. 55 นาที = 604500s)",
        "settings.policy.custom_seconds": "กำหนดเอง (วินาที)",
        "settings.section.live_container": "โหมด LiveContainer (ทางเลือก)",
        "settings.live_container.toggle": "ส่งออกไฟล์ .ipa ที่รองรับ LiveContainer",
        "settings.live_container.hint": "รันแอปเพิ่มเติมภายใน LiveContainer เพื่อไม่ให้เกินข้อจำกัดจำนวนแอปของ Personal Team",

        // Status banners
        "banner.idle": "พร้อมทำงาน",
        "banner.anisette_rejected": "ปฏิเสธ URL ของ Anisette (%@) กรุณากรอก HTTPS URL ที่ถูกต้อง (ไม่มีรหัสผ่านหรือโดเมน .invalid)",
        "banner.anisette_saved": "บันทึก URL ของ Anisette แล้ว: %@",
        "banner.usb_imported": "นำเข้าการตั้งค่า USB แล้ว กรุณาเข้าสู่ระบบเพื่อเปิดใช้งานการต่ออายุ",
        "banner.pairing_updated": "อัปเดตไฟล์จับคู่เครื่องแล้ว",
        "banner.import_failed": "ไม่สามารถนำเข้าไฟล์ที่เลือกได้",
        "banner.auth_code_prompt": "กรอกรหัสยืนยันจากอุปกรณ์ที่เชื่อถือของคุณ",
        "banner.auth_signed_in": "เข้าสู่ระบบ Personal Team แล้ว",
        "banner.auth_failed": "ไม่สามารถยืนยันตัวตนกับ Apple ได้",
        "banner.sign_out_locked": "ปลดล็อกเครื่องแล้วลองใหม่อีกครั้ง",
        "banner.signed_out": "ออกจากระบบแล้ว",
        "banner.profile_verify_failed": "ไม่สามารถตรวจสอบโปรไฟล์ Companion ที่ติดตั้งได้",
        "banner.invalid_bundle_id": "Bundle identifier ไม่ถูกต้อง: %@",
        "banner.invalid_bundle_id_short": "Bundle identifier ไม่ถูกต้อง",
        "banner.team_id_required": "ต้องระบุ Team identifier",
        "banner.slot_limit": "ไม่สามารถลงทะเบียนแอปได้: ใช้โควต้า Personal Team ฟรีครบแล้ว",
        "banner.save_app_failed": "ไม่สามารถบันทึกแอปที่จัดการได้",
        "banner.registered_app": "ลงทะเบียน %@ (%@) แล้ว",
        "banner.removed_app": "ลบ %@ แล้ว",
        "banner.remove_app_failed": "ไม่สามารถลบแอปที่จัดการได้",
        "banner.probe_recorded": "บันทึกรายงาน Probe ภายนอก (ยังไม่ยืนยัน) สำหรับ %@ แล้ว",
        "banner.invalid_link": "ลิงก์ไม่ถูกต้อง: %@",
        "banner.refresh_in_progress": "กำลังต่ออายุอยู่แล้ว",
        "banner.configure_anisette": "กรุณาตั้งค่า HTTPS Anisette URL ที่ถูกต้องในเมนูการตั้งค่า (ค่าปัจจุบัน: %@)",
        "banner.import_usb_first": "กรุณานำเข้าการตั้งค่า USB ที่เข้ารหัสในเมนูการตั้งค่า",
        "banner.no_managed_apps": "ยังไม่มีแอปที่ลงทะเบียน",
        "banner.unknown_bundle_id": "ไม่พบ bundle identifier: %@",
        "banner.refresh_failed": "ต่ออายุ %@ ไม่สำเร็จ: %@",
        "banner.unknown_error": "ข้อผิดพลาดที่ไม่ทราบสาเหตุ",
        "banner.all_apps_valid": "ทุกแอปยังใช้งานได้และยังไม่ถึงกำหนดต่ออายุ",
        "banner.refreshed_count": "ต่ออายุ %d แอปผ่าน loopback เรียบร้อยแล้ว",
        "banner.bundle_valid": "%@ ยังใช้งานได้และยังไม่ถึงกำหนดต่ออายุ",
        "banner.refreshed_bundle": "ต่ออายุ %@ ผ่าน loopback เรียบร้อยแล้ว",
        "banner.status_summary": "ใช้งานอยู่ %d/%d, App IDs %d/%d, เกณฑ์ %ds",
        "banner.threshold_layer_a": "ตั้งค่าเกณฑ์ทดสอบรอบสั้น Layer A แล้ว (6 วัน 23 ชม. 55 นาที = 604500s)",
        "banner.threshold_default": "ตั้งค่าเกณฑ์เริ่มต้นแล้ว (24 ชม. = 86400s)",

        // Notifications & coordinator errors
        "notification.failure.title": "ต่ออายุ %@ ไม่สำเร็จ",
        "notification.failure.body": "ไม่สามารถต่ออายุ %@ ได้ (%@) เวลาคงเหลือ: %@",
        "notification.expiry_warning.title": "แจ้งเตือนวันหมดอายุแอป: %@",
        "notification.expiry_warning.body": "ต่ออายุ %@ ก่อนหน้านี้ไม่สำเร็จ (%@) เปิด iNIX Companion เพื่อลองใหม่",
        "coordinator.error.invalid_anisette_url": "URL ของ Anisette ไม่ถูกต้อง: %@",
        "coordinator.error.missing_pairing_file": "ไม่พบไฟล์จับคู่เครื่องที่บันทึกไว้",
        "coordinator.error.team_mismatch": "Team identifier ไม่ตรงกัน (คาดหวัง %@, ได้รับ %@)",
        "coordinator.error.metadata_mismatch": "ข้อมูลไฟล์แอปที่ลงนามไม่ตรงกัน: %@",
        "coordinator.error.non_monotonic_expiration": "วันหมดอายุของโปรไฟล์ใหม่ (%@) ไม่ใหม่กว่า %@",
        "coordinator.error.signature_verification_failed": "ตรวจสอบลายเซ็นไม่ผ่าน: %@",
        "coordinator.error.refresh_in_progress": "กำลังต่ออายุ %@ อยู่แล้ว",
        "coordinator.error.cancelled": "ยกเลิกการต่ออายุก่อนการติดตั้ง",
        "coordinator.error.local_record_update_failed": "ติดตั้งแอปแล้ว แต่ไม่สามารถอัปเดตข้อมูลในเครื่องได้",

        // App Intents
        "intent.refresh.title": "ต่ออายุแอปที่ติดตั้ง",
        "intent.refresh.description": "ต่ออายุแอป Personal Team ทั้งหมดที่ iNIX จัดการผ่านอุโมงค์ loopback ภายในเครื่อง",
        "intent.refresh.short_title": "ต่ออายุแอป",

        // Probe app
        "probe.section.profile": "โปรไฟล์การติดตั้งที่ฝังอยู่",
        "probe.field.bundle_id": "Bundle ID",
        "probe.field.profile_uuid": "Profile UUID",
        "probe.field.team_id": "Team ID",
        "probe.field.created": "สร้างเมื่อ",
        "probe.field.expires": "หมดอายุ",
        "probe.field.remaining_ttl": "เวลาคงเหลือ",
        "probe.field.data_marker": "ตัวระบุข้อมูล",
        "probe.field.status": "สถานะ",
        "probe.reading": "กำลังอ่าน embedded.mobileprovision…",
        "probe.section.verification": "การตรวจสอบ Layer A",
        "probe.json_path_hint": "บันทึกไฟล์สถานะ JSON ที่ Documents/inix-refresh-probe-status.json",
        "probe.send_report": "ส่งรายงานไปยัง iNIX Companion",
        "probe.error.missing_profile": "ไม่พบ embedded.mobileprovision ในชุดไฟล์แอป",
        "probe.error.parse_failed": "ไม่สามารถอ่านโปรไฟล์ได้: %@",
    ]
}
