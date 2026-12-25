using System;
using System.Collections.Generic;
using System.Drawing;
using Grasshopper.Kernel;
using Rhino.Geometry;

namespace StbGrasshopper
{
    public sealed class StbShellComponent : GH_Component
    {
        public StbShellComponent()
            : base(
                "STb Shell",
                "STb Shell",
                "Create STb shell elements from a mesh: each face (triangle or quad) becomes one SHEL element. "
                + "The mesh is used as it is, so mesh it first (e.g. QuadRemesh) and make the mesh vertices meet the frame nodes.",
                StbCategories.Tab,
                StbCategories.Element)
        {
        }

        public override Guid ComponentGuid => new Guid("3f8b2c64-9d1a-4c7e-b5f0-6a2e8d4c1b97");

        protected override Bitmap Icon => StbIcons.Shell;

        protected override void RegisterInputParams(GH_InputParamManager pManager)
        {
            pManager.AddTextParameter("Name", "Name", "Shell name. Shell loads refer to it.", GH_ParamAccess.item, "SHELL");
            pManager.AddMeshParameter("Mesh", "M", "Mesh in meters. Faces are the shell elements; the face normal is the local z axis (top side).", GH_ParamAccess.item);
            pManager.AddParameter(new StbMaterialParameter(), "STb Mat", "Mat", "Isotropic material. Poisson's ratio is E / 2G - 1 and must be between 0 and 0.5.", GH_ParamAccess.item);
            pManager.AddNumberParameter("Thickness", "T", "Plate thickness in mm.", GH_ParamAccess.item, 150.0);
            pManager.AddNumberParameter("Theta", "Theta", "Angle in degrees of the section x axis from the global X axis projected on the element.", GH_ParamAccess.item, 0.0);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager pManager)
        {
            pManager.AddParameter(new StbShellParameter(), "STb Shell", "Shell", "STB shell object.", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess da)
        {
            string name = "SHELL";
            Mesh mesh = null;
            double thickness = 150.0, theta = 0.0;
            da.GetData(0, ref name);
            if (!da.GetData(1, ref mesh) || mesh == null) return;
            if (!StbModelGooUtil.TryGetMaterial(da, 2, out var material)) return;
            da.GetData(3, ref thickness);
            da.GetData(4, ref theta);

            if (!mesh.IsValid || mesh.Faces.Count == 0)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "The mesh is invalid or has no faces.");
                return;
            }

            if (thickness <= 0.0)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Thickness must be positive.");
                return;
            }

            if (material.G > 0.0)
            {
                var nu = material.E / (2.0 * material.G) - 1.0;
                if (nu < 0.0 || nu > 0.5)
                {
                    AddRuntimeMessage(
                        GH_RuntimeMessageLevel.Error,
                        "E / 2G - 1 = " + StbRecord.Number(Math.Round(nu, 4)) + " is not a Poisson's ratio between 0 and 0.5. "
                        + "An isotropic plate needs a consistent E and G (timber needs an orthotropic PMAT section written in the .dat file).");
                    return;
                }
            }

            da.SetData(0, new StbShellGoo(new StbShellModel
            {
                Name = name,
                Mesh = mesh.DuplicateMesh(),
                Material = material,
                Thickness = thickness,
                Theta = theta,
            }));
        }
    }

    public sealed class StbShellLoadComponent : GH_Component
    {
        public StbShellLoadComponent()
            : base(
                "STb Shell Load",
                "STb SLoad",
                "Create an STb surface load on shell elements (SLOD), in kN/m2.",
                StbCategories.Tab,
                StbCategories.Load)
        {
        }

        public override Guid ComponentGuid => new Guid("b6d4f1a8-2e75-4a93-8c0d-9e3f5b7a2c46");

        protected override Bitmap Icon => StbIcons.ShellLoad;

        protected override void RegisterInputParams(GH_InputParamManager pManager)
        {
            pManager.AddTextParameter("Shell Names", "Names", "Names of the shells to load. Empty loads all shells.", GH_ParamAccess.list);
            pManager.AddIntegerParameter("LC", "LC", "Load case id.", GH_ParamAccess.item, 1);
            pManager.AddIntegerParameter(
                "Direction",
                "Dir",
                "0 = along the shell normal (local z). 1, 2, 3 = global X, Y, Z per surface area. 4, 5, 6 = global X, Y, Z per projected area (snow).",
                GH_ParamAccess.item,
                3);
            pManager.AddNumberParameter("Pressure", "P", "Load in kN/m2; the sign follows the axis (a floor load is Dir 3 with a negative P).", GH_ParamAccess.item, -1.0);
            Params.Input[0].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager pManager)
        {
            pManager.AddParameter(new StbLoadParameter(), "STb Load", "Ld", "STB shell surface load object.", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess da)
        {
            var names = new List<string>();
            int loadCase = 1, direction = 3;
            double pressure = -1.0;
            da.GetDataList(0, names);
            da.GetData(1, ref loadCase);
            da.GetData(2, ref direction);
            da.GetData(3, ref pressure);

            if (direction < 0 || direction > 6)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Direction must be 0 to 6.");
                return;
            }

            var load = new StbLoadModel
            {
                Kind = StbLoadKind.ShellSurface,
                LoadCase = loadCase,
                ShellDirection = direction,
                ShellPressure = pressure,
            };
            foreach (var name in names)
            {
                if (!string.IsNullOrWhiteSpace(name))
                {
                    load.ElementNames.Add(name.Trim());
                }
            }

            da.SetData(0, new StbLoadGoo(load));
        }
    }

    public sealed class StbShellResultsComponent : GH_Component
    {
        public StbShellResultsComponent()
            : base(
                "STb Shell Results",
                "STb ShellRes",
                "Stress resultants and face stresses of the shell elements at the element centres, as a colored mesh and as values.",
                StbCategories.Tab,
                StbCategories.Post)
        {
        }

        public override Guid ComponentGuid => new Guid("c9e2a7d3-5f48-4b16-a0e9-1d7c4f8b3a52");

        protected override Bitmap Icon => StbIcons.ShellResults;

        // Legend of the last solution, drawn in the Rhino viewport.
        private bool _showLegend = true;
        private bool _hasLegend;
        private string _legendTitle = string.Empty;
        private double _legendMin;
        private double _legendMax;

        protected override void BeforeSolveInstance()
        {
            _hasLegend = false;
        }

        public override void DrawViewportWires(IGH_PreviewArgs args)
        {
            base.DrawViewportWires(args);
            if (_showLegend && _hasLegend)
            {
                StbLegend.Draw(args, _legendTitle, _legendMin, _legendMax);
            }
        }

        protected override void RegisterInputParams(GH_InputParamManager pManager)
        {
            pManager.AddParameter(new StbModelParameter(), "STb Model", "STb Model", "STb Model containing parsed results.", GH_ParamAccess.item);
            pManager.AddIntegerParameter("Load Case", "LC", "Load case to show.", GH_ParamAccess.item, 0);
            pManager.AddIntegerParameter(
                "Component",
                "C",
                "0 NX, 1 NY, 2 NXY (kN/m), 3 MX, 4 MY, 5 MXY (kNm/m), 6 QX, 7 QY (kN/m); "
                + "8-13 top face SX, SY, TXY, S1, S2, von Mises (N/mm2); 14-19 the same on the bottom face. "
                + "Local axes: z = face normal, x = global X projected on the element (turned by Theta). M > 0 is tension on the top face.",
                GH_ParamAccess.item,
                4);
            pManager.AddNumberParameter("Scale", "S", "Scale of the displacements applied to the mesh. 0 draws the undeformed shape.", GH_ParamAccess.item, 0.0);
            pManager.AddBooleanParameter("Legend", "Legend", "Draw the color legend in the Rhino viewport.", GH_ParamAccess.item, true);
            Params.Input[4].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager pManager)
        {
            pManager.AddMeshParameter("Mesh", "M", "Shell elements colored by the value (blue = minimum, red = maximum).", GH_ParamAccess.item);
            pManager.AddIntegerParameter("Shell ID", "ID", "SHEL id for each value.", GH_ParamAccess.list);
            pManager.AddNumberParameter("Value", "V", "Value at the element centre.", GH_ParamAccess.list);
            pManager.AddPointParameter("Centre", "Pt", "Element centre (on the drawn mesh).", GH_ParamAccess.list);
            pManager.AddTextParameter("Name", "Name", "Component name and unit.", GH_ParamAccess.item);
            pManager.AddNumberParameter("Minimum", "Min", "Smallest value.", GH_ParamAccess.item);
            pManager.AddNumberParameter("Maximum", "Max", "Largest value.", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess da)
        {
            int loadCase = 0, component = 4;
            double scale = 0.0;
            if (!StbModelGooUtil.TryGetResults(da, 0, out var results)) return;
            da.GetData(1, ref loadCase);
            da.GetData(2, ref component);
            da.GetData(3, ref scale);
            _showLegend = true;
            da.GetData(4, ref _showLegend);

            if (component < 0 || component >= StbShellRecords.ComponentNames.Length)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Component must be 0 to " + (StbShellRecords.ComponentNames.Length - 1) + ".");
                return;
            }

            if (results.Shells.Count == 0)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "The model has no shell elements.");
                return;
            }

            var values = new Dictionary<int, double>();
            if (component < 8)
            {
                foreach (var row in results.ShellForces)
                {
                    if (row.LoadCase == loadCase)
                    {
                        values[row.ShellId] = row.Values[component];
                    }
                }
            }
            else
            {
                var face = component < 14 ? 1 : -1;
                var column = component < 14 ? component - 8 : component - 14;
                foreach (var row in results.ShellStresses)
                {
                    if (row.LoadCase == loadCase && row.Face == face)
                    {
                        values[row.ShellId] = row.Values[column];
                    }
                }
            }

            if (values.Count == 0)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "No shell results found for load case " + loadCase + ".");
                return;
            }

            var points = new Dictionary<int, Point3d>();
            foreach (var node in results.Nodes)
            {
                points[node.NodeId] = node.Point;
            }

            if (Math.Abs(scale) > 0.0)
            {
                foreach (var row in results.Displacements)
                {
                    if (row.LoadCase == loadCase && points.TryGetValue(row.NodeId, out var p))
                    {
                        points[row.NodeId] = p + scale * new Vector3d(row.X, row.Y, row.Z);
                    }
                }
            }

            var min = double.MaxValue;
            var max = double.MinValue;
            foreach (var v in values.Values)
            {
                min = Math.Min(min, v);
                max = Math.Max(max, v);
            }

            var span = max - min;
            var mesh = new Mesh();
            var ids = new List<int>();
            var list = new List<double>();
            var centres = new List<Point3d>();
            var skipped = 0;

            foreach (var shell in results.Shells)
            {
                if (!values.TryGetValue(shell.ShellId, out var value))
                {
                    skipped++;
                    continue;
                }

                var corners = new List<Point3d>();
                foreach (var nodeId in shell.NodeIds)
                {
                    if (points.TryGetValue(nodeId, out var p))
                    {
                        corners.Add(p);
                    }
                }

                if (corners.Count != shell.NodeIds.Count || corners.Count < 3)
                {
                    skipped++;
                    continue;
                }

                // Each face gets its own vertices, so the color is constant over the element.
                var color = StbLegend.ColorFor(span > 0.0 ? (value - min) / span : 0.5);
                var first = mesh.Vertices.Count;
                var centre = Point3d.Origin;
                foreach (var p in corners)
                {
                    mesh.Vertices.Add(p);
                    mesh.VertexColors.Add(color);
                    centre += p;
                }

                if (corners.Count == 4)
                {
                    mesh.Faces.AddFace(first, first + 1, first + 2, first + 3);
                }
                else
                {
                    mesh.Faces.AddFace(first, first + 1, first + 2);
                }

                ids.Add(shell.ShellId);
                list.Add(value);
                centres.Add(centre / corners.Count);
            }

            if (skipped > 0)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, skipped + " shell element(s) have no result or no node coordinates and are not drawn.");
            }

            mesh.Normals.ComputeNormals();
            da.SetData(0, mesh);
            da.SetDataList(1, ids);
            da.SetDataList(2, list);
            da.SetDataList(3, centres);
            da.SetData(4, StbShellRecords.ComponentNames[component] + " (" + StbShellRecords.ComponentUnit(component) + ")");
            da.SetData(5, min);
            da.SetData(6, max);

            // A uniform value is drawn in the middle color; give the legend a span around it.
            _legendTitle = StbShellRecords.ComponentNames[component] + " (" + StbShellRecords.ComponentUnit(component) + ")";
            if (span > 0.0)
            {
                _legendMin = min;
                _legendMax = max;
            }
            else
            {
                var half = Math.Max(Math.Abs(min), 1.0e-9);
                _legendMin = min - half;
                _legendMax = max + half;
            }

            _hasLegend = ids.Count > 0;
        }
    }
}
