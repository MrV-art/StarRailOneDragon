"""由 session 目录生成**自包含**回放页（``replay.html``）。

为什么自包含：作者大部分时间不在电脑前，回放页要能直接双击打开、也要能在手机上看，
所以不引任何 CDN、不发任何外部请求；帧用相对路径引用本地 jpg。

功能（对齐 M0 验收）：
* 时间轴拖动 / 播放 / 上一帧下一帧 / 键盘 ←→、空格；
* **画框**：把 ``detect`` 事件里的 ``boxes`` 叠在当前帧上（识别结果可视化）；
* **帧间 diff**：一键切"与上一帧差分"视图（找瞬时变化，专治"门闪一下就丢"）；
* **事件列表**：点任意事件跳到对应帧；带时间戳与类型徽标；
* 顶部显示 session 元信息与统计（帧数/事件数/时长/备注）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional


def _load(session_dir: Path) -> tuple[dict, list[dict]]:
    meta_path = session_dir / "meta.json"
    events_path = session_dir / "events.jsonl"
    meta = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:                        # noqa: BLE001
            meta = {}
    events: list[dict] = []
    if events_path.is_file():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except Exception:                    # noqa: BLE001
                continue
    return meta, events


def _safe_json(obj) -> str:
    """内联进 <script> 的 JSON：避免 </script> 提前闭合。"""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>回放 · __TITLE__</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; background: #111318; color: #e6e8ee;
         font: 14px/1.5 -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; }
  header { padding: 10px 14px; border-bottom: 1px solid #262a33; display: flex;
           gap: 14px; align-items: baseline; flex-wrap: wrap; }
  header h1 { font-size: 15px; margin: 0; font-weight: 600; }
  header .dim { color: #8b93a5; font-size: 12px; }
  main { display: flex; gap: 12px; padding: 12px; align-items: flex-start; }
  #stage { flex: 1 1 auto; min-width: 320px; }
  #wrap { position: relative; background: #000; border-radius: 8px; overflow: hidden; }
  canvas { display: block; width: 100%; height: auto; }
  #controls { display: flex; gap: 8px; align-items: center; margin-top: 8px; flex-wrap: wrap; }
  button { background: #1e2330; color: #e6e8ee; border: 1px solid #2f3542;
           border-radius: 6px; padding: 6px 12px; cursor: pointer; font-size: 13px; }
  button:hover { background: #28303f; }
  button.on { background: #2f6feb; border-color: #2f6feb; }
  input[type=range] { flex: 1 1 220px; }
  #badge { font-variant-numeric: tabular-nums; color: #8b93a5; font-size: 12px; }
  aside { flex: 0 0 340px; max-height: calc(100vh - 110px); overflow: auto;
          border: 1px solid #262a33; border-radius: 8px; }
  aside h2 { font-size: 13px; margin: 0; padding: 8px 10px; position: sticky; top: 0;
             background: #171a21; border-bottom: 1px solid #262a33; }
  .ev { padding: 6px 10px; border-bottom: 1px solid #1c2029; cursor: pointer;
        display: flex; gap: 8px; align-items: baseline; }
  .ev:hover { background: #1b1f28; }
  .ev.active { background: #23304a; }
  .ev .t { color: #6f7787; font-variant-numeric: tabular-nums; font-size: 11px; min-width: 52px; }
  .ev .k { font-size: 10px; padding: 1px 6px; border-radius: 999px;
           background: #262a33; color: #9aa3b5; text-transform: uppercase; }
  .ev .k.action { background: #3a2b12; color: #f0b429; }
  .ev .k.detect { background: #12323a; color: #4fd1c5; }
  .ev .k.state  { background: #2b1e3a; color: #b794f4; }
  .ev .k.snapshot { background: #3a1620; color: #fc8181; }
  .ev .d { flex: 1 1 auto; word-break: break-word; color: #c7ccd8; }
  @media (max-width: 900px) { main { flex-direction: column; } aside { flex: 1 1 auto; width: 100%; } }
</style>
</head>
<body>
<header>
  <h1>回放 · __TITLE__</h1>
  <span class="dim" id="meta"></span>
</header>
<main>
  <section id="stage">
    <div id="wrap"><canvas id="cv" width="1920" height="1080"></canvas></div>
    <div id="controls">
      <button id="prev">◀</button>
      <button id="play">▶ 播放</button>
      <button id="next">▶</button>
      <button id="diff">差分</button>
      <button id="boxes" class="on">画框</button>
      <input type="range" id="seek" min="0" max="0" value="0">
      <span id="badge"></span>
    </div>
  </section>
  <aside>
    <h2>事件（点一条跳到对应帧）</h2>
    <div id="evlist"></div>
  </aside>
</main>
<script>
const META = __META__;
const FRAMES = __FRAMES__;
const EVENTS = __EVENTS__;

const cv = document.getElementById('cv');
const ctx = cv.getContext('2d', { willReadFrequently: true });
const seek = document.getElementById('seek');
const badge = document.getElementById('badge');
const evlist = document.getElementById('evlist');
const btnDiff = document.getElementById('diff');
const btnBoxes = document.getElementById('boxes');

let cur = 0, showDiff = false, showBoxes = true, playing = false, timer = null;
const imgCache = new Map();

function metaText() {
  const m = META || {};
  const parts = [];
  parts.push(`${FRAMES.length} 帧`);
  parts.push(`${EVENTS.length} 事件`);
  if (m.started_at) parts.push(m.started_at);
  if (m.duration_s != null) parts.push(`${m.duration_s}s`);
  if (m.extra && m.extra.note) parts.push(m.extra.note);
  return parts.join(' · ');
}
document.getElementById('meta').textContent = metaText();
if (FRAMES.length) { seek.max = String(FRAMES.length - 1); }

function label(ev) {
  const d = ev.data || {};
  if (ev.kind === 'action') return `${d.key || d.what || ''} ${d.phase || ''} ${d.why ? '· ' + d.why : ''}`;
  if (ev.kind === 'state') return `${d.name || ''} ${d.why ? '· ' + d.why : ''}`;
  if (ev.kind === 'detect') return `${d.name || ''} ${d.verdict != null ? d.verdict : ''} ${d.note || ''}`;
  if (ev.kind === 'snapshot') return d.reason || '';
  if (ev.kind === 'note') return d.text || JSON.stringify(d);
  if (ev.kind === 'frame') return d.file || '';
  return JSON.stringify(d);
}

function renderEvents() {
  const frag = document.createDocumentFragment();
  EVENTS.forEach((ev, i) => {
    const row = document.createElement('div');
    row.className = 'ev'; row.dataset.i = String(i);
    const t = document.createElement('span');
    t.className = 't'; t.textContent = (ev.rel != null ? ev.rel.toFixed(2) : '') + 's';
    const k = document.createElement('span');
    k.className = 'k ' + (ev.kind || ''); k.textContent = ev.kind || '';
    const d = document.createElement('span');
    d.className = 'd'; d.textContent = label(ev);
    row.append(t, k, d);
    row.onclick = () => { jumpToEvent(i); };
    frag.appendChild(row);
  });
  evlist.appendChild(frag);
}

function jumpToEvent(i) {
  const ev = EVENTS[i];
  if (!ev) return;
  let idx = 0;
  if (ev.frame != null && ev.frame >= 0) {
    idx = Math.min(FRAMES.length - 1, ev.frame);
  } else if (ev.rel != null) {
    idx = nearestFrameByRel(ev.rel);
  }
  setFrame(idx, true);
  document.querySelectorAll('.ev').forEach(el => el.classList.remove('active'));
  const el = document.querySelector(`.ev[data-i="${i}"]`);
  if (el) { el.classList.add('active'); el.scrollIntoView({ block: 'nearest' }); }
}

function nearestFrameByRel(rel) {
  let best = 0, bestD = Infinity;
  FRAMES.forEach((f, i) => { const d = Math.abs((f.rel || 0) - rel); if (d < bestD) { bestD = d; best = i; } });
  return best;
}

function loadImage(idx) {
  const f = FRAMES[idx];
  if (!f) return null;
  if (imgCache.has(f.file)) return imgCache.get(f.file);
  const im = new Image();
  im.src = f.file;
  imgCache.set(f.file, im);
  return im;
}

function drawDiff(a, b) {
  // 用 globalCompositeOperation=difference 做像素差分
  ctx.globalCompositeOperation = 'source-over';
  ctx.drawImage(a, 0, 0, cv.width, cv.height);
  ctx.globalCompositeOperation = 'difference';
  ctx.drawImage(b, 0, 0, cv.width, cv.height);
  ctx.globalCompositeOperation = 'source-over';
}

function drawBoxes(idx) {
  if (!showBoxes) return;
  const cur0 = FRAMES[idx];
  EVENTS.forEach(ev => {
    if (ev.kind !== 'detect') return;
    const d = ev.data || {};
    if (!d.boxes) return;
    // 只画"与当前帧最接近"的那条 detect 事件
    if (ev.frame != null) { if (ev.frame !== idx) return; }
    else if (cur0 && Math.abs((ev.rel || 0) - (cur0.rel || 0)) > 0.8) return;
    ctx.lineWidth = 4;
    ctx.strokeStyle = d.ok === false ? '#fc8181' : '#48bb78';
    ctx.font = '20px sans-serif';
    ctx.fillStyle = ctx.strokeStyle;
    d.boxes.forEach((b, n) => {
      const [x1, y1, x2, y2] = b;
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
      const txt = `${d.name || 'det'}${d.scores && d.scores[n] != null ? ' ' + Number(d.scores[n]).toFixed(2) : ''}`;
      ctx.fillText(txt, x1 + 4, Math.max(20, y1 - 6));
    });
  });
}

function setFrame(idx, force) {
  if (!FRAMES.length) return;
  idx = Math.max(0, Math.min(FRAMES.length - 1, idx));
  if (!force && idx === cur) return;
  cur = idx;
  seek.value = String(idx);
  const f = FRAMES[idx];
  const im = loadImage(idx);
  const paint = () => {
    ctx.clearRect(0, 0, cv.width, cv.height);
    if (showDiff && idx > 0) {
      const prev = loadImage(idx - 1);
      if (prev) { drawDiff(prev, im); }
      else { ctx.drawImage(im, 0, 0, cv.width, cv.height); }
    } else {
      ctx.drawImage(im, 0, 0, cv.width, cv.height);
    }
    drawBoxes(idx);
    badge.textContent = `帧 ${idx + 1}/${FRAMES.length} · ${(f.rel || 0).toFixed(2)}s` +
      (f.meta && f.meta.snapshot ? ' · 快照:' + f.meta.snapshot : '');
  };
  if (im.complete && im.naturalWidth) paint();
  else { im.onload = paint; im.onerror = () => { badge.textContent = '帧加载失败: ' + f.file; }; }
}

document.getElementById('prev').onclick = () => setFrame(cur - 1);
document.getElementById('next').onclick = () => setFrame(cur + 1);
seek.oninput = (e) => setFrame(Number(e.target.value), true);
btnDiff.onclick = () => { showDiff = !showDiff; btnDiff.classList.toggle('on', showDiff); setFrame(cur, true); };
btnBoxes.onclick = () => { showBoxes = !showBoxes; btnBoxes.classList.toggle('on', showBoxes); setFrame(cur, true); };
document.getElementById('play').onclick = (e) => {
  playing = !playing;
  e.target.textContent = playing ? '❚❚ 暂停' : '▶ 播放';
  if (playing) {
    timer = setInterval(() => {
      if (cur >= FRAMES.length - 1) { setFrame(0, true); } else { setFrame(cur + 1); }
    }, 180);
  } else { clearInterval(timer); }
};
window.addEventListener('keydown', (e) => {
  if (e.key === 'ArrowLeft') { setFrame(cur - 1); e.preventDefault(); }
  if (e.key === 'ArrowRight') { setFrame(cur + 1); e.preventDefault(); }
  if (e.key === ' ') { document.getElementById('play').click(); e.preventDefault(); }
  if (e.key.toLowerCase() === 'd') { btnDiff.click(); }
});

renderEvents();
if (FRAMES.length) setFrame(0, true);
</script>
</body>
</html>
"""


def build_replay(session_dir: Path | str, out: Optional[Path | str] = None,
                 inline: bool = False, inline_width: int = 1280,
                 inline_quality: int = 80) -> Path:
    """生成 ``replay.html`` 并返回路径。

    :param inline: True 时把帧**内联成 data URI**（缩到 ``inline_width`` 宽）。
        浏览器会拦 ``file://`` 下的子资源请求（实测 Edge 的 agent 配置里
        canvas 画不出来，报"帧加载失败"），内联后双击即看、手机也能看；
        代价是 HTML 变大（12 帧约 1~2 MB）。原始全分辨率帧仍留在 ``frames/``。
    """
    session_dir = Path(session_dir)
    meta, events = _load(session_dir)
    frames = []
    for f in meta.get("frame_files", []) or []:
        frames.append({"file": f})
    # 用 meta 里的 frame_files 顺序 + 事件的 rel 对齐；若 meta 缺文件清单则从目录扫
    if not frames:
        for p in sorted((session_dir / "frames").glob("*.jpg")):
            frames.append({"file": f"frames/{p.name}"})
    # frames 里补 rel（从 frame 事件里取）
    rel_by_idx: dict[int, float] = {}
    for ev in events:
        if ev.get("kind") == "frame" and ev.get("frame") is not None:
            rel_by_idx[int(ev["frame"])] = ev.get("rel", 0.0)
    for i, f in enumerate(frames):
        f["i"] = i
        f["rel"] = rel_by_idx.get(i, 0.0)

    if inline:
        for f in frames:
            src = session_dir / f["file"]
            f["file"] = _data_uri(src, inline_width, inline_quality)

    title = session_dir.name
    html = (_HTML
            .replace("__TITLE__", title)
            .replace("__META__", _safe_json(meta))
            .replace("__FRAMES__", _safe_json(frames))
            .replace("__EVENTS__", _safe_json(events)))
    out_path = Path(out) if out else (session_dir / "replay.html")
    out_path.write_text(html, encoding="utf-8")
    return out_path


def _data_uri(path: Path, width: int, quality: int) -> str:
    """把一帧读进来、缩到 ``width`` 宽、编码成 JPEG data URI（失败则退回相对路径）。"""
    try:
        import base64

        import cv2

        img = cv2.imread(str(path))
        if img is None:
            return str(path.relative_to(path.parents[1])) if path.parents else str(path)
        h, w = img.shape[:2]
        if width and w > width:
            nh = max(1, int(h * width / w))
            img = cv2.resize(img, (width, nh), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        if not ok:
            return str(path)
        b64 = base64.b64encode(buf.tobytes()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"
    except Exception:                        # noqa: BLE001
        return str(path)
