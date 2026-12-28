import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { adoptTokenFromLocation } from "./api/client";
import { App } from "./App";
import { applyPalette, loadPalette } from "./lib/actions";
import "./styles.css";

adoptTokenFromLocation();
applyPalette(loadPalette());

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
