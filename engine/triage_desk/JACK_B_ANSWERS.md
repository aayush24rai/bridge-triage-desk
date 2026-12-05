# Jack's Section B answers vs engine (data doc re-read 2026-12-05 11:37 ET)
| Item | Jack | Engine |
|---|---|---|
| B1 | blank | P1 (trust newest report, flag differences) still provisional |
| B2 | all Yes | already matched (P12 spot paint = crew now confirmed) |
| B3 | Changes blank | draft rules unchanged |
| B4 | all 4 Correct | already matched |
| B5 | A-13-024 Act now; C-20-004 Act now; N-14-007 Records disagree; B-16-586 No action (provisional) | default follows the written B5: P14 Fair-to-Poor with a newer report is Act now (`FAIR_TO_POOR_WITH_NEWER_REPORT = act_now`); the later relayed "database pending update" sub-label is still one config switch. Also P4 (temp structure: Immediate drives Act now), P13 (report contradicts itself), P5 (Immediate+Minor crew item -> No action) |
| B6 | steel $50/lb yes; rapid hardening concrete yes for deck/spall patches, no for formed substructure; asphalt only on asphalt wearing surface; anchor bolts yes; bearing replacement/scour/joints no match | price_rule() in rules.py rewritten |
| B7 | precedence; Prioritize contractor -> Plan flagged; only deck/super/sub/culvert; closed/temporary labels; storm+scour; posting/re-rating; work in hand; who acts | implemented (see P3, P4, P10, P15-P18) |
| Later | possible-critical flag (never upgrades the code); 12-month interval required only at rating 3 or lower, else recommend for Poor + posted + Severe; posted bridges: 30-day sign check + re-rating flag; later Fair-to-Poor answer (database pending update) kept as a switch | implemented as P19, P20, P21 and the P14 switch (default is the written B5: Act now) |
| B8 | blank | not used |
Full text: doc_snapshots/section_B_1137.txt (outside outputs/).
