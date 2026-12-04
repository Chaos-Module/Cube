use cube_core::{archive, archive::NAMES, cstr, Error, ReadAt};
use std::{
    env, fs,
    io::{self, Read, Seek, SeekFrom, Write},
    path::Path,
};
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
fn inspect(path: &Path, destination: Option<&Path>) -> Result<(), String> {
    let mut input = Input::open(path)?;
    let package = archive::inspect(&mut input).map_err(|e| format!("package rejected: {e:?}"))?;
    let id = std::str::from_utf8(cstr(&package.manifest.id)).unwrap();
    let name = std::str::from_utf8(cstr(&package.manifest.name)).unwrap();
    let version = std::str::from_utf8(cstr(&package.manifest.version)).unwrap();
    if let Some(root) = destination {
        fs::create_dir_all(root).map_err(|e| e.to_string())?;
        let dest = root.join(id);
        let stage = root.join(format!(".pending-{id}"));
        if dest.exists() {
            return Err("plugin already exists; live replacement is unsupported".into());
        }
        if stage.exists() {
            fs::remove_dir_all(&stage).map_err(|e| e.to_string())?;
        }
        fs::create_dir(&stage).map_err(|e| e.to_string())?;
        let result = (|| -> io::Result<()> {
            for (i, name) in NAMES.iter().enumerate() {
                let entry = package.entries[i];
                if entry.size == 0 {
                    continue;
                }
                let mut output = fs::OpenOptions::new()
                    .write(true)
                    .create_new(true)
                    .open(stage.join(std::str::from_utf8(name).unwrap()))?;
                input.file.seek(SeekFrom::Start(entry.offset as u64))?;
                let copied = io::copy(&mut (&mut input.file).take(entry.size as u64), &mut output)?;
                if copied != entry.size as u64 {
                    return Err(io::Error::new(
                        io::ErrorKind::UnexpectedEof,
                        "short archive",
                    ));
                }
                output.flush()?;
                output.sync_all()?;
            }
            fs::File::open(&stage)?.sync_all()?;
            fs::rename(&stage, &dest)?;
            fs::File::open(root)?.sync_all()?;
            Ok(())
        })();
        if let Err(e) = result {
            let _ = fs::remove_dir_all(&stage);
            return Err(e.to_string());
        }
        println!("installed: {}", dest.display());
    }
    println!("id: {id}\nname: {name}\nversion: {version}\ntarget: {}\nabi: 1\npermissions: full\nentries: {}",cube_core::TARGET,package.count);
    Ok(())
}
fn main() {
    let args: Vec<_> = env::args_os().collect();
    let result = match args.get(1).and_then(|s| s.to_str()) {
        Some("inspect") if args.len() == 3 => inspect(Path::new(&args[2]), None),
        Some("import") if args.len() == 4 => {
            inspect(Path::new(&args[2]), Some(Path::new(&args[3])))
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
            "usage: cubectl inspect PACKAGE | import PACKAGE DIRECTORY | verify-elf MODULE".into(),
        ),
    };
    if let Err(error) = result {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
