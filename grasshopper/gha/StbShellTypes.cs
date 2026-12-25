using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using Rhino.Geometry;

namespace StbGrasshopper
{
    /// <summary>
    /// A surface modelled with shell elements: one SHEL record per mesh face,
    /// all with one plate section (PSEC, isotropic material from MATE).
    /// </summary>
    public sealed class StbShellModel
    {
        public string Name { get; set; } = "SHELL";
        public Mesh Mesh { get; set; }
        public StbMaterialModel Material { get; set; }

        /// <summary>Plate thickness in mm.</summary>
        public double Thickness { get; set; } = 150.0;

        /// <summary>Angle of the section x axis from the projected global X axis, in degrees.</summary>
        public double Theta { get; set; }

        public StbShellModel Duplicate()
        {
            return new StbShellModel
            {
                Name = Name,
                Mesh = Mesh?.DuplicateMesh(),
                Material = Material?.Duplicate(),
                Thickness = Thickness,
                Theta = Theta,
            };
        }

        public bool SameSection(StbShellModel other, double tolerance)
        {
            return other != null
                && string.Equals(Name, other.Name, StringComparison.Ordinal)
                && Material != null
                && Material.Matches(other.Material, tolerance)
                && Math.Abs(Thickness - other.Thickness) <= tolerance
                && Math.Abs(Theta - other.Theta) <= tolerance;
        }

        public string ToPsecRecord(int id, int materialId)
        {
            // PSEC, ID, NAME, MTYPE (0 = MATE), MAT, T [mm], THETA [deg]
            return "PSEC,"
                + id.ToString(CultureInfo.InvariantCulture)
                + ","
                + StbShellRecords.CleanName(Name)
                + ",0,"
                + materialId.ToString(CultureInfo.InvariantCulture)
                + ","
                + StbRecord.Number(Thickness)
                + ","
                + StbRecord.Number(Theta);
        }

        public override string ToString()
        {
            var faces = Mesh?.Faces.Count ?? 0;
            return Name + " (shell, t=" + StbRecord.Number(Thickness) + " mm, " + faces + " faces)";
        }
    }

    internal static class StbShellRecords
    {
        // Indices 0-7: SFRC columns; 8-13: SSTR of the top face; 14-19: SSTR of the bottom face.
        public static readonly string[] ComponentNames =
        {
            "NX", "NY", "NXY", "MX", "MY", "MXY", "QX", "QY",
            "SX top", "SY top", "TXY top", "S1 top", "S2 top", "von Mises top",
            "SX bottom", "SY bottom", "TXY bottom", "S1 bottom", "S2 bottom", "von Mises bottom",
        };

        public static string ComponentUnit(int index)
        {
            if (index < 3 || index == 6 || index == 7)
            {
                return "kN/m";
            }

            return index < 6 ? "kNm/m" : "N/mm2";
        }

        public static string CleanName(string name)
        {
            var text = string.IsNullOrWhiteSpace(name) ? "SHELL" : name.Trim();
            return text.Replace(",", " ").Replace("#", " ");
        }

        public static string SlodRecord(int loadCase, int target, int? id, int direction, double pressure)
        {
            // SLOD, LC, TRGT (1 = PSEC id, 2 = all), ID, DIR, P [kN/m2]
            return "SLOD,"
                + loadCase.ToString(CultureInfo.InvariantCulture)
                + ","
                + target.ToString(CultureInfo.InvariantCulture)
                + ","
                + (id.HasValue ? id.Value.ToString(CultureInfo.InvariantCulture) : string.Empty)
                + ","
                + direction.ToString(CultureInfo.InvariantCulture)
                + ","
                + StbRecord.Number(pressure);
        }
    }

    /// <summary>SHEL record of a .dat file: three or four node ids.</summary>
    public sealed class StbShellGeometry
    {
        public int ShellId { get; set; }
        public int PlateSectionId { get; set; }
        public List<int> NodeIds { get; } = new List<int>();
    }

    /// <summary>SFRC row: stress resultants at the element centre, local axes (kN/m, kNm/m).</summary>
    public sealed class ShellForce
    {
        public int LoadCase { get; set; }
        public int ShellId { get; set; }

        /// <summary>NX, NY, NXY, MX, MY, MXY, QX, QY.</summary>
        public double[] Values { get; set; } = new double[8];
    }

    /// <summary>SSTR row: stresses on one face (N/mm2).</summary>
    public sealed class ShellStress
    {
        public int LoadCase { get; set; }
        public int ShellId { get; set; }

        /// <summary>1 = top (+z), -1 = bottom.</summary>
        public int Face { get; set; }

        /// <summary>SX, SY, TXY, S1, S2, VM, TXZ, TYZ.</summary>
        public double[] Values { get; set; } = new double[8];
    }

    public sealed class StbShellGoo : GH_Goo<StbShellModel>
    {
        public StbShellGoo()
        {
        }

        public StbShellGoo(StbShellModel shell)
        {
            Value = shell;
        }

        public override bool IsValid => Value?.Mesh != null && Value.Mesh.Faces.Count > 0 && Value.Material != null;

        public override string TypeName => "STB Shell";

        public override string TypeDescription => "STB shell surface (mesh of shell elements)";

        public override IGH_Goo Duplicate()
        {
            return new StbShellGoo(Value?.Duplicate());
        }

        public override string ToString()
        {
            return Value?.ToString() ?? "Null STB Shell";
        }

        public override bool CastFrom(object source)
        {
            if (source is StbShellModel shell)
            {
                Value = shell;
                return true;
            }

            if (source is StbShellGoo goo)
            {
                Value = goo.Value?.Duplicate();
                return Value != null;
            }

            return false;
        }
    }

    public sealed class StbShellParameter : GH_Param<StbShellGoo>
    {
        public StbShellParameter()
            : base("STb Shell", "Shell", "STB shell surface", StbCategories.Tab, StbCategories.Param, GH_ParamAccess.item)
        {
        }

        public override Guid ComponentGuid => new Guid("7a3e9c15-4b6d-4e2f-9a81-0c5d2f7b6e31");

        public override GH_Exposure Exposure => GH_Exposure.hidden;

        protected override Bitmap Icon => null;
    }

    internal static class StbShellGooUtil
    {
        public static List<StbShellModel> GetShells(IGH_DataAccess da, int index)
        {
            var values = new List<StbShellModel>();
            var goos = new List<StbShellGoo>();
            if (da.GetDataList(index, goos))
            {
                foreach (var goo in goos)
                {
                    if (goo?.Value != null)
                    {
                        values.Add(goo.Value);
                    }
                }
            }

            return values;
        }
    }
}
