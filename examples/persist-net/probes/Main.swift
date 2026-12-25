// Entry point shared by every probe build. The probe files each define `runProbe()`; the build links exactly one of them.
@main
struct ProbeMain {
    static func main() async { await runProbe() }
}
