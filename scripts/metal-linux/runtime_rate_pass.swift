import Metal

let device = MTLCreateSystemDefaultDevice()!
let library = try device.makeLibrary(filepath: CommandLine.arguments[1])
let pipelineDescriptor = MTLRenderPipelineDescriptor()
pipelineDescriptor.vertexFunction = library.makeFunction(name: "rate_vertex")
pipelineDescriptor.fragmentFunction = library.makeFunction(name: "rate_fragment")
pipelineDescriptor.colorAttachments[0].pixelFormat = .rgba32Float
let pipeline = try device.makeRenderPipelineState(descriptor: pipelineDescriptor)

let layer = MTLRasterizationRateLayerDescriptor(
    horizontal: [0.5, 0.5, 0.5, 0.5, 0.5, 1, 1, 1, 1],
    vertical: [1, 1, 0.5, 0.5, 0.5])
let mapDescriptor = MTLRasterizationRateMapDescriptor(
    screenSize: MTLSizeMake(8, 4, 0), layers: [layer, layer])
let map = device.makeRasterizationRateMap(descriptor: mapDescriptor)!
let physical = map.physicalSize(layer: 0)
precondition(physical.width == 6 && physical.height == 3)
let parameters = device.makeBuffer(length: map.parameterBufferSizeAndAlign.size)!
map.copyParameterData(buffer: parameters, offset: 0)

let textureDescriptor = MTLTextureDescriptor.texture2DDescriptor(
    pixelFormat: .rgba32Float, width: physical.width, height: physical.height, mipmapped: false)
textureDescriptor.usage = .renderTarget
let texture = device.makeTexture(descriptor: textureDescriptor)!
let pass = MTLRenderPassDescriptor()
pass.rasterizationRateMap = map
pass.colorAttachments[0].texture = texture
pass.colorAttachments[0].loadAction = .clear
pass.colorAttachments[0].clearColor = MTLClearColor(red: -1, green: -2, blue: -3, alpha: -4)
let command = device.makeCommandQueue()!.makeCommandBuffer()!
let encoder = command.makeRenderCommandEncoder(descriptor: pass)!
encoder.setRenderPipelineState(pipeline)
encoder.setFragmentBuffer(parameters, offset: 0, index: 0)
encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
encoder.endEncoding()
command.commit()
precondition(command.status == .completed, "Rate-map render failed: \(String(describing: command.error))")

var actual = [Float](repeating: 0, count: physical.width * physical.height * 4)
actual.withUnsafeMutableBytes {
    texture.getBytes($0.baseAddress!, bytesPerRow: physical.width * 16,
                     from: MTLRegionMake2D(0, 0, physical.width, physical.height), mipmapLevel: 0)
}
var expected: [Float] = []
for y in 0..<physical.height {
    for x in 0..<physical.width {
        let px = Float(x) + 0.5
        let py = Float(y) + 0.5
        let sx = px < 2 ? px * 2 : px + 2
        let sy = py < 2 ? py : py * 2 - 2
        expected += 7 * sy > 4 * sx ? [px, py, sx, sy] : [-1, -2, -3, -4]
    }
}
precondition(actual == expected, "Rate-map render produced unexpected pixels")
print("Swift rate-map render pass matches all physical pixels and screen coordinates.")

func makeTexture(_ format: MTLPixelFormat, _ type: MTLTextureType, samples: Int = 1, layers: Int = 1) -> MTLTexture {
    let descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: format, width: 8, height: 5, mipmapped: false)
    descriptor.textureType = type
    descriptor.arrayLength = layers
    descriptor.sampleCount = samples
    descriptor.usage = .renderTarget
    return device.makeTexture(descriptor: descriptor)!
}

func pixels<T>(_ texture: MTLTexture, _ slice: Int, _ initial: T, write: Bool = false) -> [T] {
    var data = [T](repeating: initial, count: 8 * 5 * 4)
    data.withUnsafeMutableBytes {
        let row = 8 * 4 * MemoryLayout<T>.stride
        let area = MTLRegionMake2D(0, 0, 8, 5)
        if write {
            texture.replace(region: area, mipmapLevel: 0, slice: slice, withBytes: $0.baseAddress!,
                            bytesPerRow: row, bytesPerImage: 5 * row)
        } else {
            texture.getBytes($0.baseAddress!, bytesPerRow: row, bytesPerImage: 5 * row,
                             from: area, mipmapLevel: 0, slice: slice)
        }
    }
    return data
}

let queue = device.makeCommandQueue()!
let identity = MTLRasterizationRateLayerDescriptor(horizontal: [1], vertical: [1])
let layeredMap = device.makeRasterizationRateMap(descriptor: MTLRasterizationRateMapDescriptor(
    screenSize: MTLSizeMake(8, 4, 0), layers: [identity, layer]))!
let layeredParameters = device.makeBuffer(length: layeredMap.parameterBufferSizeAndAlign.size)!
layeredMap.copyParameterData(buffer: layeredParameters, offset: 0)

func render(_ pass: MTLRenderPassDescriptor, _ encode: (MTLRenderCommandEncoder) -> Void) {
    let commands = queue.makeCommandBuffer()!
    let encoder = commands.makeRenderCommandEncoder(descriptor: pass)!
    encode(encoder)
    encoder.endEncoding()
    commands.commit()
    precondition(commands.status == .completed && commands.error == nil, "\(String(describing: commands.error))")
}

func reject(_ pass: MTLRenderPassDescriptor) {
    let commands = queue.makeCommandBuffer()!
    precondition(commands.makeRenderCommandEncoder(descriptor: pass) == nil)
    commands.commit()
    precondition(commands.status == .error && commands.error != nil)
}

let array = makeTexture(.rgba32Float, .type2DArray, layers: 2)
let layered = MTLRenderPassDescriptor()
layered.rasterizationRateMap = layeredMap
layered.renderTargetArrayLength = 2
layered.colorAttachments[0].texture = array
layered.colorAttachments[0].loadAction = .clear
layered.colorAttachments[0].clearColor = pass.colorAttachments[0].clearColor
pipelineDescriptor.vertexFunction = library.makeFunction(name: "rate_layer_vertex")
pipelineDescriptor.fragmentFunction = library.makeFunction(name: "rate_layer_fragment")
let layeredPipeline = try device.makeRenderPipelineState(descriptor: pipelineDescriptor)
for slice in 0..<2 { _ = pixels(array, slice, Float(20), write: true) }
render(layered) { encoder in
    encoder.setRenderPipelineState(layeredPipeline)
    encoder.setFragmentBuffer(layeredParameters, offset: 0, index: 0)
    encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3, instanceCount: 2)
}
for slice in 0..<2 {
    let size = layeredMap.physicalSize(layer: slice)
    let actual = pixels(array, slice, Float(0))
    for y in 0..<5 {
        for x in 0..<8 {
            let start = (y * 8 + x) * 4
            let expectedPixel: [Float]
            if x >= size.width || y >= size.height {
                expectedPixel = [20, 20, 20, 20]
            } else if slice == 1 {
                expectedPixel = Array(expected[(y * size.width + x) * 4 ..< (y * size.width + x + 1) * 4])
            } else {
                let px = Float(x) + 0.5, py = Float(y) + 0.5
                expectedPixel = 7 * py > 4 * px ? [px, py, px, py] : [-1, -2, -3, -4]
            }
            precondition(Array(actual[start ..< start + 4]) == expectedPixel, "Layer \(slice) pixel \(x),\(y)")
        }
    }
}
layered.renderTargetArrayLength = 3
reject(layered)
layered.renderTargetArrayLength = 2
layered.colorAttachments[0].texture = texture
reject(layered)

let msaa = MTLRenderPassDescriptor()
msaa.rasterizationRateMap = layeredMap
msaa.renderTargetArrayLength = 2
msaa.colorAttachments[0].loadAction = .clear
msaa.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
msaa.colorAttachments[0].storeAction = .storeAndMultisampleResolve
msaa.colorAttachments[0].texture = makeTexture(.rgba8Unorm, .type2DMultisampleArray, samples: 4, layers: 2)
reject(msaa)
let resolved = makeTexture(.rgba8Unorm, .type2DArray, layers: 2)
msaa.colorAttachments[0].resolveTexture = resolved
for slice in 0..<2 { _ = pixels(resolved, slice, UInt8(20), write: true) }
pipelineDescriptor.vertexFunction = library.makeFunction(name: "rate_full_vertex")
pipelineDescriptor.fragmentFunction = library.makeFunction(name: "rate_msaa_fragment")
pipelineDescriptor.colorAttachments[0].pixelFormat = .rgba8Unorm
pipelineDescriptor.rasterSampleCount = 4
let msaaPipeline = try device.makeRenderPipelineState(descriptor: pipelineDescriptor)
render(msaa) {
    $0.setRenderPipelineState(msaaPipeline)
    $0.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3, instanceCount: 2)
}
for slice in 0..<2 {
    let size = layeredMap.physicalSize(layer: slice)
    let actual = pixels(resolved, slice, UInt8(0))
    let expected = (0..<40).flatMap { index -> [UInt8] in
        index % 8 < size.width && index / 8 < size.height ? [128, 0, 128, 128] : [20, 20, 20, 20]
    }
    precondition(actual == expected, "MSAA resolve layer \(slice)")
}

let tilePass = MTLRenderPassDescriptor()
tilePass.rasterizationRateMap = map
tilePass.tileWidth = 4
tilePass.tileHeight = 4
tilePass.renderTargetWidth = 6
tilePass.renderTargetHeight = 3
let tileTarget = makeTexture(.rgba16Float, .type2D)
tilePass.colorAttachments[0].texture = tileTarget
tilePass.colorAttachments[0].loadAction = .clear
tilePass.colorAttachments[0].clearColor = MTLClearColor(red: 0.5, green: 0, blue: 0, alpha: 1)
_ = pixels(tileTarget, 0, Float16(20), write: true)
let tileDescriptor = MTLTileRenderPipelineDescriptor()
tileDescriptor.tileFunction = library.makeFunction(name: "tile_store")
tileDescriptor.colorAttachments[0].pixelFormat = .rgba16Float
tileDescriptor.threadgroupSizeMatchesTileSize = true
let (tilePipeline, _) = try device.makeRenderPipelineState(tileDescriptor: tileDescriptor)
render(tilePass) {
    $0.setRenderPipelineState(tilePipeline)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
}
let tilePixels = pixels(tileTarget, 0, Float16(0))
for y in 0..<5 {
    for x in 0..<8 {
        let start = (y * 8 + x) * 4
        let expected: [Float16]
        if x >= 6 || y >= 3 { expected = [20, 20, 20, 20] }
        else if x % 4 == 0 { expected = [0.5, 0, 0, 1] }
        else { expected = [Float16(x % 4), Float16(y), 0.25, 1] }
        precondition(Array(tilePixels[start ..< start + 4]) == expected, "Tile pixel \(x),\(y)")
    }
}
tilePass.renderTargetArrayLength = 2
reject(tilePass)

// Layered tile dispatch with a 2-layer rate map (different physical sizes: 8x4 and 6x3).
let layeredTileDescriptor = MTLTileRenderPipelineDescriptor()
layeredTileDescriptor.tileFunction = library.makeFunction(name: "tile_layer_store")
layeredTileDescriptor.colorAttachments[0].pixelFormat = .rgba16Float
layeredTileDescriptor.threadgroupSizeMatchesTileSize = true
let (layeredTilePipeline, _) = try device.makeRenderPipelineState(tileDescriptor: layeredTileDescriptor)

let layeredTileTarget = makeTexture(.rgba16Float, .type2DArray, layers: 2)
let layeredTilePass = MTLRenderPassDescriptor()
layeredTilePass.rasterizationRateMap = layeredMap
layeredTilePass.renderTargetArrayLength = 2
layeredTilePass.tileWidth = 4
layeredTilePass.tileHeight = 4
layeredTilePass.renderTargetWidth = 8
layeredTilePass.renderTargetHeight = 4
layeredTilePass.colorAttachments[0].texture = layeredTileTarget
layeredTilePass.colorAttachments[0].loadAction = .clear
layeredTilePass.colorAttachments[0].clearColor = MTLClearColor(red: 0.5, green: 0, blue: 0, alpha: 1)
for slice in 0..<2 { _ = pixels(layeredTileTarget, slice, Float16(20), write: true) }
render(layeredTilePass) {
    $0.setRenderPipelineState(layeredTilePipeline)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
}
for slice in 0..<2 {
    let size = layeredMap.physicalSize(layer: slice)
    let actual = pixels(layeredTileTarget, slice, Float16(0))
    for y in 0..<5 {
        for x in 0..<8 {
            let start = (y * 8 + x) * 4
            let expected: [Float16]
            if x >= size.width || y >= size.height { expected = [20, 20, 20, 20] }
            else if x % 4 == 0 { expected = [0.5, 0, 0, 1] }
            else { expected = [Float16(x % 4), Float16(y), Float16(0.25 + 0.5 * Float(slice)), 1] }
            precondition(Array(actual[start ..< start + 4]) == expected, "Layered rate-map tile pixel \(slice):\(x),\(y)")
        }
    }
}

// Layered tile dispatch without a rate map (2-layer 2DArray RGBA16Float).
let plainLayeredTilePass = MTLRenderPassDescriptor()
plainLayeredTilePass.renderTargetArrayLength = 2
plainLayeredTilePass.tileWidth = 4
plainLayeredTilePass.tileHeight = 4
plainLayeredTilePass.colorAttachments[0].texture = layeredTileTarget
plainLayeredTilePass.colorAttachments[0].loadAction = .clear
plainLayeredTilePass.colorAttachments[0].clearColor = MTLClearColor(red: 0.5, green: 0, blue: 0, alpha: 1)
for slice in 0..<2 { _ = pixels(layeredTileTarget, slice, Float16(20), write: true) }
render(plainLayeredTilePass) {
    $0.setRenderPipelineState(layeredTilePipeline)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
}
for slice in 0..<2 {
    let actual = pixels(layeredTileTarget, slice, Float16(0))
    for y in 0..<5 {
        for x in 0..<8 {
            let start = (y * 8 + x) * 4
            let expected: [Float16]
            if x % 4 == 0 { expected = [0.5, 0, 0, 1] }
            else { expected = [Float16(x % 4), Float16(y % 4), Float16(0.25 + 0.5 * Float(slice)), 1] }
            precondition(Array(actual[start ..< start + 4]) == expected, "Layered plain tile pixel \(slice):\(x),\(y)")
        }
    }
}

// 4x MSAA tile read/write (distinct per-sample values + MSAA resolve) without a rate map.
let msaaTileStoreDesc = MTLTileRenderPipelineDescriptor()
msaaTileStoreDesc.tileFunction = library.makeFunction(name: "tile_msaa_store")
msaaTileStoreDesc.colorAttachments[0].pixelFormat = .rgba16Float
msaaTileStoreDesc.rasterSampleCount = 4
msaaTileStoreDesc.threadgroupSizeMatchesTileSize = true
let (msaaTileStorePipeline, _) = try device.makeRenderPipelineState(tileDescriptor: msaaTileStoreDesc)

let msaaTileReadDesc = MTLTileRenderPipelineDescriptor()
msaaTileReadDesc.tileFunction = library.makeFunction(name: "tile_msaa_read")
msaaTileReadDesc.colorAttachments[0].pixelFormat = .rgba16Float
msaaTileReadDesc.rasterSampleCount = 4
msaaTileReadDesc.threadgroupSizeMatchesTileSize = true
let (msaaTileReadPipeline, _) = try device.makeRenderPipelineState(tileDescriptor: msaaTileReadDesc)

let msaaTileTarget = makeTexture(.rgba16Float, .type2DMultisample, samples: 4)
let msaaTileResolved = makeTexture(.rgba16Float, .type2D)
let msaaSampleBuffer = device.makeBuffer(length: 40, options: .storageModeShared)!
let singleMsaaTilePass = MTLRenderPassDescriptor()
singleMsaaTilePass.tileWidth = 4
singleMsaaTilePass.tileHeight = 4
singleMsaaTilePass.colorAttachments[0].texture = msaaTileTarget
singleMsaaTilePass.colorAttachments[0].resolveTexture = msaaTileResolved
singleMsaaTilePass.colorAttachments[0].loadAction = .clear
singleMsaaTilePass.colorAttachments[0].clearColor = MTLClearColor(red: 0.5, green: 0, blue: 0, alpha: 1)
singleMsaaTilePass.colorAttachments[0].storeAction = .storeAndMultisampleResolve
_ = pixels(msaaTileResolved, 0, Float16(20), write: true)
render(singleMsaaTilePass) {
    $0.setRenderPipelineState(msaaTileStorePipeline)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
    $0.setRenderPipelineState(msaaTileReadPipeline)
    $0.setTileBuffer(msaaSampleBuffer, offset: 0, index: 0)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
}
let sampleReadback = Array(UnsafeBufferPointer(
    start: msaaSampleBuffer.contents().assumingMemoryBound(to: Float16.self), count: 20))
let expectedSampleReadback: [Float16] = [
    0.5, 0, 0, 1,
    0.25, 0, 0.25, 1,
    0.5, 0, 0.25, 1,
    0.75, 0, 0.25, 1,
    4, 0, 0, 0,
]
precondition(sampleReadback == expectedSampleReadback, "MSAA tile sample readback \(sampleReadback)")
let singleMsaaResolvedPixels = pixels(msaaTileResolved, 0, Float16(0))
for y in 0..<5 {
    for x in 0..<8 {
        let start = (y * 8 + x) * 4
        let expected: [Float16] = x % 4 == 0
            ? [0.5, Float16(0.1875 * Float(y % 4)), 0.1875, 1]
            : [0.375, Float16(0.25 * Float(y % 4)), 0.25, 1]
        precondition(Array(singleMsaaResolvedPixels[start ..< start + 4]) == expected, "MSAA tile resolve \(x),\(y)")
    }
}

// Layered 4x MSAA tile dispatch under a 2-layer rate map (physical extents 8x4 and 6x3).
let layeredMsaaTarget = makeTexture(.rgba16Float, .type2DMultisampleArray, samples: 4, layers: 2)
let layeredMsaaResolved = makeTexture(.rgba16Float, .type2DArray, layers: 2)
let msaaTilePass = MTLRenderPassDescriptor()
msaaTilePass.rasterizationRateMap = layeredMap
msaaTilePass.renderTargetArrayLength = 2
msaaTilePass.tileWidth = 4
msaaTilePass.tileHeight = 4
msaaTilePass.renderTargetWidth = 8
msaaTilePass.renderTargetHeight = 4
msaaTilePass.colorAttachments[0].texture = layeredMsaaTarget
msaaTilePass.colorAttachments[0].resolveTexture = layeredMsaaResolved
msaaTilePass.colorAttachments[0].loadAction = .clear
msaaTilePass.colorAttachments[0].clearColor = MTLClearColor(red: 0.5, green: 0, blue: 0, alpha: 1)
msaaTilePass.colorAttachments[0].storeAction = .storeAndMultisampleResolve
for slice in 0..<2 { _ = pixels(layeredMsaaResolved, slice, Float16(20), write: true) }
render(msaaTilePass) {
    $0.setRenderPipelineState(msaaTileStorePipeline)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
}
for slice in 0..<2 {
    let size = layeredMap.physicalSize(layer: slice)
    let actual = pixels(layeredMsaaResolved, slice, Float16(0))
    for y in 0..<5 {
        for x in 0..<8 {
            let start = (y * 8 + x) * 4
            let expected: [Float16]
            if x >= size.width || y >= size.height { expected = [20, 20, 20, 20] }
            else if x % 4 == 0 { expected = [0.5, Float16(0.1875 * Float(y % 4)), Float16(0.1875 + 0.375 * Float(slice)), 1] }
            else { expected = [0.375, Float16(0.25 * Float(y % 4)), Float16(0.25 + 0.5 * Float(slice)), 1] }
            precondition(Array(actual[start ..< start + 4]) == expected, "Layered MSAA tile resolve \(slice):\(x),\(y)")
        }
    }
}

// Persistent tile threadgroup memory across two tile dispatches and an intervening fragment draw.
let persistWriteDesc = MTLTileRenderPipelineDescriptor()
persistWriteDesc.tileFunction = library.makeFunction(name: "tile_persist_write")
persistWriteDesc.colorAttachments[0].pixelFormat = .rgba16Float
persistWriteDesc.threadgroupSizeMatchesTileSize = true
let (persistWritePipeline, _) = try device.makeRenderPipelineState(tileDescriptor: persistWriteDesc)

let persistReadDesc = MTLTileRenderPipelineDescriptor()
persistReadDesc.tileFunction = library.makeFunction(name: "tile_persist_read")
persistReadDesc.colorAttachments[0].pixelFormat = .rgba16Float
persistReadDesc.threadgroupSizeMatchesTileSize = true
let (persistReadPipeline, _) = try device.makeRenderPipelineState(tileDescriptor: persistReadDesc)

let solidDesc = MTLRenderPipelineDescriptor()
solidDesc.vertexFunction = library.makeFunction(name: "rate_full_vertex")
solidDesc.fragmentFunction = library.makeFunction(name: "rate_solid_fragment")
solidDesc.colorAttachments[0].pixelFormat = .rgba16Float
let solidPipeline = try device.makeRenderPipelineState(descriptor: solidDesc)

let persistTarget = makeTexture(.rgba16Float, .type2DArray, layers: 2)
let persistPass = MTLRenderPassDescriptor()
persistPass.renderTargetArrayLength = 2
persistPass.tileWidth = 4
persistPass.tileHeight = 4
persistPass.threadgroupMemoryLength = 256
persistPass.colorAttachments[0].texture = persistTarget
persistPass.colorAttachments[0].loadAction = .clear
persistPass.colorAttachments[0].clearColor = MTLClearColor(red: 0.5, green: 0, blue: 0, alpha: 1)
for slice in 0..<2 { _ = pixels(persistTarget, slice, Float16(20), write: true) }
render(persistPass) {
    $0.setRenderPipelineState(persistWritePipeline)
    $0.setThreadgroupMemoryLength(128, offset: 0, index: 0)
    $0.setThreadgroupMemoryLength(128, offset: 128, index: 1)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
    $0.setRenderPipelineState(solidPipeline)
    $0.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3, instanceCount: 2)
    $0.setRenderPipelineState(persistReadPipeline)
    $0.setThreadgroupMemoryLength(128, offset: 0, index: 0)
    $0.setThreadgroupMemoryLength(128, offset: 128, index: 1)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
}
for slice in 0..<2 {
    let actual = pixels(persistTarget, slice, Float16(0))
    for y in 0..<5 {
        for x in 0..<8 {
            let start = (y * 8 + x) * 4
            let expected: [Float16] = [
                Float16(1.0 + 2.0 * Float(x / 4)),
                Float16((y / 4) + (x % 4)),
                Float16(slice + (y % 4)),
                1,
            ]
            precondition(Array(actual[start ..< start + 4]) == expected, "Persistent tile pixel \(slice):\(x),\(y)")
        }
    }
}

// A new render pass starts with fresh zeroed tile memory.
render(persistPass) {
    $0.setRenderPipelineState(persistReadPipeline)
    $0.setThreadgroupMemoryLength(128, offset: 0, index: 0)
    $0.setThreadgroupMemoryLength(128, offset: 128, index: 1)
    $0.dispatchThreadsPerTile(MTLSizeMake(4, 4, 1))
}
for slice in 0..<2 {
    let actual = pixels(persistTarget, slice, Float16(0))
    for y in 0..<5 {
        for x in 0..<8 {
            let start = (y * 8 + x) * 4
            precondition(Array(actual[start ..< start + 4]) == [0, 0, 0, 1], "Fresh persistent tile pixel \(slice):\(x),\(y)")
        }
    }
}

// Invalid unaligned threadgroupMemoryLength is rejected.
let badTgmemPass = MTLRenderPassDescriptor()
badTgmemPass.tileWidth = 4
badTgmemPass.tileHeight = 4
badTgmemPass.threadgroupMemoryLength = 24
badTgmemPass.colorAttachments[0].texture = layeredTileTarget
let badTgmemCmd = queue.makeCommandBuffer()!
precondition(badTgmemCmd.makeRenderCommandEncoder(descriptor: badTgmemPass) == nil, "Unaligned threadgroupMemoryLength must fail")

let primDescriptor = MTLRenderPipelineDescriptor()
primDescriptor.vertexFunction = library.makeFunction(name: "rate_prim_vertex")
primDescriptor.fragmentFunction = library.makeFunction(name: "rate_fragment")
primDescriptor.colorAttachments[0].pixelFormat = .rgba32Float
let primPipeline = try device.makeRenderPipelineState(descriptor: primDescriptor)
let primCases: [(MTLPrimitiveType, Int, Int, Set<Int>)] = [
    (.point, 0, 4, [0 * 6 + 0, 1 * 6 + 3, 2 * 6 + 1, 2 * 6 + 5]),
    (.line, 4, 4, [2 * 6 + 0, 2 * 6 + 1, 2 * 6 + 2, 2 * 6 + 3, 2 * 6 + 4, 0 * 6 + 1, 1 * 6 + 1]),
    (.lineStrip, 8, 3, [0 * 6 + 0, 0 * 6 + 1, 0 * 6 + 2, 0 * 6 + 3, 0 * 6 + 4, 1 * 6 + 4, 2 * 6 + 4]),
]
for (primType, start, count, covered) in primCases {
    render(pass) { encoder in
        encoder.setRenderPipelineState(primPipeline)
        encoder.setFragmentBuffer(parameters, offset: 0, index: 0)
        encoder.drawPrimitives(type: primType, vertexStart: start, vertexCount: count)
    }
    var primActual = [Float](repeating: 0, count: physical.width * physical.height * 4)
    primActual.withUnsafeMutableBytes {
        texture.getBytes($0.baseAddress!, bytesPerRow: physical.width * 16,
                         from: MTLRegionMake2D(0, 0, physical.width, physical.height), mipmapLevel: 0)
    }
    var primExpected: [Float] = []
    for y in 0..<physical.height {
        for x in 0..<physical.width {
            let px = Float(x) + 0.5
            let py = Float(y) + 0.5
            let sx = px < 2 ? px * 2 : px + 2
            let sy = py < 2 ? py : py * 2 - 2
            primExpected += covered.contains(y * physical.width + x) ? [px, py, sx, sy] : [-1, -2, -3, -4]
        }
    }
    precondition(primActual == primExpected, "Rate-map \(primType) render produced unexpected pixels")
}
print("Swift layered rate maps, MSAA resolve, tile dispatch, point/line/line-strip draws and invalid pass checks passed.")
