import argparse
from pathlib import Path

import pandas as pd


def main():
    parser = argparse.ArgumentParser(
        description="Collapse species names to genus level in a relative abundance table."
    )
    parser.add_argument(
        "-i", "--input",
        required=True,
        help="Input relative abundance TSV file."
    )
    parser.add_argument(
        "-o", "--output",
        default=None,
        help="Output TSV file. Defaults to input filename + '_genus_collapsed.tsv'."
    )

    args = parser.parse_args()

    input_file = Path(args.input)

    # Generate output filename if not provided
    if args.output:
        output_file = Path(args.output)
    else:
        output_file = input_file.with_name(
            f"{input_file.stem}_genus_collapsed.tsv"
        )

    # Read input file
    df = pd.read_csv(input_file, sep="\t")

    # Keep only genus name, except for Other species
    df["species"] = df["species"].apply(
        lambda x: x if x.startswith("Other species") else x.split()[0]
    )

    # Write output file
    df.to_csv(output_file, sep="\t", index=False)

    print(f"Processed file saved to: {output_file}")


if __name__ == "__main__":
    main()
