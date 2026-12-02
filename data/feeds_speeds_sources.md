# Feeds & speeds / router research (sources)

Collected 2026-12-01 for FreeShapeoko. Nothing here is invented: every number is
either quoted from a Carbide 3D page / Carbide 3D staff post, or is explicitly marked
**derived** with the rule below. All values are starting points; always test on scrap.

## 1. Routers and spindles (Carbide 3D product pages)

| id | Name | RPM | Dial -> RPM | Power | Source |
|----|------|-----|-------------|-------|--------|
| carbide_compact_router | Carbide Compact Router (and the identical ER-11 model) | spec 12,000-30,000; dial table 11,000-31,000 | 1=11,000 2=13,500 3=18,250 4=24,500 5=29,250 6=31,000 | not stated | https://shop.carbide3d.com/products/carbide-compact-router , https://shop.carbide3d.com/products/er11-compact-router |
| vfd_65mm | 65mm VFD Spindle Kit (ER-16, 110V) | 8,000-24,000 +/-5%, **set by G-code** | none | 1200 W | https://shop.carbide3d.com/products/vfd-spindle-kit , https://carbide3d.com/hub/docs/65mm-vfd-spindle/ |
| vfd_80mm | 80mm VFD Spindle (ER-20, 220V, Shapeoko 5 Pro / 5.1 Pro) | 8,000-24,000, **set by G-code** | none | 2200 W | https://shop.carbide3d.com/products/vfd-spindle-80mm |
| dewalt_dwp611 | DeWalt DWP611 (no longer sold by Carbide 3D, common on older machines) | 16,000-27,000 | 1=16,500 2=18,000 3=19,800 4=21,500 5=24,200 6=27,000 | not stated | "Shapeoko Feeds And Speeds Chart" sheet (Dewalt 611 block), https://docs.google.com/spreadsheets/d/1W9qJwvAab4wG3X_33UDxojnT4U-X_ajUnJlPFmh2LtM . An older revised chart lists 16.0/18.2/20.4/22.6/24.8/27.0k (https://community.carbide3d.com/uploads/default/original/2X/c/c1500448f19d00075d75779c447d0ff160b58b4c.pdf); we use the S3 sheet. |
| makita_rt0701 | Makita RT0701C (no longer sold by Carbide 3D) | 10,000-30,000 | 1=10,000 2=12,000 3=17,000 4=22,000 5=27,000 6=30,000 | not stated | https://community.carbide3d.com/t/add-speeds-for-makita-0701-to-speed-chart/8148 (community table; Carbide staff agreed with the chart) |

Notes
* An older Carbide staff post (same forum thread 8148) gives a different Compact Router
  table (1=10k, 2=14k, 3=18k, 4=23k, 5=27k, 6=32k, with half steps). We use the current
  product-page table above, as requested.
* Compact-router speed is a manual dial; G-code `S` words do nothing. FreeShapeoko shows the
  nearest dial, and the post-processor emits `(Set router dial to N ~ RPM)` after each tool change.
* Dial choice = nearest dial to the recommended RPM (documented "nearest dial"; not a Carbide rule).
  If the dial RPM differs from the recommended RPM by more than 5 %, feed and plunge are scaled by
  dial_rpm / recommended_rpm to keep chipload constant (our rule, **derived**).

## 2. Feeds and speeds sources

Primary: Carbide Create default tool library presets ("the curated feeds and speeds in current
Carbide Create are intended to be conservative and reliable", Carbide 3D's William Adams):
* #201 1/4" 3-flute, softwood: 75 IPM, 0.060" DOC, 18,000 RPM (Carbide Create default, forum thread
  https://community.carbide3d.com/t/1-4-upcut-feeds-speeds/80157 )
* #201 hardwood: feed 60 IPM, plunge 12 IPM, 18,000 RPM, DOC 0.040" (Carbide Create default, thread
  https://community.carbide3d.com/t/feeds-speeds-carbide-create-vs-materialmondays-vs-wiki/30858 )
* #102 1/8" 2-flute, softwood: feed 60 IPM, plunge 18 IPM, 18,000 RPM, DOC 0.020"
  (thread https://community.carbide3d.com/t/speeds-feeds-plunge-rates/32060 )
* MDF: "The Softwood setting works well for MDF" (William Adams,
  https://community.carbide3d.com/t/question-about-3-4-mdf-speeds-and-feeds-for-thru-cut/48321 )

Secondary: Carbide 3D "Shapeoko 3 Feeds & Speeds chart" (S3_feeds_250.pdf, now removed from
carbide3d.com and "superseded" by Carbide Create). Exact transcription (inch + metric):
https://docs.google.com/spreadsheets/d/1W9qJwvAab4wG3X_33UDxojnT4U-X_ajUnJlPFmh2LtM/export?format=csv
(from https://community.carbide3d.com/t/shapeoko-nomad-feeds-speeds-charts/2402 ). Tested with the
#201/#202 1/4" 3-flute, 100 % engagement. Rows used (feed/plunge IPM, DeWalt dial, "True RPM"):

| Material | DOC in | True RPM | Feed IPM (mm/min) | Plunge IPM (mm/min) | Note |
|----------|--------|----------|-------------------|---------------------|------|
| Acrylic | 0.06 | 18,900 | 65 (1651) | 25 (635) |  |
| HDPE | 0.125 | 21,600 | 80 (2032) | 40 (1016) |  |
| 6061 AL | 0.03 | 17,400 | 30 (762) | 10 (254) |  |
| 360 Brass | 0.02 | 18,000 | 25 (635) | 11 (279.4) |  |
| Renshape | 0.18 | 18,900 | 75 (1905) | 35 (889) |  |
| Foamcore | 0.10 | 16,500 | 65 (1651) | 35 (889) |  |
| (Pine) | 0.40 | 20,700 | 75 (1905) | 40 (1016) | not used: Carbide Create softwood is used instead |
| (Plywood) | 0.25 | 19,800 | 100 (2540) | 50 (1270) | not used: more aggressive than Carbide Create |
| (MDF) | 0.30 | 16,500 | 80 (2032) | 30 (762) | not used: Carbide Create softwood is used instead |

Other context (not used for numbers): Carbide 3D chipload discussion
https://community.carbide3d.com/t/origin-consistency-of-chipload-recommendations/14152 and
https://community.carbide3d.com/t/1-4-upcut-feeds-speeds/80157 (0.001-0.0013" chipload is the
"safe" start for the #201).

Carbide Create's own library (`ccpro.db` inside Carbide Create.app) is encrypted; we could not
read it directly, so only the values quoted publicly above are treated as "Carbide Create".

## 3. Derivation rules (everything not quoted above is **derived**)

All unit conversions are exact: IPM x 25.4 = mm/min, inches x 25.4 = mm.

1. **softwood** #201 plunge was not quoted -> plunge = 0.2 x feed (the ratio of the quoted hardwood
   #201 preset, 12/60).
2. **plywood** = softwood values (conservative; the S3 chart's 100 IPM plywood number is not used).
   **mdf** = softwood values (quoted by Carbide staff).
3. **hardwood #102**: feed and plunge = 0.8 x the softwood #102 values (0.8 = quoted hardwood #201 /
   softwood #201 = 60/75); DOC = 0.020".
4. **S3-chart materials** (acrylic, hdpe, aluminum, brass, renshape, foamcore) use the chart's
   #201 values. Depth per pass is capped at 25 % of the bit diameter (1.5875 mm for 1/4"), the same
   idea as Carbide Create's 0.06" #201 softwood default. The chart's raw DOC is kept in
   `chart_depth_mm`.
5. **#102 for S3-chart materials**: feed and plunge = 0.8 x the material's #201 value (0.8 = Carbide
   Create softwood #102 / #201 = 60/75), DOC = min(0.020", #201 DOC).
6. **Any other bit** (V-bits, ball, engraving, 1/16", 3/16", compression, ...): pick the nearest
   reference bit (#102 if diameter <= 3.5 mm, else #201), compute its chipload
   (feed / (RPM x flutes)), scale chipload linearly with bit diameter, multiply by the new bit's
   RPM and flute count; plunge keeps the reference plunge:feed ratio; depth per pass scales with
   diameter (max 25 % of diameter); RPM and stepover are the reference's. The rationale for
   linear chipload scaling is in the chipload thread above.
7. **Stepover**: not published by Carbide for these entries; 40 % of diameter for wood, sheet goods,
   plastics, foam; 25 % for aluminum and brass (conventional, **derived**, not a Carbide figure).
8. A trailing letter on a part number (#201Z, #102E) uses the base part's numbers.

## 4. Carbide catalog corrections made to the bundled tool library (shop.carbide3d.com/products.json)

* #301 is the **90 deg** V-bit, #302 the **60 deg** V-bit (library had them swapped).
* #501 is a 30 deg taper / 60 deg included engraver, #502 a 20 deg taper / 40 deg included (library
  had them swapped).
* #201 has 3 flutes (library said 2); #202 treated the same (Carbide's own chart says #201 and #202
  are 3-flute).
* #122 is a .0312" (1/32") flat cutter (library said 3/16"). #112 (.0625" flat, 2 flutes) added.
