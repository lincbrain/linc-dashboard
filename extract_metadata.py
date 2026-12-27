import csv
import io
import math
import os
import re
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from fnmatch import fnmatch, translate
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# BIDS suffix -> modality, matched case-insensitively in the file name, in order
modalities = {'oct': 'PS-OCT',
              'df': 'Dark-field microscopy',
              'xpct': 'HiP-CT',
              'dwi': 'Diffusion MRI',
              'spim': 'Light-sheet microscopy',
              'photo': 'Blockface photo',
              'uct': 'Micro-CT'}
# Suffixes matched by a pattern instead: DF only in uppercase and not within a word, as in _DF.ome.zarr,
# _DF_mask.ome.zarr or s01nDF.jp2, but not fODF, ODFs, .pdf or photographedfraction; uCT as written and not
# within a word, as in _uCT.tiff, but not structure
MODALITY_PATTERNS = {'df': re.compile(r'(?<![A-Z])DF(?![A-Za-z])'),
                     'uct': re.compile(r'(?<![A-Za-z])uCT(?![A-Za-z])')}
# Tractograms in a dwi folder (dwi, or e.g. dwi-20251106) are diffusion MRI, whatever their name says, e.g.
# sub-Hb1_space-XPCT_desc-CSD_tractography.trk
TRACTOGRAM_EXTENSIONS = ('trk', 'trk.gz')
DWI_FOLDER = re.compile(r'dwi([-_].*)?', re.IGNORECASE)

# Not validated (as by the BIDS validator); raw data may be under rawdata/
BIDS_UNVALIDATED_FOLDERS = ('derivatives', 'sourcedata', 'code')
BIDS_RAW_FOLDER = 'rawdata/'
BIDS_VALID = 'Valid'
BIDS_INVALID = 'Invalid'
BIDS_NOT_VALIDATED = 'Not validated'

UNKNOWN = 'Unknown'
NOT_APPLICABLE = 'n/a'
# Species that curation/mappings.csv can give besides the identifier mapping's: samples that are not of an animal,
# e.g. HRSCAPEBeads (the dashboard lists them after the animals: NOT_ANIMALS in data.js)
NOT_ANIMALS = ('Beads',)

# See curation/README.md
MAPPINGS_CSV = './curation/mappings.csv'
UNMAPPED_CSV = './curation/unmapped.csv'
SAMPLES_CSV = './curation/samples.csv'
PEOPLE_CSV = './curation/people.csv'
PRODUCTS_CSV = './curation/products.csv'
UNMAPPED_FOLDER_DEPTH = 3

# Internal and published subject identifiers: the source of https://docs.lincbrain.org/data/identifiers/
IDENTIFIERS_URL = 'https://raw.githubusercontent.com/lincbrain/linc-docs/main/docs/data/identifiers.md'
# Published identifiers that are not identifiers; an internal one can be pending too, e.g. M3's
PUBLISHED_PENDING = 'pending'
PUBLISHED_NONE = 'internal only'
# The internal identifier of subjects whose internal one is pending
INTERNAL_PENDING = 'Pending'

# Keyed by dataset identifier prefix, e.g. LINC:000003
ARCHIVES = {
    'LINC': {
        'api_url': 'https://api.lincbrain.org/api',
        'token_env': 'LINC_API_KEY',
        'token_required': True,
        # OpenBNB and Mouse LSM
        'exclude': ['000048', '000004'],
    },
    'DANDI': {
        'api_url': 'https://api.dandiarchive.org/api',
        'token_env': 'DANDI_API_KEY',
        'token_required': False,
        # Inaccessible (e.g. embargoed) datasets are skipped
        'include': ['001278', '001372', '001411', '001412', '001769', '002048'],
    },
}

VERSION = 'draft'

# Compressed, as the CSV itself is about 100 MB, GitHub's limit
ASSETS_CSV = './static/lincbrain_assets.csv.gz'

OME_ZARR = 'OME-Zarr'
# Note for archives named .ome.zarr whose Zarr metadata has no OME-Zarr part
MISSING_OME_METADATA = 'Missing OME-Zarr metadata: add multiscales to the root group'
# Notes for derivatives that cannot be validated as BIDS-Derivatives datasets
NOT_IN_PIPELINE_FOLDER = 'Not in a pipeline folder: move to derivatives/<pipeline>/'
MISSING_DERIVATIVES_DESCRIPTION = 'Missing derivatives description: add dataset_description.json to its pipeline folder'
# Note for source data whose subject is not given by its folder
NOT_IN_SUBJECT_FOLDER = 'Not in a subject folder: move to sourcedata/sub-<label>/'
NOTE_SEPARATOR = '; '

# Who did the surgeries (e.g. injections), stained the tissue, acquired the data, annotated it and analyzed it:
# a column each
ROLES = ('Surgery', 'Staining', 'Data acquisition', 'Annotation', 'Data analysis')
# Columns of curation/people.csv and curation/products.csv that, when not empty, narrow the files a row applies to
MATCH_FIELDS = ('Archive', 'Dataset', 'Subject', 'Sample', 'Modality', 'Stain', 'Extension')
# Column of the assets CSV with the people's notes, e.g. "Data acquisition: Nate: blockface imaging"
PEOPLE_NOTES = 'People notes'
# The section of curation/people.csv for rows without a modality, by their extension or suffix
PEOPLE_SECTIONS = {'trk': 'Diffusion MRI', 'trk.gz': 'Diffusion MRI'}

# Column of the assets CSV with the LINC data products each file is part of, from curation/products.csv, e.g.
# "Macaque template; Microstructure"
PRODUCT = 'Product'

# GitHub rejects files over 100 MB
MAX_CSV_BYTES = 95_000_000

PAGE_SIZE = 1000
# Concurrent requests
PAGE_WORKERS = 8
METADATA_WORKERS = 16
ZARR_WORKERS = 16

DATASET_LEVEL_FILES = {'dataset_description.json', 'participants.tsv', 'participants.json',
                       'samples.tsv', 'samples.json', 'readme', 'readme.md', 'readme.txt',
                       'changes', '.bidsignore'}


def retrying_session(backoff_factor, pool_size):
    session = requests.Session()
    retries = Retry(total=5, backoff_factor=backoff_factor, status_forcelist=[429, 500, 502, 503, 504])
    session.mount('https://', HTTPAdapter(max_retries=retries, pool_maxsize=pool_size))
    return session


class ArchiveClient:
    """DANDI API client (lincbrain.org runs the same API)."""

    def __init__(self, api_url, token=None):
        self.api_url = api_url
        self.session = retrying_session(2, max(PAGE_WORKERS, METADATA_WORKERS, ZARR_WORKERS))
        if token:
            self.session.headers['Authorization'] = f'token {token}'

    def check_token(self, token_env):
        # Otherwise an invalid key looks like inaccessible datasets
        response = self.session.get(f'{self.api_url}/auth/token/', timeout=120)
        if response.status_code in (401, 403):
            raise RuntimeError(f'{token_env} is not a valid API key for {self.api_url}')
        response.raise_for_status()

    def get(self, path, params=None):
        """An API path, or a full URL such as a page's next link."""
        url = path if path.startswith('https://') else f'{self.api_url}{path}'
        response = self.session.get(url, params=params, timeout=120)
        response.raise_for_status()
        return response.json()

    def paginate(self, path, params=None):
        params = {'page_size': PAGE_SIZE, **(params or {})}
        first = self.get(path, params)
        yield from first['results']
        next_url = first.get('next')
        if not next_url:
            return

        if 'count' in first and parse_qs(urlparse(next_url).query).get('page') == ['2']:
            # Fetch the other pages concurrently
            page_count = math.ceil(first['count'] / len(first['results']))
            with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as executor:
                pages = executor.map(lambda number: self.get(path, {**params, 'page': number}),
                                     range(2, page_count + 1))
                for page in pages:
                    yield from page['results']
            return

        while next_url:
            page = self.get(next_url)
            yield from page['results']
            next_url = page['next']


class StorageReader:
    """Reads small files from an archive's storage."""

    def __init__(self, client):
        self.client = client
        # Never sends the API key to the storage
        self.storage = retrying_session(1, ZARR_WORKERS)

    def read_json(self, zarr_id, storage_url, name):
        """A Zarr archive's JSON file, or None if missing."""
        if storage_url:
            response = self.storage.get(storage_url + name, timeout=60)
            if response.status_code == 200:
                return response.json()
            if response.status_code == 404:
                return None
            if response.status_code != 403:
                response.raise_for_status()
        # Private storage: through the API, which redirects to a signed URL
        response = self.client.session.get(f'{self.client.api_url}/zarr/{zarr_id}/files/',
                                           params={'prefix': name, 'download': 'true'}, timeout=60)
        if response.status_code in (403, 404):
            return None
        response.raise_for_status()
        return response.json()

    def read_text(self, asset_id, storage_url):
        """An asset's content as text."""
        if storage_url:
            response = self.storage.get(storage_url, timeout=60)
            if response.status_code != 403:
                response.raise_for_status()
                return response.text
        response = self.client.session.get(f'{self.client.api_url}/assets/{asset_id}/download/', timeout=60)
        response.raise_for_status()
        return response.text


class BidsValidator:
    """Checks file paths against the BIDS schema."""

    def __init__(self):
        import bidsschematools.rules
        import bidsschematools.schema  # noqa: F401 (used by regexify_all)
        regexes, schema = bidsschematools.rules.regexify_all()
        self.patterns = [re.compile(entry['regex']) for entry in regexes]
        # e.g. micr -> OCT -> .ome.zarr/
        self.extensions = {}
        self._collect_extensions(schema.rules.files.raw)

    def _collect_extensions(self, group):
        for rule in group.values():
            if 'suffixes' in rule:
                for datatype in rule.get('datatypes', []):
                    for suffix in rule['suffixes']:
                        self.extensions.setdefault(datatype, {}).setdefault(suffix, set()).update(
                            rule.get('extensions', []))
            elif hasattr(rule, 'values'):
                self._collect_extensions(rule)

    def status(self, path, is_directory=False, root='', ignore=()):
        """Validate a dataset path whose BIDS data is under `root`."""
        parts = path.split('/')
        if (parts[0] in BIDS_UNVALIDATED_FOLDERS or any(part.startswith('.') for part in parts)
                or is_bidsignored(path, ignore)):
            return BIDS_NOT_VALIDATED
        path = path.removeprefix(root)
        # OME-Zarr archives are folders
        target = f'{path}/' if is_directory else path
        return BIDS_VALID if any(pattern.match(target) for pattern in self.patterns) else BIDS_INVALID

    def issue(self, path, is_directory=False, root=''):
        """Why an invalid path is not valid BIDS."""
        parts = path.removeprefix(root).split('/')
        if len(parts) == 1:
            return 'Not a BIDS file at the top level'
        if not re.fullmatch(r'sub-[0-9a-zA-Z+]+', parts[0]):
            return f'Not in a sub-<label> folder ({parts[0]}/)'
        first = 2 if len(parts) > 2 and re.fullmatch(r'ses-[0-9a-zA-Z+]+', parts[1]) else 1
        if len(parts) - first < 2:
            return 'Not in a datatype folder (e.g. micr/ or dwi/)'
        datatype = parts[first]
        if datatype not in self.extensions:
            return f'"{datatype}" is not a BIDS datatype folder'
        if len(parts) - first > 2:
            return f'In a subfolder of {datatype}/'
        name = parts[-1]
        if not name.startswith(f'{parts[0]}_'):
            return f'File name does not start with {parts[0]}_'
        stem, dot, extension = name.partition('.')
        suffix = stem.rsplit('_', 1)[-1]
        if suffix not in self.extensions[datatype]:
            return f'"{suffix}" is not a BIDS suffix for {datatype}/'
        if f'{dot}{extension}{"/" if is_directory else ""}' not in self.extensions[datatype][suffix]:
            return f'{dot}{extension} files are not allowed for {suffix}'
        return 'Entities do not follow BIDS'


@lru_cache(maxsize=1)
def bids_validator():
    return BidsValidator()


def parse_bidsignore(text):
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('#')]


def is_bidsignored(path, patterns):
    """Whether a path matches .bidsignore patterns."""
    parts = path.split('/')
    folders_and_path = ['/'.join(parts[:i]) for i in range(1, len(parts) + 1)]
    for pattern in patterns:
        anchored = pattern.startswith('/') or '/' in pattern.strip('/')
        pattern = pattern.strip('/')
        candidates = folders_and_path if anchored else parts
        if any(fnmatch(candidate, pattern) for candidate in candidates):
            return True
    return False


def add_note(row, note):
    notes = row['Note'].split(NOTE_SEPARATOR) if row['Note'] else []
    if note not in notes:
        row['Note'] = NOTE_SEPARATOR.join(notes + [note])


def add_folder_notes(rows):
    """Note a dataset's derivatives that are not in derivatives/<pipeline>/ with a dataset_description.json,
    and its source data that is not in sourcedata/sub-<label>/."""
    described = {row['Path'].split('/')[1] for row in rows
                 if re.fullmatch(r'derivatives/[^/]+/dataset_description\.json', row['Path'])}
    for row in rows:
        parts = row['Path'].split('/')
        if len(parts) < 2:
            continue
        if parts[0] == 'derivatives':
            if parts[1].startswith('sub-'):
                add_note(row, NOT_IN_PIPELINE_FOLDER)
            elif len(parts) > 2 and parts[1] not in described:
                add_note(row, MISSING_DERIVATIVES_DESCRIPTION)
        elif parts[0] == 'sourcedata' and not (len(parts) > 2 and parts[1].startswith('sub-')):
            # e.g. sourcedata/README is about the folder, not a subject
            if len(parts) > 2 or parts[1].lower() not in DATASET_LEVEL_FILES:
                add_note(row, NOT_IN_SUBJECT_FOLDER)


def add_bids_status(rows, assets, metadatas, reader):
    """Set the BIDS status of a dataset's files."""
    ignore = []
    for asset, metadata in zip(assets, metadatas):
        if asset['path'] == '.bidsignore':
            try:
                ignore = parse_bidsignore(reader.read_text(asset['asset_id'], storage_url(metadata)))
            except requests.RequestException as error:
                warn(f"Could not read {asset['path']}: {error}")
    root = BIDS_RAW_FOLDER if any(asset['path'].startswith(BIDS_RAW_FOLDER) for asset in assets) else ''
    validator = bids_validator()
    for row, asset in zip(rows, assets):
        is_directory = bool(asset.get('zarr')) or asset['path'].endswith('.zarr')
        row['BIDS'] = validator.status(asset['path'], is_directory, root, ignore)
        row['BIDS issue'] = validator.issue(asset['path'], is_directory, root) if row['BIDS'] == BIDS_INVALID else ''


def ngff_version(attributes):
    """The OME-NGFF version in a Zarr group's attributes."""
    ome = attributes.get('ome')
    if isinstance(ome, dict) and ome.get('version'):
        return str(ome['version'])  # 0.5 and later
    # 0.4 and earlier
    for group in (attributes, ome if isinstance(ome, dict) else {}):
        multiscales = group.get('multiscales')
        if isinstance(multiscales, list) and multiscales and isinstance(multiscales[0], dict):
            if multiscales[0].get('version'):
                return str(multiscales[0]['version'])
        for key in ('plate', 'well'):
            if isinstance(group.get(key), dict) and group[key].get('version'):
                return str(group[key]['version'])
    return None


def ome_zarr_version(reader, zarr_id, storage_url):
    """An OME-Zarr archive's version, '' if it has no OME-Zarr metadata, or None if unreadable."""
    # zarr.json: Zarr v3; .zattrs: Zarr v2
    for name in ('zarr.json', '.zattrs'):
        document = reader.read_json(zarr_id, storage_url, name)
        if document is None:
            continue
        attributes = document.get('attributes', {}) if name == 'zarr.json' else document
        version = ngff_version(attributes)
        if version is None and 'bioformats2raw.layout' in {**attributes, **(attributes.get('ome') or {})}:
            series = reader.read_json(zarr_id, storage_url, f'0/{name}')
            if series is not None:
                version = ngff_version(series.get('attributes', {}) if name == 'zarr.json' else series)
        return version or ''
    return None


def storage_url(metadata):
    """The asset's storage (not API) URL."""
    return next((url for url in metadata.get('contentUrl') or [] if '/api/' not in url), None)


def add_ome_zarr_versions(archive, reader, rows, cache):
    """e.g. "OME-Zarr" -> "OME-Zarr v0.5"."""
    zarrs = [row for row in rows if row['Extension'] == OME_ZARR and row['_zarr']]
    pending = []
    for row in zarrs:
        cached = cache.get((row['Archive'], row['Dataset'], row['Path'], row['Uploaded']))
        if cached:
            row['Extension'] = cached
        else:
            pending.append(row)

    def read(row):
        try:
            return ome_zarr_version(reader, row['_zarr'], row['_storage'])
        except (requests.RequestException, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=ZARR_WORKERS) as executor:
        versions = list(executor.map(read, pending))

    for row, version in zip(pending, versions):
        if version:
            row['Extension'] = f'{OME_ZARR} v{version}'
        elif version == '':
            add_note(row, MISSING_OME_METADATA)

    missing = versions.count('')
    unknown = versions.count(None)
    print(f'{archive}: {len(zarrs)} OME-Zarr archives; read {len(pending)} (the others are unchanged '
          f'since the previous run): {missing} without OME-Zarr metadata, {unknown} unreadable', flush=True)
    if unknown:
        warn(f'{archive}: {unknown} OME-Zarr archives could not be read')


def read_strings(path, **options):
    """A CSV's values as strings, or None if there is no such file."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, **options) if os.path.exists(path) else None


def load_cache(path=ASSETS_CSV):
    """The previous run's OME-Zarr extensions."""
    previous = read_strings(path, usecols=['Archive', 'Dataset', 'Path', 'Extension', 'Uploaded'])
    if previous is None:
        return {}
    previous = previous[previous['Extension'].str.startswith(f'{OME_ZARR} v')]
    return {(row.Archive, row.Dataset, row.Path, row.Uploaded): row.Extension
            for row in previous.itertuples() if row.Uploaded}


def warn(message):
    print(f'::warning::{message}')


def is_access_error(error):
    return error.response is not None and error.response.status_code in (401, 403, 404)


def bids_label(name, entity, separators='_'):
    """The label of a BIDS entity in a name, e.g. MR256 for sub-MR256_photo.tif; labels are alphanumeric."""
    match = re.search(rf'(?:^|[{separators}]){entity}-([A-Za-z0-9]+)', name)
    return match.group(1) if match else None


def parse_subject(path):
    parts = path.split('/')

    # e.g. rawdata/sub-MR256/...
    for part in parts[:-1]:
        if part.startswith('sub-') and '_' not in part and len(part) > len('sub-'):
            return part[len('sub-'):]

    # e.g. sub-MF284-sample-slice036_... gives MF284
    for part in parts:
        label = bids_label(part, 'sub')
        if label:
            return label

    if parts[-1].lower() in DATASET_LEVEL_FILES:
        return NOT_APPLICABLE

    return UNKNOWN


def parse_sample(path):
    """The BIDS sample- label of the file name, or else of the nearest folder."""
    parts = path.split('/')
    # Folders such as sub-MF284-sample-slice079 also separate entities with -
    labels = [bids_label(parts[-1], 'sample')] + [bids_label(part, 'sample', '_-') for part in reversed(parts[:-1])]
    return next((label for label in labels if label), '')


def parse_stain(path):
    """The BIDS stain- label of the file name."""
    return bids_label(path.split('/')[-1], 'stain') or ''


def parse_modality(path):
    *folders, filename = path.split('/')
    if parse_extension(path) in TRACTOGRAM_EXTENSIONS and any(DWI_FOLDER.fullmatch(folder) for folder in folders):
        return 'Diffusion MRI'
    for suffix, modality in modalities.items():
        pattern = MODALITY_PATTERNS.get(suffix)
        if pattern.search(filename) if pattern else suffix in filename.lower():
            return modality
    return UNKNOWN


COMPRESSION_SUFFIXES = {'.gz', '.bz2', '.xz', '.zst'}


def parse_extension(path):
    """The last suffix, with the one before for compressed files: nii.gz for x.Img1.nii.gz."""
    if path.lower().endswith('.ome.zarr'):
        return OME_ZARR
    suffixes = Path(path).suffixes
    if len(suffixes) > 1 and suffixes[-1].lower() in COMPRESSION_SUFFIXES:
        return ''.join(suffixes[-2:])[1:]
    return suffixes[-1][1:] if suffixes else ''


def to_utc_date(value):
    """ISO 8601 timestamp -> UTC date."""
    if not value:
        return ''
    try:
        timestamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return ''
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc).strftime('%Y-%m-%d')


def asset_metadata(client, identifier, asset):
    if 'metadata' in asset:
        return asset['metadata']
    return client.get(f'/dandisets/{identifier}/versions/{VERSION}/assets/{asset["asset_id"]}/')


def dataset_name(dandiset):
    return (dandiset.get('draft_version') or {}).get('name', '')


def list_datasets(archive, client, config):
    """{identifier: name} of the datasets to index."""
    if 'include' in config:
        datasets = {}
        for identifier in config['include']:
            try:
                dandiset = client.get(f'/dandisets/{identifier}/')
            except requests.HTTPError as error:
                if not is_access_error(error):
                    raise
                warn(f'Skipping {archive}:{identifier}: {error}')
                continue
            datasets[identifier] = dataset_name(dandiset)
        return datasets

    return {dandiset['identifier']: dataset_name(dandiset)
            for dandiset in client.paginate('/dandisets/')
            if dandiset['identifier'] not in config['exclude']}


def extract_assets(archive, client, config, cache=None):
    datasets = list_datasets(archive, client, config)
    reader = StorageReader(client)

    latest_assets = []
    for identifier in sorted(datasets):
        try:
            assets = list(client.paginate(f'/dandisets/{identifier}/versions/{VERSION}/assets/',
                                          {'order': 'path', 'metadata': 'true'}))
        except requests.HTTPError as error:
            if not is_access_error(error):
                raise
            warn(f'Skipping {archive}:{identifier}: {error}')
            del datasets[identifier]
            continue

        # Listed twice if the dataset changed meanwhile
        assets = list({asset['asset_id']: asset for asset in assets}.values())
        print(f'{archive}:{identifier}: {len(assets)} assets', flush=True)
        if assets and 'metadata' not in assets[0]:
            print(f'{archive}:{identifier}: fetching metadata for each asset', flush=True)
        with ThreadPoolExecutor(max_workers=METADATA_WORKERS) as executor:
            metadatas = list(executor.map(lambda asset: asset_metadata(client, identifier, asset), assets))

        first_row = len(latest_assets)
        for asset, metadata in zip(assets, metadatas):
            latest_assets.append({
                "Archive": archive,
                "Dataset": identifier,
                "Version": VERSION,
                "Subject": parse_subject(asset['path']),
                # The subject's, from the identifier mapping
                "Internal identifier": '',
                "Published identifier": '',
                # From the identifier mapping, or else the mappings (see apply_species)
                "Species": '',
                "Sample": parse_sample(asset['path']),
                "Stain": parse_stain(asset['path']),
                "Modality": parse_modality(asset['path']),
                "Size (bytes)": asset['size'],
                "Path": asset['path'],
                "Extension": parse_extension(asset['path']),
                # The file's modification time
                "Produced": to_utc_date(metadata.get('blobDateModified')),
                "Uploaded": to_utc_date(metadata.get('dateModified') or asset.get('created')),
                "BIDS": '',
                "BIDS issue": '',
                "Note": '',
                "_zarr": asset.get('zarr'),
                "_storage": storage_url(metadata),
            })
        add_bids_status(latest_assets[first_row:], assets, metadatas, reader)
        add_folder_notes(latest_assets[first_row:])

    add_ome_zarr_versions(archive, reader, latest_assets, cache or {})
    for row in latest_assets:
        del row['_zarr'], row['_storage']

    names = pd.DataFrame([{"Archive": archive, "Dataset": identifier, "Name": name}
                          for identifier, name in datasets.items()])
    return pd.DataFrame(latest_assets), names


def gigabytes(sizes):
    return round(sizes.sum() / 1000**3, 2)


def join_unique(values):
    return ','.join(values.unique())


def join_listed(values):
    """The distinct items of lists such as each file's products, e.g. "Microstructure; Macaque template"."""
    items = (item for value in values if value for item in value.split(NOTE_SEPARATOR))
    return ','.join(dict.fromkeys(items))


def earliest(values):
    values = values[values != '']
    return values.min() if len(values) else ''


def latest(values):
    values = values[values != '']
    return values.max() if len(values) else ''


def sample_keys(df):
    """Each file's sample as subject/label, or empty."""
    return (df['Subject'] + '/' + df['Sample']).where(df['Sample'] != '', '')


def count_samples(keys):
    return keys[keys != ''].nunique()


def summarize_datasets(df, df_names):
    df_datasets = (df.assign(_sample=sample_keys(df))
                     .groupby(['Archive', 'Dataset'], sort=False)
                     .agg(**{"Species": ("Species", join_unique),
                             "Modality": ("Modality", join_unique),
                             PRODUCT: (PRODUCT, join_listed),
                             "Size (GB)": ("Size (bytes)", gigabytes),
                             "Subject": ("Subject", join_unique),
                             "Samples": ("_sample", count_samples),
                             "Extension": ("Extension", join_unique),
                             "First uploaded": ("Uploaded", earliest),
                             "Last uploaded": ("Uploaded", latest)})
                     .reset_index())
    df_datasets = df_datasets.merge(df_names, on=['Archive', 'Dataset'], how='left')
    return df_datasets[["Archive", "Dataset", "Name", "Species", "Modality", PRODUCT, "Size (GB)", "Subject",
                        "Samples", "Extension", "First uploaded", "Last uploaded"]]


def load_mappings(path=MAPPINGS_CSV):
    """Curated mappings, most specific folders first."""
    mappings = read_strings(path)
    if mappings is None:
        return []
    mappings = mappings.to_dict('records')
    known = set(modalities.values())
    for mapping in mappings:
        mapping['Folder'] = mapping['Folder'].strip('/')
        if mapping['Modality'] and mapping['Modality'] not in known:
            warn(f"{path}: unknown modality {mapping['Modality']!r} for {mapping['Folder']}")
    return sorted(mappings, key=lambda mapping: -len(mapping['Folder']))


def mapping_applies(mapping, record):
    """Whether the file is in the mapping's dataset and folder (or is its single file)."""
    if (mapping['Archive'], mapping['Dataset']) != (record['Archive'], record['Dataset']):
        return False
    folder = mapping['Folder']
    return not folder or record['Path'] == folder or record['Path'].startswith(folder + '/')


def apply_mappings(df, mappings):
    """Fill unknown modalities and subjects from the mappings, and add their notes. Their species are applied
    after the identifier mapping (see apply_species)."""
    records = df.to_dict('records')
    for record in records:
        for mapping in mappings:
            if not mapping_applies(mapping, record):
                continue
            applied = not (mapping['Modality'] or mapping['Subject'])
            for field in ('Modality', 'Subject'):
                if mapping[field] and record[field] == UNKNOWN:
                    record[field] = mapping[field]
                    applied = True
            if applied and mapping['Note']:
                add_note(record, mapping['Note'])
    return pd.DataFrame(records, columns=df.columns)


def load_sample_names(path=SAMPLES_CSV, index=None):
    """{(archive, dataset, subject or '', label): name}, the subject as shown (see identifier_index)."""
    rows = read_strings(path)
    if rows is None:
        return {}
    return {(row['Archive'], row['Dataset'], subject_of(row['Subject'], index or {}) if row['Subject'] else '',
             row['Sample']): row['Same as']
            for row in rows.to_dict('records')}


def apply_sample_names(df, names):
    """Rename samples as listed in curation/samples.csv."""
    def rename(archive, dataset, subject, sample):
        if not sample:
            return sample
        return names.get((archive, dataset, subject, sample)) or names.get((archive, dataset, '', sample)) or sample

    return df.assign(Sample=[rename(*key) for key in zip(df['Archive'], df['Dataset'], df['Subject'], df['Sample'])])


def identifier_key(label):
    """Compares labels ignoring case and punctuation: CB1-SH2a (docs) is CB1SH2a (BIDS label)."""
    return re.sub(r'[^0-9a-z]', '', label.lower())


def parse_identifiers(markdown):
    """[([internal, ...], published, species)] from the docs page's table: a subject's row can list several internal
    identifiers, e.g. "MN131 (DANDI)<br>CB1-SH2a (Wu Lab)". The species is '' without a Species column."""
    lines = markdown.splitlines()
    for start, line in enumerate(lines):
        columns = [cell.strip().lower() for cell in line.strip().strip('|').split('|')]
        if line.lstrip().startswith('|') and {'internal identifier', 'published identifier'} <= set(columns):
            break
    else:
        return []
    internal_column = columns.index('internal identifier')
    published_column = columns.index('published identifier')
    species_column = columns.index('species') if 'species' in columns else None
    identifiers = []
    # The table's rows, after its header and |---| lines
    for line in lines[start + 2:]:
        if not line.lstrip().startswith('|'):
            break
        row = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if len(row) <= max(internal_column, published_column) or not row[published_column]:
            continue
        # e.g. "NPBB328 (Pilot data)" -> NPBB328, and none for "Pending"
        internals = [re.sub(r'\(.*?\)', '', internal).strip() for internal in re.split(r'<br\s*/?>', row[internal_column])]
        internals = [internal for internal in internals if is_identifier(internal)]
        species = row[species_column] if species_column is not None and species_column < len(row) else ''
        if internals or is_identifier(row[published_column]):
            identifiers.append((internals, row[published_column], species))
    return identifiers


def is_identifier(label):
    """Whether a label of the mapping is an identifier, not e.g. "Pending" or "Internal only"."""
    return bool(identifier_key(label)) and label.lower() not in (PUBLISHED_PENDING, PUBLISHED_NONE)


def identifier_index(identifiers):
    """{identifier_key(label): (subject, internal, published)} for each identifier of the mapping's subjects. A
    subject is shown by its published identifier, or else by its first internal one: I80 and Ha1 are Ha1, and
    CB1-SH2a is MN131. M3, whose internal identifier is pending, has INTERNAL_PENDING."""
    index = {}
    for internals, published, *_ in identifiers:
        assigned = is_identifier(published)
        # parse_identifiers keeps rows with an internal identifier or a published one
        subject = published if assigned else internals[0]
        for internal in internals:
            index.setdefault(identifier_key(internal), (subject, internal, published))
        if assigned:
            index.setdefault(identifier_key(published), (subject, internals[0] if internals else INTERNAL_PENDING, published))
    return index


def species_index(identifiers):
    """{identifier_key(label): species} for each identifier of the mapping's subjects with a species, which can be
    Unknown (e.g. AG9-AY8's)."""
    index = {}
    for internals, published, *species in identifiers:
        if not species or not species[0]:
            continue
        labels = internals + [published] if is_identifier(published) else internals
        for label in labels:
            index.setdefault(identifier_key(label), species[0])
    return index


def subject_of(label, index):
    """The subject a label is shown as, e.g. Ha1 for I80."""
    return index.get(identifier_key(label), (label,))[0]


def load_identifiers(url=IDENTIFIERS_URL):
    """The identifier mapping, or [] with a warning if the docs page cannot be read."""
    try:
        response = retrying_session(1, 1).get(url, timeout=60)
        response.raise_for_status()
    except requests.RequestException as error:
        warn(f'Could not read the identifier mapping from {url}: {error}')
        return []
    identifiers = parse_identifiers(response.text)
    if not identifiers:
        warn(f'No identifier mapping in {url}')
    return identifiers


def identifier_note(internal, published):
    """None for internal only subjects, which have nothing to rename to."""
    # The Files page links notes starting "Internal identifier " to the docs page (NOTE_LINKS in Files.jsx)
    if published.lower() == PUBLISHED_PENDING:
        return f'Internal identifier {internal}: published identifier pending'
    if published.lower() == PUBLISHED_NONE:
        return None
    return f'Internal identifier {internal}: rename to {published}'


def apply_identifiers(df, index):
    """Merge the identifiers of each subject in the mapping into one (see identifier_index), give both, and
    note the published identifier of files named with an internal one."""
    records = df.to_dict('records')
    for record in records:
        key = identifier_key(record['Subject'])
        if key not in index:
            continue
        subject, internal, published = index[key]
        if key != identifier_key(published):
            # Named with an internal identifier, e.g. I80
            internal = record['Subject']
            note = identifier_note(internal, published)
            if note:
                add_note(record, note)
        record['Internal identifier'] = internal
        record['Published identifier'] = published
        record['Subject'] = subject
    return pd.DataFrame(records, columns=df.columns)


def apply_species(df, species, mappings):
    """Each file's species: its subject's in the identifier mapping, or else that of the most specific mapping with
    one, or else n/a for files without a subject (e.g. dataset_description.json) and Unknown for the rest. After
    apply_identifiers, so that files named with either identifier get their subject's."""
    known = set(species.values())
    for mapping in mappings:
        if mapping.get('Species') and known and mapping['Species'] not in known | set(NOT_ANIMALS):
            where = '/'.join(filter(None, [f"{mapping['Archive']}:{mapping['Dataset']}", mapping['Folder']]))
            warn(f"{MAPPINGS_CSV}: species {mapping['Species']!r} for {where} is not one of the identifier "
                 f"mapping's ({', '.join(sorted(known))}) or {', '.join(NOT_ANIMALS)}")
    with_species = [mapping for mapping in mappings if mapping.get('Species')]

    def species_of(record):
        subject_species = species.get(identifier_key(record['Subject']))
        if subject_species:
            return subject_species
        mapping = next((mapping for mapping in with_species if mapping_applies(mapping, record)), None)
        if mapping:
            return mapping['Species']
        return NOT_APPLICABLE if record['Subject'] == NOT_APPLICABLE else UNKNOWN

    return df.assign(Species=[species_of(record) for record in df.to_dict('records')])


def load_curated_rows(path, index=None):
    """The rows of curation/people.csv or curation/products.csv, with their file and line number, folders without
    slashes and subjects as shown (see identifier_index); [] if there is no such file."""
    rows = read_strings(path)
    if rows is None:
        return []
    known = set(modalities.values())
    curated = []
    for number, row in enumerate(rows.to_dict('records')):
        row['_source'] = f'{path}, line {number + 2}'  # after the header
        row['Folder'] = row.get('Folder', '').strip('/')
        # Either identifier, e.g. I80 or Ha1
        if row.get('Subject'):
            row['Subject'] = subject_of(row['Subject'], index or {})
        if row.get('Modality') and row['Modality'] not in known:
            warn(f"{row['_source']}: unknown modality {row['Modality']!r}")
        curated.append(row)
    return curated


def load_people(path=PEOPLE_CSV, index=None):
    """Curated people, each with a role for the files a row matches."""
    people = []
    for row in load_curated_rows(path, index):
        row['Person'] = row['Person'].strip()
        row['Note'] = row.get('Note', '').strip()
        if NOTE_SEPARATOR.strip() in row['Note']:
            warn(f"{path}: the note of {row['Person']} cannot contain {NOTE_SEPARATOR.strip()!r}: {row['Note']!r}")
            row['Note'] = row['Note'].replace(NOTE_SEPARATOR.strip(), ',')
        if row['Role'] not in ROLES:
            warn(f"{path}: unknown role {row['Role']!r} for {row['Person']} (not one of {', '.join(ROLES)})")
            continue
        if row['Person']:
            people.append(row)
    return people


def name_suffix(path):
    """The BIDS suffix of a file name, e.g. uCT for sub-I58_sample-blockIC1_chunk-0001_uCT.tiff."""
    return path.split('/')[-1].split('.', 1)[0].rsplit('_', 1)[-1]


def file_name(path):
    return path.split('/')[-1]


def name_description(path):
    """The BIDS desc- label of the file name, e.g. gt for sub-PH1_seg-GM_desc-gt_SPIM.nii.gz."""
    return bids_label(file_name(path), 'desc') or ''


class FileMatcher:
    """The files that rows of curation/people.csv or curation/products.csv apply to: those that match all of a row's
    non-empty columns."""

    def __init__(self, df):
        self.df = df
        self._parsed = {}

    def _parsed_paths(self, parse):
        if parse not in self._parsed:
            self._parsed[parse] = self.df['Path'].map(parse)
        return self._parsed[parse]

    def indices(self, row):
        """The positions of the files the row matches."""
        df = self.df
        match = pd.Series(True, index=df.index)
        if row.get('Folder'):  # a folder, or a single file
            match &= (df['Path'] == row['Folder']) | df['Path'].str.startswith(row['Folder'] + '/')
        for field in MATCH_FIELDS:
            if row.get(field):
                match &= df[field] == row[field]
        if row.get('Suffix'):
            match &= self._parsed_paths(name_suffix) == row['Suffix']
        if row.get('Desc'):
            match &= self._parsed_paths(name_description) == row['Desc']
        if row.get('Name'):
            # A pattern for the file name, ignoring case: * for any characters, e.g. *_atlas-BGPathwaysMaffei2026_*
            match &= self._parsed_paths(file_name).str.match(translate(row['Name']), case=False)
        return match.to_numpy().nonzero()[0]


def apply_people(df, people):
    """Add a column for each role, with the people of the rows that match each file, and their notes."""
    names = {role: {} for role in ROLES}  # {role: {row index: [person]}}
    notes = {}  # {row index: {(role, person): [note]}}
    matcher = FileMatcher(df)
    for row in people:
        indices = matcher.indices(row)
        if not len(indices):
            warn(f"{row['_source']}: no files match ({row['Role']}, {row['Person']})")
        for index in indices:
            listed = names[row['Role']].setdefault(index, [])
            if row['Person'] not in listed:
                listed.append(row['Person'])
            if row['Note']:
                texts = notes.setdefault(index, {}).setdefault((row['Role'], row['Person']), [])
                if row['Note'] not in texts:
                    texts.append(row['Note'])

    def notes_of(index):
        by_person = sorted(notes.get(index, {}).items(), key=lambda item: ROLES.index(item[0][0]))
        return NOTE_SEPARATOR.join(f"{role}: {person}: {', '.join(texts)}" for (role, person), texts in by_person)

    columns = {role: [NOTE_SEPARATOR.join(by_index.get(index, ())) for index in range(len(df))]
               for role, by_index in names.items()}
    columns[PEOPLE_NOTES] = [notes_of(index) for index in range(len(df))]
    return df.assign(**columns)


def load_products(path=PRODUCTS_CSV, index=None):
    """Curated LINC data products, e.g. Pathway atlas, each for the files a row matches."""
    products = []
    for row in load_curated_rows(path, index):
        row[PRODUCT] = row[PRODUCT].strip()
        if NOTE_SEPARATOR.strip() in row[PRODUCT]:
            warn(f"{row['_source']}: a product cannot contain {NOTE_SEPARATOR.strip()!r}: {row[PRODUCT]!r}")
            row[PRODUCT] = row[PRODUCT].replace(NOTE_SEPARATOR.strip(), ',')
        if row[PRODUCT]:
            products.append(row)
    return products


def apply_products(df, products):
    """Add a column with the products of the rows that match each file, in the order of the rows: a file can be in
    several, e.g. a template's microstructure maps."""
    listed = {}  # {row index: [product]}
    matcher = FileMatcher(df)
    for row in products:
        indices = matcher.indices(row)
        if not len(indices):
            warn(f"{row['_source']}: no files match ({row[PRODUCT]})")
        for index in indices:
            names = listed.setdefault(index, [])
            if row[PRODUCT] not in names:
                names.append(row[PRODUCT])
    return df.assign(**{PRODUCT: [NOTE_SEPARATOR.join(listed.get(index, ())) for index in range(len(df))]})


def natural_key(text):
    """Orders numbers by value: MF282 < MF283, slice9 < slice10."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', text)]


def main_modalities(df):
    """{identifier_key(label): the known modality of most of the subject's files}, for each identifier."""
    known = df[df['Modality'] != UNKNOWN]
    columns = [column for column in ('Subject', 'Internal identifier', 'Published identifier') if column in known]
    labels = pd.concat([known[[column, 'Modality']].set_axis(['Label', 'Modality'], axis=1) for column in columns])
    labels = labels[(labels['Label'] != '') & ~labels['Label'].str.lower().isin((PUBLISHED_PENDING, PUBLISHED_NONE))]
    counts = labels.assign(Key=labels['Label'].map(identifier_key)).groupby(['Key', 'Modality']).size()
    return {key: modality for (key, modality), _ in counts.sort_values(ascending=False).groupby(level=0).head(1).items()}


def people_section(row, modalities_by_subject):
    """The modality a row of curation/people.csv is about: its own, its files' (by extension or suffix) or else
    its subject's."""
    if row.get('Modality'):
        return row['Modality']
    for field in ('Extension', 'Suffix'):
        if row.get(field) in PEOPLE_SECTIONS:
            return PEOPLE_SECTIONS[row[field]]
    return modalities_by_subject.get(identifier_key(row.get('Subject', '')), '')


def order_people(path, df):
    """curation/people.csv's header and rows, in order: by subject (rows for every subject first), then modality
    (see people_section), then role. Rows that are otherwise equal keep their order, and so do their names."""
    header, *rows = list(csv.reader(io.StringIO(Path(path).read_text())))
    modalities_by_subject = main_modalities(df)

    def key(item):
        number, row = item
        fields = dict(zip(header, row))
        subject = fields.get('Subject', '')
        role = fields.get('Role', '')
        return (bool(subject), natural_key(subject), people_section(fields, modalities_by_subject).lower() or '~',
                ROLES.index(role) if role in ROLES else len(ROLES),
                fields.get('Archive', ''), fields.get('Dataset', ''),
                fields.get('Folder', ''), fields.get('Extension', ''), fields.get('Desc', ''), fields.get('Suffix', ''),
                number)

    return header, [row for _, row in sorted(enumerate(rows), key=key)]


def people_in_order(df, path=PEOPLE_CSV):
    if not os.path.exists(path):
        return True
    header, rows = order_people(path, df)
    return list(csv.reader(io.StringIO(Path(path).read_text()))) == [header] + rows


def sort_people(path=PEOPLE_CSV, assets=ASSETS_CSV):
    """Rewrite curation/people.csv in order (see order_people), with the subjects' modalities of the last run."""
    df = read_strings(assets, usecols=lambda column: column in {
        'Archive', 'Dataset', 'Path', 'Subject', 'Internal identifier', 'Published identifier', 'Modality', 'Note'})
    # e.g. MF283's light-sheet folders
    df = apply_mappings(df, load_mappings())
    header, rows = order_people(path, df)
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator='\n').writerows([header] + rows)
    Path(path).write_text(buffer.getvalue())
    print(f'{path}: {len(rows)} rows in order')


def summarize_unmapped(df, depth=UNMAPPED_FOLDER_DEPTH):
    """Folders with files of unknown modality, subject or species."""
    unknown = df[(df['Modality'] == UNKNOWN) | (df['Subject'] == UNKNOWN) | (df['Species'] == UNKNOWN)]
    folders = unknown['Path'].map(lambda path: '/'.join(path.split('/')[:-1][:depth]))
    return (unknown.assign(Folder=folders)
                   .groupby(['Archive', 'Dataset', 'Folder'])
                   .agg(**{"Files": ("Path", "size"),
                           "Size (GB)": ("Size (bytes)", gigabytes),
                           "Unknown modality": ("Modality", lambda values: int((values == UNKNOWN).sum())),
                           "Unknown subject": ("Subject", lambda values: int((values == UNKNOWN).sum())),
                           "Unknown species": ("Species", lambda values: int((values == UNKNOWN).sum())),
                           "Example": ("Path", "first")})
                   .reset_index())


def write_gzip(text, path):
    """Write text as a gzip file that git can store as a small change from the previous one: the compression restarts
    after about one line in 1000, chosen by the line's content, so unchanged stretches compress to the same bytes."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)  # 16: with a gzip header, without a time
    with open(path, 'wb') as file:
        for line in text.encode().splitlines(keepends=True):
            file.write(compressor.compress(line))
            if zlib.crc32(line) % 1000 == 0:
                file.write(compressor.flush(zlib.Z_FULL_FLUSH))
        file.write(compressor.flush())


def write_csvs(df, df_names, directory='./static', unmapped_path=UNMAPPED_CSV):
    path = f'{directory}/{os.path.basename(ASSETS_CSV)}'
    write_gzip(df.to_csv(index=False), path)
    size = os.path.getsize(path)
    print(f'{path}: {len(df)} files, {size / 1e6:.1f} MB', flush=True)
    if size > MAX_CSV_BYTES:
        raise RuntimeError(f'{path} is {size / 1e6:.0f} MB, too large to commit to GitHub')
    summarize_datasets(df, df_names).to_csv(f'{directory}/lincbrain_datasets.csv', index=False)
    summarize_unmapped(df).to_csv(unmapped_path, index=False)


if __name__ == "__main__" and sys.argv[1:] == ['--sort-people']:
    # After editing curation/people.csv
    sort_people()
elif __name__ == "__main__":
    cache = load_cache()
    assets, names = [], []
    for archive, config in ARCHIVES.items():
        token = os.environ.get(config['token_env'])
        if config['token_required'] and not token:
            raise RuntimeError(f"{config['token_env']} environment variable not set")

        client = ArchiveClient(config['api_url'], token)
        if token:
            client.check_token(config['token_env'])
        df_archive, df_archive_names = extract_assets(archive, client, config, cache)
        assets.append(df_archive)
        names.append(df_archive_names)

    mappings = load_mappings()
    df = apply_mappings(pd.concat(assets, ignore_index=True), mappings)
    # After the mappings, which can give a file's subject
    identifiers = load_identifiers()
    index = identifier_index(identifiers)
    df = apply_identifiers(df, index)
    df = apply_species(df, species_index(identifiers), mappings)
    df = apply_sample_names(df, load_sample_names(index=index))
    df = apply_people(df, load_people(index=index))
    df = apply_products(df, load_products(index=index))
    if not people_in_order(df):
        warn(f'{PEOPLE_CSV} is not in order: run python extract_metadata.py --sort-people')
    write_csvs(df, pd.concat(names, ignore_index=True))
