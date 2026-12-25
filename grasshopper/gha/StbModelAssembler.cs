using System;
using System.Collections.Generic;
using Rhino.Geometry;

namespace StbGrasshopper
{
    public sealed class StbAssembleResult
    {
        public string Text { get; set; } = string.Empty;
        public int UniqueNodeCount { get; set; }
        public int MergedNodeCount { get; set; }
    }

    internal static class StbModelAssembler
    {
        private const double PropertyTolerance = 1e-6;

        public static StbAssembleResult Assemble(
            IReadOnlyList<StbElementModel> elements,
            IReadOnlyList<StbLoadModel> loads,
            IReadOnlyList<StbSupportModel> supports,
            double tolerance,
            IReadOnlyList<StbShellModel> shells = null)
        {
            var result = new StbAssembleResult();
            elements = elements ?? Array.Empty<StbElementModel>();
            shells = shells ?? Array.Empty<StbShellModel>();
            if (elements.Count == 0 && shells.Count == 0)
            {
                return result;
            }

            var materials = new List<StbMaterialModel>();
            var materialIds = new Dictionary<StbMaterialModel, int>(ReferenceEqualityComparer<StbMaterialModel>.Instance);
            var sections = new List<StbSectionModel>();
            var sectionIds = new Dictionary<StbSectionModel, int>(ReferenceEqualityComparer<StbSectionModel>.Instance);

            foreach (var element in elements)
            {
                if (element?.Section == null)
                {
                    throw new InvalidOperationException("Element '" + element?.Name + "' has no section.");
                }

                if (element.Section.Material == null)
                {
                    throw new InvalidOperationException("Section '" + element.Section.Name + "' has no material.");
                }

                StbSectionDimensions.Resolve(
                    element.Section.Type,
                    element.Section.Dimensions,
                    useDefaultsWhenEmpty: false);

                AssignMaterialId(element.Section.Material, materials, materialIds);
                AssignSectionId(element.Section, sections, sectionIds, materials, materialIds);
            }

            // Plate sections: one PSEC per distinct (name, material, thickness, theta).
            var plateSections = new List<StbShellModel>();
            var plateSectionIds = new Dictionary<StbShellModel, int>(ReferenceEqualityComparer<StbShellModel>.Instance);
            foreach (var shell in shells)
            {
                if (shell?.Mesh == null || shell.Mesh.Faces.Count == 0)
                {
                    continue;
                }

                if (shell.Material == null)
                {
                    throw new InvalidOperationException("Shell '" + shell.Name + "' has no material.");
                }

                AssignMaterialId(shell.Material, materials, materialIds);
                StbShellModel same = null;
                foreach (var existing in plateSections)
                {
                    if (existing.SameSection(shell, PropertyTolerance))
                    {
                        same = existing;
                        break;
                    }
                }

                if (same == null)
                {
                    plateSections.Add(shell);
                    plateSectionIds[shell] = plateSections.Count;
                }
                else
                {
                    plateSectionIds[shell] = plateSectionIds[same];
                }
            }

            var materialRecords = new List<string>();
            foreach (var material in materials)
            {
                materialRecords.Add(material.ToMateRecord(materialIds[material]));
            }

            var sectionRecords = new List<string>();
            foreach (var section in sections)
            {
                sectionRecords.Add(section.ToSectRecord(sectionIds[section], materialIds[section.Material]));
            }

            var geometryRecords = new List<string>();
            var jointRecords = new List<string>();
            var assembledElements = new List<(int ElementId, Line Line)>();
            var nextNodeId = 1;
            var nextElemId = 1;

            foreach (var element in elements)
            {
                if (!element.Line.IsValid)
                {
                    continue;
                }

                var nodeI = nextNodeId++;
                var nodeJ = nextNodeId++;
                var elementId = nextElemId++;

                geometryRecords.Add(FormatNode(nodeI, element.Line.From));
                geometryRecords.Add(FormatNode(nodeJ, element.Line.To));
                geometryRecords.Add(
                    "ELEM,"
                    + elementId
                    + ","
                    + nodeI
                    + ","
                    + nodeJ
                    + ","
                    + sectionIds[element.Section]
                    + ","
                    + StbRecord.Number(element.Beta));
                assembledElements.Add((elementId, element.Line));
                if (element.HasJoint)
                {
                    jointRecords.Add(element.ToEjntRecord(elementId));
                }
            }

            var plateSectionRecords = new List<string>();
            foreach (var shell in plateSections)
            {
                plateSectionRecords.Add(shell.ToPsecRecord(plateSectionIds[shell], materialIds[shell.Material]));
            }

            // Shell elements: one node per topology vertex of each mesh, one SHEL per face.
            // Nodes that coincide with frame nodes or with other meshes are merged below.
            var nextShellId = 1;
            var shellFaceOwner = new Dictionary<int, string>();
            foreach (var shell in shells)
            {
                if (!plateSectionIds.TryGetValue(shell, out var psecId))
                {
                    continue;
                }

                var mesh = shell.Mesh;
                var topology = mesh.TopologyVertices;
                var vertexNode = new int[topology.Count];
                for (var i = 0; i < topology.Count; i++)
                {
                    var meshVertices = topology.MeshVertexIndices(i);
                    var point = meshVertices != null && meshVertices.Length > 0
                        ? mesh.Vertices.Point3dAt(meshVertices[0])
                        : new Point3d(topology[i]);
                    vertexNode[i] = nextNodeId++;
                    geometryRecords.Add(FormatNode(vertexNode[i], point));
                }

                foreach (var face in mesh.Faces)
                {
                    var a = vertexNode[topology.TopologyVertexIndex(face.A)];
                    var b = vertexNode[topology.TopologyVertexIndex(face.B)];
                    var c = vertexNode[topology.TopologyVertexIndex(face.C)];
                    var record = "SHEL," + nextShellId + "," + psecId + "," + a + "," + b + "," + c;
                    if (face.IsQuad)
                    {
                        record += "," + vertexNode[topology.TopologyVertexIndex(face.D)];
                    }

                    geometryRecords.Add(record);
                    shellFaceOwner[nextShellId] = shell.Name;
                    nextShellId++;
                }
            }

            var mergeResult = StbNodeMerger.MergeDuplicateNodes(geometryRecords, tolerance);
            CheckShellFaces(mergeResult.Records, shellFaceOwner);
            result.UniqueNodeCount = mergeResult.UniqueNodeCount;
            result.MergedNodeCount = mergeResult.MergedNodeCount;

            var finalRecords = new List<string>();
            finalRecords.AddRange(materialRecords);
            finalRecords.AddRange(sectionRecords);
            finalRecords.AddRange(plateSectionRecords);
            finalRecords.AddRange(mergeResult.Records);
            finalRecords.AddRange(jointRecords);

            var canonicalNodes = ExtractCanonicalNodes(mergeResult.Records);
            foreach (var support in supports ?? Array.Empty<StbSupportModel>())
            {
                var nodeId = FindNodeId(support.Point, canonicalNodes, tolerance);
                finalRecords.Add(support.ToConsRecord(nodeId));
            }

            var combinationRecords = new List<string>();
            var primaryCases = new HashSet<int>();
            var combinationCases = new HashSet<int>();
            foreach (var load in loads ?? Array.Empty<StbLoadModel>())
            {
                if (load == null)
                {
                    continue;
                }

                if (load.Kind == StbLoadKind.Combination)
                {
                    if (!combinationCases.Add(load.LoadCase))
                    {
                        throw new InvalidOperationException(
                            "Load combination LC" + load.LoadCase + " is defined more than once.");
                    }
                }
                else
                {
                    primaryCases.Add(load.LoadCase);
                }
            }

            foreach (var lc in combinationCases)
            {
                if (primaryCases.Contains(lc))
                {
                    throw new InvalidOperationException(
                        "Load combination LC" + lc + " uses the same number as a load case with loads.");
                }
            }

            foreach (var load in loads ?? Array.Empty<StbLoadModel>())
            {
                if (load?.Kind != StbLoadKind.Combination)
                {
                    continue;
                }

                foreach (var lc in load.CombinationCases)
                {
                    if (!primaryCases.Contains(lc))
                    {
                        throw new InvalidOperationException(
                            "Load combination LC" + load.LoadCase + " references LC" + lc + ", which has no loads.");
                    }
                }
            }

            foreach (var load in loads ?? Array.Empty<StbLoadModel>())
            {
                if (load == null)
                {
                    continue;
                }

                switch (load.Kind)
                {
                    case StbLoadKind.Gravity:
                        finalRecords.Add(load.ToGlodRecord());
                        break;

                    case StbLoadKind.Combination:
                        combinationRecords.Add(load.ToLcmbRecord());
                        break;

                    case StbLoadKind.Line:
                        var lineMatch = FindElement(load.ElementLine, assembledElements, tolerance);
                        if (lineMatch.Reversed && !load.IsGlobal)
                        {
                            throw new InvalidOperationException(
                                "A local-coordinate line load references an element with reversed orientation.");
                        }

                        finalRecords.Add(load.ToElodRecord(lineMatch.ElementId, lineMatch.Reversed));
                        break;

                    case StbLoadKind.ElementPoint:
                        var pointMatch = FindElement(load.ElementLine, assembledElements, tolerance);
                        if (pointMatch.Reversed && !load.IsGlobal)
                        {
                            throw new InvalidOperationException(
                                "A local-coordinate element point load references an element with reversed orientation.");
                        }

                        finalRecords.Add(load.ToEpldRecord(pointMatch.ElementId, pointMatch.Reversed));
                        break;

                    case StbLoadKind.Area:
                        if (!FormsClosedLoop(load.BoundaryLines, tolerance))
                        {
                            throw new InvalidOperationException(
                                "Area-load boundary elements do not form a single closed loop.");
                        }

                        var boundaryIds = new List<int>();
                        foreach (var boundaryLine in load.BoundaryLines)
                        {
                            var boundaryMatch = FindElement(boundaryLine, assembledElements, tolerance);
                            if (boundaryIds.Contains(boundaryMatch.ElementId))
                            {
                                throw new InvalidOperationException(
                                    "Area-load boundary contains the same element more than once.");
                            }

                            boundaryIds.Add(boundaryMatch.ElementId);
                        }

                        finalRecords.Add(load.ToAlodRecord(boundaryIds));
                        break;

                    case StbLoadKind.ShellSurface:
                        if (plateSections.Count == 0)
                        {
                            throw new InvalidOperationException(
                                "Shell load LC" + load.LoadCase + " needs at least one STb Shell.");
                        }

                        if (load.ElementNames.Count == 0)
                        {
                            finalRecords.Add(StbShellRecords.SlodRecord(load.LoadCase, 2, null, load.ShellDirection, load.ShellPressure));
                            break;
                        }

                        var loadedSections = new List<int>();
                        foreach (var shellName in load.ElementNames)
                        {
                            var found = false;
                            foreach (var shell in plateSections)
                            {
                                if (!string.Equals(shell.Name, shellName, StringComparison.Ordinal))
                                {
                                    continue;
                                }

                                found = true;
                                var id = plateSectionIds[shell];
                                if (!loadedSections.Contains(id))
                                {
                                    loadedSections.Add(id);
                                    finalRecords.Add(StbShellRecords.SlodRecord(load.LoadCase, 1, id, load.ShellDirection, load.ShellPressure));
                                }
                            }

                            if (!found)
                            {
                                throw new InvalidOperationException(
                                    "Shell load LC" + load.LoadCase + " names shell '" + shellName + "', which is not connected.");
                            }
                        }

                        break;

                    case StbLoadKind.MeshArea:
                        throw new InvalidOperationException(
                            "Area load from mesh LC" + load.LoadCase + " must be split into panels with StbMeshAreaLoads first.");

                    default:
                        var nodeId = FindNodeId(load.Point, canonicalNodes, tolerance);
                        finalRecords.Add(load.ToPlodRecord(nodeId));
                        break;
                }
            }

            finalRecords.AddRange(combinationRecords);
            result.Text = string.Join(Environment.NewLine, finalRecords) + Environment.NewLine;
            return result;
        }

        private static void CheckShellFaces(IReadOnlyList<string> records, IReadOnlyDictionary<int, string> owners)
        {
            foreach (var record in records)
            {
                if (!record.StartsWith("SHEL,", StringComparison.Ordinal))
                {
                    continue;
                }

                var parts = record.Split(',');
                var seen = new HashSet<string>();
                for (var i = 3; i < parts.Length; i++)
                {
                    var field = parts[i].Trim();
                    if (field.Length > 0 && !seen.Add(field))
                    {
                        int.TryParse(parts[1].Trim(), out var shellId);
                        owners.TryGetValue(shellId, out var name);
                        throw new InvalidOperationException(
                            "Shell '" + name + "' has a mesh face whose corners coincide within the tolerance. "
                            + "Remove degenerate faces (or lower the document tolerance).");
                    }
                }
            }
        }

        private static void AssignMaterialId(
            StbMaterialModel material,
            List<StbMaterialModel> materials,
            Dictionary<StbMaterialModel, int> materialIds)
        {
            foreach (var existing in materials)
            {
                if (existing.Matches(material, PropertyTolerance))
                {
                    materialIds[material] = materialIds[existing];
                    return;
                }
            }

            var id = materials.Count + 1;
            materials.Add(material);
            materialIds[material] = id;
        }

        private static void AssignSectionId(
            StbSectionModel section,
            List<StbSectionModel> sections,
            Dictionary<StbSectionModel, int> sectionIds,
            List<StbMaterialModel> materials,
            Dictionary<StbMaterialModel, int> materialIds)
        {
            foreach (var existing in sections)
            {
                if (existing.Matches(section, PropertyTolerance))
                {
                    sectionIds[section] = sectionIds[existing];
                    return;
                }
            }

            var id = sections.Count + 1;
            sections.Add(section);
            sectionIds[section] = id;
        }

        private static List<(int NodeId, Point3d Point)> ExtractCanonicalNodes(IReadOnlyList<string> records)
        {
            var nodes = new List<(int NodeId, Point3d Point)>();
            foreach (var rawLine in records)
            {
                if (string.IsNullOrWhiteSpace(rawLine))
                {
                    continue;
                }

                var parts = rawLine.Trim().Split(',');
                if (parts.Length < 5 || parts[0].Trim() != "NODE")
                {
                    continue;
                }

                if (int.TryParse(parts[1].Trim(), out var nodeId)
                    && double.TryParse(parts[2].Trim(), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var x)
                    && double.TryParse(parts[3].Trim(), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var y)
                    && double.TryParse(parts[4].Trim().TrimEnd('*').Trim(), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var z))
                {
                    nodes.Add((nodeId, new Point3d(x, y, z)));
                }
            }

            return nodes;
        }

        private static int FindNodeId(Point3d point, IReadOnlyList<(int NodeId, Point3d Point)> nodes, double tolerance)
        {
            for (var i = 0; i < nodes.Count; i++)
            {
                if (nodes[i].Point.DistanceTo(point) <= tolerance)
                {
                    return nodes[i].NodeId;
                }
            }

            throw new InvalidOperationException("No node found near " + point + " within tolerance " + StbRecord.Number(tolerance) + ".");
        }

        private static (int ElementId, bool Reversed) FindElement(
            Line target,
            IReadOnlyList<(int ElementId, Line Line)> elements,
            double tolerance)
        {
            if (!target.IsValid)
            {
                throw new InvalidOperationException("Load references an invalid element line.");
            }

            foreach (var element in elements)
            {
                if (element.Line.From.DistanceTo(target.From) <= tolerance
                    && element.Line.To.DistanceTo(target.To) <= tolerance)
                {
                    return (element.ElementId, false);
                }

                if (element.Line.From.DistanceTo(target.To) <= tolerance
                    && element.Line.To.DistanceTo(target.From) <= tolerance)
                {
                    return (element.ElementId, true);
                }
            }

            throw new InvalidOperationException(
                "No assembled element matches load line "
                + target
                + " within tolerance "
                + StbRecord.Number(tolerance)
                + ".");
        }

        private static bool FormsClosedLoop(IReadOnlyList<Line> lines, double tolerance)
        {
            if (lines == null || lines.Count < 3 || lines.Count > 4)
            {
                return false;
            }

            var remaining = new List<Line>(lines);
            var first = remaining[0];
            remaining.RemoveAt(0);
            var start = first.From;
            var current = first.To;

            while (remaining.Count > 0)
            {
                var nextIndex = -1;
                var nextPoint = Point3d.Unset;
                for (var i = 0; i < remaining.Count; i++)
                {
                    if (remaining[i].From.DistanceTo(current) <= tolerance)
                    {
                        nextIndex = i;
                        nextPoint = remaining[i].To;
                        break;
                    }

                    if (remaining[i].To.DistanceTo(current) <= tolerance)
                    {
                        nextIndex = i;
                        nextPoint = remaining[i].From;
                        break;
                    }
                }

                if (nextIndex < 0)
                {
                    return false;
                }

                remaining.RemoveAt(nextIndex);
                current = nextPoint;
            }

            return current.DistanceTo(start) <= tolerance;
        }

        private static string FormatNode(int nodeId, Point3d point)
        {
            return "NODE,"
                + nodeId
                + ","
                + StbRecord.Number(point.X)
                + ","
                + StbRecord.Number(point.Y)
                + ","
                + StbRecord.Number(point.Z);
        }

        private sealed class ReferenceEqualityComparer<T> : IEqualityComparer<T>
            where T : class
        {
            public static ReferenceEqualityComparer<T> Instance { get; } = new ReferenceEqualityComparer<T>();

            public bool Equals(T x, T y) => ReferenceEquals(x, y);

            public int GetHashCode(T obj) => obj == null ? 0 : System.Runtime.CompilerServices.RuntimeHelpers.GetHashCode(obj);
        }
    }
}
