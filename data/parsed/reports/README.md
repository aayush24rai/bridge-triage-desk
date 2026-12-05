# Simulated inspection report PDFs

Current-cycle simulated inspection reports from the hackathon event dataset
(`docs/SIMULATED_inspection_reports/`). Every page is watermarked
"SYNTHETIC - NOT A REAL INSPECTION".

These files are bundled so the triage desk can serve evidence citations from
`/files/source/<filename>` when `data/raw/` is not present (the laptop demo
tarball excludes raw event data).

Real 2025 Ashfield town reports are not bundled here (they are large public
PDFs). The server serves a parsed extract for those filenames, and links the
one public URL recorded in the event `SOURCES.csv` (Burton Hill Road / A-13-025).
