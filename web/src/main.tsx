import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { readTokenFromAddress } from "./api";
import "@xyflow/react/style.css";
import "./styles.css";

readTokenFromAddress();

// React Flow takes its dark mode from this attribute.
const dark = matchMedia("(prefers-color-scheme: dark)");
const applyTheme = () => {
  document.documentElement.dataset.theme = dark.matches ? "dark" : "light";
};
applyTheme();
dark.addEventListener("change", applyTheme);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
