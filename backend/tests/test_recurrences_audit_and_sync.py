from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.domain.dates import (
    YearMonth,
    adjust_business_day,
    brazilian_holidays_for_year,
    easter_sunday,
    is_business_day,
    last_business_day_of_month,
    nth_business_day_of_month,
)
from app.domain.enums import (
    BusinessDayAdjustment,
    CategoryType,
    HolidayCalendar,
    RecurringFrequency,
    RecurringPaymentMethod,
    RecurringScheduleMode,
)
from app.domain.finance.models import RecurringRule
from app.domain.finance.planning_engine import PlanningEngine
from tests.conftest import TEST_ORIGIN, login_and_get_csrf

NOW = datetime(2026, 12, 9, 15, 0, 0, tzinfo=timezone.utc)


def _pair_device(client: TestClient, csrf: str, name: str = "Android Sync Test") -> dict[str, str]:
    c_resp = client.post(
        "/api/v1/devices/pairing-codes",
        json={"label": name, "ttlSeconds": 300},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert c_resp.status_code == 201
    p_resp = client.post(
        "/api/v1/devices/pair",
        json={
            "pairingCode": c_resp.json()["code"],
            "deviceId": str(uuid.uuid4()),
            "name": name,
            "platform": "android",
            "protocolVersion": 1,
        },
    )
    assert p_resp.status_code == 200
    return p_resp.json()


def _setup_base_entities(client: TestClient, csrf: str) -> dict[str, str]:
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}
    acc_id = str(uuid.uuid4())
    cat_inc_id = str(uuid.uuid4())
    cat_exp_id = str(uuid.uuid4())
    card_id = str(uuid.uuid4())

    assert (
        client.post(
            "/api/v1/accounts",
            json={
                "payload": {
                    "id": acc_id,
                    "name": "Conta Salário",
                    "type": "BANK",
                    "openingBalanceCents": "100000",
                    "openingDate": "2026-01-01",
                    "colorHex": 0xFF0D6E5B,
                    "iconName": "account_balance",
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/categories",
            json={
                "payload": {
                    "id": cat_inc_id,
                    "type": "INCOME",
                    "name": "Salário",
                    "colorHex": 0xFF15803D,
                    "iconName": "payments",
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/categories",
            json={
                "payload": {
                    "id": cat_exp_id,
                    "type": "EXPENSE",
                    "name": "Assinaturas",
                    "colorHex": 0xFF7C3AED,
                    "iconName": "subscriptions",
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/commands",
            json={
                "command": "creditCard.create",
                "expectedRevisions": [{"type": "account", "id": acc_id, "revision": "1"}],
                "payload": {
                    "id": card_id,
                    "accountId": acc_id,
                    "name": "Cartão Principal",
                    "limitCents": "500000",
                    "closingDay": 5,
                    "dueDay": 15,
                    "colorHex": 0xFF2563EB,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )
    return {
        "account_id": acc_id,
        "income_category_id": cat_inc_id,
        "expense_category_id": cat_exp_id,
        "card_id": card_id,
    }


# ==================== 1. CALENDAR, BUSINESS DAYS, HOLIDAYS & TIMEZONE ====================


def test_brazilian_holidays_easter_business_days_and_rec007_sunday_case() -> None:
    # Known Easter dates (Gregorian)
    assert easter_sunday(2026) == date(2026, 4, 5)
    assert easter_sunday(2027) == date(2027, 3, 28)
    assert easter_sunday(2028) == date(2028, 4, 16)

    # National holidays 2027 (includes Jan 1, Good Friday Mar 26, Consciência Negra Nov 20)
    nat_2027 = brazilian_holidays_for_year(2027, HolidayCalendar.BR_NATIONAL)
    assert date(2027, 1, 1) in nat_2027
    assert date(2027, 3, 26) in nat_2027
    assert date(2027, 11, 20) in nat_2027
    assert date(2027, 2, 9) not in nat_2027  # Carnaval only in BR_BANKING

    # Banking holidays 2027 (includes Carnaval Feb 8/9 and Corpus Christi May 27)
    bank_2027 = brazilian_holidays_for_year(2027, HolidayCalendar.BR_BANKING)
    assert date(2027, 2, 8) in bank_2027
    assert date(2027, 2, 9) in bank_2027
    assert date(2027, 5, 27) in bank_2027

    # REC-007: 2027-01-03 is a Sunday; 2027-01-01 is Confraternização Universal (Friday)
    assert date(2027, 1, 3).weekday() == 6  # Sunday
    assert is_business_day(date(2027, 1, 1), HolidayCalendar.BR_NATIONAL) is False
    assert is_business_day(date(2027, 1, 2), HolidayCalendar.BR_NATIONAL) is False
    assert is_business_day(date(2027, 1, 3), HolidayCalendar.BR_NATIONAL) is False
    assert is_business_day(date(2027, 1, 4), HolidayCalendar.BR_NATIONAL) is True

    # Fixed day 3 with NEXT_BUSINESS_DAY moves 2027-01-03 (Sun) -> 2027-01-04 (Mon)
    assert adjust_business_day(date(2027, 1, 3), BusinessDayAdjustment.NEXT_BUSINESS_DAY, HolidayCalendar.BR_NATIONAL) == date(2027, 1, 4)
    # Fixed day 3 with PREVIOUS_BUSINESS_DAY crosses year boundary skipping Jan 1 holiday -> 2026-12-31 (Thu)
    assert adjust_business_day(date(2027, 1, 3), BusinessDayAdjustment.PREVIOUS_BUSINESS_DAY, HolidayCalendar.BR_NATIONAL) == date(2026, 12, 31)

    # N-th business day: 1st business day of Jan 2027 = 2027-01-04 (Mon); 5th = 2027-01-08 (Fri)
    assert nth_business_day_of_month(YearMonth(2027, 1), 1, HolidayCalendar.BR_NATIONAL) == date(2027, 1, 4)
    assert nth_business_day_of_month(YearMonth(2027, 1), 5, HolidayCalendar.BR_NATIONAL) == date(2027, 1, 8)
    # 5th business day of Sep 2026 skips Mon Sep 7 (Independência) -> Tue Sep 8
    assert nth_business_day_of_month(YearMonth(2026, 9), 5, HolidayCalendar.BR_NATIONAL) == date(2026, 9, 8)
    # Leap year Feb 2028: 2028-02-29 is Tuesday (Carnaval in BR_BANKING, business day in BR_NATIONAL!)
    assert last_business_day_of_month(YearMonth(2028, 2), HolidayCalendar.BR_NATIONAL) == date(2028, 2, 29)
    assert last_business_day_of_month(YearMonth(2028, 2), HolidayCalendar.BR_BANKING) == date(2028, 2, 25)

    # PlanningEngine schedule for REC-007 real scenario ("Salário" starting 2026-08-03 with NEXT_BUSINESS_DAY)
    salary_rule = RecurringRule(
        id="r-salary",
        type=CategoryType.INCOME,
        payment_method=RecurringPaymentMethod.ACCOUNT,
        description="Salário",
        expected_amount_cents=588_178,
        category_id="cat-inc",
        detail=None,
        account_id="acc-1",
        card_id=None,
        frequency=RecurringFrequency.MONTHLY,
        interval_value=1,
        start_date=date(2026, 8, 3),
        end_date=None,
        active=True,
        note=None,
        created_at=NOW,
        updated_at=NOW,
        schedule_mode=RecurringScheduleMode.FIXED_DAY,
        business_day_adjustment=BusinessDayAdjustment.NEXT_BUSINESS_DAY,
        business_day_index=None,
        holiday_calendar=HolidayCalendar.BR_NATIONAL,
    )
    pairs = PlanningEngine.generate_planned_occurrences_in_range(salary_rule, date(2026, 8, 1), date(2027, 2, 28))
    by_planned = dict(pairs)
    assert by_planned[date(2026, 8, 3)] == date(2026, 8, 3)   # Monday
    assert by_planned[date(2026, 10, 3)] == date(2026, 10, 5) # Sat -> Mon
    assert by_planned[date(2027, 1, 3)] == date(2027, 1, 4)   # Sun -> Mon (REC-007 fixed!)
    assert all(is_business_day(eff, HolidayCalendar.BR_NATIONAL) for eff in by_planned.values())

    # America/Sao_Paulo timezone check: 2026-12-10T01:30:00Z is still 2026-12-09 in Sao Paulo (UTC-3)
    utc_dt = datetime(2026, 12, 10, 1, 30, 0, tzinfo=timezone.utc)
    assert utc_dt.astimezone(ZoneInfo("America/Sao_Paulo")).date() == date(2026, 12, 9)


# ==================== 2. REAL SCENARIO: RETROACTIVE AUTO-GEN, IDEMPOTENCY, ROLLING HORIZON ====================


def test_retroactive_creation_auto_generates_12m_horizon_idempotently_without_touching_balance(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    # Exact real scenario: Salário R$ 5.881,78 starting 2026-08-03 with NEXT_BUSINESS_DAY
    rule_id = str(uuid.uuid4())
    create_resp = client.post(
        "/api/v1/commands",
        json={
            "command": "recurringRule.create",
            "payload": {
                "id": rule_id,
                "type": "INCOME",
                "paymentMethod": "ACCOUNT",
                "description": "Salário",
                "expectedAmountCents": "588178",
                "categoryId": base["income_category_id"],
                "accountId": base["account_id"],
                "frequency": "MONTHLY",
                "intervalValue": 1,
                "startDate": "2026-08-03",
                "active": True,
                "scheduleMode": "FIXED_DAY",
                "businessDayAdjustment": "NEXT_BUSINESS_DAY",
                "holidayCalendar": "BR_NATIONAL",
            },
        },
        headers=headers(),
    )
    assert create_resp.status_code == 200, create_resp.text
    changes = create_resp.json()["changes"]
    occ_changes = [c for c in changes if c["type"] == "recurring_occurrence"]
    # Retroactive start (2026-08) through 12 future months -> at least 13+ occurrences automatically!
    assert len(occ_changes) >= 13

    # Verify Jan 2027 is shifted from Sunday 2027-01-03 -> Monday 2027-01-04
    jan_2027 = next(c["data"] for c in occ_changes if c["data"]["plannedDate"] == "2027-01-03")
    assert jan_2027["effectiveDate"] == "2027-01-04"
    assert jan_2027["status"] == "PLANNED"
    assert jan_2027["plannedAmountCents"] == "588178"

    # Real account balance MUST remain unchanged (R$ 1.000,00 = 100000 cents) until confirmed!
    accs = client.get("/api/v1/accounts")
    assert accs.status_code == 200
    assert accs.json()["totalBalanceCents"] == "100000"

    # Repeated generation / ensure-horizon MUST be idempotent with ZERO duplicates
    before_list = client.get("/api/v1/recurring-rules").json()
    before_count = len(before_list["occurrences"])

    regen = client.post(
        "/api/v1/commands",
        json={"command": "recurringOccurrence.generate", "payload": {"ruleId": rule_id, "horizonMonths": 12}},
        headers=headers(),
    )
    assert regen.status_code == 200
    assert regen.json()["changes"] == []

    ensure1 = client.post("/api/v1/recurring-rules/ensure-horizon?horizonMonths=12", headers=headers())
    assert ensure1.status_code == 200
    assert ensure1.json()["generatedCount"] == 0

    # Advancing date by 2 months automatically renews rolling horizon by 2 more occurrences!
    future_as_of = "2027-02-15"
    renewed = client.get(f"/api/v1/recurring-rules?asOfDate={future_as_of}&horizonMonths=12")
    assert renewed.status_code == 200
    assert renewed.json()["generatedCount"] >= 1
    assert len(renewed.json()["occurrences"]) > before_count
    planned_dates = [o["plannedDate"] for o in renewed.json()["occurrences"]]
    assert len(planned_dates) == len(set(planned_dates))  # strictly unique!


# ==================== 3. EDIT RULE PRESERVING CONFIRMED, PAUSE/RESUME, SKIP/RESTORE, REVERT ====================


def test_edit_rule_pause_resume_skip_restore_individual_edit_and_atomic_confirm_revert(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    rule_id = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/recurring-rules",
            json={
                "payload": {
                    "id": rule_id,
                    "type": "INCOME",
                    "paymentMethod": "ACCOUNT",
                    "description": "Salário",
                    "expectedAmountCents": "588178",
                    "categoryId": base["income_category_id"],
                    "accountId": base["account_id"],
                    "frequency": "MONTHLY",
                    "intervalValue": 1,
                    "startDate": "2026-08-03",
                    "active": True,
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )

    state = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()
    occs = sorted(state["occurrences"], key=lambda o: o["plannedDate"])
    aug_occ, sep_occ, oct_occ = occs[0], occs[1], occs[2]
    assert aug_occ["plannedDate"] == "2026-08-03"

    # A. Confirm August occurrence -> balance increases by 588178 (100000 -> 688178)
    conf_resp = client.post(
        f"/api/v1/recurring-occurrences/{aug_occ['id']}/confirm",
        json={
            "expectedRevisions": [
                {"type": "recurring_occurrence", "id": aug_occ["id"], "revision": aug_occ["revision"]},
                {"type": "recurring_rule", "id": rule_id, "revision": "1"},
            ],
            "payload": {
                "ruleId": rule_id,
                "actualAmountCents": "588178",
                "actualDate": "2026-08-03",
                "createdTransactionId": str(uuid.uuid4()),
            },
        },
        headers=headers(),
    )
    assert conf_resp.status_code == 200, conf_resp.text
    assert client.get("/api/v1/accounts?asOfDate=2026-12-09").json()["totalBalanceCents"] == "688178"

    # B. Individual edit on September occurrence (overrideDescription + overrideNote) without editing rule
    edit_sep = client.post(
        "/api/v1/commands",
        json={
            "command": "recurringOccurrence.update",
            "expectedRevisions": [{"type": "recurring_occurrence", "id": sep_occ["id"], "revision": sep_occ["revision"]}],
            "payload": {
                "occurrenceId": sep_occ["id"],
                "effectiveDate": "2026-09-04",
                "plannedAmountCents": "600000",
                "status": "PLANNED",
                "overrideDescription": "Salário + Bônus",
                "overrideNote": "Ajuste individual",
            },
        },
        headers=headers(),
    )
    assert edit_sep.status_code == 200
    sep_rev2 = edit_sep.json()["changes"][0]["revision"]

    # C. Skip September occurrence -> must PRESERVE overrideDescription & overrideNote, then RESTORE back to PLANNED!
    skip_sep = client.post(
        "/api/v1/commands",
        json={
            "command": "recurringOccurrence.update",
            "expectedRevisions": [{"type": "recurring_occurrence", "id": sep_occ["id"], "revision": sep_rev2}],
            "payload": {
                "occurrenceId": sep_occ["id"],
                "effectiveDate": "2026-09-04",
                "plannedAmountCents": "600000",
                "status": "SKIPPED",
            },
        },
        headers=headers(),
    )
    assert skip_sep.status_code == 200
    skipped_data = skip_sep.json()["changes"][0]["data"]
    assert skipped_data["status"] == "SKIPPED"
    assert skipped_data["overrideDescription"] == "Salário + Bônus"
    assert skipped_data["overrideNote"] == "Ajuste individual"

    # Also skip October and leave it SKIPPED during rule edit
    skip_oct = client.post(
        "/api/v1/commands",
        json={
            "command": "recurringOccurrence.update",
            "expectedRevisions": [{"type": "recurring_occurrence", "id": oct_occ["id"], "revision": oct_occ["revision"]}],
            "payload": {
                "occurrenceId": oct_occ["id"],
                "effectiveDate": oct_occ["effectiveDate"],
                "plannedAmountCents": oct_occ["plannedAmountCents"],
                "status": "SKIPPED",
            },
        },
        headers=headers(),
    )
    assert skip_oct.status_code == 200

    # Restore September (SKIPPED -> PLANNED)
    restore_sep = client.post(
        "/api/v1/commands",
        json={
            "command": "recurringOccurrence.update",
            "expectedRevisions": [
                {"type": "recurring_occurrence", "id": sep_occ["id"], "revision": skip_sep.json()["changes"][0]["revision"]}
            ],
            "payload": {
                "occurrenceId": sep_occ["id"],
                "effectiveDate": "2026-09-04",
                "plannedAmountCents": "600000",
                "status": "PLANNED",
            },
        },
        headers=headers(),
    )
    assert restore_sep.status_code == 200
    assert restore_sep.json()["changes"][0]["data"]["status"] == "PLANNED"

    # D. Edit rule: raise amount to R$ 6.500,00 and enable NEXT_BUSINESS_DAY ->
    #    - Confirmed August MUST stay 588178 (REALIZED)
    #    - Skipped October MUST stay SKIPPED
    #    - Planned occurrences MUST update to 650000 and adjust 2027-01-03 -> 2027-01-04!
    upd_resp = client.put(
        f"/api/v1/recurring-rules/{rule_id}",
        json={
            "expectedRevisions": [{"type": "recurring_rule", "id": rule_id, "revision": "1"}],
            "payload": {
                "type": "INCOME",
                "paymentMethod": "ACCOUNT",
                "description": "Salário Atualizado",
                "expectedAmountCents": "650000",
                "categoryId": base["income_category_id"],
                "accountId": base["account_id"],
                "frequency": "MONTHLY",
                "intervalValue": 1,
                "startDate": "2026-08-03",
                "active": True,
                "scheduleMode": "FIXED_DAY",
                "businessDayAdjustment": "NEXT_BUSINESS_DAY",
                "holidayCalendar": "BR_NATIONAL",
                "applyToAllPending": True,
            },
        },
        headers=headers(),
    )
    assert upd_resp.status_code == 200, upd_resp.text

    after_edit = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()
    by_planned = {o["plannedDate"]: o for o in after_edit["occurrences"]}
    assert by_planned["2026-08-03"]["status"] == "REALIZED"
    assert by_planned["2026-08-03"]["plannedAmountCents"] == "588178"
    assert by_planned["2026-10-03"]["status"] == "SKIPPED"
    assert by_planned["2026-11-03"]["status"] == "PLANNED"
    assert by_planned["2026-11-03"]["plannedAmountCents"] == "650000"
    assert by_planned["2027-01-03"]["effectiveDate"] == "2027-01-04"
    assert by_planned["2027-01-03"]["plannedAmountCents"] == "650000"

    # E. Pause rule -> MUST NOT convert PLANNED occurrences into SKIPPED/CANCELLED!
    rule_rev = after_edit["rules"][0]["revision"]
    planned_before_pause = sum(1 for o in after_edit["occurrences"] if o["status"] == "PLANNED")
    pause_resp = client.post(
        "/api/v1/commands",
        json={
            "command": "recurringRule.setActive",
            "expectedRevisions": [{"type": "recurring_rule", "id": rule_id, "revision": rule_rev}],
            "payload": {"id": rule_id, "active": False},
        },
        headers=headers(),
    )
    assert pause_resp.status_code == 200
    after_pause = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()
    assert after_pause["rules"][0]["active"] is False
    assert sum(1 for o in after_pause["occurrences"] if o["status"] == "PLANNED") == planned_before_pause

    # Resume rule -> active=True and renews horizon if advanced
    resume_resp = client.post(
        "/api/v1/commands",
        json={
            "command": "recurringRule.setActive",
            "expectedRevisions": [{"type": "recurring_rule", "id": rule_id, "revision": after_pause["rules"][0]["revision"]}],
            "payload": {"id": rule_id, "active": True, "autoGenerateOccurrences": True, "horizonMonths": 12},
        },
        headers=headers(),
    )
    assert resume_resp.status_code == 200
    assert resume_resp.json()["changes"][0]["data"]["active"] is True

    # F. Revert confirmed August occurrence (REALIZED -> PLANNED) -> balance returns atomically to 100000!
    aug_now = next(o for o in after_pause["occurrences"] if o["id"] == aug_occ["id"])
    rev_resp = client.post(
        f"/api/v1/recurring-occurrences/{aug_now['id']}/revert",
        json={
            "expectedRevisions": [{"type": "recurring_occurrence", "id": aug_now["id"], "revision": aug_now["revision"]}],
            "payload": {},
        },
        headers=headers(),
    )
    assert rev_resp.status_code == 200, rev_resp.text
    rev_changes = rev_resp.json()["changes"]
    assert any(c["type"] == "recurring_occurrence" and c["data"]["status"] == "PLANNED" for c in rev_changes)
    assert any(c["type"] == "transaction" and c["deleted"] is True for c in rev_changes)
    assert client.get("/api/v1/accounts?asOfDate=2026-12-09").json()["totalBalanceCents"] == "100000"


# ==================== 4. DELETE MODES (KEEP_HISTORY vs DELETE_ALL_HISTORY) & SYNC TOMBSTONES ====================


def test_delete_rule_keep_history_and_full_delete_with_sync_tombstones(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)
    dev = _pair_device(client, csrf, "Android Delete Sync")
    bearer = {"Authorization": f"Bearer {dev['token']}"}
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    # --- Mode 1: KEEP_HISTORY (default) ---
    r1_id = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/recurring-rules",
            json={
                "payload": {
                    "id": r1_id,
                    "type": "INCOME",
                    "paymentMethod": "ACCOUNT",
                    "description": "Freela Mensal",
                    "expectedAmountCents": "50000",
                    "categoryId": base["income_category_id"],
                    "accountId": base["account_id"],
                    "frequency": "MONTHLY",
                    "intervalValue": 1,
                    "startDate": "2026-11-05",
                    "active": True,
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )
    occs1 = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()["occurrences"]
    nov_occ = next(o for o in occs1 if o["ruleId"] == r1_id and o["plannedDate"] == "2026-11-05")
    tx1_id = str(uuid.uuid4())
    assert (
        client.post(
            f"/api/v1/recurring-occurrences/{nov_occ['id']}/confirm",
            json={
                "expectedRevisions": [
                    {"type": "recurring_occurrence", "id": nov_occ["id"], "revision": nov_occ["revision"]},
                    {"type": "recurring_rule", "id": r1_id, "revision": "1"},
                ],
                "payload": {
                    "ruleId": r1_id,
                    "actualAmountCents": "50000",
                    "actualDate": "2026-11-05",
                    "createdTransactionId": tx1_id,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )
    assert client.get("/api/v1/accounts?asOfDate=2026-12-09").json()["totalBalanceCents"] == "150000"

    del1 = client.delete(
        f"/api/v1/recurring-rules/{r1_id}?expectedRevision=1&mode=KEEP_HISTORY",
        headers=headers(),
    )
    assert del1.status_code == 200, del1.text
    del1_changes = del1.json()["changes"]
    # Children (recurring_occurrence) tombstones MUST appear BEFORE parent (recurring_rule) tombstone!
    occ_del_indices = [i for i, c in enumerate(del1_changes) if c["type"] == "recurring_occurrence" and c["deleted"]]
    rule_del_idx = next(i for i, c in enumerate(del1_changes) if c["type"] == "recurring_rule" and c["deleted"])
    assert occ_del_indices and max(occ_del_indices) < rule_del_idx
    # Transaction preserved & detached (sourceType=None), balance stays 150000
    assert any(c["type"] == "transaction" and c["id"] == tx1_id and not c["deleted"] and c["data"]["sourceType"] is None for c in del1_changes)
    assert client.get("/api/v1/accounts?asOfDate=2026-12-09").json()["totalBalanceCents"] == "150000"

    # Sync pull delivers tombstones to Android; stale edit from Android is rejected as conflict (anti-resurrection!)
    pull_resp = client.get(
        f"/api/v1/sync/pull?cursor=0&limit=100&datasetId={dev['datasetId']}&epoch={dev['epoch']}",
        headers=bearer,
    )
    assert pull_resp.status_code == 200
    last_commit = pull_resp.json()["commits"][-1]
    assert any(c["type"] == "recurring_rule" and c["id"] == r1_id and c["deleted"] is True for c in last_commit["changes"])

    stale_push = client.post(
        "/api/v1/sync/push",
        json={
            "protocolVersion": 1,
            "datasetId": dev["datasetId"],
            "epoch": dev["epoch"],
            "deviceId": dev["deviceId"],
            "operations": [
                {
                    "operationId": str(uuid.uuid4()),
                    "commandVersion": 1,
                    "command": "recurringRule.setActive",
                    "dependsOn": [],
                    "expectedRevisions": [{"type": "recurring_rule", "id": r1_id, "revision": "1"}],
                    "payload": {"id": r1_id, "active": False},
                }
            ],
        },
        headers=bearer,
    )
    assert stale_push.status_code == 200
    assert stale_push.json()["results"][0]["status"] == "conflict"
    assert stale_push.json()["results"][0]["currentStates"][0]["deleted"] is True

    # --- Mode 2: DELETE_ALL_HISTORY ---
    r2_id = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/recurring-rules",
            json={
                "payload": {
                    "id": r2_id,
                    "type": "EXPENSE",
                    "paymentMethod": "ACCOUNT",
                    "description": "Academia",
                    "expectedAmountCents": "20000",
                    "categoryId": base["expense_category_id"],
                    "accountId": base["account_id"],
                    "frequency": "MONTHLY",
                    "intervalValue": 1,
                    "startDate": "2026-11-10",
                    "active": True,
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )
    occs2 = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()["occurrences"]
    nov_occ2 = next(o for o in occs2 if o["ruleId"] == r2_id and o["plannedDate"] == "2026-11-10")
    tx2_id = str(uuid.uuid4())
    assert (
        client.post(
            f"/api/v1/recurring-occurrences/{nov_occ2['id']}/confirm",
            json={
                "expectedRevisions": [
                    {"type": "recurring_occurrence", "id": nov_occ2["id"], "revision": nov_occ2["revision"]},
                    {"type": "recurring_rule", "id": r2_id, "revision": "1"},
                ],
                "payload": {
                    "ruleId": r2_id,
                    "actualAmountCents": "20000",
                    "actualDate": "2026-11-10",
                    "createdTransactionId": tx2_id,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )
    assert client.get("/api/v1/accounts?asOfDate=2026-12-09").json()["totalBalanceCents"] == "130000"

    # Without explicit confirmation -> MUST be rejected (422 CONFIRMATION_REQUIRED)
    bad_del2 = client.delete(
        f"/api/v1/recurring-rules/{r2_id}?expectedRevision=1&mode=DELETE_ALL_HISTORY&confirmDeleteHistory=false",
        headers=headers(),
    )
    assert bad_del2.status_code == 422
    assert bad_del2.json()["code"] == "CONFIRMATION_REQUIRED"

    # With confirmDeleteHistory=true -> deletes rule, occurrences, AND tx2 -> balance returns to 150000!
    ok_del2 = client.delete(
        f"/api/v1/recurring-rules/{r2_id}?expectedRevision=1&mode=DELETE_ALL_HISTORY&confirmDeleteHistory=true",
        headers=headers(),
    )
    assert ok_del2.status_code == 200, ok_del2.text
    assert any(c["type"] == "transaction" and c["id"] == tx2_id and c["deleted"] is True for c in ok_del2.json()["changes"])
    assert client.get("/api/v1/accounts?asOfDate=2026-12-09").json()["totalBalanceCents"] == "150000"


def test_credit_card_recurring_revert_and_delete_blocked_when_invoice_paid(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    rule_id = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/recurring-rules",
            json={
                "payload": {
                    "id": rule_id,
                    "type": "EXPENSE",
                    "paymentMethod": "CREDIT_CARD",
                    "description": "Streaming 4K",
                    "expectedAmountCents": "5590",
                    "categoryId": base["expense_category_id"],
                    "cardId": base["card_id"],
                    "frequency": "MONTHLY",
                    "intervalValue": 1,
                    "startDate": "2026-12-02",
                    "active": True,
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )
    occs = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()["occurrences"]
    dec_occ = next(o for o in occs if o["ruleId"] == rule_id and o["plannedDate"] == "2026-12-02")

    # Confirm card occurrence -> creates credit_purchase + invoice + credit_installment
    conf = client.post(
        f"/api/v1/recurring-occurrences/{dec_occ['id']}/confirm",
        json={
            "expectedRevisions": [
                {"type": "recurring_occurrence", "id": dec_occ["id"], "revision": dec_occ["revision"]},
                {"type": "recurring_rule", "id": rule_id, "revision": "1"},
            ],
            "payload": {
                "ruleId": rule_id,
                "actualAmountCents": "5590",
                "actualDate": "2026-12-02",
            },
        },
        headers=headers(),
    )
    assert conf.status_code == 200, conf.text
    inv_change = next(c for c in conf.json()["changes"] if c["type"] == "invoice")
    occ_rev2 = next(c["revision"] for c in conf.json()["changes"] if c["type"] == "recurring_occurrence")

    # Pay invoice -> now reverting OR DELETE_ALL_HISTORY must safely fail with 409 PURCHASE_HAS_PAYMENTS!
    pay = client.post(
        f"/api/v1/invoices/{inv_change['id']}/payments",
        json={
            "expectedRevisions": [
                {"type": "invoice", "id": inv_change["id"], "revision": inv_change["revision"]},
                {"type": "account", "id": base["account_id"], "revision": "1"},
            ],
            "payload": {"accountId": base["account_id"], "amountCents": "5590", "date": "2026-12-08"},
        },
        headers=headers(),
    )
    assert pay.status_code == 200

    blocked_revert = client.post(
        f"/api/v1/recurring-occurrences/{dec_occ['id']}/revert",
        json={
            "expectedRevisions": [{"type": "recurring_occurrence", "id": dec_occ["id"], "revision": occ_rev2}],
            "payload": {},
        },
        headers=headers(),
    )
    assert blocked_revert.status_code == 409
    assert blocked_revert.json()["code"] == "PURCHASE_HAS_PAYMENTS"

    blocked_full_del = client.delete(
        f"/api/v1/recurring-rules/{rule_id}?expectedRevision=1&mode=DELETE_ALL_HISTORY&confirmDeleteHistory=true",
        headers=headers(),
    )
    assert blocked_full_del.status_code == 409
    assert blocked_full_del.json()["code"] == "PURCHASE_HAS_PAYMENTS"

    # KEEP_HISTORY still works cleanly and preserves the paid credit purchase!
    ok_keep_del = client.delete(
        f"/api/v1/recurring-rules/{rule_id}?expectedRevision=1&mode=KEEP_HISTORY",
        headers=headers(),
    )
    assert ok_keep_del.status_code == 200


# ==================== 5. CONCURRENT CONFIRMATION (ANDROID vs WEB) & OFFLINE RECONNECTION ====================


def test_concurrent_android_web_confirmation_and_offline_reconnection_without_duplicates(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)
    dev = _pair_device(client, csrf, "Moto G84 Offline Test")
    bearer = {"Authorization": f"Bearer {dev['token']}"}
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    # 1. Create rule on Web -> auto-generates 12-month rolling horizon
    rule_id = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/recurring-rules",
            json={
                "payload": {
                    "id": rule_id,
                    "type": "EXPENSE",
                    "paymentMethod": "ACCOUNT",
                    "description": "Aluguel",
                    "expectedAmountCents": "150000",
                    "categoryId": base["expense_category_id"],
                    "accountId": base["account_id"],
                    "frequency": "MONTHLY",
                    "intervalValue": 1,
                    "startDate": "2026-10-05",
                    "active": True,
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )

    # Android pulls current state (simulating synced state before going offline)
    initial_pull = client.get(
        f"/api/v1/sync/pull?cursor=0&limit=100&datasetId={dev['datasetId']}&epoch={dev['epoch']}",
        headers=bearer,
    )
    assert initial_pull.status_code == 200
    state = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()
    oct_occ = next(o for o in state["occurrences"] if o["plannedDate"] == "2026-10-05")
    nov_occ = next(o for o in state["occurrences"] if o["plannedDate"] == "2026-11-05")

    # 2. While Android is OFFLINE:
    #    - Web confirms October occurrence (rev 1 -> 2)
    web_conf = client.post(
        f"/api/v1/recurring-occurrences/{oct_occ['id']}/confirm",
        json={
            "expectedRevisions": [
                {"type": "recurring_occurrence", "id": oct_occ["id"], "revision": oct_occ["revision"]},
                {"type": "recurring_rule", "id": rule_id, "revision": "1"},
            ],
            "payload": {
                "ruleId": rule_id,
                "actualAmountCents": "150000",
                "actualDate": "2026-10-05",
                "createdTransactionId": str(uuid.uuid4()),
            },
        },
        headers=headers(),
    )
    assert web_conf.status_code == 200

    # 3. Android reconnects and pushes offline outbox containing:
    #    - Op A: independent generation for dates already generated by Web (2026-10-05, 2026-11-05) + 1 future date (2028-02-05)
    #    - Op B: concurrent confirmation of October (STALE rev 1 -> MUST conflict!)
    #    - Op C: independent skip of November (rev 1 -> MUST apply!)
    #    - Op D: new offline rule + explicit occurrence + confirm via $ref (Android v1 causal chain -> MUST apply!)
    op_gen = str(uuid.uuid4())
    op_race_conf = str(uuid.uuid4())
    op_skip_nov = str(uuid.uuid4())
    op_new_rule = str(uuid.uuid4())
    op_new_gen = str(uuid.uuid4())
    op_new_conf = str(uuid.uuid4())
    android_rule_id = str(uuid.uuid4())
    android_occ_id = str(uuid.uuid4())

    push_body = {
        "protocolVersion": 1,
        "datasetId": dev["datasetId"],
        "epoch": dev["epoch"],
        "deviceId": dev["deviceId"],
        "operations": [
            {
                "operationId": op_gen,
                "commandVersion": 1,
                "command": "recurringOccurrence.generate",
                "dependsOn": [],
                "expectedRevisions": [{"type": "recurring_rule", "id": rule_id, "revision": "1"}],
                "payload": {
                    "ruleId": rule_id,
                    "occurrences": [
                        {
                            "id": str(uuid.uuid4()),
                            "plannedDate": "2026-10-05",
                            "effectiveDate": "2026-10-05",
                            "plannedAmountCents": "150000",
                        },
                        {
                            "id": str(uuid.uuid4()),
                            "plannedDate": "2026-11-05",
                            "effectiveDate": "2026-11-05",
                            "plannedAmountCents": "150000",
                        },
                        {
                            "id": str(uuid.uuid4()),
                            "plannedDate": "2028-02-05",
                            "effectiveDate": "2028-02-05",
                            "plannedAmountCents": "150000",
                        },
                    ],
                },
            },
            {
                "operationId": op_race_conf,
                "commandVersion": 1,
                "command": "recurringOccurrence.confirm",
                "dependsOn": [],
                "expectedRevisions": [
                    {"type": "recurring_occurrence", "id": oct_occ["id"], "revision": "1"},
                    {"type": "recurring_rule", "id": rule_id, "revision": "1"},
                ],
                "payload": {
                    "occurrenceId": oct_occ["id"],
                    "ruleId": rule_id,
                    "actualAmountCents": "150000",
                    "actualDate": "2026-10-05",
                    "createdTransactionId": str(uuid.uuid4()),
                },
            },
            {
                "operationId": op_skip_nov,
                "commandVersion": 1,
                "command": "recurringOccurrence.update",
                "dependsOn": [],
                "expectedRevisions": [{"type": "recurring_occurrence", "id": nov_occ["id"], "revision": "1"}],
                "payload": {
                    "occurrenceId": nov_occ["id"],
                    "effectiveDate": nov_occ["effectiveDate"],
                    "plannedAmountCents": nov_occ["plannedAmountCents"],
                    "status": "SKIPPED",
                },
            },
            {
                "operationId": op_new_rule,
                "commandVersion": 1,
                "command": "recurringRule.create",
                "dependsOn": [],
                "expectedRevisions": [{"type": "category", "id": base["expense_category_id"], "revision": "1"}],
                "payload": {
                    "id": android_rule_id,
                    "type": "EXPENSE",
                    "paymentMethod": "ACCOUNT",
                    "description": "Cloud Android",
                    "expectedAmountCents": "1990",
                    "categoryId": base["expense_category_id"],
                    "accountId": base["account_id"],
                    "frequency": "MONTHLY",
                    "intervalValue": 1,
                    "startDate": "2026-12-01",
                    "active": True,
                },
            },
            {
                "operationId": op_new_gen,
                "commandVersion": 1,
                "command": "recurringOccurrence.generate",
                "dependsOn": [op_new_rule],
                "expectedRevisions": [
                    {
                        "type": "recurring_rule",
                        "id": android_rule_id,
                        "revision": f"$ref:{op_new_rule}:recurring_rule:{android_rule_id}",
                    }
                ],
                "payload": {
                    "ruleId": android_rule_id,
                    "occurrences": [
                        {
                            "id": android_occ_id,
                            "plannedDate": "2026-12-01",
                            "effectiveDate": "2026-12-01",
                            "plannedAmountCents": "1990",
                        }
                    ],
                },
            },
            {
                "operationId": op_new_conf,
                "commandVersion": 1,
                "command": "recurringOccurrence.confirm",
                "dependsOn": [op_new_rule, op_new_gen],
                "expectedRevisions": [
                    {
                        "type": "recurring_occurrence",
                        "id": android_occ_id,
                        "revision": f"$ref:{op_new_gen}:recurring_occurrence:{android_occ_id}",
                    },
                    {
                        "type": "recurring_rule",
                        "id": android_rule_id,
                        "revision": f"$ref:{op_new_rule}:recurring_rule:{android_rule_id}",
                    },
                ],
                "payload": {
                    "occurrenceId": android_occ_id,
                    "ruleId": android_rule_id,
                    "actualAmountCents": "1990",
                    "actualDate": "2026-12-01",
                    "createdTransactionId": str(uuid.uuid4()),
                },
            },
        ],
    }

    push_resp = client.post("/api/v1/sync/push", json=push_body, headers=bearer)
    assert push_resp.status_code == 200, push_resp.text
    results = {r["operationId"]: r for r in push_resp.json()["results"]}

    # Independent generation inserted ONLY the single new date (2028-02-05), ZERO duplicates!
    assert results[op_gen]["status"] == "applied"
    assert len(results[op_gen]["changes"]) == 1
    assert results[op_gen]["changes"][0]["data"]["plannedDate"] == "2028-02-05"

    # Concurrent confirmation MUST conflict and expose REALIZED server state without double-charging!
    assert results[op_race_conf]["status"] == "conflict"
    assert results[op_race_conf]["error"]["code"] == "REVISION_CONFLICT"
    assert results[op_race_conf]["currentStates"][0]["data"]["status"] == "REALIZED"

    # Unrelated skip of November applied cleanly
    assert results[op_skip_nov]["status"] == "applied"
    assert results[op_skip_nov]["changes"][0]["data"]["status"] == "SKIPPED"

    # Android offline causal chain (create -> generate(client UUID) -> confirm($ref)) applied 100%!
    assert results[op_new_rule]["status"] == "applied"
    assert results[op_new_gen]["status"] == "applied"
    assert results[op_new_conf]["status"] == "applied"

    # Exact replay (lost ACK retry) returns duplicate=True and leaves balance untouched!
    replay = client.post("/api/v1/sync/push", json=push_body, headers=bearer)
    assert replay.status_code == 200
    assert all(r["duplicate"] is True for r in replay.json()["results"])

    # Balance: 100_000 - 150_000 (Oct Web confirm ONLY ONCE) - 1_990 (Android Cloud confirm) = -51_990
    assert client.get("/api/v1/accounts?asOfDate=2026-12-09").json()["totalBalanceCents"] == "-51990"

    # And when Web lists recurring rules, Android's new rule automatically gets its full 12-month horizon filled without touching Dec 2026 REALIZED!
    final_list = client.get("/api/v1/recurring-rules?asOfDate=2026-12-09").json()
    android_occs = [o for o in final_list["occurrences"] if o["ruleId"] == android_rule_id]
    assert len(android_occs) >= 13
    dec_android = next(o for o in android_occs if o["plannedDate"] == "2026-12-01")
    assert dec_android["id"] == android_occ_id
    assert dec_android["status"] == "REALIZED"
