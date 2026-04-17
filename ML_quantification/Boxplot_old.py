import pandas as pd
import matplotlib.pyplot as plt

# ======================
# USER SETTINGS
# ======================

mito_csv = "label_counts_matrix.csv"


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
columns_to_plot = ["Mito"]
columns_labels = {
    "Mito": "Mitochondria-containing TNT"
}

# ======================
# LOAD DATA
# ======================

df_mito = pd.read_csv(mito_csv)


# Keep only rows that are in xtick_order
df_mito = df_mito[df_mito["condition"].isin(xtick_order)]


# Reindex to enforce order and exact match
df_mito = df_mito.set_index("condition").reindex(xtick_order).reset_index()

# Sanity check
if df_mito["condition"].isna().any():
    missing = [c for c, v in zip(xtick_order, df_mito["condition"]) if pd.isna(v)]
    raise ValueError(f"Missing conditions in CSV: {missing}")

if len(xtick_labels) != len(df_mito):
    raise ValueError(f"{len(df_mito)} data points but {len(xtick_labels)} labels")

# ======================
# PLOT
# ======================

fig, ax = plt.subplots()

x = range(len(df_mito))
bar_width = 0.2

for i, col in enumerate(columns_to_plot):
    ax.bar(
        [xi + i * bar_width for xi in x],
        df_mito[col],
        width=bar_width,
        label=columns_labels.get(col, col)
    )

# Center ticks
ax.set_xticks([xi + bar_width * (len(columns_to_plot) - 1) / 2 for xi in x])
ax.set_xticklabels(xtick_labels, rotation=45, ha="right")

ax.set_ylabel("Count")
ax.legend()

plt.tight_layout()
plt.savefig("TNT_draft.png", dpi=300, bbox_inches="tight")
plt.show()
