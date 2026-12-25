// 4.INIX-598: the Swift module `Metal` on Linux: Metal's API names over the iNIX Vulkan runtime (inixmtl.c). It covers what the lab programs use
// (examples/vm-runtime-fixtures/src/metalrun.swift, metalload533.swift, metalrun598.swift): device, libraries, functions and constants, compute, render and mesh
// pipelines, buffers, 2D textures, samplers, argument encoders, command queues, buffers and encoders. Commands are recorded into a Vulkan command buffer and run at
// commit(); waitUntilCompleted() returns at once.
import Foundation
import Dispatch
import CInixMetal

public struct MTLSize { public var width, height, depth: Int; public init(width: Int, height: Int, depth: Int) { self.width = width; self.height = height; self.depth = depth } }
public struct MTLOrigin { public var x, y, z: Int; public init(x: Int, y: Int, z: Int) { self.x = x; self.y = y; self.z = z } }
public struct MTLRegion { public var origin: MTLOrigin; public var size: MTLSize; public init(origin: MTLOrigin, size: MTLSize) { self.origin = origin; self.size = size } }
public func MTLSizeMake(_ w: Int, _ h: Int, _ d: Int) -> MTLSize { MTLSize(width: w, height: h, depth: d) }
public func MTLOriginMake(_ x: Int, _ y: Int, _ z: Int) -> MTLOrigin { MTLOrigin(x: x, y: y, z: z) }
public func MTLRegionMake2D(_ x: Int, _ y: Int, _ w: Int, _ h: Int) -> MTLRegion { MTLRegion(origin: MTLOrigin(x: x, y: y, z: 0), size: MTLSize(width: w, height: h, depth: 1)) }
public func MTLRegionMake3D(_ x: Int, _ y: Int, _ z: Int, _ w: Int, _ h: Int, _ d: Int) -> MTLRegion { MTLRegion(origin: MTLOrigin(x: x, y: y, z: z), size: MTLSize(width: w, height: h, depth: d)) }
public struct MTLClearColor { public var red, green, blue, alpha: Double; public init(red: Double, green: Double, blue: Double, alpha: Double) { self.red = red; self.green = green; self.blue = blue; self.alpha = alpha } }

public enum MTLFunctionType: UInt { case vertex = 1, fragment = 2, kernel = 3, visible = 5, intersection = 6, mesh = 7, object = 8 }
public enum MTLArgumentBuffersTier: UInt { case tier1 = 0, tier2 = 1 }
public enum MTLGPUFamily: Int { case apple1 = 1001, apple2, apple3, apple4, apple5, apple6, apple7, apple8, apple9; case mac2 = 2002; case common1 = 3001, common2, common3; case metal3 = 5001 }
public enum MTLTextureType: UInt { case type1D = 0, type1DArray = 1, type2D = 2, type2DArray = 3, type2DMultisample = 4, typeCube = 5, typeCubeArray = 6, type3D = 7, type2DMultisampleArray = 8 }
public enum MTLPixelFormat: UInt { case invalid = 0, r8Unorm = 10, rg8Unorm = 30, r16Float = 25, r32Uint = 53, r32Sint = 54, r32Float = 55, rg16Float = 65, rgba8Unorm = 70, rgba8Unorm_srgb = 71, rgba8Uint = 73, rgba8Sint = 74,
                                   bgra8Unorm = 80, bgra8Unorm_srgb = 81, rg32Float = 105, rgba16Unorm = 110, rgba16Uint = 113, rgba16Sint = 114, rgba16Float = 115, rgba32Uint = 123, rgba32Sint = 124, rgba32Float = 125, depth32Float = 252 }
public enum MTLBlendFactor: UInt { case zero = 0, one, sourceColor, oneMinusSourceColor, sourceAlpha, oneMinusSourceAlpha, destinationColor, oneMinusDestinationColor, destinationAlpha, oneMinusDestinationAlpha,
                                        sourceAlphaSaturated, blendColor, oneMinusBlendColor, blendAlpha, oneMinusBlendAlpha }
public enum MTLBlendOperation: UInt { case add = 0, subtract, reverseSubtract, min, max }
public enum MTLCompareFunction: UInt { case never = 0, less, equal, lessEqual, greater, notEqual, greaterEqual, always }
public struct MTLColorWriteMask: OptionSet { public let rawValue: UInt; public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let alpha = MTLColorWriteMask(rawValue: 1); public static let blue = MTLColorWriteMask(rawValue: 2); public static let green = MTLColorWriteMask(rawValue: 4)
    public static let red = MTLColorWriteMask(rawValue: 8); public static let all = MTLColorWriteMask(rawValue: 15) }
public enum MTLDataType: UInt { case float = 3, int = 29, uint = 33, uint4 = 36, bool = 53, half = 16, short = 37, short2 = 38, ushort = 41, ushort2 = 42, char = 45, char4 = 48, uchar = 49, uchar2 = 50, uchar4 = 52 }
public enum MTLStorageMode: UInt { case shared = 0, managed = 1, `private` = 2, memoryless = 3 }
public enum MTLSamplerMinMagFilter: UInt { case nearest = 0, linear = 1 }
public enum MTLSamplerMipFilter: UInt { case notMipmapped = 0, nearest = 1, linear = 2 }
public enum MTLSamplerAddressMode: UInt { case clampToEdge = 0, mirrorClampToEdge = 1, `repeat` = 2, mirrorRepeat = 3, clampToZero = 4, clampToBorderColor = 5 }
public enum MTLLoadAction: UInt { case dontCare = 0, load = 1, clear = 2 }
public enum MTLStoreAction: UInt { case dontCare = 0, store = 1, multisampleResolve = 2, storeAndMultisampleResolve = 3 }   // 10.INIX-719: the resolves
public enum MTLMultisampleDepthResolveFilter: UInt { case sample0 = 0, min = 1, max = 2 }
public enum MTLPrimitiveType: UInt { case point = 0, line = 1, lineStrip = 2, triangle = 3, triangleStrip = 4 }
public enum MTLCommandBufferStatus: UInt { case notEnqueued = 0, enqueued, committed, scheduled, completed, error }
public struct MTLResourceOptions: OptionSet { public let rawValue: UInt; public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let storageModeShared = MTLResourceOptions([]); public static let storageModeManaged = MTLResourceOptions(rawValue: 16); public static let storageModePrivate = MTLResourceOptions(rawValue: 32)
    public static let cpuCacheModeWriteCombined = MTLResourceOptions(rawValue: 1) }
public struct MTLTextureUsage: OptionSet { public let rawValue: UInt; public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let unknown = MTLTextureUsage([]); public static let shaderRead = MTLTextureUsage(rawValue: 1); public static let shaderWrite = MTLTextureUsage(rawValue: 2)
    public static let renderTarget = MTLTextureUsage(rawValue: 4) }
public struct MTLResourceUsage: OptionSet { public let rawValue: UInt; public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let read = MTLResourceUsage(rawValue: 1); public static let write = MTLResourceUsage(rawValue: 2) }
public struct MTLPipelineOption: OptionSet { public let rawValue: UInt; public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let argumentInfo = MTLPipelineOption(rawValue: 1) }
public enum MTLArgumentType: UInt { case buffer = 0, threadgroupMemory = 1, texture = 2, sampler = 3 }
public enum MTLBindingAccess: UInt { case readOnly = 0, readWrite = 1, writeOnly = 2 }
/// One resource argument of a function, from the AIR metadata the translator reads.
public final class MTLArgument {
    public let name: String; public let type: MTLArgumentType; public let index: Int; public let bufferDataSize: Int; public let access: MTLBindingAccess; public let textureType: String
    init(name: String, type: MTLArgumentType, index: Int, bufferDataSize: Int, access: MTLBindingAccess, textureType: String) {
        self.name = name; self.type = type; self.index = index; self.bufferDataSize = bufferDataSize; self.access = access; self.textureType = textureType }
}
public final class MTLComputePipelineReflection { public let arguments: [MTLArgument]; init(_ a: [MTLArgument]) { arguments = a } }

public struct MTLLibraryError: Error, CustomStringConvertible { public let description: String }
public typealias MTLRenderPipelineReflection = AnyObject

private func cstr(_ f: (UnsafeMutablePointer<CChar>, Int) -> Bool) -> String? {
    var buf = [CChar](repeating: 0, count: 1024)
    let ok = buf.withUnsafeMutableBufferPointer { f($0.baseAddress!, $0.count) }
    return ok ? nil : String(cString: buf)
}

public func MTLCreateSystemDefaultDevice() -> MTLDevice? {
    var buf = [CChar](repeating: 0, count: 1024)
    guard let d = im_device_create(&buf, buf.count) else {
        if ProcessInfo.processInfo.environment["INIX_MTL_VERBOSE"] != nil { FileHandle.standardError.write(("MTLCreateSystemDefaultDevice: " + String(cString: buf) + "\n").data(using: .utf8)!) }
        return nil
    }
    return MTLDevice(d)
}

public final class MTLDevice {
    let h: OpaquePointer
    init(_ h: OpaquePointer) { self.h = h }
    public var name: String { String(cString: im_device_name(h)) }
    public var argumentBuffersSupport: MTLArgumentBuffersTier { .tier2 }
    public var maxThreadsPerThreadgroup: MTLSize { MTLSize(width: 1024, height: 1024, depth: 64) }
    public func supportsFamily(_ f: MTLGPUFamily) -> Bool { f == .metal3 || f == .common1 || f == .common2 || f == .common3 }
    public func makeCommandQueue() -> MTLCommandQueue? { MTLCommandQueue(self) }
    public func makeBuffer(length: Int, options: MTLResourceOptions = []) -> MTLBuffer? { im_buffer_create(h, length, nil).map { MTLBuffer($0, length, self, options) } }
    public func makeBuffer(bytes: UnsafeRawPointer, length: Int, options: MTLResourceOptions = []) -> MTLBuffer? { im_buffer_create(h, length, bytes).map { MTLBuffer($0, length, self, options) } }
    public func supportsRasterizationRateMap(layerCount: Int) -> Bool {
        (1...Int(IM_RATE_MAP_MAX_LAYERS)).contains(layerCount)
    }
    public func makeRasterizationRateMap(descriptor: MTLRasterizationRateMapDescriptor) -> MTLRasterizationRateMap? {
        let size = descriptor.screenSize
        guard let width = UInt32(exactly: size.width), let height = UInt32(exactly: size.height),
              supportsRasterizationRateMap(layerCount: descriptor.layerCount) else { return nil }
        var counts: [UInt32] = []
        var samples: [Float] = []
        for index in 0..<descriptor.layerCount {
            guard let layer = descriptor.layers[index] else { return nil }
            let n = layer.sampleCount
            counts.append(contentsOf: [UInt32(n.width), UInt32(n.height)])
            samples.append(contentsOf: UnsafeBufferPointer(start: layer.horizontalSampleStorage, count: n.width))
            samples.append(contentsOf: UnsafeBufferPointer(start: layer.verticalSampleStorage, count: n.height))
        }
        guard let map = im_rate_map_create(width, height, UInt32(descriptor.layerCount),
                                           counts, samples, samples.count) else { return nil }
        return MTLRasterizationRateMap(map, self, descriptor)
    }

    public func makeLibrary(data: DispatchData) throws -> MTLLibrary {
        let bytes = [UInt8](data)
        var err = [CChar](repeating: 0, count: 1024)
        guard let l = bytes.withUnsafeBytes({ im_library_create(h, $0.baseAddress, $0.count, &err, err.count) }) else { throw MTLLibraryError(description: String(cString: err)) }
        return MTLLibrary(self, l)
    }
    public func makeLibrary(URL url: URL) throws -> MTLLibrary {
        let d = try Data(contentsOf: url)
        return try d.withUnsafeBytes { try makeLibrary(data: DispatchData(bytes: $0)) }
    }
    public func makeLibrary(filepath: String) throws -> MTLLibrary { try makeLibrary(URL: URL(fileURLWithPath: filepath)) }
    public func makeComputePipelineState(function: MTLFunction) throws -> MTLComputePipelineState {
        var err = [CChar](repeating: 0, count: 1024)
        guard let c = im_compute_create(h, function.h, &err, err.count) else { throw MTLLibraryError(description: String(cString: err)) }
        return MTLComputePipelineState(c, self, function)
    }
    public func makeComputePipelineState(function: MTLFunction, options: MTLPipelineOption) throws -> (MTLComputePipelineState, MTLComputePipelineReflection?) {
        let state = try makeComputePipelineState(function: function)
        return (state, options.contains(.argumentInfo) ? MTLComputePipelineReflection(function.arguments) : nil)
    }
    public func makeRenderPipelineState(descriptor d: MTLRenderPipelineDescriptor) throws -> MTLRenderPipelineState {
        var err = [CChar](repeating: 0, count: 1024)
        let fmt = Int32(d.colorAttachments[0].pixelFormat.rawValue)
        guard let r = im_render_create(h, d.vertexFunction?.h, d.fragmentFunction?.h, nil, nil, fmt, d.isRasterizationEnabled ? 1 : 0, &err, err.count) else {
            throw MTLLibraryError(description: String(cString: err)) }
        for i in 0..<8 {
            let attachment = d.colorAttachments[i]!
            if i == 0 || attachment.pixelFormat != .invalid {
                var blend = attachment.state
                im_render_set_attachment_blend(r, Int32(i), &blend)
            }
        }
        if let vd = d.vertexDescriptor {
            for (loc, a) in vd.attributes.v where a.format != .invalid { im_render_set_vertex_attribute(r, UInt32(loc), a.format.vulkan, UInt32(a.offset), UInt32(a.bufferIndex)) }
            for (b, l) in vd.layouts.v where l.stride != 0 {
                if l.stepFunction == .perPatch { throw MTLLibraryError(description: "vertex buffer \(b) steps per patch; per-patch vertex attributes are not supported by this runtime yet") }
                im_render_set_vertex_layout(r, UInt32(b), UInt32(l.stride), l.stepFunction == .perInstance ? 1 : 0)   /* perPatchControlPoint: one control point per vertex */
            }
        }
        if im_render_set_depth_format(r, Int32(d.depthAttachmentPixelFormat.rawValue)) != 0 { throw MTLLibraryError(description: "depth format \(d.depthAttachmentPixelFormat) is not supported") }
        if d.vertexFunction?.patchType ?? .none != .none {
            if d.tessellationControlPointIndexType != .none { throw MTLLibraryError(description: "indexed control points (tessellationControlPointIndexType) are not supported by this runtime yet") }
            if d.isTessellationFactorScaleEnabled { throw MTLLibraryError(description: "tessellation factor scale is not supported by this runtime yet") }
            _ = im_render_set_tessellation(r, Int32(d.tessellationPartitionMode.rawValue), Int32(d.tessellationOutputWindingOrder.rawValue), Int32(d.tessellationFactorStepFunction.rawValue), Float(d.maxTessellationFactor))
        }
        return MTLRenderPipelineState(r)
    }
    public func makeRenderPipelineState(tileDescriptor d: MTLTileRenderPipelineDescriptor, options: MTLPipelineOption = []) throws -> (MTLRenderPipelineState, MTLRenderPipelineReflection?) {
        var error = [CChar](repeating: 0, count: 1024)
        guard let function = d.tileFunction, let samples = UInt32(exactly: d.rasterSampleCount),
              let tile = im_tile_create(h, function.h, UInt32(d.colorAttachments[0].pixelFormat.rawValue),
                                        samples, d.threadgroupSizeMatchesTileSize ? 1 : 0, &error, error.count) else {
            let message = error[0] == 0 ? "invalid tile pipeline descriptor" : String(cString: error)
            throw MTLLibraryError(description: message)
        }
        return (MTLRenderPipelineState(tile, isTile: true), nil)
    }
    public func makeDepthStencilState(descriptor d: MTLDepthStencilDescriptor) -> MTLDepthStencilState? { MTLDepthStencilState(d) }
    public func makeRenderPipelineState(descriptor d: MTLMeshRenderPipelineDescriptor, options: MTLPipelineOption) throws -> (MTLRenderPipelineState, MTLRenderPipelineReflection?) {
        var err = [CChar](repeating: 0, count: 1024)
        let fmt = Int32(d.colorAttachments[0].pixelFormat.rawValue)
        guard let r = im_render_create(h, nil, d.fragmentFunction?.h, d.objectFunction?.h, d.meshFunction?.h, fmt, d.isRasterizationEnabled ? 1 : 0, &err, err.count) else {
            throw MTLLibraryError(description: String(cString: err)) }
        return (MTLRenderPipelineState(r), nil)
    }
    public func makeTexture(descriptor d: MTLTextureDescriptor) -> MTLTexture? {
        var err = [CChar](repeating: 0, count: 1024)
        var usage = d.usage.rawValue; if d.usage.isEmpty { usage = 1 }
        if d.sampleCount > 1 { return makeMultisampleTexture(d, usage) }
        guard let t = im_texture_create_mip(h, Int32(d.pixelFormat.rawValue), Int32(d.textureType.rawValue), Int32(d.width), Int32(d.height), Int32(d.depth), Int32(d.arrayLength),
                                            Int32(d.mipmapLevelCount), 1, Int32(usage), &err, err.count) else {
            if ProcessInfo.processInfo.environment["INIX_MTL_VERBOSE"] != nil { FileHandle.standardError.write(("makeTexture: " + String(cString: err) + "\n").data(using: .utf8)!) }
            return nil }
        let tex = MTLTexture(t, d.pixelFormat, d.width, d.height); tex.textureType = d.textureType; tex.depth = d.depth; tex.arrayLength = d.arrayLength; tex.mipmapLevelCount = d.mipmapLevelCount
        return tex
    }
    func makeMultisampleTexture(_ d: MTLTextureDescriptor, _ usage: UInt) -> MTLTexture? {
        guard d.textureType == .type2DMultisample || d.textureType == .type2DMultisampleArray else { return nil }
        let layers = d.textureType == .type2DMultisampleArray ? Int32(d.arrayLength) : 1
        var err = [CChar](repeating: 0, count: 1024)
        guard let t = im_texture_create_mip(h, Int32(d.pixelFormat.rawValue), Int32(d.textureType.rawValue), Int32(d.width), Int32(d.height), 1, layers, 1, Int32(d.sampleCount), Int32(usage), &err, err.count) else {
            if ProcessInfo.processInfo.environment["INIX_MTL_VERBOSE"] != nil { FileHandle.standardError.write(("makeTexture: " + String(cString: err) + "\n").data(using: .utf8)!) }
            return nil }
        let tex = MTLTexture(t, d.pixelFormat, d.width, d.height); tex.textureType = d.textureType; tex.sampleCount = d.sampleCount; tex.arrayLength = Int(layers)
        return tex
    }
    public func makeSamplerState(descriptor d: MTLSamplerDescriptor) -> MTLSamplerState? {
        im_sampler_create(h, Int32(d.minFilter.rawValue), Int32(d.magFilter.rawValue), Int32(d.mipFilter.rawValue), Int32(d.sAddressMode.rawValue), Int32(d.tAddressMode.rawValue),
                          Int32(d.rAddressMode.rawValue), d.normalizedCoordinates ? 1 : 0).map { MTLSamplerState($0) }
    }
}

public class MTLResource {}

public final class MTLBuffer: MTLResource {
    let h: OpaquePointer; public let length: Int
    public let device: MTLDevice
    public let storageMode: MTLStorageMode
    init(_ h: OpaquePointer, _ n: Int, _ device: MTLDevice, _ options: MTLResourceOptions) {
        self.h = h
        length = n
        self.device = device
        storageMode = MTLStorageMode(rawValue: (options.rawValue >> 4) & 3)!
    }
    deinit { im_buffer_release(h) }
    public func contents() -> UnsafeMutableRawPointer { im_buffer_contents(h) }
    public var gpuAddress: UInt64 { im_buffer_address(h) }
    public func didModifyRange(_ r: Range<Int>) {}
}

public struct MTLCoordinate2D {
    public var x, y: Float
    public init(x: Float, y: Float) { self.x = x; self.y = y }
}

public struct MTLSizeAndAlign {
    public var size, align: Int
    public init(size: Int, align: Int) { self.size = size; self.align = align }
}

public final class MTLRasterizationRateSampleArray {
    fileprivate let storage: UnsafeMutablePointer<Float>
    fileprivate let capacity: Int
    fileprivate var count: Int

    fileprivate init(_ count: Int) {
        precondition((1...Int(IM_RATE_MAP_MAX_EXTENT)).contains(count))
        self.count = count
        capacity = count
        storage = .allocate(capacity: count)
        storage.initialize(repeating: 0, count: count)
    }

    deinit {
        storage.deinitialize(count: capacity)
        storage.deallocate()
    }

    public subscript(index: Int) -> Float {
        get { (0..<count).contains(index) ? storage[index] : 0 }
        set { if (0..<count).contains(index) { storage[index] = newValue } }
    }
}

public final class MTLRasterizationRateLayerDescriptor {
    public let horizontal, vertical: MTLRasterizationRateSampleArray
    public var horizontalSampleStorage: UnsafeMutablePointer<Float> { horizontal.storage }
    public var verticalSampleStorage: UnsafeMutablePointer<Float> { vertical.storage }
    public var maxSampleCount: MTLSize { MTLSizeMake(horizontal.capacity, vertical.capacity, 0) }
    public var sampleCount: MTLSize {
        get { MTLSizeMake(horizontal.count, vertical.count, 0) }
        set {
            precondition((1...horizontal.capacity).contains(newValue.width))
            precondition((1...vertical.capacity).contains(newValue.height))
            horizontal.count = newValue.width
            vertical.count = newValue.height
        }
    }

    public init(sampleCount: MTLSize) {
        horizontal = MTLRasterizationRateSampleArray(sampleCount.width)
        vertical = MTLRasterizationRateSampleArray(sampleCount.height)
    }

    public convenience init(horizontal: [Float], vertical: [Float]) {
        self.init(sampleCount: MTLSizeMake(horizontal.count, vertical.count, 0))
        for (index, rate) in horizontal.enumerated() { horizontalSampleStorage[index] = rate }
        for (index, rate) in vertical.enumerated() { verticalSampleStorage[index] = rate }
    }
}

public final class MTLRasterizationRateLayerArray {
    private var values: [Int: MTLRasterizationRateLayerDescriptor] = [:]
    fileprivate var count: Int {
        var index = 0
        while values[index] != nil { index += 1 }
        return index
    }

    public subscript(index: Int) -> MTLRasterizationRateLayerDescriptor? {
        get { values[index] }
        set { if index >= 0 { values[index] = newValue } }
    }
}

public final class MTLRasterizationRateMapDescriptor {
    public var screenSize: MTLSize
    public var label: String?
    public let layers = MTLRasterizationRateLayerArray()
    public var layerCount: Int { layers.count }

    public init(screenSize: MTLSize, label: String? = nil) {
        self.screenSize = screenSize
        self.label = label
    }

    public convenience init(screenSize: MTLSize, layer: MTLRasterizationRateLayerDescriptor, label: String? = nil) {
        self.init(screenSize: screenSize, layers: [layer], label: label)
    }

    public convenience init(screenSize: MTLSize, layers: [MTLRasterizationRateLayerDescriptor], label: String? = nil) {
        self.init(screenSize: screenSize, label: label)
        for (index, layer) in layers.enumerated() { self.layers[index] = layer }
    }

    public func layer(at index: Int) -> MTLRasterizationRateLayerDescriptor? { layers[index] }
    public func setLayer(_ layer: MTLRasterizationRateLayerDescriptor?, at index: Int) { layers[index] = layer }
}

public final class MTLRasterizationRateMap {
    fileprivate let h: OpaquePointer
    public let device: MTLDevice
    public let screenSize: MTLSize
    public let label: String?
    public let layerCount: Int
    public var physicalGranularity: MTLSize { MTLSizeMake(1, 1, 0) }
    public var parameterBufferSizeAndAlign: MTLSizeAndAlign {
        MTLSizeAndAlign(size: im_rate_map_parameter_size(h), align: im_rate_map_parameter_alignment())
    }

    fileprivate init(_ h: OpaquePointer, _ device: MTLDevice, _ descriptor: MTLRasterizationRateMapDescriptor) {
        self.h = h
        self.device = device
        screenSize = MTLSizeMake(descriptor.screenSize.width, descriptor.screenSize.height, 0)
        label = descriptor.label
        layerCount = descriptor.layerCount
    }

    deinit { im_rate_map_release(h) }

    public func copyParameterData(buffer: MTLBuffer, offset: Int) {
        precondition(buffer.device === device && buffer.storageMode == .shared && offset >= 0,
                     "Invalid rasterisation rate map buffer range or alignment")
        let rc = im_rate_map_copy_parameters(h, buffer.h, offset)
        precondition(rc == 0, "Invalid rasterisation rate map buffer range or alignment")
    }

    public func physicalSize(layer: Int) -> MTLSize {
        var width: UInt32 = 0, height: UInt32 = 0
        if let layer = UInt32(exactly: layer) { _ = im_rate_map_physical_size(h, layer, &width, &height) }
        return MTLSizeMake(Int(width), Int(height), 0)
    }

    private func coordinates(_ point: MTLCoordinate2D, layer: Int, inverse: Bool) -> MTLCoordinate2D {
        var x = point.x, y = point.y
        guard let layer = UInt32(exactly: layer),
              im_rate_map_coordinates(h, layer, inverse ? 1 : 0, &x, &y) == 0 else {
            return MTLCoordinate2D(x: 0, y: 0)
        }
        return MTLCoordinate2D(x: x, y: y)
    }

    public func mapScreenToPhysicalCoordinates(_ point: MTLCoordinate2D, forLayer layer: Int) -> MTLCoordinate2D {
        coordinates(point, layer: layer, inverse: false)
    }

    public func mapPhysicalToScreenCoordinates(_ point: MTLCoordinate2D, forLayer layer: Int) -> MTLCoordinate2D {
        coordinates(point, layer: layer, inverse: true)
    }
}

public final class MTLTextureDescriptor {
    public var pixelFormat: MTLPixelFormat = .rgba8Unorm, width = 1, height = 1, depth = 1, mipmapLevelCount = 1, arrayLength = 1
    public var textureType: MTLTextureType = .type2D
    public var usage: MTLTextureUsage = .shaderRead, storageMode: MTLStorageMode = .shared
    public var sampleCount = 1   // 10.INIX-719
    public init() {}
    public static func texture2DDescriptor(pixelFormat: MTLPixelFormat, width: Int, height: Int, mipmapped: Bool) -> MTLTextureDescriptor {
        let d = MTLTextureDescriptor(); d.pixelFormat = pixelFormat; d.width = width; d.height = height
        let size = max(width, height)
        if mipmapped && size > 0 { d.mipmapLevelCount = Int.bitWidth - size.leadingZeroBitCount }
        return d
    }
}

public final class MTLTexture: MTLResource {
    let h: OpaquePointer; public let pixelFormat: MTLPixelFormat; public let width: Int, height: Int
    public internal(set) var textureType: MTLTextureType = .type2D, depth = 1, arrayLength = 1, sampleCount = 1, mipmapLevelCount = 1
    init(_ h: OpaquePointer, _ f: MTLPixelFormat, _ w: Int, _ hh: Int) { self.h = h; self.pixelFormat = f; self.width = w; self.height = hh }
    public func replace(region: MTLRegion, mipmapLevel: Int, slice: Int, withBytes bytes: UnsafeRawPointer, bytesPerRow: Int, bytesPerImage: Int) {
        _ = im_texture_replace_level(h, Int32(mipmapLevel), Int32(slice), Int32(region.origin.x), Int32(region.origin.y), Int32(region.origin.z), Int32(region.size.width), Int32(region.size.height),
                                  Int32(region.size.depth), bytes, bytesPerRow, bytesPerImage)
    }
    public func getBytes(_ bytes: UnsafeMutableRawPointer, bytesPerRow: Int, bytesPerImage: Int, from region: MTLRegion, mipmapLevel: Int, slice: Int) {
        _ = im_texture_get_level(h, Int32(mipmapLevel), Int32(slice), Int32(region.origin.x), Int32(region.origin.y), Int32(region.origin.z), Int32(region.size.width), Int32(region.size.height),
                              Int32(region.size.depth), bytes, bytesPerRow, bytesPerImage)
    }
    deinit { im_texture_release(h) }
    public func replace(region: MTLRegion, mipmapLevel: Int, withBytes bytes: UnsafeRawPointer, bytesPerRow: Int) {
        replace(region: region, mipmapLevel: mipmapLevel, slice: 0, withBytes: bytes, bytesPerRow: bytesPerRow, bytesPerImage: 0)
    }
    public func getBytes(_ bytes: UnsafeMutableRawPointer, bytesPerRow: Int, from region: MTLRegion, mipmapLevel: Int) {
        getBytes(bytes, bytesPerRow: bytesPerRow, bytesPerImage: 0, from: region, mipmapLevel: mipmapLevel, slice: 0)
    }
}

public final class MTLSamplerDescriptor {
    public var minFilter: MTLSamplerMinMagFilter = .nearest, magFilter: MTLSamplerMinMagFilter = .nearest, mipFilter: MTLSamplerMipFilter = .notMipmapped
    public var sAddressMode: MTLSamplerAddressMode = .clampToEdge, tAddressMode: MTLSamplerAddressMode = .clampToEdge, rAddressMode: MTLSamplerAddressMode = .clampToEdge
    public var normalizedCoordinates = true
    public init() {}
}
public final class MTLSamplerState { let h: OpaquePointer; init(_ h: OpaquePointer) { self.h = h }; deinit { im_sampler_release(h) } }

public final class MTLFunctionConstant { public let name: String; public let type: MTLDataType; public let index: Int; public let required = false
    init(_ n: String, _ t: MTLDataType, _ i: Int) { name = n; type = t; index = i } }

public final class MTLFunctionConstantValues {
    var values: [IMConstant] = []
    public init() {}
    public func setConstantValue(_ value: UnsafeRawPointer, type: MTLDataType, index: Int) {
        var bits: UInt32; var more: [UInt32] = [0, 0, 0]
        switch type {
        case .uint4: bits = value.load(as: UInt32.self); more = (1..<4).map { value.load(fromByteOffset: 4 * $0, as: UInt32.self) }
        case .bool, .char, .uchar: bits = UInt32(value.load(as: UInt8.self)) & (type == .bool ? 1 : 0xFF)
        case .half, .short, .ushort, .uchar2: bits = UInt32(value.load(as: UInt16.self))
        default: bits = value.load(as: UInt32.self)
        }
        values.removeAll { $0.index == UInt32(index) }
        values.append(IMConstant(index: UInt32(index), bits: bits, bits1: more[0], bits2: more[1], bits3: more[2]))
    }
}

public final class MTLLibrary {
    let device: MTLDevice; let h: OpaquePointer
    init(_ d: MTLDevice, _ h: OpaquePointer) { device = d; self.h = h }
    public var functionNames: [String] { (0..<Int(im_library_count(h))).map { String(cString: im_library_name(h, Int32($0))) } }
    func index(_ name: String) -> Int32? { (0..<im_library_count(h)).first { String(cString: im_library_name(h, $0)) == name } }
    public func makeFunction(name: String) -> MTLFunction? { make(name, []) }
    public func makeFunction(name: String, constantValues: MTLFunctionConstantValues) throws -> MTLFunction {
        guard let f = make(name, constantValues.values) else { throw MTLLibraryError(description: "no function \(name)") }
        return f
    }
    func make(_ name: String, _ vals: [IMConstant]) -> MTLFunction? {
        guard let i = index(name) else { return nil }
        var err = [CChar](repeating: 0, count: 1024)
        guard let f = vals.withUnsafeBufferPointer({ im_function_create(h, name, $0.baseAddress, Int32($0.count), &err, err.count) }) else { return nil }
        var consts: [String: MTLFunctionConstant] = [:]
        if vals.isEmpty {
            for k in 0..<im_library_constant_count(h, i) {
                var ix: UInt32 = 0; var ty: UnsafePointer<CChar>? = nil
                let n = String(cString: im_library_constant(h, i, k, &ix, &ty))
                let t: MTLDataType = ["bool": .bool, "float": .float, "int": .int, "uint": .uint, "uint4": .uint4, "half": .half, "uchar2": .uchar2][String(cString: ty!)] ?? .int
                consts[n] = MTLFunctionConstant(n, t, Int(ix))
            }
        }
        return MTLFunction(self, f, consts)
    }
}

public final class MTLFunction {
    let library: MTLLibrary; let h: OpaquePointer
    public let functionConstantsDictionary: [String: MTLFunctionConstant]
    init(_ l: MTLLibrary, _ h: OpaquePointer, _ c: [String: MTLFunctionConstant]) { library = l; self.h = h; functionConstantsDictionary = c }
    public var name: String { String(cString: im_function_name(h)) }
    public var functionType: MTLFunctionType { MTLFunctionType(rawValue: UInt(im_function_type(h))) ?? .kernel }
    public var patchType: MTLPatchType { MTLPatchType(rawValue: UInt(im_function_patch(h, nil))) ?? .none }
    public var patchControlPointCount: Int { var n: Int32 = 0; _ = im_function_patch(h, &n); return patchType == .none ? -1 : Int(n) }
    public var device: MTLDevice { library.device }
    public func makeArgumentEncoder(bufferIndex: Int) -> MTLArgumentEncoder { MTLArgumentEncoder(self, bufferIndex) }
    /// Not in Apple's API: Apple reports this through pipeline reflection, which the overloads above build from it.
    public var arguments: [MTLArgument] {
        (0..<im_function_arg_count(h)).compactMap { i in
            var kind: Int32 = 0, slot: Int32 = 0, size: Int32 = 0
            var access: UnsafePointer<CChar>? = nil, type: UnsafePointer<CChar>? = nil, name: UnsafePointer<CChar>? = nil
            guard im_function_arg(h, i, &kind, &slot, &size, &access, &type, &name) == 0, let t = MTLArgumentType(rawValue: UInt(kind)) else { return nil }
            let a = access.map { String(cString: $0) } ?? ""
            return MTLArgument(name: name.map { String(cString: $0) } ?? "", type: t, index: Int(slot), bufferDataSize: Int(size),
                               access: a == "write" ? .writeOnly : a == "read_write" ? .readWrite : .readOnly, textureType: type.map { String(cString: $0) } ?? "")
        }
    }
}

public final class MTLArgumentEncoder {
    let fn: MTLFunction; let slot: Int
    var buffer: MTLBuffer?; var offset = 0
    init(_ f: MTLFunction, _ s: Int) { fn = f; slot = s }
    public var encodedLength: Int { max(0, Int(im_function_argbuf_length(fn.h, Int32(slot)))) }
    public func setArgumentBuffer(_ b: MTLBuffer?, offset: Int) { buffer = b; self.offset = offset }
    func put(_ id: Int, _ v: UInt64) {
        guard let b = buffer else { return }
        var kind: Int32 = 0
        let off = im_function_argbuf_offset(fn.h, Int32(slot), Int32(id), &kind)
        if off < 0 { return }
        b.contents().storeBytes(of: v, toByteOffset: offset + Int(off), as: UInt64.self)
    }
    public func setBuffer(_ b: MTLBuffer?, offset: Int, index: Int) { put(index, b.map { $0.gpuAddress + UInt64(offset) } ?? 0) }
    public func setTexture(_ t: MTLTexture?, index: Int) { put(index, t.map { im_texture_handle($0.h) } ?? 0) }
    public func setSamplerState(_ s: MTLSamplerState?, index: Int) { put(index, s.map { UInt64(im_sampler_index($0.h)) } ?? 0) }
}

public final class MTLComputePipelineState {
    let h: OpaquePointer; let device: MTLDevice; let function: MTLFunction
    init(_ h: OpaquePointer, _ d: MTLDevice, _ f: MTLFunction) { self.h = h; device = d; function = f }
    public var maxTotalThreadsPerThreadgroup: Int { Int(im_compute_max_threads(h)) }
    public var threadExecutionWidth: Int { Int(im_device_subgroup_size(device.h)) }
}

public final class MTLRenderPipelineColorAttachmentDescriptor {
    public var pixelFormat: MTLPixelFormat = .invalid; public var isBlendingEnabled = false
    public var rgbBlendOperation = MTLBlendOperation.add, alphaBlendOperation = MTLBlendOperation.add
    public var sourceRGBBlendFactor = MTLBlendFactor.one, destinationRGBBlendFactor = MTLBlendFactor.zero, sourceAlphaBlendFactor = MTLBlendFactor.one, destinationAlphaBlendFactor = MTLBlendFactor.zero
    public var writeMask: MTLColorWriteMask = .all
    public init() {}
    var state: IMBlend {
        let m = writeMask.rawValue
        let vk = (m & 8 != 0 ? 1 : 0) | (m & 4 != 0 ? 2 : 0) | (m & 2 != 0 ? 4 : 0) | (m & 1 != 0 ? 8 : 0)
        return IMBlend(set: 1, enabled: isBlendingEnabled ? 1 : 0, rgb_op: Int32(rgbBlendOperation.rawValue), alpha_op: Int32(alphaBlendOperation.rawValue), src_rgb: Int32(sourceRGBBlendFactor.rawValue),
                       dst_rgb: Int32(destinationRGBBlendFactor.rawValue), src_alpha: Int32(sourceAlphaBlendFactor.rawValue), dst_alpha: Int32(destinationAlphaBlendFactor.rawValue), mask: Int32(vk))
    }
}
public final class MTLDepthStencilDescriptor { public var depthCompareFunction = MTLCompareFunction.always; public var isDepthWriteEnabled = false; public init() {} }
public final class MTLDepthStencilState { let compare: Int32, write: Int32; init(_ d: MTLDepthStencilDescriptor) { compare = Int32(d.depthCompareFunction.rawValue); write = d.isDepthWriteEnabled ? 1 : 0 } }
public final class MTLRenderPipelineColorAttachmentDescriptorArray {
    var items: [Int: MTLRenderPipelineColorAttachmentDescriptor] = [:]
    public subscript(_ i: Int) -> MTLRenderPipelineColorAttachmentDescriptor! {
        get { if let x = items[i] { return x }; let x = MTLRenderPipelineColorAttachmentDescriptor(); items[i] = x; return x }
        set { items[i] = newValue }
    }
}
public enum MTLVertexFormat: UInt { case invalid = 0, uchar4Normalized = 9, float = 28, float2 = 29, float3 = 30, float4 = 31
    var vulkan: Int32 { switch self { case .uchar4Normalized: return 37; case .float: return 100; case .float2: return 103; case .float3: return 106; case .float4: return 109; case .invalid: return 0 } } }
public enum MTLVertexStepFunction: UInt { case constant = 0, perVertex = 1, perInstance = 2, perPatch = 3, perPatchControlPoint = 4 }
public enum MTLPatchType: UInt { case none = 0, triangle = 1, quad = 2 }
public enum MTLTessellationPartitionMode: UInt { case pow2 = 0, integer = 1, fractionalOdd = 2, fractionalEven = 3 }
public enum MTLTessellationFactorStepFunction: UInt { case constant = 0, perPatch = 1, perInstance = 2, perPatchAndPerInstance = 3 }
public enum MTLTessellationFactorFormat: UInt { case half = 0 }
public enum MTLTessellationControlPointIndexType: UInt { case none = 0, uint16 = 1, uint32 = 2 }
public enum MTLWinding: UInt { case clockwise = 0, counterClockwise = 1 }
public final class MTLVertexAttributeDescriptor { public var format: MTLVertexFormat = .invalid; public var offset = 0; public var bufferIndex = 0 }
public final class MTLVertexBufferLayoutDescriptor { public var stride = 0; public var stepFunction: MTLVertexStepFunction = .perVertex; public var stepRate = 1 }
public final class MTLVertexAttributeDescriptorArray { var v: [Int: MTLVertexAttributeDescriptor] = [:]; public subscript(i: Int) -> MTLVertexAttributeDescriptor! { if v[i] == nil { v[i] = MTLVertexAttributeDescriptor() }; return v[i] } }
public final class MTLVertexBufferLayoutDescriptorArray { var v: [Int: MTLVertexBufferLayoutDescriptor] = [:]; public subscript(i: Int) -> MTLVertexBufferLayoutDescriptor! { if v[i] == nil { v[i] = MTLVertexBufferLayoutDescriptor() }; return v[i] } }
public final class MTLVertexDescriptor { public let attributes = MTLVertexAttributeDescriptorArray(), layouts = MTLVertexBufferLayoutDescriptorArray(); public init() {} }
public final class MTLRenderPipelineDescriptor {
    public var vertexFunction: MTLFunction?, fragmentFunction: MTLFunction?
    public var vertexDescriptor: MTLVertexDescriptor?
    public let colorAttachments = MTLRenderPipelineColorAttachmentDescriptorArray()
    public var depthAttachmentPixelFormat: MTLPixelFormat = .invalid
    public var isRasterizationEnabled = true
    public var rasterSampleCount = 1   // 10.INIX-719: the runtime takes the samples per pixel from the pass's attachments
    public var tessellationPartitionMode: MTLTessellationPartitionMode = .pow2
    public var tessellationFactorStepFunction: MTLTessellationFactorStepFunction = .constant
    public var tessellationOutputWindingOrder: MTLWinding = .clockwise
    public var maxTessellationFactor = 16
    public var tessellationFactorFormat: MTLTessellationFactorFormat = .half
    public var tessellationControlPointIndexType: MTLTessellationControlPointIndexType = .none
    public var isTessellationFactorScaleEnabled = false
    public init() {}
}
public final class MTLMeshRenderPipelineDescriptor {
    public var objectFunction: MTLFunction?, meshFunction: MTLFunction?, fragmentFunction: MTLFunction?
    public let colorAttachments = MTLRenderPipelineColorAttachmentDescriptorArray()
    public var isRasterizationEnabled = true
    public var payloadMemoryLength = 0
    public init() {}
}
public final class MTLTileRenderPipelineDescriptor {
    public var tileFunction: MTLFunction?
    public var rasterSampleCount = 1
    public var threadgroupSizeMatchesTileSize = false
    public let colorAttachments = MTLRenderPipelineColorAttachmentDescriptorArray()
    public init() {}
}
public final class MTLRenderPipelineState {
    let h: OpaquePointer
    let isTile: Bool
    init(_ h: OpaquePointer, isTile: Bool = false) { self.h = h; self.isTile = isTile }
    deinit { if isTile { im_compute_release(h) } }
}

public final class MTLRenderPassColorAttachmentDescriptor {
    public var texture: MTLTexture?; public var loadAction: MTLLoadAction = .dontCare; public var storeAction: MTLStoreAction = .store
    public var clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
    public var resolveTexture: MTLTexture?   // 10.INIX-719
    public var resolveLevel = 0, resolveSlice = 0
    public init() {}
}
public final class MTLRenderPassColorAttachmentDescriptorArray {
    var items: [Int: MTLRenderPassColorAttachmentDescriptor] = [:]
    public subscript(_ i: Int) -> MTLRenderPassColorAttachmentDescriptor! {
        get { if let x = items[i] { return x }; let x = MTLRenderPassColorAttachmentDescriptor(); items[i] = x; return x }
        set { items[i] = newValue }
    }
}
public final class MTLRenderPassDepthAttachmentDescriptor {
    public var texture: MTLTexture?; public var loadAction: MTLLoadAction = .dontCare; public var storeAction: MTLStoreAction = .dontCare; public var clearDepth = 1.0
    public var resolveTexture: MTLTexture?; public var depthResolveFilter: MTLMultisampleDepthResolveFilter = .sample0   // 10.INIX-719
    public init() {}
}
public struct MTLViewport {
    public var originX, originY, width, height, znear, zfar: Double

    public init(originX: Double, originY: Double, width: Double, height: Double, znear: Double, zfar: Double) {
        (self.originX, self.originY, self.width, self.height, self.znear, self.zfar) = (originX, originY, width, height, znear, zfar)
    }
}
public struct MTLScissorRect {
    public var x, y, width, height: Int

    public init(x: Int, y: Int, width: Int, height: Int) {
        (self.x, self.y, self.width, self.height) = (x, y, width, height)
    }
}
public final class MTLRenderPassDescriptor {
    public var rasterizationRateMap: MTLRasterizationRateMap?
    public var renderTargetArrayLength = 1
    public var tileWidth = 0, tileHeight = 0, renderTargetWidth = 0, renderTargetHeight = 0
    public var threadgroupMemoryLength = 0
    public let colorAttachments = MTLRenderPassColorAttachmentDescriptorArray(); public var depthAttachment: MTLRenderPassDepthAttachmentDescriptor! = MTLRenderPassDepthAttachmentDescriptor()
    public init() {}
}

public final class MTLCommandQueue {
    let device: MTLDevice
    init(_ d: MTLDevice) { device = d }
    public func makeCommandBuffer() -> MTLCommandBuffer? { MTLCommandBuffer(device) }
}

public final class MTLCommandBuffer {
    let device: MTLDevice; let h: OpaquePointer
    var keep: [AnyObject] = []   // resources referenced by recorded commands stay alive until the buffer has run
    public private(set) var status: MTLCommandBufferStatus = .notEnqueued
    public private(set) var error: Error?
    init(_ d: MTLDevice) { device = d; h = im_cmd_create(d.h) }
    deinit { im_cmd_release(h) }
    public func makeComputeCommandEncoder() -> MTLComputeCommandEncoder? { MTLComputeCommandEncoder(self) }
    private func setColourResolve(_ attachment: MTLRenderPassColorAttachmentDescriptor, _ index: Int, layers: Int) -> Bool {
        guard attachment.storeAction == .multisampleResolve || attachment.storeAction == .storeAndMultisampleResolve,
              let texture = attachment.resolveTexture else { return true }
        let level = attachment.resolveLevel, slice = attachment.resolveSlice
        keep.append(texture)
        if level == 0 && slice == 0 &&
            (layers > 1 || !(texture.pixelFormat == .rgba16Float && (texture.textureType == .type2DArray || texture.mipmapLevelCount > 1))) {
            im_cmd_render_set_resolve(h, Int32(index), texture.h)
            return true
        }
        var error = [CChar](repeating: 0, count: 256)
        guard let l = Int32(exactly: level), let s = Int32(exactly: slice),
              level >= 0, level < texture.mipmapLevelCount, slice >= 0, slice < texture.arrayLength,
              layers <= texture.arrayLength - slice,
              texture.sampleCount == 1, texture.textureType == .type2D || texture.textureType == .type2DArray,
              let view = im_texture_view(texture.h, Int32(texture.pixelFormat.rawValue), layers > 1 ? 3 : 2,
                                         l, 1, s, Int32(layers), &error, error.count) else {
            im_cmd_fail(h, "invalid colour resolve subresource")
            return false
        }
        let target = MTLTexture(view, texture.pixelFormat, Int(im_texture_width(view)), Int(im_texture_height(view)))
        keep.append(target)
        im_cmd_render_set_resolve(h, Int32(index), view)
        return true
    }
    public func makeRenderCommandEncoder(descriptor: MTLRenderPassDescriptor) -> MTLRenderCommandEncoder? {
        let a = descriptor.colorAttachments[0]!
        guard descriptor.renderTargetArrayLength >= 0 else {
            im_cmd_fail(h, "invalid render target array length")
            return nil
        }
        let layers = max(1, descriptor.renderTargetArrayLength)
        if let map = descriptor.rasterizationRateMap {
            guard map.device === device, layers <= map.layerCount else {
                im_cmd_fail(h, "rate-map passes require a local map with enough layers")
                return nil
            }
            guard im_cmd_render_set_rate_map_layers(h, map.h, UInt32(layers)) == 0 else { return nil }
        } else if layers > 1 {
            guard let layerCount = UInt32(exactly: layers),
                  im_cmd_render_set_layers(h, layerCount) == 0 else {
                im_cmd_fail(h, "invalid render-pass layer count")
                return nil
            }
        }
        guard let t = a.texture else {
            if descriptor.rasterizationRateMap != nil { im_cmd_fail(h, "render pass without colour attachment 0") }
            return nil
        }
        if descriptor.tileWidth != 0 || descriptor.tileHeight != 0 || descriptor.threadgroupMemoryLength != 0 {
            guard let width = UInt32(exactly: descriptor.tileWidth == 0 ? 32 : descriptor.tileWidth),
                  let height = UInt32(exactly: descriptor.tileHeight == 0 ? 32 : descriptor.tileHeight),
                  let renderWidth = UInt32(exactly: descriptor.renderTargetWidth),
                  let renderHeight = UInt32(exactly: descriptor.renderTargetHeight),
                  let tgmemLength = UInt32(exactly: descriptor.threadgroupMemoryLength) else {
                im_cmd_fail(h, "invalid tile dimensions or persistent tile memory")
                return nil
            }
            guard im_cmd_render_set_tile_size(h, width, height, renderWidth, renderHeight) == 0 else { return nil }
            if tgmemLength != 0 {
                guard im_cmd_render_set_tile_tgmem_length(h, tgmemLength) == 0 else { return nil }
            }
        }
        keep.append(t)
        let c = [a.clearColor.red, a.clearColor.green, a.clearColor.blue, a.clearColor.alpha]
        let z = descriptor.depthAttachment!
        if let dt = z.texture { keep.append(dt) }
        guard setColourResolve(a, 0, layers: layers) else { return nil }
        for (i, x) in descriptor.colorAttachments.items where i > 0 && i < 8 {   // 10.INIX-719: colour attachments 1-7
            guard let xt = x.texture else { continue }
            keep.append(xt)
            let xc = [x.clearColor.red, x.clearColor.green, x.clearColor.blue, x.clearColor.alpha]
            im_cmd_render_set_color(h, Int32(i), xt.h, Int32(x.loadAction.rawValue), Int32(x.storeAction.rawValue), xc)
            guard setColourResolve(x, i, layers: layers) else { return nil }
        }
        if let r = z.resolveTexture { keep.append(r); if im_cmd_render_set_depth_resolve(h, r.h, Int32(z.depthResolveFilter.rawValue)) != 0 { return nil } }
        if im_cmd_render_begin_depth(h, t.h, Int32(a.loadAction.rawValue), Int32(a.storeAction.rawValue), c, z.texture?.h, Int32(z.loadAction.rawValue), Int32(z.storeAction.rawValue), z.clearDepth) != 0 { return nil }
        return MTLRenderCommandEncoder(self)
    }
    public func makeBlitCommandEncoder() -> MTLBlitCommandEncoder? { MTLBlitCommandEncoder(self) }
    public func commit() {
        status = .committed
        if im_cmd_commit(h) == 0 { status = .completed }
        else { status = .error; error = MTLLibraryError(description: im_cmd_error(h).map { String(cString: $0) } ?? "command buffer failed") }
        keep.removeAll()
    }
    public func waitUntilCompleted() {}
}

public class MTLCommandEncoder {
    let cb: MTLCommandBuffer
    init(_ c: MTLCommandBuffer) { cb = c }
    public func endEncoding() {}
    func buffer(_ stage: Int32, _ b: MTLBuffer?, _ offset: Int, _ index: Int) {
        if let b = b { cb.keep.append(b) }
        im_cmd_set_buffer(cb.h, stage, Int32(index), b.map { $0.gpuAddress + UInt64(offset) } ?? 0)
    }
    func bytes(_ stage: Int32, _ p: UnsafeRawPointer, _ n: Int, _ index: Int) { im_cmd_set_bytes(cb.h, stage, Int32(index), p, n) }
    func texture(_ stage: Int32, _ t: MTLTexture?, _ index: Int) { if let t = t { cb.keep.append(t) }; im_cmd_set_texture(cb.h, stage, Int32(index), t.map { im_texture_index($0.h) } ?? 0) }
    func sampler(_ stage: Int32, _ s: MTLSamplerState?, _ index: Int) { if let s = s { cb.keep.append(s) }; im_cmd_set_sampler(cb.h, stage, Int32(index), s.map { im_sampler_index($0.h) } ?? 0) }
}

public final class MTLComputeCommandEncoder: MTLCommandEncoder {
    public func setComputePipelineState(_ p: MTLComputePipelineState) { cb.keep.append(p); im_cmd_set_compute(cb.h, p.h) }
    public func setBuffer(_ b: MTLBuffer?, offset: Int, index: Int) { buffer(Int32(IM_STAGE_KERNEL), b, offset, index) }
    public func setBytes(_ p: UnsafeRawPointer, length: Int, index: Int) { bytes(Int32(IM_STAGE_KERNEL), p, length, index) }
    public func setTexture(_ t: MTLTexture?, index: Int) { texture(Int32(IM_STAGE_KERNEL), t, index) }
    public func setSamplerState(_ s: MTLSamplerState?, index: Int) { sampler(Int32(IM_STAGE_KERNEL), s, index) }
    public func setThreadgroupMemoryLength(_ n: Int, index: Int) { im_cmd_set_tgmem(cb.h, Int32(index), UInt32(n)) }
    public func useResource(_ r: MTLResource, usage: MTLResourceUsage) { cb.keep.append(r) }
    public func dispatchThreadgroups(_ g: MTLSize, threadsPerThreadgroup t: MTLSize) {
        _ = im_cmd_dispatch(cb.h, UInt32(g.width), UInt32(g.height), UInt32(g.depth), UInt32(t.width), UInt32(t.height), UInt32(t.depth), 0)
    }
    public func dispatchThreads(_ g: MTLSize, threadsPerThreadgroup t: MTLSize) {
        _ = im_cmd_dispatch(cb.h, UInt32(g.width), UInt32(g.height), UInt32(g.depth), UInt32(t.width), UInt32(t.height), UInt32(t.depth), 1)
    }
    public func dispatchThreadgroups(indirectBuffer b: MTLBuffer, indirectBufferOffset o: Int, threadsPerThreadgroup t: MTLSize) {   // 10.INIX-719
        cb.keep.append(b); _ = im_cmd_dispatch_indirect(cb.h, b.h, UInt64(o), UInt32(t.width), UInt32(t.height), UInt32(t.depth))
    }
}

public final class MTLBlitCommandEncoder: MTLCommandEncoder {
    public func copy(from s: MTLBuffer, sourceOffset: Int, to d: MTLBuffer, destinationOffset: Int, size: Int) {
        cb.keep += [s, d]; _ = im_cmd_copy_buffer(cb.h, s.h, sourceOffset, d.h, destinationOffset, size)
    }
    public func fill(buffer b: MTLBuffer, range: Range<Int>, value: UInt8) { cb.keep.append(b); _ = im_cmd_fill_buffer(cb.h, b.h, range.lowerBound, range.count, Int32(value)) }
    public func copy(from s: MTLBuffer, sourceOffset: Int, sourceBytesPerRow: Int, sourceBytesPerImage: Int, sourceSize z: MTLSize, to t: MTLTexture, destinationSlice: Int, destinationLevel: Int, destinationOrigin o: MTLOrigin) {
        cb.keep += [s, t]
        _ = im_cmd_copy_buffer_to_texture(cb.h, s.h, sourceOffset, sourceBytesPerRow, sourceBytesPerImage, t.h, Int32(destinationSlice), Int32(o.x), Int32(o.y), Int32(o.z), Int32(z.width), Int32(z.height), Int32(z.depth))
    }
    public func copy(from t: MTLTexture, sourceSlice: Int, sourceLevel: Int, sourceOrigin o: MTLOrigin, sourceSize z: MTLSize, to b: MTLBuffer, destinationOffset: Int, destinationBytesPerRow: Int, destinationBytesPerImage: Int) {
        cb.keep += [t, b]
        _ = im_cmd_copy_texture_to_buffer(cb.h, t.h, Int32(sourceSlice), Int32(o.x), Int32(o.y), Int32(o.z), Int32(z.width), Int32(z.height), Int32(z.depth), b.h, destinationOffset, destinationBytesPerRow, destinationBytesPerImage)
    }
    public func copy(from s: MTLTexture, sourceSlice: Int, sourceLevel: Int, sourceOrigin so: MTLOrigin, sourceSize z: MTLSize, to d: MTLTexture, destinationSlice: Int, destinationLevel: Int, destinationOrigin o: MTLOrigin) {
        cb.keep += [s, d]
        _ = im_cmd_copy_texture(cb.h, s.h, Int32(sourceSlice), Int32(so.x), Int32(so.y), Int32(so.z), Int32(z.width), Int32(z.height), Int32(z.depth), d.h, Int32(destinationSlice), Int32(o.x), Int32(o.y), Int32(o.z))
    }
}

public final class MTLRenderCommandEncoder: MTLCommandEncoder {
    public func setViewport(_ viewport: MTLViewport) {
        im_cmd_set_viewport(cb.h, viewport.originX, viewport.originY, viewport.width, viewport.height, viewport.znear, viewport.zfar)
    }
    public func setScissorRect(_ rect: MTLScissorRect) {
        guard let x = UInt32(exactly: rect.x), let y = UInt32(exactly: rect.y),
              let width = UInt32(exactly: rect.width), let height = UInt32(exactly: rect.height) else {
            im_cmd_fail(cb.h, "invalid scissor rectangle")
            return
        }
        im_cmd_set_scissor(cb.h, x, y, width, height)
    }
    public func setRenderPipelineState(_ p: MTLRenderPipelineState) {
        cb.keep.append(p)
        if p.isTile { im_cmd_set_tile(cb.h, p.h) }
        else { im_cmd_set_render(cb.h, p.h) }
    }
    public func setTileBuffer(_ b: MTLBuffer?, offset: Int, index: Int) { buffer(Int32(IM_STAGE_KERNEL), b, offset, index) }
    public func setTileBytes(_ p: UnsafeRawPointer, length: Int, index: Int) { bytes(Int32(IM_STAGE_KERNEL), p, length, index) }
    public func setTileTexture(_ t: MTLTexture?, index: Int) { texture(Int32(IM_STAGE_KERNEL), t, index) }
    public func setTileSamplerState(_ s: MTLSamplerState?, index: Int) { sampler(Int32(IM_STAGE_KERNEL), s, index) }
    public func setThreadgroupMemoryLength(_ length: Int, offset: Int, index: Int) {
        guard let len = UInt32(exactly: length), let off = UInt32(exactly: offset), let slot = Int32(exactly: index) else {
            im_cmd_fail(cb.h, "invalid tile threadgroup memory length, offset or index")
            return
        }
        _ = im_cmd_set_tile_tgmem(cb.h, slot, len, off)
    }
    public func dispatchThreadsPerTile(_ t: MTLSize) {
        guard let x = UInt32(exactly: t.width), let y = UInt32(exactly: t.height), let z = UInt32(exactly: t.depth) else {
            im_cmd_fail(cb.h, "invalid tile dispatch dimensions")
            return
        }
        _ = im_cmd_dispatch_tile(cb.h, x, y, z)
    }
    public func setDepthStencilState(_ s: MTLDepthStencilState?) { im_cmd_set_depth_state(cb.h, s?.compare ?? 7, s?.write ?? 0) }
    public func setBlendColor(red: Float, green: Float, blue: Float, alpha: Float) { im_cmd_set_blend_color(cb.h, red, green, blue, alpha) }
    public func setVertexBuffer(_ b: MTLBuffer?, offset: Int, index: Int) {
        buffer(Int32(IM_STAGE_VERTEX), b, offset, index); im_cmd_set_vertex_buffer(cb.h, Int32(index), b?.h, UInt64(offset))
    }
    public func setVertexBytes(_ p: UnsafeRawPointer, length: Int, index: Int) { bytes(Int32(IM_STAGE_VERTEX), p, length, index) }
    public func setVertexTexture(_ t: MTLTexture?, index: Int) { texture(Int32(IM_STAGE_VERTEX), t, index) }
    public func setVertexSamplerState(_ s: MTLSamplerState?, index: Int) { sampler(Int32(IM_STAGE_VERTEX), s, index) }
    public func setFragmentBuffer(_ b: MTLBuffer?, offset: Int, index: Int) { buffer(Int32(IM_STAGE_FRAGMENT), b, offset, index) }
    public func setFragmentBytes(_ p: UnsafeRawPointer, length: Int, index: Int) { bytes(Int32(IM_STAGE_FRAGMENT), p, length, index) }
    public func setFragmentTexture(_ t: MTLTexture?, index: Int) { texture(Int32(IM_STAGE_FRAGMENT), t, index) }
    public func setFragmentSamplerState(_ s: MTLSamplerState?, index: Int) { sampler(Int32(IM_STAGE_FRAGMENT), s, index) }
    public func setObjectBuffer(_ b: MTLBuffer?, offset: Int, index: Int) { buffer(Int32(IM_STAGE_OBJECT), b, offset, index) }
    public func setObjectBytes(_ p: UnsafeRawPointer, length: Int, index: Int) { bytes(Int32(IM_STAGE_OBJECT), p, length, index) }
    public func setMeshBuffer(_ b: MTLBuffer?, offset: Int, index: Int) { buffer(Int32(IM_STAGE_MESH), b, offset, index) }
    public func setMeshBytes(_ p: UnsafeRawPointer, length: Int, index: Int) { bytes(Int32(IM_STAGE_MESH), p, length, index) }
    public func useResource(_ r: MTLResource, usage: MTLResourceUsage) { cb.keep.append(r) }
    public func drawPrimitives(type: MTLPrimitiveType, vertexStart: Int, vertexCount: Int, instanceCount: Int = 1, baseInstance: Int = 0) {
        _ = im_cmd_draw(cb.h, Int32(type.rawValue), UInt32(vertexStart), UInt32(vertexCount), UInt32(instanceCount), UInt32(baseInstance))
    }
    public func drawPrimitives(type: MTLPrimitiveType, indirectBuffer b: MTLBuffer, indirectBufferOffset o: Int) {   // 10.INIX-719
        cb.keep.append(b); _ = im_cmd_draw_indirect(cb.h, Int32(type.rawValue), b.h, UInt64(o))
    }
    public func setTessellationFactorBuffer(_ b: MTLBuffer?, offset: Int, instanceStride: Int) {
        if let b = b { cb.keep.append(b) }
        im_cmd_set_tessellation_factor_buffer(cb.h, b?.h, UInt64(offset), UInt32(instanceStride))
    }
    public func drawPatches(numberOfPatchControlPoints: Int, patchStart: Int, patchCount: Int, patchIndexBuffer: MTLBuffer?, patchIndexBufferOffset: Int, instanceCount: Int, baseInstance: Int) {
        if patchIndexBuffer != nil { im_cmd_fail(cb.h, "drawPatches with a patch index buffer is not supported by this runtime yet"); return }
        _ = im_cmd_draw_patches(cb.h, UInt32(numberOfPatchControlPoints), UInt32(patchStart), UInt32(patchCount), UInt32(instanceCount), UInt32(baseInstance))
    }
    public func drawMeshThreadgroups(_ g: MTLSize, threadsPerObjectThreadgroup o: MTLSize, threadsPerMeshThreadgroup m: MTLSize) {
        _ = im_cmd_draw_mesh(cb.h, UInt32(g.width), UInt32(g.height), UInt32(g.depth), UInt32(o.width), UInt32(o.height), UInt32(o.depth), UInt32(m.width), UInt32(m.height), UInt32(m.depth))
    }
    public override func endEncoding() { im_cmd_render_end(cb.h) }
}
