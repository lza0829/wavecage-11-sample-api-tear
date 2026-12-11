// Temporary jsdom probe entry (red capture). Render the real App.
import React from "react";
import { createRoot } from "react-dom/client";
import App from "./src/App.jsx";

const container = document.getElementById("root");
const root = createRoot(container);
root.render(React.createElement(App));
globalThis.__appRoot = root;
globalThis.__container = container;
