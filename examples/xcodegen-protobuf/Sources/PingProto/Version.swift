public enum PingVersion {
    public static let major: UInt32 = 1
    public static let minor: UInt32 = 0

    public static func message(_ text: String) -> Ping_V1_Ping {
        var p = Ping_V1_Ping()
        p.major = major; p.minor = minor; p.text = text
        return p
    }
}
