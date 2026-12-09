import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "computer-modern/cmu-serif.css";
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/500.css";
import "@fontsource/jetbrains-mono/700.css";
import "@fontsource/manrope/500.css";
import "@fontsource/manrope/600.css";
import App from "./App";

const root = document.getElementById("root");
if (!root) throw new Error("index.html is missing the #root element");

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
