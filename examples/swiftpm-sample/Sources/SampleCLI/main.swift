import ArgumentParser
import SampleCore

struct Sample: ParsableCommand {
    func run() throws { print(SampleCore.summary()) }
}
Sample.main()
