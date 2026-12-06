# Sponsor evidence sources

These records preserve dated evidence for employer matching. Each bulk JSON file
includes a `sources` list identifying its original publications. The project's
MIT license applies to the importer code. Third-party materials retain their
source terms.

| Included data | Publisher and transformations | Reuse information |
| --- | --- | --- |
| `bulk/AU.json` and `bulk/AU-standard.json` | Australian Government Department of Home Affairs. This project extracted employer names from FOI releases and the published labour agreements list, transcribed scanned tables using OCR, and normalized the records for matching. Uncertain standard-sponsor rows are stored separately. | Home Affairs generally provides its own website materials under [CC BY 3.0 Australia](https://creativecommons.org/licenses/by/3.0/au/), subject to exceptions including third-party material and specifically excluded works. Check the individual source notices when reusing extracts. [Publisher's terms](https://www.homeaffairs.gov.au/access-and-accountability/using-our-website/copyright-and-disclaimer) |
| `bulk/DE.json` | Bundesamt für Migration und Flüchtlinge (BAMF). This project extracted recognised research institutions, dates and site restrictions and normalized them for matching. | A dataset-specific redistribution license has yet to be verified for this extract. Confirm permission before public redistribution of the snapshot. [Original register](https://www.bamf.de/SharedDocs/Anlagen/DE/Forschung/ListenAnerkennungsverfahren/001-liste-der-anerkennungen.html) |

The country-level JSON files cite individual employer and government sources.
Consult the linked publication for the scope and date of each claim.

The Windows testing installer omits the German bulk register. It still includes
individually sourced German employer evidence. Existing Git history contains the
bulk file from commit `5fbafab`. Confirm redistribution permission before making
that history public, or prepare a separate source export without the register.
