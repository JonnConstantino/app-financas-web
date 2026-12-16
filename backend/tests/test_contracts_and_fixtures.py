from __future__ import annotations

import json
from datetime import date

import yaml

from app.domain.dates import YearMonth, clamp_day_of_month, compute_cycle_window, determine_default_first_cycle, resolve_period
from app.domain.enums import PeriodPreset
from app.domain.money import (
    MAX_CENTS,
    distribute_proportional_cents,
    is_custom_installment_distribution,
    parse_cents_string,
    redistribute_installments,
    split_installments,
)
from tests.conftest import REPO_ROOT


def test_openapi_v1_contract_is_valid_and_covers_required_sync_paths() -> None:
    spec_path = REPO_ROOT / "contracts" / "openapi-v1.yaml"
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    assert spec["openapi"] == "3.1.0"
    assert spec["info"]["version"] == "1.0.0"
    assert spec["info"]["x-contract-frozen"] is True
    assert spec["info"]["x-android-reference-sha"] == "82578f4c3efba87484865dfa2739691d165bf4f6"
    required_paths = {
        "/health",
        "/devices/pair",
        "/sync/bootstrap",
        "/sync/push",
        "/sync/pull",
        "/sync/operations/{operationId}",
        "/sync/status",
    }
    assert required_paths.issubset(set(spec["paths"].keys()))
    assert spec["components"]["schemas"]["HealthResponse"]["properties"]["service"]["const"] == "financas"
    assert spec["components"]["schemas"]["HealthResponse"]["properties"]["protocolVersion"]["const"] == 1


def test_command_catalog_matches_android_sha_and_has_unique_commands() -> None:
    catalog_path = REPO_ROOT / "contracts" / "command-catalog-v1.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert catalog["protocolVersion"] == 1
    assert catalog["androidReferenceSha"] == "82578f4c3efba87484865dfa2739691d165bf4f6"
    names = [entry["command"] for entry in catalog["commands"]]
    assert len(names) == len(set(names))
    assert len(names) >= 40
    assert "directTransaction.create" in names
    assert "transfer.create" in names
    assert "invoice.pay" in names
    assert "loan.settleEarly" in names
    assert "recurringOccurrence.confirm" in names


def test_financial_parity_fixtures_money_and_date_cases_pass() -> None:
    fixture_path = REPO_ROOT / "contracts" / "fixtures" / "financial_parity_v1.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert data["androidReferenceSha"] == "82578f4c3efba87484865dfa2739691d165bf4f6"
    assert parse_cents_string(data["moneyConstants"]["maxCents"]) == MAX_CENTS

    cases = {c["id"]: c for c in data["moneyAndDateCases"]}

    split_case = cases["split_10000_in_3"]
    got_split = split_installments(parse_cents_string(split_case["input"]["totalCents"]), split_case["input"]["count"])
    assert [str(v) for v in got_split] == split_case["expected"]

    for item in cases["clamp_day_31_feb_non_leap_leap_mar"]["inputs"]:
        got = clamp_day_of_month(YearMonth.parse(item["yearMonth"]), item["day"])
        assert got.isoformat() == item["expected"]

    for item in cases["credit_card_cycle_window_day_31"]["inputs"]:
        closing, due = compute_cycle_window(YearMonth.parse(item["cycle"]), item["closingDay"], item["dueDay"])
        assert closing.isoformat() == item["expectedClosingDate"]
        assert due.isoformat() == item["expectedDueDate"]

    on_closing = cases["purchase_on_closing_day_goes_to_next_cycle"]
    got_cycle = determine_default_first_cycle(
        date.fromisoformat(on_closing["input"]["purchaseDate"]),
        on_closing["input"]["closingDay"],
        on_closing["input"]["dueDay"],
    )
    assert str(got_cycle) == on_closing["expectedCycle"]

    last_n = cases["last_n_days_3_inclusive"]
    got_range = resolve_period(
        PeriodPreset(last_n["input"]["preset"]),
        date.fromisoformat(last_n["input"]["today"]),
        last_n_days=last_n["input"]["lastNDays"],
    )
    assert got_range.start.isoformat() == last_n["expected"]["start"]
    assert got_range.end.isoformat() == last_n["expected"]["end"]
    assert got_range.day_count_inclusive() == last_n["expected"]["dayCountInclusive"]


def test_installment_customization_fixtures_and_catalog_contract() -> None:
    catalog = json.loads((REPO_ROOT / "contracts" / "command-catalog-v1.json").read_text(encoding="utf-8"))
    assert "credit_purchase.custom_installments.v1" in catalog["capabilities"]
    by_cmd = {entry["command"]: entry for entry in catalog["commands"]}
    assert "installmentAmountsCents" in by_cmd["creditPurchase.create"]["optionalPayloadFields"]
    assert "installmentAmountsCents" in by_cmd["creditPurchase.update"]["optionalPayloadFields"]
    assert "confirmHistoricalPaidAdjustment" in by_cmd["creditPurchase.update"]["optionalPayloadFields"]
    assert "confirmClosedInvoiceAdjustment" in by_cmd["creditPurchase.update"]["optionalPayloadFields"]

    spec = yaml.safe_load((REPO_ROOT / "contracts" / "openapi-v1.yaml").read_text(encoding="utf-8"))
    assert "capabilities" in spec["components"]["schemas"]["SyncStatusResponse"]["properties"]
    assert "capabilities" in spec["components"]["schemas"]["PairDeviceResponse"]["properties"]
    assert "capabilities" in spec["components"]["schemas"]["DatasetSummary"]["properties"]
    assert "/credit-purchases" in spec["paths"]
    assert "/credit-purchases/{purchaseId}" in spec["paths"]

    fixture = json.loads(
        (REPO_ROOT / "contracts" / "fixtures" / "credit_installment_customization_v1.json").read_text(encoding="utf-8")
    )
    for case in fixture["distributionCases"]:
        total = parse_cents_string(case["totalCents"], require_positive=True)
        count = int(case["installmentCount"])
        if "expectedAuto" in case:
            assert [str(v) for v in split_installments(total, count)] == case["expectedAuto"]
        if "installmentAmountsCents" in case:
            parsed = [parse_cents_string(v, require_positive=True) for v in case["installmentAmountsCents"]]
            assert is_custom_installment_distribution(total, parsed) is bool(case["isCustom"])

    for rcase in fixture["redistributionCases"]:
        total = parse_cents_string(rcase["totalCents"], require_positive=True)
        count = int(rcase["installmentCount"])
        fixed = {int(k): parse_cents_string(v, require_positive=True) for k, v in rcase["fixedByIndex"].items()}
        got = redistribute_installments(total, count, fixed)
        assert [str(v) for v in got] == rcase["expected"]


def test_installment_anticipation_fixtures_and_catalog_contract() -> None:
    catalog = json.loads((REPO_ROOT / "contracts" / "command-catalog-v1.json").read_text(encoding="utf-8"))
    assert "credit_purchase.installment_anticipation.v1" in catalog["capabilities"]
    assert "loan.partial_anticipation.v1" in catalog["capabilities"]

    by_cmd = {entry["command"]: entry for entry in catalog["commands"]}
    for cmd_name in (
        "creditPurchase.anticipateInstallments",
        "creditPurchase.reverseAnticipation",
        "loan.anticipateInstallments",
        "loan.reverseAnticipation",
    ):
        assert cmd_name in by_cmd

    spec = yaml.safe_load((REPO_ROOT / "contracts" / "openapi-v1.yaml").read_text(encoding="utf-8"))
    entity_enum = set(spec["components"]["schemas"]["EntityType"]["enum"])
    assert {
        "credit_installment_anticipation",
        "credit_installment_anticipation_item",
        "loan_installment_anticipation",
        "loan_installment_anticipation_item",
    }.issubset(entity_enum)
    assert "/credit-purchases/{purchaseId}/anticipations" in spec["paths"]
    assert "/credit-purchases/{purchaseId}/anticipations/{anticipationId}/reverse" in spec["paths"]
    assert "/loans/{loanId}/anticipations" in spec["paths"]
    assert "/loans/{loanId}/anticipations/{anticipationId}/reverse" in spec["paths"]
    assert "/commands/{operationId}" in spec["paths"]
    assert "clientCapabilities" in spec["components"]["schemas"]["PairDeviceRequest"]["properties"]
    assert "clientCapabilities" in spec["components"]["schemas"]["SyncPushRequest"]["properties"]
    assert "clientCapabilities" in spec["components"]["schemas"]["SyncBootstrapRequest"]["properties"]
    assert "requiredCapabilities" in spec["components"]["schemas"]["SyncStatusResponse"]["properties"]
    assert "settlementGroupId" in by_cmd["loan.settleEarly"]["optionalPayloadFields"]
    assert (REPO_ROOT / "contracts" / "INSTALLMENT_ANTICIPATION_CORRECTION_SPEC.md").is_file()

    fixture = json.loads(
        (REPO_ROOT / "contracts" / "fixtures" / "installment_anticipation_v1.json").read_text(encoding="utf-8")
    )
    for case in fixture["proportionalDistributionCases"]:
        total_dist = parse_cents_string(case["totalToDistributeCents"])
        weighted = [
            (item["id"], int(item["sequence"]), parse_cents_string(item["weightCents"], require_positive=True))
            for item in case["items"]
        ]
        got = distribute_proportional_cents(total_dist, weighted)
        assert {k: str(v) for k, v in got.items()} == case["expectedById"]
        assert sum(got.values()) == total_dist

    custom21 = fixture["customInstallmentPurchase21xExample"]
    custom_total = parse_cents_string(custom21["purchaseTotalCents"], require_positive=True)
    custom_amounts = [parse_cents_string(v, require_positive=True) for v in custom21["installmentAmountsCents"]]
    assert len(custom_amounts) == custom21["installmentCount"] == 21
    assert sum(custom_amounts) == custom_total
    assert is_custom_installment_distribution(custom_total, custom_amounts) is True
    weighted21 = [
        (f"inst-{seq}", seq, custom_amounts[seq - 1])
        for seq in custom21["selectedSequences"]
    ]
    dist21 = distribute_proportional_cents(parse_cents_string(custom21["discountCents"]), weighted21)
    assert {str(seq): str(dist21[f"inst-{seq}"]) for seq in custom21["selectedSequences"]} == custom21["expected"]["perSequenceDiscountCents"]

    assert len(fixture["financialReportCanonicalCases"]) >= 2
    assert len(fixture["reversalAndValidationCases"]) >= 6
    assert len(fixture["syncCapabilityCompatibilityMatrix"]) >= 3
