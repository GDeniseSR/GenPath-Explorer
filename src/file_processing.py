import math
import re
import unicodedata
from pathlib import Path
from typing import Any, Literal, TypedDict

import pandas as pd
from fastapi import UploadFile

from src.pathways import Pathway, SignificanceSource

ALLOWED_FILE_EXTENSIONS = (".xlsx", ".xlsm", ".csv", ".tsv", ".txt", ".json")

DEFAULT_COLLECTION = "Colección 1"

# Which column is used as the significance value, from most to least preferred.
SIGNIFICANCE_PRIORITY = ("padj", "qvalue", "pvalue")


COLUMN_ALIASES = {
    "pathway_id": [
        "description", "descripcion", "pathway", "pathwayname", "term",
        "geneset", "setname", "name", "id",
        # clusterProfiler / TERM2GENE / MSigDB variants
        "termid", "pathwayid", "genesetid", "gsname", "termname",
        "goid", "goterm", "keggid",
    ],
    "es": [
        "enrichmentscore", "es", "rawes",
    ],
    "nes": [
        "nes", "normalizedenrichmentscore", "normes", "normalizedes",
    ],
    "padj": [
        "padjust", "padj", "padjusted", "fdr", "fdrqval", "adjpval",
        "pvaladj", "adjustedpvalue", "adjustedpval", "pvalueadjusted",
        "qvaluefdr", "pajustado",
    ],
    "pvalue": [
        "pvalue", "pvalues", "pval", "p", "nompval", "nominalpvalue",
        "rawpval", "rawpvalue",
    ],
    "qvalue": [
        "qvalue", "qvalues", "qval", "qvals",  # "qvalues" plural appears in older clusterProfiler/DOSE
    ],
    "size": [
        "setsize", "size", "genesetsize",
        "ngenes", "count",  # "Count" appears in clusterProfiler ORA / post-processed tables
    ],
    "genes": [
        "coreenrichment", "coreenrichmentgenes",
        "leadingedgegenes", "leadingedge",
        "coregenes", "geneid", "geneids",   # "geneID" is used by clusterProfiler ORA (enrichGO/enrichKEGG)
        "genes", "leadgenes",
    ],
    "rank": [
        "rank", "rankatmax", "peakrank",
    ],
}


CELL_TYPE_STOPWORDS = (
    # Analysis / enrichment methods
    "gsea", "fgsea", "ora", "clusterprofiler",
    "enrichment", "enriquecimiento", "pathway", "pathways",
    "analysis", "analisis", "análisis",
    # Gene set databases
    "hallmark", "hallmarks", "kegg", "reactome", "go",
    "gobp", "gomf", "gocc", "msigdb", "wikipathways", "biocarta",
    # File / table descriptors (EN & ES)
    "results", "result", "resultados", "resultado",
    "table", "tables", "tabla", "tablas",
    "summary", "resumen", "output", "export", "report", "informe",
    "full", "complete", "completa", "completo",
    "filtered", "filtrado", "filtrada",
    "sig", "significant", "significativo", "significativos", "significativas",
)

_STOPWORDS_RE = re.compile(
    rf"\b(?:{'|'.join(map(re.escape, CELL_TYPE_STOPWORDS))})\b",
    flags=re.IGNORECASE,
)


FileStatus = Literal["ok", "warning", "error"]

# Maps an internal field (e.g. "nes") to the file column that holds it, or None.
ColumnMapping = dict[str, str | None]


class FileMessage(TypedDict):
    """A warning or error. The frontend translates it using `code` and `params`."""

    code: str
    params: dict[str, Any]


class FileInformation(TypedDict):
    status: FileStatus
    error: FileMessage | None
    warnings: list[FileMessage]
    cell_type: str
    collection: str
    headers: list[str]
    column_mapping: ColumnMapping
    significance_source: SignificanceSource | None
    rows_read: int
    pathways: list[Pathway]


def cell_to_text(value: Any) -> str:
    """Convert any cell value to text. Empty cells become an empty string."""

    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""

    if isinstance(value, (list, tuple, set)):
        return "/".join(str(item) for item in value)

    return str(value)


def read_delimited_file(file: UploadFile, separator: str) -> pd.DataFrame:
    options = {"sep": separator, "dtype": str, "keep_default_na": False}

    try:
        file.file.seek(0)
        return pd.read_csv(file.file, encoding="utf-8-sig", **options)

    except UnicodeDecodeError:
        # Excel in Spanish saves CSV files as Windows-1252 instead of UTF-8.
        file.file.seek(0)
        return pd.read_csv(file.file, encoding="cp1252", encoding_errors="replace", **options)


def read_file(file: UploadFile) -> pd.DataFrame:
    """Read a file into a table where every cell is text.

    Keeping everything as text means the table can be stored and read again
    later (for example after the user changes the column mapping) with exactly
    the same result.
    """

    filename = file.filename or ""
    extension = Path(filename).suffix.lower()

    if extension not in ALLOWED_FILE_EXTENSIONS:
        raise ValueError(f"Unsupported file format: {extension or 'none'}")

    file.file.seek(0)

    if extension in (".xlsx", ".xlsm"):
        table = pd.read_excel(
            file.file, engine="openpyxl", dtype=str, keep_default_na=False
        )

    elif extension in (".csv", ".tsv", ".txt"):
        if extension == ".tsv":
            separator = "\t"
        else:
            first_line = file.file.readline().decode("utf-8-sig", errors="replace")
            separator = max([",", ";", "\t"], key=first_line.count)

        table = read_delimited_file(file, separator)

    else:
        table = pd.read_json(file.file, dtype=False).map(cell_to_text)

    table.columns = [str(column) for column in table.columns]

    return table


def table_to_raw_rows(table: pd.DataFrame) -> list[list[str]]:
    return table.values.tolist()


def raw_rows_to_table(headers: list[str], raw_rows: list[list[str]]) -> pd.DataFrame:
    return pd.DataFrame(raw_rows, columns=headers)


def normalize_column(name: str) -> str:
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", text.lower())


def detect_columns(headers: list[str]) -> ColumnMapping:
    normalized_headers = [normalize_column(header) for header in headers]
    mapping: ColumnMapping = {field: None for field in COLUMN_ALIASES}

    for field, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in normalized_headers:
                mapping[field] = headers[normalized_headers.index(alias)]
                break

    return mapping


def parse_number(value: Any) -> float | None:
    if value is None:
        return None

    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    try:
        number = float(str(value).strip().replace(",", ".", 1))
    except (ValueError, TypeError):
        return None

    return number if math.isfinite(number) else None


def parse_text(value: Any) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""

    return str(value).strip()


def split_genes(value: Any) -> list[str]:
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        text = "/".join(str(gene) for gene in value)
    else:
        try:
            if pd.isna(value):
                return []
        except (TypeError, ValueError):
            pass

        text = str(value).strip()

    if not text:
        return []

    # "/" has priority; other separators are only used when there is no "/".
    if "/" in text:
        genes = text.split("/")
    else:
        genes = re.split(r"[,;\s]+", text)

    cleaned_genes = [gene.strip() for gene in genes if gene.strip()]

    # Remove repeated genes while keeping the original order.
    return list(dict.fromkeys(cleaned_genes))


def detect_cell_type(file_name: str) -> str:
    stem = Path(file_name).stem

    name = re.sub(r"[_-]+", " ", stem)
    name = _STOPWORDS_RE.sub(" ", name)
    name = re.sub(r"\s+", " ", name).strip()

    if not name:
        name = stem

    return name[:1].upper() + name[1:]


def detect_collection(pathway_ids: list[str], match_threshold: float = 0.5) -> str:
    if not pathway_ids:
        return DEFAULT_COLLECTION

    collection_prefixes = {
        "Hallmark": ["HALLMARK_"],
        "KEGG": ["KEGG_"],
        "Reactome": ["REACTOME_"],
        "GO": ["GOBP_", "GOCC_", "GOMF_"],
    }

    best_collection = DEFAULT_COLLECTION
    best_matches = 0

    for collection, prefixes in collection_prefixes.items():
        matches = sum(
            any(pathway_id.casefold().startswith(prefix.casefold()) for prefix in prefixes)
            for pathway_id in pathway_ids
        )

        if matches > best_matches:
            best_collection = collection
            best_matches = matches

    if best_matches / len(pathway_ids) >= match_threshold:
        return best_collection

    return DEFAULT_COLLECTION


def detect_collection_from_file_name(file_name: str) -> str:
    """Used when the pathway names have no known prefix (e.g. "Cell cycle")."""

    file_name_words = re.split(r"[^a-z0-9]+", Path(file_name).stem.lower())

    collection_words = {
        "hallmark": "Hallmark",
        "hallmarks": "Hallmark",
        "kegg": "KEGG",
        "reactome": "Reactome",
        "go": "GO",
        "gobp": "GO",
        "gocc": "GO",
        "gomf": "GO",
    }

    for word, collection in collection_words.items():
        if word in file_name_words:
            return collection

    return DEFAULT_COLLECTION


def make_message(code: str, **params: Any) -> FileMessage:
    return {"code": code, "params": params}


def get_cell(row: dict[str, Any], column_mapping: ColumnMapping, field: str) -> Any:
    """Return the raw value of a field in a row, or None if the field is not mapped."""

    column = column_mapping.get(field)

    if not column:
        return None

    return row.get(column)


def pick_significance_source(
    column_mapping: ColumnMapping,
    chosen_source: SignificanceSource | None = None,
) -> SignificanceSource | None:
    """The chosen column if the file has it, otherwise the most preferred one the file has."""

    if chosen_source and column_mapping.get(chosen_source):
        return chosen_source

    for field in SIGNIFICANCE_PRIORITY:
        if column_mapping.get(field):
            return field

    return None


def infer_collection(file_name: str, pathway_ids: list[str]) -> str:
    collection = detect_collection(pathway_ids)
    if collection == DEFAULT_COLLECTION:
        collection = detect_collection_from_file_name(file_name)
    return collection


def process_file(
    file_name: str,
    file_df: pd.DataFrame,
    column_mapping: ColumnMapping | None = None,
    chosen_significance_source: SignificanceSource | None = None,
) -> FileInformation:
    """Turn the table of one file into normalized pathways.

    Problems with the file are returned in the result (status, error and
    warnings), not raised. If `column_mapping` is None the columns are
    detected automatically; pass one to use the columns chosen by the user.
    `chosen_significance_source` is the significance column chosen by the user.
    If the file has no such column, the automatic priority is used.
    """

    headers = [str(column) for column in file_df.columns]
    rows = file_df.to_dict(orient="records")

    if column_mapping is None:
        column_mapping = detect_columns(headers)

    information: FileInformation = {
        "status": "error",  # Changed at the end if everything goes well.
        "error": None,
        "warnings": [],
        "cell_type": detect_cell_type(file_name),
        "collection": DEFAULT_COLLECTION,
        "headers": headers,
        "column_mapping": column_mapping,
        "significance_source": None,
        "rows_read": len(rows),
        "pathways": [],
    }

    id_column = column_mapping.get("pathway_id")
    pathway_ids = (
        [text for text in (parse_text(row.get(id_column)) for row in rows) if text]
        if id_column else []
    )
    information["collection"] = infer_collection(file_name, pathway_ids)


    if not rows:
        information["error"] = make_message("empty_file")
        return information

    # Pathway ID, NES and one significance column are mandatory.
    significance_source = pick_significance_source(column_mapping, chosen_significance_source)
    information["significance_source"] = significance_source

    missing_columns = []

    if not column_mapping.get("pathway_id"):
        missing_columns.append("pathway_id")

    if not column_mapping.get("nes"):
        missing_columns.append("nes")

    if significance_source is None:
        missing_columns.append("significance")

    if missing_columns:
        information["error"] = make_message("missing_columns", columns=missing_columns)
        return information

    if significance_source == "pvalue":
        information["warnings"].append(
            make_message(
                "pvalue_not_adjusted",
                column=column_mapping["pvalue"],
                # True if the file has an adjusted column that was not used.
                has_adjusted=bool(column_mapping.get("padj") or column_mapping.get("qvalue")),
            )
        )

    pathways_by_id: dict[str, Pathway] = {}
    skipped_rows = 0
    duplicate_rows = 0

    for row in rows:
        pathway_id = parse_text(get_cell(row, column_mapping, "pathway_id"))
        nes = parse_number(get_cell(row, column_mapping, "nes"))
        significance = parse_number(get_cell(row, column_mapping, significance_source))

        # Rows without any of the mandatory values are ignored.
        if not pathway_id or nes is None or significance is None:
            skipped_rows += 1
            continue

        if pathway_id in pathways_by_id:
            duplicate_rows += 1

        size = parse_number(get_cell(row, column_mapping, "size"))
        rank = parse_number(get_cell(row, column_mapping, "rank"))

        # If a pathway appears more than once, the last occurrence wins.
        pathways_by_id[pathway_id] = {
            "pathway_id": pathway_id,
            "size": int(size) if size is not None else None,
            "es": parse_number(get_cell(row, column_mapping, "es")),
            "nes": nes,
            "pvalue": parse_number(get_cell(row, column_mapping, "pvalue")),
            "padj": parse_number(get_cell(row, column_mapping, "padj")),
            "qvalue": parse_number(get_cell(row, column_mapping, "qvalue")),
            "rank": int(rank) if rank is not None else None,
            "genes": split_genes(get_cell(row, column_mapping, "genes")),
        }

    if skipped_rows:
        information["warnings"].append(make_message("rows_skipped", count=skipped_rows))

    if duplicate_rows:
        information["warnings"].append(make_message("duplicate_pathways", count=duplicate_rows))

    pathways = list(pathways_by_id.values())

    if not pathways:
        information["error"] = make_message("no_valid_rows")
        return information

    if not any(pathway["genes"] for pathway in pathways):
        information["warnings"].append(make_message("no_genes"))


    information["pathways"] = pathways
    information["status"] = "warning" if information["warnings"] else "ok"

    return information