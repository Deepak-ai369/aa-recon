# fi

Flatten account-aggregator bank data and prove the balances add up.

An AA fetch gives you statements per account: opening balance, a list of transactions, closing balance. Before any of it is worth analysing, three things have to be true per account, and all three are cheap to check:

- `opening + credits - debits == closing` - the statement reconciles
- every transaction sits inside the statement period
- no transaction id appears twice, because two fetches overlap

This reads a fetch in the ReBIT-ish shape (`accounts` -> `transactions`), prints a per-account reconciliation, and writes a flat ledger CSV that analysis can actually use.

```
python3 fi.py fetch.json --ledger ledger.csv
python3 fi.py --selftest
```

Standard library only. Money is integer paise throughout.

## On a real-shaped fetch

```
$ python3 fi.py fetch.json --ledger ledger.csv
XXXX1234   opening   10000.00  credits    5000.00  debits    2499.50  closing   12500.50  reconciles
           duplicate ids: t2
XXXX9999   opening       0.00  credits     500.00  debits     400.00  closing     100.00  OFF BY 150.00
           outside the period: u2

wrote ledger.csv (4 rows)
```

The first account reconciles once the duplicate `t2` is counted once rather than twice - which is the difference between a customer's balance looking right and looking short by Rs 2,499.50. The second is off by Rs 150 and has a January transaction inside a December statement, so it is reported rather than silently averaged in.

## What the self-test checks

```
all checks passed
```

- a duplicated transaction id is counted once and reported
- the ledger has one row per unique transaction, sorted by account and date
- an account that does not reconcile is flagged, with the difference in rupees
- a transaction outside the statement period is listed
- `5,000.00`, `2499.5` and `"5000.00"` all parse to the same paise value

## What it is not

- It is not an AA client. It does not fetch, decrypt or decode; it takes a fetch you already have as JSON.
- The shape is the one the docs describe at a high level (`accounts`, `transactions`, `opening_balance`, `closing_balance`, `period`). A real FIP payload nests differently per FI type, and the mapping is a small adapter, not a rewrite.
- Rejecting an account is the point; it does not attempt to repair a broken statement.
