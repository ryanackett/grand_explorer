import csv
import hashlib
import io
import json
import os
import tempfile
from datetime import date
from unittest import mock

import httpx
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from n2odb.management.commands import zenodo_draft
from n2odb.models import Experiment, Publication, RawMeasurementTreatment, Site, Treatment
from n2odb.services.export import FLAT_COLUMNS


def _read_csv(path):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


class ExportZenodoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        pub = Publication.objects.create(PubTitle='Fluxes', PubYear=2019, Citation='Doe 2019',
                                         Link='https://doi.org/10.1/x',
                                         Abstract='Copyrighted abstract',
                                         Contributor='8d6f0a3e-1f2b-4c5d-9e8f-0a1b2c3d4e5f')
        site = Site.objects.create(Latitude=35.9, Longitude=-83.9, SiteName='Knoxville',
                                   Country='United States')
        exp = Experiment.objects.create(SiteID=site, PubID=pub, ExperimentName='N rates')
        cls.t1 = Treatment.objects.create(ExperimentID=exp, PrimaryCrop='Corn', TreatmentName='0N')
        cls.t2 = Treatment.objects.create(ExperimentID=exp, PrimaryCrop='Corn', TreatmentName='200N')
        Treatment.objects.create(ExperimentID=exp, PrimaryCrop='Corn', TreatmentName='no data')
        for t, fluxes in ((cls.t1, [1.5, 0.0]), (cls.t2, [12.25, None])):
            for i, fl in enumerate(fluxes):
                RawMeasurementTreatment.objects.create(
                    treatmentid=t, date=date(2019, 5, 1 + i), n2oflux=fl, soilt=18.0)

    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.pkg = os.path.join(self.out, 'grand-db-v1.0.0')

    def export(self, **kw):
        call_command('export_zenodo', release='1.0.0', out=self.out, date='2026-12-07',
                     stdout=io.StringIO(), **kw)

    def test_package_contents(self):
        self.export()
        names = set(os.listdir(self.pkg))
        for fn in ('README.md', 'LICENSE.txt', 'CITATION.cff', 'MODELED_VALUES.md',
                   'COLUMNS_AND_NOTES.txt', 'grand_flat.csv', 'DATA_DICTIONARY.csv',
                   'summary.json', 'SHA256SUMS.txt', 'Publication.csv',
                   'RawMeasurementTreatment.csv'):
            self.assertIn(fn, names)
        # Replication and RawMeasurement are vestigial and never exported.
        self.assertNotIn('RawMeasurement.csv', names)
        self.assertNotIn('Replication.csv', names)
        self.assertFalse(os.path.exists(self.pkg + '.zip'))

    def test_flat_csv_matches_cart_columns(self):
        self.export()
        rows = _read_csv(os.path.join(self.pkg, 'grand_flat.csv'))
        self.assertEqual(list(rows[0].keys()), list(FLAT_COLUMNS.keys()))
        self.assertEqual(len(rows), 4)
        self.assertEqual([r['N2O Flux (g N/ha/d)'] for r in rows], ['1.5', '0.0', '12.25', ''])
        self.assertEqual(rows[0]['Date'], '2019-05-01')
        self.assertEqual(rows[0]['Citation'], 'Doe 2019')

    def test_withheld_fields_are_not_exported(self):
        self.export()
        pubs = _read_csv(os.path.join(self.pkg, 'Publication.csv'))
        self.assertNotIn('Abstract', pubs[0])
        self.assertNotIn('Contributor', pubs[0])
        blob = b''.join(open(os.path.join(self.pkg, n), 'rb').read()
                        for n in os.listdir(self.pkg))
        self.assertNotIn(b'Copyrighted abstract', blob)
        self.assertNotIn(b'8d6f0a3e-1f2b-4c5d-9e8f-0a1b2c3d4e5f', blob)

    def test_counts_and_checks(self):
        self.export()
        with open(os.path.join(self.pkg, 'summary.json')) as f:
            s = json.load(f)
        self.assertEqual(s['counts']['treatments'], 2)
        self.assertEqual(s['counts']['daily_flux_measurements'], 3)
        self.assertEqual(s['counts']['sites'], 1)
        self.assertEqual(s['counts']['last_flux_date'], '2019-05-02')
        self.assertEqual(s['table_rows']['Treatment'], 3)
        self.assertEqual(s['integrity_checks']['treatments_without_flux'], 1)
        self.assertEqual(s['integrity_checks']['measurement_rows_without_flux'], 1)
        self.assertEqual(s['integrity_checks']['measurements_with_missing_treatment'], 0)
        readme = open(os.path.join(self.pkg, 'README.md'), encoding='utf-8').read()
        self.assertIn('| Daily N2O flux measurements | 3 |', readme)

    def test_checksums_verify(self):
        self.export()
        for line in open(os.path.join(self.pkg, 'SHA256SUMS.txt')).read().splitlines():
            digest, rel = line.split('  ', 1)
            with open(os.path.join(self.pkg, rel), 'rb') as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest, rel)

    def test_dictionary_links_table_columns_to_flat_columns(self):
        self.export()
        d = _read_csv(os.path.join(self.pkg, 'DATA_DICTIONARY.csv'))
        flux = next(r for r in d if r['file'] == 'RawMeasurementTreatment.csv'
                    and r['column'] == 'N2OFlux')
        self.assertEqual(flux['flat_csv_column'], 'N2O Flux (g N/ha/d)')
        self.assertEqual(flux['unit'], 'g N/ha/d')
        fk = next(r for r in d if r['file'] == 'Experiment.csv' and r['column'] == 'SiteID')
        self.assertEqual(fk['references'], 'Site.SiteID')
        self.assertEqual([r['column'] for r in d if not r['description']], [])
        self.assertIn('grams N per hectare', flux['description'])
        cols = {r['column'] for r in d}
        self.assertTrue({'HMTruth', 'HMMAD', 'HMMCD'} <= cols)
        self.assertFalse({'HMKNN', 'MADscores', 'HBOSscores'} & cols)

    def test_zenodo_metadata(self):
        self.export()
        with open(os.path.join(self.out, 'zenodo_metadata.json')) as f:
            m = json.load(f)['metadata']
        self.assertEqual(m['upload_type'], 'dataset')
        self.assertEqual(m['license'], 'cc-by-4.0')
        self.assertEqual(m['version'], '1.0.0')
        self.assertEqual(m['publication_date'], '2026-12-07')
        self.assertIn('3 daily N<sub>2</sub>O flux measurements', m['description'])

    def test_reserved_doi_is_cited(self):
        self.export(doi='https://doi.org/10.5281/zenodo.999')
        readme = open(os.path.join(self.pkg, 'README.md'), encoding='utf-8').read()
        cff = open(os.path.join(self.pkg, 'CITATION.cff'), encoding='utf-8').read()
        self.assertIn('Zenodo. https://doi.org/10.5281/zenodo.999', readme)
        self.assertIn('doi: "10.5281/zenodo.999"', cff)

    def test_refuses_to_overwrite_without_force(self):
        self.export()
        with self.assertRaises(CommandError):
            self.export()
        self.export(force=True)


class ZenodoDraftTests(TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        call_command('export_zenodo', release='1.0.0', out=self.out, date='2026-12-07',
                     stdout=io.StringIO())

    def run_draft(self, handler, **kw):
        cmd = zenodo_draft.Command()
        cmd.transport = httpx.MockTransport(handler)
        with mock.patch.dict(os.environ, {'ZENODO_TOKEN': 'test-token'}):
            out = io.StringIO()
            call_command(cmd, self.out, release='1.0.0', stdout=out, **kw)
        return out.getvalue()

    def test_creates_draft_uploads_files_and_never_publishes(self):
        calls = []
        api = 'https://sandbox.zenodo.org/api'

        def handler(request):
            calls.append((request.method, str(request.url)))
            self.assertEqual(request.headers['Authorization'], 'Bearer test-token')
            dep = {'id': 42, 'links': {'self': f'{api}/deposit/depositions/42',
                                       'bucket': f'{api}/files/b1'},
                   'metadata': {'prereserve_doi': {'doi': '10.5072/zenodo.42'}}}
            if request.method == 'PUT' and '/files/' in str(request.url):
                return httpx.Response(201, json={'key': str(request.url).rsplit('/', 1)[1]})
            if request.method == 'PUT':
                self.assertEqual(json.loads(request.content)['metadata']['license'], 'cc-by-4.0')
            return httpx.Response(201 if request.method == 'POST' else 200, json=dep)

        out = self.run_draft(handler, sandbox=True)
        self.assertEqual(calls[0], ('POST', f'{api}/deposit/depositions'))
        uploaded = [u.rsplit('/', 1)[1] for m, u in calls if '/files/' in u]
        self.assertEqual(uploaded[0], 'README.md')
        self.assertEqual(sorted(uploaded),
                         sorted(os.listdir(os.path.join(self.out, 'grand-db-v1.0.0'))))
        self.assertFalse(any('publish' in u for _, u in calls))
        self.assertIn('NOT published', out)
        self.assertIn('10.5072/zenodo.42', out)

    def test_draft_replaces_files_of_existing_draft(self):
        calls = []
        api = 'https://zenodo.org/api'

        def handler(request):
            calls.append((request.method, str(request.url)))
            dep = {'id': 7, 'submitted': False,
                   'links': {'self': f'{api}/deposit/depositions/7', 'bucket': f'{api}/files/b7'},
                   'files': [{'links': {'self': f'{api}/deposit/depositions/7/files/old'}}],
                   'metadata': {}}
            if request.method == 'DELETE':
                return httpx.Response(204)
            return httpx.Response(200, json=dep)

        self.run_draft(handler, draft=7)
        self.assertEqual(calls[0], ('GET', f'{api}/deposit/depositions/7'))
        self.assertEqual(calls[1], ('DELETE', f'{api}/deposit/depositions/7/files/old'))
        self.assertFalse(any(m == 'POST' for m, _ in calls))

    def test_draft_refuses_published_record(self):
        def handler(request):
            return httpx.Response(200, json={'id': 7, 'submitted': True, 'links': {}})
        with self.assertRaises(CommandError):
            self.run_draft(handler, draft=7)

    def test_requires_token(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(CommandError):
                call_command('zenodo_draft', self.out, release='1.0.0', stdout=io.StringIO())

    def test_rejects_version_mismatch(self):
        with mock.patch.dict(os.environ, {'ZENODO_TOKEN': 't'}):
            with self.assertRaises(CommandError):
                call_command('zenodo_draft', self.out, release='2.0.0', stdout=io.StringIO())
