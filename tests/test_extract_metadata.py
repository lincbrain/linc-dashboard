"""Tests of extract_metadata.py: curation/people.csv and products.csv, mappings, modalities and species. Run
with: pytest"""
import csv
import gzip
import io
import random
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extract_metadata as em  # noqa: E402

ROLE_COLUMNS = list(em.ROLES)


def files(*rows):
    """A file list like the extraction's, from (archive, dataset, path, subject, sample, modality, stain) tuples."""
    records = []
    for archive, dataset, path, subject, sample, modality, stain in rows:
        records.append({'Archive': archive, 'Dataset': dataset, 'Path': path, 'Subject': subject,
                        'Internal identifier': '', 'Published identifier': '', 'Sample': sample,
                        'Stain': stain, 'Modality': modality, 'Size (bytes)': '1',
                        'Extension': em.parse_extension(path), 'Note': ''})
    return pd.DataFrame(records)


FILES = files(
    ('DANDI', '001412', 'rawdata/sub-MF282/micr/sub-MF282_sample-s1_stain-LY_SPIM.ome.zarr', 'MF282', 's1',
     'Light-sheet microscopy', 'LY'),
    ('DANDI', '001412', 'rawdata/sub-MF282/micr/sub-MF282_sample-s2_SPIM.ome.zarr', 'MF282', 's2',
     'Light-sheet microscopy', ''),
    ('DANDI', '001412', 'derivatives/sub-MF282/stitched/x.ome.zarr', 'MF282', '', 'Unknown', ''),
    ('DANDI', '001412', 'rawdata/sub-MF282/oct/sub-MF282_OCT.nii.gz', 'MF282', '', 'PS-OCT', ''),
    ('DANDI', '001372', 'derivatives/sub-MF282/dwi/sub-MF282_dwi.nii.gz', 'MF282', '', 'Diffusion MRI', ''),
    ('LINC', '000005', 'derivatives/dwi/sub-I58/tracts.trk', 'Hb0', '', 'Unknown', ''),
    ('LINC', '000005', 'derivatives/dwi/sub-I58/tracts.trk.gz', 'Hb0', '', 'Unknown', ''),
    ('LINC', '000049', 'derivatives/uCT/sub-I74/sub-I74_chunk-1_uCT.tif', 'Hb1', '', 'Micro-CT', ''),
    ('LINC', '000003', 'derivatives/pipeline/sub-MR256/a.nii.gz', 'MR256', '', 'Unknown', ''),
    ('LINC', '000003', 'derivatives/pipeline2/sub-MR256/b.nii.gz', 'MR256', '', 'Unknown', ''),
    ('DANDI', '002048', 'derivatives/micr/sub-PH1/sub-PH1_stain-NEFH_seg-GM_desc-gt_SPIM.nii.gz', 'PH1', '', 'Light-sheet microscopy', 'NEFH'),
    ('DANDI', '002048', 'derivatives/micr/sub-PH1/sub-PH1_stain-NEFH_seg-GM_desc-raw_SPIM.nii.gz', 'PH1', '', 'Light-sheet microscopy', 'NEFH'),
)


def write(tmp_path, text, name='people.csv'):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def people(tmp_path, text, index=None, df=FILES):
    return em.apply_people(df, em.load_people(write(tmp_path, text), index=index))


# -- matching ----------------------------------------------------------------------------------------------------

def test_every_role_gets_a_column_even_without_rows(tmp_path):
    out = people(tmp_path, 'Subject,Modality,Extension,Role,Person,Note\n')
    assert ROLE_COLUMNS == ['Surgery', 'Staining', 'Data acquisition', 'Annotation', 'Data analysis']
    assert all(column in out for column in ROLE_COLUMNS + ['People notes'])
    assert (out[ROLE_COLUMNS] == '').all().all()
    assert list(out.columns[:len(FILES.columns)]) == list(FILES.columns)  # existing columns untouched


def test_missing_people_csv_gives_empty_columns(tmp_path):
    out = em.apply_people(FILES, em.load_people(str(tmp_path / 'absent.csv')))
    assert (out[ROLE_COLUMNS] == '').all().all()


@pytest.mark.parametrize('header,value,expected_rows', [
    ('Subject', 'MF282', [0, 1, 2, 3, 4]),
    ('Modality', 'Light-sheet microscopy', [0, 1, 10, 11]),
    ('Extension', 'trk', [5]),
    ('Extension', 'trk.gz', [6]),
    ('Archive', 'LINC', [5, 6, 7, 8, 9]),
    ('Subject', 'PH1', [10, 11]),
    ('Dataset', '001372', [4]),
    ('Folder', 'derivatives/pipeline', [8]),  # not pipeline2: a folder is a whole path segment
    ('Sample', 's2', [1]),
    ('Stain', 'LY', [0]),
    ('Suffix', 'uCT', [7]),
    ('Desc', 'gt', [10]),
    ('Desc', 'raw', [11]),
    ('Name', '*_desc-GT_*', [10]),  # ignoring case
    ('Name', 'tracts.trk*', [5, 6]),
])
def test_each_column_narrows_the_files(tmp_path, header, value, expected_rows):
    out = people(tmp_path, f'{header},Role,Person\n{value},Data analysis,A\n')
    assert list(out.index[out['Data analysis'] == 'A']) == expected_rows


def test_columns_combine_with_and(tmp_path):
    out = people(tmp_path, 'Subject,Modality,Role,Person\nMF282,Light-sheet microscopy,Staining,Z\n')
    assert list(out.index[out.Staining == 'Z']) == [0, 1]


def test_archive_and_dataset_combine_with_folder(tmp_path):
    out = people(tmp_path, 'Archive,Dataset,Folder,Role,Person\nDANDI,001412,derivatives,Data analysis,A\n')
    assert list(out.index[out['Data analysis'] == 'A']) == [2]


def test_a_row_with_no_match_columns_covers_every_file(tmp_path):
    out = people(tmp_path, 'Role,Person\nSurgery,S\n')
    assert (out.Surgery == 'S').all()


def test_rows_add_up_in_row_order_without_duplicates(tmp_path):
    out = people(tmp_path, 'Subject,Modality,Role,Person\n'
                           'MF282,Light-sheet microscopy,Data analysis,James\n'
                           ',Light-sheet microscopy,Data analysis,Yael\n'
                           'MF282,,Data analysis,James\n'  # James again: listed once
                           'MF282,Light-sheet microscopy,Data analysis,Anastasia\n')
    assert out.loc[0, 'Data analysis'] == 'James; Yael; Anastasia'
    assert out.loc[2, 'Data analysis'] == 'James'  # MF282, not light-sheet


def test_roles_go_to_their_own_columns(tmp_path):
    out = people(tmp_path, 'Subject,Role,Person\nMF282,Surgery,S\nMF282,Data acquisition,E\n')
    assert out.loc[0, 'Surgery'] == 'S' and out.loc[0, 'Data acquisition'] == 'E'
    assert out.loc[0, 'Staining'] == '' and out.loc[5, 'Surgery'] == ''


def test_subject_by_either_identifier(tmp_path):
    df = files(('DANDI', '001278', 'rawdata/sub-I80/a.zarr', 'Ha1', '', 'HiP-CT', ''),
               ('DANDI', '001278', 'rawdata/sub-Hb1/b.zarr', 'Hb1', '', 'HiP-CT', ''))
    index = em.identifier_index([(['I80'], 'Ha1'), (['I74'], 'Hb1')])
    out = people(tmp_path, 'Subject,Role,Person\nI80,Data acquisition,A\nHb1,Data acquisition,B\n', index, df)
    assert list(out['Data acquisition']) == ['A', 'B']


def test_names_are_trimmed_and_empty_names_skipped(tmp_path):
    out = people(tmp_path, 'Subject,Role,Person\nMF282,Surgery,  Suzanne  \nMF282,Surgery,\n')
    assert out.loc[0, 'Surgery'] == 'Suzanne'


def test_notes_do_not_change_who_is_listed(tmp_path):
    with_note = people(tmp_path, 'Subject,Role,Person,Note\nMF282,Surgery,S,Some note\n')
    without = people(tmp_path, 'Subject,Role,Person\nMF282,Surgery,S\n')
    assert with_note[ROLE_COLUMNS].equals(without[ROLE_COLUMNS])
    assert (without['People notes'] == '').all()


def test_notes_column(tmp_path):
    out = people(tmp_path, 'Subject,Modality,Role,Person,Note\n'
                           'MF282,Light-sheet microscopy,Data analysis,James,\n'
                           'MF282,Light-sheet microscopy,Data acquisition,Nate, Blockface imaging \n'
                           'MF282,Light-sheet microscopy,Staining,Zhuhao,Post sectioning: slices 1-9\n'
                           'MF282,,Data acquisition,Nate,Blockface imaging\n'   # same note again: once
                           'MF282,,Data acquisition,Nate,Second note\n')
    assert out.columns[-1] == 'People notes'
    # Roles in pipeline order; notes trimmed, deduplicated and joined; colons kept in the note
    assert out.loc[0, 'People notes'] == ('Staining: Zhuhao: Post sectioning: slices 1-9; '
                                          'Data acquisition: Nate: Blockface imaging, Second note')
    assert out.loc[2, 'People notes'] == 'Data acquisition: Nate: Blockface imaging, Second note'  # not light-sheet
    assert out.loc[5, 'People notes'] == ''


def test_a_note_with_a_semicolon_is_warned_about(tmp_path, capsys):
    out = people(tmp_path, 'Subject,Role,Person,Note\nMF282,Surgery,S,a; b\n')
    assert 'cannot contain' in capsys.readouterr().out
    assert out.loc[0, 'People notes'] == 'Surgery: S: a, b'


# -- warnings ----------------------------------------------------------------------------------------------------

def test_unknown_role_is_warned_about_and_skipped(tmp_path, capsys):
    out = people(tmp_path, 'Subject,Role,Person\nMF282,Imaging,X\n')
    assert "unknown role 'Imaging'" in capsys.readouterr().out
    assert (out[ROLE_COLUMNS] == '').all().all()


def test_unknown_modality_is_warned_about(tmp_path, capsys):
    people(tmp_path, 'Modality,Role,Person\nMRI,Data acquisition,X\n')
    output = capsys.readouterr().out
    assert "unknown modality 'MRI'" in output
    assert 'line 2: no files match (Data acquisition, X)' in output


def test_rows_that_match_nothing_are_warned_about_with_their_line(tmp_path, capsys):
    people(tmp_path, 'Subject,Role,Person\nMF282,Surgery,S\nNOPE,Surgery,T\n')
    output = capsys.readouterr().out
    assert 'line 3: no files match (Surgery, T)' in output and 'line 2' not in output


# -- modalities --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('name,modality', [
    ('sub-X_stain-LY_DF.ome.zarr', 'Dark-field microscopy'),
    ('sub-X_stain-LY_DF_mask.ome.zarr', 'Dark-field microscopy'),
    ('mf162LY_c13_s01nDF.jp2', 'Dark-field microscopy'),
    ('sub-X_desc-CSD+fodf+l0.nii.gz', 'Unknown'),
    ('sub-X_desc-CSD_ODFs.nii.gz', 'Unknown'),
    ('sub-X_desc-ODF.nii.gz', 'Unknown'),
    ('report.pdf', 'Unknown'),
    ('sub-X_dwi_tractography-report.pdf', 'Diffusion MRI'),
    ('template_desc-photographedfraction_photo.nii.gz', 'Blockface photo'),
    ('sub-I58_chunk-0001_uCT.tiff', 'Micro-CT'),
    ('sub-Hb1_desc-masked_uCT.ome.zarr', 'Micro-CT'),
    ('sub-Hb1_space-XPCT_desc-nonrigid_uCT.nii.gz', 'HiP-CT'),  # XPCT comes first
    ('sample18_structure_tensor.ome.zarr', 'Unknown'),
    ('sub-X_uct.tif', 'Unknown'),  # uCT as written
    ('sub-X_OCT.nii.gz', 'PS-OCT'),
    ('sub-X_XPCT.ome.zarr', 'HiP-CT'),
    ('sub-X_SPIM.ome.zarr', 'Light-sheet microscopy'),
    ('sub-X_photo.tif', 'Blockface photo'),
    ('sub-X_dwi.bval', 'Diffusion MRI'),
])
def test_parse_modality(name, modality):
    assert em.parse_modality(f'rawdata/sub-X/{name}') == modality


@pytest.mark.parametrize('path,modality', [
    ('derivatives/sub-Hb1/dwi/sub-Hb1_space-XPCT_desc-CSD_tractography.trk', 'Diffusion MRI'),  # not HiP-CT
    ('derivatives/dwi/sub-I58/lh/STN-GPi_b0.trk', 'Diffusion MRI'),
    ('derivatives/dwi-20251106/sub-I58/tracts.trk.gz', 'Diffusion MRI'),
    ('derivatives/tracts/sub-X/tracts.trk', 'Unknown'),  # not in a dwi folder
    ('derivatives/dwiprep/sub-X/tracts.trk', 'Unknown'),  # dwiprep is not a dwi folder
    ('derivatives/sub-X/dwi/sub-X_space-XPCT_FA.nii.gz', 'HiP-CT'),  # only tractograms
    ('derivatives/sub-X/dwi.trk', 'Diffusion MRI'),  # the name says dwi
])
def test_tractograms_in_a_dwi_folder_are_diffusion_mri(path, modality):
    assert em.parse_modality(path) == modality


def test_micro_ct_is_a_known_modality():
    assert 'Micro-CT' in em.modalities.values()


@pytest.mark.parametrize('path,suffix', [
    ('a/sub-I58_chunk-0001_uCT.tiff', 'uCT'),
    ('a/sub-X_stain-LY_DF.ome.zarr', 'DF'),
    ('a/README', 'README'),
    ('dataset_description.json', 'description'),
])
def test_name_suffix(path, suffix):
    assert em.name_suffix(path) == suffix


# -- ordering ----------------------------------------------------------------------------------------------------

ORDERED = """Subject,Modality,Extension,Role,Person,Note
,Diffusion MRI,,Data acquisition,Ting,
,,trk,Data analysis,Chiara,
,,trk,Data analysis,Anastasia,
,HiP-CT,,Data acquisition,Claire,
MF2,,,Surgery,Suzanne,
MF2,Light-sheet microscopy,,Data acquisition,Nate,
MF2,PS-OCT,,Data analysis,Guillem,
MF10,Light-sheet microscopy,,Staining,Zhuhao,
MF10,Light-sheet microscopy,,Data analysis,Yael,
MF10,Light-sheet microscopy,,Data analysis,James,
"""

SUBJECT_FILES = files(
    ('D', '1', 'a/sub-MF2/x_SPIM.zarr', 'MF2', '', 'Light-sheet microscopy', ''),
    ('D', '1', 'a/sub-MF2/y_SPIM.zarr', 'MF2', '', 'Light-sheet microscopy', ''),
    ('D', '1', 'a/sub-MF2/z_OCT.nii', 'MF2', '', 'PS-OCT', ''),
    ('D', '1', 'a/sub-MF10/x_SPIM.zarr', 'MF10', '', 'Light-sheet microscopy', ''),
)


def rows_of(path):
    return list(csv.reader(open(path)))


def test_order_people_keeps_an_ordered_file(tmp_path):
    path = write(tmp_path, ORDERED)
    header, rows = em.order_people(path, SUBJECT_FILES)
    assert [header] + rows == rows_of(path)
    assert em.people_in_order(SUBJECT_FILES, path)


def test_order_people_restores_groups_and_keeps_names_in_order(tmp_path):
    header, *rows = rows_of(write(tmp_path, ORDERED))
    for seed in range(20):
        shuffled = rows[:]
        random.Random(seed).shuffle(shuffled)
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator='\n').writerows([header] + shuffled)
        path = write(tmp_path, buffer.getvalue(), f'shuffled{seed}.csv')
        assert not em.people_in_order(SUBJECT_FILES, path) or shuffled == rows
        _, ordered = em.order_people(path, SUBJECT_FILES)
        person = header.index('Person')
        group = lambda row: tuple(row[:person] + row[person + 1:])  # everything but the person  # noqa: E731
        assert [group(r) for r in ordered] == sorted([group(r) for r in rows], key=[group(r) for r in rows].index)
        # Within a group, names keep their shuffled order
        for key in {group(r) for r in rows}:
            assert [r[4] for r in ordered if group(r) == key] == [r[4] for r in shuffled if group(r) == key]


def test_rows_for_every_subject_come_first_and_subjects_in_natural_order(tmp_path):
    _, rows = em.order_people(write(tmp_path, ORDERED), SUBJECT_FILES)
    subjects = [r[0] for r in rows]
    assert subjects == [''] * 4 + ['MF2'] * 3 + ['MF10'] * 3  # MF2 before MF10


def test_rows_without_a_modality_take_their_extensions_or_subjects(tmp_path):
    main = em.main_modalities(SUBJECT_FILES)
    assert main[em.identifier_key('MF2')] == 'Light-sheet microscopy'  # 2 light-sheet vs 1 PS-OCT
    assert em.people_section({'Extension': 'trk'}, main) == 'Diffusion MRI'
    assert em.people_section({'Subject': 'MF2'}, main) == 'Light-sheet microscopy'
    assert em.people_section({'Subject': 'MF2', 'Modality': 'PS-OCT'}, main) == 'PS-OCT'
    assert em.people_section({'Subject': 'NOPE'}, main) == ''


def test_roles_follow_the_pipeline_within_a_subject_and_modality(tmp_path):
    text = ('Subject,Modality,Role,Person\nA,PS-OCT,Data analysis,G\nA,PS-OCT,Annotation,C\n'
            'A,PS-OCT,Data acquisition,H\nA,PS-OCT,Staining,Z\nA,PS-OCT,Surgery,S\n')
    df = files(('D', '1', 'a/sub-A/x_OCT.nii', 'A', '', 'PS-OCT', ''))
    _, rows = em.order_people(write(tmp_path, text), df)
    assert [r[2] for r in rows] == ['Surgery', 'Staining', 'Data acquisition', 'Annotation', 'Data analysis']


def test_sort_people_rewrites_the_file(tmp_path):
    assets = tmp_path / 'assets.csv'
    SUBJECT_FILES.to_csv(assets, index=False)
    header, *rows = rows_of(write(tmp_path, ORDERED))
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator='\n').writerows([header] + rows[::-1])
    path = write(tmp_path, buffer.getvalue(), 'reversed.csv')
    em.sort_people(path, str(assets))
    _, expected = em.order_people(path, SUBJECT_FILES)
    assert rows_of(path)[1:] == expected
    assert em.people_in_order(SUBJECT_FILES, path)
    before = open(path).read()
    em.sort_people(path, str(assets))  # idempotent
    assert open(path).read() == before


# -- single files as folders ---------------------------------------------------------------------------------------

def test_a_people_folder_can_be_a_single_file(tmp_path):
    out = people(tmp_path, 'Folder,Role,Person\nderivatives/pipeline/sub-MR256/a.nii.gz,Data analysis,A\n')
    assert list(out.index[out['Data analysis'] == 'A']) == [8]


def test_a_mapping_folder_can_be_a_single_file(tmp_path):
    mappings = write(tmp_path, 'Archive,Dataset,Folder,Modality,Subject,Note\n'
                               'LINC,000003,derivatives/pipeline/sub-MR256/a.nii.gz,,,Remove\n'
                               'LINC,000003,derivatives/pipeline2,Diffusion MRI,,\n', 'mappings.csv')
    out = em.apply_mappings(FILES, em.load_mappings(mappings))
    assert list(out.index[out.Note == 'Remove']) == [8]
    assert list(out.index[out.Modality == 'Diffusion MRI']) == [4, 9]  # 4 already was


# -- species -------------------------------------------------------------------------------------------------------

IDENTIFIERS_MD = '''# Identifier mapping

| Internal Identifier                    | Published Identifier | Species |
| -------------------------------------- | -------------------- | ------- |
| I80                                    | Ha1                  | Human   |
| I35                                    | Pending              | Human   |
| MF284                                  | M2                   | Macaque |
| MN131 (DANDI)<br>CB1-SH2a (Wu Lab)     | Internal only        | Macaque |
| MF282 (DANDI)<br>CB1-SH3c (Wu Lab)     | Internal only        | Macaque |
| AG9AY5E                                | Internal only        | Mouse   |
| Pending                                | M3                   | Macaque |
| AG9-AY8                                | Internal only        | Unknown |
'''


def species_files(*rows):
    """Files from (archive, dataset, path, subject) tuples, after the identifier mapping."""
    df = files(*[(archive, dataset, path, subject, '', 'Unknown', '') for archive, dataset, path, subject in rows])
    identifiers = em.parse_identifiers(IDENTIFIERS_MD)
    return em.apply_identifiers(df, em.identifier_index(identifiers)), identifiers


def species(tmp_path, df, identifiers, text='Archive,Dataset,Folder,Modality,Subject,Species,Note\n'):
    mappings = em.load_mappings(write(tmp_path, text, 'mappings.csv'))
    return list(em.apply_species(df, em.species_index(identifiers), mappings)['Species'])


def test_parse_identifiers_reads_the_species():
    assert em.parse_identifiers(IDENTIFIERS_MD)[:2] == [(['I80'], 'Ha1', 'Human'), (['I35'], 'Pending', 'Human')]


def test_a_pending_internal_identifier_is_not_an_identifier():
    identifiers = em.parse_identifiers(IDENTIFIERS_MD)
    assert ([], 'M3', 'Macaque') in identifiers
    index = em.identifier_index(identifiers)
    assert index['m3'] == ('M3', 'Pending', 'M3') and 'pending' not in index
    assert em.species_index(identifiers)['m3'] == 'Macaque' and 'pending' not in em.species_index(identifiers)


def test_parse_identifiers_without_a_species_column():
    markdown = '| Internal identifier | Published identifier |\n| --- | --- |\n| I80 | Ha1 |\n'
    assert em.parse_identifiers(markdown) == [(['I80'], 'Ha1', '')]
    assert em.species_index(em.parse_identifiers(markdown)) == {}


def test_species_of_subjects_named_with_either_identifier(tmp_path):
    df, identifiers = species_files(
        ('DANDI', '001278', 'rawdata/sub-I80/a.zarr', 'I80'),
        ('DANDI', '001278', 'rawdata/sub-Ha1/b.zarr', 'Ha1'),
        ('LINC', '000005', 'rawdata/sub-I35/c.zarr', 'I35'),
        ('DANDI', '001412', 'rawdata/sub-CB1SH2a/d.zarr', 'CB1SH2a'),
        ('DANDI', '001412', 'rawdata/sub-AG9AY5E/e.zarr', 'AG9AY5E'),
        ('DANDI', '001412', 'rawdata/sub-MF284/f.zarr', 'MF284'),
    )
    assert species(tmp_path, df, identifiers) == ['Human', 'Human', 'Human', 'Macaque', 'Mouse', 'Macaque']


def test_mappings_give_the_species_of_other_files(tmp_path):
    df, identifiers = species_files(
        ('LINC', '000003', 'rawdata/sub-MR256/a.tif', 'MR256'),
        ('LINC', '000003', 'dataset_description.json', 'n/a'),
        ('DANDI', '001412', 'rawdata/sub-mouse2025/b.zarr', 'mouse2025'),
        ('DANDI', '001412', 'rawdata/sub-mouse2025.zarr', 'mouse2025'),
        ('DANDI', '001412', 'rawdata/sub-testscan/c.zarr', 'testscan'),
        ('DANDI', '001412', 'dataset_description.json', 'n/a'),
        ('DANDI', '001412', 'derivatives/james/d.zarr', 'Unknown'),
    )
    text = ('Archive,Dataset,Folder,Modality,Subject,Species,Note\n'
            'LINC,000003,,,,Macaque,\n'
            'DANDI,001412,rawdata/sub-mouse2025,,,Mouse,\n')
    # Not sub-mouse2025.zarr, beside the folder
    assert species(tmp_path, df, identifiers, text) == ['Macaque', 'Macaque', 'Mouse', 'Unknown', 'Unknown', 'n/a',
                                                        'Unknown']


def test_the_identifier_mapping_wins_over_the_mappings(tmp_path):
    # e.g. M2's file in the human scratch dataset
    df, identifiers = species_files(('DANDI', '001769', 'rawdata/noahdata/sub-MF284_a.zarr', 'MF284'),
                                    ('DANDI', '001769', 'rawdata/noahdata/b.zarr', 'misctissue'))
    text = 'Archive,Dataset,Folder,Modality,Subject,Species,Note\nDANDI,001769,,,,Human,\n'
    assert species(tmp_path, df, identifiers, text) == ['Macaque', 'Human']


def test_an_unknown_species_in_the_identifier_mapping_wins_over_the_mappings(tmp_path):
    df, identifiers = species_files(('DANDI', '001769', 'rawdata/sub-AG9AY8/a.zarr', 'AG9AY8'),
                                    ('DANDI', '001769', 'rawdata/sub-M3/b.zarr', 'M3'))
    text = 'Archive,Dataset,Folder,Modality,Subject,Species,Note\nDANDI,001769,,,,Human,\n'
    assert species(tmp_path, df, identifiers, text) == ['Unknown', 'Macaque']
    assert list(df['Internal identifier']) == ['AG9AY8', 'Pending']


def test_the_most_specific_mapping_wins(tmp_path):
    df, identifiers = species_files(('DANDI', '001769', 'rawdata/MouseBrainTest/a.zarr', 'Unknown'),
                                    ('DANDI', '001769', 'rawdata/b.zarr', 'Unknown'))
    text = ('Archive,Dataset,Folder,Modality,Subject,Species,Note\n'
            'DANDI,001769,,,,Human,\n'
            'DANDI,001769,rawdata/MouseBrainTest,,,Mouse,\n')
    assert species(tmp_path, df, identifiers, text) == ['Mouse', 'Human']


def test_a_species_only_mapping_leaves_modalities_subjects_and_notes_alone(tmp_path):
    mappings = em.load_mappings(write(tmp_path, 'Archive,Dataset,Folder,Modality,Subject,Species,Note\n'
                                                'LINC,000003,,,,Macaque,\n', 'mappings.csv'))
    out = em.apply_mappings(FILES, mappings)
    assert out.equals(FILES)


def test_mappings_without_a_species_column(tmp_path):
    df, identifiers = species_files(('LINC', '000003', 'rawdata/sub-MR256/a.tif', 'MR256'),
                                    ('DANDI', '001278', 'rawdata/sub-I80/a.zarr', 'I80'))
    assert species(tmp_path, df, identifiers, 'Archive,Dataset,Folder,Modality,Subject,Note\n') == ['Unknown', 'Human']


def test_a_species_not_in_the_identifier_mapping_is_warned_about(tmp_path, capsys):
    df, identifiers = species_files(('LINC', '000003', 'rawdata/sub-MR256/a.tif', 'MR256'))
    text = 'Archive,Dataset,Folder,Modality,Subject,Species,Note\nLINC,000003,rawdata,,,macaque,\n'
    assert species(tmp_path, df, identifiers, text) == ['macaque']
    assert "species 'macaque' for LINC:000003/rawdata is not one of the identifier mapping's" in capsys.readouterr().out


def test_a_mapping_s_subject_by_another_lab_s_identifier_gets_its_species(tmp_path):
    # CB1-SH3c is the Wu Lab's identifier for MF282
    identifiers = em.parse_identifiers(IDENTIFIERS_MD)
    df = files(('DANDI', '001412', 'derivatives/james/stitched/CB1_SH3c_CH2.ome.zarr', 'Unknown', '', 'Unknown', ''))
    text = ('Archive,Dataset,Folder,Modality,Subject,Species,Note\n'
            'DANDI,001412,derivatives/james/stitched/CB1_SH3c_CH2.ome.zarr,,CB1-SH3c,,\n')
    mappings = em.load_mappings(write(tmp_path, text, 'mappings.csv'))
    df = em.apply_identifiers(em.apply_mappings(df, mappings), em.identifier_index(identifiers))
    out = em.apply_species(df, em.species_index(identifiers), mappings)
    assert out.loc[0, ['Subject', 'Internal identifier', 'Species', 'Note']].tolist() == ['MF282', 'CB1-SH3c', 'Macaque', '']


def test_beads_are_not_warned_about(tmp_path, capsys):
    df, identifiers = species_files(('DANDI', '001412', 'rawdata/sub-HRSCAPEBeads/a.ome.zarr', 'HRSCAPEBeads'))
    text = 'Archive,Dataset,Folder,Modality,Subject,Species,Note\nDANDI,001412,rawdata/sub-HRSCAPEBeads,,,Beads,\n'
    assert species(tmp_path, df, identifiers, text) == ['Beads']
    assert 'warning' not in capsys.readouterr().out


def test_datasets_and_unmapped_folders_count_species():
    df, identifiers = species_files(('LINC', '000003', 'rawdata/sub-MR256/a.tif', 'MR256'),
                                    ('LINC', '000003', 'rawdata/sub-MF284/b.tif', 'MF284'))
    df = em.apply_species(df, em.species_index(identifiers), [])
    names = pd.DataFrame([{'Archive': 'LINC', 'Dataset': '000003', 'Name': 'Macaques'}])
    df = df.assign(**{'Modality': 'Light-sheet microscopy', 'Size (bytes)': 1, 'Uploaded': '2025-01-01', 'Product': ''})
    assert em.summarize_datasets(df, names).loc[0, 'Species'] == 'Unknown,Macaque'
    unmapped = em.summarize_unmapped(df)
    assert list(unmapped['Folder']) == ['rawdata/sub-MR256'] and list(unmapped['Unknown species']) == [1]


# -- products ------------------------------------------------------------------------------------------------------

PRODUCT_FILES = files(
    ('DANDI', '001278', 'derivatives/sub-Ha1/dwi/sub-Ha1_sample-RightHemi_atlas-BGPathwaysMaffei2026_space-orig_track-ifod_tractogram.trk',
     'Ha1', 'RightHemi', 'Diffusion MRI', ''),
    ('DANDI', '001278', 'derivatives/sub-Ha1/dwi/sub-Ha1_sample-RightHemi_space-orig_tract-STNvlPFC_track-ifod_tractogram.trk',
     'Ha1', 'RightHemi', 'Diffusion MRI', ''),
    ('DANDI', '001278', 'derivatives/sub-Hb1/dwi/sub-Hb1_space-XPCT_desc-CSD_tractography.trk', 'Hb1', '', 'Diffusion MRI', ''),
    ('DANDI', '001278', 'derivatives/sub-Ha1/dwi/sub-Ha1_sample-RightHemi_acq-HighRes+MultiShell_desc-SANDIdot+fsoma.nii.gz',
     'Ha1', 'RightHemi', 'Diffusion MRI', ''),
    ('DANDI', '001372', 'derivatives/sub-M1/dwi/sub-M1_acq-MultiDim_desc-MultiTE+fneurite.nii.gz', 'M1', '', 'Diffusion MRI', ''),
    ('DANDI', '001372', 'derivatives/template/dwi/template_res-250um_desc-SANDI_frac1.nii.gz', 'Unknown', '', 'Diffusion MRI', ''),
    ('DANDI', '001372', 'derivatives/template/dwi/template_res-250um_desc-DTI_FA.nii.gz', 'Unknown', '', 'Diffusion MRI', ''),
    ('DANDI', '001372', 'dataset_description.json', 'n/a', '', 'Unknown', ''),
)

SEED_PRODUCTS = Path(__file__).resolve().parents[1] / 'curation' / 'products.csv'


def products(tmp_path, text, index=None, df=PRODUCT_FILES):
    return list(em.apply_products(df, em.load_products(write(tmp_path, text, 'products.csv'), index=index))['Product'])


def test_names_are_patterns_ignoring_case(tmp_path):
    out = products(tmp_path, 'Name,Product\n*_ATLAS-bgpathwaysmaffei2026_*,Pathway atlas\n*_tract-*,Pathway atlas\n')
    # Not the CSD tractography, whose name has no tract- entity
    assert out == ['Pathway atlas', 'Pathway atlas', '', '', '', '', '', '']


def test_a_name_pattern_matches_the_whole_file_name(tmp_path):
    out = products(tmp_path, 'Name,Product\nSANDI,Microstructure\n*SANDI*,Microstructure\n')
    assert out == ['', '', '', 'Microstructure', '', 'Microstructure', '', '']


def test_a_file_can_be_in_several_products_in_row_order(tmp_path):
    out = products(tmp_path, 'Dataset,Folder,Name,Product\n'
                             '001372,derivatives/template,,Macaque template\n'
                             ',,*_desc-SANDI*,Microstructure\n'
                             ',derivatives/template/dwi,,Macaque template\n')  # again: listed once
    assert out[5:7] == ['Macaque template; Microstructure', 'Macaque template']
    assert out[3] == 'Microstructure'


def test_product_rows_combine_columns_like_people_rows(tmp_path):
    index = em.identifier_index([(['I80'], 'Ha1')])
    out = products(tmp_path, 'Subject,Modality,Extension,Name,Product\nI80,Diffusion MRI,trk,*_track-ifod_*,Tracts\n', index)
    assert out == ['Tracts', 'Tracts', '', '', '', '', '', '']


def test_missing_products_csv_gives_an_empty_column(tmp_path):
    out = em.apply_products(PRODUCT_FILES, em.load_products(str(tmp_path / 'absent.csv')))
    assert (out['Product'] == '').all() and list(out.columns[:-1]) == list(PRODUCT_FILES.columns)


def test_empty_products_are_skipped_and_semicolons_warned_about(tmp_path, capsys):
    out = products(tmp_path, 'Name,Product\n*_desc-DTI_*, \n*_desc-DTI_*,DTI; tensor\n')
    assert "line 3: a product cannot contain ';'" in capsys.readouterr().out
    assert out[6] == 'DTI, tensor'


def test_product_rows_that_match_nothing_are_warned_about(tmp_path, capsys):
    products(tmp_path, 'Modality,Name,Product\nPS-OCT,*,Nothing\nMRI,,Nothing either\n')
    output = capsys.readouterr().out
    assert 'line 2: no files match (Nothing)' in output
    assert "line 3: unknown modality 'MRI'" in output


def test_the_seed_products(tmp_path):
    out = em.apply_products(PRODUCT_FILES, em.load_products(str(SEED_PRODUCTS)))
    assert list(out['Product']) == ['Pathway atlas', 'Pathway atlas', '', 'Microstructure', 'Microstructure',
                                    'Microstructure; Macaque template', 'Macaque template', '']


def test_datasets_list_their_products():
    df = em.apply_products(PRODUCT_FILES, em.load_products(str(SEED_PRODUCTS)))
    df = df.assign(**{'Species': 'Human', 'Size (bytes)': 1, 'Uploaded': '2025-01-01'})
    names = pd.DataFrame([{'Archive': 'DANDI', 'Dataset': dataset, 'Name': ''} for dataset in ('001278', '001372')])
    summary = em.summarize_datasets(df, names).set_index('Dataset')
    assert summary.loc['001278', 'Product'] == 'Pathway atlas,Microstructure'
    assert summary.loc['001372', 'Product'] == 'Microstructure,Macaque template'
    assert list(summary.columns[:5]) == ['Archive', 'Name', 'Species', 'Modality', 'Product']


# -- the compressed assets CSV --------------------------------------------------------------------------------------

def test_the_assets_csv_is_compressed_and_can_be_read_back(tmp_path):
    df = FILES.assign(Path=FILES['Path'] + ' é, "x"')
    path = tmp_path / 'assets.csv.gz'
    em.write_gzip(df.to_csv(index=False), path)
    assert gzip.decompress(path.read_bytes()).decode() == df.to_csv(index=False)
    assert em.read_strings(str(path)).equals(df)


def test_an_added_line_changes_little_of_the_compressed_file(tmp_path):
    lines = [f'LINC,000003,sub-{number}/{number * number}.nii.gz\n' for number in range(20_000)]
    before, same, after = (tmp_path / name for name in ('before.gz', 'same.gz', 'after.gz'))
    em.write_gzip(''.join(lines), before)
    em.write_gzip(''.join(lines), same)
    em.write_gzip(''.join(lines[:100] + ['new\n'] + lines[100:]), after)
    assert before.read_bytes() == same.read_bytes()
    half = before.stat().st_size // 2
    assert before.read_bytes()[half:-8] == after.read_bytes()[-(before.stat().st_size - half):-8]  # -8: the checksum
