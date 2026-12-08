"""
Beta diversity page: ordination scatter plot (PCoA / PCA) of samples,
colored by group, with sidebars for ordination + appearance settings.

Reads the shared stores (store-abundance, store-samplesheet) populated on the
Upload page. Ordination is always computed from the RAW abundance data (not
the Top-N / min-% filtered view used on the TaxStax barplot page), since
collapsing rare taxa into "Other" would distort sample dissimilarities.

store-beta-data and the downloads are page-local (defined in this
page's own layout) since nothing else needs them — no app.py changes required.
"""

import base64
import json

import dash
import dash_bootstrap_components as dbc
import numpy as np
import plotly.graph_objects as go
from dash import Input, Output, State, callback, dcc, html
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform
from scipy.stats import chi2

from components import RIGHT_SIDEBAR_STYLE, SIDEBAR_STYLE, UPLOAD_STYLE, section_label
from data import (
    ORDINATION_METHODS,
    PALETTES,
    apply_samplesheet,
    compute_beta_distance_matrix,
    compute_beta_ordination,
    df_from_store,
)

dash.register_page(__name__, path="/beta-diversity", name="Beta diversity",
                    title="TaxStax - Beta diversity")

LEGEND_POSITIONS = {
    "right": "Right",
    "bottom": "Bottom",
    "top": "Top",
    "inside": "Inside plot (top right)",
    "hidden": "Hidden",
}

HEATMAP_SCALES = {
    "Viridis": "Viridis_r", "Cividis": "Cividis_r", "Blues": "Blues",
    "Greys": "Greys", "Magma": "Magma_r", "YlOrRd": "YlOrRd", "RdBu": "RdBu_r",
}

# Extra vertical space between stacked plots so axis titles never collide
GRAPH_GAP_PX = 40


def _legend_layout(position: str) -> tuple[dict, dict]:
    """Return (legend dict, margin overrides) for the scatter plot."""
    if position == "hidden":
        return {}, {}
    if position == "bottom":
        return dict(orientation="h", x=0.5, xanchor="center", y=-0.2, yanchor="top"), {"b": 120}
    if position == "top":
        return dict(orientation="h", x=0.5, xanchor="center", y=1.02, yanchor="bottom"), {"t": 80}
    if position == "inside":
        return dict(x=0.99, xanchor="right", y=0.99, yanchor="top",
                    bgcolor="rgba(255,255,255,0.7)"), {}
    return dict(x=1.02, xanchor="left", y=1, yanchor="top"), {"r": 120}


def _group_spread_ellipse(xs, ys):
    """Return a 95% bivariate-normal spread ellipse, or None if degenerate."""
    points = np.column_stack((xs, ys))
    if len(points) < 3 or not np.isfinite(points).all():
        return None
    covariance = np.cov(points, rowvar=False)
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    if eigenvalues[-1] <= 0 or eigenvalues[0] <= eigenvalues[-1] * 1e-12:
        return None
    angles = np.linspace(0, 2 * np.pi, 101)
    circle = np.stack((np.cos(angles), np.sin(angles)))
    ellipse = points.mean(axis=0)[:, None] + (
        eigenvectors @ np.diag(np.sqrt(eigenvalues * chi2.ppf(0.95, 2))) @ circle
    )
    return ellipse[0], ellipse[1]


layout = dbc.Container(
    fluid=True,
    style={"padding": "0"},
    children=[
        # page-local state
        dcc.Store(id="store-beta-data"),
        dcc.Download(id="download-beta-html"),
        dcc.Download(id="download-beta-3d-html"),
        dcc.Download(id="download-beta-settings"),

        dbc.Row(
            style={"margin": "0"},
            children=[

                # LEFT SIDEBAR data & grouping
                dbc.Col(width=2, style=SIDEBAR_STYLE, children=[

                    section_label("Ordination method"),
                    dcc.Dropdown(
                        id="dropdown-beta-method",
                        options=[{"label": v, "value": k} for k, v in ORDINATION_METHODS.items()],
                        value="pcoa", clearable=False,
                        style={"fontSize": "0.85rem"},
                    ),

                    section_label("Groups shown"),
                    dcc.Checklist(
                        id="beta-groups-included",
                        options=[], value=[],
                        style={"fontSize": "0.82rem"},
                        labelStyle={"display": "block", "marginBottom": "3px"},
                    ),

                    section_label("Sample labels"),
                    dbc.Checklist(
                        id="checklist-beta-show-labels",
                        options=[{"label": " Show sample names", "value": "show"}],
                        value=[], style={"fontSize": "0.82rem"},
                        switch=True,
                    ),

                    section_label("Group ellipses (2D)"),
                    dbc.Checklist(
                        id="checklist-beta-ellipses",
                        options=[{"label": " Show 95% spread ellipses", "value": "show"}],
                        value=[], style={"fontSize": "0.82rem"},
                        switch=True,
                    ),
                    html.Small("Normal-distribution spread, not a confidence interval for the mean.",
                               style={"fontSize": "0.72rem", "color": "#666"}),

                    section_label("Point size"),
                    dcc.Slider(id="slider-beta-point-size", min=3, max=18, step=1, value=9,
                               marks={3: "3", 10: "10", 18: "18"}, tooltip={"placement": "bottom"}),

                    section_label("Export plot"),
                    dbc.Button("HTML", id="btn-export-beta-html", size="sm", color="secondary",
                               outline=True, style={"width": "100%"}),
                    dbc.Button("3D HTML", id="btn-export-beta-3d-html", size="sm", color="secondary",
                               outline=True, style={"width": "100%", "marginTop": "6px"}),

                    section_label("Settings"),
                    dbc.Button("Save settings", id="btn-save-beta-settings", size="sm", color="secondary",
                               outline=True, style={"width": "100%", "marginBottom": "6px"}),
                    dcc.Upload(
                        id="upload-beta-settings",
                        children=html.Div(["Load settings", html.Br(), html.Small(".json file")]),
                        style={**UPLOAD_STYLE, "marginTop": "2px"}, multiple=False,
                    ),
                    html.Div(style={"display": "flex", "alignItems": "center", "gap": "4px"}, children=[
                        html.Div(id="upload-beta-settings-status",
                                 style={"fontSize": "0.75rem", "color": "#3a7d44", "marginTop": "4px", "flex": "1"}),
                        dbc.Button("✕", id="btn-clear-beta-settings", size="sm", color="light",
                                   style={"padding": "0 6px", "fontSize": "0.7rem"}),
                    ]),
                ]),

                # MAIN PLOT
                dbc.Col(width=8, style={
                    "padding": "20px 24px", "backgroundColor": "#ffffff",
                    "height": "100vh", "overflowY": "auto",
                }, children=[
                    html.H5("Beta diversity", style={"color": "#1a3a52", "marginBottom": "4px"}),
                    html.Div(id="beta-plot-warning",
                             style={"color": "#c0392b", "fontSize": "0.85rem", "marginBottom": "8px"}),
                    dcc.Graph(
                        id="beta-diversity-plot",
                        style={"height": "580px"},
                        config={
                            "toImageButtonOptions": {"format": "png", "filename": "beta_diversity_export", "scale": 3},
                            "displayModeBar": True,
                            "modeBarButtonsToRemove": ["select2d", "lasso2d"],
                            "responsive": False,
                        },
                    ),
                    dcc.Graph(
                        id="beta-diversity-3d-plot",
                        style={"height": "640px"},
                        config={
                            "toImageButtonOptions": {"format": "png", "filename": "beta_diversity_3d", "scale": 3},
                            "displayModeBar": True,
                            "responsive": False,
                        },
                    ),
                    dcc.Graph(
                        id="beta-heatmap-plot",
                        style={"height": "650px"},
                        config={
                            "toImageButtonOptions": {"format": "png", "filename": "beta_diversity_heatmap", "scale": 3},
                            "displayModeBar": True,
                            "responsive": False,
                        },
                    ),
                ]),

                # RIGHT SIDEBAR appearance
                dbc.Col(width=2, style=RIGHT_SIDEBAR_STYLE, children=[

                    section_label("Colour palette"),
                    dcc.Dropdown(
                        id="dropdown-beta-palette",
                        options=[{"label": k, "value": k} for k in PALETTES],
                        value="Plotly (default)", clearable=False,
                        style={"fontSize": "0.82rem"},
                    ),

                    section_label("Font size"),
                    dcc.Slider(id="slider-beta-fontsize", min=8, max=20, step=1, value=12,
                               marks={8: "8", 14: "14", 20: "20"}, tooltip={"placement": "bottom"}),

                    section_label("Figure width (px)"),
                    dbc.Input(id="input-beta-fig-width", type="number", value=900, min=400, max=3000, step=50,
                              style={"fontSize": "0.83rem"}),

                    section_label("Figure height (px)"),
                    dbc.Input(id="input-beta-fig-height", type="number", value=600, min=300, max=2000, step=50,
                              style={"fontSize": "0.83rem"}),

                    section_label("Legend location"),
                    dcc.Dropdown(
                        id="dropdown-beta-legend",
                        options=[{"label": v, "value": k} for k, v in LEGEND_POSITIONS.items()],
                        value="right", clearable=False,
                        style={"fontSize": "0.82rem"},
                    ),

                    section_label("Heatmap colour scale"),
                    dcc.Dropdown(
                        id="dropdown-beta-heatmap-scale",
                        options=[{"label": k, "value": v} for k, v in HEATMAP_SCALES.items()],
                        value="Viridis_r", clearable=False,
                        style={"fontSize": "0.82rem"},
                    ),

                    section_label("Heatmap height (px)"),
                    dbc.Input(id="input-beta-heatmap-height", type="number", value=650, min=300, max=2000, step=50,
                              style={"fontSize": "0.83rem"}),

                    section_label("X-axis title"),
                    dbc.Input(id="input-beta-xtitle", type="text", value="",
                              placeholder="defaults to axis + % variance", debounce=True,
                              style={"fontSize": "0.83rem"}),

                    section_label("Y-axis title"),
                    dbc.Input(id="input-beta-ytitle", type="text", value="",
                              placeholder="defaults to axis + % variance", debounce=True,
                              style={"fontSize": "0.83rem"}),

                    section_label("Plot title"),
                    dbc.Input(id="input-beta-title", type="text", value="",
                              placeholder="optional title", debounce=True,
                              style={"fontSize": "0.83rem"}),
                ]),
            ],
        ),
    ],
)


# Callbacks

# 1. Populate the group checklist from the shared abundance/samplesheet stores
@callback(
    Output("beta-groups-included", "options"),
    Output("beta-groups-included", "value"),
    Input("store-abundance", "data"),
    Input("store-samplesheet", "data"),
)
def update_beta_group_options(abundance_json, ss_json):
    if not abundance_json:
        return [], []
    df = df_from_store(abundance_json)
    ss = df_from_store(ss_json)
    _, _, groups, _ = apply_samplesheet(df, ss)

    named_groups = [g for g in groups if g != "All"]
    display_groups = named_groups if named_groups else ["All"]
    options = [{"label": g, "value": g} for g in display_groups]
    return options, display_groups


# 2. Compute ordination coordinates + which group(s) each sample belongs to
@callback(
    Output("store-beta-data", "data"),
    Input("store-abundance", "data"),
    Input("store-samplesheet", "data"),
    Input("dropdown-beta-method", "value"),
)
def update_beta_data(abundance_json, ss_json, method):
    if not abundance_json:
        return None
    try:
        df = df_from_store(abundance_json)
        ss = df_from_store(ss_json)
        df, _, groups, _ = apply_samplesheet(df, ss)

        if df["sample"].nunique() < 2:
            return None

        ordination_df, variance_explained, axis_prefix = compute_beta_ordination(
            df, method=method or "pcoa", n_axes=3
        )

        named_groups = [g for g in groups if g != "All"]
        sample_to_groups: dict[str, list[str]] = {}
        if named_groups:
            for g in named_groups:
                for s in groups[g]:
                    sample_to_groups.setdefault(s, []).append(g)
        else:
            for s in groups["All"]:
                sample_to_groups[s] = ["All"]

        records = [
            {
                "sample": row["sample"],
                "axis1": row["axis1"],
                "axis2": row["axis2"],
                "axis3": row["axis3"],
                "groups": sample_to_groups.get(row["sample"], ["All"]),
            }
            for _, row in ordination_df.iterrows()
        ]
        return json.dumps({
            "records": records,
            "variance_explained": variance_explained,
            "axis_prefix": axis_prefix,
        })
    except Exception:
        return None


# 3. Render the ordination scatter plot
@callback(
    Output("beta-diversity-plot", "figure"),
    Output("beta-diversity-plot", "style"),
    Output("beta-plot-warning", "children"),
    Input("store-beta-data", "data"),
    Input("beta-groups-included", "value"),
    Input("checklist-beta-show-labels", "value"),
    Input("slider-beta-point-size", "value"),
    Input("dropdown-beta-palette", "value"),
    Input("slider-beta-fontsize", "value"),
    Input("input-beta-fig-width", "value"),
    Input("input-beta-fig-height", "value"),
    Input("input-beta-xtitle", "value"),
    Input("input-beta-ytitle", "value"),
    Input("input-beta-title", "value"),
    Input("dropdown-beta-legend", "value"),
    Input("checklist-beta-ellipses", "value"),
)
def render_beta_plot(
    data_json, included_groups, show_labels_val, point_size, palette_name,
    font_size, fig_width, fig_height, x_title, y_title, plot_title, legend_pos, show_ellipses=None,
):
    fig_w = int(fig_width or 900)
    fig_h = int(fig_height or 600)
    graph_style = {"height": f"{fig_h + GRAPH_GAP_PX}px"}
    font_size = int(font_size or 12)
    point_size = int(point_size or 9)

    def empty(msg="Upload an abundance TSV on the Upload page to get started.", error=False):
        f = go.Figure()
        f.update_layout(
            template="simple_white", autosize=False, width=fig_w, height=fig_h,
            annotations=[{"text": msg, "xref": "paper", "yref": "paper",
                          "x": 0.5, "y": 0.5, "showarrow": False,
                          "font": {"size": 13, "color": "#c0392b" if error else "#9ab0c8"}}],
        )
        return f

    if not data_json:
        return empty(), graph_style, ""
    if not included_groups:
        return empty("No groups selected."), graph_style, ""

    try:
        payload = json.loads(data_json)
        records = payload["records"]
        variance_explained = payload["variance_explained"]
        axis_prefix = payload["axis_prefix"]

        palette = PALETTES.get(palette_name, PALETTES["Plotly (default)"])
        show_labels = bool(show_labels_val) and "show" in show_labels_val

        var1 = variance_explained[0] if len(variance_explained) > 0 else 0.0
        var2 = variance_explained[1] if len(variance_explained) > 1 else 0.0
        default_xtitle = f"{axis_prefix}1 ({var1:.1f}%)"
        default_ytitle = f"{axis_prefix}2 ({var2:.1f}%)"

        fig = go.Figure()
        skipped_groups = []
        for i, g in enumerate(included_groups):
            color = palette[i % len(palette)]
            group_records = [r for r in records if g in r["groups"]]
            if not group_records:
                continue
            xs = [r["axis1"] for r in group_records]
            ys = [r["axis2"] for r in group_records]
            samples = [r["sample"] for r in group_records]

            if show_ellipses and "show" in show_ellipses:
                ellipse = _group_spread_ellipse(xs, ys)
                if ellipse is None:
                    skipped_groups.append(g)
                else:
                    rgb = tuple(int(color[j:j + 2], 16) for j in (1, 3, 5))
                    fig.add_trace(go.Scatter(
                        x=ellipse[0], y=ellipse[1], mode="lines",
                        line=dict(color=color, width=2),
                        fill="toself", fillcolor=f"rgba({rgb[0]},{rgb[1]},{rgb[2]},0.15)",
                        legendgroup=g, showlegend=False, hoverinfo="skip",
                    ))

            fig.add_trace(go.Scatter(
                x=xs, y=ys, mode="markers+text" if show_labels else "markers",
                name=g,
                legendgroup=g,
                text=samples,
                textposition="top center",
                textfont=dict(size=max(font_size - 3, 1)),
                marker=dict(size=point_size, color=color, line=dict(width=1, color="#ffffff")),
                hovertemplate=f"<b>%{{text}}</b><br>{axis_prefix}1: %{{x:.3f}}<br>{axis_prefix}2: %{{y:.3f}}<extra></extra>",
            ))

        legend, margin_extra = _legend_layout(legend_pos or "right")
        margin = {"l": 60, "r": 20, "t": 40, "b": 60, **margin_extra}

        fig.update_layout(
            template="simple_white",
            autosize=False, width=fig_w, height=fig_h,
            showlegend=legend_pos != "hidden",
            legend=legend,
            title=dict(text=plot_title, font=dict(size=font_size + 2)) if plot_title else None,
            xaxis=dict(title=dict(text=x_title or default_xtitle, font=dict(size=font_size)),
                       tickfont=dict(size=max(font_size - 1, 1)), zeroline=True),
            yaxis=dict(title=dict(text=y_title or default_ytitle, font=dict(size=font_size)),
                       tickfont=dict(size=max(font_size - 1, 1)), zeroline=True),
            font=dict(size=font_size),
            margin=margin,
            hovermode="closest",
        )

        warning = ""
        if skipped_groups:
            warning = ("95% spread ellipses could not be drawn for: "
                       + ", ".join(skipped_groups)
                       + ". Each group needs at least three non-collinear samples.")
        return fig, graph_style, warning

    except Exception as e:
        return empty(f"Error: {e}", error=True), graph_style, ""


# 3b. Render the interactive 3D ordination using the same sample coordinates.
@callback(
    Output("beta-diversity-3d-plot", "figure"),
    Output("beta-diversity-3d-plot", "style"),
    Input("store-beta-data", "data"),
    Input("beta-groups-included", "value"),
    Input("checklist-beta-show-labels", "value"),
    Input("slider-beta-point-size", "value"),
    Input("dropdown-beta-palette", "value"),
    Input("slider-beta-fontsize", "value"),
    Input("input-beta-fig-width", "value"),
    Input("input-beta-fig-height", "value"),
    Input("input-beta-xtitle", "value"),
    Input("input-beta-ytitle", "value"),
    Input("input-beta-title", "value"),
    Input("dropdown-beta-legend", "value"),
)
def render_beta_3d_plot(
    data_json, included_groups, show_labels_val, point_size, palette_name,
    font_size, fig_width, fig_height, x_title, y_title, plot_title, legend_pos,
):
    fig_w = int(fig_width or 900)
    fig_h = int(fig_height or 600)
    graph_style = {"height": f"{fig_h + GRAPH_GAP_PX}px"}
    font_size = int(font_size or 12)
    point_size = int(point_size or 9)

    def empty(msg, error=False):
        fig = go.Figure()
        fig.update_layout(
            template="simple_white", autosize=False, width=fig_w, height=fig_h,
            annotations=[{"text": msg, "xref": "paper", "yref": "paper",
                          "x": 0.5, "y": 0.5, "showarrow": False,
                          "font": {"size": 13, "color": "#c0392b" if error else "#9ab0c8"}}],
        )
        return fig, graph_style

    if not data_json:
        return empty("Upload an abundance TSV on the Upload page to get started.")
    if not included_groups:
        return empty("No groups selected.")

    try:
        payload = json.loads(data_json)
        records = payload["records"]
        variance = payload["variance_explained"]
        prefix = payload["axis_prefix"]
        palette = PALETTES.get(palette_name, PALETTES["Plotly (default)"])
        show_labels = bool(show_labels_val) and "show" in show_labels_val

        fig = go.Figure()
        for i, group in enumerate(included_groups):
            group_records = [record for record in records if group in record["groups"]]
            if not group_records:
                continue
            fig.add_trace(go.Scatter3d(
                x=[record["axis1"] for record in group_records],
                y=[record["axis2"] for record in group_records],
                z=[record["axis3"] for record in group_records],
                text=[record["sample"] for record in group_records],
                mode="markers+text" if show_labels else "markers",
                name=group,
                textposition="top center",
                textfont=dict(size=max(font_size - 3, 1)),
                marker=dict(size=point_size, color=palette[i % len(palette)],
                            line=dict(width=1, color="#ffffff")),
                hovertemplate=(f"<b>%{{text}}</b><br>{prefix}1: %{{x:.3f}}"
                               f"<br>{prefix}2: %{{y:.3f}}<br>{prefix}3: %{{z:.3f}}<extra></extra>"),
            ))

        axis_titles = [
            f"{prefix}{i + 1} ({variance[i] if i < len(variance) else 0.0:.1f}%)"
            for i in range(3)
        ]
        scene_axis_style = dict(
            showbackground=True, backgroundcolor="#E5ECF6",
            showgrid=True, gridcolor="white", gridwidth=2,
            showline=False, ticks="", zeroline=True, zerolinecolor="white",
        )
        legend, margin_extra = _legend_layout(legend_pos or "right")
        fig.update_layout(
            template="simple_white", autosize=False, width=fig_w, height=fig_h,
            title=dict(text=f"{plot_title} (3D)" if plot_title else "3D ordination",
                       font=dict(size=font_size + 2)),
            scene=dict(
                xaxis=dict(title=x_title or axis_titles[0], **scene_axis_style),
                yaxis=dict(title=y_title or axis_titles[1], **scene_axis_style),
                zaxis=dict(title=axis_titles[2], **scene_axis_style),
            ),
            font=dict(size=font_size), showlegend=legend_pos != "hidden", legend=legend,
            margin={"l": 60, "r": 20, "t": 40, "b": 60, **margin_extra},
            uirevision="beta-3d",
        )
        return fig, graph_style
    except Exception as e:
        return empty(f"Error: {e}", error=True)


# 3c. Clustered heatmap of Bray-Curtis dissimilarities (average linkage)
@callback(
    Output("beta-heatmap-plot", "figure"),
    Output("beta-heatmap-plot", "style"),
    Input("store-abundance", "data"),
    Input("store-samplesheet", "data"),
    Input("beta-groups-included", "value"),
    Input("slider-beta-fontsize", "value"),
    Input("input-beta-fig-width", "value"),
    Input("input-beta-heatmap-height", "value"),
    Input("dropdown-beta-heatmap-scale", "value"),
    Input("dropdown-beta-legend", "value"),
)
def render_beta_heatmap(abundance_json, ss_json, included_groups, font_size, fig_width,
                        heatmap_height, colorscale, legend_pos):
    font_size = int(font_size or 12)
    size = int(fig_width or 900)
    height = int(heatmap_height or 650)
    # Push the heatmap down so it clears the scatter plot's x-axis title
    style = {"height": f"{height + GRAPH_GAP_PX}px", "marginTop": f"{GRAPH_GAP_PX}px"}
    fig = go.Figure()
    fig.update_layout(template="simple_white", autosize=False, width=size, height=height)

    def message(msg):
        fig.update_layout(annotations=[{"text": msg, "xref": "paper", "yref": "paper",
                                        "x": 0.5, "y": 0.5, "showarrow": False,
                                        "font": {"size": 13, "color": "#9ab0c8"}}])
        return fig, style

    if not abundance_json or not included_groups:
        return message("No data to cluster.")
    try:
        df = df_from_store(abundance_json)
        ss = df_from_store(ss_json)
        df, _, groups, _ = apply_samplesheet(df, ss)
        samples = {s for g in included_groups for s in groups.get(g, [])}
        dist, names = compute_beta_distance_matrix(df, sorted(samples))
        if len(names) < 2:
            return message("At least two samples are needed for clustering.")

        order = leaves_list(linkage(squareform(dist, checks=False), method="average"))
        names = [names[i] for i in order]
        dist = dist[np.ix_(order, order)]

        pos = legend_pos or "right"
        if pos == "bottom":
            colorbar = dict(title="Bray-Curtis", orientation="h", x=0.5, xanchor="center",
                            y=-0.3, yanchor="top", len=0.5)
        elif pos == "top":
            colorbar = dict(title="Bray-Curtis", orientation="h", x=0.5, xanchor="center",
                            y=1.02, yanchor="bottom", len=0.5)
        else:
            colorbar = dict(title="Bray-Curtis")

        fig.add_trace(go.Heatmap(
            z=dist, x=names, y=names, colorscale=colorscale or "Viridis_r", zmin=0, zmax=1,
            showscale=pos != "hidden", colorbar=colorbar,
            hovertemplate="%{y} vs %{x}<br>%{z:.3f}<extra></extra>",
        ))
        fig.update_layout(
            title=dict(text="Bray-Curtis dissimilarity (hierarchically clustered)",
                       font=dict(size=font_size + 2)),
            font=dict(size=font_size),
            xaxis=dict(type="category", tickangle=-45, tickfont=dict(size=max(font_size - 2, 1))),
            yaxis=dict(type="category", autorange="reversed",
                       tickfont=dict(size=max(font_size - 2, 1))),
            margin=dict(l=100, r=20, t=90 if pos == "top" else 50,
                        b=190 if pos == "bottom" else 100),
        )
        return fig, style
    except Exception as e:
        return message(f"Error: {e}")


# 4. HTML export
@callback(
    Output("download-beta-html", "data"),
    Input("btn-export-beta-html", "n_clicks"),
    State("beta-diversity-plot", "figure"),
    prevent_initial_call=True,
)
def export_beta_html(n, figure):
    if not n or not figure:
        return dash.no_update
    html_str = go.Figure(figure).to_html(full_html=True, include_plotlyjs="cdn")
    return dict(content=html_str, filename="beta_diversity_export.html", type="text/html")


@callback(
    Output("download-beta-3d-html", "data"),
    Input("btn-export-beta-3d-html", "n_clicks"),
    State("beta-diversity-3d-plot", "figure"),
    prevent_initial_call=True,
)
def export_beta_3d_html(n, figure):
    if not n or not figure:
        return dash.no_update
    html_str = go.Figure(figure).to_html(full_html=True, include_plotlyjs="cdn")
    return dict(content=html_str, filename="beta_diversity_3d_export.html", type="text/html")


# Save beta-diversity controls to JSON
@callback(
    Output("download-beta-settings", "data"),
    Input("btn-save-beta-settings", "n_clicks"),
    State("dropdown-beta-method", "value"),
    State("beta-groups-included", "value"),
    State("checklist-beta-show-labels", "value"),
    State("slider-beta-point-size", "value"),
    State("dropdown-beta-palette", "value"),
    State("slider-beta-fontsize", "value"),
    State("input-beta-fig-width", "value"),
    State("input-beta-fig-height", "value"),
    State("input-beta-xtitle", "value"),
    State("input-beta-ytitle", "value"),
    State("input-beta-title", "value"),
    State("dropdown-beta-legend", "value"),
    State("dropdown-beta-heatmap-scale", "value"),
    State("input-beta-heatmap-height", "value"),
    State("checklist-beta-ellipses", "value"),
    prevent_initial_call=True,
)
def save_beta_settings(n, method, groups, show_labels, point_size, palette,
                      font_size, fig_width, fig_height, x_title, y_title, plot_title,
                      legend_pos, heatmap_scale, heatmap_height, show_ellipses):
    if not n:
        return dash.no_update
    settings = {
        "method": method,
        "groups": groups,
        "show_labels": show_labels,
        "point_size": point_size,
        "palette": palette,
        "font_size": font_size,
        "fig_width": fig_width,
        "fig_height": fig_height,
        "x_title": x_title,
        "y_title": y_title,
        "plot_title": plot_title,
        "legend_position": legend_pos,
        "heatmap_scale": heatmap_scale,
        "heatmap_height": heatmap_height,
        "show_ellipses": show_ellipses,
    }
    return dict(content=json.dumps(settings, indent=2),
                filename="beta_diversity_settings.json", type="application/json")


# Load beta-diversity settings from JSON
@callback(
    Output("dropdown-beta-method", "value", allow_duplicate=True),
    Output("beta-groups-included", "value", allow_duplicate=True),
    Output("checklist-beta-show-labels", "value", allow_duplicate=True),
    Output("slider-beta-point-size", "value", allow_duplicate=True),
    Output("dropdown-beta-palette", "value", allow_duplicate=True),
    Output("slider-beta-fontsize", "value", allow_duplicate=True),
    Output("input-beta-fig-width", "value", allow_duplicate=True),
    Output("input-beta-fig-height", "value", allow_duplicate=True),
    Output("input-beta-xtitle", "value", allow_duplicate=True),
    Output("input-beta-ytitle", "value", allow_duplicate=True),
    Output("input-beta-title", "value", allow_duplicate=True),
    Output("dropdown-beta-legend", "value", allow_duplicate=True),
    Output("dropdown-beta-heatmap-scale", "value", allow_duplicate=True),
    Output("input-beta-heatmap-height", "value", allow_duplicate=True),
    Output("checklist-beta-ellipses", "value", allow_duplicate=True),
    Output("upload-beta-settings-status", "children"),
    Input("upload-beta-settings", "contents"),
    State("upload-beta-settings", "filename"),
    State("beta-groups-included", "options"),
    prevent_initial_call=True,
)
def load_beta_settings(contents, filename, group_options):
    if not contents:
        return (dash.no_update,) * 15 + ("",)
    try:
        _header, encoded = contents.split(",", 1)
        settings = json.loads(base64.b64decode(encoded).decode("utf-8"))
        available_groups = {option["value"] for option in (group_options or [])}
        selected_groups = [
            group for group in settings.get("groups", list(available_groups))
            if group in available_groups
        ]
        return (
            settings.get("method", "pcoa"),
            selected_groups,
            settings.get("show_labels", []),
            settings.get("point_size", 9),
            settings.get("palette", "Plotly (default)"),
            settings.get("font_size", 12),
            settings.get("fig_width", 900),
            settings.get("fig_height", 600),
            settings.get("x_title", ""),
            settings.get("y_title", ""),
            settings.get("plot_title", ""),
            settings.get("legend_position", "right"),
            settings.get("heatmap_scale", "Viridis_r"),
            settings.get("heatmap_height", 650),
            settings.get("show_ellipses", []),
            str(filename or "Loaded settings"),
        )
    except (ValueError, KeyError, TypeError) as error:
        return (dash.no_update,) * 15 + (f"Could not load settings: {error}",)


# Clear beta-diversity settings and restore defaults
@callback(
    Output("upload-beta-settings-status", "children", allow_duplicate=True),
    Output("upload-beta-settings", "contents"),
    Output("upload-beta-settings", "filename"),
    Output("dropdown-beta-method", "value", allow_duplicate=True),
    Output("beta-groups-included", "value", allow_duplicate=True),
    Output("checklist-beta-show-labels", "value", allow_duplicate=True),
    Output("slider-beta-point-size", "value", allow_duplicate=True),
    Output("dropdown-beta-palette", "value", allow_duplicate=True),
    Output("slider-beta-fontsize", "value", allow_duplicate=True),
    Output("input-beta-fig-width", "value", allow_duplicate=True),
    Output("input-beta-fig-height", "value", allow_duplicate=True),
    Output("input-beta-xtitle", "value", allow_duplicate=True),
    Output("input-beta-ytitle", "value", allow_duplicate=True),
    Output("input-beta-title", "value", allow_duplicate=True),
    Output("dropdown-beta-legend", "value", allow_duplicate=True),
    Output("dropdown-beta-heatmap-scale", "value", allow_duplicate=True),
    Output("input-beta-heatmap-height", "value", allow_duplicate=True),
    Output("checklist-beta-ellipses", "value", allow_duplicate=True),
    Input("btn-clear-beta-settings", "n_clicks"),
    State("beta-groups-included", "options"),
    prevent_initial_call=True,
)
def clear_beta_settings(n, group_options):
    if not n:
        return (dash.no_update,) * 18
    all_groups = [option["value"] for option in (group_options or [])]
    return (
        "", None, None,
        "pcoa", all_groups, [], 9, "Plotly (default)", 12,
        900, 600, "", "", "",
        "right", "Viridis_r", 650, [],
    )
