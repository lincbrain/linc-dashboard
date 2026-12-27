# Curation

`extract_metadata.py` works out each file's modality, subject and tissue
sample from its name (BIDS entities and suffixes), and its species from its
subject. When a name does not give the modality or subject, they are
"Unknown". These files map such files to curated values, give the species of
subjects that are not in the [identifier
mapping](#internal-and-published-identifiers), merge samples whose label is
spelled several ways, and list the people who worked on the files and the LINC
data products the files are part of, which file names do not give.

## `mappings.csv` (edited by hand)

One row per folder:

| Column | Meaning |
| --- | --- |
| `Archive` | `LINC` (lincbrain.org) or `DANDI` (dandiarchive.org) |
| `Dataset` | Dataset identifier, e.g. `001412` |
| `Folder` | Folder within the dataset; the mapping applies to every file under it. It can also be a single file. Empty for the whole dataset. |
| `Modality` | Modality for the folder's files of unknown modality, e.g. `Light-sheet microscopy` (see `modalities` in `extract_metadata.py`). Optional. |
| `Subject` | Subject for the folder's files of unknown subject, by either of its identifiers (e.g. `I74` or `Hb1`). Optional. |
| `Species` | Species for the folder's files whose subject is not in the identifier mapping, e.g. `Macaque`: one of the mapping's (`Human`, `Macaque`, `Mouse`), or `Beads` for samples of beads, e.g. `HRSCAPEBeads`. Optional. |
| `Note` | Shown on the dashboard for the files the mapping changes, e.g. `Needs renaming: add the _SPIM suffix`. Optional. A mapping with a note but no modality or subject adds the note to all of the folder's files. |

Mappings only replace "Unknown": a file whose name gives its modality or
subject keeps it. When several mappings match a file, the most specific folder
wins.

A file's species is its subject's in the identifier mapping (so M2's files
are `Macaque` wherever they are, and AG9-AY8's `Unknown`, as the mapping
gives), or else that of the most specific mapping with a species (e.g. a whole
dataset, for its files without a subject), or else `n/a` for files without a
subject (e.g. `dataset_description.json`; "No subject" on the dashboard) and
`Unknown` for the rest. Species apply after the mappings' subjects, and do not
change which files get a mapping's note. `extract_metadata.py` warns about
species that are not in the identifier mapping (or `Beads`), e.g. `macaque` for
`Macaque`. The dashboard lists `Beads` after the animals.

`extract_metadata.py` also adds notes itself, and a file can have several
(separated by `; `):

- `Missing OME-Zarr metadata: add multiscales to the root group`: OME-Zarr
  archives without OME-Zarr metadata, which viewers cannot open as images.
- `Not in a pipeline folder: move to derivatives/<pipeline>/`: derivatives
  under `derivatives/sub-<label>/` (or directly in `derivatives/`).
- `Missing derivatives description: add dataset_description.json to its
  pipeline folder`: derivatives in a `derivatives/<pipeline>/` folder that has
  no `dataset_description.json`.

- `Not in a subject folder: move to sourcedata/sub-<label>/`: source data
  outside a `sourcedata/sub-<label>/` folder.

- `Internal identifier <label>: rename to <identifier>` (or `published
  identifier pending`): files named with an internal identifier, e.g. `I80`,
  whose published identifier, e.g. `Ha1`, they should use instead (see
  [Internal and published identifiers](#internal-and-published-identifiers)).
  Subjects that are internal only get no note. On the dashboard, these notes
  link to the identifier mapping.

The two derivatives notes are why derivatives cannot be validated as
BIDS-Derivatives datasets. Source data is not validated as BIDS: it holds the
data before conversion, in any format.

## `samples.csv` (edited by hand)

A file's sample is the BIDS `sample-<label>` entity of its name (or else of the
nearest folder name), e.g. `slice079` for `sub-MF284_sample-slice079_...`.
Labels are only unique within a subject. One row per label to rename:

| Column | Meaning |
| --- | --- |
| `Archive` | `LINC` (lincbrain.org) or `DANDI` (dandiarchive.org) |
| `Dataset` | Dataset identifier, e.g. `001278` |
| `Subject` | Subject of the sample, by either of its identifiers (e.g. `I80` or `Ha1`). Empty for any subject of the dataset. |
| `Sample` | The label as it appears in file names, e.g. `lefthemi` |
| `Same as` | The label to show instead, e.g. `LeftHemi` |

For example, `sub-Hb1_sample-lefthemi_...` and `sub-Hb1_sample-LeftHemi_...`
are the same sample, so `lefthemi` is listed with `Same as` `LeftHemi`, and the
dashboard counts and filters them as one.

## `people.csv` (edited by hand)

Who did the surgeries (e.g. injections), stained the tissue, acquired the
data, annotated it and analyzed it. The dashboard can be filtered by person
and role, and lists each file's and dataset's people. One row per person and
role:

| Column | Meaning |
| --- | --- |
| `Dataset` | Only the files of this dataset, e.g. `001411`. Empty for every dataset. |
| `Folder` | Only the files under this folder (or this file), e.g. `derivatives/james`. Optional. |
| `Subject` | Only the files of this subject, by either of its identifiers (e.g. `I80` or `Ha1`). Optional. |
| `Modality` | Only the files of this modality, e.g. `PS-OCT`. Optional. |
| `Extension` | Only the files with this extension, as on the dashboard, e.g. `trk`; compressed files have their own, e.g. `trk.gz`. Optional. |
| `Desc` | Only the files with this BIDS `desc-` label, e.g. `gt` for `sub-PH1_stain-NEFH_seg-GM_desc-gt_SPIM.nii.gz`. Optional. |
| `Role` | `Surgery`, `Staining`, `Data acquisition`, `Annotation` or `Data analysis` |
| `Person` | The person's name, as it should appear on the dashboard |
| `Note` | Shown after the person's name on the dashboard, e.g. `blockface imaging` for `Nate (blockface imaging)`. Cannot contain `;`. Optional. |

A row applies to the files that match all of its non-empty columns, in every
dataset unless it names one, including datasets added later. For example,
`,,MF282,Light-sheet microscopy,,,Data acquisition,Jane Doe,` lists Jane Doe for
the acquisition of MF282's light-sheet files, `,,,HiP-CT,,,Data acquisition,Jane Doe,`
for the acquisition of all HiP-CT files, and `,,,,trk,,Data analysis,Jane Doe,`
for the analysis of all `.trk` tractograms.

To limit rows further, add any of these columns:

| Column | Meaning |
| --- | --- |
| `Archive` | `LINC` (lincbrain.org) or `DANDI` (dandiarchive.org) |
| `Sample` | Sample, as shown on the dashboard (after `samples.csv`), e.g. `slice079` |
| `Stain` | BIDS `stain-` label, e.g. `LY` |
| `Suffix` | BIDS suffix at the end of the file name, before the extension, e.g. `DF` for `sub-MR243_stain-LY_DF.ome.zarr` |
| `Name` | A pattern for the file name, ignoring case: `*` stands for any characters and `?` for one, e.g. `*_desc-SANDI*` for `template_res-250um_desc-SANDI_frac1.nii.gz` |

Rows add up: a file lists everyone whose rows match it, in the order of the
rows. Spell each name the same way in every row: the dashboard filters by the
exact name. `extract_metadata.py` warns about rows with an unknown role or
modality, and rows that match no files. It writes a column for each role to
`lincbrain_assets.csv.gz`, with the people separated by `; `, and a `People notes`
column with their notes (e.g. `Data acquisition: Nate: blockface imaging`). In
the Datasets table, a note shows only when it is the same for all of the
person's files in that role.

The rows are ordered by subject (rows for every subject first), then modality,
then role. A row without a modality goes with the modality of its files'
extension (`.trk` tractograms with `Diffusion MRI`), or else with its
subject's main modality; rows with neither, e.g. for a folder, come last. After editing the file, put it back in order with:

```bash
python extract_metadata.py --sort-people
```

It keeps the order of the names within each group, which is the order the
dashboard lists them in. Each run of `extract_metadata.py` warns if the file
is out of order.

## `products.csv` (edited by hand)

The LINC data products the files are part of, such as the pathway atlas and the
microstructure maps (see the [LINC Gallery](https://gallery.lincbrain.org)).
The dashboard can be filtered by product, or by the files in any product or in
none, and lists each file's and dataset's products. One row per product and set
of files:

| Column | Meaning |
| --- | --- |
| `Dataset` | Only the files of this dataset, e.g. `001372`. Empty for every dataset. |
| `Folder` | Only the files under this folder (or this file), e.g. `derivatives/template`. Optional. |
| `Subject` | Only the files of this subject, by either of its identifiers (e.g. `I80` or `Ha1`). Optional. |
| `Modality` | Only the files of this modality, e.g. `Diffusion MRI`. Optional. |
| `Extension` | Only the files with this extension, as on the dashboard, e.g. `trk`. Optional. |
| `Name` | Only the files whose name matches this pattern, ignoring case: `*` stands for any characters and `?` for one, e.g. `*_atlas-BGPathwaysMaffei2026_*`. Optional. |
| `Product` | The product, as it should appear on the dashboard, e.g. `Pathway atlas`. Cannot contain `;`. |

As in [`people.csv`](#peoplecsv-edited-by-hand), a row applies to the files
that match all of its non-empty columns, in every dataset unless it names one,
including files added later. It can also have `people.csv`'s `Archive`,
`Sample`, `Stain`, `Suffix` and `Desc` columns. For example,
`,,,,,*_tract-*,Pathway atlas` puts the tractograms named with a `tract-`
entity in the pathway atlas, e.g.
`sub-Ha1_sample-RightHemi_space-orig_tract-STNvlPFC_track-ifod_tractogram.trk`,
and `001372,derivatives/template,,,,,Macaque template` puts the files under
DANDI:001372's `derivatives/template/` in the macaque template.

Rows add up: a file can be in several products, e.g. the template's SANDI maps
are in `Macaque template` and `Microstructure`. Spell each product the same way
in every row: the dashboard filters by the exact name. `extract_metadata.py`
warns about rows that match no files, and writes each file's products to a
`Product` column of `lincbrain_assets.csv.gz`, separated by `; ` (and each
dataset's to `lincbrain_datasets.csv`, separated by `,`).

## `unmapped.csv` (generated)

Written by each run of `extract_metadata.py`: the folders (up to three levels
deep) that still have files of unknown modality, subject or species, with the
number of such files, their size and an example. Use it to find folders to add
to `mappings.csv`.

## Internal and published identifiers

Subjects can be named with an internal identifier (e.g. `I80`) or a published
one (e.g. `Ha1`). The [identifier
mapping](https://docs.lincbrain.org/data/identifiers/) in the LINC Docs gives
both, and each subject's species; `extract_metadata.py` reads it on each run,
so edit it there. The dashboard can be filtered by species, and the
`Species` column of `lincbrain_assets.csv.gz` gives each file's (for subjects not
in the mapping, see [`mappings.csv`](#mappingscsv-edited-by-hand)).

Each run merges a subject's identifiers into one, so that the dashboard counts,
lists and filters the subject once on every page: its published identifier, or
else its first internal one (`I35`, whose published identifier is pending;
`MN131` for `CB1-SH2a`, which is internal only). A subject whose internal
identifier is pending, e.g. `M3`, has `Pending` as its internal one. Identifiers are compared
ignoring case and punctuation (`CB1-SH2a` is `CB1SH2a`), after the mappings in
`mappings.csv`.

For files whose subject is in the identifier mapping, the `Subject` column of
`lincbrain_assets.csv.gz` has the merged identifier, and the `Internal identifier`
and `Published identifier` columns have both. The dashboard shows the merged
identifier, e.g. `Ha1` (with the files named `I80`) or `I35`; on the Overview
and Datasets pages, hovering a published identifier shows `Internal ID: I80`.
The Files page's
Subject column gives both, as `Published ID: Ha1` and `Internal ID: I80`, and
its Subject dropdown lists `Ha1/I80`.
Files named with an internal identifier also get a note, unless the subject is
internal only.
