"""The written Grasshopper samples must match the components of the plugin."""

import glob
import os
import re
import unittest
import xml.etree.ElementTree as ET

_STB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SAMPLE = os.path.join(_STB_ROOT, "grasshopper", "samples", "stb_analyze_rhino8.ghx")
_STB_LIB = "984f5847-93df-4f6f-8da7-645af10d7394"


def _components():
    """ComponentGuid -> (input count, output count), read from the plugin source."""

    found = {}
    for path in glob.glob(os.path.join(_STB_ROOT, "grasshopper", "gha", "*.cs")):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for part in re.split(r"\n    (?:public|internal) (?:sealed )?class ", text)[1:]:
            guid = re.search(r'ComponentGuid\s*=>\s*new Guid\("([0-9a-fA-F-]+)"\)', part)
            inputs = re.search(r"RegisterInputParams\(.*?\n        \}", part, re.S)
            outputs = re.search(r"RegisterOutputParams\(.*?\n        \}", part, re.S)
            if guid and inputs and outputs:
                count = lambda block: len(re.findall(r"pManager\.Add\w*Parameter\(", block.group(0)))
                found[guid.group(1).lower()] = (count(inputs), count(outputs))
    return found


class TestAnalyzeFileSample(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(_SAMPLE).getroot()
        self.objects = [c for c in self.root.iter("chunk") if c.get("name") == "Object"]

    def test_counts_are_consistent(self):
        for node in self.root.iter():
            if node.tag in ("items", "chunks"):
                self.assertEqual(int(node.get("count")), len(node))

    def test_stb_components_match_the_plugin(self):
        components = _components()
        checked = 0
        for obj in self.objects:
            lib = obj.find("items/item[@name='Lib']")
            if lib is None or lib.text != _STB_LIB:
                continue
            name = obj.find("items/item[@name='Name']").text
            guid = obj.find("items/item[@name='GUID']").text.lower()
            self.assertIn(guid, components, name)
            container = obj.find("chunks/chunk[@name='Container']")
            counts = tuple(
                len(container.findall("chunks/chunk[@name='%s']" % side))
                for side in ("param_input", "param_output")
            )
            self.assertEqual(counts, components[guid], name)
            checked += 1
        self.assertEqual(checked, 5)

    def test_every_wire_has_a_source(self):
        ids = {item.text for item in self.root.iter("item") if item.get("name") == "InstanceGuid"}
        sources = [item.text for item in self.root.iter("item") if item.get("name") == "Source"]
        self.assertTrue(sources)
        for source in sources:
            self.assertIn(source, ids)

    def test_no_path_of_this_computer(self):
        with open(_SAMPLE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("/Users/", text)
        self.assertNotIn(":\\", text)


if __name__ == "__main__":
    unittest.main()
