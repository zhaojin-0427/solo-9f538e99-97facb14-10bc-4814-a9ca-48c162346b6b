"""核心规则测试。

默认规则：单日上限 85；1-35 休 0 天，36-50 休 1 天，51-65 休 2 天，
66-85 休 3 天，86+ 休 4 天。
"""
from __future__ import annotations


def _issue(client, pitcher_id, game_no, mode="worst_case"):
    return client.post(
        "/approvals", json={"pitcher_id": pitcher_id, "game_no": game_no, "mode": mode}
    )


# ---------- 同日两场 ----------


def test_same_day_two_games_capacity_and_release(client, setup_data):
    pid = setup_data["pitcher"]["id"]

    # 第一场发证：全新一天，可投满 85
    r = _issue(client, pid, "G-0412-1")
    assert r.status_code == 201, r.text
    apv1 = r.json()
    assert apv1["granted_limit"] == 85
    assert apv1["status"] == "active"

    # 占用中不能再领
    r = _issue(client, pid, "G-0412-2")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "APPROVAL_OPEN"

    # 确认登板（记录只生成一次）
    r = client.post("/approvals/confirm", json={"approval_no": apv1["approval_no"]})
    assert r.status_code == 200
    assert r.json()["already_confirmed"] is False
    appearance_id = r.json()["appearance_id"]

    r = client.post("/approvals/confirm", json={"approval_no": apv1["approval_no"]})
    assert r.status_code == 200
    body = r.json()
    assert body["already_confirmed"] is True
    assert body["appearance_id"] == appearance_id  # 重复确认沿用同一登板记录

    # 已确认的许可仍占用 -> 报完赛前不能再领
    r = _issue(client, pid, "G-0412-2")
    assert r.status_code == 409

    # 第一场报完赛 30 球 -> 许可自动 completed，解除占用
    r = client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 30,
              "pitch_count_high": 30, "verified": True},
    )
    assert r.status_code == 201, r.text
    apv1_after = client.get(f"/approvals/{apv1['approval_no']}").json()
    assert apv1_after["status"] == "completed"

    # 第二场发证：同日合计后余量 85-30=55
    r = _issue(client, pid, "G-0412-2")
    assert r.status_code == 201, r.text
    apv2 = r.json()
    assert apv2["granted_limit"] == 55
    assert apv2["based_on_today_usage"] == 30

    # 确认第二场
    r = client.post("/approvals/confirm", json={"approval_no": apv2["approval_no"]})
    assert r.status_code == 200
    assert r.json()["approval"]["status"] == "confirmed"


def test_same_day_zero_capacity_rejected(client, setup_data):
    pid = setup_data["pitcher"]["id"]
    # 直接报 85 球，当天再领证应被拒
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 85,
              "pitch_count_high": 85, "verified": True},
    )
    r = _issue(client, pid, "G-0412-2")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "APPROVAL_NOT_ELIGIBLE"
    assert "无可投余量" in r.json()["error"]["message"]


# ---------- 待核球数：两种模式 ----------


def test_pending_worst_case_and_then_verify(client, setup_data):
    pid = setup_data["pitcher"]["id"]
    # 第一场只报上下限 28-40，未核清
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 28,
              "pitch_count_high": 40, "verified": False},
    )
    # wait_clear：拒发
    r = _issue(client, pid, "G-0412-2", mode="wait_clear")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "PENDING_PITCH_COUNTS"

    # worst_case：按 high=40 保守给 45 球
    r = _issue(client, pid, "G-0412-2", mode="worst_case")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["granted_limit"] == 45
    assert body["worst_case"] is True
    assert body["pending_margin"] == 12

    # 核清为 30 球后确认：余量 55，复核通过
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 30,
              "pitch_count_high": 30, "verified": True, "correction_reason": "技术台核清"},
    )
    r = client.post("/approvals/confirm", json={"approval_no": body["approval_no"]})
    assert r.status_code == 200
    assert r.json()["approval"]["status"] == "confirmed"


# ---------- 更正后许可失效（复核作废） ----------


def test_correction_makes_approval_void_at_confirm(client, setup_data):
    pid = setup_data["pitcher"]["id"]
    # 第一场核清 30 球
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 30,
              "pitch_count_high": 30, "verified": True},
    )
    # 第二场发证，余量 55
    r = _issue(client, pid, "G-0412-2")
    apv = r.json()
    assert apv["granted_limit"] == 55

    # 第一场更正为 80 球（留痕），同日只剩 5 球 -> 发证口径已失效
    r = client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 80,
              "pitch_count_high": 80, "verified": True, "correction_reason": "漏记补登"},
    )
    assert r.status_code == 201
    report = r.json()
    assert len(report["corrections"]) == 1
    assert report["corrections"][0]["old_low"] == 30
    assert report["corrections"][0]["new_low"] == 80

    # 确认时按最新计数复核 -> 作废并解除占用
    r = client.post("/approvals/confirm", json={"approval_no": apv["approval_no"]})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "APPROVAL_VOIDED_AT_CONFIRM"
    dead = client.get(f"/approvals/{apv['approval_no']}").json()
    assert dead["status"] == "voided"
    assert dead["void_reason"]

    # 解除占用后可以重新领证（新口径只剩 5 球）
    r = _issue(client, pid, "G-0412-2")
    assert r.status_code == 201
    assert r.json()["granted_limit"] == 5


# ---------- 休息分档：整日计算 ----------


def test_rest_tiers_full_days(client, setup_data):
    pid = setup_data["pitcher"]["id"]
    # 4/12 投 40 球 -> 需休 1 天；4/13 只有 0 个完整休息日，应拒
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 40,
              "pitch_count_high": 40, "verified": True},
    )
    r = client.post("/approvals/evaluate", json={"pitcher_id": pid, "game_no": "G-0413-1"})
    assert r.status_code == 200
    ev = r.json()
    assert ev["rest_satisfied"] is False
    assert ev["rest_checks"][0]["required_rest_days"] == 1
    assert ev["rest_checks"][0]["rest_days_available"] == 0
    r = _issue(client, pid, "G-0413-1")
    assert r.status_code == 422

    # 4/14 有 1 个完整休息日，满足；新建 4/14 比赛
    client.post("/games", json={"game_no": "G-0414-1", "game_date": "2026-04-14"})
    r = _issue(client, pid, "G-0414-1")
    assert r.status_code == 201, r.text

    # 35 球档休息 0 天，次日可直接投
    client.post("/games", json={"game_no": "G-0415-1", "game_date": "2026-04-15"})
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0414-1", "pitch_count_low": 35,
              "pitch_count_high": 35, "verified": True},
    )
    r = _issue(client, pid, "G-0415-1")
    assert r.status_code == 201


def test_rest_tier_change_via_correction_blocks_next_day(client, setup_data):
    pid = setup_data["pitcher"]["id"]
    # 报 35 球（休 0 天），次日发证成功
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 35,
              "pitch_count_high": 35, "verified": True},
    )
    r = _issue(client, pid, "G-0413-1")
    assert r.status_code == 201
    apv = r.json()

    # 更正为 60 球 -> 需休 2 天，次日复核作废
    client.post(
        "/reports",
        json={"pitcher_id": pid, "game_no": "G-0412-1", "pitch_count_low": 60,
              "pitch_count_high": 60, "verified": True, "correction_reason": "录像复核"},
    )
    r = client.post("/approvals/confirm", json={"approval_no": apv["approval_no"]})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "APPROVAL_VOIDED_AT_CONFIRM"


# ---------- 人工作废与设置校验 ----------


def test_manual_void_releases_hold(client, setup_data):
    pid = setup_data["pitcher"]["id"]
    apv = _issue(client, pid, "G-0412-1").json()
    r = client.post("/approvals/void", json={"approval_no": apv["approval_no"], "reason": "教练改派"})
    assert r.status_code == 200
    assert r.json()["status"] == "voided"
    # 占用解除，可再领
    assert _issue(client, pid, "G-0412-1").status_code == 201


def test_settings_validation(client):
    # 分档不连续 -> 422
    r = client.put(
        "/settings",
        json={
            "daily_pitch_limit": 70,
            "rest_tiers": [
                {"min_pitches": 1, "max_pitches": 20, "rest_days": 0},
                {"min_pitches": 30, "max_pitches": None, "rest_days": 2},
            ],
        },
    )
    assert r.status_code == 422

    # 合法整体替换
    r = client.put(
        "/settings",
        json={
            "daily_pitch_limit": 70,
            "rest_tiers": [
                {"min_pitches": 1, "max_pitches": 20, "rest_days": 0},
                {"min_pitches": 20, "max_pitches": None, "rest_days": 2},
            ],
        },
    )
    assert r.status_code == 200
    assert r.json()["daily_pitch_limit"] == 70
    assert len(r.json()["rest_tiers"]) == 2
