import pandas as pd
import matplotlib.pyplot as plt

# ======================
# USER SETTINGS
# ======================

mito_csv = "label_counts_matrix.csv"
cell_csv = "cell_counts_matrix.csv"

# Order of x-ticks (conditions)
xtick_order = [
    "Su9RFP_LA_Tubulin-FR_5h_CTL", 
    "Su9RFP_LA_Tubulin-FR_5h_CCCP_0.5", 
    "Su9RFP_LA_Tubulin-FR_5h_CCCP_1", 
    "Su9RFP_LA_Tubulin-FR_5h_CCCP_2", 
    "Su9RFP_LA_Tubulin-FR_5h_CCCP_10",
    "Su9RFP_LA_Tubulin-FR_2h_CTL",
    "Su9RFP_LA_Tubulin-FR_2h_DMSO",
    "Su9RFP_LA_Tubulin-FR_2h_CCCP_0.5",
    "Su9RFP_LA_Tubulin-FR_2h_CCCP_1",
    "Su9RFP_LA_Tubulin-FR_2h_CCCP_2",
    "Su9RFP_LA_Tubulin-FR_2h_CCCP_10",
    "Su9RFP_LA_Tubulin-FR_2h_Sorbitol_100",
    "Su9RFP_LA_Tubulin-FR_2h_Sorbitol_100_CCCP_10"

]

# Optional: custom labels for xticks (same length/order as xtick_order)
xtick_labels = [
    "CTL 5h",
    "CCCP 5h 0.5",
    "CCCP 5h 1",
    "CCCP 5h 2",
    "CCCP 5h 10",
    "CTL 2h",
    "DMSO 2h",
    "CCCP 2h 0.5",
    "CCCP 2h 1",
    "CCCP 2h 2",
    "CCCP 2h 10",
    "Sorbitol 2h 100",
    "Sorbitol 2h 100 CCCP 10"
]

# Which columns (counts) to plot
columns_to_plot = ["Mito", "TNT"]

# ======================
# LOAD DATA
# ======================

df_mito = pd.read_csv(mito_csv)
df_cell = pd.read_csv(cell_csv)
# Keep only rows that are in xtick_order
df_mito = df_mito[df_mito["condition"].isin(xtick_order)]
df_cell = df_cell[df_cell["condition"].isin(xtick_order)]

# Reindex to enforce order and exact match
df_mito = df_mito.set_index("condition").reindex(xtick_order).reset_index()
df_cell = df_cell.set_index("condition").reindex(xtick_order).reset_index()

# Sanity check
if df_mito["condition"].isna().any():
    missing = [c for c, v in zip(xtick_order, df_mito["condition"]) if pd.isna(v)]
    raise ValueError(f"Missing conditions in CSV: {missing}")

if len(xtick_labels) != len(df_mito):
    raise ValueError(f"{len(df_mito)} data points but {len(xtick_labels)} labels")

# ======================
# PREPARE DATA
# ======================

# total valid cells (exclude "Other")
df_cell["valid_cells"] = df_cell[["A431", "HDF"]].sum(axis=1)

# avoid division by zero
if (df_cell["valid_cells"] == 0).any():
    raise ValueError("Some conditions have zero valid cells")

# normalize TNT by number of cells
df_mito["TNT_norm"] = df_mito["TNT"] / df_cell["valid_cells"]

# keep Mito as-is OR normalize as well (choose one)
df_mito["Mito_norm"] = df_mito["Mito"] / df_cell["valid_cells"]

# total for percentage
total = df_mito["TNT_norm"] + df_mito["Mito_norm"]

# avoid division by zero
if (total == 0).any():
    raise ValueError("Some conditions have zero total (TNT + Mito)")

# percentages
df_mito["TNT_pct"] = df_mito["TNT_norm"] / total * 100
df_mito["Mito_pct"] = df_mito["Mito_norm"] / total * 100


# ======================
# PLOT (STACKED)
# ======================

fig, ax = plt.subplots()

x = range(len(df_mito))

ax.bar(x, df_mito["Mito_pct"], label="Mito")
ax.bar(x, df_mito["TNT_pct"], bottom=df_mito["Mito_pct"], label="TNT")

# X-axis
ax.set_xticks(x)
ax.set_xticklabels(xtick_labels, rotation=45, ha="right")

ax.set_ylabel("Percentage (%)")
ax.set_ylim(0, 100)
ax.legend()

plt.tight_layout()
plt.show()