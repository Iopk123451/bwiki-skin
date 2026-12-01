"""Measure real-world CSS usage of the bundled (third-party) stylesheets.

For every stylesheet the skin loads, walk the CSSOM, test each style rule's
selector against the live DOM of several page types, and report:
  - rule usage ratio   (rules matching >=1 element / total style rules)
  - byte usage ratio   (bytes of used rules / total bytes)
  - element coverage   (unique elements matched by that file / all elements)
  - base64 asset usage (how many data: URI rules actually hit)
"""
import json
import sys
import time

from cdp import Cdp, DESKTOP_UA

BASE = "https://opk-test.infinityfree.me/"

JS = r"""
(function(){
  var out = {url: location.href, title: document.title,
             totalEls: document.querySelectorAll('*').length, sheets: {}};
  function sanitize(sel){
    return sel
      .replace(/::[a-zA-Z-]+(\([^)]*\))?/g, '')
      .replace(/:(before|after|first-line|first-letter)\b/gi, '')
      .trim();
  }
  function key(href){
    var m = href.match(/\/([^\/]+\.css)/);
    if (m) return m[1];
    if (!href) return 'inline-style';
    if (href.indexOf('load.php') > -1) {
      var mm = href.match(/modules=([^&]+)/);
      return 'load.php:' + (mm ? decodeURIComponent(mm[1]).split('|').slice(0,2).join('+') : '?');
    }
    if (href.indexOf('fonts.googleapis') > -1) return 'google-fonts';
    return href.slice(-70);
  }
  for (var i = 0; i < document.styleSheets.length; i++) {
    var sh = document.styleSheets[i], href = sh.href || '';
    var k = key(href);
    var rec = out.sheets[k] || (out.sheets[k] = {
      total:0, used:0, bad:0, bytes:0, usedBytes:0, hitEls:0,
      dataTotal:0, dataUsed:0, fontFace:0, keyframes:0
    });
    var seen = new Set();
    var rules;
    try { rules = sh.cssRules; } catch(e) { rec.blocked = 1; continue; }
    var walk = function(list){
      for (var j = 0; j < list.length; j++) {
        var r = list[j];
        if (!r) continue;
        if (r.type === 5) { rec.fontFace++; rec.bytes += r.cssText.length; continue; }
        if (r.type === 7) { rec.keyframes++; rec.bytes += r.cssText.length; continue; }
        if (!r.selectorText) { if (r.cssRules) walk(r.cssRules); continue; }
        rec.total++;
        rec.bytes += r.cssText.length;
        var hasData = r.cssText.indexOf('data:image') > -1;
        if (hasData) rec.dataTotal++;
        var sel = sanitize(r.selectorText);
        if (!sel) { rec.bad++; continue; }
        var found;
        try { found = document.querySelectorAll(sel); } catch(e) { rec.bad++; continue; }
        if (found.length) {
          rec.used++;
          rec.usedBytes += r.cssText.length;
          for (var f = 0; f < found.length; f++) seen.add(found[f]);
          if (hasData) rec.dataUsed++;
        }
      }
    };
    try { walk(rules); } catch(e) { rec.err = String(e).slice(0,120); }
    rec.hitEls = seen.size;
  }
  out.glyph = document.querySelectorAll('[class*="glyphicon"]').length;
  out.bili = document.querySelectorAll('[class*="bili"], .nav-head img, .bwiki-celling img').length;
  return JSON.stringify(out);
})()
"""

SAMPLES = [
    ("首页", ""),
    ("正文页", "index.php/1145"),
    ("正文页2", "index.php/114514"),
    ("最近更改", "index.php/Special:RecentChanges"),
    ("所有页面", "index.php/Special:AllPages"),
    ("搜索", "index.php?search=test&fulltext=1"),
    ("编辑页", "index.php?title=1145&action=edit"),
    ("历史", "index.php?title=1145&action=history"),
    ("差异", "index.php?title=1145&diff=cur"),
    ("分类", "index.php/Special:Categories"),
]


def safe_goto(cdp, url, wait=7):
    try:
        cdp.call("Page.navigate", url=url, timeout=25)
    except Exception as exc:
        print("  (navigate timeout: %s)" % type(exc).__name__)
    time.sleep(wait)
    for _ in range(4):
        try:
            st, _e = cdp.js("document.readyState")
        except Exception:
            st = None
        if st in ("interactive", "complete"):
            return True
        time.sleep(2)
    return False


def main():
    cdp = Cdp(port=9731, url=BASE, ua=DESKTOP_UA, width=1360, height=900)
    cdp.start(wait=25)
    try:
        safe_goto(cdp, BASE, wait=9)
        agg, order, per_page = {}, [], []
        for name, suffix in SAMPLES:
            url = BASE + suffix
            safe_goto(cdp, url, wait=7)
            val, err = cdp.evalb64(JS)
            if not val:
                print("!! %-8s 失败 %s" % (name, err))
                continue
            d = json.loads(val)
            if d["totalEls"] < 60:
                print("!! %-8s 页面异常 (els=%d, title=%s, url=%s)" % (
                    name, d["totalEls"], d["title"], d["url"]))
                continue
            row = {"name": name, "url": d["url"], "els": d["totalEls"],
                   "glyph": d["glyph"], "bili": d["bili"], "sheets": {}}
            print("%-8s els=%-5d glyphEls=%-3d sheets=%d" % (
                name, d["totalEls"], d["glyph"], len(d["sheets"])))
            for k, rec in d["sheets"].items():
                a = agg.setdefault(k, {"total": 0, "modes": [], "bytes": 0,
                                       "usedBytes": 0, "dataTotal": 0, "dataUsed": 0,
                                       "maxEls": 0, "pages": 0})
                if k not in order:
                    order.append(k)
                a["total"] = max(a["total"], rec["total"])
                a["bytes"] = max(a["bytes"], rec["bytes"])
                a["usedBytes"] = max(a["usedBytes"], rec["usedBytes"])
                a["dataTotal"] = max(a["dataTotal"], rec["dataTotal"])
                a["dataUsed"] = max(a["dataUsed"], rec["dataUsed"])
                a["pages"] += 1
                a["maxEls"] = max(a["maxEls"], rec["hitEls"])
                a["modes"].append([d["totalEls"], rec["total"], rec["used"],
                                   rec["hitEls"], rec["bytes"], rec["usedBytes"]])
                row["sheets"][k] = rec
            per_page.append(row)

        print("\n" + "=" * 104)
        print("%-30s %7s %7s %9s %8s %9s %7s" % (
            "样式文件", "规则数", "命中数", "规则使用率", "字节比", "最多覆盖元素", "出镜页"))
        print("-" * 104)
        rows = []
        for k in order:
            a = agg[k]
            hits = [m for m in a["modes"] if m[2] > 0]
            ru = sum(m[2] for m in a["modes"]) / max(1, sum(m[1] for m in a["modes"])) * 100
            bu = sum(m[5] for m in a["modes"]) / max(1, sum(m[4] for m in a["modes"])) * 100
            rows.append((bu, ru, k, a, len(hits)))
        for bu, ru, k, a, hits in sorted(rows, key=lambda x: (-x[0], -x[1])):
            print("%-30s %7d %7d %8.1f%% %7.1f%% %9d %5d/%d" % (
                k[:30], a["total"], max([m[2] for m in a["modes"]] or [0]),
                ru, bu, a["maxEls"], hits, a["pages"]))
        print("\ndata: URI 内嵌资源：")
        for k in order:
            a = agg[k]
            if a["dataTotal"]:
                print("  %-30s %3d 条含 data:，命中 %3d 条" % (k, a["dataTotal"], a["dataUsed"]))
        with open("css_usage.json", "w", encoding="utf-8") as fh:
            json.dump({"perPage": per_page, "agg": agg}, fh, ensure_ascii=False, indent=1)
        print("\n明细 -> css_usage.json")
    finally:
        cdp.close()


if __name__ == "__main__":
    sys.exit(main())
