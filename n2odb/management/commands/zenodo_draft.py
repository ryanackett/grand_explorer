"""
Upload an export_zenodo snapshot to Zenodo as an unpublished draft.

Never publishes: it creates (or versions) a deposition, uploads the files and sets the
metadata, then prints the draft's URL and reserved DOI. Check the draft on zenodo.org
and press Publish there. The reserved DOI can go into the manuscript before then.

Needs a personal access token with the deposit:write scope in ZENODO_TOKEN (create it
under Account > Applications on zenodo.org, or sandbox.zenodo.org for --sandbox; the two
sites take separate tokens).

    manage.py zenodo_draft zenodo_export --release 1.0.0 --sandbox    # rehearsal
    manage.py zenodo_draft zenodo_export --release 1.0.0              # first deposit
    manage.py zenodo_draft zenodo_export --release 1.0.0 --draft 1234567     # re-upload
    manage.py zenodo_draft zenodo_export --release 1.1.0 --new-version-of 1234567
"""

import json
import os

import httpx
from django.core.management.base import BaseCommand, CommandError

HOSTS = {False: 'https://zenodo.org', True: 'https://sandbox.zenodo.org'}


class ZenodoClient:
    def __init__(self, token, sandbox=False, transport=None):
        self.base = HOSTS[sandbox] + '/api'
        self.http = httpx.Client(headers={'Authorization': f'Bearer {token}'},
                                 timeout=httpx.Timeout(60, write=None, read=600),
                                 transport=transport)

    def _ok(self, resp):
        if resp.status_code >= 400:
            raise CommandError(f'Zenodo {resp.request.method} {resp.request.url} -> '
                               f'{resp.status_code}: {resp.text[:800]}')
        return resp.json() if resp.content else {}

    def create(self):
        return self._ok(self.http.post(f'{self.base}/deposit/depositions', json={}))

    def new_version(self, deposition_id):
        """Draft a new version of a published record, without the old version's files."""
        dep = self._ok(self.http.post(
            f'{self.base}/deposit/depositions/{deposition_id}/actions/newversion'))
        draft = self._ok(self.http.get(dep['links']['latest_draft']))
        for f in draft.get('files', []):
            self._ok(self.http.delete(f['links']['self']))
        return self._ok(self.http.get(draft['links']['self']))

    def existing_draft(self, deposition_id):
        """An unpublished draft, emptied of its files so a fresh upload replaces them."""
        dep = self._ok(self.http.get(f'{self.base}/deposit/depositions/{deposition_id}'))
        if dep.get('submitted'):
            raise CommandError(f'Deposition {deposition_id} is already published; '
                               'use --new-version-of instead.')
        for f in dep.get('files', []):
            self._ok(self.http.delete(f['links']['self']))
        return dep

    def upload(self, bucket_url, path):
        name = os.path.basename(path)
        with open(path, 'rb') as fh:
            return self._ok(self.http.put(f'{bucket_url}/{name}', content=fh))

    def set_metadata(self, deposition, metadata):
        return self._ok(self.http.put(deposition['links']['self'], json=metadata))


class Command(BaseCommand):
    help = 'Upload an export_zenodo snapshot to Zenodo as a draft (never publishes).'

    def add_arguments(self, parser):
        parser.add_argument('export_dir', help='The --out directory of export_zenodo.')
        parser.add_argument('--release', required=True,
                            help='Snapshot version to upload, e.g. 1.0.0.')
        parser.add_argument('--sandbox', action='store_true',
                            help='Use sandbox.zenodo.org (a test site; its DOIs are not real).')
        parser.add_argument('--new-version-of', type=int, default=None, metavar='RECORD_ID',
                            help='Draft a new version of this published record instead of a '
                                 'new record, so all versions share one concept DOI.')
        parser.add_argument('--draft', type=int, default=None, metavar='DEPOSITION_ID',
                            help='Replace the files and metadata of this existing, unpublished '
                                 'draft (e.g. after re-exporting with its reserved --doi).')

    def handle(self, *args, **opts):
        token = os.environ.get('ZENODO_TOKEN', '').strip()
        if not token:
            raise CommandError('Set ZENODO_TOKEN to a Zenodo personal access token '
                               '(scope deposit:write).')
        version = opts['release'].lstrip('v')
        out = os.path.abspath(os.path.expanduser(opts['export_dir']))
        pkg = os.path.join(out, f'grand-db-v{version}')
        meta_path = os.path.join(out, 'zenodo_metadata.json')
        # Every file goes up on its own so Zenodo lists and previews each one; README first.
        if not os.path.isdir(pkg):
            raise CommandError(f'Missing {pkg}: run export_zenodo --release {version} first.')
        files = [os.path.join(pkg, n)
                 for n in sorted(os.listdir(pkg), key=lambda n: (n != 'README.md', n))]
        for p in files + [meta_path]:
            if not os.path.isfile(p):
                raise CommandError(f'Missing {p}: run export_zenodo --release {version} first.')
        with open(meta_path, encoding='utf-8') as f:
            metadata = json.load(f)
        if metadata['metadata'].get('version') != version:
            raise CommandError(f'{meta_path} is for version '
                               f'{metadata["metadata"].get("version")}, not {version}.')

        client = ZenodoClient(token, sandbox=opts['sandbox'],
                              transport=getattr(self, 'transport', None))
        site = HOSTS[opts['sandbox']]
        if opts['draft'] and opts['new_version_of']:
            raise CommandError('Pass --draft or --new-version-of, not both.')
        if opts['draft']:
            dep = client.existing_draft(opts['draft'])
            self.stdout.write(f'Replacing the contents of draft {opts["draft"]}.')
        elif opts['new_version_of']:
            dep = client.new_version(opts['new_version_of'])
            self.stdout.write(f'Drafted a new version of record {opts["new_version_of"]}.')
        else:
            dep = client.create()
            self.stdout.write('Created a new draft deposition.')

        for p in files:
            self.stdout.write(f'  uploading {os.path.basename(p)} '
                              f'({os.path.getsize(p) / 1e6:.1f} MB) ...')
            client.upload(dep['links']['bucket'], p)

        dep = client.set_metadata(dep, metadata)
        doi = (dep.get('metadata', {}).get('prereserve_doi') or {}).get('doi')
        self.stdout.write(self.style.SUCCESS(
            f'\nDraft ready, NOT published: {site}/deposit/{dep["id"]}'))
        if doi:
            self.stdout.write(f'Reserved DOI: https://doi.org/{doi}')
            self.stdout.write(f'To cite it inside the archive: export_zenodo --release {version} '
                              f'--doi {doi} --force, then zenodo_draft --draft {dep["id"]}.')
        self.stdout.write('Review the draft on Zenodo, then press Publish there.')
