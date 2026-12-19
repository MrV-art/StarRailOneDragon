import io, sys, os, shutil, json
for s in (sys.stdout, sys.stderr):
    try: s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
R = r"D:\_GAME_MiHoYo_StarRail_OneDragon"
src_dir = os.path.join(R, "tests", "data")
dst_dir = os.path.join(R, "tests", "data", "weekly_text", "frames"); os.makedirs(dst_dir, exist_ok=True)
set_dir = os.path.join(R, "tests", "data", "sets", "weekly_text"); os.makedirs(set_dir, exist_ok=True)
names = {
    "panel": ["du_weekly_reward_panel.png", "du_weekly_reward_claimed.png",
              "weekly_claim/weekly_panel_all_unclaimed.png", "weekly_claim/weekly_panel_all_claimed.png",
              "weekly_claim/weekly_panel_partial_1718.png"],
}
# copy 8 frames with ascii-ish names
srcs = ["du_weekly_reward_panel.png", "du_weekly_reward_claimed.png", "du_weekly_claim_items.png",
        "du_weekly_home_capped.png", "du_home_weekly_capped.png",
        "weekly_claim/weekly_panel_all_unclaimed.png", "weekly_claim/weekly_panel_all_claimed.png",
        "weekly_claim/weekly_panel_partial_1718.png"]
truths = {
 "du_weekly_reward_panel.png": ("weekly_panel", True),
 "du_weekly_reward_claimed.png": ("weekly_panel", False),
 "du_weekly_claim_items.png": ("weekly_claim_popup", False),
 "du_weekly_home_capped.png": ("none", False),
 "du_home_weekly_capped.png": ("none", False),
 "weekly_claim/weekly_panel_all_unclaimed.png": ("weekly_panel", True),
 "weekly_claim/weekly_panel_all_claimed.png": ("weekly_panel", False),
 "weekly_claim/weekly_panel_partial_1718.png": ("weekly_panel", True),
}
# 已知真值（上面的 OCR 扫描结果）：
panel_frames = {"du_weekly_reward_panel.png", "du_weekly_reward_claimed.png",
                "weekly_claim/weekly_panel_all_unclaimed.png", "weekly_claim/weekly_panel_all_claimed.png",
                "weekly_claim/weekly_panel_partial_1718.png"}
btn_frames = {"du_weekly_reward_panel.png", "weekly_claim/weekly_panel_all_unclaimed.png",
              "weekly_claim/weekly_panel_partial_1718.png"}
popup_frames = {"du_weekly_claim_items.png"}
files = []
for s_ in srcs:
    src = os.path.join(src_dir, s_)
    dst = os.path.join(dst_dir, s_.replace("/", "__"))
    shutil.copyfile(src, dst)
    files.append((s_, "tests/data/weekly_text/frames/" + os.path.basename(dst)))
def write_samples(key, truth_set, truth_name):
    samples = []
    for s_, rel in files:
        samples.append({"file": rel, "truth": truth_name if s_ in truth_set else "none"})
    io.open(os.path.join(set_dir, "samples_%s.json" % key), "w", encoding="utf-8").write(
        json.dumps({"samples": samples}, ensure_ascii=False, indent=1) + "\n")
    return samples
for key, tset, tname in (("panel", panel_frames, "weekly_panel"),
                         ("btn", btn_frames, "weekly_claim_btn"),
                         ("popup", popup_frames, "weekly_claim_popup")):
    write_samples(key, tset, tname)
    spec = {"name": tname, "kind": "detector", "detector": tname, "threshold": 0.5,
            "note": "周奖励文字判据（委托 weekly_claim.%s；OCR 行 → 文本判据）" %
                    ("is_reward_panel" if key == "panel" else ("has_claim_button" if key == "btn" else "is_claim_popup"))}
    io.open(os.path.join(set_dir, "%s.set.json" % tname), "w", encoding="utf-8").write(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
print("weekly_text written: frames", len(files))
