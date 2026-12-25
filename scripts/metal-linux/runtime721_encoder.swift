import Metal

guard let device = MTLCreateSystemDefaultDevice() else {
    fatalError("Cannot create the Metal device")
}
let library = try device.makeLibrary(filepath: CommandLine.arguments[1])
guard let function = library.makeFunction(name: "srgb") else {
    fatalError("Missing the srgb test kernel")
}
let encoder = function.makeArgumentEncoder(bufferIndex: 1)
precondition(encoder.encodedLength == MemoryLayout<UInt64>.size)
let descriptor = MTLTextureDescriptor.texture2DDescriptor(
    pixelFormat: .rgba8Unorm_srgb, width: 8, height: 8, mipmapped: false)
descriptor.usage = [.shaderRead, .shaderWrite]
guard let texture = device.makeTexture(descriptor: descriptor),
      let buffer = device.makeBuffer(length: encoder.encodedLength) else {
    fatalError("Cannot allocate the sRGB texture or argument buffer")
}
encoder.setArgumentBuffer(buffer, offset: 0)
encoder.setTexture(texture, index: 0)

// Slot 0 is reserved for null. The first texture uses slot 1, with bit 33 set for sRGB storage.
let expectedHandle = (UInt64(1) << 33) | 1
let handle = buffer.contents().load(as: UInt64.self)
precondition(handle == expectedHandle, "Expected sRGB handle \(expectedHandle), got \(handle)")
print("runtime721_encoder: PASS")
