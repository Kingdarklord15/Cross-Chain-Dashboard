"""Write the API's answers to a file, so the interface can run as a static page with no server."""
import json
import sys

from . import api

app = api.create_app("sqlite://" if len(sys.argv) < 3 else sys.argv[2], demo=True, worker=False)
with app.state.engine.connect() as conn:
    recs = api.recommendations(conn)
    out = {"overview": {"summary": api.summary(conn), "recommendations": recs, "permissions": api.permission_cards(recs)},
           "evaluation": {"results": json.loads((api.ROOT / "data" / "evaluation.json").read_text()), "sources": api.sources()}}
with open(sys.argv[1], "w") as f:
    json.dump(out, f, separators=(",", ":"))
