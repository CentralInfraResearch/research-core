# CIR-LICENSING-001 – előzetes licencaudit

Állapot: **előzetes licencaudit lezárva a dokumentált hatókörben; licencnyilatkozati draft PR előkészítés alatt**
Ellenőrzési idő: 2026-12-15 21:13 UTC
Hatókör: CentralInfraResearch hét repositoryja; a CentralInfraCore repositoryk csak eredet- és licencforrásként szerepelnek.

Ez a dokumentum nem jogi szakvélemény és nem állítja, hogy minden történeti jogtulajdonosi kérdés megoldódott. Ahol az eredeti jogosultság vagy licenc nem igazolható, az állapot `LICENSE-REVIEW-REQUIRED`; az ilyen tartalomra nem kerül új licenc. A kapcsolódó licencnyilatkozatok csak a dokumentált fájlscope-ra vonatkoznak.

## 1. Repositoryk és ellenőrzött main-revíziók

| Repository | Main revízió |
|---|---|
| `research-core` | `fe0ea0da9e5f08832562e310279b471891702ece` |
| `merkle-ci` | `c19bf571153889ea28e8836faaaa18e11daa3c7c` |
| `semantic-primitives` | `142fbc3117abe37c87aaafcefa2c5cacb5338c46` |
| `semantic-state` | `ee9eecab6ef32bf8a62df7db77011efe680bab91` |
| `verifiable-state-transitions` | `6f3f3abc9c3cffb2745056ecbb33bfd3758e4536` |
| `agentic-engineering` | `2aff51bd5fdbc3af3e849263a772074d54bd5f3c` |
| `.github` | `c941c3ffa4ea2c40837f724617d036b21eb4f2d1` |

Mind a hét repository jelenlegi fő ágában nincs `LICENSE`, `LICENSE.md`, `COPYING` vagy szabványos licencmetaadat. A GitHub repo licencmezője mindegyiknél üres/`NOASSERTION`. A topic repók `CITATION.cff` fájljai nem deklarálnak `license` mezőt. Az alapító policy-k kifejezetten rögzítik, hogy a bootstrap önmagában nem választott licencet.

## 2. Research Core #14 és továbbterjedése

Ellenőrzött hozzájárulás: `CentralInfraResearch/research-core` commit `8c3c039aa59d3af250f8004325e7ce10c7318fb0`, szerző/committer `Anonymoos-Rommel`; PR #14 a `5ecdc32b0787824b72ef8c7e8f0fc451678a5efd` merge-commitban került be.

Érintett teljes fájlok:

- `tools/research_ci.py`
- `tests/test_research_ci.py`
- `RESEARCH_CI_P1.md`

A PR diffje forrásfájlban 109, tesztben 49 és dokumentumban 2 hozzáadott sort, valamint a forrásban 22 törlést tartalmaz. A PR-leírás „prepared and signed off by Aion” közlése nem ad kifejezett újralicencelési engedélyt; a `Signed-off-by` sem ilyen engedély. A #14 három teljes fájlja ezért `LICENSE-REVIEW-REQUIRED`, és egyik új licenc hatóköre sem fogja őket automatikusan lefedni.

A #14 új kódjának jellegzetes szimbólumaira és hibaszövegeire (`committed_blobs`, `record_inventory`, `bytes differ from source commit`, `index omits committed records`) végzett exact-string keresés nem talált másolatot az öt topic repositoryban. A topicok a Core-revízióra mutató pinre hivatkoznak; ez önmagában nem kódmásolat. Ezt a megállapítást nem terjesztem ki hasonlósági vagy jogi derivációs elemzésre.

## 3. Történeti szerzői attribúció

Mind a hét teljes Git-történetében előfordul `Your Name` szerzőnévvel készült commit; több topicban ilyen az inicializáló commit is. A Research Core-ban hat ilyen commit van, köztük a readback-implementáció. A `.github` repóban három. Az `OpenAI Codex <codex@localhost>` identitású commitok is előfordulnak. Ezek a Git-azonosítók önmagukban nem igazolják vagy cáfolják a tulajdonjogot.

Egyéb, emberi külső szerzőként azonosított commit a vizsgált teljes repótörténetben a Research Core #14 Rommel-commitja. A `Your Name` placeholder eredetének emberi megerősítése hiányzik; a licencnyilatkozatok a #14 fájlkizárásán kívül csak a projektgazda által jogosan licencelhető eredeti művekre alkalmazhatók. A placeholderrel jelölt történeti commitokat nem írom át.

## 3a. Git-azonosítók teljes történeti számlálása

A teljes `git log` szerzőazonosító szerinti számlálása az auditált main revíziókon:

| Repository | Gábor Zoltán Sinkó | OpenAI Codex | `Your Name <you@example.com>` | Anonymoos-Rommel |
|---|---:|---:|---:|---:|
| research-core | 45 | 1 | 6 | 1 |
| merkle-ci | 130 | 2 | 4 | 0 |
| semantic-primitives | 76 | 2 | 2 | 0 |
| semantic-state | 69 | 2 | 3 | 0 |
| verifiable-state-transitions | 84 | 2 | 1 | 0 |
| agentic-engineering | 93 | 4 | 3 | 0 |
| .github | 2 | 2 | 3 | 0 |

A történeti placeholder által még soronként érintett fájlokat a repositorynkénti `LICENSING.md` pontosan felsorolja; ezek licencstátusza `LICENSE-REVIEW-REQUIRED`. A fájlok csak akkor kerülhetnek a CC BY vagy Apache hatókörébe, ha az azonosító jogosult személyhez kötése dokumentált. Az új változtatások Gábor Zoltán Sinkó helyi git-identitásával készülnek, nem a placeholderrel.

## 4. Eredeti CIC-források – verzióhoz kötött licencállapot

| Forrás és revízió | A pontos revízióban talált állapot | Kutatási felhasználás kezelése |
|---|---|---|
| `cic-primitive-forms@5531111278ec6cf78a2c5446a46b1f9c1d210524` | `LICENSE`: Apache-2.0 | CIR-01 történeti fájlok csak Apache-2.0 alatt, teljes notice megőrzésével; nem CC BY alá sorolva. |
| `cic-primitive-forms@3656153ca44cfeb902a5b3b73a6104e7ba325efe` | `LICENSE`: Apache-2.0 | CIR-03 Forms forrásreferencia; nyers anyag terjesztése csak eredeti licenc és notice szerint. |
| `cic-schema-registry@bc8759637ca89f15dd69f60ce1a236ea6ea9bfe2` | `LICENSE.md`: CC BY-NC-SA 4.0; `LICENSE.yaml`/`.meta.yaml` is jelen van | A nyers finding/adatbázis tartalma nem licencelhető át CC BY 4.0 alá. Csak hivatkozás és saját, körülhatárolt elemzés szerepelhet; jogi határra érzékeny származék `LICENSE-REVIEW-REQUIRED`. |
| `cic-primitives@411ce8070445b8ed16c7e62dfd216d5e2ebf13ad` | `LICENSE.md`: CC BY-NC-SA 4.0 | Ugyanaz: eredeti feltétel megőrzése; nincs CC BY-alá sorolás. |
| `CIC_Relay@c823610fde198107c350ee094e94859bb29671c7` | `LICENSE.md`: CC BY-NC-SA 4.0; gépi `LICENSE.yaml` | A WP4 nyers ZIP nem kerül át a kutatási repo-ba; a referencia és a digest marad. A kézirat táblázatainak/adatkinyerésének licencstátusza külön review-t igényel. |
| `cic-primitive-engine@109d3e2b57b7b21bef3c5e29e2f2335e422b9860` | Exact tree-ben nem található LICENSE/COPYING/NOTICE fájl; jelenlegi repo metadata Apache-2.0, de ez nem bizonyítja a korábbi revízió licencét | A történeti CI ZIP-eket nem másolom nyilvános PR-ba; forrás és artifact terjesztési státusza `LICENSE-REVIEW-REQUIRED`. |
| `cic-factory@4c0f4763c92ec74353e8eaa75cf6883f7b2b6946` | `LICENSE`: AGPL-3.0 | A teljes Factory task index és metadatapopuláció nem kerül új licenc alá. A kutatási PR csak pontos hivatkozást/digestet tartalmazhat; nyers index másolása külön jogtisztázás nélkül nem történik. |
| `cic-module-oracle-cloud@a59e0fc473dbc8073dba64c5ba7caf9bf48d69c3` | `LICENSE.md`: CC BY-NC-SA 4.0; gépi licencmetaadat | A WP4 csomagból származó tartalom nem terjeszthető automatikusan CC BY alatt. |

A pontos revíziók tartalmát a GitHub commit/tree/contents API-n ellenőriztem. A repository aktuális GitHub licenc-besorolása nem lett visszavetítve olyan korábbi commitra, amelyben a licencfájl hiányzik.

## 5. Javasolt fájlszintű licencstruktúra

Javasolt PR-szabály minden repo számára:

- `CC-BY-4.0`: a projektgazda által jogosan licencelhető saját kéziratszöveg, saját dokumentáció, protokoll, saját kutatási eredmény és ábra. A külső források idézetei, adaptációi, adatbázis-tartalmai és harmadik fél tartalma külön jelölendő; nem kapnak automatikusan CC BY-t.
- `Apache-2.0`: a projektgazda által jogosan licencelhető saját, önálló kód, teszt és Research Core/MCP implementáció. Topicban vendorizált közös validátor is csak a Core saját kódjából vett részekre; a #14 által érintett Core fájlokra nem terjed ki.
- Vegyes licenc: a `LICENSE.md` nem állítja, hogy a teljes repository egy licenc alatt van. `LICENSING.md` adja meg a pontos fájlhatárokat, a `THIRD_PARTY_NOTICES.md` az eredeti licenceket és kizárásokat.
- `CITATION.cff` öt topicban `CC-BY-4.0` értéket kaphat kizárólag a hivatkozott kéziratra vonatkozó, kifejezett leírással; a repo vegyes licencére nem állíthat általános licencet.
- Research Core-ban a `tools/research_ci.py`, `tests/test_research_ci.py` és `RESEARCH_CI_P1.md` nem kerül új licenc alá, amíg a #14 szerzőjének kifejezett engedélye vagy más dokumentált jogalap nem áll rendelkezésre.
- A nyers, `CC BY-NC-SA 4.0`, `AGPL-3.0` vagy licenc nélküli/NOASSERTION státuszú forrásból származó artifactok nem lesznek a licencelt fájlhalmazba másolva. A gépi evidenciapointerek a forrás URL-jét, revízióját, mérési egységét, SHA-256-át és forráslicencét rögzíthetik.

Ez a hatókör lehetővé teszi, hogy biztonságos saját anyagok licence elkészüljön, miközben az explicit kizárások `LICENSE-REVIEW-REQUIRED` állapotban maradnak. A végleges licenc-PR-ek előtt fájllistás scope-manifest készül.

## 6. Claims-regisztrációval való koordináció

A tíz javasolt részállítás csak a kutató által készített claim-szöveget és pointer/metadata rekordot fogja beemelni. Elsődleges nyers CIC-fájl, Actions ZIP vagy Factory index nem kerül be másolatként a topic PR-ba. Az evidence pointer tartalmazza a forrás-revíziót, repo/path/run/artifact ID-t, az elérhető nyers SHA-256-ot és a licencstátuszt; ha ezek közül valamelyik nem áll rendelkezésre, az érték `UNKNOWN` vagy `LICENSE-REVIEW-REQUIRED` lesz.

A claims sémája csak az ID-t, állítást, státuszt, evidence/review hivatkozásokat és cáfolati kritériumot engedi. A vizsgálati egység, populáció, módszer, érvényességi tartomány, ellenbizonyíték és reprodukálhatósági állapot külön, tételes humán review-mátrixban szerepel, a claim sémájának módosítása nélkül.

## 7. Előzetes döntés

**Még nem REVIEW-READY a teljes, hét repóra kiterjedő licencimplementáció.** A jogilag biztonságos részlicencek előkészíthetők, de:

1. Research Core #14 három fájlja kifejezett engedély hiányában kizárt.
2. A `Your Name` történeti szerzőazonosító tulajdonosi attribúciója nincs megerősítve.
3. Több történeti CIC-forrás kifejezetten CC BY-NC-SA 4.0 vagy AGPL-3.0 alatt van; ezek adatait nem lehet egyszerűen átnevezni CC BY 4.0-ra.
4. A CIR-04 WP4 tartalom és CIR-05 index publikációban szereplő átvételeinek pontos licencjogi határa szakértői review-t igényelhet.

Ezek a korlátok nem állítják le a saját, tisztán elválasztható kéziratszövegek és kód licencezését; a nyers upstream anyagok terjesztését viszont addig blokkolják.
