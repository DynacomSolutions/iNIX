//! 14.INIX-816: translate every function of one metallib with metal2vulkan (library API) and write its SPIR-V.
//! Usage: m2v816 LIB.metallib PROFILE.json OUTDIR
//! One tab-separated line per function on stdout: index, name, stage, fn_compile ("ok" or "error: ..."), pipeline ("ok", "ok (tile)" or "error: ..."), spv files (comma-separated, empty on error).
//! A kernel is made into a compute pipeline (a tile pipeline when it asks for attachments). A vertex function is made into a render
//! pipeline with no fragment. A fragment function is paired with each vertex function of the library in turn until a pipeline is made.
//! Function constants the library declares get zero values (as 4.INIX-612 did). A vertex function that reads attributes gets a searched
//! vertex descriptor (Float4 first, then other formats, 16-byte layouts). One RGBA8Unorm colour attachment, no depth or stencil attachment.
use std::time::{Duration, Instant};
use std::{env, fs};

use metal2vulkan::device::{Device, DeviceDescription, DevicePolicy};
use metal2vulkan::library::{FunctionConstantValue, FunctionConstantValues, FunctionStage, Library};
use metal2vulkan::metal::PixelFormat;
use metal2vulkan::pipeline::{
    ColorAttachmentDescriptor, ComputePipelineDescriptor, FunctionDescriptor, RenderPipelineDescriptor, StageModule, StageSource,
    TileRenderPipelineDescriptor,
};
use metal2vulkan::error::{DescriptorError, Error};
use metal2vulkan::metal::VertexFormat;
use metal2vulkan::pipeline::{VertexAttributeDescriptor, VertexBufferLayoutDescriptor, VertexDescriptor};
use metal2vulkan::Budget;

fn budget() -> Budget {
    Budget::with_deadline(Instant::now().checked_add(Duration::from_secs(60)))
}

fn width_of(name: &str) -> usize {
    let n = name.strip_prefix("MTLDataType").unwrap_or(name);
    let (base, lanes) = match n.as_bytes().last() {
        Some(d @ b'2'..=b'4') => (&n[..n.len() - 1], usize::from(d - b'0')),
        _ => (n, 1),
    };
    let w = match base {
        "Bool" | "Char" | "UChar" => 1,
        "Short" | "UShort" | "Half" | "BFloat" => 2,
        "Long" | "ULong" => 8,
        _ => 4,
    };
    w * lanes
}

fn descriptor(lib: &Library, index: u32) -> FunctionDescriptor {
    let function = lib.function_at(index).unwrap();
    let mut values = FunctionConstantValues::defaults();
    for c in function.info().constants {
        let Some(ty) = c.ty else { continue };
        let v = FunctionConstantValue::new(ty, vec![0u8; width_of(ty.name())]);
        values = match (c.index, &c.name) {
            (Some(i), _) => values.with_index(i, v),
            (None, n) => values.with_name(n.clone(), v),
        };
    }
    let mut d = FunctionDescriptor::new(function);
    d.constants = values;
    d
}

/// The vertex formats tried, in turn, for an attribute the vertex function reads (an attribute of the wrong type is refused by the tool).
const FORMATS: [VertexFormat; 8] = [
    VertexFormat::Float4,
    VertexFormat::Float2,
    VertexFormat::Float3,
    VertexFormat::Float,
    VertexFormat::Half4,
    VertexFormat::Half2,
    VertexFormat::UChar4Normalized,
    VertexFormat::UInt,
];

fn vdesc(attrs: &std::collections::BTreeMap<u32, usize>) -> Option<VertexDescriptor> {
    if attrs.is_empty() {
        return None;
    }
    let mut v = VertexDescriptor::new();
    for (&a, &f) in attrs {
        v.layouts.insert(a, VertexBufferLayoutDescriptor::new(Some(16)));
        v.attributes.insert(a, VertexAttributeDescriptor::new(FORMATS[f], 0, a));
    }
    Some(v)
}

/// Find a vertex descriptor with which the vertex function at `v` makes a render pipeline: none first, then each attribute the tool names
/// gets Float4 and, while the tool still refuses its type, the next format. Gives the descriptor and the pipeline, or the last error.
fn vertex_pipeline(device: &Device, lib: &Library, v: u32, frag: Option<u32>, start: Option<&VertexDescriptor>) -> Result<(Option<VertexDescriptor>, metal2vulkan::pipeline::RenderPipeline), String> {
    let mut attrs = std::collections::BTreeMap::<u32, usize>::new();
    if let Some(sd) = start {
        for (a, at) in &sd.attributes {
            attrs.insert(*a, FORMATS.iter().position(|f| *f == at.format).unwrap_or(0));
        }
    }
    for _ in 0..64 {
        let mut d = RenderPipelineDescriptor::new(StageSource::Function(descriptor(lib, v)));
        if let Some(f) = frag {
            d.fragment = Some(StageSource::Function(descriptor(lib, f)));
            d.color_attachments[0] = Some(ColorAttachmentDescriptor::new(PixelFormat::RGBA8Unorm));
        }
        d.vertex_descriptor = vdesc(&attrs);
        match device.compile_render_pipeline(&d, &budget()) {
            Ok(p) => return Ok((d.vertex_descriptor, p)),
            Err(Error::InvalidDescriptor(DescriptorError::VertexAttribute { attribute })) => {
                let f = attrs.entry(attribute).and_modify(|f| *f += 1).or_insert(0);
                if *f >= FORMATS.len() {
                    return Err(format!("no vertex format accepted for attribute {attribute}"));
                }
            }
            Err(e) => return Err(format!("{e}")),
        }
    }
    Err("vertex descriptor search did not end".into())
}

fn one_line(s: String) -> String {
    s.replace(['\n', '\t', '\r'], " ")
}

fn main() {
    let a: Vec<String> = env::args().collect();
    if a.len() != 4 {
        eprintln!("usage: m2v816 LIB.metallib PROFILE.json OUTDIR");
        std::process::exit(64);
    }
    let bytes = fs::read(&a[1]).expect("read library");
    let json = fs::read_to_string(&a[2]).expect("read profile");
    fs::create_dir_all(&a[3]).expect("outdir");
    let device = Device::new(DeviceDescription::from_khronos_json(&json, None).expect("profile"), DevicePolicy::default()).expect("device");
    let lib = Library::parse(&bytes).expect("parse library");
    let infos: Vec<(String, FunctionStage)> = lib.functions().map(|f| (f.name.to_string(), f.stage)).collect();
    let vertices: Vec<u32> = (0u32..).zip(&infos).filter(|(_, f)| f.1 == FunctionStage::Vertex).map(|(i, _)| i).collect();
    let write = |idx: usize, name: &str, stages: Vec<&StageModule>| -> String {
        let mut files = vec![];
        for s in stages {
            let mut raw = Vec::with_capacity(s.spirv.len() * 4);
            for w in s.spirv.iter() {
                raw.extend_from_slice(&w.to_le_bytes());
            }
            let f = format!("{idx:04}.{}.{:?}.spv", name.replace('/', "_"), s.stage);
            fs::write(format!("{}/{f}", a[3]), raw).unwrap();
            files.push(f);
        }
        files.join(",")
    };
    let mut vdescs: std::collections::BTreeMap<u32, Option<VertexDescriptor>> = Default::default();
    for v in &vertices {
        if let Ok((d, _)) = vertex_pipeline(&device, &lib, *v, None, None) {
            vdescs.insert(*v, d);
        }
    }
    for (i, (name, stage)) in infos.iter().enumerate() {
        let idx = i as u32;
        let fnc = match device.compile_function(&descriptor(&lib, idx), &Default::default(), &budget()) {
            Ok(_) => "ok".to_string(),
            Err(e) => format!("error: {e}"),
        };
        let (pipe, files): (String, String) = match stage {
            FunctionStage::Kernel => {
                let d = ComputePipelineDescriptor::new(StageSource::Function(descriptor(&lib, idx)));
                match device.compile_compute_pipeline(&d, &budget()) {
                    Ok(p) => ("ok".into(), write(i, name, vec![&p.stage])),
                    Err(e) => {
                        let first = e.to_string();
                        let mut t = TileRenderPipelineDescriptor::new(StageSource::Function(descriptor(&lib, idx)));
                        t.color_attachment_formats[0] = Some(PixelFormat::RGBA8Unorm);
                        match device.compile_tile_pipeline(&t, &budget()) {
                            Ok(p) => ("ok (tile)".into(), write(i, name, vec![&p.stage])),
                            Err(e2) => (format!("error: {first} | tile: {e2}"), String::new()),
                        }
                    }
                }
            }
            FunctionStage::Vertex => match vertex_pipeline(&device, &lib, idx, None, None) {
                Ok((_, p)) => ("ok".into(), write(i, name, p.stages.iter().collect())),
                Err(e) => (format!("error: {e}"), String::new()),
            },
            FunctionStage::Fragment => {
                let mut last = "no vertex function in the library".to_string();
                let mut got = None;
                for v in &vertices {
                    let start = vdescs.get(v).and_then(|x| x.as_ref());
                    match vertex_pipeline(&device, &lib, *v, Some(idx), start) {
                        Ok((_, p)) => {
                            // only the fragment module belongs to this function
                            let frag: Vec<&StageModule> = p.stages.iter().filter(|s| format!("{:?}", s.stage).to_lowercase().contains("frag")).collect();
                            got = Some(write(i, name, frag));
                            break;
                        }
                        Err(e) => last = format!("error: {e} (with vertex {})", infos[*v as usize].0),
                    }
                }
                match got {
                    Some(f) => ("ok".into(), f),
                    None => (last, String::new()),
                }
            }
            other => (format!("not tried: {other:?} function"), String::new()),
        };
        println!("{i}\t{name}\t{stage:?}\t{}\t{}\t{files}", one_line(fnc), one_line(pipe));
    }
}
