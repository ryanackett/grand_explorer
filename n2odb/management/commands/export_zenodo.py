"""
Build a versioned, citable snapshot of the GRAND database for deposit on Zenodo.

Reads whichever database Django is configured for (DATABASE_URL), so run it where the
most complete copy lives (normally the local dev container) and nothing is written to
the database. Output:

    <out>/grand-db-v<version>/          the archive's contents (also zipped):
        README.md                       what the snapshot is, counts, how to cite, files
        LICENSE.txt                     CC BY 4.0 notice
        CITATION.cff                    citation metadata for the dataset
        MODELED_VALUES.md               which values are SoilGrids / NASA POWER estimates
        grand_flat.csv                  every flux row joined to its context (same
                                        columns as the Explorer's data-cart download)
        tables/<Table>.csv              the relational tables, one CSV each
        DATA_DICTIONARY.csv             every column of every file: description, type, unit, key
        summary.json                    counts, integrity checks, export provenance
        SHA256SUMS.txt                  checksums of all of the above
    <out>/grand-db-v<version>.zip
    <out>/zenodo_metadata.json          deposit metadata, read by `manage.py zenodo_draft`

    manage.py export_zenodo --release 1.0.0
    manage.py export_zenodo --release 1.0.0 --out ~/grand_zenodo --date 2026-12-07

Only the scientific tables are exported. Accounts, download logs and the upload
workbench's staging tables are never included, and two Publication fields are
withheld (see WITHHELD_FIELDS).
"""

import csv
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, models, transaction

from n2odb.models import (
    Experiment, Publication, RawMeasurementTreatment, Site, Treatment,
)
from n2odb.services.export import FLAT_COLUMNS

# Parent tables first, so a reader loading them in order never meets a dangling key.
# Replication and RawMeasurement (replicate level) are vestigial and left out.
TABLES = [Publication, Site, Experiment, Treatment, RawMeasurementTreatment]

# Fields kept out of the public archive, with the reason printed in the README.
WITHHELD_FIELDS = {
    ('Publication', 'Abstract'): 'publisher-copyrighted abstract text; follow the DOI link',
    ('Publication', 'Contributor'): 'internal account handle of the workbench contributor',
}

SOFTWARE_DOI = '10.5281/zenodo.23426861'
SITE_URL = 'https://grandexplorer.org'
CREATORS = [
    {'family': 'Ackett', 'given': 'Ryan', 'orcid': '0009-0008-6446-2614',
     'affiliation': 'Biosystems Engineering and Soil Science, University of Tennessee, Knoxville; '
                    'National Agricultural Library, United States Department of Agriculture'},
    {'family': 'Saha', 'given': 'Debasish', 'orcid': '0000-0001-9425-675X',
     'affiliation': 'Biosystems Engineering and Soil Science, University of Tennessee, Knoxville'},
]
KEYWORDS = ['nitrous oxide', 'N2O', 'soil greenhouse gas fluxes', 'agriculture',
            'nitrogen fertilizer', 'database', 'data synthesis', 'GRACEnet']


# Automated hot-moment detectors that nothing recomputes any more. HMMAD and HMMCD
# (services/hot_moments.py) and HMTruth (hand labels) are kept.
VESTIGIAL_COLUMNS = {('RawMeasurementTreatment', c) for c in (
    'MCDscores', 'MADscores', 'HMKNN', 'KNNscores', 'HMIQR', 'HMLOF', 'LOFscores',
    'HMABOD', 'ABODscores', 'HMIForest', 'IForestscores', 'HMARIMA', 'ARIMAscores',
    'HM75Percentile', 'HMHBOS', 'HBOSscores')}

# Table columns with no grand_flat.csv counterpart; the rest take the data-cart README's text.
TABLE_DESCRIPTIONS = {
    'PubID': 'Publication ID',
    'SiteID': 'Site ID',
    'ExperimentID': 'Experiment ID',
    'TreatmentID': 'Treatment ID',
    'Gracenet': 'True if the site comes from USDA-ARS GRACEnet',
    'CoverCrop': 'Cover crop(s) in the treatment, if any',
    'Harvest': '1 on a harvest date, else blank',
    'IrrigationApplied': 'Irrigation applied on this date (mm)',
    'DOY': 'Day of year of Date',
    'FluxStandardError': 'Standard error of the N2O flux, where the source reports it (g N/ha/d)',
    'FluxConfidenceInt': 'Confidence interval of the N2O flux, where the source reports it (g N/ha/d)',
    'HMTruth': 'Hot moment, labelled by hand (True/False; blank if not labelled)',
    'HMMAD': 'Hot moment flagged automatically by median absolute deviation, per treatment',
    'HMMCD': 'Hot moment flagged automatically by minimum covariance determinant, per treatment',
}
# Units the column header doesn't carry (keyed by table column or flat-CSV header).
UNITS = {
    'IrrigationApplied': 'mm', 'FluxStandardError': 'g N/ha/d', 'FluxConfidenceInt': 'g N/ha/d',
    'VWC Calculated (from WFPS + BD)': 'm3/m3', 'WFPS Calculated (from VWC + BD)': 'fraction',
}
TILLAGE_DESCRIPTIONS = {
    'Treatment': 'Tillage implement or practice used in the treatment',
    'RawMeasurementTreatment': '1 on a tillage date, else blank',
}


def _flat_descriptions(cart_readme):
    """{flat-CSV header: description} from section 3 of the data-cart README."""
    section = cart_readme[cart_readme.index('3. COLUMNS'):cart_readme.index('4. MEASURED')]
    out, last = {}, None
    for line in section.splitlines():
        if line.startswith('  ') and not line.startswith('  --') and line.strip():
            if line.startswith(' ' * 20) and last:  # continuation of the previous entry
                out[last] += ' ' + line.strip()
                continue
            parts = re.split(r'\s{2,}', line.strip(), maxsplit=1)
            if len(parts) == 2:
                last = parts[0]
                out[last] = parts[1]
    return out


def _column_name(field):
    return field.db_column or field.column


def _export_fields(model):
    """Concrete columns of a model, in declaration order, minus withheld ones."""
    return [f for f in model._meta.concrete_fields
            if (model._meta.db_table, _column_name(f)) not in WITHHELD_FIELDS.keys() | VESTIGIAL_COLUMNS]


def _cell(value):
    if value is None:
        return ''
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return value


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _git_commit():
    try:
        out = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=settings.BASE_DIR,
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _flat_header_for(model, column):
    """The flat-CSV header that carries this table column, if any (for the dictionary)."""
    prefix = {
        'RawMeasurementTreatment': '',
        'Treatment': 'treatmentid__',
        'Experiment': 'treatmentid__ExperimentID__',
        'Site': 'treatmentid__ExperimentID__SiteID__',
        'Publication': 'treatmentid__ExperimentID__PubID__',
    }.get(model._meta.db_table)
    if prefix is None:
        return ''
    names = {_column_name(f): f.name for f in model._meta.concrete_fields}
    lookup = prefix + names[column]
    for header, path in FLAT_COLUMNS.items():
        if path == lookup:
            return header
    return ''


def _unit(header):
    if header in UNITS:
        return UNITS[header]
    if '(' in header and header.endswith(')'):
        return header[header.rindex('(') + 1:-1]
    return ''


class Command(BaseCommand):
    help = 'Export a versioned, Zenodo-ready snapshot of the GRAND database (read-only).'

    def add_arguments(self, parser):
        parser.add_argument('--release', required=True,
                            help='Snapshot version, e.g. 1.0.0. Goes in file names and metadata.')
        parser.add_argument('--out', default='zenodo_export',
                            help='Output directory (default: ./zenodo_export).')
        parser.add_argument('--date', default=None,
                            help='Snapshot date, YYYY-MM-DD (default: today).')
        parser.add_argument('--database', default='default',
                            help='Django database alias to read (default: default).')
        parser.add_argument('--doi', default=None,
                            help='DOI of this snapshot, if already reserved on Zenodo, so the '
                                 'README and CITATION.cff can cite it.')
        parser.add_argument('--force', action='store_true',
                            help='Replace an existing export of the same version.')

    # ------------------------------------------------------------------ entry point
    def handle(self, *args, **opts):
        version = opts['release'].lstrip('v')
        self.db = opts['database']
        self.doi = (opts['doi'] or '').removeprefix('https://doi.org/') or None
        try:
            snap_date = (datetime.date.fromisoformat(opts['date']) if opts['date']
                         else datetime.date.today())
        except ValueError:
            raise CommandError('--date must be YYYY-MM-DD')

        out_root = os.path.abspath(os.path.expanduser(opts['out']))
        name = f'grand-db-v{version}'
        pkg = os.path.join(out_root, name)
        zip_path = pkg + '.zip'
        if os.path.exists(pkg) or os.path.exists(zip_path):
            if not opts['force']:
                raise CommandError(f'{pkg} already exists; pass --force to replace it.')
            shutil.rmtree(pkg, ignore_errors=True)
            if os.path.exists(zip_path):
                os.remove(zip_path)
        os.makedirs(os.path.join(pkg, 'tables'))

        self.stdout.write(f'Reading database "{self.db}" '
                          f'({connections[self.db].settings_dict.get("NAME")}) ...')

        # One transaction, so every file comes from the same state of the database even
        # if the site is taking contributions (InnoDB's default REPEATABLE READ).
        with transaction.atomic(using=self.db):
            table_rows = {m._meta.db_table: self._write_table(m, pkg) for m in TABLES}
            flat_rows = self._write_flat(pkg)
            counts = self._counts()
            checks = self._integrity_checks()

        self._write_dictionary(pkg)
        files_dir = os.path.join(settings.BASE_DIR, 'n2odb', 'static', 'files')
        shutil.copy(os.path.join(files_dir, 'MODELED_VALUES.md'), pkg)

        summary = {
            'title': 'GRAND database snapshot',
            'version': version,
            'snapshot_date': snap_date.isoformat(),
            'exported_at': datetime.datetime.now(datetime.timezone.utc)
                                   .isoformat(timespec='seconds'),
            'source_database': {'vendor': connections[self.db].vendor,
                                'name': connections[self.db].settings_dict.get('NAME')},
            'platform_code_commit': _git_commit(),
            'platform_software_doi': SOFTWARE_DOI,
            'counts': counts,
            'table_rows': table_rows,
            'flat_csv_rows': flat_rows,
            'withheld_fields': {f'{t}.{c}': why for (t, c), why in WITHHELD_FIELDS.items()},
            'integrity_checks': checks,
        }
        with open(os.path.join(pkg, 'summary.json'), 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2)
            f.write('\n')

        self._write_text_files(pkg, version, snap_date, counts, table_rows, flat_rows)
        self._write_checksums(pkg)
        self._zip(pkg, zip_path)
        with open(os.path.join(out_root, 'zenodo_metadata.json'), 'w', encoding='utf-8') as f:
            json.dump(self._zenodo_metadata(version, snap_date, counts), f, indent=2,
                      ensure_ascii=False)
            f.write('\n')

        self._report(out_root, zip_path, counts, table_rows, checks)

    # ------------------------------------------------------------------ data files
    def _write_table(self, model, pkg):
        fields = _export_fields(model)
        qs = (model.objects.using(self.db).order_by('pk')
              .values_list(*[f.attname for f in fields]))
        n = 0
        path = os.path.join(pkg, 'tables', f'{model._meta.db_table}.csv')
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow([_column_name(fl) for fl in fields])
            for row in qs.iterator(chunk_size=5000):
                w.writerow([_cell(v) for v in row])
                n += 1
        if n == 0:  # an unused table (e.g. replicate-level rows) is left out, not shipped empty
            os.remove(path)
        return n

    def _write_flat(self, pkg):
        qs = (RawMeasurementTreatment.objects.using(self.db)
              .order_by('treatmentid', 'date', 'pk')
              .values_list(*FLAT_COLUMNS.values()))
        n = 0
        with open(os.path.join(pkg, 'grand_flat.csv'), 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(FLAT_COLUMNS.keys())
            for row in qs.iterator(chunk_size=5000):
                w.writerow([_cell(v) for v in row])
                n += 1
        return n

    def _write_dictionary(self, pkg):
        files_dir = os.path.join(settings.BASE_DIR, 'n2odb', 'static', 'files')
        with open(os.path.join(files_dir, 'README.txt'), encoding='utf-8') as f:
            flat_desc = _flat_descriptions(f.read())
        rows = []
        for model in TABLES:
            for f in _export_fields(model):
                col = _column_name(f)
                header = _flat_header_for(model, col)
                ref = ''
                if isinstance(f, models.ForeignKey):
                    target = f.related_model
                    ref = f'{target._meta.db_table}.{_column_name(target._meta.pk)}'
                table = model._meta.db_table
                desc = (TILLAGE_DESCRIPTIONS[table] if col == 'Tillage'
                        else flat_desc.get(header) or TABLE_DESCRIPTIONS.get(col, ''))
                rows.append({
                    'file': f'tables/{table}.csv',
                    'column': col,
                    'description': desc,
                    'type': f.get_internal_type(),
                    'max_length': f.max_length or '',
                    'nullable': f.null,
                    'primary_key': f.primary_key,
                    'references': ref,
                    'unit': UNITS.get(col) or _unit(header),
                    'flat_csv_column': header,
                })
        for header, lookup in FLAT_COLUMNS.items():
            rows.append({'file': 'grand_flat.csv', 'column': header,
                         'description': flat_desc.get(header, ''), 'type': '',
                         'max_length': '', 'nullable': '', 'primary_key': '',
                         'references': lookup.replace('__', '.'), 'unit': _unit(header),
                         'flat_csv_column': header})
        with open(os.path.join(pkg, 'DATA_DICTIONARY.csv'), 'w', newline='',
                  encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    # ------------------------------------------------------------------ checks
    def _counts(self):
        rmt = RawMeasurementTreatment.objects.using(self.db)
        flux = rmt.filter(n2oflux__isnull=False)
        return {
            'sites': flux.values('treatmentid__ExperimentID__SiteID').distinct().count(),
            'publications': flux.values('treatmentid__ExperimentID__PubID').distinct().count(),
            'experiments': flux.values('treatmentid__ExperimentID').distinct().count(),
            'treatments': flux.values('treatmentid').distinct().count(),
            'daily_flux_measurements': flux.count(),
            'first_flux_date': _cell(flux.order_by('date').values_list('date', flat=True).first()),
            'last_flux_date': _cell(flux.order_by('-date').values_list('date', flat=True).first()),
            'latest_publication_year': Publication.objects.using(self.db)
                .filter(experiment__treatment__measurements__n2oflux__isnull=False)
                .order_by('-PubYear').values_list('PubYear', flat=True).first(),
        }

    def _integrity_checks(self):
        db = self.db
        trt_ids = set(Treatment.objects.using(db).values_list('pk', flat=True))
        exp_ids = set(Experiment.objects.using(db).values_list('pk', flat=True))
        site_ids = set(Site.objects.using(db).values_list('pk', flat=True))
        pub_ids = set(Publication.objects.using(db).values_list('pk', flat=True))

        def ids(qs, field):
            return set(qs.values_list(field, flat=True))

        rmt = RawMeasurementTreatment.objects.using(db)
        exps = Experiment.objects.using(db)
        dup = (rmt.values('treatmentid', 'date')
               .annotate(n=models.Count('pk')).filter(n__gt=1).count())
        checks = {
            # Dangling keys: must be zero for the tables to join cleanly.
            'measurements_with_missing_treatment': len(ids(rmt, 'treatmentid') - trt_ids),
            'treatments_with_missing_experiment':
                len(ids(Treatment.objects.using(db), 'ExperimentID') - exp_ids),
            'experiments_with_missing_site': len(ids(exps, 'SiteID') - site_ids),
            'experiments_with_missing_publication': len(ids(exps, 'PubID') - pub_ids),
            # Worth a look, but not necessarily wrong.
            'treatments_without_flux': len(trt_ids - ids(rmt.filter(n2oflux__isnull=False),
                                                           'treatmentid')),
            'measurement_rows_without_flux': rmt.filter(n2oflux__isnull=True).count(),
            'treatment_dates_with_more_than_one_row': dup,
            'negative_flux_rows': rmt.filter(n2oflux__lt=0).count(),
            'sites_without_coordinates':
                Site.objects.using(db).filter(models.Q(Latitude=0, Longitude=0)).count(),
            'publications_without_citation': Publication.objects.using(db)
                .filter(models.Q(Citation__isnull=True) | models.Q(Citation='')).count(),
        }
        return checks

    # ------------------------------------------------------------------ docs
    def _citation(self, version, snap_date):
        authors = ', '.join(f"{c['family']}, {c['given'][0]}." for c in CREATORS[:-1])
        last = CREATORS[-1]
        authors += f" & {last['family']}, {last['given'][0]}."
        return (f'{authors} ({snap_date.year}). GRAND: Global Repository for Agricultural '
                f'N2O Data, database snapshot (Version {version}) [Data set]. Zenodo. '
                + (f'https://doi.org/{self.doi}' if self.doi
                   else 'DOI: see this record on zenodo.org.'))

    def _write_text_files(self, pkg, version, snap_date, counts, table_rows, flat_rows):
        c = counts
        tables_md = '\n'.join(
            f'| `tables/{t}.csv` | {n:,} |' for t, n in table_rows.items() if n)
        skipped = [t for t, n in table_rows.items() if not n]
        skipped_md = (f'\nEmpty tables, not included: {", ".join(skipped)}.\n'
                      if skipped else '')
        withheld_md = '\n'.join(f'- `{t}.{col}`: {why}.'
                                for (t, col), why in WITHHELD_FIELDS.items())
        readme = f"""# GRAND database snapshot v{version}

The Global Repository for Agricultural N2O Data (GRAND) is a harmonized database of
temporally resolved soil nitrous oxide (N2O) flux measurements and their soil, climate,
crop and management covariates. This archive is a fixed, citable snapshot of the
database behind the GRAND Explorer ({SITE_URL}) as of {snap_date.isoformat()}.

| | Count |
|---|---:|
| Sites | {c['sites']:,} |
| Source publications | {c['publications']:,} |
| Experiments | {c['experiments']:,} |
| Treatments | {c['treatments']:,} |
| Daily N2O flux measurements | {c['daily_flux_measurements']:,} |
| Flux dates | {c['first_flux_date']} to {c['last_flux_date']} |

Counts include only rows with a flux value.

## Sources

Data come from GRACEnet, Ag Data Commons, the NANORP N2O Network and the Global N2O
Database, about 45 further peer-reviewed publications digitized from tables and
figures, and datasets contributed by researchers through the Explorer's contribution
workbench and checked by GRAND staff. Every row keeps its original source citation.

## How to cite

Cite this snapshot **and** the original studies for the rows you use (the `Citation`
and `DOI` columns of `grand_flat.csv`):

> {self._citation(version, snap_date)}

The platform software is archived separately: https://doi.org/{SOFTWARE_DOI}

## Files

| File | Contents |
|---|---|
| `grand_flat.csv` | One row per treatment and date ({flat_rows:,} rows), joined to treatment, experiment, site and publication. Same columns as a GRAND Explorer download; documented in `COLUMNS_AND_NOTES.txt`. |
| `tables/*.csv` | The relational database, one CSV per table, keyed by the `*ID` columns. |
| `DATA_DICTIONARY.csv` | Every column of every CSV: description, type, nullability, unit, foreign key, and the matching `grand_flat.csv` column. |
| `MODELED_VALUES.md` | Sites and treatments whose soil or climate covariates are SoilGrids v2.0 or NASA POWER estimates rather than reported values. |
| `COLUMNS_AND_NOTES.txt` | Column definitions and modelling notes (treatment means, zero vs. blank, calculated soil moisture, SOM vs. SOC). |
| `summary.json` | Counts, integrity checks, and export provenance (platform code commit). |
| `SHA256SUMS.txt` | Checksums of every file. |

| Table | Rows |
|---|---:|
{tables_md}
{skipped_md}
Hierarchy: `Publication` and `Site` → `Experiment` → `Treatment` → `RawMeasurementTreatment`
(treatment-mean daily rows).

## Conventions

- CSV, UTF-8, comma-separated, header row. Missing values are blank; a reported zero is `0`.
- Dates are ISO 8601 (`YYYY-MM-DD`). Booleans are `True` / `False`.
- Flux is g N2O-N ha⁻¹ d⁻¹. Fluxes are not gap-filled: dates without a measurement are absent.
- The `HM*` columns of `RawMeasurementTreatment` flag hot moments under different
  detection methods, with the method's score in the matching `*scores` column.

## Withheld fields

{withheld_md}

## Licence

Creative Commons Attribution 4.0 International (CC BY 4.0). See `LICENSE.txt`.

## Contact

Corrections and new data: the Contact and Contribute pages at {SITE_URL}.
"""
        with open(os.path.join(pkg, 'README.md'), 'w', encoding='utf-8') as f:
            f.write(readme)

        # Sections 3-5 of the data-cart README (columns, measured vs modelled, modelling
        # notes) apply unchanged to grand_flat.csv; its archive listing and contact
        # sections do not, so only those three are carried over.
        files_dir = os.path.join(settings.BASE_DIR, 'n2odb', 'static', 'files')
        with open(os.path.join(files_dir, 'README.txt'), encoding='utf-8') as f:
            cart_readme = f.read()
        rule = '-' * 80 + '\n'
        start = cart_readme.find(rule + '3. COLUMNS')
        end = cart_readme.find(rule + 'CONTACT')
        if start < 0 or end < start:
            raise CommandError('README.txt layout changed: update _write_text_files.')
        with open(os.path.join(pkg, 'COLUMNS_AND_NOTES.txt'), 'w', encoding='utf-8') as f:
            f.write('GRAND database snapshot: grand_flat.csv columns and usage notes\n'
                    '(Identical to the GRAND Explorer data-cart download, whose file is\n'
                    'named n2odb_data_export.csv. Section numbers follow that README.)\n\n')
            f.write(cart_readme[start:end])

        with open(os.path.join(pkg, 'LICENSE.txt'), 'w', encoding='utf-8') as f:
            f.write(
                'GRAND database snapshot\n'
                f'Copyright (c) {snap_date.year} Ryan Ackett and Debasish Saha\n\n'
                'This dataset is licensed under the Creative Commons Attribution 4.0\n'
                'International License (CC BY 4.0).\n'
                'Full text: https://creativecommons.org/licenses/by/4.0/legalcode\n\n'
                'Attribution: cite this snapshot and the original publication for each\n'
                'row used (the Citation and DOI columns of grand_flat.csv).\n')

        authors = ''.join(
            f'  - family-names: {a["family"]}\n    given-names: {a["given"]}\n'
            f'    orcid: "https://orcid.org/{a["orcid"]}"\n'
            f'    affiliation: "{a["affiliation"]}"\n' for a in CREATORS)
        with open(os.path.join(pkg, 'CITATION.cff'), 'w', encoding='utf-8') as f:
            f.write(
                'cff-version: 1.2.0\n'
                'message: "Cite this snapshot and the original publication for each row used."\n'
                'title: "GRAND: Global Repository for Agricultural N2O Data, database snapshot"\n'
                'type: dataset\n'
                f'version: "{version}"\n'
                f'date-released: "{snap_date.isoformat()}"\n'
                f'authors:\n{authors}'
                'license: CC-BY-4.0\n'
                + (f'doi: "{self.doi}"\n' if self.doi else '')
                + f'url: "{SITE_URL}"\n'
                'references:\n'
                '  - type: software\n'
                '    title: "The Global Repository for Agricultural N2O Data (GRAND) Explorer"\n'
                f'    doi: "{SOFTWARE_DOI}"\n'
                '    authors:\n'
                '      - family-names: Ackett\n        given-names: Ryan\n'
                '      - family-names: Saha\n        given-names: Debasish\n')

    def _write_checksums(self, pkg):
        lines = []
        for root, _, files in os.walk(pkg):
            for fn in sorted(files):
                if fn == 'SHA256SUMS.txt':
                    continue
                p = os.path.join(root, fn)
                lines.append(f'{_sha256(p)}  {os.path.relpath(p, pkg)}')
        with open(os.path.join(pkg, 'SHA256SUMS.txt'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(sorted(lines, key=lambda l: l.split('  ', 1)[1])) + '\n')

    def _zip(self, pkg, zip_path):
        base = os.path.basename(pkg)
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for root, _, files in os.walk(pkg):
                for fn in sorted(files):
                    p = os.path.join(root, fn)
                    z.write(p, os.path.join(base, os.path.relpath(p, pkg)))

    def _zenodo_metadata(self, version, snap_date, counts):
        c = counts
        description = (
            '<p>The Global Repository for Agricultural N<sub>2</sub>O Data (GRAND) is a '
            'harmonized database of temporally resolved soil nitrous oxide flux '
            'measurements with soil, climate, crop and management covariates. This is a '
            f'fixed snapshot of the database behind the GRAND Explorer (<a href="{SITE_URL}">'
            f'{SITE_URL.removeprefix("https://")}</a>) as of {snap_date.isoformat()}: '
            f'{c["daily_flux_measurements"]:,} daily N<sub>2</sub>O flux measurements from '
            f'{c["treatments"]:,} treatments at {c["sites"]:,} sites, drawn from '
            f'{c["publications"]:,} source publications.</p>'
            '<p>Sources are GRACEnet, Ag Data Commons, the NANORP N<sub>2</sub>O Network, '
            'the Global N<sub>2</sub>O Database and about 45 further peer-reviewed '
            'publications, plus datasets contributed through the Explorer. Every row keeps '
            'its original citation; please cite the original '
            'studies alongside this dataset.</p>'
            '<p>The archive holds a single model-ready CSV (one row per treatment and date, '
            'all covariates joined), the relational tables as CSVs, a data dictionary, a '
            'manifest of modelled (SoilGrids v2.0, NASA POWER) covariates, and checksums. '
            'See README.md.</p>'
            f'<p>Platform software: <a href="https://doi.org/{SOFTWARE_DOI}">'
            f'doi:{SOFTWARE_DOI}</a>.</p>')
        return {'metadata': {
            'upload_type': 'dataset',
            'title': 'GRAND: Global Repository for Agricultural N2O Data, database snapshot',
            'version': version,
            'publication_date': snap_date.isoformat(),
            'creators': [{'name': f"{a['family']}, {a['given']}", 'orcid': a['orcid'],
                          'affiliation': a['affiliation']} for a in CREATORS],
            'description': description,
            'access_right': 'open',
            'license': 'cc-by-4.0',
            'keywords': KEYWORDS,
            'related_identifiers': [
                {'identifier': SOFTWARE_DOI, 'relation': 'isSupplementTo',
                 'resource_type': 'software', 'scheme': 'doi'},
            ],
            'notes': ('Funded by USDA NIFA award 2023-67021-40008. Exported from the GRAND '
                      'database with manage.py export_zenodo; see summary.json for the '
                      'platform code commit and integrity checks.'),
        }}

    # ------------------------------------------------------------------ report
    def _report(self, out_root, zip_path, counts, table_rows, checks):
        w = self.stdout.write
        w(self.style.SUCCESS(f'\nWrote {zip_path} ({os.path.getsize(zip_path) / 1e6:.1f} MB)'))
        w(f'Zenodo metadata: {os.path.join(out_root, "zenodo_metadata.json")}\n')
        w('Counts (rows with a flux value):')
        for k, v in counts.items():
            w(f'  {k:<26} {v:,}' if isinstance(v, int) and 'year' not in k else f'  {k:<26} {v}')
        w('Table rows:')
        for k, v in table_rows.items():
            w(f'  {k:<26} {v:,}')
        w('Integrity checks:')
        hard = [k for k in checks if k.endswith(('missing_treatment', 'missing_experiment',
                                                  'missing_site', 'missing_publication'))]
        for k, v in checks.items():
            line = f'  {k:<42} {v:,}'
            w(self.style.ERROR(line) if (k in hard and v) else
              self.style.WARNING(line) if v else line)
        if any(checks[k] for k in hard):
            w(self.style.ERROR('Dangling keys found: fix them before depositing.'))
