"""FreeShapeoko machine control: GRBL 1.1 driver, streamer, G-code checks and probing sequences.

Everything here except the Qt panel (commands/machine_panel.py) is plain Python, so it can be
tested headless against tests/fake_grbl.py. pyserial is only imported when a real serial port
is opened.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
