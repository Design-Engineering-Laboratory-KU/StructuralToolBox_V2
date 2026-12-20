"""Write grasshopper/samples/stb_analyze_rhino8.ghx.

The smallest STB definition: analyze an existing .dat file and look at the
results. A panel holds the path of the .dat file, STb Analyze from file runs
the solver, and the result components list the load cases, displacements and
member forces and preview the deformed shape.

Run from the repository root:

    python tools/gh_samples/build_analyze_file_ghx.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build_grid_frame_ghx as base  # noqa: E402
from build_grid_frame_ghx import Component, Note, Param, Slider, Toggle, wire  # noqa: E402

OUT = os.path.join(base.ROOT, "grasshopper", "samples", "stb_analyze_rhino8.ghx")

base.GUID.update({
    "analyze_file": "b9c0d1e2-3456-4789-abcd-ef0123456789",
    "displacements": "66d7c601-fd24-4520-a478-c2095f3f23b8",
    "forces": "f9c17ef0-3886-4142-9beb-a583438489ec",
})

# The path differs on every computer, so the sample ships with a placeholder.
DAT_PLACEHOLDER = "<full path of a .dat file>"


class Panel(Note):
    """A panel that is wired: it feeds its text to a component, or shows an output."""

    def __init__(self, doc, nick, text, x, y, w, h, colour="255;255;250;90"):
        Note.__init__(self, doc, text, x, y, w, h, colour)
        self.nick = nick
        self.sources = []

    def write(self, parent):
        Note.write(self, parent)
        container = parent[-1].find("chunks/chunk[@name='Container']")
        items = container.find("items")
        items.find("item[@name='NickName']").text = self.nick
        count = items.find("item[@name='SourceCount']")
        count.text = str(len(self.sources))
        position = list(items).index(count)
        for k, source in enumerate(self.sources):
            base.g(items, "Source", source, index=k)
            items.insert(position + k, items[-1])
            del items[-1]


def build():
    doc = base.Doc()
    col = [0, 320, 620, 900]

    Note(doc,
         "STB sample: analyze an existing .dat file and look at the results\n"
         "\n"
         "1. Replace the text of the 'DAT Path' panel with the full path of a .dat file.\n"
         "   Sample models are in the 'data' and 'examples' folders of the Structural Toolbox\n"
         "   install folder, for example data/building_2f_x1y2.dat.\n"
         "   (Windows: Shift + right-click the file > Copy as path, without the quotes.\n"
         "    Mac: right-click the file while holding Option > Copy as Pathname.)\n"
         "2. Turn 'Run' on. 'Summary' shows whether the analysis succeeded.\n"
         "3. 'LC' picks the load case of the displacements, forces and deformed shape.\n"
         "   'STB LC' lists the load cases of the file.\n"
         "\n"
         "Python Exe and Repo Root stay empty: the installed Structural Toolbox is found automatically.",
         col[0] - 20, -260, 620, 210)

    dat = Panel(doc, "DAT Path", DAT_PLACEHOLDER, col[0], 0, 260, 60)
    run = Toggle(doc, "Run", col[0], 90, False)
    lc = Slider(doc, "LC", col[0], 150, 0, 0, 10, integer=True)

    analyze = Component(doc, "analyze_file", "STb Analyze from file", "STb Analyze File", col[1], 0, [
        Param("DAT Path", "DAT"),
        Param("Python Exe", "Py", "", "str"),
        Param("Repo Root", "Root", "", "str", optional=True),
        Param("Run", "Run"),
        Param("Out Path", "Out", "", "str"),
        Param("Load Case", "LC", -1, "int"),
    ], [
        ("Success", "S"), ("Exit Code", "Code"), ("Out Path", "Out"), ("Stdout", "Stdout"),
        ("Stderr", "Stderr"), ("Summary", "Summary"), ("Results", "R"), ("STb Model", "STb Model"),
    ])
    wire(analyze.i("DAT Path"), dat)
    wire(analyze.i("Run"), run)
    model = analyze.o("STb Model")

    summary = Panel(doc, "Summary", "", col[1], 190, 260, 70, colour="255;210;235;245")
    wire(summary, analyze.o("Summary"))

    cases = Component(doc, "cases", "STB Load Cases", "STB LC", col[2], 0, [
        Param("STb Model", "STb Model"),
    ], [("Load Cases", "LC")])
    displacements = Component(doc, "displacements", "STB Displacements", "STB Disp", col[2], 60, [
        Param("STb Model", "STb Model"),
        Param("Load Case", "LC"),
    ], [("Load Case", "LC"), ("Node ID", "N"), ("Translation", "U"), ("Rotation", "Rot"),
        ("Initial Points", "Pi")])
    forces = Component(doc, "forces", "STB Forces", "STB Forces", col[2], 190, [
        Param("STb Model", "STb Model"),
        Param("Load Case", "LC"),
        Param("Name", "Name", optional=True),
        Param("t", "t", 0.5, "num", optional=True),
    ], [("Element ID", "E"), ("N", "N"), ("Vy", "Vy"), ("Vz", "Vz"), ("Mx", "Mx"), ("My", "My"),
        ("Mz", "Mz")])
    deformed = Component(doc, "deformed", "STB Deformed Shape", "STB Def", col[2], 360, [
        Param("STb Model", "STb Model"),
        Param("Load Case", "LC"),
        Param("Legend", "Legend", True, "bool"),
    ], [("Initial Points", "Pi"), ("Deformed Points", "Pd"), ("Deformed Lines", "Ld"), ("Node IDs", "N"),
        ("Deformed Curves", "Cd")],
        extra=[("num", "Scale", 200.0), ("num", "ScaleMinimum", 0.0), ("num", "ScaleMaximum", 1000.0)])

    wire(cases.i("STb Model"), model)
    for comp in (displacements, forces, deformed):
        wire(comp.i("STb Model"), model)
        wire(comp.i("Load Case"), lc)

    case_list = Panel(doc, "Load cases", "", col[3], 0, 160, 50, colour="255;210;235;245")
    wire(case_list, cases.o("Load Cases"))

    Note(doc,
         "The deformed shape is previewed in the Rhino viewport (scale: drag the slider\n"
         "on STB Def). Connect panels to STB Disp and STB Forces to read the values.",
         col[2] - 20, 500, 420, 60, colour="255;210;235;245")
    return doc


if __name__ == "__main__":
    base.write(build(), OUT, description="Analyze an existing .dat file and look at the results")
