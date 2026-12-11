#!/usr/bin/env bash
# Bundle the REAL frontend App for the jsdom probe.
# The entry lives in the frontend tree so bare imports (react/...) resolve
# against frontend/node_modules; the bundle lands next to this driver.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
FRONT="${FRONT_DIR:-/workspace/frontend}"
ENTRY="${FRONT}/__probe_entry.jsx"
[ -f "$ENTRY" ] || cat > "$ENTRY" <<'JSX'
import React from "react";
import { createRoot } from "react-dom/client";
import App from "./src/App.jsx";
const container = document.getElementById("root");
createRoot(container).render(React.createElement(App));
JSX
"${FRONT}/node_modules/.bin/esbuild" "$ENTRY" \
  --bundle --format=cjs --jsx=transform \
  --outfile="${HERE}/app-bundle.cjs" --log-level=info
echo "bundled -> ${HERE}/app-bundle.cjs"
