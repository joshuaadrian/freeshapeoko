# FreeShapeoko Integration Testing

This document describes integration testing with real FreeCAD 1.1+.

## Overview

The unit tests in `test_wizards.py` verify file structure and code patterns, but they **cannot test actual FreeCAD CAM functionality** because FreeCAD is not available in the CI environment.

The integration tests in `test_integration_freecad.py` require a real FreeCAD 1.1+ installation to verify:
- Job creation with stock
- Profile operation creation
- Pocket operation creation  
- Tool controller creation
- G-code generation via freeshapeoko_grbl post-processor

## Running Integration Tests

### Method 1: With FreeCADCmd (Recommended)

If you have FreeCAD 1.1+ installed:

```bash
# Linux/macOS
FreeCADCmd tests/test_integration_freecad.py

# Or with full path
/path/to/FreeCAD/bin/FreeCADCmd tests/test_integration_freecad.py
```

### Method 2: With PYTHONPATH

If FreeCAD's Python modules are in your PYTHONPATH:

```bash
export PYTHONPATH=/path/to/FreeCAD/lib:$PYTHONPATH
python3 tests/test_integration_freecad.py
```

### Method 3: Interactive Testing

```python
# In FreeCAD's Python console
import sys
sys.path.insert(0, '/path/to/freeshapeoko')
exec(open('tests/test_integration_freecad.py').read())
run_tests()
```

## What Gets Tested

### TestJobCreation
- Creates a Path Job programmatically
- Creates stock with explicit dimensions using PathStock.CreateBox
- Verifies stock dimensions are correct

### TestProfileOperation
- Creates a Profile operation with `parentJob=job`
- Sets Base property to a sketch
- Configures depth and side (Outside)
- Adds operation to job

### TestPocketOperation
- Creates a Pocket operation with `parentJob=job`
- Sets Base property to a closed sketch
- Configures depth and stepover percentage
- Adds operation to job

### TestToolController
- Creates ToolController using FreeCAD 1.1 API
- Sets tool number, feeds, speeds
- Configures tool geometry (diameter, flutes)
- Adds to job's Tools group

### TestPostProcessor
- Uses PostProcessorFactory.get_post_processor()
- Exports G-code to file
- Verifies essential G-code commands:
  - G21 (metric units) or G20 (imperial)
  - G90 (absolute positioning)
  - M2/M30 (program end)
  - G0 (rapid moves)
- Verifies NO G43 (unsupported by GRBL)

## Expected Results

When run with FreeCAD 1.1+:

```
test_create_job_with_stock ... ok
test_create_profile_operation ... ok
test_create_pocket_operation ... ok
test_create_tool_controller ... ok
test_post_process_with_factory ... ok

----------------------------------------------------------------------
Ran 5 tests in X.XXXs

OK
```

When run without FreeCAD:

```
INTEGRATION TESTS SKIPPED - FreeCAD not available

To run these tests:
1. Install FreeCAD 1.1+
2. Run with: FreeCADCmd tests/test_integration_freecad.py
```

## Installing FreeCAD for Testing

### Ubuntu/Debian
```bash
sudo add-apt-repository ppa:freecad-maintainers/freecad-stable
sudo apt update
sudo apt install freecad
```

### macOS (Homebrew)
```bash
brew install --cask freecad
```

### Conda (All platforms)
```bash
conda install -c conda-forge freecad
```

### AppImage (Linux)
```bash
wget https://github.com/FreeCAD/FreeCAD/releases/download/1.0.0/FreeCAD-1.0.0-Linux-x86_64.AppImage
chmod +x FreeCAD-*.AppImage
./FreeCAD-*.AppImage --appimage-extract
./squashfs-root/usr/bin/FreeCADCmd tests/test_integration_freecad.py
```

## CI Integration

**Current Status**: Integration tests are **not** run in CI because:
1. GitHub Actions runners don't have FreeCAD installed
2. FreeCAD requires GUI libraries (Qt, OpenGL) even for headless mode
3. Installing FreeCAD in CI adds 5-10 minutes to build time

**Future**: Consider adding a separate CI job with FreeCAD if critical issues arise.

## Manual Testing Checklist

Until integration tests run automatically, manually verify on each FreeCAD version:

- [ ] FreeCAD 1.0.0 (Linux)
- [ ] FreeCAD 1.0.0 (macOS)
- [ ] FreeCAD 1.0.0 (Windows)
- [ ] FreeCAD 1.1.0+ (all platforms)

For each platform:

1. Run integration tests: `FreeCADCmd tests/test_integration_freecad.py`
2. Open FreeShapeoko workbench in GUI
3. Create new 2D project → verify Job and Stock created
4. Import SVG/DXF → verify file picker works
5. Create Contour operation → verify it appears in Job
6. Create Pocket operation → verify it appears in Job
7. Post and save G-code → verify .nc file generated
8. Open .nc file → verify G-code is GRBL-compliant

## Debugging Failed Tests

If integration tests fail:

1. **Check FreeCAD version**: 
   ```python
   import FreeCAD as App
   print(App.Version())
   ```

2. **Check Path module structure**:
   ```python
   from Path.Main import Job
   from Path.Op import Profile, Pocket
   from Path.Tool.Controller import ToolController
   ```

3. **Check post-processor availability**:
   ```python
   from Path.Post.Processor import PostProcessorFactory
   job = ...  # create job
   pp = PostProcessorFactory.get_post_processor(job, "freeshapeoko_grbl")
   ```

4. **Run with verbose output**:
   ```bash
   FreeCADCmd tests/test_integration_freecad.py --verbose
   ```

## Known Issues

### FreeCAD 1.0.0
- Uses older `PathScripts.*` module structure
- Some tests may need fallback paths

### FreeCAD 1.1.0+
- Uses new `Path.Main.*` structure
- Toolbit API changed from old ToolBit module
- PostProcessorFactory is the correct way to export

### Common Failures
- **Import errors**: FreeCAD modules not in PYTHONPATH
- **Missing post-processor**: freeshapeoko_grbl not installed in macro directory
- **Qt errors**: Running in pure headless environment without Qt libraries

## Contributing

When adding new CAM features:

1. Write integration tests FIRST
2. Test against real FreeCAD 1.1
3. Document any API version differences
4. Update this file with new test procedures
