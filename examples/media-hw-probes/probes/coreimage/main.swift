import CoreImage

@main struct Probe {
    static func main() {
        let f = CIFilter(name: "CIGaussianBlur")
        f?.setValue(CIImage(color: .red).cropped(to: CGRect(x: 0, y: 0, width: 8, height: 8)), forKey: kCIInputImageKey)
        _ = CIContext().createCGImage(f?.outputImage ?? CIImage.empty(), from: CGRect(x: 0, y: 0, width: 8, height: 8))
    }
}
