"""Dump which selectors of the 5 bundled stylesheets actually match the DOM."""
import json
import sys
import time
from collections import Counter

from cdp import Cdp, DESKTOP_UA

BASE = "https://opk-test.infinityfree.me/"
TARGETS = ("pluginsCommon-buddle.css", "vector.css", "styles.css",
           "rank-buddle.css", "toapp-buddle.css")
PAGES = [("正文页", "index.php/1145"), ("最近更改", "index.php/Special:RecentChanges"),
         ("编辑页", "index.php?title=1145&action=edit"), ("首页", "")]

JS = r"""
(function(){
  var want = %s, res = {};
  function sanitize(sel){
    return sel.replace(/::[a-zA-Z-]+(\([^)]*\))?/g,'')
              .replace(/:(before|after|first-line|first-letter)\b/gi,'').trim();
  }
  for (var i=0;i<document.styleSheets.length;i++){
    var sh=document.styleSheets[i], href=sh.href||'';
    var m=href.match(/\/([^\/]+\.css)/); if(!m) continue;
    if (want.indexOf(m[1])<0) continue;
    var rec=res[m[1]]||(res[m[1]]={});
    var walk=function(list){
      for(var j=0;j<list.length;j++){
        var r=list[j]; if(!r) continue;
        if(!r.selectorText){ if(r.cssRules) walk(r.cssRules); continue; }
        var sel=sanitize(r.selectorText); if(!sel) continue;
        var n=0; try{ n=document.querySelectorAll(sel).length; }catch(e){ continue; }
        if(n>0) rec[r.selectorText]=(rec[r.selectorText]||0)+n;
      }
    };
    walk(sh.cssRules);
  }
  return JSON.stringify({url:location.href,els:document.querySelectorAll('*').length,res:res});
})()
""" % json.dumps(list(TARGETS))


def safe_goto(cdp, url, wait=7):
    try:
        cdp.call("Page.navigate", url=url, timeout=25)
    except Exception:
        pass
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
    cdp = Cdp(port=9741, url=BASE, ua=DESKTOP_UA, width=1360, height=900)
    cdp.start(wait=25)
    allsel = {}
    try:
        safe_goto(cdp, BASE, wait=9)
        for name, suffix in PAGES:
            safe_goto(cdp, BASE + suffix, wait=7)
            val, err = cdp.evalb64(JS)
            if not val:
                print("!! %s %s" % (name, err))
                continue
            d = json.loads(val)
            print("\n### %s  els=%d" % (name, d["els"]))
            for f, sels in d["res"].items():
                bucket = allsel.setdefault(f, Counter())
                bucket.update(sels.keys())
                print("  -- %s: %d 条选择器命中" % (f, len(sels)))
        print("\n" + "=" * 90)
        for f in TARGETS:
            sels = allsel.get(f, Counter())
            print("\n%s  跨页共命中 %d 条选择器" % (f, len(sels)))
            for s, c in sels.most_common(18):
                print("   %2d页  %s" % (c, s[:120]))
        with open("css_selectors.json", "w", encoding="utf-8") as fh:
            json.dump({f: dict(c) for f, c in allsel.items()}, fh, ensure_ascii=False, indent=1)
    finally:
        cdp.close()


if __name__ == "__main__":
    sys.exit(main())
