"""Generate the training & goals dashboard from Feishu Bases.

Usage:  python dashboard/build.py
Output: dashboard/index.html  (+ data.json for debugging)
"""
import json
import os
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta

RUN = r"C:/Users/Vanson Statham/AppData/Roaming/npm/node_modules/@larksuite/cli/scripts/run.js"
HERE = os.path.dirname(os.path.abspath(__file__))

TRAIN = ("HEHObJrrGaZkzGsuLqkcO4nTnPc", "tbljBJ1bAn4KFfQY")
DIET = ("BOcdbX7ePa6g70sjUHBc5U2znWh", "tblNAJud7qEGnn99")
HEALTH_BASE = "Xn5pbjfdfaZSIXszj6hcOHqpnQh"
BODY = (HEALTH_BASE, "tbljdBtnThbVlCuW")
ACT = (HEALTH_BASE, "tbldTZ5iBxskugMP")
RINGS = (HEALTH_BASE, "tblLIQp8ZENEpPmZ")

FAT_LINE = 1800
FAT_LINE_TRAIN = 1900
PROTEIN_TARGET = 130

GOALS = {"卧推": 140, "深蹲": 210, "硬拉": 210, "实力举": 70}
PULLUP_TARGET = 20
FAT_TARGET = 15.0
WEIGHT_LO, WEIGHT_HI = 65, 70


def run(args):
    return subprocess.run(
        ["node", RUN] + args + ["--profile", "fitness-coach", "--as", "user"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=0x08000000,
    )


def s(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return ",".join(s(x) for x in v)
    if isinstance(v, dict):
        return v.get("text") or v.get("value") or json.dumps(v, ensure_ascii=False)
    return str(v)


def num(v, default=None):
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def day(v):
    return s(v)[:10]


def fetch(base_token, table_id):
    out = os.path.join(HERE, f"_tmp_{table_id}.ndjson")
    r = run(["base", "+record-list", "--base-token", base_token, "--table-id", table_id,
             "--sort-json", json.dumps([{"field": "日期", "desc": True}], ensure_ascii=False),
             "--limit", "2000", "--format", "ndjson"])
    if r.returncode != 0:
        raise RuntimeError(f"record-list {table_id} failed: {r.stderr[-300:]}")
    mani = json.loads(r.stdout[r.stdout.index("{"):])
    rows = [json.loads(l) for l in open(mani["record_file"], encoding="utf-8") if l.strip()]
    for f in (out, mani["record_file"], mani["record_file"][:-7] + ".manifest.json",
              mani["record_file"] + ".manifest.json"):
        try:
            os.remove(f)
        except OSError:
            pass
    return rows


PART_RULES = [
    ("硬拉", ("硬拉", "DEADLIFT", "DEAD LIFT")),
    ("RDL", ("RDL", "罗马尼亚")),
    ("腿", ("深蹲", "SQUAT", "LEG PRESS", "腿屈伸", "腿弯举", "GLUTE", "臀推", "小腿", "LUNGE", "蹬腿")),
    ("有氧", ("爬楼", "单车", "跑步", "游泳", "ROWING", "椭圆", "快走", "爬坡")),
    ("背", ("引体", "ROW", "划船", "下拉", "LAT PULL", "PULLDOWN", "PULL UP", "PULLUP", "PULL-UP", "高位下拉")),
    ("胸", ("卧推", "BENCH", "CHEST", "INCLINE", "PEC", "蝴蝶", "夹胸", "飞鸟", "FLY", "FLIGHT", "俯卧撑")),
    ("肩", ("实力举", "侧平举", "面拉", "LATERAL", "DELTOID", "SHOULDER", "肩推", "推举")),
]


def part_of(name):
    n = (name or "").upper()
    for part, keys in PART_RULES:
        if any(k in n for k in keys):
            return part
    return "其他"


# 主项 = 每次训练开场的大项，精确匹配（避免 HACK SQUAT / 窄距卧推 等变式误判）
MAIN_LIFTS = {"深蹲", "卧推", "硬拉", "实力举", "引体向上",
              "SQUAT", "BENCH", "BENCH PRESS", "DEADLIFT", "DEAD LIFT",
              "OHP", "OVERHEAD PRESS", "STRICT PRESS", "PULL-UP", "PULLUP", "PULL UP"}


def is_main(name):
    return (name or "").strip().upper() in MAIN_LIFTS


def main():
    today = date.today()
    tr_rows = fetch(*TRAIN)
    diet_rows = fetch(*DIET)
    body_rows = fetch(*BODY)
    act_rows = fetch(*ACT)
    ring_rows = fetch(*RINGS)

    # ---------- training ----------
    lifts = defaultdict(list)
    pullups = []  # (date, reps) — bodyweight, so scored by reps instead of e1RM
    by_date = defaultdict(lambda: {"sets": 0, "volume": 0.0, "items": defaultdict(list),
                                  "parts": set(), "partVol": defaultdict(float)})
    for x in tr_rows:
        d = day(x.get("日期"))
        name = s(x.get("动作")).strip()
        w = num(x.get("实际重量"), 0) or 0
        reps = num(x.get("次数"), 0) or 0
        vol = num(x.get("容量"), 0) or 0
        if not d or not name:
            continue
        item = by_date[d]
        part = part_of(name)
        if part != "有氧":
            item["sets"] += 1
        item["volume"] += vol
        item["parts"].add(part)
        item["partVol"][part] += vol
        item["items"][name].append((s(x.get("时间")), w, reps))

        if w > 0 and reps > 0:
            e1rm = w * (1 + reps / 30)
            lifts[name].append((d, w, reps, e1rm))
        if "引体" in name and reps > 0:
            pullups.append((d, reps))

    def e1rm_at(rows):
        return max(rows, key=lambda t: t[3])

    def lift_stats(name):
        """Latest session's best set + all-time best set."""
        rows = lifts.get(name, [])
        if not rows:
            return None
        latest_date = max(r[0] for r in rows)
        latest = e1rm_at([r for r in rows if r[0] == latest_date])
        best = e1rm_at(rows)
        return latest, best

    goals = []
    for lift, target in GOALS.items():
        st = lift_stats(lift)
        if st is None:
            goals.append({"name": lift, "current": "无记录", "target": f"{target}kg", "pct": 0, "cls": "warn"})
            continue
        latest, best = st
        _, w, reps, e = latest
        note = f"最近 {latest[0][5:]}｜历史最佳 {best[3]:.0f}kg ({best[0][5:]})"
        if best[0][:7] != latest[0][:7]:
            note = f"最近 {latest[0][5:]} {w:.0f}×{reps:.0f}｜历史最佳 {best[3]:.0f}kg"
        goals.append({
            "name": lift,
            "current": f"e1RM {e:.0f}kg ({w:.0f}×{reps:.0f})",
            "target": f"{target}kg",
            "pct": e / target * 100,
            "cls": "warn" if e / target < 0.6 else "",
            "note": note,
        })

    if pullups:
        latest_date = max(p[0] for p in pullups)
        latest_reps = max(r for d, r in pullups if d == latest_date)
        best_reps = max(r for _, r in pullups)
        pct = latest_reps / PULLUP_TARGET * 100
        goals.append({
            "name": "引体向上", "current": f"{latest_reps:.0f} 次", "target": f"{PULLUP_TARGET} 次",
            "pct": pct, "cls": "warn" if pct < 60 else "",
            "note": f"最近 {latest_date[5:]}｜历史最佳 {best_reps:.0f} 次",
        })

    # body fat / weight goals
    body_sorted = sorted([r for r in body_rows if day(r.get("日期"))], key=lambda r: day(r.get("日期")))
    bf_now = wt_now = None
    if body_sorted:
        last = body_sorted[-1]
        bf_now = num(last.get("体脂率"))
        wt_now = num(last.get("体重"))
        last_body_date = day(last.get("日期"))
    # baseline = first reading on/after the goal plan start (2026-08-01)
    plan_start = "2026-08-01"
    base_rows = [r for r in body_sorted if day(r.get("日期")) >= plan_start] or body_sorted
    base_bf = num(base_rows[0].get("体脂率")) if base_rows else None
    base_wt = num(base_rows[0].get("体重")) if base_rows else None
    if bf_now:
        pct = ((base_bf - bf_now) / (base_bf - FAT_TARGET) * 100) if base_bf and base_bf > FAT_TARGET else 100
        delta = bf_now - base_bf if base_bf else 0
        goals.append({"name": "体脂率", "current": f"{bf_now:.1f}%", "target": f"{FAT_TARGET:.0f}%",
                      "pct": max(0, pct), "cls": "warn" if pct < 30 else "",
                      "note": (f"起点 {base_bf:.1f}%，已{'上升' if delta>0 else '下降'} {abs(delta):.1f} 个点"
                               if base_bf else f"还差 {max(0, bf_now - FAT_TARGET):.1f} 个点")})
    if wt_now:
        if wt_now <= WEIGHT_HI:
            pct = 100
        elif base_wt and base_wt > WEIGHT_HI:
            pct = max(0, min(99, (base_wt - wt_now) / (base_wt - WEIGHT_HI) * 100))
        else:
            pct = 0
        goals.append({"name": "体重", "current": f"{wt_now:.1f}kg", "target": f"{WEIGHT_LO}-{WEIGHT_HI}kg",
                      "pct": pct, "cls": "" if wt_now <= WEIGHT_HI else "warn",
                      "note": f"距 {WEIGHT_LO}kg 还差 {max(0, wt_now - WEIGHT_LO):.1f}kg"})

    # ---------- gaps ----------
    last_seen = defaultdict(str)
    for d, item in by_date.items():
        for p in item["parts"]:
            if d > last_seen[p]:
                last_seen[p] = d

    LIFTS = {
        "卧推": ("卧推", "BENCH"),
        "深蹲": ("深蹲", "SQUAT"),
        "硬拉": ("硬拉", "DEADLIFT", "DEAD LIFT"),
        "实力举": ("实力举",),
        "引体向上": ("引体",),
    }
    lift_last = defaultdict(str)
    for x in tr_rows:
        d = day(x.get("日期"))
        name = (s(x.get("动作")) or "").upper()
        if not d or not name:
            continue
        for k, keys in LIFTS.items():
            if any(q in name for q in keys) and d > lift_last[k]:
                lift_last[k] = d

    def gap(name, last):
        days = (today - datetime.strptime(last, "%Y-%m-%d").date()).days if last else None
        return {"name": name, "days": days, "last": last}

    gap_groups = [
        {"title": "分化训练", "items": [gap(p, last_seen.get(p)) for p in ["胸", "背", "肩", "腿", "有氧"]]},
        {"title": "三大项", "items": [gap(p, lift_last.get(p)) for p in ["卧推", "深蹲", "硬拉"]]},
        {"title": "专项", "items": [gap(p, lift_last.get(p)) for p in ["实力举", "引体向上"]]},
    ]

    # ---------- diet / health by date ----------
    diet_by_date = defaultdict(lambda: {"kcal": 0.0, "protein": 0.0, "items": []})
    for x in diet_rows:
        d = day(x.get("日期"))
        if not d:
            continue
        rec = diet_by_date[d]
        k = num(x.get("教练估算·热量(kcal)"), 0) or 0
        p = num(x.get("教练估算·蛋白质(g)"), 0) or 0
        rec["kcal"] += k
        rec["protein"] += p
        rec["items"].append({"time": s(x.get("餐点")), "food": s(x.get("食物")), "kcal": k, "protein": p})

    act_by_date = {}
    for x in act_rows:
        d = day(x.get("日期"))
        if d:
            act_by_date[d] = x
    ring_by_date = {}
    for x in ring_rows:
        d = day(x.get("日期"))
        if d:
            ring_by_date[d] = x

    last_health_date = max(act_by_date) if act_by_date else None
    health = act_by_date.get(today.isoformat()) or (act_by_date.get(last_health_date) if last_health_date else None) or {}
    hdate = day(health.get("日期")) if health else None

    # ---------- today ----------
    td = today.isoformat()

    def sleep_morning(d):
        """Hours of the night that ended on the morning of d (health-sync 按醒来日归集)."""
        return num((act_by_date.get(d) or {}).get("睡眠时长")) or 0

    td_tr = by_date.get(td, {"sets": 0, "volume": 0.0, "items": {}, "parts": set(), "partVol": {}})
    # after midnight there is no session yet — show the latest strength day instead of "休息日"
    strength_days = [d for d, v in by_date.items() if v["sets"] > 0]
    tr_date = td if td_tr["sets"] else (max(strength_days) if strength_days else td)
    if tr_date != td:
        td_tr = by_date[tr_date]
    td_diet = diet_by_date.get(td, {"kcal": 0.0, "protein": 0.0, "items": []})
    def wnum(w):
        return f"{w:g}"

    def set_label(w, r):
        return (f"自重×{r:g}" if w == 0 else f"{wnum(w)}×{r:g}")

    def seq_of(pairs):
        """Collapse a lift's sets into one display string (15/12/10, or 57×5/5/5/5 + 59×4)."""
        if not pairs:
            return ""
        if len({p[1] for p in pairs}) == 1:
            w0 = pairs[0][1]
            reps = "/".join(f"{p[2]:g}" for p in pairs)
            return f"自重×{reps}" if w0 == 0 else f"{wnum(w0)}×{reps}"
        runs = []
        for _, w, r in pairs:
            if runs and runs[-1][0] == w:
                runs[-1][1].append(r)
            else:
                runs.append((w, [r]))
        shown = runs[:3]
        txt = " + ".join((f"自重×{('/'.join(f'{r:g}' for r in rs))}" if w == 0
                          else f"{wnum(w)}×{'/'.join(f'{r:g}' for r in rs)}")
                         for w, rs in shown)
        return txt + (" + …" if len(runs) > 3 else "")

    def lift_list(item):
        """Lifts in the order they were actually performed (by first set timestamp)."""
        rows = []
        for n, p in item["items"].items():
            p = sorted(p, key=lambda z: z[0] or "9999")
            rows.append(((p[0][0] or "9999"),
                         {"name": n, "sets": seq_of(p),
                          "volume": round(sum(w * r for _, w, r in p))}))
        rows.sort(key=lambda z: z[0])
        return [r[1] for r in rows]

    items = [i for i in lift_list(td_tr) if is_main(i["name"])]

    trained_today = by_date.get(td, {}).get("sets", 0) > 0
    today_summary = {
        "training": {
            "label": "训练" if tr_date == td else f"最近训练 {tr_date[5:]}",
            "date": tr_date,
            "sets": td_tr["sets"], "volume": td_tr["volume"],
            "parts": (" / ".join(p for p, _ in sorted(td_tr["partVol"].items(), key=lambda kv: -kv[1]))
                      if td_tr["parts"] else "休息日"),
            "items": items,
        },
        "diet": {"kcal": td_diet["kcal"], "protein": td_diet["protein"],
                 "line": FAT_LINE_TRAIN if trained_today else FAT_LINE,
                 "protein_target": PROTEIN_TARGET},
        "health": {
            "sleep": sleep_morning(td) or None,
            "steps": num(health.get("步数")),
            "active": num(health.get("活动能量")),
            "date": hdate,
        },
    }

    # ---------- 14-day series ----------
    series = []
    for i in range(13, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        series.append({
            "date": d,
            "volume": round(by_date.get(d, {"volume": 0})["volume"]),
            "kcal": round(diet_by_date.get(d, {"kcal": 0})["kcal"]),
            "protein": round(diet_by_date.get(d, {"protein": 0})["protein"]),
            "sleep": round(sleep_morning(d), 2),
        })

    # ---------- training calendar (last ~7 months) ----------
    cal_from = (today - timedelta(days=210)).isoformat()
    calendar = {}
    for d, item in by_date.items():
        if d < cal_from or not item["items"]:
            continue
        calendar[d] = {
            "parts": [p for p, _ in sorted(item["partVol"].items(), key=lambda kv: -kv[1])],
            "sets": item["sets"],
            "volume": round(item["volume"]),
            "items": lift_list(item),
        }

    # ---------- recent sessions ----------
    def main_summary(item):
        """主项 = 该次训练的主项动作（按首次做的时间排序），辅助项不显示。"""
        found = []
        for n, p in item["items"].items():
            if not is_main(n):
                continue
            p = sorted(p, key=lambda z: z[0] or "9999")
            best = max(p, key=lambda z: (z[1] * (1 + z[2] / 30)) if z[1] else z[2] * 10)
            found.append((p[0][0] or "9999", n, best))
        found.sort(key=lambda z: z[0])
        return " + ".join(f"{n} {set_label(b[1], b[2])}" for _, n, b in found) or "—"

    sessions = []
    for d in sorted(by_date, reverse=True)[:6]:
        item = by_date[d]
        sessions.append({"date": d, "parts": " / ".join(sorted(item["parts"])),
                         "sets": item["sets"], "volume": round(item["volume"]),
                         "top": main_summary(item)})

    status = {}
    status_path = os.path.join(HERE, "status.json")
    if os.path.exists(status_path):
        with open(status_path, encoding="utf-8") as f:
            status = json.load(f)

    data = {
        "today": td,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": status,
        "phase": "减脂期 · 目标体脂 15%",
        "goals": goals,
        "gapGroups": gap_groups,
        "todaySummary": today_summary,
        "series": series,
        "sessions": sessions,
        "calendar": calendar,
        "lastHealthDate": hdate,
        "rings": {
            "active": num((ring_by_date.get(hdate) or {}).get("活动能量")),
            "active_goal": num((ring_by_date.get(hdate) or {}).get("活动目标")),
            "move": num((ring_by_date.get(hdate) or {}).get("运动分钟")),
            "move_goal": num((ring_by_date.get(hdate) or {}).get("运动目标")),
            "stand": num((ring_by_date.get(hdate) or {}).get("站立小时")),
            "stand_goal": num((ring_by_date.get(hdate) or {}).get("站立目标")),
        },
    }

    with open(os.path.join(HERE, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    tpl = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    html = tpl.replace("__DATA_JSON__", json.dumps(data, ensure_ascii=False))
    with open(os.path.join(HERE, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)

    print(f"ok: index.html written | today={td} | training {td_tr['sets']} sets "
          f"{td_tr['volume']:.0f}kg | diet {td_diet['kcal']:.0f}/{td_diet['protein']:.0f}g")


if __name__ == "__main__":
    sys.exit(main())
