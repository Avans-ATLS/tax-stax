"""Convert supported EMU abundance tables to TaxStax/GermGenie long format."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


SPECIAL_TAXA = {"unmapped", "mapped_unclassified"}
TAXONOMY_COLUMNS = {
    "tax_id",
    "abundance",
    "species",
    "genus",
    "family",
    "order",
    "class",
    "phylum",
    "superkingdom",
    "kingdom",
    "domain",
    "clade",
    "subspecies",
    "species subgroup",
    "species group",
    "strain",
    "estimated counts",
}
GERMGENIE_COLUMNS = {"sample", "species", "abundance"}


@dataclass(frozen=True)
class ConversionMetadata:
    detected_format: str
    mapping_available: bool
    warning_reason: str | None = None


def _clean_sample_name(filename: str) -> str:
    name = Path(str(filename).replace("\\", "/")).name
    if not name.lower().endswith(".tsv"):
        raise ValueError("EMU input files must use the .tsv extension.")
    sample = name[:-4]
    if not sample:
        raise ValueError("Could not derive a sample name from the input filename.")
    return sample


def _clean_combined_sample_name(column: str) -> str:
    for extension in (".fastq.gz", ".fq.gz", ".fastq", ".fq"):
        if column.lower().endswith(extension):
            return column[:-len(extension)]
    return column


def _species_rows(df: pd.DataFrame) -> pd.Series:
    species = df["species"].astype("string").str.strip()
    mask = (
        species.notna()
        & species.ne("")
        & ~species.str.lower().isin(SPECIAL_TAXA)
    )
    if "tax_id" in df.columns:
        tax_ids = df["tax_id"].astype("string").str.strip().str.lower()
        mask &= ~tax_ids.isin(SPECIAL_TAXA)
    return mask


def _numeric_column(values: pd.Series, label: str) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    if numeric.isna().any() or not np.isfinite(numeric.to_numpy(dtype=float)).all():
        raise ValueError(f"Column '{label}' contains missing or invalid numeric values.")
    if (numeric < 0).any():
        raise ValueError(f"Column '{label}' contains negative values.")
    return numeric.astype(float)


def _combined_sample_columns(df: pd.DataFrame) -> list[str]:
    columns = [column for column in df.columns if column.lower() not in TAXONOMY_COLUMNS]
    if not columns:
        raise ValueError("No sample columns found in the combined EMU file.")
    names = [_clean_combined_sample_name(column) for column in columns]
    if any(not name.strip() for name in names) or len(set(names)) != len(names):
        raise ValueError("Combined EMU file has empty or duplicate sample names.")
    return columns


def _detect_combined_type(df: pd.DataFrame, sample_columns: list[str]) -> str:
    values = pd.DataFrame({
        column: _numeric_column(df[column], column)
        for column in sample_columns
    })
    totals = values.sum(axis=0)
    if (totals <= 0).any():
        samples = [_clean_combined_sample_name(c) for c in totals[totals <= 0].index]
        raise ValueError(f"Zero total abundance/counts for sample(s): {', '.join(samples)}.")

    relative_scale = values.le(1).all().all()
    relative_totals = totals.between(0.98, 1.02).all()
    integer_counts = np.isclose(values.to_numpy(), np.round(values.to_numpy())).all()

    if relative_scale and relative_totals and not integer_counts:
        return "combined_emu_abundance"
    if not relative_scale or (totals > 1.02).any():
        last_species = df["species"].iloc[-1]
        if not pd.isna(last_species) and str(last_species).strip():
            raise ValueError(
                "Combined EMU counts must end with an unassigned-species row "
                "so unmapped and unclassified reads are included in the denominator."
            )
        return "combined_emu_counts"
    if relative_scale and relative_totals and integer_counts:
        raise ValueError(
            "Combined EMU values are ambiguous between counts and relative abundances. "
            "Provide data with distinguishable values."
        )
    raise ValueError(
        "Could not reliably distinguish combined EMU counts from relative abundances. "
        "Check that values are valid and relative-abundance columns sum to approximately 1."
    )


def convert_abundance(
    input_df: pd.DataFrame, input_filename: str
) -> tuple[pd.DataFrame, pd.DataFrame | None, ConversionMetadata]:
    """Detect an input format and return long-format abundance and optional mapping data."""
    df = input_df.copy()
    df.columns = pd.Index([str(column).strip() for column in df.columns])
    if df.columns.duplicated().any():
        raise ValueError("Input file has duplicate column names.")
    if df.dropna(how="all").empty:
        raise ValueError("Input file is empty.")
    if GERMGENIE_COLUMNS.issubset(set(df.columns)):
        return input_df.copy(), None, ConversionMetadata("germgenie", False)

    df = df.dropna(how="all").reset_index(drop=True)

    columns = set(df.columns)
    if (
        "tax_id" in columns
        and "species" in columns
        and ({"estimated counts", "abundance"} & columns)
    ):
        has_counts = "estimated counts" in columns
        has_abundance = "abundance" in columns

        sample = _clean_sample_name(input_filename)
        tax_ids = df["tax_id"].astype("string").str.strip().str.lower()
        mapping_df = None
        if has_abundance:
            abundance = _numeric_column(df["abundance"], "abundance")
            if (abundance > 1).any():
                raise ValueError("EMU relative abundances must be between 0 and 1.")
        if has_counts:
            detected_format = "single_emu_counts"
            counts = _numeric_column(df["estimated counts"], "estimated counts")
            total = counts.sum()
            if total <= 0:
                raise ValueError("Total read count is zero.")
            proportions = counts / total * 100
            unmapped = counts[tax_ids.eq("unmapped").fillna(False)].sum()
            unclassified = counts[
                tax_ids.eq("mapped_unclassified").fillna(False)
            ].sum()
            mapped = total - unmapped
            mapping_df = pd.DataFrame([{
                "sample": sample,
                "mapped": mapped,
                "unclassified_mapped": unclassified,
                "unmapped": unmapped,
            }])
            warning_reason = None
        else:
            detected_format = "single_emu_abundance"
            proportions = abundance * 100
            warning_reason = (
                "This input contains relative abundances only, not read counts; "
                "mapping statistics cannot be reconstructed."
            )

        species_mask = _species_rows(df)
        if not species_mask.any():
            raise ValueError("No rows with species assignments were found.")
        abundance_df = pd.DataFrame({
            "sample": sample,
            "species": df.loc[species_mask, "species"].astype(str).str.strip(),
            "abundance": proportions.loc[species_mask],
        }).reset_index(drop=True)
        return abundance_df, mapping_df, ConversionMetadata(
            detected_format, mapping_df is not None, warning_reason
        )

    if "species" not in columns:
        raise ValueError(
            "Unrecognized input format. Expected GermGenie columns or an EMU "
            "table with a 'species' column."
        )

    sample_columns = _combined_sample_columns(df)
    species_mask = _species_rows(df)
    if not species_mask.any():
        raise ValueError("No rows with species assignments were found.")
    # EMU leaves cells blank when a species is absent from a sample.
    df.loc[species_mask, sample_columns] = df.loc[
        species_mask, sample_columns
    ].fillna(0)
    detected_format = _detect_combined_type(df, sample_columns)
    records = []
    for column in sample_columns:
        values = _numeric_column(df[column], column)
        if detected_format == "combined_emu_counts":
            values = values / values.sum() * 100
        else:
            if (values > 1).any():
                raise ValueError(
                    f"Relative-abundance values in '{column}' must be between 0 and 1."
                )
            values = values * 100
        sample = _clean_combined_sample_name(column)
        records.extend(
            {
                "sample": sample,
                "species": str(df.loc[index, "species"]).strip(),
                "abundance": values.loc[index],
            }
            for index in df.index[species_mask]
        )

    abundance_df = pd.DataFrame(
        records, columns=["sample", "species", "abundance"]
    )
    warning_reason = (
        "Combined EMU relative-abundance output contains no read counts; "
        "mapping statistics cannot be reconstructed."
        if detected_format == "combined_emu_abundance"
        else "Combined EMU counts do not distinguish unmapped from unclassified reads; "
        "mapping statistics cannot be reconstructed."
    )
    return abundance_df, None, ConversionMetadata(
        detected_format, False, warning_reason
    )
