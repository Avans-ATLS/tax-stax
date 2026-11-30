"""
Upload / landing page: abundance, samplesheet, and color-legend uploads.
Download combined files in long or wide format. Wide format for easy Excel viz.
Plot customization lives on the TaxStax page (pages/taxstax.py).
"""

import dash
import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, dcc, html

from components import UPLOAD_STYLE, section_label
from conversion import convert_abundance
from data import load_abundance_frames, parse_tsv

# new
from io import StringIO
import pandas as pd

dash.register_page(__name__, path="/", name="Upload", title="TaxStax - Upload")


def _status_row(status_id: str, clear_id: str) -> html.Div:
    return html.Div(style={"display": "flex", "alignItems": "center", "gap": "4px"}, children=[
        html.Div(id=status_id,
                 style={"fontSize": "0.75rem", "color": "#3a7d44", "marginTop": "4px", "flex": "1"}),
        dbc.Button("✕", id=clear_id, size="sm", color="light",
                   style={"padding": "0 6px", "fontSize": "0.7rem"}),
    ])


layout = dbc.Container(
    fluid=True,
    style={"padding": "24px", "maxWidth": "520px", "margin": "0 auto"},
    children=[
        html.Img(src=dash.get_asset_url("logo_text.png"),
                 style={"height": "120px", "display": "block", "margin": "0 auto 16px auto"}),
        html.H5("Upload your data", style={"color": "#1a3a52", "marginBottom": "16px"}),
        section_label("Abundance TSV(s)"),
        dcc.Upload(
            id="upload-abundance",
            children=html.Div([
                "Abundance TSV(s)", html.Br(),
                html.Small("GermGenie or single/combined EMU files"),
            ]),
            style=UPLOAD_STYLE, multiple=True,
        ),
        _status_row("upload-abundance-status", "btn-clear-abundance"),
        html.Div(
            id="abundance-conversion-status",
            style={"fontSize": "0.78rem", "marginTop": "6px"},
        ),
        dbc.Button(
            "Download generated mapping TSV",
            id="btn-download-mapping",
            size="sm",
            color="secondary",
            outline=True,
            style={"display": "none", "marginTop": "4px"},
        ),
        dcc.Download(id="download-mapping"),

        section_label("Samplesheet TSV"),
        dcc.Upload(
            id="upload-samplesheet",
            children=html.Div([
                "Samplesheet TSV", html.Br(),
                html.Small("optional, create groups/order or upload a downloaded mapping TSV"),
            ]),
            style=UPLOAD_STYLE, multiple=False,
        ),
        _status_row("upload-samplesheet-status", "btn-clear-samplesheet"),

        section_label("Color legend TSV"),
        dcc.Upload(
            id="upload-legend",
            children=html.Div(["color legend TSV", html.Br(), html.Small("optional, export from TaxStax plot page")]),
            style=UPLOAD_STYLE, multiple=False,
        ),
        # new
        _status_row("upload-legend-status", "btn-clear-legend"),
        dbc.Button("Download combined abundances", id="btn-download-combined", size="sm",
           color="secondary", outline=True, style={"display": "none", "marginTop": "4px"}),
        dcc.Download(id="download-combined"),
        
        # new2
        dbc.Button("Download wide format (for Excel)", id="btn-download-wide", size="sm",
           color="secondary", outline=True, style={"display": "none", "marginTop": "4px", "marginLeft": "4px"}),
        dcc.Download(id="download-wide"),

        dbc.Alert([
            html.Div(
                "Uploaded files remain active when you switch pages or start another analysis. "
                "Review the files below and use ✕ to clear any you do not want to reuse."
            ),
            html.Div(id="active-upload-summary", style={"marginTop": "6px"}),
        ], color="info", style={
            "fontSize": "0.78rem",
            "marginTop": "12px",
            "backgroundColor": "transparent",
            "border": f"2px solid {UPLOAD_STYLE['color']}",
            "color": UPLOAD_STYLE["color"],
        }),

        html.Div(style={"display": "flex", "alignItems": "center", "justifyContent": "space-between", "marginTop": "20px"}, children=[
            html.Div([
                dbc.NavLink("Go to TaxStax plot →", href="/taxstax/taxstax", style={"fontSize": "0.9rem"}),
                dbc.NavLink("Go to TaxStax alpha →", href="/taxstax/alpha-diversity", style={"fontSize": "0.9rem"}),
                dbc.NavLink("Go to TaxStax beta →", href="/taxstax/beta-diversity", style={"fontSize": "0.9rem"}),
            ]),
            html.Img(src=dash.get_asset_url("logo.png"), style={"height": "90px"}),
        ]),
    ],
)


# Abundance upload, store
@callback(
    Output("store-abundance", "data"),
    Output("upload-abundance-status", "children"),
    Output("store-generated-mapping", "data"),
    Output("abundance-conversion-status", "children"),
    Output("store-abundance-filenames", "data"),
    Input("upload-abundance", "contents"),
    State("upload-abundance", "filename"),
    prevent_initial_call=True,
)
def store_abundance(contents_list, filenames):
    if not contents_list:
        return (dash.no_update,) * 5
    try:
        if not filenames or len(contents_list) != len(filenames):
            raise ValueError("Could not match each uploaded file to its filename.")

        abundance_frames = []
        mapping_frames = []
        formats = []
        warnings = []
        for contents, filename in zip(contents_list, filenames):
            uploaded_df = parse_tsv(contents)
            abundance_df, mapping_df, metadata = convert_abundance(
                uploaded_df, filename
            )
            abundance_frames.append(abundance_df)
            formats.append(metadata.detected_format)
            if mapping_df is not None:
                mapping_frames.append(mapping_df)
            if metadata.warning_reason:
                warnings.append(metadata.warning_reason)

        df = load_abundance_frames(abundance_frames)
        mapping_json = None
        if mapping_frames:
            mapping_df = pd.concat(mapping_frames, ignore_index=True)
            mapping_df.insert(1, "samplename", mapping_df["sample"])
            mapping_df.insert(2, "group", "")
            mapping_df["total_reads"] = (
                mapping_df["mapped"] + mapping_df["unmapped"]
            )
            mapping_json = mapping_df.to_json(orient="split")

        format_text = ", ".join(dict.fromkeys(formats))
        messages = []
        if warnings:
            messages.append(html.Div(
                [html.Strong(
                    "Mapping statistics unavailable; abundance analysis can still proceed. "
                ), *[
                    html.Div(reason) for reason in dict.fromkeys(warnings)
                ]],
                style={"color": "#856404", "marginBottom": "4px"},
            ))
        if mapping_json:
            messages.append(html.Div(
                "A mapping TSV is available to download. Upload it manually in the "
                "Samplesheet field to annotate total reads and % mapped. If you need "
                "existing groups or sample names, merge these mapping columns into "
                "your samplesheet first.",
                style={"color": "#3a5f78"},
            ))
        return (
            df.to_json(orient="split"),
            f"{len(filenames)} file(s), {len(df)} rows",
            mapping_json,
            html.Div([
                html.Div(f"Detected format(s): {format_text}", style={"color": "#3a5f78"}),
                *messages,
            ]),
            filenames,
        )
    except Exception as e:
        return None, f"✗ {e}", None, "", None


# Samplesheet upload, store
@callback(
    Output("store-samplesheet", "data"),
    Output("upload-samplesheet-status", "children"),
    Output("store-samplesheet-filename", "data"),
    Input("upload-samplesheet", "contents"),
    State("upload-samplesheet", "filename"),
    prevent_initial_call=True,
)
def store_samplesheet(contents, filename):
    if not contents:
        return (dash.no_update,) * 3
    try:
        df = parse_tsv(contents, dtype=str)
        df.columns = df.columns.str.strip()
        df = df.map(lambda value: value.strip() if isinstance(value, str) else value)
        return df.to_json(orient="split"), f"{filename}", filename
    except Exception as e:
        return None, f"✗ {e}", None


# Legend upload, store
@callback(
    Output("store-legend", "data"),
    Output("upload-legend-status", "children"),
    Output("store-legend-filename", "data"),
    Input("upload-legend", "contents"),
    State("upload-legend", "filename"),
    prevent_initial_call=True,
)
def store_legend_upload(contents, filename):
    if not contents:
        return (dash.no_update,) * 3
    try:
        df = parse_tsv(contents)
        return df.to_json(orient="split"), f"{filename}", filename
    except Exception as e:
        return None, f"✗ {e}", None


# Clear buttons, reset stores + upload widgets
@callback(
    Output("store-abundance", "data", allow_duplicate=True),
    Output("upload-abundance-status", "children", allow_duplicate=True),
    Output("store-generated-mapping", "data", allow_duplicate=True),
    Output("abundance-conversion-status", "children", allow_duplicate=True),
    Output("store-abundance-filenames", "data", allow_duplicate=True),
    Output("upload-abundance", "contents"),
    Output("upload-abundance", "filename"),
    Input("btn-clear-abundance", "n_clicks"),
    prevent_initial_call=True,
)
def clear_abundance(n):
    if not n:
        return (
            dash.no_update, dash.no_update, dash.no_update,
            dash.no_update, dash.no_update, dash.no_update,
            dash.no_update,
        )
    return None, "", None, "", None, None, None


@callback(
    Output("store-samplesheet", "data", allow_duplicate=True),
    Output("upload-samplesheet-status", "children", allow_duplicate=True),
    Output("store-samplesheet-filename", "data", allow_duplicate=True),
    Output("upload-samplesheet", "contents"),
    Output("upload-samplesheet", "filename"),
    Input("btn-clear-samplesheet", "n_clicks"),
    prevent_initial_call=True,
)
def clear_samplesheet(n):
    if not n:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update
    return None, "", None, None, None


@callback(
    Output("store-legend", "data", allow_duplicate=True),
    Output("upload-legend-status", "children", allow_duplicate=True),
    Output("store-legend-filename", "data", allow_duplicate=True),
    Output("upload-legend", "contents"),
    Output("upload-legend", "filename"),
    Input("btn-clear-legend", "n_clicks"),
    prevent_initial_call=True,
)
def clear_legend(n):
    if not n:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update, dash.no_update
    return None, "", None, None, None


@callback(
    Output("active-upload-summary", "children"),
    Input("store-abundance", "data"),
    Input("store-abundance-filenames", "data"),
    Input("store-samplesheet", "data"),
    Input("store-samplesheet-filename", "data"),
    Input("store-legend", "data"),
    Input("store-legend-filename", "data"),
)
def show_active_uploads(abundance, abundance_filenames, samplesheet, samplesheet_filename,
                        legend, legend_filename):
    def label(data, filenames):
        if not data:
            return "None"
        if not filenames:
            return "Unknown filename (clear or re-upload to confirm)"
        if isinstance(filenames, list):
            return html.Ul([html.Li(name) for name in filenames])
        return filenames

    return html.Ul([
        html.Li([html.Strong("Abundance: "), label(abundance, abundance_filenames)]),
        html.Li([html.Strong("Samplesheet: "), label(samplesheet, samplesheet_filename)]),
        html.Li([html.Strong("Color legend: "), label(legend, legend_filename)]),
    ], style={"marginBottom": "0", "paddingLeft": "20px"})

#new 
# Show the button only when multiple abundance files are loaded
@callback(
    Output("btn-download-combined", "style"),
    Input("store-abundance", "data"),
    Input("store-abundance-filenames", "data"),
)
def toggle_combined_button(data, filenames):
    visible = bool(data) and isinstance(filenames, list) and len(filenames) > 1
    return {"display": "inline-block" if visible else "none", "marginTop": "4px"}

@callback(
    Output("download-combined", "data"),
    Input("btn-download-combined", "n_clicks"),
    State("store-abundance", "data"),
    prevent_initial_call=True,
)
def download_combined(n, data):
    if not n or not data:
        return dash.no_update
    df = pd.read_json(StringIO(data), orient="split")
    cols = [c for c in ("sample", "species", "abundance") if c in df.columns]
    return dcc.send_data_frame(df[cols].to_csv, "combined_abundances.tsv", sep="\t", index=False)

# new 2
# Show the wide-format button whenever abundance data is loaded
@callback(
    Output("btn-download-wide", "style"),
    Input("store-abundance", "data"),
)
def toggle_wide_button(data):
    return {"display": "inline-block" if data else "none", "marginTop": "4px", "marginLeft": "4px"}


@callback(
    Output("download-wide", "data"),
    Input("btn-download-wide", "n_clicks"),
    State("store-abundance", "data"),
    prevent_initial_call=True,
)
def download_wide(n, data):
    if not n or not data:
        return dash.no_update
    df = pd.read_json(StringIO(data), orient="split")
    wide = (df.pivot_table(index="species", columns="sample", values="abundance", aggfunc="sum")
              .fillna(0)
              .reset_index())
    wide.columns.name = None
    return dcc.send_data_frame(wide.to_csv, "abundances_wide.tsv", sep="\t", index=False)


@callback(
    Output("btn-download-mapping", "style"),
    Input("store-generated-mapping", "data"),
)
def toggle_mapping_button(data):
    return {"display": "inline-block" if data else "none", "marginTop": "4px"}


@callback(
    Output("download-mapping", "data"),
    Input("btn-download-mapping", "n_clicks"),
    State("store-generated-mapping", "data"),
    prevent_initial_call=True,
)
def download_mapping(n, data):
    if not n or not data:
        return dash.no_update
    df = pd.read_json(StringIO(data), orient="split")
    return dcc.send_data_frame(
        df.to_csv, "generated_mapping.tsv", sep="\t", index=False
    )
