================================================================================
                            GRAND DATA EXPORT README
================================================================================

SOURCE:    GRAND Explorer — Global Repository for Agricultural N2O Data
           https://grandexplorer.org

THIS ARCHIVE CONTAINS:
  * README.txt             — this file
  * n2odb_data_export.csv  — your selected data, one row per measurement
  * MODELED_VALUES.md      — which sites/treatments carry modeled (estimated)
                             soil/climate covariates (see section 4)

--------------------------------------------------------------------------------
1. OVERVIEW
--------------------------------------------------------------------------------
This archive contains harmonized soil N2O emission data selected through the
GRAND Explorer interface. The data is a "flat" CSV suitable for process-based
modeling, machine learning, statistical analysis, and meta-analysis.

Each row is one measurement for one treatment on one date. A record represents
a treatment's mean flux (replicate plots are averaged), joined to its treatment,
experiment, site, and publication context.

--------------------------------------------------------------------------------
2. CITATION POLICY
--------------------------------------------------------------------------------
Using this data in a publication requires citing BOTH the GRAND database AND the
original primary sources for the rows you use.

Suggested citation for GRAND:
    Ackett, R. & Saha, D. (2026). The Global Repository for Agricultural N2O
    Data (GRAND) Explorer [Software]. Zenodo. https://doi.org/10.5281/zenodo.23426861

Every row carries its original source in the "Citation" column (and a link in
the "DOI" column where available). Please cite the primary studies accordingly.

--------------------------------------------------------------------------------
3. COLUMNS
--------------------------------------------------------------------------------
Columns appear in the CSV in the order listed below. Missing values are blank.

-- PUBLICATION --
  Publication Title            Title of the source publication
  Publication Year             Year of publication
  DOI                          Link to the source, usually its Digital Object
                               Identifier (DOI)
  Lead Author                  Lead author of the source publication
  Citation                     Full citation string for the source

-- IDENTIFIERS --
  Measurement ID               Unique ID for this observation (row)
  Treatment ID                 ID of the experimental treatment this row belongs to
  Experiment Title             Name of the experiment
  Treatment Name               Name of the treatment
  Treatment Description        Free-text description of the treatment

-- TEMPORAL --
  Date                         Measurement date (ISO 8601: YYYY-MM-DD)

-- FLUX & NITROGEN --
  N2O Flux (g N/ha/d)          Daily nitrous oxide (N2O) emission rate (grams N
                               per hectare per day)
  Nitrogen Applied (kg N/ha)   Nitrogen (N) application rate on this date
  Nitrogen Form                Form of N applied (e.g. urea, urea ammonium
                               nitrate (UAN), manure)
  Nitrogen Type                Class of N applied (e.g. synthetic, organic)
  Soil NH4 (mg/kg)             Soil ammonium (NH4+)
  Soil NO3 (mg/kg)             Soil nitrate (NO3-)

-- MICROMETEOROLOGY / SOIL STATE --
  VWC (m3/m3)                  Volumetric water content (VWC)
  WFPS (fraction)              Water-filled pore space (WFPS)
  VWC Calculated (from WFPS + BD)   VWC calculated by GRAND from the row's WFPS
                               and the treatment's bulk density (BD); see section 5
  WFPS Calculated (from VWC + BD)   WFPS calculated by GRAND from the row's VWC
                               and the treatment's bulk density (BD); see section 5
  Soil Temp (°C)               Soil temperature
  Mean Daily Air Temp (°C)     Mean daily air temperature
  Max Daily Air Temp (°C)      Maximum daily air temperature
  Min Daily Air Temp (°C)      Minimum daily air temperature
  Precipitation (mm)           Daily precipitation

-- TREATMENT / MANAGEMENT --
  Primary Crop                 Main crop in the treatment
  Secondary Crop               Secondary crop, if any
  Planted Crop                 Crop planted during this measurement period
  Management                   Management recorded at the measurement level
  Management Style             Tillage or land use of the treatment:
                               Conventional till, Reduced till (incl. strip
                               and shallow tillage), No-till, Grassland,
                               Native/Unmanaged, Bare/Fallow; blank if not
                               reported
  System                       Farming system: Conventional (managed with
                               synthetic inputs, incl. unfertilized controls
                               in conventional trials), Organic (organic
                               system, or only organic inputs with no
                               conventional management described),
                               Native/Unmanaged (native or quasi-unmanaged
                               land), or Other (e.g. urban turf, bare-soil
                               research plots)
  N Fertilized                 True if the treatment received N fertilizer
                               (mineral, manure, slurry or applied excreta)
                               during its record, False if not, blank if not
                               reported. Grazing alone does not count
  Zero-N Control               True for an unfertilized treatment with no
                               deliberate N input of its own, at the same site
                               and period as the study's fertilized treatments:
                               the same system without fertilizer, or a
                               deliberate reference (set-aside, bare/fallow,
                               native or unmanaged vegetation). Not legume
                               systems that rely on N fixation. It may differ
                               in crop from the fertilized treatments
  Flux Instrument              Measurement method (Static Chamber /
                               Automatic Chamber / Eddy Covariance)

-- SOIL PHYSICAL / CHEMICAL (treatment level) --
  Sand Content (%)             Topsoil sand content
  Silt Content (%)             Topsoil silt content
  Clay Content (%)             Topsoil clay content
  pH                           Soil pH
  Bulk Density (g/cm3)         Soil bulk density
  Soil Organic Carbon (%)      Soil organic carbon; see section 5

-- SITE --
  Site Name                    Name of the experimental site
  Site Latitude                Decimal degrees
  Site Longitude               Decimal degrees
  Country                      Country of the site (derived from coordinates)
  Continent                    Continent of the site (derived from coordinates)
  Mean Annual Precipitation (mm)   Mean annual precipitation (MAP) at the site
  Mean Annual Temperature (°C)     Mean annual temperature (MAT) at the site

--------------------------------------------------------------------------------
4. MEASURED vs MODELED DATA  (IMPORTANT)
--------------------------------------------------------------------------------
Some covariates are MODELED (gridded estimates) rather than reported by the
source study. There is NO per-cell flag in the CSV — instead, the sites and
treatments that carry estimated values are listed in the bundled file
MODELED_VALUES.md. Cross-reference it by "Site Name" / "Treatment ID".

  * Soil pH, Bulk Density, and Soil Organic Carbon may be filled from
    SoilGrids v2.0 (ISRIC, 0-30 cm depth-weighted) where the source study did
    not report them.
  * Mean Annual Precipitation / Temperature (MAP/MAT) may be filled from
    NASA POWER climatology where not reported.
  * Soil texture (Sand/Silt/Clay) is measured at most sites, but IS
    SoilGrids-filled at some. This happens two ways: (a) FULLY estimated where
    the source study reported no soil fractions, or (b) PARTIALLY — a measured
    component (e.g. clay) is kept and the remaining fractions rescaled from
    SoilGrids around it. In MODELED_VALUES.md these show up as "Sand", "Silt",
    and/or "Clay" in the "Estimated soil" column (a subset of a site's three
    fractions means only those were filled).
  * Country and Continent are derived from site coordinates (offline
    reverse-geocoding), not reported by the study.

See MODELED_VALUES.md for the exact per-site breakdown, including the legacy-row
caveat (older treatments have measured texture but SoilGrids-estimated
pH/BD/SOM).

--------------------------------------------------------------------------------
5. USAGE NOTES FOR MODELERS
--------------------------------------------------------------------------------
  * TREATMENT-AVERAGED: rows are treatment means, not raw replicate-level data.

  * ZERO vs. NULL: a measured 0 (e.g. 0 flux) is distinct from a blank/missing
    value. We preserve the author's original reporting distinction.

  * MEASUREMENT GAPS: most data comes from static chambers sampled every 1-2
    weeks. GRAND does NOT gap-fill flux values — absent dates are simply absent.

  * FIGURE-DIGITIZED VALUES: where data was published only inside a figure, it
    was digitized point-by-point and carries the small reading uncertainty
    inherent to that process.

  * CALCULATED SOIL MOISTURE: many studies report only one moisture metric.
    GRAND derives the other from it and the treatment's bulk density (BD), and
    exports it in its own column so reported and derived values stay distinct:

        porosity        = 1 - BD / 2.65
        VWC Calculated  = WFPS x porosity
        WFPS Calculated = VWC / porosity

    BD is "Bulk Density (g/cm3)" (which may itself be modeled, see section 4);
    2.65 g/cm3 is the standard mineral particle density. A calculated value is
    present only where the other metric and BD exist and 0 < porosity < 1. Like
    the reported values, it is a fraction (0-1); multiply by 100 for percent. Where a study reported
    both metrics, the reported and calculated values can differ. The Explorer's
    filters count a treatment as having VWC (or WFPS) if either the reported or
    the calculated column is present. To use one column, take the reported value
    and fall back to the calculated one, e.g. in pandas:
        df["VWC (m3/m3)"].fillna(df["VWC Calculated (from WFPS + BD)"])

  * SOM vs SOC: the "Soil Organic Carbon (%)" column is sourced from the soil
    organic matter field; treat the organic-matter/organic-carbon distinction
    with care for your application.

--------------------------------------------------------------------------------
CONTACT & SUPPORT
--------------------------------------------------------------------------------
For data corrections or technical issues, please use the Contact page on the
GRAND Explorer site (/contact).
