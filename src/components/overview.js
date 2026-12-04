// Shared by the Overview, Datasets and Files pages
import { useDeferredValue, useMemo } from "react";
import useUrlFilters, { filtersToSearch } from "./useUrlFilters";
import { MODALITIES, UNKNOWN_MODALITY, compareModalities } from "./modalities";
import { archiveOf, compareLabels, compareSpecies, datasetId, learnIdentifiers, toNumber } from "./data";

export const OVERVIEW_FILTERS = {
  Modality: { param: "modality", multi: true },
  Product: { param: "product" }, // "" (all files), ANY, NONE or a product
  Archive: { param: "archive" },
  Species: { param: "species" },
  Person: { param: "person" },
  Role: { param: "role" }, // "" (any role) or one of ROLES
  Dates: { param: "dates" }, // "" (produced) or "uploaded"
  From: { param: "from" },
  To: { param: "to" },
};

// Listed first on the Overview, in this order; files named with an internal identifier count under the
// published one (see https://docs.lincbrain.org/data/identifiers/), e.g. I58 under Hb0
const FEATURED_SUBJECTS = ["PH1", "Ha1", "Hb0", "Hb1", "Hb2", "PM1", "M1", "M2", "M3", "M4"];

export function compareSubjects(a, b, fallback = compareLabels) {
  const rank = (subject) => {
    const index = FEATURED_SUBJECTS.indexOf(subject);
    return index === -1 ? FEATURED_SUBJECTS.length : index;
  };
  return rank(a) - rank(b) || fallback(a, b);
}

export const NOT_SUBJECTS = new Set(["n/a", "Unknown"]);

// Columns of the assets CSV, from curation/people.csv: each lists its people, separated by "; "
export const ROLES = ["Surgery", "Staining", "Data acquisition", "Annotation", "Data analysis"];
export const PEOPLE_DESCRIPTION =
  "The people who did the surgeries (e.g. injections), stained the tissue, acquired the data, annotated it and analyzed it.";

// Column of the assets CSV with the people's notes, e.g. "Data acquisition: Nate: blockface imaging; ..."
const PEOPLE_NOTES = "People notes";

// A missing value that can be chosen, e.g. the Person filter's "No one listed"
export const NONE = "(none)";
// Matches any value but NONE, e.g. any product
export const ANY = "(any)";

// Shared by the files with no people, most of them
const NO_PEOPLE = Object.freeze({});
const NO_ONE = Object.freeze([]);
const NO_NOTES = Object.freeze({});

// e.g. { Staining: ["A", "B"], "Data analysis": ["C"] }
export function peopleByRole(row) {
  let people = NO_PEOPLE;
  for (const role of ROLES) {
    if (!row[role]) continue;
    if (people === NO_PEOPLE) people = {};
    people[role] = row[role].split("; ");
  }
  return people;
}

// e.g. { "Data acquisition": { Nate: "blockface imaging" } }
export function peopleNotes(row) {
  if (!row[PEOPLE_NOTES]) return NO_NOTES;
  const notes = {};
  for (const entry of row[PEOPLE_NOTES].split("; ")) {
    const [role, person, ...note] = entry.split(": ");
    if (note.length) (notes[role] ??= {})[person] = note.join(": ");
  }
  return notes;
}

// A file's (or dataset's) people in the role, or in any role
export function peopleOf(item, role) {
  if (role) return item.People[role] ?? NO_ONE;
  if (item.People === NO_PEOPLE) return NO_ONE;
  return [...new Set(ROLES.flatMap((each) => item.People[each] ?? NO_ONE))];
}

export function hasPeople(files) {
  return files.some((file) => file.People !== NO_PEOPLE);
}

// Whether the Person is listed in the Role (or any role); with no person, whether anyone is
export function matchesPeople(file, { Person: person, Role: role }) {
  if (!person && !role) return true;
  const people = peopleOf(file, role);
  if (person === NONE) return people.length === 0;
  return person ? people.includes(person) : people.length > 0;
}

// Adds the file's size to each Person option (within the Role) and each Role option (for the Person)
export function addPeopleSizes(file, filters, personSizes, roleSizes) {
  const people = peopleOf(file, filters.Role);
  if (people.length === 0) addTo(personSizes, NONE, file.size);
  for (const person of people) addTo(personSizes, person, file.size);
  for (const role of ROLES) {
    if (matchesPeople(file, { Person: filters.Person, Role: role })) addTo(roleSizes, role, file.size);
  }
}

// Column of the assets CSV, from curation/products.csv: the LINC data products the file is part of, separated by "; "
const PRODUCT = "Product";
export const PRODUCT_DESCRIPTION = "Curated by folder and file name.";
const NO_PRODUCTS = Object.freeze([]);

// e.g. ["Macaque template", "Microstructure"]
export function productsOf(row) {
  return row[PRODUCT] ? row[PRODUCT].split("; ") : NO_PRODUCTS;
}

// Whether the file is in the product, or in any (ANY) or none (NONE)
export function matchesProduct(file, product) {
  if (!product) return true;
  if (product === ANY) return file.Products.length > 0;
  if (product === NONE) return file.Products.length === 0;
  return file.Products.includes(product);
}

// Adds the file's size to each of its products' options, and to ANY or NONE
function addProductSizes(file, sizes) {
  addTo(sizes, file.Products.length ? ANY : NONE, file.size);
  for (const product of file.Products) addTo(sizes, product, file.size);
}

// Sample labels are only unique within a subject
export function sampleKey(file) {
  return file.Sample ? `${file.Subject}/${file.Sample}` : "";
}

// A link to the Files page that keeps these filters
export function filesLink(filters, changes = {}, extra = {}) {
  const params = new URLSearchParams(filtersToSearch(OVERVIEW_FILTERS, { ...filters, ...changes }));
  for (const [param, value] of Object.entries(extra)) params.set(param, value);
  return `/files?${params}`;
}

export function basisOf(filters) {
  return filters.Dates === "uploaded" ? "Uploaded" : "Produced";
}

// Whether the file's date is within the From and To months
export function inMonthRange(file, { From: from, To: to }, basis) {
  if (!from && !to) return true;
  const month = file[basis].slice(0, 7);
  return Boolean(month) && (!from || month >= from) && (!to || month <= to);
}

const preparedFiles = new WeakMap();

function prepareFiles(rows) {
  if (!preparedFiles.has(rows)) {
    rows.forEach(learnIdentifiers);
    preparedFiles.set(
      rows,
      rows.map((row) => ({
        Archive: archiveOf(row),
        Dataset: row.Dataset,
        DatasetId: datasetId(row),
        Subject: row.Subject || "Unknown",
        // From the identifier mapping (https://docs.lincbrain.org/data/identifiers/), or curated by folder
        Species: row.Species || "Unknown",
        Sample: row.Sample || "",
        Modality: row.Modality || UNKNOWN_MODALITY,
        Products: productsOf(row),
        Extension: row.Extension || "",
        size: toNumber(row["Size (bytes)"]),
        Produced: row.Produced || "",
        Uploaded: row.Uploaded || "",
        BIDS: row.BIDS || "",
        People: peopleByRole(row),
        PeopleNotes: peopleNotes(row),
      })),
    );
  }
  return preparedFiles.get(rows);
}

export function addTo(map, key, value) {
  map.set(key, (map.get(key) ?? 0) + value);
}

// The files within the filters, and each Modality, Product, Archive, Species, Person and Role option's size within the
// other filters
function filterFiles(files, filters, basis) {
  const modalities = new Set(filters.Modality);
  const filtered = [];
  const modalitySizes = new Map();
  const productSizes = new Map();
  const archiveSizes = new Map();
  const speciesSizes = new Map();
  const personSizes = new Map();
  const roleSizes = new Map();
  for (const file of files) {
    if (!inMonthRange(file, filters, basis)) continue;
    const inModality = !modalities.size || modalities.has(file.Modality);
    const inProduct = matchesProduct(file, filters.Product);
    const inArchive = !filters.Archive || file.Archive === filters.Archive;
    const inSpecies = !filters.Species || file.Species === filters.Species;
    const inPeople = matchesPeople(file, filters);
    if (inProduct && inArchive && inSpecies && inPeople) addTo(modalitySizes, file.Modality, file.size);
    if (inModality && inArchive && inSpecies && inPeople) addProductSizes(file, productSizes);
    if (inModality && inProduct && inSpecies && inPeople) addTo(archiveSizes, file.Archive, file.size);
    if (inModality && inProduct && inArchive && inPeople) addTo(speciesSizes, file.Species, file.size);
    if (!(inModality && inProduct && inArchive && inSpecies)) continue;
    addPeopleSizes(file, filters, personSizes, roleSizes);
    if (inPeople) filtered.push(file);
  }
  return { filtered, modalitySizes, productSizes, archiveSizes, speciesSizes, personSizes, roleSizes };
}

// Each modality's subjects
export function subjectsByModality(files, modalities) {
  const subjects = new Map(modalities.map((modality) => [modality, new Set()]));
  for (const file of files) subjects.get(file.Modality)?.add(file.Subject);
  return subjects;
}

// The files and filters (in the URL, shared between pages); `deferred` lags behind `filters`
export function useOverview(rows) {
  const [filters, setFilters] = useUrlFilters(OVERVIEW_FILTERS, { carry: "overview" });
  const deferred = useDeferredValue(filters);
  const files = prepareFiles(rows);
  const basis = basisOf(deferred);
  const { filtered, modalitySizes, productSizes, archiveSizes, speciesSizes, personSizes, roleSizes } = useMemo(
    () => filterFiles(files, deferred, basis),
    [files, deferred, basis],
  );
  const modalities = useMemo(
    () => [...new Set([...MODALITIES.map((m) => m.name), ...files.map((file) => file.Modality)])].sort(compareModalities),
    [files],
  );
  // e.g. Axon segmentation, Macaque template, Microstructure, Pathway atlas
  const products = useMemo(() => [...new Set(files.flatMap((file) => file.Products))].sort(compareLabels), [files]);
  // e.g. Human, Macaque, Mouse, Beads, then Unknown and n/a (files without a subject)
  const species = useMemo(() => [...new Set(files.map((file) => file.Species))].sort(compareSpecies), [files]);
  const showPeople = useMemo(() => hasPeople(files), [files]);
  const scope = useMemo(
    () => (deferred.Modality.length ? [...deferred.Modality].sort(compareModalities) : modalities),
    [deferred.Modality, modalities],
  );
  return {
    filters,
    setFilters,
    deferred,
    isStale: deferred !== filters,
    files,
    filtered,
    basis,
    products,
    species,
    modalities,
    scope,
    modalitySizes,
    productSizes,
    archiveSizes,
    speciesSizes,
    personSizes,
    roleSizes,
    showPeople,
  };
}
