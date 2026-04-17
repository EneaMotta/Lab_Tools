import tkinter as tk
from tkinter import filedialog, simpledialog, messagebox
import os
import uuid
import json
import csv
import random
from pathlib import Path
from readlif.reader import LifFile
import tifffile
import numpy as np

def main():
    # Hide main tkinter window
    root = tk.Tk()
    root.withdraw()

    # Ask for .lif file
    file_path = filedialog.askopenfilename(
        title="Select .lif file",
        filetypes=[("LIF files", "*.lif"), ("All files", "*.*")]
    )
    if not file_path:
        return

    # Ask for number of images to extract
    num_images = simpledialog.askinteger(
        "Number of images",
        "How many images to extract? (0 for all)",
        minvalue=0
    )
    if num_images is None:
        return

    # Open the .lif file
    try:
        lif = LifFile(file_path)
        images = list(lif.get_iter_image())
    except Exception as e:
        messagebox.showerror("Error", f"Failed to open file: {e}")
        return

    total_images = len(images)
    if total_images == 0:
        messagebox.showerror("Error", "No images found in the file.")
        return

    if num_images == 0 or num_images > total_images:
        num_images = total_images

    # Randomly select indices
    selected_indices = random.sample(range(total_images), num_images)

    # Ask for output directory
    output_dir = filedialog.askdirectory(title="Select output directory")
    if not output_dir:
        output_dir = Path(file_path).parent / "output"
        output_dir.mkdir(exist_ok=True)
    output_dir = Path(output_dir)

    # Get channel names
    if images:
        num_channels = images[0].channels
        channel_names_default = [f"Channel_{i+1}" for i in range(num_channels)]
        channel_names = []
        for i in range(num_channels):
            default_name = channel_names_default[i]
            name = simpledialog.askstring(
                f"Channel {i+1}",
                f"Name for channel {i+1}:",
                initialvalue=default_name
            )
            if not name:
                name = default_name
            channel_names.append(name)
    else:
        channel_names = []

    # Process selected images
    manifest = {}
    metadata = []

    for idx in selected_indices:
        img = images[idx]
        original_name = img.name
        uid = str(uuid.uuid4())
        output_path = output_dir / f"{uid}.tif"

        # Get the full image array
        dims = img.dims  # (z, t, c, y, x)
        dims_c = img.channels
        dims_z = 1  # Assume single Z-slice for memory reasons
        dims_t = 1  # Assume single time point
        
        # Get shape from a sample frame
        sample_frame_pil = img.get_frame(z=0, t=0, c=0)
        sample_frame = np.array(sample_frame_pil)
        dims_y, dims_x = sample_frame.shape
        
        # Check memory usage
        total_elements = dims_z * dims_t * dims_c * dims_y * dims_x
        size_bytes = total_elements * np.dtype(sample_frame.dtype).itemsize
        if size_bytes > 4 * 1024**3:  # 4GB limit
            messagebox.showerror("Error", f"Image too large to process: {size_bytes / 1024**3:.1f} GB. Skipping this image.")
            continue
        
        array = np.zeros((dims_z, dims_t, dims_c, dims_y, dims_x), dtype=sample_frame.dtype)
        
        for z in range(dims_z):
            for t in range(dims_t):
                for c in range(dims_c):
                    frame_pil = img.get_frame(z=z, t=t, c=c)
                    frame = np.array(frame_pil)
                    array[z, t, c] = frame

        # Save as TIFF stack (ImageJ compatible)
        tifffile.imwrite(str(output_path), array, imagej=True)

        manifest[uid] = original_name

        meta = {
            "FileName": f"{uid}.tif",
            "PathName": str(output_dir),
            "OriginalName": original_name,
            "Channels": channel_names
        }
        metadata.append(meta)

    # Save manifest
    manifest_path = output_dir / "manifest.json"
    if manifest_path.exists():
        with open(manifest_path, "r") as f:
            existing_manifest = json.load(f)
        existing_manifest.update(manifest)
        manifest = existing_manifest
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=4)

    # Save metadata CSV for Cell Profiler
    metadata_path = output_dir / "metadata.csv"
    if metadata:
        fieldnames = ["FileName", "PathName", "OriginalName"] + [f"Channel_{i+1}" for i in range(len(channel_names))]
        all_metadata = metadata
        if metadata_path.exists():
            existing_metadata = []
            with open(metadata_path, "r", newline='') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    meta = {
                        "FileName": row["FileName"],
                        "PathName": row["PathName"],
                        "OriginalName": row["OriginalName"],
                        "Channels": [row.get(f"Channel_{i+1}", "") for i in range(len(channel_names))]
                    }
                    existing_metadata.append(meta)
            all_metadata = existing_metadata + metadata
        with open(metadata_path, "w", newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for meta in all_metadata:
                row = {
                    "FileName": meta["FileName"],
                    "PathName": meta["PathName"],
                    "OriginalName": meta["OriginalName"]
                }
                for i, ch in enumerate(meta["Channels"]):
                    row[f"Channel_{i+1}"] = ch
                writer.writerow(row)

    messagebox.showinfo("Done", f"Processed {len(selected_indices)} images.\nOutput in {output_dir}")

if __name__ == "__main__":
    main()
