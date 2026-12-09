# Register public guidance

The source register lists the excerpts eligible for retrieval and their applicable regions and audiences. Files marked `TEMPLATE_` are format examples and are excluded from ingestion. [Source register](sources.yaml)

## Publications to gather

- Download the IMD Agromet district bulletin for the relevant Karnataka or Kerala district. Retain the issue date and the dates covered by any bulletin. [IMD district bulletin archive](https://mausam.imd.gov.in/responsive/agromet_adv_ser_district_past_en.php)
- Use the University of Agricultural Sciences, Bangalore package of practices or official extension publication for ragi, maize and paddy in Karnataka. Choose the recommendation for the local agroclimatic zone. [UAS Bangalore Farm Information Unit](https://www.uasbangalore.edu.in/en/farm-information-unit/) and [UAS agroclimatic zones](https://www.uasbangalore.edu.in/en/agroclimatic-zones-uas-bangalore/)
- Consult Kerala Agricultural University's *Package of Practices (Crops)* for rice, coconut and pepper. Use Coffee Board publications for coffee and Rubber Board grower guidance for rubber. [Kerala Agricultural University](https://kau.in/document-subject/package-practices) · [Coffee Board publications](https://coffeeboard.gov.in/books-bulletins.html) · [Rubber Board Grower's Corner](https://rubberboard.gov.in/rbfilereader?fileid=935)
- Register an applicable district or state flood response section. Download Kerala's current Orange Book, check Karnataka's state plan for the relevant roles, and use NDMA's public material for general flood preparedness. [Kerala State Disaster Management Authority guidelines](https://sdma.kerala.gov.in/guidelines/) · [Karnataka State Disaster Management Plan](https://revenue.karnataka.gov.in/uploads/media_to_upload1712739726.pdf) · [NDMA SACHET guidance](https://sachet.ndma.gov.in/DosDont)
- Register public reservoir background material relevant to the request. Use the authority's published material for the relevant dam when available. Preserve conditions and scope for any operational text. [CWC manual guidance](https://damsafety.cwc.gov.in/ecm-includes/PDFs/Guidelines_for_Preparing_O%26M_Manuals_for_Dams.pdf) · [Kerala dam management](https://sdma.kerala.gov.in/dam-management/)

## Add a document

1. Check the publisher's terms and record the licence or permitted use. Convert the relevant text to a local UTF-8 Markdown or text excerpt in `documents/`. Keep conditions, crops, locations, and dates with each passage.
2. Register its stable `doc_id`, `title`, `publisher`, official `url`, actual `accessed_on` date, `licence_note`, and local `file` in `sources.yaml`. Add the applicable `personas`, canonical `regions`, and search `topics`. Use `india` only for nationally applicable material, a state slug for statewide material, or a canonical ID such as `kerala/wayanad`.
3. Mark it `status: verified` after checking the source and retained text. List the individually reviewed headings in `guidance_sections`. Headings can be leaf names or full paths such as `Flood preparedness > Road access`. Use an optional `<!-- page: 4 -->` line to preserve printed page references. Long paragraphs can be retrieved as context. Keep a recommendation as an intact paragraph within the configured chunk size.
4. Run `python -m monsoon kb download-model` once to cache the pinned model, then `python -m monsoon kb build` whenever documents or registrations change. Both commands run in the project environment. Retrieval uses the cached model and does not fetch source documents.

A registered source remains local. Review and refresh dated bulletins before using them for a new season. Keep extracts out of Git if the terms restrict redistribution.
