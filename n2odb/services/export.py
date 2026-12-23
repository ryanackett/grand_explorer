"""Column layout of GRAND's flat, model-ready CSV.

Shared by the data-cart download (views.download_zip) and the full-database archive
(manage.py export_zenodo) so both files always carry the same columns, in the same
order, under the same headers. Keys are the CSV headers documented in
static/files/README.txt; values are ORM lookups from RawMeasurementTreatment.
"""

FLAT_COLUMNS = {
    # Level 0: Up Front Info ---
    'Publication Title': 'treatmentid__ExperimentID__PubID__PubTitle',
    'Publication Year':  'treatmentid__ExperimentID__PubID__PubYear',

    # --- Level 1: The Measurement ---
    'Measurement ID':   'rawtreatmentid',
    'Treatment ID':     'treatmentid',
    'Date':             'date',
    'N2O Flux (g N/ha/d)': 'n2oflux',
    'VWC (m3/m3)':      'vwc',
    'WFPS (fraction)':  'wfps',
    # Derived by the soil_moisture_calculation command; README explains the equation.
    'VWC Calculated (from WFPS + BD)':  'vwccalculated',
    'WFPS Calculated (from VWC + BD)':  'wfpscalculated',
    'Soil Temp (°C)':   'soilt',
    'Mean Daily Air Temp (°C)':  'airt',
    'Max Daily Air Temp (°C)':   'airtmax',
    'Min Daily Air Temp (°C)':   'airtmin',
    'Precipitation (mm)':        'precip',
    'Nitrogen Applied (kg N/ha)': 'nitrogenapplied',
    'Nitrogen Form':    'nitrogenform',
    'Nitrogen Type':    'nitrogentype',
    'Soil NH4 (mg/kg)': 'soilnh4',
    'Soil NO3 (mg/kg)': 'soilno3',
    'Planted Crop':     'plantedcrop',
    'Management':       'management',

    # --- Level 2: Treatment ---
    'Treatment Name':   'treatmentid__TreatmentName',
    'Primary Crop':     'treatmentid__PrimaryCrop',
    'Secondary Crop':   'treatmentid__SecondaryCrop',
    'Management Style': 'treatmentid__Management',
    'System':           'treatmentid__System',
    'N Fertilized':     'treatmentid__NFertilized',
    'Zero-N Control':   'treatmentid__ZeroNControl',
    'Flux Instrument':  'treatmentid__FluxInstrument',
    'Silt Content (%)': 'treatmentid__SiltMean',
    'Clay Content (%)': 'treatmentid__ClayMean',
    'Sand Content (%)': 'treatmentid__SandMean',
    'pH':               'treatmentid__pHMean',
    'Bulk Density (g/cm3)': 'treatmentid__BulkDensityMean',
    'Soil Organic Carbon (%)': 'treatmentid__SOMMean',
    'Treatment Description': 'treatmentid__TreatmentDescription',

    # --- Level 3: Experiment ---
    'Experiment Title': 'treatmentid__ExperimentID__ExperimentName',

    # --- Level 4 Branch A: Site ---
    'Site Name':        'treatmentid__ExperimentID__SiteID__SiteName',
    'Site Latitude':    'treatmentid__ExperimentID__SiteID__Latitude',
    'Site Longitude':   'treatmentid__ExperimentID__SiteID__Longitude',
    'Country':          'treatmentid__ExperimentID__SiteID__Country',
    'Continent':        'treatmentid__ExperimentID__SiteID__Continent',
    'Mean Annual Precipitation (mm)': 'treatmentid__ExperimentID__SiteID__MAP',
    'Mean Annual Temperature (°C)':   'treatmentid__ExperimentID__SiteID__MAT',

    # --- Level 5 Branch B: Publication ---
    'DOI':               'treatmentid__ExperimentID__PubID__Link',
    'Lead Author':       'treatmentid__ExperimentID__PubID__LeadAuthor',
    'Citation':          'treatmentid__ExperimentID__PubID__Citation'
}
