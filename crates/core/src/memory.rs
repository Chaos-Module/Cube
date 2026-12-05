use crate::Error;

pub const RESERVE: u32 = 3 * 1024 * 1024;

/// Admission check for the native loader and activation. The reserve belongs
/// to the system; it is not a per-package file-size or allocation quota.
pub fn admit(free: u32, largest: u32, needed: u32) -> Result<(), Error> {
    if largest > free
        || free.checked_sub(needed).filter(|n| *n >= RESERVE).is_none()
        || largest < needed
    {
        Err(Error::Memory)
    } else {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_reserve_at_the_boundary() {
        assert_eq!(admit(RESERVE + 4096, 4096, 4096), Ok(()));
        assert_eq!(admit(RESERVE + 4095, 4096, 4096), Err(Error::Memory));
        assert_eq!(admit(RESERVE, RESERVE, 0), Ok(()));
        assert_eq!(admit(RESERVE - 1, RESERVE - 1, 0), Err(Error::Memory));
    }

    #[test]
    fn rejects_fragmentation_and_invalid_arithmetic() {
        assert_eq!(admit(RESERVE * 2, 1024, 2048), Err(Error::Memory));
        assert_eq!(admit(RESERVE, RESERVE + 1, 0), Err(Error::Memory));
        assert_eq!(admit(1, 1, u32::MAX), Err(Error::Memory));
    }
}
