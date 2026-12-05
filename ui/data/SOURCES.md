The desk reads `engine/output/bridges.json` when that file is present, otherwise
`ui/sample/bridges.sample.json`. The path currently in use is shown in a small
footer on the map, and the Sources link in that footer opens this page.

Public contact emails collected from each firm's official website are stored in
`ui/data/contractor_profiles.json` with the exact page URL as the source
(re-checked 5 Dec 2026): MIG `estimating@migcorporation.com` from
https://www.migcorporation.com/, S&R `info@sandrcorp.com` from
https://www.sandrcorp.com/contact (the page prints `info@s&rcorp.com`; we
store the address on the firm's website host). Firms with no published
address have no email; the desk never guesses `estimating@` or `info@` plus
the domain. To stays blank until the engineer clicks **Fill from profile**
or types an address. A typed local email (gitignored) still wins.

# Contractor shortlist used by the UI

`contractors.csv` is a copy of the research file `/workspace/contractors/contractors_sample.csv`
(see that folder's `SOURCES.md` for the full source trail). It lists the **8 real bidders** on the
three 2026 MassDOT bridge bid tabs in the event dataset (Revere R-05-015, Bernardston B-10-001,
Deerfield D-06-001):

MIG Corporation; S&R Corporation; P. Gioioso & Sons Inc; Barletta Heavy Division Inc;
J.F. White Contracting Co; New England Infrastructure Inc; E.T. & L. Corp;
Northern Construction Service LLC.

Public company names, cities, and addresses only. MassDOT does not publish a current official
prequalified roster with emails; unofficial lists are name and expiration date only. **This CSV
has no email addresses.** The page must not invent any. The To field stays blank, with the
placeholder "contractor email (from MassDOT prequal list)", until a real address is supplied
from the MassDOT prequal list (prequal.r109@dot.state.ma.us).
