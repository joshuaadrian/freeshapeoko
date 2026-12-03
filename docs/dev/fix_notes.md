# FreeCAD 1.1 API Fixes Required

Based on FreeCAD 1.1.4 source review:

## 1. Post-Processor Export (Path/Post/Processor.py)
- NO module-level `export()` function
- Use `PostProcessorFactory.get_post_processor(job, name)` then `.export()`
- Pattern from Path/Post/Command.py

## 2. Profile/Pocket Create (Path/Op/Profile.py, Path/Op/Pocket.py)
- Signature: `Create(name, obj=None, parentJob=None)`
- Must pass `parentJob=job` explicitly
- Set `Base` property correctly after creation

## 3. ToolController (Path/Tool/Controller.py line 294)
- FreeCAD 1.1 uses Path/Tool/toolbit and camassets
- NOT the old `Path.Tool.ToolBit` module
- Verify toolbit creation API

## 4. Integration Testing
- Need headless FreeCAD tests
- Test actual CAM operation creation
- Verify G-code output
- Refactor wizards: GUI-free core logic + GUI wrapper
