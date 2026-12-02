"""Conditional G-code blocks: #if / #elif / #else / #endif lines in Post Settings blocks."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import post_template as pt
import post_settings as ps

CTX = {"tool": 2, "first_tool": False, "last_tool": False, "tool_dia": "3.175", "metric": True, "imperial": False,
       "tool_name": "TC: Carbide 3D #302 - 60 Degree V-Bit", "tool_type": "vbit", "job": "Sign A", "tool_count": 3,
       "rpm": 18000, "prev_tool": 1, "tool_index": 2, "router": "legacy", "bitsetter": False}


def r(text, **over):
    return pt.render(text, dict(CTX, **over))


class TestPostTemplate(unittest.TestCase):
    def test_plain_text_is_untouched(self):
        self.assertEqual(r("G54\nM8 ; vac {job}"), "G54\nM8 ; vac Sign A")
        self.assertEqual(r(""), "")

    def test_if_else(self):
        t = "#if first_tool\nG4 P1\n#else\nG4 P2\n#endif"
        self.assertEqual(r(t), "G4 P2")
        self.assertEqual(r(t, first_tool=True), "G4 P1")
        self.assertEqual(r("#if last_tool\nM9\n#endif\nG0 Z5"), "G0 Z5")

    def test_elif_chain_picks_first_match(self):
        t = "#if tool == 1\n(one)\n#elif tool == 2\n(two)\n#elif tool == 2\n(two again)\n#else\n(other)\n#endif"
        self.assertEqual(r(t), "(two)")
        self.assertEqual(r(t, tool=1), "(one)")
        self.assertEqual(r(t, tool=9), "(other)")

    def test_nesting_and_indentation_and_case(self):
        t = "  #IF metric\n  #if tool_dia < 4\n(small)\n  #else\n(big)\n  #ENDIF\n#endif\nafter"
        self.assertEqual(r(t), "(small)\nafter")
        self.assertEqual(r(t, tool_dia="6.35"), "(big)\nafter")
        self.assertEqual(r(t, metric=False), "after")

    def test_expressions(self):
        ok = [
            'tool_type == "VBit"',                         # text comparison ignores case
            'tool_type != "endmill"',
            'tool in (1, 2) and not last_tool',
            '"v-bit" in lower(tool_name)',
            'contains(job, "sign")',
            'startswith(tool_name, "tc:")',
            'endswith(job, " a")',
            'tool_dia == 3.175 and tool_dia >= 3',
            '3 < tool_dia <= 4',
            'tool_index == 2 or first_tool',
            'not (first_tool or last_tool)',
            'rpm > 10000',
            'router == "legacy" and not bitsetter',
            'true',
            'tool_count in (3, 4)',
            '-1 < prev_tool',
        ]
        bad = ['tool == 3', 'first_tool', 'tool_dia > 4', 'contains(job, "x")', 'not metric', 'false',
               'tool_type in ("endmill", "ballend")', 'tool_name == "x"']
        for e in ok:
            self.assertTrue(pt.evaluate(e, CTX), e)
        for e in bad:
            self.assertFalse(pt.evaluate(e, CTX), e)

    def test_numbers_as_text_compare_as_numbers(self):
        self.assertTrue(pt.evaluate('tool_dia < 10', CTX))             # "3.175" < 10 numerically, not as text
        self.assertTrue(pt.evaluate('"10" > "9"', {}))

    def test_errors_are_reported_not_raised_by_safe_render(self):
        for bad in ("#if tool ==\nx\n#endif", "#if bogus\nx\n#endif", "#if\nx\n#endif", "#endif", "#else", "#elif tool\n",
                    "#if tool\nx", "#if tool\n#else\n#else\n#endif", '#if __import__("os")\nx\n#endif',
                    "#if tool.real\nx\n#endif", "#if (lambda: 1)()\nx\n#endif"):
            with self.assertRaises(pt.TemplateError, msg=bad):
                pt.render(bad, CTX)
            out, err = pt.safe_render(bad, CTX)
            self.assertEqual(out, "")
            self.assertTrue(err)

    def test_no_python_is_run(self):
        # attribute access, calls to anything but the few helpers, and comprehensions are all refused
        for e in ('tool.__class__', '__import__("os").system("true")', "[x for x in (1,2)]", "open('/etc/passwd')",
                  "(1).real", "tool if tool else 0"):
            with self.assertRaises(pt.TemplateError, msg=e):
                pt.evaluate(e, CTX)

    def test_validate(self):
        names = set(CTX)
        self.assertEqual(pt.validate("#if tool == 1\n#else\n#endif", names), [])
        p = pt.validate("#if nope\n#if tool\n#else\n#else\n", names)
        text = " | ".join(p)
        for needle in ("unknown name 'nope'", "no #endif", "second #else"):
            self.assertIn(needle, text)
        self.assertTrue(pt.validate("#if tool ==\n#endif", names))

    def test_has_directives(self):
        self.assertTrue(pt.has_directives("G54\n #if tool\n#endif"))
        self.assertFalse(pt.has_directives("G54 ; #if not a directive"))

    def test_settings_integration(self):
        s = ps.normalized({"startup": "#if tool_count > 1\nM8\n#endif | G54", "footer": "#if metric\nM9\n#endif",
                           "tool_blocks": [{"match": "*", "before": "#if first_tool|G4 P1|#else|G4 P2|#endif", "after": ""}]})
        self.assertEqual(s["startup"], "#if tool_count > 1\nM8\n#endif\nG54")
        self.assertEqual(s["tool_blocks"][0]["before"], "#if first_tool\nG4 P1\n#else\nG4 P2\n#endif")
        self.assertEqual(ps.block_warnings(s), [])
        self.assertEqual(ps.expand(s["startup"], {"tool_count": 2}), "M8\nG54")
        w = ps.block_warnings(dict(s, startup="#if first_tool\nM8", footer="#if tool == 1\n#endif",
                                   tool_blocks=[{"match": "*", "before": "#if nonsense == 1\nG4 P1\n#endif", "after": ""}]))
        text = "\n".join(w)
        self.assertIn("Startup: line 1: #if has no #endif", text)
        self.assertIn("Footer: line 1: unknown name 'tool'", text)       # tool names only work in tool blocks
        self.assertIn("unknown name 'nonsense'", text)
        # directive lines are not G-code: a G91 inside a branch is still found, '#if' itself is not an error
        self.assertIn("G91", "\n".join(ps.block_warnings(dict(ps.DEFAULTS, startup="#if metric\nG91\n#endif"))))
        self.assertTrue(set(["first_tool", "last_tool", "tool_index", "prev_tool", "tool_type", "tool_changed"]) <=
                        set(ps.TOOL_PLACEHOLDERS))
        self.assertTrue({"metric", "router", "bitsetter", "material"} <= set(ps.PLACEHOLDERS))


if __name__ == "__main__":
    unittest.main()
