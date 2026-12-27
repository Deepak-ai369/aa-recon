#!/usr/bin/env python3
"""fi - flatten account-aggregator bank data and prove the balances add up.

An AA data fetch gives you statements per account: opening balance, a list of
transactions, closing balance. Before any of it is worth analysing, three things
have to be true per account, and they are cheap to check:

    opening + credits - debits == closing        (the statement reconciles)
    every transaction is inside the statement period
    no transaction id appears twice               (dedupe across fetches)

This reads a fetch in the ReBIT-ish shape (accounts -> transactions), writes a
flat ledger CSV and a per-account reconciliation report, and fails loudly on the
accounts that do not add up.

    python3 fi.py fetch.json --ledger ledger.csv
    python3 fi.py --selftest

Standard library only. Money is integer paise.
"""

import argparse
import csv
import json
import sys
from datetime import date

PAISE = 100


def paise(value):
    """'12,345.67' or 12345.67 or '12345.67' -> 1234567."""
    if isinstance(value, (int, float)):
        return round(value * PAISE)
    return round(float(str(value).replace(",", "")) * PAISE)


def transactions(account):
    for txn in account.get("transactions", []):
        kind = txn.get("type", "").upper()
        amount = paise(txn.get("amount", 0))
        yield {
            "id": txn.get("txn_id") or txn.get("reference") or "",
            "date": txn.get("value_date") or txn.get("date"),
            "kind": kind,
            "amount": amount,
            "narration": (txn.get("narration") or "").strip(),
            "signed": amount if kind in ("CREDIT", "CR") else -amount,
        }


def check_account(account):
    """Reconcile one account and report what is wrong with it."""
    opening = paise(account.get("opening_balance", 0))
    closing = paise(account.get("closing_balance", 0))
    period_start = date.fromisoformat(account["period"]["from"])
    period_end = date.fromisoformat(account["period"]["to"])

    txns = list(transactions(account))

    # The same transaction can arrive in two fetches. Count it once, and say so.
    seen = set()
    unique = []
    duplicates = []
    for txn in txns:
        if txn["id"]:
            if txn["id"] in seen:
                duplicates.append(txn["id"])
                continue
            seen.add(txn["id"])
        unique.append(txn)

    credits = sum(t["signed"] for t in unique if t["signed"] > 0)
    debits = -sum(t["signed"] for t in unique if t["signed"] < 0)
    computed = opening + credits - debits

    outside = []
    for txn in unique:
        when = date.fromisoformat(txn["date"])
        if when < period_start or when > period_end:
            outside.append(txn["id"] or txn["date"])

    return {
        "account": account.get("masked_account") or account.get("account_id", "?"),
        "opening": opening, "credits": credits, "debits": debits,
        "closing_stated": closing, "closing_computed": computed,
        "difference": closing - computed,
        "reconciles": closing == computed,
        "transactions": len(unique),
        "duplicates": duplicates,
        "outside_period": outside,
    }


def run(fetch):
    reports = [check_account(account) for account in fetch.get("accounts", [])]
    ledger = []
    for account in fetch.get("accounts", []):
        seen = set()
        for txn in transactions(account):
            if txn["id"] and txn["id"] in seen:
                continue
            seen.add(txn["id"])
            ledger.append({
                "account": account.get("masked_account") or account.get("account_id", "?"),
                "date": txn["date"], "txn_id": txn["id"], "type": txn["kind"],
                "amount": "%.2f" % (txn["amount"] / PAISE), "narration": txn["narration"],
            })
    ledger.sort(key=lambda row: (row["account"], row["date"], row["txn_id"]))
    return reports, ledger


def rupees(value):
    return "%.2f" % (value / PAISE)


def selftest():
    failures = 0

    def check(name, got, want):
        nonlocal failures
        if got != want:
            failures += 1
            print("FAIL %s: got %r want %r" % (name, got, want))

    fetch = {
        "accounts": [
            {"masked_account": "XXXX1234", "opening_balance": "10000.00",
             "closing_balance": "12500.50", "period": {"from": "2026-12-01", "to": "2026-12-31"},
             "transactions": [
                 {"txn_id": "t1", "date": "2026-12-02", "type": "CREDIT", "amount": "5,000.00", "narration": "salary"},
                 {"txn_id": "t2", "date": "2026-12-05", "type": "DEBIT", "amount": "2,499.50", "narration": "rent"},
                 {"txn_id": "t2", "date": "2026-12-05", "type": "DEBIT", "amount": "2,499.50", "narration": "rent"},
             ]},
            {"masked_account": "XXXX9999", "opening_balance": "0.00",
             "closing_balance": "250.00", "period": {"from": "2026-12-01", "to": "2026-12-31"},
             "transactions": [
                 {"txn_id": "u1", "date": "2026-12-01", "type": "CREDIT", "amount": "500.00"},
                 {"txn_id": "u2", "date": "2027-01-02", "type": "DEBIT", "amount": "400.00"},
             ]},
        ]
    }
    reports, ledger = run(fetch)
    good, bad = reports

    check("reconciles", good["reconciles"], True)
    check("difference", good["difference"], 0)
    check("duplicate_found", good["duplicates"], ["t2"])
    check("ledger_rows", len(ledger), 4)
    check("ledger_sorted", ledger[0]["date"] <= ledger[-1]["date"], True)

    check("bad_reconciles", bad["reconciles"], False)
    check("bad_difference", rupees(bad["difference"]), "150.00")
    check("outside_period", bad["outside_period"], ["u2"])
    check("bad_transactions", bad["transactions"], 2)

    check("paise_comma", paise("5,000.00"), 500000)
    check("paise_float", paise(2499.5), 249950)

    print("%d checks failed" % failures if failures else "all checks passed")
    return 1 if failures else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Flatten and reconcile an AA bank fetch.")
    parser.add_argument("fetch", nargs="?")
    parser.add_argument("--ledger", help="write the flat ledger here")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.fetch:
        parser.error("give a fetch.json, or --selftest")

    fetch = json.load(open(args.fetch, encoding="utf-8"))
    reports, ledger = run(fetch)
    for report in reports:
        print("%-10s opening %10s  credits %10s  debits %10s  closing %10s  %s" % (
            report["account"], rupees(report["opening"]), rupees(report["credits"]),
            rupees(report["debits"]), rupees(report["closing_computed"]),
            "reconciles" if report["reconciles"] else "OFF BY " + rupees(report["difference"])))
        if report["duplicates"]:
            print("           duplicate ids: %s" % ", ".join(report["duplicates"]))
        if report["outside_period"]:
            print("           outside the period: %s" % ", ".join(report["outside_period"]))
    if args.ledger:
        with open(args.ledger, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(ledger[0].keys()))
            writer.writeheader()
            writer.writerows(ledger)
        print("\nwrote %s (%d rows)" % (args.ledger, len(ledger)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
