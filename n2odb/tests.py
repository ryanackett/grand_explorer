import csv
import io
import zipfile
from datetime import date

from django.test import TestCase
from django.urls import reverse

from n2odb.models import Experiment, Publication, RawMeasurementTreatment, Site, Treatment


class ExportCalculatedMoistureTests(TestCase):
    """Calculated VWC/WFPS ship in their own columns, next to (not merged into) the reported ones."""

    def test_calculated_columns_exported_alongside_reported(self):
        site = Site.objects.create(Latitude=1, Longitude=2)
        exp = Experiment.objects.create(SiteID=site, PubID=Publication.objects.create())
        trt = Treatment.objects.create(ExperimentID=exp, PrimaryCrop='Zea mays (Corn)', BulkDensityMean=1.325)
        RawMeasurementTreatment.objects.create(treatmentid=trt, date=date(2020, 1, 1), n2oflux=1.0,
                                               wfps=0.6, vwccalculated=0.3)

        resp = self.client.post(reverse('download_zip'), {'ids': [trt.pk]})
        zbytes = b''.join(resp.streaming_content)
        rows = list(csv.DictReader(io.StringIO(
            zipfile.ZipFile(io.BytesIO(zbytes)).read('n2odb_data_export.csv').decode('utf-8'))))

        self.assertEqual(rows[0]['VWC (m3/m3)'], '')  # reported VWC stays blank
        self.assertEqual(rows[0]['VWC Calculated (from WFPS + BD)'], '0.3')
        self.assertEqual(rows[0]['WFPS (fraction)'], '0.6')
        self.assertEqual(rows[0]['WFPS Calculated (from VWC + BD)'], '')


class NFertilizationFilterTests(TestCase):
    """Explorer N filters: Fertilizer Type statuses, Zero-N Controls, System, and the Full studies scope."""

    @classmethod
    def setUpTestData(cls):
        site = Site.objects.create(Latitude=1, Longitude=2)
        a = Experiment.objects.create(SiteID=site, PubID=Publication.objects.create())
        b = Experiment.objects.create(SiteID=site, PubID=Publication.objects.create())
        mk = lambda exp, name, **kw: Treatment.objects.create(ExperimentID=exp, PrimaryCrop='Corn',
                                                              TreatmentName=name, **kw)
        cls.ctrl = mk(a, 'ctrl', NFertilized=False, ZeroNControl=True, System='Native/Unmanaged')
        cls.fert = mk(a, 'fert', NFertilized=True, System='Organic')
        cls.other = mk(b, 'other', NFertilized=True)
        cls.unknown = mk(b, 'unknown')
        for t in (cls.ctrl, cls.fert, cls.other, cls.unknown):
            RawMeasurementTreatment.objects.create(treatmentid=t, date=date(2020, 1, 1), n2oflux=1.0)
        RawMeasurementTreatment.objects.create(treatmentid=cls.other, date=date(2020, 1, 2),
                                               nitrogenapplied=50, nitrogentype='Urea')

    def ids(self, **filters):
        import json
        resp = self.client.post('/get-data/', filters, content_type='application/json',
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        return {t['id'] for e in json.loads(resp.json()['json_experiments']) for t in e['TreatmentIDs']}

    def test_fertilizer_status(self):
        self.assertEqual(self.ids(fertilizer=['Any fertilizer']), {self.fert.pk, self.other.pk})
        self.assertEqual(self.ids(fertilizer=['Unfertilized']), {self.ctrl.pk})
        self.assertEqual(self.ids(fertilizer=['Urea']), {self.other.pk})
        self.assertEqual(self.ids(fertilizer=['Urea', 'Unfertilized']), {self.other.pk, self.ctrl.pk})

    def test_controls(self):
        self.assertEqual(self.ids(controls=['Unfertilized controls']), {self.ctrl.pk})
        # Full studies: the control's whole experiment, so fertilized treatments keep their baseline.
        self.assertEqual(self.ids(controls=['Unfertilized controls'], studies=['ctrl']), {self.ctrl.pk, self.fert.pk})
        self.assertEqual(self.ids(), {self.ctrl.pk, self.fert.pk, self.other.pk, self.unknown.pk})

    def test_years_of_flux_data(self):
        # Unrounded elapsed years first-to-last flux: 562 days is 1.54, 370 days is 1.01, a single date is 0;
        # a later row without a flux does not extend the record.
        RawMeasurementTreatment.objects.create(treatmentid=self.fert, date=date(2021, 7, 16), n2oflux=2.0)
        RawMeasurementTreatment.objects.create(treatmentid=self.other, date=date(2021, 1, 5), n2oflux=2.0)
        RawMeasurementTreatment.objects.create(treatmentid=self.ctrl, date=date(2022, 6, 1), soilt=10.0)
        self.assertEqual(self.ids(years=[0, 1]), {self.ctrl.pk, self.unknown.pk})
        self.assertEqual(self.ids(years=[1, 2]), {self.fert.pk, self.other.pk})
        self.assertEqual(self.ids(years=[2, 20]), set())
        # Malformed input is ignored rather than erroring.
        self.assertEqual(self.ids(years=['x', 2]), {self.ctrl.pk, self.fert.pk, self.other.pk, self.unknown.pk})

    def test_full_studies_per_filter(self):
        # Urea is only on "other"; Full studies brings its experiment-mate "unknown".
        self.assertEqual(self.ids(fertilizer=['Urea'], studies=['fert']), {self.other.pk, self.unknown.pk})
        # A scope only widens its own filter: other filters still narrow the result.
        self.assertEqual(self.ids(fertilizer=['Urea'], studies=['fert'], system=['Organic']), set())
        self.assertEqual(self.ids(system=['Organic'], studies=['sys']), {self.ctrl.pk, self.fert.pk})

    def test_system(self):
        self.assertEqual(self.ids(system=['Organic']), {self.fert.pk})
        self.assertEqual(self.ids(system=['Organic', 'Native/Unmanaged']), {self.fert.pk, self.ctrl.pk})
