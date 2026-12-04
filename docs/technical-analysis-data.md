# Daglige Nasdaq-kurser til særskilt teknisk analyse

Den ordinære indlæsningskommando er uændret: `python -m src.import_nasdaq`.
Dens databaseskema får tre nullable kolonner i `daily_market`:
`open` (åbning), `high` (højeste) og `low` (laveste). `close` og `volume`
findes allerede. Der er stadig én række pr. dato og ticker. Forecast,
free float, Top 35 og det aktive workflow er ikke ændret af branchens kode.

Migreringen er additiv og kan køres igen. En historisk række uden de nye
felter får NULL, ikke nul eller lukkekursen som erstatning. Nye numeriske,
positive og endelige priser importeres fra Nasdaq. En manglende pris ved
genimport erstatter ikke en tidligere kendt pris. Ændringer af øvrige felter
og filteret for handelsværdi følger den eksisterende import.
Hvis enkeltfelter er rettet hver for sig, skal forbrugere kontrollere, at
højeste/laveste stadig omslutter både åbning og lukning.

Analyseprojektet kan læse en **lokal kopi** med en read-only forbindelse.
Valuta er ikke registreret pr. række, og split-/udbyttejusteringer er ikke
verificeret. Manglende handler syntetiseres ikke. Behold kildefilens navn
som hidtil; de rå daglige filer bliver ikke arkiveret i GitHub.

Når ændringen er godkendt og lagt i drift, kan normal syv-dages overlap
fylde de seneste genhentede datoer. For en længere historik kræves en
særskilt, afgrænset genhentning fra Nasdaq og en dækningskontrol. Test det
på en kopi først; undgå at erstatte historiske beregningsinput alene for at
fylde de tre nye felter.
