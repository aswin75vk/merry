"""Builds static/owner.html (the separate owner page) from static/index.html. Run again after editing index.html."""
import re
from pathlib import Path

existing=Path("static/owner.html")
if existing.exists() and 'data-owner-ui="v11"' in existing.read_text(encoding="utf-8"):
    raise SystemExit("The current Owner Dashboard is customised. This legacy builder would overwrite it; build cancelled.")
s=open('static/index.html',encoding='utf-8').read()
s=s.replace('<body>','<body class="owner-only">',1)
s=re.sub(r'<title>.*?</title>','<title>Owner - Merry Crate</title><meta name="robots" content="noindex,nofollow">',s,1,re.S)
s=re.sub(r'<script type="application/ld\+json">.*?</script>','',s,flags=re.S)
s=s.replace('</body>','<script>addEventListener("load",()=>openOwner())</script></body>',1)
open('static/owner.html','w',encoding='utf-8').write(s)
