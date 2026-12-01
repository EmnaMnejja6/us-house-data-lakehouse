# US House Elections Lakehouse (2018–2024)

A Data Lakehouse project (I3 Data Engineering) that analyses US House of Representatives elections and campaign finance for the four federal cycles **2018, 2020, 2022 and 2024**.

**Problem statement:** How can an election analyst compare party performance, district competitiveness and campaign spending across election cycles, in a reliable, historised and auditable way?

## Business questions

| # | Question |
|---|---|
| Q1 | How do Democratic, Republican and other-party vote shares and vote totals differ between presidential years (2020, 2024) and midterm years (2018, 2022), by state? |
| Q2 | Which congressional districts changed their winning party between consecutive cycles, and how often? |
| Q3 | Which districts had the closest races in each cycle (winner–runner-up margin as a % of valid votes)? |
| Q4 | How did party vote shares vary across counties and precincts from 2018 to 2024? |
| Q5 | How are campaign receipts and disbursements associated with vote share and outcome, and does it differ for incumbents and challengers? |

## Data sources

| Source | Files | Content | Used for |
|---|---|---|---|
| MIT Election Data + Science Lab (MEDSL), district returns | `1976-2024-house.tab` (filtered to 2018–2024) | House results per candidate and district | Q1, Q2, Q3, Q5 |
| MEDSL, precinct returns | `HOUSE_precinct_general_2018/2020/2022/2024.csv` | House results per candidate and precinct, by voting mode | Q4 |
| Federal Election Commission (FEC), candidate summary files | `webl18.txt`, `webl20.txt`, `webl22.txt`, `webl24.txt` | Receipts, disbursements, cash, loans, debts per candidate and cycle | Q5 |
| US Census Bureau, reference files | `national_state2020.txt`, `national_county2020.txt` | State and county codes and names | Reference dimensions |

Each year is one **batch** (`_batch_id`). Raw volumes are about 5,500 district rows, 3.6 million precinct rows and about 10,500 FEC rows over the four years.

## Architecture

Local, open-source lakehouse: **SeaweedFS** (S3-compatible object storage) → **Delta Lake** tables (`deltalake`) in a **bronze → silver → gold** medallion → queried in SQL with **DuckDB**. Orchestrated in Python.


## Data model

### Entity-relationship diagram (sources and join keys)

![ER diagram](docs/images/E_R_diagram.drawio.png)

### Gold fact constellation

![Fact constellation](docs/images/constellation.drawio.png)



### Gold fact constellation simplified

![Fact constellation](docs/images/constellation_simplified.drawio.png)


Three fact tables share conformed dimensions:

| Fact | Grain |
|---|---|
| `Fact_District_Election_Results` | candidate × party line × district × election |
| `Fact_Precinct_Election_Results` | candidate × precinct × election × voting mode |
| `Fact_Campaign_Finance` | candidate × cycle |

Shared dimensions: Election, Candidate, Party, State / District / County / Precinct (geography), Voting Mode, Date.


![Fact constellation](docs/images/bus_matrix.drawio.png)

## Important data notes

- **No shared candidate ID** between MEDSL and FEC. Candidates are matched on year + state + district + normalised name, through a bridge table with a match method and confidence.
- **Codes need cleaning**: state FIPS (`1` vs `01`), county FIPS (4 or 5 characters, some empty), district (`0`, `00`, `001`, `STATEWIDE`).
- **Precinct files mix `TOTAL` rows and detailed voting modes**: never sum both.
- **Write-in, over-vote and under-vote rows** are not real candidates and are flagged.
- **Redistricting in 2022**: district comparisons across 2020 → 2022 are flagged.

## Repository structure

```
.
├── data/landing/        raw source files (not committed)
├── src/                 ingestion, silver and gold scripts
├── sql/                 analysis queries (Q1–Q5)
├── docs/images/         ER diagram and constellation schema
├── .env.example
└── README.md
```

## Team

> Emna Mnejja
> Ons Mhiri
