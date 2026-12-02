import { StrictMode } from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";
import "@eyra/feldspar/dist/styles.css";
import { wrapFetchForPreview } from "./preview/submission_stub";

// Preview builds donate nowhere: see ./preview/submission_stub.ts.
if (import.meta.env.VITE_STANDALONE === "true") {
  window.fetch = wrapFetchForPreview(window.fetch.bind(window));
}

const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("Failed to find the root element");
const root = ReactDOM.createRoot(rootElement);
root.render(
  <StrictMode>
    <App />
  </StrictMode>
);
