use cube_core::{archive, archive::NAMES, cstr, Error, ReadAt};
use std::{
    env, fs,
    io::{self, Read, Seek, SeekFrom, Write},
    path::Path,
};
include!(concat!(env!("OUT_DIR"), "/targets.rs"));

struct Input {
    file: fs::File,
    len: u32,
}
impl Input {
    fn open(path: &Path) -> Result<Self, String> {
        let file = fs::File::open(path).map_err(|e| e.to_string())?;
        let len = file.metadata().map_err(|e| e.to_string())?.len();
        if len > u32::MAX as u64 {
            return Err("file exceeds 4 GiB".into());
        }
        Ok(Self {
            file,
            len: len as u32,
        })
    }
}
impl ReadAt for Input {
    fn len(&self) -> u32 {
        self.len
    }
    fn read_at(&mut self, off: u32, out: &mut [u8]) -> Result<(), Error> {
        self.file
            .seek(SeekFrom::Start(off as u64))
            .map_err(|_| Error::Io)?;
        self.file.read_exact(out).map_err(|_| Error::Io)
    }
}
fn inspect(
    path: &Path,
    destination: Option<&Path>,
    target: &cube_core::Target<'_>,
) -> Result<(), String> {
    let mut input = Input::open(path)?;
    let package =
        archive::inspect(&mut input, target).map_err(|e| format!("package rejected: {e:?}"))?;
    let id = std::str::from_utf8(cstr(&package.manifest.id)).unwrap();
    let name = std::str::from_utf8(cstr(&package.manifest.name)).unwrap();
    let version = std::str::from_utf8(cstr(&package.manifest.version)).unwrap();
    if let Some(root) = destination {
        install(&mut input, &package, root, id).map_err(|e| e.to_string())?;
        println!("installed: {}", root.join("modules").join(id).display());
        println!("data: {}", root.join(id).display());
    }
    println!("id: {id}\nname: {name}\nversion: {version}\ntarget: {}\nabi: 1\npermissions: full\nentries: {}",target.id,package.count);
    Ok(())
}
// DIRECTORY is the Cube data root (the desktop equivalent of /data/cube).
fn install(input: &mut Input, package: &archive::Package, root: &Path, id: &str) -> io::Result<()> {
    let modules = root.join("modules");
    let dest = modules.join(id);
    let stage = modules.join(format!(".pending-{id}"));
    let data = root.join(id);
    let resources = data.join("resources");
    let previous = data.join(".previous-resources");
    if dest.exists() || previous.exists() {
        return Err(io::Error::new(
            io::ErrorKind::AlreadyExists,
            "plugin already exists or resource recovery is pending",
        ));
    }
    fs::create_dir_all(&modules)?;
    fs::create_dir_all(data.join("settings"))?;
    if stage.exists() {
        fs::remove_dir_all(&stage)?;
    }
    fs::create_dir(&stage)?;
    let mut moved_old = false;
    let mut published = false;
    let mut installed = false;
    let result = (|| -> io::Result<()> {
        for (i, name) in NAMES.iter().enumerate() {
            let entry = package.entries[i];
            if entry.size != 0 {
                extract(
                    input,
                    entry,
                    &stage.join(std::str::from_utf8(name).unwrap()),
                )?;
            }
        }
        package
            .resources
            .for_each(input, |input, resource| {
                let path = stage.join(std::str::from_utf8(resource.name()).unwrap());
                let result = if resource.is_dir() {
                    fs::create_dir_all(path)
                } else {
                    fs::create_dir_all(path.parent().unwrap())
                        .and_then(|()| extract(input, resource.entry, &path))
                };
                result.map_err(|_| Error::Io)
            })
            .map_err(|error| io::Error::other(format!("resource extraction: {error:?}")))?;
        fs::File::open(&stage)?.sync_all()?;
        if resources.exists() {
            fs::rename(&resources, &previous)?;
            moved_old = true;
        }
        if stage.join("resources").exists() {
            fs::rename(stage.join("resources"), &resources)?;
            published = true;
        }
        fs::File::open(&data)?.sync_all()?;
        fs::rename(&stage, &dest)?;
        installed = true;
        fs::File::open(&modules)?.sync_all()?;
        Ok(())
    })();
    if let Err(error) = result {
        if installed {
            let _ = fs::remove_dir_all(&dest);
        }
        if published {
            let _ = fs::remove_dir_all(&resources);
        }
        if moved_old {
            let _ = fs::rename(&previous, &resources);
        }
        let _ = fs::remove_dir_all(&stage);
        return Err(error);
    }
    if moved_old {
        fs::remove_dir_all(previous)?;
    }
    Ok(())
}
fn extract(input: &mut Input, entry: archive::Entry, path: &Path) -> io::Result<()> {
    let mut output = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)?;
    input.file.seek(SeekFrom::Start(entry.offset as u64))?;
    let copied = io::copy(&mut (&mut input.file).take(entry.size as u64), &mut output)?;
    if copied != entry.size as u64 {
        return Err(io::Error::new(
            io::ErrorKind::UnexpectedEof,
            "short archive",
        ));
    }
    output.flush()?;
    output.sync_all()
}
fn main() {
    let mut args: Vec<_> = env::args_os().collect();
    let mut selection = DEFAULT_TARGET.to_owned();
    if let Some(index) = args.iter().position(|s| s == "--target") {
        if index + 1 >= args.len() {
            eprintln!("--target requires an exact target id");
            std::process::exit(2);
        }
        selection = args.remove(index + 1).to_string_lossy().into_owned();
        args.remove(index);
    }
    let Some(target) = TARGETS.iter().find(|t| t.id == selection) else {
        eprintln!("unknown target: {selection}");
        std::process::exit(2);
    };
    let result = match args.get(1).and_then(|s| s.to_str()) {
        Some("inspect") if args.len() == 3 => inspect(Path::new(&args[2]), None, target),
        Some("import") if args.len() == 4 => {
            inspect(Path::new(&args[2]), Some(Path::new(&args[3])), target)
        }
        Some("verify-elf") if args.len() == 3 => (|| {
            let mut input = Input::open(Path::new(&args[2]))?;
            let size = input.len;
            cube_core::elf::verify(
                &mut input,
                archive::Entry {
                    offset: 0,
                    size,
                    crc: 0,
                },
            )
            .map_err(|e| format!("ELF rejected: {e:?}"))?;
            println!("ARM ELF32 ET_REL verified: {size} bytes");
            Ok(())
        })(),
        _ => Err(
            "usage: cubectl inspect PACKAGE | import PACKAGE DIRECTORY | verify-elf MODULE [--target ID]".into(),
        ),
    };
    if let Err(error) = result {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
