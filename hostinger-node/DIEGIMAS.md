# Investment Challenger diegimas „Hostinger“

Programos ZIP įkeliamas į „Hostinger“ Node.js Web App. Visa 7,2 GB „Orbis“
SQLite duomenų bazė įkeliama per SFTP į atskirą serverio katalogą. Abiejų failų
reikia, kad „View peers“ galėtų parodyti atskirų įmonių duomenis.

1. „hPanel“ pasirink **Websites → Create site → Web App → Upload your files**.
   Įkelk **investment-challenger-hostinger.zip**.
2. Nustatyk **Framework → Express**, **Node.js → 24**, **Package manager → npm**.
   Jei rodomas **Entry file**, įrašyk `server.js`. ZIP šaknyje yra `package.json`.
   Programa neturi atskiro kompiliavimo žingsnio. Jei Express aptikimas nepavyksta,
   pasirink **Other** ir įrašyk `server.js` kaip **Entry file**.
3. Prieš paleisdamas pridėk **Environment Variables**. `u123456789` pakeisk savo
   „Hostinger“ paskyros SSH naudotoju. Slaptažodį sugalvok pats ir naudok HTTPS.

   | Kintamasis | Reikšmė |
   | --- | --- |
   | `IC_ACCESS_PASSWORD` | Programos prisijungimo slaptažodis |
   | `IC_ORBIS_RESEARCH_DB` | `/home/u123456789/ic-data/orbis_financial_research.sqlite3` |
   | `IC_SUBMISSIONS_DB` | `/home/u123456789/ic-data/submissions.sqlite3` |

4. Spausk **Deploy**. Tada „hPanel“ rask **SSH Access**. Per FileZilla prisijunk
   pagal ten pateiktus SFTP serverio, naudotojo ir prievado duomenis. Bendroje
   „Hostinger“ talpykloje naudojamas prievadas `65002`.
5. Paskyros namų kataloge `/home/u123456789` sukurk `ic-data`, už svetainės
   `public_html` ir diegimo katalogų ribų. Įkelk
   `outputs/orbis_database/orbis_financial_research.sqlite3` iš vietinio projekto
   į serverio `ic-data`. Naudok savo paskyros teises failams ir katalogui.
6. Naršyklėje atidaryk `https://TAVO-DOMENAS/api/health`. Prisijungimui tinka
   naudotojo vardas `investor` ir tavo nustatytas slaptažodis. Kai atsakyme
   rodoma `"mode":"full"`, programa perskaitė visą SQLite failą. Jei rodoma
   `unavailable`, patikrink failo kelią, baigtą įkėlimą ir katalogo prieigą.
7. Atidaryk svetainę, įkelk bandomąjį Excel failą, pateik **BEFORE** ir prie
   **Revenue growth** atidaryk **View peers**. Išbandyk ir **AFTER** išsaugojimą.
   Toliau programos ZIP gali atnaujinti atskirai, naudodamas tuos pačius kelius.

Vietinė patikra atlikta su Node.js 22 ir visa SQLite baze. „Hostinger“ aplinkoje
dar reikia patvirtinti, kad procesas turi prieigą prie `ic-data` ir kad planas
turi pakankamai laisvos vietos. Windows ar Mac SQLite failą galima skaityti
Linux serveryje. Ankstesnė „Streamlit“ apklausų duomenų bazė turi kitą struktūrą.

## Palyginimai 4–9

4, 5 ir 6 patikrose pateikiami orientaciniai produktyvumo, materialiojo turto
intensyvumo ir apyvartinio kapitalo rodikliai. Nuo 2019–2024 ir 2020–2025 imčių
paruoštos suvestinės veikia ir iki SQLite failo įkėlimo. Įmonių įrašams per
„View peers“ reikalinga veikianti SQLite bazė. 8 patikroje rodomas panašių
įmonių deklaruotos EBITDA maržos kontekstas. Vienai imčiai reikia bent
30 įmonių. Orientaciniai rodikliai nelemia rizikos įspėjimų.

Prisijungimu apsaugota programa su visa „Orbis“ SQLite baze rodo vardinius
palyginimus pagal numatytuosius nustatymus. Jei anksčiau nustatei
`IC_ORBIS_ALLOW_COMPANY_RECORDS=false`, pakeisk į `true` arba pašalink kintamąjį.
Naudok šią funkciją licencijoje numatytai auditorijai.
