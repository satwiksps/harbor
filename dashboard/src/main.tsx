import React from "react";
import ReactDOM from "react-dom/client";
import "@fontsource-variable/hanken-grotesk";
import "@fontsource/jetbrains-mono/latin-400.css";
import "@fontsource/jetbrains-mono/latin-500.css";
import { App } from "./App";
import "./styles/tokens.css";
import "./styles.css";
import "./styles/base.css";
import "./styles/parts.css";
import "./styles/shell.css";
import "./styles/overview.css";
import "./styles/approvals.css";
import "./styles/activity.css";
import "./styles/assistant.css";
import "./styles/stores.css";
import "./styles/rules.css";
import "./styles/door.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
