# =============================================================================
#  panel_prep.py  –  Microscopy Panel Preparation Script
#  ImageJ / Fiji  |  Jython
#
#  Workflow
#  --------
#  1. Collects all currently open hyperstacks (e.g. opened from a .lif via
#     BioFormats "Default Hyperstack" option).
#  2. Prompts for an output folder.
#  3. Detects channel count & bit depth from the first open image.
#  4. Displays each channel of that reference image as a preview (with
#     auto-contrast for preview purposes only).
#  5. Shows a configuration dialog:
#        - checkbox  : keep / skip each channel
#        - min / max : B&C display range to apply (same values for all series)
#  6. For every open image, inside a sub-folder named after that image:
#        - saves a grayscale 8-bit TIFF per kept channel (B&C baked in)
#        - saves a composite RGB TIFF of all kept channels
#
#  Notes
#  -----
#  * If a series has Z-slices a maximum-intensity projection is made first,
#    so outputs are always 2-D (single plane per channel).
#  * If a series has time-points, the current active time-point is used.
#  * Channel colours in the composite follow ImageJ convention:
#    slot 1 = red, 2 = green, 3 = blue, 4 = grey, 5 = cyan, 6 = magenta,
#    7 = yellow.
# =============================================================================

from ij                 import IJ, WindowManager, ImagePlus
from ij.gui             import GenericDialog
from ij.io              import DirectoryChooser
from ij.plugin          import ChannelSplitter, RGBStackMerge, ZProjector
from ij.process         import ImageConverter
from ij.measure         import Calibration
from ij.gui             import Overlay, Line
from java.awt            import BasicStroke, Color
import os


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def sanitize(name):
    """Return a filesystem-safe version of *name*."""
    result = ""
    for c in name:
        result += c if (c.isalnum() or c in " _-.") else "_"
    return result.strip() or "image"


def try_get_channel_labels(imp, n_channels):
    """
    Try to read channel labels stored in the stack slice labels by BioFormats.
    Falls back to 'Ch N' if nothing is found.
    """
    labels = []
    stack = imp.getStack()
    for c in range(1, n_channels + 1):
        idx = imp.getStackIndex(c, 1, 1)          # channel, z=1, t=1
        lbl = stack.getSliceLabel(idx) if stack is not None else None
        labels.append(lbl.strip() if lbl and lbl.strip() else "Ch %d" % c)
    return labels


def add_scalebar_to_image(imp, scalebar_um):
    """
    Draw a scalebar directly onto the image pixels (in micrometers).
    """
    if scalebar_um <= 0:
        return

    # Calibration check
    cal = imp.getCalibration()
    pixel_um = cal.pixelWidth if hasattr(cal, 'pixelWidth') and cal.pixelWidth > 0 else 1.0

    scalebar_px = int(round(scalebar_um / pixel_um))
    if scalebar_px < 1:
        return

    width = imp.getWidth()
    height = imp.getHeight()

    margin = 50
    x1 = max(margin, width - scalebar_px - margin)
    x2 = min(width - margin, x1 + scalebar_px)
    y = height - margin

    ip = imp.getProcessor()

    # set drawing color depending on image type
    if imp.getType() == ImagePlus.COLOR_RGB:
        ip.setColor(Color.WHITE)
    else:
        ip.setValue(255)

    ip.setLineWidth(8)  # thicker line
    ip.drawLine(x1, y, x2, y)

    cap_height = 6
    ip.drawLine(x1, y - cap_height, x1, y + cap_height)
    ip.drawLine(x2, y - cap_height, x2, y + cap_height)

    imp.updateAndDraw()


def flatten_z(imp):
    """
    If *imp* has more than one Z-slice, return a maximum-intensity projection.
    Otherwise return a duplicate of *imp*.
    """
    if imp.getNSlices() > 1:
        IJ.log("    Z-stack detected (%d slices) → max projection" % imp.getNSlices())
        zp = ZProjector(imp)
        zp.setMethod(ZProjector.MAX_METHOD)
        zp.doHyperStackProjection(True)
        return zp.getProjection()
    return imp.duplicate()


def show_config_dialog(ref_title, n_ch, bit_depth, max_val, ch_labels):
    """
    Show a configuration dialog for channel settings.
    Returns (scalebar_length, settings) or (None, None) if cancelled.
    """
    colors = ["Red", "Green", "Blue", "Grey", "Cyan", "Magenta", "Yellow"]
    
    gd = GenericDialog("Panel Prep  –  Channel Configuration")
    gd.addMessage("Reference image : " + ref_title)
    gd.addMessage("Channels detected : %d     Bit depth : %d-bit     Max value : %d"
                  % (n_ch, bit_depth, max_val))
    gd.addMessage("Preview windows are open – inspect them, then fill in the "
                  "settings below.")
    gd.addMessage("(Settings will be applied identically to EVERY open series.)")
    gd.addMessage("_" * 62)
    gd.addMessage("")
    gd.addMessage("Scalebar:")
    gd.addNumericField("  Length (micrometers, 0 = no scalebar) :", 0, 0)
    gd.addMessage("")
    gd.addMessage("Channels:")
    gd.addMessage("_" * 62)

    for i in range(n_ch):
        gd.addMessage("")
        gd.addCheckbox("  Keep  [ %s ]" % ch_labels[i], True)
        gd.addNumericField("  %s  –  Min :" % ch_labels[i], 0,       0)
        gd.addNumericField("  %s  –  Max :" % ch_labels[i], max_val, 0)
        gd.addChoice("  %s  –  Color :" % ch_labels[i], colors, colors[min(i, 6)])

    gd.showDialog()

    if gd.wasCanceled():
        return None, None

    # Parse results
    scalebar_length = int(gd.getNextNumber())
    
    settings = []
    for i in range(n_ch):
        keep    = gd.getNextBoolean()
        ch_min  = int(gd.getNextNumber())
        ch_max  = int(gd.getNextNumber())
        color   = gd.getNextChoice()
        settings.append((keep, ch_min, ch_max, color))
    
    return scalebar_length, settings


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():

    # ── 1. Collect open images ───────────────────────────────────────────────
    titles = WindowManager.getImageTitles()
    if not titles:
        IJ.error("Panel Prep", "No open images found!\n"
                 "Please open your .lif series via BioFormats first.")
        return

    images = [WindowManager.getImage(t) for t in titles]
    images = [img for img in images
              if img is not None and img.getNChannels() >= 1]

    if not images:
        IJ.error("Panel Prep", "No valid multi-channel images found!")
        return

    IJ.log("=" * 60)
    IJ.log("Panel Prep  –  found %d open image(s)" % len(images))
    for img in images:
        IJ.log("  • %s  [C=%d  Z=%d  T=%d  %d-bit]" % (
            img.getTitle(),
            img.getNChannels(), img.getNSlices(), img.getNFrames(),
            img.getBitDepth()))

    # ── 2. Output folder ─────────────────────────────────────────────────────
    dc = DirectoryChooser("Select output folder")
    output_dir = dc.getDirectory()
    if not output_dir:
        IJ.log("Cancelled – no output folder chosen.")
        return
    IJ.log("Output folder: " + output_dir)

    # ── 3. Reference image metadata ──────────────────────────────────────────
    ref       = images[0]
    n_ch      = ref.getNChannels()
    bit_depth = ref.getBitDepth()
    max_val   = int(2 ** bit_depth - 1)
    ch_labels = try_get_channel_labels(ref, n_ch)

    IJ.log("Reference: %s | channels=%d | %d-bit | max=%d" % (
        ref.getTitle(), n_ch, bit_depth, max_val))

    # ── 4. Show channel previews ─────────────────────────────────────────────
    IJ.log("Opening channel previews …")
    preview_flat   = flatten_z(ref)          # 2-D version for preview
    preview_splits = ChannelSplitter.split(preview_flat)
    previews       = []
    for i, ch in enumerate(preview_splits):
        ch.setTitle("[PREVIEW]  %s" % ch_labels[i])
        IJ.run(ch, "Enhance Contrast", "saturated=0.35")   # auto only for preview
        ch.show()
        previews.append(ch)

    # ── 5. Configuration dialog ──────────────────────────────────────────────
    IJ.log("Opening configuration dialog…")
    scalebar_length, settings = show_config_dialog(
        ref.getTitle(), n_ch, bit_depth, max_val, ch_labels)

    # Close previews regardless of OK / Cancel
    for p in previews:
        p.close()

    if scalebar_length is None or settings is None:
        IJ.log("Cancelled by user.")
        return

    # ── 6. Parse dialog results ──────────────────────────────────────────────
    IJ.log("Scalebar length : %d micrometers" % scalebar_length)
    
    for i, (keep, ch_min, ch_max, color) in enumerate(settings):
        IJ.log("  Ch%d %-20s keep=%-5s  min=%-6d  max=%d  color=%s" % (
            i + 1, ch_labels[i], keep, ch_min, ch_max, color))

    kept_indices = [i for i, (keep, _, _, _) in enumerate(settings) if keep]
    if not kept_indices:
        IJ.error("Panel Prep", "No channels were selected to keep!")
        return

    # ── 7. Process every open image ──────────────────────────────────────────
    ImageConverter.setDoScaling(True)   # scale to display range on 8-bit convert

    for imp in images:
        title      = imp.getTitle()
        safe_title = sanitize(title)
        img_dir    = os.path.join(output_dir, safe_title)

        if not os.path.exists(img_dir):
            os.makedirs(img_dir)

        IJ.log("")
        IJ.log("Processing : " + title)
        IJ.log("  -> " + img_dir)

        # Flatten Z (max projection) if needed, duplicate for T safety
        work = flatten_z(imp)

        # Split into per-channel ImagePlus objects
        all_ch = ChannelSplitter.split(work)

        kept_ch_images = []   # ImagePlus objects ready for composite

        for i, ch in enumerate(all_ch):
            keep, ch_min, ch_max, color = settings[i]

            if not keep:
                ch.close()
                continue

            # ── apply B&C ──────────────────────────────────────────────
            ch.setDisplayRange(ch_min, ch_max)
            IJ.run(ch, "Apply LUT", "")

            # Convert to 8-bit: ImageConverter respects display range
            conv = ImageConverter(ch)
            conv.convertToGray8()

            # set calibration from reference for proper µm scaling
            ch.setCalibration(ref.getCalibration())

            # add scalebar directly to channel image
            if scalebar_length > 0:
                add_scalebar_to_image(ch, scalebar_length)

            # ── save grayscale TIFF ────────────────────────────────────
            fname    = "ch%d_%s_%s.tif" % (i + 1, ch_labels[i], safe_title)
            fname    = sanitize(fname)
            out_path = os.path.join(img_dir, fname)
            IJ.saveAsTiff(ch, out_path)
            IJ.log("  Saved grayscale : " + fname)

            kept_ch_images.append((ch, color))

        # ── composite RGB ─────────────────────────────────────────────
        if not kept_ch_images:
            IJ.log("  No channels kept – skipping composite.")
            continue

        # Map color names to slot indices (0-indexed)
        color_to_slot = {
            "Red": 0, "Green": 1, "Blue": 2, "Grey": 3,
            "Cyan": 4, "Magenta": 5, "Yellow": 6
        }

        # Build a 7-element array for RGBStackMerge (positions encode colour)
        ch_array = [None] * 7
        for ch_img, color in kept_ch_images:
            slot = color_to_slot.get(color, 0)  # default to Red if unknown
            if ch_array[slot] is None:  # only assign if slot is free
                ch_array[slot] = ch_img.duplicate()
            else:
                ch_img.close()  # close if slot already taken

        composite = RGBStackMerge.mergeChannels(ch_array, False)

        if composite is not None:
            # Flatten the composite to a single RGB image
            IJ.run(composite, "RGB Color", "")

            # set calibration on composite for proper scaling
            composite.setCalibration(ref.getCalibration())
            
            # Add scalebar if requested
            if scalebar_length > 0:
                try:
                    add_scalebar_to_image(composite, scalebar_length)
                    IJ.log("  Scalebar added (%d µm)" % scalebar_length)
                except Exception as e:
                    IJ.log("  WARNING: Could not add scalebar (%s)" % str(e))
            
            comp_name = "composite_RGB_%s.tif" % safe_title
            comp_path = os.path.join(img_dir, comp_name)
            IJ.saveAsTiff(composite, comp_path)
            IJ.log("  Saved composite  : " + comp_name)
            composite.close()
        else:
            IJ.log("  WARNING: composite creation returned null for " + title)

        # Clean up working images
        for ch, _ in kept_ch_images:
            try:
                ch.close()
            except Exception:
                pass

    # ── 8. Done ───────────────────────────────────────────────────────────────
    IJ.log("")
    IJ.log("=" * 60)
    IJ.log("All done.  Processed %d image(s)." % len(images))
    IJ.log("Output folder : " + output_dir)
    IJ.showMessage("Panel Prep – Done",
                   "Processed %d image(s).\n\nOutput saved to:\n%s"
                   % (len(images), output_dir))


main()
